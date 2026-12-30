"""Logging, metrics and the error-reporting switch."""

from __future__ import annotations

import json

import pytest

from fieldmark.telemetry import METRICS, configure_error_tracking, configure_logging, get_logger


def test_logs_can_be_one_json_object_per_line(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("info", json_output=True)
    get_logger("test").info("customer created", code="ACME")
    captured = capsys.readouterr()
    payload = json.loads(captured.err.strip().splitlines()[-1])
    assert payload["event"] == "customer created"
    assert payload["code"] == "ACME"
    assert payload["level"] == "info"


def test_logs_can_be_read_by_a_person(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("info", json_output=False)
    get_logger("test").warning("stock below reorder point", sku="PRT-1")
    captured = capsys.readouterr()
    assert "stock below reorder point" in captured.err
    assert "PRT-1" in captured.err


def test_the_level_actually_filters(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("error", json_output=True)
    get_logger("test").info("this is not written")
    captured = capsys.readouterr()
    assert captured.err.strip() == ""


def test_metrics_count_commands_and_writes() -> None:
    METRICS.record_command("customer add", "ok", 0.25)
    METRICS.record_write("customer")
    exposition = METRICS.render()
    assert 'fieldmark_commands_total{command="customer add",status="ok"}' in exposition
    assert 'fieldmark_records_written_total{entity="customer"}' in exposition
    assert "fieldmark_command_duration_seconds_bucket" in exposition


def test_error_reporting_is_off_without_a_dsn() -> None:
    assert configure_error_tracking(None) is False
    assert configure_error_tracking("") is False
