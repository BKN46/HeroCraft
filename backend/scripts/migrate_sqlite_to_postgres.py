from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, func, insert, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.config import settings  # noqa: E402
from backend.app.db import Base  # noqa: E402
from backend.app import models  # noqa: F401,E402
from backend.scripts.backup_database import sha256_file  # noqa: E402


def redact_database_url(url: str) -> str:
    try:
        return make_url(url).render_as_string(hide_password=True)
    except Exception:
        return url


def sqlite_path_from_url(url: str) -> Path:
    if not url.startswith("sqlite:///"):
        raise ValueError("source database must be sqlite:///")
    return Path(url.replace("sqlite:///", "", 1)).resolve()


def ensure_sqlite_not_open(path: Path) -> None:
    lsof = subprocess.run(["lsof", str(path)], text=True, capture_output=True, check=False)
    if lsof.returncode == 0 and lsof.stdout.strip():
        raise RuntimeError(f"SQLite database is still open:\n{lsof.stdout}")


def sqlite_integrity_report(path: Path) -> dict[str, Any]:
    with sqlite3.connect(path) as conn:
        integrity = [row[0] for row in conn.execute("PRAGMA integrity_check").fetchall()]
        foreign_keys = [list(row) for row in conn.execute("PRAGMA foreign_key_check").fetchall()]
    return {"integrity_check": integrity, "foreign_key_check": foreign_keys}


def business_tables() -> list[Any]:
    return [table for table in Base.metadata.sorted_tables if table.name != "alembic_version"]


def table_counts(engine: Engine) -> dict[str, int]:
    counts: dict[str, int] = {}
    with Session(engine) as session:
        for table in business_tables():
            counts[table.name] = session.scalar(select(func.count()).select_from(table)) or 0
    return counts


def sqlite_max_ids(engine: Engine) -> dict[str, int | None]:
    max_ids: dict[str, int | None] = {}
    with Session(engine) as session:
        for table in business_tables():
            if "id" not in table.c:
                continue
            max_ids[table.name] = session.scalar(select(func.max(table.c.id)))
    return max_ids


def normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, str):
            normalized[key] = value
        elif isinstance(value, (datetime, date, bytes, bytearray)) or value is None:
            normalized[key] = value
        else:
            normalized[key] = value
    return normalized


def copy_table(sqlite_engine: Engine, pg_engine: Engine, table: Any, chunk_size: int) -> int:
    copied = 0
    with sqlite_engine.connect() as source:
        rows = source.execute(select(table)).mappings()
        batch: list[dict[str, Any]] = []
        for row in rows:
            batch.append(normalize_row(dict(row)))
            if len(batch) >= chunk_size:
                with pg_engine.begin() as target:
                    target.execute(insert(table), batch)
                copied += len(batch)
                batch = []
        if batch:
            with pg_engine.begin() as target:
                target.execute(insert(table), batch)
            copied += len(batch)
    return copied


def reset_sequences(pg_engine: Engine) -> dict[str, int]:
    reset: dict[str, int] = {}
    with pg_engine.begin() as conn:
        for table in business_tables():
            if "id" not in table.c:
                continue
            sequence = conn.scalar(text("SELECT pg_get_serial_sequence(:table_name, :column_name)"), {"table_name": table.name, "column_name": "id"})
            if not sequence:
                continue
            max_id = conn.scalar(text(f'SELECT COALESCE(MAX(id), 0) FROM "{table.name}"')) or 0
            conn.execute(text("SELECT setval(:sequence, :value, :is_called)"), {"sequence": sequence, "value": max_id + 1, "is_called": False})
            reset[table.name] = int(max_id)
    return reset


def alembic_upgrade(postgres_url: str) -> None:
    env = os.environ.copy()
    env["HEROCRAFT_DATABASE_URL"] = postgres_url
    subprocess.run(["alembic", "-c", "backend/alembic.ini", "upgrade", "head"], cwd=ROOT, env=env, check=True)


def alembic_current(postgres_url: str) -> str:
    env = os.environ.copy()
    env["HEROCRAFT_DATABASE_URL"] = postgres_url
    result = subprocess.run(
        ["alembic", "-c", "backend/alembic.ini", "current"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout.strip()


def assert_empty_database(pg_engine: Engine) -> None:
    counts = table_counts(pg_engine)
    non_empty = {table: count for table, count in counts.items() if count}
    if non_empty:
        raise RuntimeError(f"PostgreSQL database is not empty after schema setup: {non_empty}")


def migrate(sqlite_url: str, postgres_url: str, report_path: Path, chunk_size: int) -> dict[str, Any]:
    sqlite_path = sqlite_path_from_url(sqlite_url)
    ensure_sqlite_not_open(sqlite_path)
    sqlite_report = sqlite_integrity_report(sqlite_path)
    if sqlite_report["integrity_check"] != ["ok"] or sqlite_report["foreign_key_check"]:
        raise RuntimeError(f"SQLite integrity checks failed: {sqlite_report}")

    sqlite_engine = create_engine(sqlite_url, connect_args={"check_same_thread": False}, future=True)
    pg_engine = create_engine(postgres_url, pool_pre_ping=True, future=True)

    alembic_upgrade(postgres_url)
    assert_empty_database(pg_engine)
    sqlite_counts_before = table_counts(sqlite_engine)
    sqlite_max_before = sqlite_max_ids(sqlite_engine)

    copied: dict[str, int] = {}
    for table in business_tables():
        copied[table.name] = copy_table(sqlite_engine, pg_engine, table, chunk_size)

    pg_counts_after = table_counts(pg_engine)
    mismatches = {
        table: {"sqlite": sqlite_counts_before[table], "postgres": pg_counts_after.get(table, 0)}
        for table in sqlite_counts_before
        if sqlite_counts_before[table] != pg_counts_after.get(table, 0)
    }
    if mismatches:
        raise RuntimeError(f"row count mismatch: {mismatches}")

    sequence_max_ids = reset_sequences(pg_engine)
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sqlite_url": redact_database_url(sqlite_url),
        "postgres_url": redact_database_url(postgres_url),
        "sqlite_path": str(sqlite_path),
        "sqlite_sha256": sha256_file(sqlite_path),
        "sqlite_integrity": sqlite_report,
        "alembic_current": alembic_current(postgres_url),
        "table_counts": pg_counts_after,
        "copied_rows": copied,
        "sqlite_max_ids": sqlite_max_before,
        "sequence_max_ids": sequence_max_ids,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate HeroCraft from SQLite to PostgreSQL.")
    parser.add_argument("--sqlite-url", default=settings.database_url)
    parser.add_argument("--postgres-url", required=True)
    parser.add_argument("--report", type=Path, default=ROOT / "backend" / "data" / "postgres-migration-report.json")
    parser.add_argument("--chunk-size", type=int, default=500)
    args = parser.parse_args()
    report = migrate(args.sqlite_url, args.postgres_url, args.report, max(1, args.chunk_size))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
