#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.db import SessionLocal  # noqa: E402
from backend.app.services.equipment_enrichment import (  # noqa: E402
    apply_equipment_enrichment_result,
    load_equipment_for_enrichment,
    used_equipment_ids,
)
from backend.app.services.llm import LLMEquipmentEnrichmentResult, generate_equipment_enrichment  # noqa: E402
from backend.scripts.backup_database import backup_database  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Enrich HeroCraft equipment background, specialty and weakness fields.")
    parser.add_argument("--dry-run", action="store_true", help="Generate a report without modifying the database.")
    parser.add_argument("--scope", choices=["used", "all"], default="used", help="Equipment selection scope.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing equipment fields instead of fill-only.")
    parser.add_argument("--skip-backup", action="store_true", help="Do not create a database backup before applying changes.")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of equipment objects to process.")
    parser.add_argument("--offset", type=int, default=0, help="Object query offset after scope filtering.")
    parser.add_argument("--batch-size", type=int, default=20, help="Number of equipment objects per LLM batch.")
    parser.add_argument("--output-json", type=Path, default=None, help="Optional path to write the JSON report.")
    return parser.parse_args()


def load_targets(scope: str, overwrite: bool, limit: int | None, offset: int) -> list[int]:
    with SessionLocal() as db:
        object_ids = used_equipment_ids(db) if scope == "used" else None
        objects = load_equipment_for_enrichment(
            db,
            object_ids=object_ids,
            only_missing=not overwrite,
            limit=limit,
            offset=offset,
        )
        return [int(obj.id) for obj in objects]


async def enrich_batches(object_ids: list[int], batch_size: int, *, dry_run: bool, overwrite: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    batch_size = max(1, batch_size)
    for start in range(0, len(object_ids), batch_size):
        batch_ids = object_ids[start : start + batch_size]
        with SessionLocal() as db:
            objects = load_equipment_for_enrichment(
                db,
                object_ids=batch_ids,
                only_missing=not overwrite,
            )
        if not objects:
            continue
        timed = await generate_equipment_enrichment(
            objects,
            source="tool",
            context={
                "tool": "enrich_equipment",
                "dry_run": dry_run,
                "overwrite": overwrite,
                "object_ids": batch_ids,
            },
        )
        assert isinstance(timed.data, LLMEquipmentEnrichmentResult)
        with SessionLocal() as db:
            fresh_objects = load_equipment_for_enrichment(
                db,
                object_ids=batch_ids,
                only_missing=not overwrite,
            )
            changes = apply_equipment_enrichment_result(
                db,
                fresh_objects,
                timed.data,
                source="equipment_enrichment_tool",
                raw_response=timed.raw,
                overwrite=overwrite,
            )
            rows.extend(
                {
                    "object": {"id": change.object_id, "name": change.name},
                    "change": asdict(change),
                    "llm_latency_ms": timed.latency_ms,
                }
                for change in changes
            )
            if dry_run:
                db.rollback()
            else:
                db.commit()
    return rows


def build_summary(
    rows: list[dict[str, Any]],
    *,
    dry_run: bool,
    scope: str,
    requested_count: int,
    backup_path: Path | None,
) -> dict[str, Any]:
    return {
        "dry_run": dry_run,
        "scope": scope,
        "requested_count": requested_count,
        "changed_count": len(rows),
        "backup_path": str(backup_path) if backup_path else None,
        "items": rows,
    }


def main() -> int:
    args = parse_args()
    object_ids = load_targets(args.scope, args.overwrite, args.limit, args.offset)
    backup_path: Path | None = None
    if object_ids and not args.dry_run and not args.skip_backup:
        backup_path = backup_database()
    rows = asyncio.run(
        enrich_batches(
            object_ids,
            args.batch_size,
            dry_run=args.dry_run,
            overwrite=args.overwrite,
        )
    )
    report = build_summary(
        rows,
        dry_run=args.dry_run,
        scope=args.scope,
        requested_count=len(object_ids),
        backup_path=backup_path,
    )
    content = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    print(content)
    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(content + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
