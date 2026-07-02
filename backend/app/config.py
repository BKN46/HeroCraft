from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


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


@dataclass(frozen=True)
class Settings:
    app_name: str = "HeroCraft"
    database_url: str = os.getenv(
        "HEROCRAFT_DATABASE_URL",
        f"sqlite:///{ROOT_DIR / 'data' / 'herocraft.db'}",
    )
    secret_key: str = os.getenv("HEROCRAFT_SECRET_KEY", "dev-change-me")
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
    llm_mock: bool = _bool_env("HEROCRAFT_LLM_MOCK", not bool(os.getenv("DEEPSEEK_API_KEY")))
    token_ttl_seconds: int = int(os.getenv("HEROCRAFT_TOKEN_TTL_SECONDS", "604800"))
    admin_login: str = os.getenv("HEROCRAFT_ADMIN_LOGIN", "admin")
    admin_password: str = os.getenv("HEROCRAFT_ADMIN_PASSWORD", "")
    admin_nickname: str = os.getenv("HEROCRAFT_ADMIN_NICKNAME", "管理员")
    background_tasks_enabled: bool = _bool_env("HEROCRAFT_BACKGROUND_TASKS_ENABLED", True)
    leaderboard_refresh_interval_seconds: int = max(
        1,
        _int_env("HEROCRAFT_LEADERBOARD_REFRESH_INTERVAL_SECONDS", 600),
    )
    season_maintenance_interval_seconds: int = max(
        1,
        _int_env("HEROCRAFT_SEASON_MAINTENANCE_INTERVAL_SECONDS", 3600),
    )
    consistency_check_interval_seconds: int = max(
        1,
        _int_env("HEROCRAFT_CONSISTENCY_CHECK_INTERVAL_SECONDS", 1800),
    )


settings = Settings()
