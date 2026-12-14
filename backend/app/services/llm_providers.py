from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import LLMProviderProfile, LLMProviderSetting


LLM_PROVIDER_SETTING_KEY = "primary"
DEFAULT_DIAMONDS_PER_MILLION_TOKENS = 9_000
MAX_DIAMONDS_PER_MILLION_TOKENS = 1_000_000
RESERVED_LLM_REQUEST_PARAMETERS = frozenset({"model", "messages", "response_format", "stream"})
LLMProviderName = Literal["deepseek", "qwen", "zhipu"]
SUPPORTED_LLM_PROVIDERS: tuple[LLMProviderName, ...] = ("deepseek", "qwen", "zhipu")


@dataclass(frozen=True)
class LLMProviderConfig:
    name: LLMProviderName
    label: str
    model: str
    chat_completions_url: str
    api_key: str
    configured: bool
    extra_body: dict[str, Any]
    request_parameters: dict[str, Any] = field(default_factory=dict)
    diamonds_per_million_tokens: int = DEFAULT_DIAMONDS_PER_MILLION_TOKENS

    def headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers


def _provider_name(value: str | None) -> LLMProviderName:
    normalized = (value or "").strip().lower()
    if normalized == "qwen":
        return "qwen"
    if normalized == "zhipu":
        return "zhipu"
    return "deepseek"


_active_provider: LLMProviderName = _provider_name(settings.llm_default_provider)
_runtime_profiles: dict[LLMProviderName, tuple[str, dict[str, Any], int]] = {}


def validate_request_parameters(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("调用参数必须是 JSON 对象")
    invalid_keys = sorted(str(key) for key in value if key in RESERVED_LLM_REQUEST_PARAMETERS)
    if invalid_keys:
        raise ValueError(f"调用参数不能覆盖核心字段：{', '.join(invalid_keys)}")
    if any(not isinstance(key, str) or not key.strip() for key in value):
        raise ValueError("调用参数键必须是非空字符串")
    try:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("调用参数必须是有效 JSON") from exc
    if len(encoded) > 8_000:
        raise ValueError("调用参数不能超过 8000 字符")
    return json.loads(encoded)


def _profile_values(row: LLMProviderProfile) -> tuple[str, dict[str, Any], int]:
    try:
        raw_parameters = json.loads(row.request_parameters_json or "{}")
        parameters = validate_request_parameters(raw_parameters)
    except (json.JSONDecodeError, ValueError):
        parameters = {}
    rate = max(0, min(MAX_DIAMONDS_PER_MILLION_TOKENS, int(row.diamonds_per_million_tokens or 0)))
    return row.model.strip(), parameters, rate


def activate_runtime_provider_profile(row: LLMProviderProfile) -> None:
    name = _provider_name(row.provider)
    _runtime_profiles[name] = _profile_values(row)


def _apply_runtime_profile(provider: LLMProviderConfig) -> LLMProviderConfig:
    profile = _runtime_profiles.get(provider.name)
    if profile is None:
        return provider
    model, request_parameters, rate = profile
    return LLMProviderConfig(
        name=provider.name,
        label=provider.label,
        model=model or provider.model,
        chat_completions_url=provider.chat_completions_url,
        api_key=provider.api_key,
        configured=provider.configured,
        extra_body=provider.extra_body,
        request_parameters=request_parameters,
        diamonds_per_million_tokens=rate,
    )


def active_provider_name() -> LLMProviderName:
    return _active_provider


def activate_runtime_provider(provider: str) -> LLMProviderName:
    global _active_provider
    _active_provider = _provider_name(provider)
    return _active_provider


def _chat_completions_url(base_url: str) -> str:
    normalized = base_url.rstrip("/")
    if normalized.endswith("/chat/completions"):
        return normalized
    return f"{normalized}/chat/completions" if normalized else ""


def provider_config(
    provider: str | None = None,
    *,
    wish_lamp: bool = False,
    config: Any = settings,
) -> LLMProviderConfig:
    name = _provider_name(provider or active_provider_name())
    if name == "qwen":
        url = str(getattr(config, "qwen_chat_completions_url", "") or "").strip()
        return _apply_runtime_profile(LLMProviderConfig(
            name="qwen",
            label="自部署 Qwen",
            model=str(getattr(config, "qwen_model", "qwen38") or "qwen38"),
            chat_completions_url=url,
            api_key=str(getattr(config, "qwen_api_key", "") or ""),
            configured=bool(url),
            extra_body={"enable_thinking": False},
            request_parameters={},
            diamonds_per_million_tokens=DEFAULT_DIAMONDS_PER_MILLION_TOKENS,
        ))
    if name == "zhipu":
        url = str(getattr(config, "zhipu_chat_completions_url", "") or "").strip()
        api_key = str(getattr(config, "zhipu_api_key", "") or "")
        return _apply_runtime_profile(LLMProviderConfig(
            name="zhipu",
            label="智谱 GLM",
            model=str(getattr(config, "zhipu_model", "glm-5.3-flash") or "glm-5.3-flash"),
            chat_completions_url=url,
            api_key=api_key,
            configured=bool(url and api_key),
            extra_body={},
            request_parameters={},
            diamonds_per_million_tokens=DEFAULT_DIAMONDS_PER_MILLION_TOKENS,
        ))
    base_url = str(getattr(config, "deepseek_base_url", "https://api.deepseek.com") or "")
    api_key = str(getattr(config, "deepseek_api_key", "") or "")
    standard_model = str(getattr(config, "llm_model", "deepseek-v4-pro") or "deepseek-v4-pro")
    wish_model = str(getattr(config, "wish_lamp_llm_model", standard_model) or standard_model)
    return _apply_runtime_profile(LLMProviderConfig(
        name="deepseek",
        label="DeepSeek",
        model=wish_model if wish_lamp else standard_model,
        chat_completions_url=_chat_completions_url(base_url),
        api_key=api_key,
        configured=bool(base_url and api_key),
        extra_body={},
        request_parameters={},
        diamonds_per_million_tokens=DEFAULT_DIAMONDS_PER_MILLION_TOKENS,
    ))


def provider_name_for_model(model: str, *, config: Any = settings) -> LLMProviderName:
    for name in SUPPORTED_LLM_PROVIDERS:
        if provider_config(name, config=config).model == model:
            return name
    return "deepseek"


def initialize_llm_provider(db: Session, *, config: Any = settings) -> LLMProviderName:
    _runtime_profiles.clear()
    for profile in db.scalars(select(LLMProviderProfile)).all():
        if profile.provider in SUPPORTED_LLM_PROVIDERS:
            activate_runtime_provider_profile(profile)
    row = db.get(LLMProviderSetting, LLM_PROVIDER_SETTING_KEY)
    if row is None:
        row = LLMProviderSetting(
            key=LLM_PROVIDER_SETTING_KEY,
            provider=_provider_name(getattr(config, "llm_default_provider", "deepseek")),
        )
        db.add(row)
        db.flush()
    return activate_runtime_provider(row.provider)


def configured_provider_options(*, config: Any = settings) -> list[LLMProviderConfig]:
    return [provider_config(name, config=config) for name in SUPPORTED_LLM_PROVIDERS]


def set_persisted_provider(
    db: Session,
    provider: str,
    *,
    updated_by_user_id: int,
    config: Any = settings,
) -> LLMProviderSetting:
    name = _provider_name(provider)
    if provider.strip().lower() not in SUPPORTED_LLM_PROVIDERS:
        raise ValueError("不支持的 LLM 供应商")
    selected = provider_config(name, config=config)
    if not selected.configured and not bool(getattr(config, "llm_mock", False)):
        raise ValueError(f"{selected.label} 尚未完成服务端配置")
    row = db.get(LLMProviderSetting, LLM_PROVIDER_SETTING_KEY)
    if row is None:
        row = LLMProviderSetting(key=LLM_PROVIDER_SETTING_KEY, provider=name)
        db.add(row)
    row.provider = name
    row.updated_by_user_id = updated_by_user_id
    db.flush()
    return row


def set_persisted_provider_profile(
    db: Session,
    provider: str,
    *,
    model: str,
    request_parameters: dict[str, Any],
    diamonds_per_million_tokens: int,
    updated_by_user_id: int,
) -> LLMProviderProfile:
    normalized = provider.strip().lower()
    if normalized not in SUPPORTED_LLM_PROVIDERS:
        raise ValueError("不支持的 LLM 供应商")
    name = _provider_name(normalized)
    normalized_model = model.strip()
    if not normalized_model or len(normalized_model) > 120:
        raise ValueError("模型名称必须为 1 到 120 个字符")
    parameters = validate_request_parameters(request_parameters)
    rate = int(diamonds_per_million_tokens)
    if not 0 <= rate <= MAX_DIAMONDS_PER_MILLION_TOKENS:
        raise ValueError(f"每百万 token 钻石比例必须在 0 到 {MAX_DIAMONDS_PER_MILLION_TOKENS} 之间")
    row = db.get(LLMProviderProfile, name)
    if row is None:
        row = LLMProviderProfile(provider=name, model=normalized_model)
        db.add(row)
    row.model = normalized_model
    row.request_parameters_json = json.dumps(parameters, ensure_ascii=False, sort_keys=True)
    row.diamonds_per_million_tokens = rate
    row.updated_by_user_id = updated_by_user_id
    db.flush()
    return row
