#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from backend.app.db import SessionLocal  # noqa: E402
from backend.app.models import GameObject  # noqa: E402
from backend.app.services.object_review import apply_review_decision, review_objects  # noqa: E402
from backend.app.services.llm_providers import initialize_llm_provider  # noqa: E402
from backend.scripts.backup_database import backup_database  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Review existing HeroCraft objects and clean unsafe objects.")
    parser.add_argument("--dry-run", action="store_true", help="Only print the review report; do not modify the database.")
    parser.add_argument("--include-banned", action="store_true", help="Include already banned objects in the scan.")
    parser.add_argument("--no-llm", action="store_true", help="Use local rules only; do not call the LLM review path.")
    parser.add_argument("--skip-backup", action="store_true", help="Do not create a database backup before applying changes.")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of objects to scan.")
    parser.add_argument("--offset", type=int, default=0, help="Object query offset.")
    parser.add_argument("--batch-size", type=int, default=20, help="Number of objects per review batch.")
    parser.add_argument("--output-json", type=Path, default=None, help="Optional path to write the JSON report.")
    return parser.parse_args()


def load_objects(limit: int | None, offset: int, include_banned: bool) -> list[GameObject]:
    with SessionLocal() as db:
        initialize_llm_provider(db)
        db.commit()
        query = select(GameObject)
        if not include_banned:
            query = query.where(GameObject.is_banned.is_(False))
        query = query.order_by(GameObject.id.asc()).offset(max(0, offset))
        if limit is not None:
            query = query.limit(max(0, limit))
        return list(db.scalars(query).all())


def review_in_batches(objects: list[GameObject], batch_size: int, use_llm: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    batch_size = max(1, batch_size)
    for start in range(0, len(objects), batch_size):
        batch = objects[start : start + batch_size]
        decisions = {decision.object_id: decision for decision in review_objects(batch, use_llm=use_llm)}
        for obj in batch:
            decision = decisions[obj.id]
            rows.append(
                {
                    "object": {
                        "id": obj.id,
                        "name": obj.name,
                        "emoji": obj.emoji,
                        "type": obj.type,
                        "is_banned": obj.is_banned,
                    },
                    "decision": asdict(decision),
                    "cleanup": None,
                }
            )
    return rows


def apply_bans(rows: list[dict[str, Any]]) -> None:
    banned_rows = [row for row in rows if row["decision"]["action"] == "ban"]
    if not banned_rows:
        return
    with SessionLocal() as db:
        for row in banned_rows:
            object_id = int(row["object"]["id"])
            obj = db.get(GameObject, object_id)
            if obj is None:
                row["cleanup"] = {"error": "object_missing"}
                continue
            decision_data = row["decision"]
            decisions = review_objects([obj], use_llm=False)
            decision = next((item for item in decisions if item.object_id == object_id and item.action == "ban"), None)
            if decision is None:
                from backend.app.services.object_review import ObjectReviewDecision

                decision = ObjectReviewDecision(
                    object_id=object_id,
                    action="ban",
                    categories=decision_data["categories"],
                    reason=decision_data["reason"],
                    source=decision_data["source"],
                    confidence=float(decision_data["confidence"]),
                )
            stats = apply_review_decision(db, obj, decision, remove_assets=True, audit_admin_user_id=None)
            row["cleanup"] = asdict(stats)
        db.commit()


def build_summary(rows: list[dict[str, Any]], *, dry_run: bool, backup_path: Path | None) -> dict[str, Any]:
    banned = [row for row in rows if row["decision"]["action"] == "ban"]
    cleanup_totals: dict[str, int] = {}
    for row in rows:
        cleanup = row.get("cleanup")
        if not isinstance(cleanup, dict):
            continue
        for key, value in cleanup.items():
            if isinstance(value, int):
                cleanup_totals[key] = cleanup_totals.get(key, 0) + value
    return {
        "dry_run": dry_run,
        "backup_path": str(backup_path) if backup_path else None,
        "scanned": len(rows),
        "banned": len(banned),
        "allowed": len(rows) - len(banned),
        "cleanup_totals": cleanup_totals,
        "items": rows,
    }


def main() -> int:
    args = parse_args()
    objects = load_objects(args.limit, args.offset, args.include_banned)
    rows = review_in_batches(objects, args.batch_size, use_llm=not args.no_llm)
    backup_path: Path | None = None
    has_bans = any(row["decision"]["action"] == "ban" for row in rows)
    if has_bans and not args.dry_run and not args.skip_backup:
        backup_path = backup_database()
    if has_bans and not args.dry_run:
        apply_bans(rows)
    report = build_summary(rows, dry_run=args.dry_run, backup_path=backup_path)
    content = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    print(content)
    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(content + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
