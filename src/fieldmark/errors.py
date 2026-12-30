"""Typed failures with stable codes and a documented exit status.

Every failure the CLI can raise is one of these classes, so callers branch on a
code instead of parsing prose. Exit statuses are part of the contract:

* ``0`` the command answered.
* ``1`` the command answered negatively or only partially.
* ``2`` the input or the environment could not be used at all.
"""

from __future__ import annotations

from typing import NoReturn

EXIT_OK = 0
EXIT_NEGATIVE = 1
EXIT_UNUSABLE = 2


class FieldmarkError(Exception):
    """Base class for expected failures, carrying a stable code."""

    code = "FM-0000"
    exit_status = EXIT_UNUSABLE

    def __init__(self, message: str, **context: object) -> None:
        super().__init__(message)
        self.message = message
        self.context: dict[str, object] = dict(context)

    def payload(self) -> dict[str, object]:
        body: dict[str, object] = {"code": self.code, "message": self.message}
        if self.context:
            body["context"] = self.context
        return body


class UnusableInputError(FieldmarkError):
    """The request itself cannot be interpreted or honoured."""

    code = "FM-1000"


class ValidationError(UnusableInputError):
    """A supplied value breaks a documented rule."""

    code = "FM-1100"


class NotFoundError(UnusableInputError):
    """A referenced record does not exist."""

    code = "FM-1200"


class ConflictError(UnusableInputError):
    """The request contradicts the current state of the records."""

    code = "FM-1300"


class NegativeAnswerError(FieldmarkError):
    """The command ran and its answer is negative or partial."""

    code = "FM-2000"
    exit_status = EXIT_NEGATIVE


class EnvironmentFailure(FieldmarkError):
    """The machine, database or configuration cannot support the command."""

    code = "FM-3000"


def fail(error_class: type[FieldmarkError], message: str, **context: object) -> NoReturn:
    """Raise ``error_class`` at a point where the caller cannot continue."""
    raise error_class(message, **context)
