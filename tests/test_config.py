"""Configuration is read from the environment once, and refused when wrong."""

from __future__ import annotations

from pathlib import Path

import pytest

from fieldmark.config import DEFAULT_DB_NAME, Settings, require_actor
from fieldmark.errors import EnvironmentFailure, ValidationError


def test_defaults_need_nothing_set() -> None:
    settings = Settings.from_environ({})
    assert settings.db_path == Path(DEFAULT_DB_NAME)
    assert settings.actor is None
    assert settings.log_level == "info"
    assert settings.log_json is False
    assert settings.sentry_dsn is None


def test_every_setting_can_be_given() -> None:
    settings = Settings.from_environ(
        {
            "FIELDMARK_DB": "/var/lib/fieldmark/ops.db",
            "FIELDMARK_ACTOR": "  ops@example.com  ",
            "FIELDMARK_LOG_LEVEL": "DEBUG",
            "FIELDMARK_LOG_JSON": "1",
            "FIELDMARK_SENTRY_DSN": "https://example.invalid/1",
        }
    )
    assert settings.db_path == Path("/var/lib/fieldmark/ops.db")
    assert settings.actor == "ops@example.com"
    assert settings.log_level == "debug"
    assert settings.log_json is True
    assert settings.sentry_dsn == "https://example.invalid/1"


def test_a_blank_actor_is_the_same_as_no_actor() -> None:
    assert Settings.from_environ({"FIELDMARK_ACTOR": "   "}).actor is None


@pytest.mark.parametrize("level", ["verbose", "INFOO", "10"])
def test_unknown_log_levels_are_refused(level: str) -> None:
    with pytest.raises(ValidationError) as raised:
        Settings.from_environ({"FIELDMARK_LOG_LEVEL": level})
    assert raised.value.context["field"] == "FIELDMARK_LOG_LEVEL"


def test_the_json_switch_only_takes_a_boolean() -> None:
    assert Settings.from_environ({"FIELDMARK_LOG_JSON": "yes"}).log_json is True
    with pytest.raises(ValidationError):
        Settings.from_environ({"FIELDMARK_LOG_JSON": "sometimes"})


def test_a_mutation_needs_a_named_operator() -> None:
    assert require_actor("ops@example.com") == "ops@example.com"
    for missing in (None, "", "   "):
        with pytest.raises(EnvironmentFailure) as raised:
            require_actor(missing)
        assert raised.value.code == "FM-3000"
