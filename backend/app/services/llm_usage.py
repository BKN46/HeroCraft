from __future__ import annotations

import json
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import session_scope
from ..models import LLMTokenUsageRecord
from .llm_providers import DEFAULT_DIAMONDS_PER_MILLION_TOKENS
from .metrics import increment
from .runtime_logging import log_exception_event


_request_id: ContextVar[str | None] = ContextVar("herocraft_request_id", default=None)


@dataclass(frozen=True)
class LLMTokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    raw: dict[str, Any] | None = None


def set_current_request_id(request_id: str | None) -> Token[str | None]:
    return _request_id.set(request_id)


def reset_current_request_id(token: Token[str | None]) -> None:
    _request_id.reset(token)


def current_request_id() -> str | None:
    return _request_id.get()


def _safe_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def parse_llm_usage(payload: dict[str, Any] | None) -> LLMTokenUsage | None:
    if not isinstance(payload, dict):
        return None
    raw = payload.get("usage")
    if not isinstance(raw, dict):
        return None
    prompt_tokens = _safe_int(raw.get("prompt_tokens"))
    completion_tokens = _safe_int(raw.get("completion_tokens"))
    total_tokens = _safe_int(raw.get("total_tokens"))
    if total_tokens <= 0:
        total_tokens = prompt_tokens + completion_tokens
    return LLMTokenUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        raw=raw,
    )


def zero_usage() -> LLMTokenUsage:
    return LLMTokenUsage(raw={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})


def usage_log_fields(usage: LLMTokenUsage | None) -> dict[str, int]:
    return {
        "prompt_tokens": usage.prompt_tokens if usage is not None else 0,
        "completion_tokens": usage.completion_tokens if usage is not None else 0,
        "total_tokens": usage.total_tokens if usage is not None else 0,
    }


def _json_dumps(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _trim(value: str | None, max_length: int) -> str | None:
    if value is None:
        return None
    return value[:max_length]


def record_llm_usage(
    *,
    feature: str,
    model: str,
    status: str,
    source: str = "system",
    provider: str = "deepseek",
    operation: str | None = None,
    user_id: int | None = None,
    is_mock: bool = False,
    attempt: int = 1,
    usage: LLMTokenUsage | None = None,
    diamonds_per_million_tokens: int = DEFAULT_DIAMONDS_PER_MILLION_TOKENS,
    latency_ms: int | None = None,
    error_type: str | None = None,
    error_message: str | None = None,
    context: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> None:
    if not getattr(settings, "llm_usage_recording_enabled", True):
        return
    token_usage = usage or zero_usage()
    try:
        with session_scope() as db:
            db.add(
                LLMTokenUsageRecord(
                    request_id=_trim(request_id or current_request_id(), 64),
                    user_id=user_id,
                    source=_trim(source or "system", 24) or "system",
                    feature=_trim(feature, 80) or "unknown",
                    operation=_trim(operation, 80),
                    provider=_trim(provider, 40) or "deepseek",
                    model=_trim(model, 120) or "unknown",
                    is_mock=is_mock,
                    attempt=max(1, int(attempt or 1)),
                    status=_trim(status, 32) or "unknown",
                    prompt_tokens=token_usage.prompt_tokens,
                    completion_tokens=token_usage.completion_tokens,
                    total_tokens=token_usage.total_tokens,
                    diamonds_per_million_tokens=max(0, int(diamonds_per_million_tokens or 0)),
                    raw_usage_json=_json_dumps(token_usage.raw),
                    latency_ms=latency_ms,
                    error_type=_trim(error_type, 80),
                    error_message=error_message,
                    context_json=_json_dumps(context),
                )
            )
        increment("llm.usage.records")
        if token_usage.total_tokens:
            increment("llm.usage.total_tokens", token_usage.total_tokens)
    except Exception as exc:
        increment("llm.usage.record_failures")
        log_exception_event(
            "llm.usage_record_failed",
            exc,
            feature=feature,
            model=model,
            status=status,
        )


def token_usage_summary(db: Session) -> dict[str, Any]:
    totals = db.execute(
        select(
            func.coalesce(func.sum(LLMTokenUsageRecord.prompt_tokens), 0),
            func.coalesce(func.sum(LLMTokenUsageRecord.completion_tokens), 0),
            func.coalesce(func.sum(LLMTokenUsageRecord.total_tokens), 0),
        )
    ).one()
    by_feature = {
        str(feature): int(total or 0)
        for feature, total in db.execute(
            select(
                LLMTokenUsageRecord.feature,
                func.coalesce(func.sum(LLMTokenUsageRecord.total_tokens), 0),
            )
            .group_by(LLMTokenUsageRecord.feature)
            .order_by(LLMTokenUsageRecord.feature.asc())
        ).all()
    }
    return {
        "prompt_tokens": int(totals[0] or 0),
        "completion_tokens": int(totals[1] or 0),
        "total_tokens": int(totals[2] or 0),
        "by_feature": by_feature,
    }


def total_tokens_for_request(
    db: Session,
    *,
    request_id: str | None,
    user_id: int,
    features: tuple[str, ...],
) -> int:
    if not request_id:
        return 0
    return int(
        db.scalar(
            select(func.coalesce(func.sum(LLMTokenUsageRecord.total_tokens), 0)).where(
                LLMTokenUsageRecord.request_id == request_id,
                LLMTokenUsageRecord.user_id == user_id,
                LLMTokenUsageRecord.feature.in_(features),
            )
        )
        or 0
    )


def usage_records_count_for_request(
    db: Session,
    *,
    request_id: str | None,
    user_id: int,
    features: tuple[str, ...],
) -> int:
    if not request_id:
        return 0
    return int(
        db.scalar(
            select(func.count(LLMTokenUsageRecord.id)).where(
                LLMTokenUsageRecord.request_id == request_id,
                LLMTokenUsageRecord.user_id == user_id,
                LLMTokenUsageRecord.feature.in_(features),
            )
        )
        or 0
    )


def diamond_numerator_for_request(
    db: Session,
    *,
    request_id: str | None,
    user_id: int,
    features: tuple[str, ...],
) -> int:
    if not request_id:
        return 0
    return int(
        db.scalar(
            select(
                func.coalesce(
                    func.sum(
                        LLMTokenUsageRecord.total_tokens
                        * LLMTokenUsageRecord.diamonds_per_million_tokens
                    ),
                    0,
                )
            ).where(
                LLMTokenUsageRecord.request_id == request_id,
                LLMTokenUsageRecord.user_id == user_id,
                LLMTokenUsageRecord.feature.in_(features),
                LLMTokenUsageRecord.status != "timeout",
            )
        )
        or 0
    )
