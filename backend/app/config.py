from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from secrets import token_urlsafe


ROOT_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT_DIR / ".env")


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _tuple_env(name: str, default: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in os.getenv(name, default).split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    app_name: str = "HeroCraft"
    database_url: str = os.getenv(
        "HEROCRAFT_DATABASE_URL",
        f"sqlite:///{ROOT_DIR / 'data' / 'herocraft.db'}",
    )
    secret_key: str = os.getenv("HEROCRAFT_SECRET_KEY") or token_urlsafe(32)
    cors_origins: tuple[str, ...] = tuple(
        origin.strip()
        for origin in os.getenv(
            "HEROCRAFT_CORS_ORIGINS",
            ",".join(
                [
                    "http://localhost:36024",
                    "http://127.0.0.1:36024",
                    "http://toogle.club:36024",
                    "https://toogle.club:36024",
                    "http://toogle.club",
                    "https://toogle.club",
                    "http://localhost:5173",
                    "http://127.0.0.1:5173",
                ]
            ),
        ).split(",")
        if origin.strip()
    )
    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    deepseek_base_url: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    llm_model: str = os.getenv("HEROCRAFT_LLM_MODEL", "deepseek-v4-pro")
    wish_lamp_llm_model: str = os.getenv("HEROCRAFT_WISH_LAMP_LLM_MODEL", "deepseek-v4-pro")
    llm_default_provider: str = os.getenv("HEROCRAFT_LLM_DEFAULT_PROVIDER", "deepseek")
    qwen_chat_completions_url: str = os.getenv("HEROCRAFT_QWEN_CHAT_COMPLETIONS_URL", "")
    qwen_api_key: str = os.getenv("HEROCRAFT_QWEN_API_KEY", "")
    qwen_model: str = os.getenv("HEROCRAFT_QWEN_MODEL", "qwen38")
    zhipu_chat_completions_url: str = os.getenv(
        "HEROCRAFT_ZHIPU_CHAT_COMPLETIONS_URL",
        "https://open.bigmodel.cn/api/paas/v4/chat/completions",
    )
    zhipu_api_key: str = os.getenv("HEROCRAFT_ZHIPU_API_KEY", "")
    zhipu_model: str = os.getenv("HEROCRAFT_ZHIPU_MODEL", "glm-5.3-flash")
    llm_mock: bool = _bool_env(
        "HEROCRAFT_LLM_MOCK",
        not bool(
            os.getenv("DEEPSEEK_API_KEY")
            or os.getenv("HEROCRAFT_QWEN_CHAT_COMPLETIONS_URL")
            or os.getenv("HEROCRAFT_ZHIPU_API_KEY")
        ),
    )
    battle_image_api_key: str = os.getenv("HEROCRAFT_BATTLE_IMAGE_API_KEY", "")
    battle_image_api_url: str = os.getenv(
        "HEROCRAFT_BATTLE_IMAGE_API_URL",
        "https://ark.cn-beijing.volces.com/api/v3/images/generations",
    )
    battle_image_model: str = os.getenv("HEROCRAFT_BATTLE_IMAGE_MODEL", "doubao-seedream-5-0-260128")
    battle_image_size: str = os.getenv("HEROCRAFT_BATTLE_IMAGE_SIZE", "2400x1600")
    battle_image_storage_dir: str = os.getenv(
        "HEROCRAFT_BATTLE_IMAGE_STORAGE_DIR",
        str(ROOT_DIR / "data" / "battle_images"),
    )
    battle_image_mock: bool = _bool_env(
        "HEROCRAFT_BATTLE_IMAGE_MOCK",
        _bool_env("HEROCRAFT_LLM_MOCK", not bool(os.getenv("DEEPSEEK_API_KEY"))),
    )
    llm_usage_recording_enabled: bool = _bool_env("HEROCRAFT_LLM_USAGE_RECORDING_ENABLED", True)
    db_pool_size: int = max(1, _int_env("HEROCRAFT_DB_POOL_SIZE", 40))
    db_max_overflow: int = max(0, _int_env("HEROCRAFT_DB_MAX_OVERFLOW", 40))
    db_pool_timeout: int = max(1, _int_env("HEROCRAFT_DB_POOL_TIMEOUT", 20))
    db_pool_recycle: int = max(1, _int_env("HEROCRAFT_DB_POOL_RECYCLE", 1800))
    db_idle_tx_timeout_ms: int = max(0, _int_env("HEROCRAFT_DB_IDLE_TX_TIMEOUT_MS", 60_000))
    db_statement_timeout_ms: int = max(0, _int_env("HEROCRAFT_DB_STATEMENT_TIMEOUT_MS", 30_000))
    object_detail_max_concurrent: int = max(1, _int_env("HEROCRAFT_OBJECT_DETAIL_MAX_CONCURRENT", 16))
    object_detail_rate_limit: int = max(1, _int_env("HEROCRAFT_OBJECT_DETAIL_RATE_LIMIT", 1))
    object_detail_rate_window_seconds: int = max(
        1,
        _int_env("HEROCRAFT_OBJECT_DETAIL_RATE_WINDOW_SECONDS", 1),
    )
    trusted_proxy_cidrs: tuple[str, ...] = _tuple_env(
        "HEROCRAFT_TRUSTED_PROXY_CIDRS",
        "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7",
    )
    token_ttl_seconds: int = int(os.getenv("HEROCRAFT_TOKEN_TTL_SECONDS", "604800"))
    admin_login: str = os.getenv("HEROCRAFT_ADMIN_LOGIN", "admin")
    admin_password: str = os.getenv("HEROCRAFT_ADMIN_PASSWORD", "")
    admin_nickname: str = os.getenv("HEROCRAFT_ADMIN_NICKNAME", "管理员")
    background_tasks_enabled: bool = _bool_env("HEROCRAFT_BACKGROUND_TASKS_ENABLED", True)
    scene_leaderboard_refresh_interval_seconds: int = max(
        1,
        _int_env(
            "HEROCRAFT_SCENE_LEADERBOARD_REFRESH_INTERVAL_SECONDS",
            _int_env("HEROCRAFT_LEADERBOARD_REFRESH_INTERVAL_SECONDS", 600),
        ),
    )
    leaderboard_refresh_interval_seconds: int = max(
        1,
        _int_env("HEROCRAFT_LEADERBOARD_REFRESH_INTERVAL_SECONDS", scene_leaderboard_refresh_interval_seconds),
    )
    season_maintenance_interval_seconds: int = max(
        1,
        _int_env("HEROCRAFT_SEASON_MAINTENANCE_INTERVAL_SECONDS", 3600),
    )
    consistency_check_interval_seconds: int = max(
        1,
        _int_env("HEROCRAFT_CONSISTENCY_CHECK_INTERVAL_SECONDS", 1800),
    )
    ranked_rematch_cooldown_seconds: int = max(
        0,
        _int_env("HEROCRAFT_RANKED_REMATCH_COOLDOWN_SECONDS", 1800),
    )
    auto_balance_enabled: bool = _bool_env("HEROCRAFT_AUTO_BALANCE_ENABLED", True)
    auto_balance_interval_seconds: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_INTERVAL_SECONDS", 21600),
    )
    auto_balance_window_seconds: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_WINDOW_SECONDS", 21600),
    )
    auto_balance_min_appearances: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_MIN_APPEARANCES", 8),
    )
    auto_balance_min_distinct_opponents: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_MIN_DISTINCT_OPPONENTS", 4),
    )
    auto_balance_win_rate_threshold: float = _float_env("HEROCRAFT_AUTO_BALANCE_WIN_RATE_THRESHOLD", 0.75)
    auto_balance_max_candidates: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_MAX_CANDIDATES", 30),
    )
    auto_balance_max_adjustments: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_MAX_ADJUSTMENTS", 10),
    )
    auto_balance_note_ttl_seconds: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_NOTE_TTL_SECONDS", 259200),
    )
    auto_balance_escalation_flags: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_ESCALATION_FLAGS", 3),
    )
    auto_balance_object_cooldown_seconds: int = max(
        1,
        _int_env("HEROCRAFT_AUTO_BALANCE_OBJECT_COOLDOWN_SECONDS", 604800),
    )
    easter_egg_objects_path: str = os.getenv(
        "HEROCRAFT_EASTER_EGG_OBJECTS_PATH",
        str(ROOT_DIR / "backend" / "app" / "data" / "easter_egg_objects.json"),
    )


settings = Settings()
