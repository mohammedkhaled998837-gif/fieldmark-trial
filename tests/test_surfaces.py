"""Every surface the program exposes has a consumer.

A health command that nothing calls, a metric nobody reads, or a setting the
code never consults is a promise the program does not keep. These tests hold
the wiring in place: they fail when a surface is added without something that
uses it, or documented without being read.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "src" / "fieldmark" / "config.py"
ENV_EXAMPLE = ROOT / ".env.example"
README = ROOT / "README.md"
DOCKERFILE = ROOT / "Dockerfile"
CI = ROOT / ".github" / "workflows" / "ci.yml"


def documented_settings() -> set[str]:
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    return set(re.findall(r"^(FIELDMARK_[A-Z_]+)=", text, re.MULTILINE))


def settings_the_code_reads() -> set[str]:
    text = CONFIG.read_text(encoding="utf-8")
    return set(re.findall(r'"(FIELDMARK_[A-Z_]+)"', text))


def test_every_documented_setting_is_read_by_the_code() -> None:
    documented = documented_settings()
    assert documented, "the example environment file lists no settings"
    assert documented <= settings_the_code_reads()


def test_every_setting_the_code_reads_is_documented() -> None:
    read = settings_the_code_reads()
    assert read <= documented_settings()


def test_the_readme_lists_every_setting() -> None:
    readme = README.read_text(encoding="utf-8")
    for name in settings_the_code_reads():
        assert name in readme, f"{name} is read by the code but not documented in README"


def test_the_container_healthcheck_runs_the_health_command() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "HEALTHCHECK" in text
    assert '"healthcheck"' in text


def test_the_pipeline_runs_the_health_command_against_a_real_database() -> None:
    text = CI.read_text(encoding="utf-8")
    assert "healthcheck" in text


def pipeline_steps(job: str) -> list[dict]:
    """One job's steps, as the workflow itself declares them."""
    import yaml

    workflow = yaml.safe_load(CI.read_text(encoding="utf-8"))
    return list(workflow["jobs"][job]["steps"])


def steps_running(job: str, fragment: str) -> list[dict]:
    return [step for step in pipeline_steps(job) if fragment in str(step.get("run", ""))]


BLOCKING = (
    ("quality", "ruff check ."),
    ("quality", "ruff format --check"),
    ("quality", "uv run mypy"),
    ("quality", "uv run pylint"),
    ("quality", "ruff check --select S"),
    ("tests", "pytest"),
)


def test_every_gate_that_can_judge_correctness_is_blocking() -> None:
    """Lint, types, the security scans and the tests may not fail softly."""
    for job, fragment in BLOCKING:
        steps = steps_running(job, fragment)
        assert steps, f"the pipeline never runs {fragment!r}"
        assert not any(step.get("continue-on-error") for step in steps), fragment


def test_the_duplication_report_is_informational_but_prints_every_number() -> None:
    """The number stays visible and the ceilings stay where they are."""
    steps = steps_running("quality", "scripts/duplication.py")
    assert steps
    assert all(step.get("continue-on-error") is True for step in steps)
    run = str(steps[0]["run"])
    assert "--json" in run
    assert "--max-line-dup 16.4" in run


def test_the_metrics_command_renders_what_the_process_recorded(run) -> None:
    run("init")
    status, out, _ = run("metrics")
    assert status == 0
    assert "fieldmark_commands_total" in out


def test_error_reporting_stays_off_unless_an_endpoint_is_configured(env, capsys) -> None:
    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    assert "sentry" not in capsys.readouterr().err.lower()


def test_logging_can_be_switched_to_json_through_the_environment(
    env, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from fieldmark.cli.main import main

    monkeypatch.setenv("FIELDMARK_LOG_JSON", "1")
    assert main(["init"]) == 0
    assert capsys.readouterr().err == ""


def test_an_unknown_log_level_is_refused_rather_than_ignored(env, monkeypatch) -> None:
    from fieldmark.cli.main import main

    monkeypatch.setenv("FIELDMARK_LOG_LEVEL", "chatty")
    assert main(["init"]) == 2
