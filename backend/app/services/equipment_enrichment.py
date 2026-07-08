from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AdminAudit, Battle, GameObject, Loadout
from .language import normalize_object_attrs
from .llm import LLMEquipmentEnrichmentResult, generate_equipment_enrichment
from .runtime_logging import log_event

EQUIPMENT_ENRICHMENT_AUDIT_ACTION = "equipment_enrichment"
EQUIPMENT_ENRICHMENT_FIELDS = ("background", "specialty", "weakness")


@dataclass(frozen=True)
class EquipmentEnrichmentChange:
    object_id: int
    name: str
    before: dict[str, str | None]
    after: dict[str, str | None]
    updated_fields: list[str]
    source: str


def equipment_needs_enrichment(obj: GameObject) -> bool:
    return obj.type == "equipment" and any(getattr(obj, field) in (None, "") for field in EQUIPMENT_ENRICHMENT_FIELDS)


def _equipment_ids_from_loadout_json(data_json: str) -> set[int]:
    try:
        data = json.loads(data_json)
    except (TypeError, json.JSONDecodeError):
        return set()
    ids: set[int] = set()
    if not isinstance(data, dict):
        return ids
    for member in data.get("members", []):
        if not isinstance(member, dict):
            continue
        for equipment_id in member.get("equipment_ids", []):
            try:
                ids.add(int(equipment_id))
            except (TypeError, ValueError):
                continue
    return ids


def loadout_equipment_ids(loadout: Loadout) -> set[int]:
    return _equipment_ids_from_loadout_json(loadout.data_json)


def _equipment_ids_from_snapshot_json(snapshot_json: str) -> set[int]:
    try:
        data = json.loads(snapshot_json)
    except (TypeError, json.JSONDecodeError):
        return set()
    ids: set[int] = set()
    if not isinstance(data, dict):
        return ids
    for member in data.get("members", []):
        if not isinstance(member, dict):
            continue
        for equipment in member.get("equipment", []):
            if not isinstance(equipment, dict):
                continue
            try:
                ids.add(int(equipment.get("id")))
            except (TypeError, ValueError):
                continue
    return ids


def used_equipment_ids(db: Session) -> list[int]:
    ids: set[int] = set()
    for data_json in db.scalars(select(Loadout.data_json)):
        ids.update(_equipment_ids_from_loadout_json(data_json))
    for attacker_snapshot, defender_snapshot in db.execute(select(Battle.attacker_snapshot, Battle.defender_snapshot)):
        ids.update(_equipment_ids_from_snapshot_json(attacker_snapshot))
        ids.update(_equipment_ids_from_snapshot_json(defender_snapshot))
    return sorted(ids)


def load_equipment_for_enrichment(
    db: Session,
    *,
    object_ids: list[int] | None = None,
    only_missing: bool = True,
    limit: int | None = None,
    offset: int = 0,
) -> list[GameObject]:
    query = select(GameObject).where(GameObject.type == "equipment")
    if object_ids is not None:
        if not object_ids:
            return []
        query = query.where(GameObject.id.in_(object_ids))
    if only_missing:
        query = query.where(
            (GameObject.background.is_(None))
            | (GameObject.background == "")
            | (GameObject.specialty.is_(None))
            | (GameObject.specialty == "")
            | (GameObject.weakness.is_(None))
            | (GameObject.weakness == "")
        )
    query = query.order_by(GameObject.id.asc()).offset(max(0, offset))
    if limit is not None:
        query = query.limit(max(0, limit))
    return list(db.scalars(query).all())


def loadout_equipment_for_enrichment(db: Session, loadouts: list[Loadout]) -> list[GameObject]:
    ids: set[int] = set()
    for loadout in loadouts:
        ids.update(loadout_equipment_ids(loadout))
    return load_equipment_for_enrichment(db, object_ids=sorted(ids))


def apply_equipment_enrichment_result(
    db: Session,
    objects: list[GameObject],
    result: LLMEquipmentEnrichmentResult,
    *,
    source: str,
    raw_response: str | None = None,
    overwrite: bool = False,
    audit_admin_user_id: int | None = None,
) -> list[EquipmentEnrichmentChange]:
    result.validate_for_objects(objects)
    by_id = {item.id: item for item in result.items}
    changes: list[EquipmentEnrichmentChange] = []
    for obj in objects:
        item = by_id[int(obj.id)]
        before = {field: getattr(obj, field) for field in EQUIPMENT_ENRICHMENT_FIELDS}
        candidate = normalize_object_attrs(
            {
                "background": item.background,
                "specialty": item.specialty,
                "weakness": item.weakness,
            }
        )
        updated_fields: list[str] = []
        for field in EQUIPMENT_ENRICHMENT_FIELDS:
            current = getattr(obj, field)
            if overwrite or current in (None, ""):
                next_value = candidate[field]
                if current != next_value:
                    setattr(obj, field, next_value)
                    updated_fields.append(field)
        if not updated_fields:
            continue
        db.add(obj)
        after = {field: getattr(obj, field) for field in EQUIPMENT_ENRICHMENT_FIELDS}
        change = EquipmentEnrichmentChange(
            object_id=int(obj.id),
            name=obj.name,
            before=before,
            after=after,
            updated_fields=updated_fields,
            source=source,
        )
        changes.append(change)
        db.add(
            AdminAudit(
                admin_user_id=audit_admin_user_id,
                action=EQUIPMENT_ENRICHMENT_AUDIT_ACTION,
                target=f"object:{obj.id}",
                detail_json=json.dumps(
                    {
                        **asdict(change),
                        "raw_response": raw_response,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            )
        )
    return changes


async def enrich_equipment_objects(
    db: Session,
    objects: list[GameObject],
    *,
    source: str,
    overwrite: bool = False,
    audit_admin_user_id: int | None = None,
) -> list[EquipmentEnrichmentChange]:
    targets = [obj for obj in objects if obj.type == "equipment" and (overwrite or equipment_needs_enrichment(obj))]
    if not targets:
        return []
    timed = await generate_equipment_enrichment(
        targets,
        user_id=audit_admin_user_id,
        source="admin" if audit_admin_user_id is not None else "task",
        context={
            "trigger": source,
            "overwrite": overwrite,
            "object_ids": [int(obj.id) for obj in targets],
        },
    )
    assert isinstance(timed.data, LLMEquipmentEnrichmentResult)
    changes = apply_equipment_enrichment_result(
        db,
        targets,
        timed.data,
        source=source,
        raw_response=timed.raw,
        overwrite=overwrite,
        audit_admin_user_id=audit_admin_user_id,
    )
    if changes:
        log_event(
            logging.INFO,
            "equipment.enriched",
            source=source,
            object_ids=[change.object_id for change in changes],
            changed_count=len(changes),
        )
    return changes


def changes_report(changes: list[EquipmentEnrichmentChange]) -> list[dict[str, Any]]:
    return [asdict(change) for change in changes]
