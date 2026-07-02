from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Loadout, User
from ..schemas import BattleMode, LoadoutOut, LoadoutSaveRequest
from ..security import get_current_user
from ..services.battle import validate_loadout_data

router = APIRouter(prefix="/loadouts", tags=["loadouts"])


def loadout_out(loadout: Loadout, mode: BattleMode) -> LoadoutOut:
    data = json.loads(loadout.data_json) if loadout else {"members": []}
    return LoadoutOut(mode=mode, members=data["members"], updated_at=loadout.updated_at if loadout else None)


@router.get("", response_model=list[LoadoutOut])
def get_loadouts(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[LoadoutOut]:
    rows = {item.mode: item for item in db.scalars(select(Loadout).where(Loadout.user_id == user.id)).all()}
    result = []
    for mode in ("solo", "team"):
        loadout = rows.get(mode)
        if loadout:
            result.append(loadout_out(loadout, mode))  # type: ignore[arg-type]
        else:
            result.append(LoadoutOut(mode=mode, members=[]))  # type: ignore[arg-type]
    return result


@router.put("/{mode}", response_model=LoadoutOut)
def save_loadout(
    mode: BattleMode,
    payload: LoadoutSaveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LoadoutOut:
    members = [member.model_dump() for member in payload.members]
    validate_loadout_data(db, user, mode, members)
    loadout = db.scalar(select(Loadout).where(Loadout.user_id == user.id, Loadout.mode == mode))
    if not loadout:
        loadout = Loadout(user_id=user.id, mode=mode, data_json="")
        db.add(loadout)
    loadout.data_json = json.dumps({"members": members}, ensure_ascii=False)
    db.commit()
    db.refresh(loadout)
    return loadout_out(loadout, mode)

