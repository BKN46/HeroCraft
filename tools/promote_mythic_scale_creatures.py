#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.db import SessionLocal  # noqa: E402
from backend.app.models import GameObject  # noqa: E402
from backend.app.services.mythic_scale import (  # noqa: E402
    load_mythic_scale_fantasy_creatures,
    promote_mythic_scale_creature,
)
from backend.scripts.backup_database import backup_database  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Promote mythic-scale fantasy creatures to the mythic background pool.")
    parser.add_argument("--apply", action="store_true", help="Modify matched objects. Default is dry-run.")
    parser.add_argument("--skip-backup", action="store_true", help="Do not create a database backup before applying changes.")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of matched objects to report or update.")
    parser.add_argument("--offset", type=int, default=0, help="Matched-object offset after rule filtering.")
    parser.add_argument("--output-json", type=Path, default=None, help="Optional path to write the JSON report.")
    return parser.parse_args()


def object_row(obj: GameObject, finding: Any, *, changed: bool) -> dict[str, Any]:
    return {
        "object": {
            "id": obj.id,
            "name": obj.name,
            "emoji": obj.emoji,
            "type": obj.type,
            "background": obj.background,
        },
        "finding": finding.to_dict(),
        "changed": changed,
    }


def build_report(*, dry_run: bool, backup_path: Path | None, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "dry_run": dry_run,
        "backup_path": str(backup_path) if backup_path else None,
        "matched_count": len(rows),
        "changed_count": sum(1 for row in rows if row["changed"]),
        "items": rows,
    }


def main() -> int:
    args = parse_args()
    dry_run = not args.apply
    backup_path: Path | None = None
    rows: list[dict[str, Any]] = []
    with SessionLocal() as db:
        matches = load_mythic_scale_fantasy_creatures(db, limit=args.limit, offset=args.offset)
        if matches and not dry_run and not args.skip_backup:
            backup_path = backup_database()
        for obj, finding in matches:
            if dry_run:
                rows.append(object_row(obj, finding, changed=False))
            else:
                promote_mythic_scale_creature(db, obj, finding)
                rows.append(object_row(obj, finding, changed=True))
        if dry_run:
            db.rollback()
        else:
            db.commit()
    report = build_report(dry_run=dry_run, backup_path=backup_path, rows=rows)
    content = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    print(content)
    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(content + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
