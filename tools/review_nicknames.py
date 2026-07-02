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
from backend.app.models import User  # noqa: E402
from backend.app.services.nickname_review import (  # noqa: E402
    apply_nickname_review_decision,
    generate_safe_nickname,
    review_user_nickname,
)
from backend.scripts.backup_database import backup_database  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Review and reset unsafe HeroCraft player nicknames.")
    parser.add_argument("--dry-run", action="store_true", help="Only print the review report; do not modify the database.")
    parser.add_argument("--skip-backup", action="store_true", help="Do not create a database backup before applying changes.")
    parser.add_argument("--output-json", type=Path, default=None, help="Optional path to write the JSON report.")
    return parser.parse_args()


def build_rows(db) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    reserved = set(db.scalars(select(User.nickname)).all())
    users = db.scalars(select(User).order_by(User.id.asc())).all()
    for user in users:
        decision = review_user_nickname(user)
        if decision is None:
            continue
        new_nickname = generate_safe_nickname(db, user_id=user.id, reserved=reserved)
        reserved.add(new_nickname)
        rows.append(
            {
                "user": {
                    "id": user.id,
                    "login": user.login,
                    "nickname": user.nickname,
                    "is_admin": user.is_admin,
                    "is_banned": user.is_banned,
                },
                "decision": asdict(decision),
                "new_nickname": new_nickname,
                "cleanup": None,
            }
        )
    return rows


def apply_rows(db, rows: list[dict[str, Any]]) -> None:
    for row in rows:
        user = db.get(User, int(row["user"]["id"]))
        if user is None:
            row["cleanup"] = {"error": "user_missing"}
            continue
        decision = review_user_nickname(user)
        if decision is None:
            row["cleanup"] = {"skipped": "nickname_no_longer_matches_rules"}
            continue
        stats = apply_nickname_review_decision(
            db,
            user,
            decision,
            new_nickname=str(row["new_nickname"]),
            audit_admin_user_id=None,
        )
        row["cleanup"] = asdict(stats)


def build_summary(rows: list[dict[str, Any]], *, dry_run: bool, backup_path: Path | None) -> dict[str, Any]:
    cleanup_totals: dict[str, int] = {}
    for row in rows:
        cleanup = row.get("cleanup")
        if not isinstance(cleanup, dict):
            continue
        for key, value in cleanup.items():
            if isinstance(value, int):
                cleanup_totals[key] = cleanup_totals.get(key, 0) + value
    category_totals: dict[str, int] = {}
    for row in rows:
        for category in row["decision"]["categories"]:
            category_totals[category] = category_totals.get(category, 0) + 1
    return {
        "dry_run": dry_run,
        "backup_path": str(backup_path) if backup_path else None,
        "scanned": _count_users(),
        "matched": len(rows),
        "category_totals": category_totals,
        "cleanup_totals": cleanup_totals,
        "items": rows,
    }


def _count_users() -> int:
    with SessionLocal() as db:
        return len(db.scalars(select(User.id)).all())


def main() -> int:
    args = parse_args()
    backup_path: Path | None = None
    with SessionLocal() as db:
        rows = build_rows(db)
        if rows and not args.dry_run and not args.skip_backup:
            backup_path = backup_database()
        if rows and not args.dry_run:
            apply_rows(db, rows)
            db.commit()
    report = build_summary(rows, dry_run=args.dry_run, backup_path=backup_path)
    content = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    print(content)
    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(content + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
