"""Centralized configuration read from environment variables.

Nothing sensitive is hard-coded. All secrets/config come from the process
environment, which docker-compose populates from `.env`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL", "sqlite:////data/voxy.db"
        )
    )
    admin_api_key: str = field(default_factory=lambda: os.getenv("ADMIN_API_KEY", ""))
    router_api_key: str = field(default_factory=lambda: os.getenv("ROUTER_API_KEY", ""))
    default_destination: str = field(
        default_factory=lambda: os.getenv("DEFAULT_DESTINATION", "PJSIP/default-endpoint")
    )
    default_fallback_destination: str = field(
        default_factory=lambda: os.getenv(
            "DEFAULT_FALLBACK_DESTINATION", "PJSIP/voicemail-endpoint"
        )
    )
    circuit_failure_threshold: int = field(
        default_factory=lambda: _env_int("CIRCUIT_FAILURE_THRESHOLD", 3)
    )
    circuit_open_seconds: int = field(
        default_factory=lambda: _env_int("CIRCUIT_OPEN_SECONDS", 60)
    )
    rate_limit_per_minute: int = field(
        default_factory=lambda: _env_int("RATE_LIMIT_PER_MINUTE", 120)
    )
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    require_auth: bool = field(
        default_factory=lambda: _env_bool("REQUIRE_AUTH", True)
    )


settings = Settings()
