from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import delete, func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.app.db import Base, SessionLocal, engine  # noqa: E402
from backend.app.models import (  # noqa: E402
    AdminAudit,
    Battle,
    Friendship,
    FriendRequest,
    GameObject,
    LeaderboardCache,
    Loadout,
    Message,
    PlayerBitmap,
    PlayerDiscovery,
    Recipe,
    RedemptionCode,
    RedemptionCodeBatch,
    Season,
    SeasonStanding,
    User,
)
from backend.app.services.bootstrap import bootstrap_database  # noqa: E402
from backend.app.services.craft import load_recipe_cache  # noqa: E402
from backend.app.services.seasons import ensure_current_season  # noqa: E402


RESET_ORDER = [
    AdminAudit,
    Message,
    Friendship,
    FriendRequest,
    Battle,
    Loadout,
    PlayerDiscovery,
    PlayerBitmap,
    Recipe,
    RedemptionCode,
    RedemptionCodeBatch,
    LeaderboardCache,
    SeasonStanding,
    Season,
    User,
    GameObject,
]


def _count_rows(db: Session) -> dict[str, int]:
    counts: dict[str, int] = {}
    for model in RESET_ORDER:
        table = model.__tablename__
        counts[table] = db.scalar(select(func.count()).select_from(model)) or 0
    return counts


def reset_game_data(db: Session) -> tuple[dict[str, int], dict[str, int]]:
    before = _count_rows(db)
    for model in RESET_ORDER:
        db.execute(delete(model))
    db.flush()

    bootstrap_database(db)
    ensure_current_season(db)
    load_recipe_cache(db)
    db.flush()
    after = _count_rows(db)
    return before, after


def main() -> None:
    parser = argparse.ArgumentParser(description="Clear all generated and player data, then reseed initial objects.")
    parser.add_argument("--yes", action="store_true", help="Confirm destructive reset.")
    args = parser.parse_args()
    if not args.yes:
        raise SystemExit("Refusing to reset without --yes.")

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        before, after = reset_game_data(db)
        db.commit()

    print(json.dumps({"before": before, "after": after}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
