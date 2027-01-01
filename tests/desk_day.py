"""One office opening for commands that use the system clock."""

from datetime import datetime, timedelta, timezone
from time import monotonic

import pytest

from fieldmark.clock import SystemClock

OPENING = datetime(2026, 12, 30, 9, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def desk_day(monkeypatch: pytest.MonkeyPatch) -> None:
    start = monotonic()
    monkeypatch.setattr(
        SystemClock, "now", lambda _self: OPENING + timedelta(seconds=monotonic() - start)
    )


def advance_to(store, day: str) -> None:
    """Move a domain scenario to the day its next transaction happens."""
    from datetime import date

    store.clock.advance(date.fromisoformat(day) - store.today())


def complete_on(run, day: str, job: str, note: str) -> None:
    """Close the visit on its work day before issuing the historical bill."""
    from unittest.mock import patch

    close = datetime.fromisoformat(day + "T18:00:00+00:00")
    with patch.object(SystemClock, "now", return_value=close):
        code, _, err = run("workorder", "complete", job, "--note", note)
        assert code == 0, err
