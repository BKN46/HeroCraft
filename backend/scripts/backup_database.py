from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.config import settings  # noqa: E402

POSTGRES_CONTAINER = "herocraft-postgres"


def redact_database_url(url: str) -> str:
    try:
        return make_url(url).render_as_string(hide_password=True)
    except Exception:
        return url


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sqlite_path_from_url(url: str) -> Path:
    if not url.startswith("sqlite:///"):
        raise ValueError("backup script currently supports sqlite:/// URLs only")
    return Path(url.replace("sqlite:///", "", 1)).resolve()


def write_manifest(target: Path, source_url: str, kind: str) -> None:
    checksum = sha256_file(target)
    target.with_suffix(target.suffix + ".sha256").write_text(f"{checksum}  {target.name}\n", encoding="utf-8")
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "source_url": redact_database_url(source_url),
        "path": str(target),
        "size_bytes": target.stat().st_size,
        "sha256": checksum,
    }
    target.with_suffix(target.suffix + ".manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def backup_sqlite_database(destination: Path | None = None) -> Path:
    source = sqlite_path_from_url(settings.database_url)
    if not source.exists():
        raise FileNotFoundError(source)
    target_dir = destination or source.parent / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = target_dir / f"{source.stem}-{stamp}.db"
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    write_manifest(target, settings.database_url, "sqlite")
    return target


def backup_postgres_database(destination: Path | None = None) -> Path:
    target_dir = destination or ROOT / "backend" / "data" / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = target_dir / f"herocraft-postgres-{stamp}.dump"
    pg_dump = shutil.which("pg_dump")
    env = os.environ.copy()
    if pg_dump is not None:
        subprocess.run(
            [pg_dump, "--format=custom", "--no-owner", "--file", str(target), settings.database_url],
            check=True,
            env=env,
        )
    else:
        container_path = f"/tmp/{target.name}"
        database = _postgres_database_name(settings.database_url)
        subprocess.run(
            [
                "docker",
                "exec",
                POSTGRES_CONTAINER,
                "pg_dump",
                "--format=custom",
                "--no-owner",
                "--file",
                container_path,
                "--username",
                "herocraft_app",
                database,
            ],
            check=True,
        )
        subprocess.run(["docker", "cp", f"{POSTGRES_CONTAINER}:{container_path}", str(target)], check=True)
        subprocess.run(["docker", "exec", POSTGRES_CONTAINER, "rm", "-f", container_path], check=True)
    write_manifest(target, settings.database_url, "postgres")
    return target


def _postgres_database_name(url: str) -> str:
    match = re.search(r"/([^/?]+)(?:[?].*)?$", url)
    if not match:
        raise ValueError(f"could not determine database name from URL: {url}")
    return match.group(1)


def backup_database(destination: Path | None = None) -> Path:
    if settings.database_url.startswith("sqlite:///"):
        return backup_sqlite_database(destination)
    if settings.database_url.startswith("postgresql"):
        return backup_postgres_database(destination)
    raise ValueError(f"unsupported database URL: {settings.database_url}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Back up the HeroCraft database.")
    parser.add_argument("--dest", type=Path, default=None, help="Destination directory for the backup file.")
    args = parser.parse_args()
    target = backup_database(args.dest)
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
