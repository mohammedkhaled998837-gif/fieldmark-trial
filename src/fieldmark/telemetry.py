"""Structured logging, process metrics and opt-in error reporting.

Logs go to stderr as one event per line. Metrics are kept in a process-local
registry and rendered on demand by ``fieldmark metrics``; nothing is pushed
anywhere. Error reporting is off unless ``FIELDMARK_SENTRY_DSN`` is set, which
is the only path by which this program ever sends data off the machine.
"""

from __future__ import annotations

import logging
import sys

import structlog
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

from fieldmark.version import __version__

_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


class Metrics:
    """Counters and timings for the commands this process ran."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.commands: Counter = Counter(
            "fieldmark_commands_total",
            "Commands executed, labelled by command and outcome.",
            ["command", "status"],
            registry=self.registry,
        )
        self.duration: Histogram = Histogram(
            "fieldmark_command_duration_seconds",
            "Wall time spent inside a command.",
            ["command"],
            registry=self.registry,
        )
        self.records_written: Counter = Counter(
            "fieldmark_records_written_total",
            "Records created or changed, labelled by entity.",
            ["entity"],
            registry=self.registry,
        )

    def record_command(self, command: str, status: str, seconds: float) -> None:
        self.commands.labels(command=command, status=status).inc()
        self.duration.labels(command=command).observe(seconds)

    def record_write(self, entity: str) -> None:
        self.records_written.labels(entity=entity).inc()

    def render(self) -> str:
        return generate_latest(self.registry).decode("utf-8")


METRICS = Metrics()


def configure_logging(level: str, json_output: bool) -> None:
    """Point structlog at stderr with the chosen verbosity and format."""
    numeric_level = _LEVELS.get(level, logging.INFO)
    logging.basicConfig(format="%(message)s", stream=sys.stderr, level=numeric_level)
    shared: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
    ]
    renderer: structlog.typing.Processor
    if json_output:
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=False)
    structlog.configure(
        processors=[*shared, structlog.processors.format_exc_info, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a logger already bound to this component."""
    return structlog.get_logger(name)  # type: ignore[no-any-return]


def configure_error_tracking(dsn: str | None) -> bool:
    """Enable crash reporting only when an operator supplied a DSN."""
    if not dsn:
        return False
    import sentry_sdk

    sentry_sdk.init(dsn=dsn, release=f"fieldmark@{__version__}", traces_sample_rate=0.0)
    return True
