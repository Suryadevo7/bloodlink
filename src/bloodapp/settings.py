"""Runtime configuration, read from environment variables (12-factor)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    app_env: str = field(default_factory=lambda: os.environ.get("APP_ENV", "dev"))
    database_url: str = field(default_factory=lambda: os.environ.get(
        "DATABASE_URL", "postgresql+psycopg://bloodlink:bloodlink@localhost:5432/bloodlink"))
    jwt_secret: str = field(default_factory=lambda: os.environ.get("JWT_SECRET", "dev-only-insecure-secret-change-me"))
    jwt_ttl_hours: int = field(default_factory=lambda: int(os.environ.get("JWT_TTL_HOURS", "168")))
    otp_provider: str = field(default_factory=lambda: os.environ.get("OTP_PROVIDER", "console"))
    otp_ttl_seconds: int = 300
    otp_max_attempts: int = 5
    otp_max_requests_per_window: int = 3
    otp_window_seconds: int = 600
    push_provider: str = field(default_factory=lambda: os.environ.get("PUSH_PROVIDER", "console"))
    cors_origins: list[str] = field(default_factory=lambda: [
        o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()])
    demo_mode: bool = field(default_factory=lambda: _bool("DEMO_MODE", True))
    rate_limit_per_min: int = field(default_factory=lambda: int(os.environ.get("RATE_LIMIT_PER_MIN", "240")))
    rate_limit_auth_per_min: int = field(default_factory=lambda: int(os.environ.get("RATE_LIMIT_AUTH_PER_MIN", "20")))
    # store donor locations rounded to 2 decimals (~1.1 km) to avoid keeping exact home addresses
    location_precision: int = 2

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    def validate(self) -> None:
        if self.is_prod:
            if self.jwt_secret.startswith("dev-") or len(self.jwt_secret) < 32:
                raise RuntimeError("JWT_SECRET must be set to a random value of at least 32 characters in prod")
            if self.otp_provider == "console":
                raise RuntimeError("OTP_PROVIDER=console is not allowed in prod")


settings = Settings()


def utcnow() -> datetime:
    """Single place the app reads the clock (tests override it)."""
    return _clock()


IST = timezone(timedelta(hours=5, minutes=30), "IST")


def today() -> date:
    """Business day in India (IST has no daylight saving)."""
    return utcnow().astimezone(IST).date()


def _real_clock() -> datetime:
    return datetime.now(timezone.utc)


_clock = _real_clock


def set_clock(fn) -> None:
    global _clock
    _clock = fn or _real_clock
