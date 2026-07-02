from __future__ import annotations

import argparse
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.config import settings  # noqa: E402
from backend.scripts.migrate_sqlite_to_postgres import ensure_sqlite_not_open, sqlite_integrity_report  # noqa: E402

POSTGRES_CONTAINER = "herocraft-postgres"


def sqlite_path_from_url(url: str) -> Path:
    if not url.startswith("sqlite:///"):
        raise ValueError("target database URL is not sqlite:///")
    return Path(url.replace("sqlite:///", "", 1)).resolve()


def restore_sqlite(source: Path, target_url: str) -> Path:
    target = sqlite_path_from_url(target_url)
    ensure_sqlite_not_open(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".restore-tmp")
    if tmp.exists():
        tmp.unlink()
    with sqlite3.connect(source) as src, sqlite3.connect(tmp) as dst:
        src.backup(dst)
    report = sqlite_integrity_report(tmp)
    if report["integrity_check"] != ["ok"] or report["foreign_key_check"]:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"restored SQLite integrity checks failed: {report}")
    if target.exists():
        target.rename(target.with_suffix(target.suffix + ".pre-restore"))
    tmp.rename(target)
    return target


def restore_postgres(source: Path, target_url: str) -> None:
    pg_restore = shutil.which("pg_restore")
    if pg_restore is not None:
        subprocess.run(
            [
                pg_restore,
                "--clean",
                "--if-exists",
                "--single-transaction",
                "--no-owner",
                "--dbname",
                target_url,
                str(source),
            ],
            cwd=ROOT,
            env=os.environ.copy(),
            check=True,
        )
        return

    container_path = f"/tmp/{source.name}"
    database = _postgres_database_name(target_url)
    subprocess.run(["docker", "cp", str(source), f"{POSTGRES_CONTAINER}:{container_path}"], check=True)
    try:
        subprocess.run(
            [
                "docker",
                "exec",
                POSTGRES_CONTAINER,
                "pg_restore",
                "--clean",
                "--if-exists",
                "--single-transaction",
                "--no-owner",
                "--username",
                "herocraft_app",
                "--dbname",
                database,
                container_path,
            ],
            cwd=ROOT,
            env=os.environ.copy(),
            check=True,
        )
    finally:
        subprocess.run(["docker", "exec", POSTGRES_CONTAINER, "rm", "-f", container_path], check=False)


def _postgres_database_name(url: str) -> str:
    match = re.search(r"/([^/?]+)(?:[?].*)?$", url)
    if not match:
        raise ValueError(f"could not determine database name from URL: {url}")
    return match.group(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore a HeroCraft SQLite backup or PostgreSQL dump.")
    parser.add_argument("source", type=Path)
    parser.add_argument("--target-url", default=settings.database_url)
    args = parser.parse_args()
    if args.target_url.startswith("sqlite:///"):
        restored = restore_sqlite(args.source, args.target_url)
        print(restored)
    elif args.target_url.startswith("postgresql"):
        restore_postgres(args.source, args.target_url)
        print("postgres restore complete")
    else:
        raise ValueError(f"unsupported target URL: {args.target_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
