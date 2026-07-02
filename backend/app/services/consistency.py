from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DailyContestSubmission, GameObject, PlayerBitmap, PlayerDiscovery, Recipe, User
from .bitmap import MAX_OBJECT_ID, discovered_ids_from_bitmap
from .craft import RecipeCacheValue, load_recipe_cache, normalize_pair, recipe_cache_key, recipe_cache_snapshot


@dataclass
class ConsistencyReport:
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    def add_error(self, message: str) -> None:
        self.ok = False
        self.errors.append(message)

    def add_warning(self, message: str) -> None:
        self.warnings.append(message)


def check_bitmap_discovery_consistency(db: Session) -> ConsistencyReport:
    report = ConsistencyReport()
    users = db.scalars(select(User)).all()
    report.stats["users"] = len(users)
    for user in users:
        bitmap = db.get(PlayerBitmap, user.id)
        bitmap_ids = set(discovered_ids_from_bitmap(bitmap.bits if bitmap else b""))
        event_ids = set(
            db.scalars(select(PlayerDiscovery.object_id).where(PlayerDiscovery.user_id == user.id)).all()
        )
        if missing_events := sorted(bitmap_ids - event_ids):
            report.add_error(f"user {user.id} bitmap has ids without discovery events: {missing_events[:20]}")
        if missing_bits := sorted(event_ids - bitmap_ids):
            report.add_error(f"user {user.id} discovery events missing bitmap bits: {missing_bits[:20]}")
    object_ids = list(db.scalars(select(GameObject.id).order_by(GameObject.id.asc())).all())
    report.stats["objects"] = len(object_ids)
    max_object_id = object_ids[-1] if object_ids else 0
    report.stats["max_object_id"] = max_object_id
    if max_object_id > MAX_OBJECT_ID:
        report.add_error(f"max object id {max_object_id} exceeds bitmap range {MAX_OBJECT_ID}")

    if object_ids:
        missing_count = 0
        first_gaps: list[int] = []
        expected = 1
        for object_id in object_ids:
            if object_id <= 0:
                report.add_error(f"object id {object_id} is outside the positive id range")
                continue
            if object_id > expected:
                gap_size = object_id - expected
                missing_count += gap_size
                if len(first_gaps) < 20:
                    first_gaps.extend(range(expected, min(object_id, expected + 20 - len(first_gaps))))
            expected = object_id + 1
        report.stats["missing_object_ids"] = missing_count
        if missing_count:
            report.add_warning(f"object ids are not continuous after cleanup; first gaps: {first_gaps}")
    return report


def check_recipe_cache_consistency(db: Session) -> ConsistencyReport:
    report = ConsistencyReport()
    recipes = db.scalars(select(Recipe)).all()
    report.stats["recipes"] = len(recipes)
    database_pairs = {
        recipe_cache_key(
            recipe.operation if recipe.operation in {"add", "subtract"} else "add",
            recipe.ingredient_a_id,
            recipe.ingredient_b_id,
        )
        for recipe in recipes
    }
    cache_snapshot = recipe_cache_snapshot()
    stale_pairs = [pair for pair in cache_snapshot if pair not in database_pairs]
    missing_cache_pairs = [pair for pair in database_pairs if pair not in cache_snapshot]
    if stale_pairs or missing_cache_pairs:
        load_recipe_cache(db)
        cache_snapshot = recipe_cache_snapshot()
        if stale_pairs:
            report.add_warning(f"recipe cache had stale pairs and was reloaded from database: {stale_pairs[:20]}")
        if missing_cache_pairs:
            report.add_warning(f"recipe cache missed database pairs and was reloaded from database: {missing_cache_pairs[:20]}")
        recipes = db.scalars(select(Recipe)).all()
    seen_pairs: set[tuple[str, int, int]] = set()
    for recipe in recipes:
        operation = recipe.operation if recipe.operation in {"add", "subtract"} else "add"
        pair = recipe_cache_key(operation, recipe.ingredient_a_id, recipe.ingredient_b_id)  # type: ignore[arg-type]
        if pair in seen_pairs:
            report.add_error(f"duplicate recipe pair found: {pair}")
        seen_pairs.add(pair)
        if operation not in {"add", "subtract"}:
            report.add_error(f"recipe {recipe.id} has invalid operation {recipe.operation}")
        if operation == "add" and (recipe.ingredient_a_id, recipe.ingredient_b_id) != normalize_pair(recipe.ingredient_a_id, recipe.ingredient_b_id):
            report.add_error(f"recipe {recipe.id} ingredient ids are not sorted")
        if recipe.failed and recipe.result_object_id is not None:
            report.add_error(f"recipe {recipe.id} is failed but has a result object")
        if not recipe.failed and recipe.result_object_id is None:
            report.add_error(f"recipe {recipe.id} is successful but has no result object")
        cached = cache_snapshot.get(pair)
        if cached is not None:
            expected = RecipeCacheValue(
                failed=recipe.failed,
                result_object_id=recipe.result_object_id,
                failure_reason=recipe.failure_reason,
            )
            if cached != expected:
                report.add_error(f"recipe cache mismatch for pair {pair}")
    report.stats["cache_entries"] = len(cache_snapshot)
    for pair in cache_snapshot:
        if pair not in seen_pairs:
            report.add_error(f"cache contains pair missing from database recipes: {pair}")
    return report


def check_daily_contest_consistency(db: Session) -> ConsistencyReport:
    report = ConsistencyReport()
    submissions = db.scalars(
        select(DailyContestSubmission)
        .where(DailyContestSubmission.entered_leaderboard.is_(True))
        .order_by(DailyContestSubmission.contest_id.asc(), DailyContestSubmission.final_rank.asc())
    ).all()
    report.stats["daily_contest_leaderboard_entries"] = len(submissions)
    seen: dict[int, set[int]] = {}
    ranks: dict[int, set[int]] = {}
    for submission in submissions:
        if submission.final_rank is None or not 1 <= submission.final_rank <= 5:
            report.add_error(f"daily contest submission {submission.id} has invalid leaderboard rank")
            continue
        contest_users = seen.setdefault(submission.contest_id, set())
        if submission.user_id in contest_users:
            report.add_error(f"daily contest {submission.contest_id} has duplicate leaderboard user {submission.user_id}")
        contest_users.add(submission.user_id)
        contest_ranks = ranks.setdefault(submission.contest_id, set())
        if submission.final_rank in contest_ranks:
            report.add_error(f"daily contest {submission.contest_id} has duplicate rank {submission.final_rank}")
        contest_ranks.add(submission.final_rank)
    return report


def combined_consistency_report(db: Session) -> ConsistencyReport:
    bitmap_report = check_bitmap_discovery_consistency(db)
    recipe_report = check_recipe_cache_consistency(db)
    daily_contest_report = check_daily_contest_consistency(db)
    combined = ConsistencyReport(
        ok=bitmap_report.ok and recipe_report.ok and daily_contest_report.ok,
        errors=[*bitmap_report.errors, *recipe_report.errors, *daily_contest_report.errors],
        warnings=[*bitmap_report.warnings, *recipe_report.warnings, *daily_contest_report.warnings],
        stats={**bitmap_report.stats, **recipe_report.stats, **daily_contest_report.stats},
    )
    return combined
