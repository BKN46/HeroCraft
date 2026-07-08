from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import PlayerDiscovery, User
from ..schemas import WishLampRequest, WishLampResponse
from ..security import get_current_user
from ..services.wishing_lamp import make_wish
from .objects import object_category_ids, object_out

router = APIRouter(prefix="/wishing-lamp", tags=["wishing-lamp"])


@router.post("/wish", response_model=WishLampResponse)
async def wish(
    payload: WishLampRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WishLampResponse:
    user_id = user.id
    result = await make_wish(db, user, payload.wish)
    obj = result["object"]
    discovery = db.execute(
        select(PlayerDiscovery.discovered_at, PlayerDiscovery.method).where(
            PlayerDiscovery.user_id == user_id,
            PlayerDiscovery.object_id == obj.id,
        )
    ).one_or_none()
    return WishLampResponse(
        object=object_out(
            obj,
            discovered_at=discovery[0] if discovery else None,
            discovery_method=discovery[1] if discovery else None,
            viewer_user_id=user_id,
            category_ids=object_category_ids(db, user_id, obj.id),
        ),
        cost_wish_points=result["cost_wish_points"],
        wish_points=result["wish_points"],
        first_discovery=result["first_discovery"],
        twist_note=result["twist_note"],
    )
