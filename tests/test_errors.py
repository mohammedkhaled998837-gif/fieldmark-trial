"""The failure contract: stable codes and the exit status each one means."""

from __future__ import annotations

import pytest

from fieldmark.errors import (
    EXIT_NEGATIVE,
    EXIT_UNUSABLE,
    ConflictError,
    EnvironmentFailure,
    FieldmarkError,
    NegativeAnswerError,
    NotFoundError,
    UnusableInputError,
    ValidationError,
    fail,
)


@pytest.mark.parametrize(
    ("error_class", "code", "status"),
    [
        (UnusableInputError, "FM-1000", EXIT_UNUSABLE),
        (ValidationError, "FM-1100", EXIT_UNUSABLE),
        (NotFoundError, "FM-1200", EXIT_UNUSABLE),
        (ConflictError, "FM-1300", EXIT_UNUSABLE),
        (NegativeAnswerError, "FM-2000", EXIT_NEGATIVE),
        (EnvironmentFailure, "FM-3000", EXIT_UNUSABLE),
    ],
)
def test_each_failure_has_its_own_code_and_status(
    error_class: type[FieldmarkError], code: str, status: int
) -> None:
    error = error_class("something went wrong", field="name")
    assert error.code == code
    assert error.exit_status == status
    assert error.payload() == {
        "code": code,
        "message": "something went wrong",
        "context": {"field": "name"},
    }


def test_payload_omits_empty_context() -> None:
    assert ValidationError("bad").payload() == {"code": "FM-1100", "message": "bad"}


def test_fail_raises_the_requested_class() -> None:
    with pytest.raises(NotFoundError) as raised:
        fail(NotFoundError, "no such record", id="cus_1")
    assert raised.value.context == {"id": "cus_1"}


def test_errors_are_ordinary_exceptions_for_callers() -> None:
    with pytest.raises(FieldmarkError):
        raise ConflictError("duplicate")
