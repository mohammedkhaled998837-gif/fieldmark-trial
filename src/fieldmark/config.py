"""Configuration read once, from the environment, at the CLI boundary."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from fieldmark.domain.validation import check_timezone
from fieldmark.errors import EnvironmentFailure, ValidationError

LOG_LEVELS = ("debug", "info", "warning", "error")
DEFAULT_DB_NAME = "fieldmark.db"


@dataclass(frozen=True)
class Settings:
    """Everything the process needs before it touches a record."""

    db_path: Path
    actor: str | None
    timezone: str
    log_level: str
    log_json: bool
    sentry_dsn: str | None

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Settings:
        db_text = environ.get("FIELDMARK_DB", DEFAULT_DB_NAME).strip() or DEFAULT_DB_NAME
        actor = environ.get("FIELDMARK_ACTOR", "").strip() or None
        level = environ.get("FIELDMARK_LOG_LEVEL", "info").strip().lower() or "info"
        if level not in LOG_LEVELS:
            raise ValidationError(
                f"FIELDMARK_LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}",
                field="FIELDMARK_LOG_LEVEL",
                value=level,
            )
        json_text = environ.get("FIELDMARK_LOG_JSON", "0").strip().lower()
        if json_text not in {"0", "1", "false", "true", "no", "yes"}:
            raise ValidationError(
                "FIELDMARK_LOG_JSON must be 0 or 1",
                field="FIELDMARK_LOG_JSON",
                value=json_text,
            )
        dsn = environ.get("FIELDMARK_SENTRY_DSN", "").strip() or None
        zone = environ.get("FIELDMARK_TIMEZONE", "UTC").strip() or "UTC"
        return cls(
            db_path=Path(db_text).expanduser(),
            actor=actor,
            timezone=check_timezone(zone),
            log_level=level,
            log_json=json_text in {"1", "true", "yes"},
            sentry_dsn=dsn,
        )


def require_actor(actor: str | None) -> str:
    """A mutation without a named operator is an unauditable mutation."""
    if actor is None or not actor.strip():
        raise EnvironmentFailure(
            "this command changes records, so it needs a named operator: pass --actor "
            "or set FIELDMARK_ACTOR",
            field="actor",
        )
    return actor.strip()
