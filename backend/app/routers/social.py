from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import FriendRequest, Friendship, Message, User
from ..schemas import FriendOut, FriendRequestAction, FriendRequestCreate, FriendSearchResult, MessageOut, MessageReadResponse
from ..security import get_current_user
from ..services.battle import are_friends, elo_ratings_payload, friend_count

router = APIRouter(tags=["social"])


def _friendship_pair(a_id: int, b_id: int) -> tuple[int, int]:
    return tuple(sorted((a_id, b_id)))  # type: ignore[return-value]


@router.get("/friends/search", response_model=list[FriendSearchResult])
def search_users(
    q: str = Query(min_length=1, max_length=40),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[FriendSearchResult]:
    rows = db.scalars(
        select(User)
        .where(User.id != user.id, User.nickname.like(f"%{q.strip()}%"))
        .order_by(User.nickname)
        .limit(20)
    ).all()
    return [FriendSearchResult(id=item.id, nickname=item.nickname) for item in rows]


@router.get("/friends", response_model=list[FriendOut])
def list_friends(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[FriendOut]:
    links = db.scalars(
        select(Friendship).where(or_(Friendship.user_a_id == user.id, Friendship.user_b_id == user.id))
    ).all()
    friend_ids = [link.user_b_id if link.user_a_id == user.id else link.user_a_id for link in links]
    if not friend_ids:
        return []
    friends = db.scalars(select(User).where(User.id.in_(friend_ids)).order_by(User.nickname)).all()
    return [
        FriendOut(
            id=item.id,
            nickname=item.nickname,
            solo_elo=item.solo_elo,
            team_elo=item.team_elo,
            elo_ratings=elo_ratings_payload(item),
        )
        for item in friends
    ]


@router.post("/friends/requests")
def send_friend_request(
    payload: FriendRequestCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    if payload.to_user_id == user.id:
        raise HTTPException(status_code=400, detail="不能添加自己为好友")
    target = db.get(User, payload.to_user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    if are_friends(db, user.id, target.id):
        raise HTTPException(status_code=409, detail="已经是好友")
    if friend_count(db, user.id) >= 30 or friend_count(db, target.id) >= 30:
        raise HTTPException(status_code=400, detail="好友数量已达上限")
    existing = db.scalar(
        select(FriendRequest).where(
            FriendRequest.status == "pending",
            or_(
                and_(FriendRequest.from_user_id == user.id, FriendRequest.to_user_id == target.id),
                and_(FriendRequest.from_user_id == target.id, FriendRequest.to_user_id == user.id),
            ),
        )
    )
    if existing:
        raise HTTPException(status_code=409, detail="已有待处理好友申请")
    request = FriendRequest(from_user_id=user.id, to_user_id=target.id)
    db.add(request)
    db.add(Message(user_id=target.id, kind="friend", title="新的好友申请", body=f"{user.nickname} 请求添加你为好友"))
    db.commit()
    db.refresh(request)
    return {"request_id": request.id}


@router.get("/friends/requests")
def incoming_requests(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.execute(
        select(FriendRequest, User)
        .join(User, User.id == FriendRequest.from_user_id)
        .where(FriendRequest.to_user_id == user.id, FriendRequest.status == "pending")
        .order_by(FriendRequest.id.desc())
    ).all()
    return [{"id": req.id, "from_user_id": sender.id, "from_nickname": sender.nickname} for req, sender in rows]


@router.post("/friends/requests/accept")
def accept_request(
    payload: FriendRequestAction,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    request = db.get(FriendRequest, payload.request_id)
    if not request or request.to_user_id != user.id or request.status != "pending":
        raise HTTPException(status_code=404, detail="好友申请不存在")
    if friend_count(db, request.from_user_id) >= 30 or friend_count(db, request.to_user_id) >= 30:
        raise HTTPException(status_code=400, detail="好友数量已达上限")
    low, high = _friendship_pair(request.from_user_id, request.to_user_id)
    if not are_friends(db, low, high):
        db.add(Friendship(user_a_id=low, user_b_id=high))
    request.status = "accepted"
    db.add(Message(user_id=request.from_user_id, kind="friend", title="好友申请已通过", body=f"{user.nickname} 已成为你的好友"))
    db.commit()
    return {"ok": True}


@router.post("/friends/requests/reject")
def reject_request(
    payload: FriendRequestAction,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    request = db.get(FriendRequest, payload.request_id)
    if not request or request.to_user_id != user.id or request.status != "pending":
        raise HTTPException(status_code=404, detail="好友申请不存在")
    request.status = "rejected"
    db.commit()
    return {"ok": True}


@router.delete("/friends/{friend_id}")
def delete_friend(
    friend_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    low, high = _friendship_pair(user.id, friend_id)
    link = db.scalar(select(Friendship).where(Friendship.user_a_id == low, Friendship.user_b_id == high))
    if link:
        db.delete(link)
        db.commit()
    return {"ok": True}


@router.get("/messages", response_model=list[MessageOut])
def messages(
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MessageOut]:
    rows = db.scalars(select(Message).where(Message.user_id == user.id).order_by(Message.id.desc()).limit(limit)).all()
    return [
        MessageOut(
            id=item.id,
            kind=item.kind,
            title=item.title,
            body=item.body,
            related_battle_id=item.related_battle_id,
            read=item.read,
            created_at=item.created_at,
        )
        for item in rows
    ]


@router.post("/messages/{message_id}/read", response_model=MessageReadResponse)
def mark_message_read(
    message_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageReadResponse:
    message = db.get(Message, message_id)
    if not message or message.user_id != user.id:
        raise HTTPException(status_code=404, detail="消息不存在")
    message.read = True
    db.commit()
    return MessageReadResponse(ok=True)
