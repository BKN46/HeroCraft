from __future__ import annotations

import asyncio
import base64
import json
import logging
import secrets
import time
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import Any, Iterator

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import AdminAudit, Battle, BattleImageGeneration, User, utcnow
from .llm import (
    DEFAULT_BATTLE_IMAGE_STYLE_PROMPT,
    LLMBattleImagePromptResult,
    generate_battle_image_prompt,
    llm_failure_public_message,
)
from .metrics import increment, observe
from .runtime_logging import log_event, log_exception_event


BATTLE_IMAGE_COST_DIAMONDS = 500
BATTLE_IMAGE_PROVIDER = "volcengine_ark"
BATTLE_IMAGE_OUTPUT_SIZE = (1200, 800)

_generation_locks: dict[tuple[int, int], Lock] = {}
_generation_locks_guard = Lock()


class BattleImageProviderError(RuntimeError):
    def __init__(self, public_detail: str) -> None:
        super().__init__(public_detail)
        self.public_detail = public_detail


@contextmanager
def _generation_lock(battle_id: int, user_id: int) -> Iterator[None]:
    key = (battle_id, user_id)
    with _generation_locks_guard:
        lock = _generation_locks.setdefault(key, Lock())
    lock.acquire()
    try:
        yield
    finally:
        lock.release()


def _audit(db: Session, action: str, target: str, detail: dict[str, Any]) -> None:
    db.add(
        AdminAudit(
            admin_user_id=None,
            action=action,
            target=target,
            detail_json=json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str),
        )
    )


def require_battle_participant(battle: Battle | None, user_id: int) -> Battle:
    if battle is None or user_id not in {battle.attacker_id, battle.defender_id}:
        raise HTTPException(status_code=404, detail="战斗不存在")
    return battle


def battle_image_url(image_token: str) -> str:
    return f"/api/battle-images/{image_token}.webp"


def battle_image_storage_dir() -> Path:
    output_dir = Path(settings.battle_image_storage_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def battle_image_file_path(image_token: str) -> Path:
    if not image_token or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in image_token):
        raise ValueError("invalid battle image token")
    return battle_image_storage_dir() / f"{image_token}.webp"


def battle_image_generation_payload(row: BattleImageGeneration | None) -> dict[str, Any] | None:
    if row is None:
        return None
    has_image = bool(row.image_token)
    return {
        "status": row.status,
        "has_image": has_image,
        "image_url": battle_image_url(row.image_token) if row.image_token else None,
        "image_version": int(row.image_version or 0),
        "cost_diamonds": BATTLE_IMAGE_COST_DIAMONDS,
        "last_error": row.last_error,
        "pending_started_at": row.pending_started_at,
        "generated_at": row.generated_at,
    }


def get_battle_image_generation(db: Session, battle_id: int, user_id: int) -> BattleImageGeneration | None:
    return db.scalar(
        select(BattleImageGeneration).where(
            BattleImageGeneration.battle_id == battle_id,
            BattleImageGeneration.user_id == user_id,
        )
    )


def battle_image_generation_map(
    db: Session,
    battle_ids: list[int],
    user_id: int,
) -> dict[int, BattleImageGeneration]:
    if not battle_ids:
        return {}
    rows = db.scalars(
        select(BattleImageGeneration).where(
            BattleImageGeneration.battle_id.in_(battle_ids),
            BattleImageGeneration.user_id == user_id,
        )
    ).all()
    return {int(row.battle_id): row for row in rows}


def start_battle_image_generation(
    db: Session,
    battle: Battle,
    user: User,
    request_token: str,
    style_prompt: str | None = None,
) -> tuple[BattleImageGeneration, int, bool]:
    require_battle_participant(battle, user.id)
    with _generation_lock(battle.id, user.id):
        fresh_user = db.scalar(select(User).where(User.id == user.id).with_for_update())
        if fresh_user is None:
            raise HTTPException(status_code=401, detail="登录状态已失效")
        duplicate = db.scalar(
            select(BattleImageGeneration).where(BattleImageGeneration.request_token == request_token).with_for_update()
        )
        if duplicate is not None:
            if duplicate.battle_id != battle.id or duplicate.user_id != user.id:
                raise HTTPException(status_code=409, detail="图片生成请求标识已被使用")
            return duplicate, int(fresh_user.diamonds), False

        row = db.scalar(
            select(BattleImageGeneration)
            .where(
                BattleImageGeneration.battle_id == battle.id,
                BattleImageGeneration.user_id == user.id,
            )
            .with_for_update()
        )
        if row is not None and row.status == "pending":
            raise HTTPException(status_code=409, detail="这条战斗记录的图片正在生成中")
        if fresh_user.diamonds < BATTLE_IMAGE_COST_DIAMONDS:
            raise HTTPException(status_code=400, detail="钻石不足，生成战斗图片需要 500 钻石")

        now = utcnow()
        diamonds_before = int(fresh_user.diamonds)
        fresh_user.diamonds -= BATTLE_IMAGE_COST_DIAMONDS
        if row is None:
            row = BattleImageGeneration(
                battle_id=battle.id,
                user_id=user.id,
                request_token=request_token,
                created_at=now,
                updated_at=now,
            )
            db.add(row)
        row.status = "pending"
        row.request_token = request_token
        row.charge_reserved = True
        row.cost_diamonds = BATTLE_IMAGE_COST_DIAMONDS
        row.style_prompt = (style_prompt or "").strip() or DEFAULT_BATTLE_IMAGE_STYLE_PROMPT
        row.provider = BATTLE_IMAGE_PROVIDER
        row.model = settings.battle_image_model
        row.last_error = None
        row.pending_started_at = now
        row.updated_at = now
        _audit(
            db,
            "battle_image_generation_reserved",
            f"battle:{battle.id}:user:{user.id}",
            {
                "battle_id": battle.id,
                "user_id": user.id,
                "request_token": request_token,
                "cost_diamonds": BATTLE_IMAGE_COST_DIAMONDS,
                "diamonds_before": diamonds_before,
                "diamonds_after": int(fresh_user.diamonds),
                "repaint": bool(row.image_token),
                "style_prompt_length": len(row.style_prompt),
            },
        )
        db.commit()
        db.refresh(row)
        increment("battle_image.generations.reserved")
        return row, int(fresh_user.diamonds), True


def _json_object(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def battle_image_prompt_payload(battle: Battle) -> dict[str, Any]:
    return {
        "id": battle.id,
        "mode": battle.mode,
        "battle_type": battle.battle_type,
        "scene": _json_object(battle.scene_snapshot_json),
        "environment": battle.environment,
        "weather": battle.weather,
        "winner_user_id": battle.winner_user_id,
        "summary": battle.summary,
        "attacker_id": battle.attacker_id,
        "defender_id": battle.defender_id,
        "attacker_snapshot": _json_object(battle.attacker_snapshot),
        "defender_snapshot": _json_object(battle.defender_snapshot),
    }


def _extract_image_bytes(payload: dict[str, Any], client: httpx.Client) -> bytes:
    data = payload.get("data")
    if isinstance(data, list) and data and isinstance(data[0], dict):
        first = data[0]
        b64_json = first.get("b64_json")
        if isinstance(b64_json, str) and b64_json:
            try:
                return base64.b64decode(b64_json, validate=True)
            except ValueError as exc:
                raise BattleImageProviderError("图片服务返回了无效数据，本次钻石已退回") from exc
        url = first.get("url")
        if isinstance(url, str) and url:
            response = client.get(url, timeout=60)
            response.raise_for_status()
            return response.content
    raise BattleImageProviderError("图片服务没有返回有效图片，本次钻石已退回")


def _mock_image_bytes() -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", BATTLE_IMAGE_OUTPUT_SIZE, (229, 235, 219))
    draw = ImageDraw.Draw(image)
    draw.polygon([(0, 0), (720, 0), (510, 800), (0, 800)], fill=(36, 112, 91))
    draw.polygon([(1200, 0), (700, 0), (590, 800), (1200, 800)], fill=(208, 83, 66))
    draw.ellipse((470, 260, 730, 520), fill=(246, 193, 74), outline=(255, 250, 232), width=18)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def request_battle_image_bytes(prompt: str) -> bytes:
    start = time.perf_counter()
    increment("battle_image.provider.calls")
    if settings.battle_image_mock:
        result = _mock_image_bytes()
        observe("battle_image.provider_ms", int((time.perf_counter() - start) * 1000))
        increment("battle_image.provider.successes")
        return result
    if not settings.battle_image_api_key:
        raise BattleImageProviderError("图片服务暂未配置，本次钻石已退回")

    request_body = {
        "model": settings.battle_image_model,
        "prompt": prompt,
        "size": settings.battle_image_size,
        "response_format": "b64_json",
    }
    headers = {"Authorization": f"Bearer {settings.battle_image_api_key}"}
    try:
        with httpx.Client(timeout=180) as client:
            response = client.post(settings.battle_image_api_url, headers=headers, json=request_body)
            if response.status_code >= 400:
                increment("battle_image.provider.rejections")
                raise BattleImageProviderError("图片服务拒绝了这次画面，本次钻石已退回")
            payload = response.json()
            image_bytes = _extract_image_bytes(payload, client)
    except BattleImageProviderError:
        raise
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        increment("battle_image.provider.failures")
        raise BattleImageProviderError("图片服务暂时不可用，本次钻石已退回") from exc
    finally:
        observe("battle_image.provider_ms", int((time.perf_counter() - start) * 1000))
    increment("battle_image.provider.successes")
    return image_bytes


def normalize_battle_image_webp(image_bytes: bytes) -> bytes:
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            image = ImageOps.exif_transpose(source).convert("RGB")
            fitted = ImageOps.fit(
                image,
                BATTLE_IMAGE_OUTPUT_SIZE,
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            output = BytesIO()
            fitted.save(output, format="WEBP", quality=88, method=6)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise BattleImageProviderError("图片服务返回了损坏的图片，本次钻石已退回") from exc


def _atomic_write_image(image_token: str, image_bytes: bytes) -> Path:
    path = battle_image_file_path(image_token)
    temp_path = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        temp_path.write_bytes(image_bytes)
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)
    return path


def _remove_image(image_token: str | None) -> None:
    if not image_token:
        return
    try:
        battle_image_file_path(image_token).unlink(missing_ok=True)
    except OSError as exc:
        log_exception_event("battle_image.file_cleanup_failed", exc, image_token=image_token)


def _refund_failed_generation(generation_id: int, request_token: str, detail: str, exc: BaseException) -> None:
    with SessionLocal() as db:
        row = db.scalar(
            select(BattleImageGeneration)
            .where(BattleImageGeneration.id == generation_id)
            .with_for_update()
        )
        if row is None or row.status != "pending" or row.request_token != request_token:
            return
        user = db.scalar(select(User).where(User.id == row.user_id).with_for_update())
        refunded = False
        diamonds_after = None
        if row.charge_reserved and user is not None:
            user.diamonds += int(row.cost_diamonds or BATTLE_IMAGE_COST_DIAMONDS)
            diamonds_after = int(user.diamonds)
            refunded = True
        row.charge_reserved = False
        row.status = "ready" if row.image_token else "failed"
        row.last_error = detail[:240]
        row.pending_started_at = None
        row.updated_at = utcnow()
        _audit(
            db,
            "battle_image_generation_refunded",
            f"battle:{row.battle_id}:user:{row.user_id}",
            {
                "battle_id": row.battle_id,
                "user_id": row.user_id,
                "request_token": request_token,
                "cost_diamonds": int(row.cost_diamonds),
                "refunded": refunded,
                "diamonds_after": diamonds_after,
                "error_type": type(exc).__name__,
            },
        )
        db.commit()
    increment("battle_image.generations.failures")
    if refunded:
        increment("battle_image.generations.refunds")
    log_exception_event(
        "battle_image.generation_failed",
        exc,
        generation_id=generation_id,
        detail=detail,
    )


async def run_battle_image_generation(generation_id: int, request_token: str) -> None:
    started = time.perf_counter()
    new_image_token: str | None = None
    try:
        with SessionLocal() as db:
            row = db.get(BattleImageGeneration, generation_id)
            if row is None or row.status != "pending" or row.request_token != request_token:
                return
            battle = db.get(Battle, row.battle_id)
            if battle is None:
                raise BattleImageProviderError("战斗记录已不存在，本次钻石已退回")
            user_id = int(row.user_id)
            style_prompt = row.style_prompt or DEFAULT_BATTLE_IMAGE_STYLE_PROMPT
            battle_payload = battle_image_prompt_payload(battle)

        timed = await generate_battle_image_prompt(
            battle_payload,
            style_prompt,
            user_id=user_id,
            source="player",
            context={"generation_id": generation_id},
        )
        assert isinstance(timed.data, LLMBattleImagePromptResult)
        prompt_text = timed.data.visual_prompt
        raw_image = await asyncio.to_thread(request_battle_image_bytes, prompt_text)
        webp_image = await asyncio.to_thread(normalize_battle_image_webp, raw_image)
        new_image_token = secrets.token_urlsafe(24)
        await asyncio.to_thread(_atomic_write_image, new_image_token, webp_image)

        old_image_token: str | None = None
        with SessionLocal() as db:
            row = db.scalar(
                select(BattleImageGeneration)
                .where(BattleImageGeneration.id == generation_id)
                .with_for_update()
            )
            if row is None or row.status != "pending" or row.request_token != request_token:
                _remove_image(new_image_token)
                return
            old_image_token = row.image_token
            row.status = "ready"
            row.charge_reserved = False
            row.image_token = new_image_token
            row.image_version = int(row.image_version or 0) + 1
            row.prompt_text = prompt_text
            row.prompt_llm_raw_response = timed.raw
            row.provider = BATTLE_IMAGE_PROVIDER
            row.model = settings.battle_image_model
            row.last_error = None
            row.pending_started_at = None
            row.generated_at = utcnow()
            row.updated_at = row.generated_at
            _audit(
                db,
                "battle_image_generation_success",
                f"battle:{row.battle_id}:user:{row.user_id}",
                {
                    "battle_id": row.battle_id,
                    "user_id": row.user_id,
                    "request_token": request_token,
                    "cost_diamonds": int(row.cost_diamonds),
                    "image_version": row.image_version,
                    "model": row.model,
                    "prompt_llm_latency_ms": timed.latency_ms,
                    "generation_latency_ms": int((time.perf_counter() - started) * 1000),
                },
            )
            db.commit()
        if old_image_token and old_image_token != new_image_token:
            await asyncio.to_thread(_remove_image, old_image_token)
        increment("battle_image.generations.successes")
        observe("battle_image.generation_ms", int((time.perf_counter() - started) * 1000))
        log_event(
            logging.INFO,
            "battle_image.generation_success",
            generation_id=generation_id,
            image_version=row.image_version,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    except BattleImageProviderError as exc:
        if new_image_token:
            _remove_image(new_image_token)
        _refund_failed_generation(generation_id, request_token, exc.public_detail, exc)
    except Exception as exc:
        if new_image_token:
            _remove_image(new_image_token)
        _refund_failed_generation(
            generation_id,
            request_token,
            llm_failure_public_message(exc, "战斗图片生成失败，本次钻石已退回"),
            exc,
        )


def recover_pending_battle_image_generations(db: Session) -> int:
    rows = db.scalars(
        select(BattleImageGeneration).where(BattleImageGeneration.status == "pending")
    ).all()
    recovered = 0
    for row in rows:
        user = db.get(User, row.user_id)
        refunded = False
        if row.charge_reserved and user is not None:
            user.diamonds += int(row.cost_diamonds or BATTLE_IMAGE_COST_DIAMONDS)
            refunded = True
        row.charge_reserved = False
        row.status = "ready" if row.image_token else "failed"
        row.last_error = "服务重启中断了图片生成，500 钻石已退回" if refunded else "服务重启中断了图片生成"
        row.pending_started_at = None
        row.updated_at = utcnow()
        _audit(
            db,
            "battle_image_generation_recovered",
            f"battle:{row.battle_id}:user:{row.user_id}",
            {
                "battle_id": row.battle_id,
                "user_id": row.user_id,
                "request_token": row.request_token,
                "refunded": refunded,
                "diamonds_after": int(user.diamonds) if user is not None else None,
            },
        )
        recovered += 1
    if recovered:
        db.commit()
        increment("battle_image.generations.recovered", recovered)
        log_event(logging.WARNING, "battle_image.pending_recovered", count=recovered)
    return recovered
