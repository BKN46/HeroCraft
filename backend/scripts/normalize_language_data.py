from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.app.db import SessionLocal  # noqa: E402
from backend.app.models import Battle, GameObject, Loadout, PlayerBitmap, PlayerDiscovery, Recipe  # noqa: E402
from backend.app.services.bitmap import set_object  # noqa: E402
from backend.app.services.craft import load_recipe_cache  # noqa: E402
from backend.app.services.language import (  # noqa: E402
    GENERIC_FAILURE_REASON,
    OBJECT_TEXT_FIELDS,
    contains_disallowed_latin,
    is_simplified_chinese_text,
    to_simplified_text,
)


def _object_key(obj: GameObject) -> tuple[str, str]:
    return (to_simplified_text(obj.name) or obj.name, obj.type)


def _choose_recipe_keep(items: list[Recipe]) -> Recipe:
    successes = [item for item in items if not item.failed and item.result_object_id is not None]
    return min(successes or items, key=lambda item: item.id)


def _normalize_failure_reason(value: str | None) -> str:
    simplified = to_simplified_text(value)
    if simplified and is_simplified_chinese_text(simplified):
        return simplified
    return GENERIC_FAILURE_REASON


def _normalize_known_latin_terms(value: str | None) -> str | None:
    if value is None:
        return None
    return value.replace("pH值", "酸碱值").replace("pH", "酸碱度")


def _recipe_pair(operation: str, a_id: int, b_id: int) -> tuple[int, int]:
    if operation == "add" and a_id > b_id:
        return b_id, a_id
    return a_id, b_id


def _normalize_json_text(payload: Any, id_map: dict[int, int], parent_key: str | None = None) -> Any:
    if isinstance(payload, dict):
        return {key: _normalize_json_text(value, id_map, key) for key, value in payload.items()}
    if isinstance(payload, list):
        return [_normalize_json_text(item, id_map, parent_key) for item in payload]
    if isinstance(payload, str):
        return _normalize_known_latin_terms(to_simplified_text(payload))
    if parent_key == "id" and isinstance(payload, int):
        return id_map.get(payload, payload)
    return payload


def _rebuild_bitmaps(db: Session) -> None:
    for bitmap in db.scalars(select(PlayerBitmap)).all():
        db.delete(bitmap)
    db.flush()
    rows = db.execute(select(PlayerDiscovery.user_id, PlayerDiscovery.object_id).order_by(PlayerDiscovery.user_id)).all()
    for user_id, object_id in rows:
        set_object(db, int(user_id), int(object_id))


def build_report(db: Session) -> dict[str, Any]:
    objects = db.scalars(select(GameObject).order_by(GameObject.id.asc())).all()
    groups: dict[tuple[str, str], list[GameObject]] = {}
    for obj in objects:
        groups.setdefault(_object_key(obj), []).append(obj)

    object_updates: list[dict[str, Any]] = []
    merge_objects: list[dict[str, Any]] = []
    english_descriptions: list[dict[str, Any]] = []
    id_map: dict[int, int] = {}

    for group in groups.values():
        canonical = min(group, key=lambda item: item.id)
        for obj in group:
            if obj.id != canonical.id:
                id_map[obj.id] = canonical.id
                merge_objects.append(
                    {
                        "from_id": obj.id,
                        "from_name": obj.name,
                        "to_id": canonical.id,
                        "to_name": canonical.name,
                        "type": obj.type,
                    }
                )

    for obj in objects:
        updates: dict[str, str | None] = {}
        for field in OBJECT_TEXT_FIELDS:
            value = getattr(obj, field)
            simplified = _normalize_known_latin_terms(to_simplified_text(value))
            if simplified != value:
                updates[field] = simplified
            if (
                field != "name"
                and isinstance(simplified, str)
                and contains_disallowed_latin(simplified, allow_source_titles=field == "description")
            ):
                english_descriptions.append({"id": obj.id, "name": obj.name, "field": field, "value": simplified})
        if updates:
            object_updates.append({"id": obj.id, "name": obj.name, "updates": updates})

    recipe_updates: list[dict[str, Any]] = []
    recipe_groups: dict[tuple[str, int, int], list[Recipe]] = {}
    for recipe in db.scalars(select(Recipe).order_by(Recipe.id.asc())).all():
        operation = recipe.operation if recipe.operation in {"add", "subtract"} else "add"
        ingredient_a_id, ingredient_b_id = _recipe_pair(
            operation,
            id_map.get(recipe.ingredient_a_id, recipe.ingredient_a_id),
            id_map.get(recipe.ingredient_b_id, recipe.ingredient_b_id),
        )
        proposed = (
            operation,
            ingredient_a_id,
            ingredient_b_id,
        )
        recipe_groups.setdefault(proposed, []).append(recipe)
        normalized_reason = _normalize_failure_reason(recipe.failure_reason) if recipe.failed else None
        if (
            proposed != (recipe.operation, recipe.ingredient_a_id, recipe.ingredient_b_id)
            or (recipe.result_object_id and id_map.get(recipe.result_object_id, recipe.result_object_id) != recipe.result_object_id)
            or (recipe.failed and normalized_reason != recipe.failure_reason)
        ):
            recipe_updates.append(
                {
                    "id": recipe.id,
                    "operation": operation,
                    "ingredient_a_id": proposed[1],
                    "ingredient_b_id": proposed[2],
                    "result_object_id": id_map.get(recipe.result_object_id, recipe.result_object_id)
                    if recipe.result_object_id
                    else None,
                    "failure_reason": normalized_reason,
                }
            )

    duplicate_recipes = [
        {"key": list(key), "recipe_ids": [item.id for item in recipes], "keep_id": _choose_recipe_keep(recipes).id}
        for key, recipes in recipe_groups.items()
        if len(recipes) > 1
    ]

    battle_updates = []
    for battle in db.scalars(select(Battle).order_by(Battle.id.asc())).all():
        changed = False
        for attr in ("attacker_snapshot", "defender_snapshot"):
            try:
                payload = json.loads(getattr(battle, attr))
            except json.JSONDecodeError:
                continue
            normalized = _normalize_json_text(payload, id_map)
            if normalized != payload:
                changed = True
        if changed:
            battle_updates.append({"id": battle.id})

    return {
        "stats": {
            "object_updates": len(object_updates),
            "object_merges": len(merge_objects),
            "recipe_updates": len(recipe_updates),
            "duplicate_recipe_groups": len(duplicate_recipes),
            "battle_snapshot_updates": len(battle_updates),
            "english_description_warnings": len(english_descriptions),
        },
        "object_updates": object_updates,
        "object_merges": merge_objects,
        "recipe_updates": recipe_updates,
        "duplicate_recipes": duplicate_recipes,
        "battle_snapshot_updates": battle_updates,
        "english_description_warnings": english_descriptions,
    }


def apply_normalization(db: Session) -> dict[str, Any]:
    report = build_report(db)
    id_map = {item["from_id"]: item["to_id"] for item in report["object_merges"]}

    for old_id in id_map:
        old_obj = db.get(GameObject, old_id)
        if old_obj:
            old_obj.name = f"__merge_{old_id}"
    db.flush()

    for obj in db.scalars(select(GameObject).order_by(GameObject.id.asc())).all():
        if obj.id in id_map:
            continue
        for field in OBJECT_TEXT_FIELDS:
            value = getattr(obj, field)
            if isinstance(value, str):
                setattr(obj, field, _normalize_known_latin_terms(to_simplified_text(value)))

    for discovery in db.scalars(select(PlayerDiscovery).order_by(PlayerDiscovery.id.asc())).all():
        target_id = id_map.get(discovery.object_id)
        if not target_id:
            continue
        existing = db.scalar(
            select(PlayerDiscovery).where(
                PlayerDiscovery.user_id == discovery.user_id,
                PlayerDiscovery.object_id == target_id,
            )
        )
        if existing:
            db.delete(discovery)
        else:
            discovery.object_id = target_id
    db.flush()

    recipes = db.scalars(select(Recipe).order_by(Recipe.id.asc())).all()
    proposals: dict[int, dict[str, Any]] = {}
    groups: dict[tuple[str, int, int], list[Recipe]] = {}
    for recipe in recipes:
        operation = recipe.operation if recipe.operation in {"add", "subtract"} else "add"
        ingredient_a_id, ingredient_b_id = _recipe_pair(
            operation,
            id_map.get(recipe.ingredient_a_id, recipe.ingredient_a_id),
            id_map.get(recipe.ingredient_b_id, recipe.ingredient_b_id),
        )
        proposed = {
            "operation": operation,
            "ingredient_a_id": ingredient_a_id,
            "ingredient_b_id": ingredient_b_id,
            "result_object_id": id_map.get(recipe.result_object_id, recipe.result_object_id)
            if recipe.result_object_id
            else None,
            "failure_reason": _normalize_failure_reason(recipe.failure_reason) if recipe.failed else None,
        }
        proposals[recipe.id] = proposed
        groups.setdefault((operation, proposed["ingredient_a_id"], proposed["ingredient_b_id"]), []).append(recipe)

    keep_ids: set[int] = set()
    for group in groups.values():
        keep_ids.add(_choose_recipe_keep(group).id)
    for recipe in recipes:
        if recipe.id not in keep_ids:
            db.delete(recipe)
    db.flush()

    for recipe in db.scalars(select(Recipe)).all():
        proposed = proposals[recipe.id]
        recipe.operation = proposed["operation"]
        recipe.ingredient_a_id = proposed["ingredient_a_id"]
        recipe.ingredient_b_id = proposed["ingredient_b_id"]
        recipe.result_object_id = proposed["result_object_id"]
        if recipe.failed:
            recipe.failure_reason = proposed["failure_reason"]
    db.flush()

    final_objects = {obj.id: obj for obj in db.scalars(select(GameObject)).all() if obj.id not in id_map}
    for loadout in db.scalars(select(Loadout).order_by(Loadout.id.asc())).all():
        try:
            payload = json.loads(loadout.data_json)
        except json.JSONDecodeError:
            db.delete(loadout)
            continue
        delete_loadout = False
        seen_characters: set[int] = set()
        for member in payload.get("members", []):
            character_id = id_map.get(int(member.get("character_id", 0)), int(member.get("character_id", 0)))
            character = final_objects.get(character_id)
            if not character or character.type != "creature" or (loadout.mode == "team" and character_id in seen_characters):
                delete_loadout = True
                break
            seen_characters.add(character_id)
            equipment_ids: list[int] = []
            for raw_id in member.get("equipment_ids", []):
                equipment_id = id_map.get(int(raw_id), int(raw_id))
                equipment = final_objects.get(equipment_id)
                if equipment and equipment.type == "equipment" and equipment_id not in equipment_ids:
                    equipment_ids.append(equipment_id)
            member["character_id"] = character_id
            member["equipment_ids"] = equipment_ids[:2]
        if delete_loadout:
            db.delete(loadout)
        else:
            loadout.data_json = json.dumps(payload, ensure_ascii=False)
    db.flush()

    for battle in db.scalars(select(Battle).order_by(Battle.id.asc())).all():
        for attr in ("attacker_snapshot", "defender_snapshot"):
            try:
                payload = json.loads(getattr(battle, attr))
            except json.JSONDecodeError:
                continue
            setattr(battle, attr, json.dumps(_normalize_json_text(payload, id_map), ensure_ascii=False))
    db.flush()

    for old_id in sorted(id_map, reverse=True):
        obj = db.get(GameObject, old_id)
        if obj:
            db.delete(obj)
    db.flush()

    _rebuild_bitmaps(db)
    load_recipe_cache(db)
    db.flush()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize stored HeroCraft language data to Simplified Chinese.")
    parser.add_argument("--apply", action="store_true", help="Apply changes. Without this flag, only a report is written.")
    parser.add_argument(
        "--report",
        default=str(ROOT / "backend" / "data" / "language-normalization-report.json"),
        help="Path to write the JSON report.",
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        if args.apply:
            report = apply_normalization(db)
            db.commit()
        else:
            report = build_report(db)
        report["applied"] = bool(args.apply)

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"applied": report["applied"], **report["stats"], "report": str(report_path)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
