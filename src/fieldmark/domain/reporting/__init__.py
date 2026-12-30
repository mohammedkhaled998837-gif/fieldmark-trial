"""The numbers a service manager asks for, kept next to the thing they measure."""

from __future__ import annotations

from fieldmark.domain.reporting import api_money, api_stock, api_work
from fieldmark.domain.reporting.api_money import *  # noqa: F403
from fieldmark.domain.reporting.api_stock import *  # noqa: F403
from fieldmark.domain.reporting.api_work import *  # noqa: F403

__all__ = [*api_money.__all__, *api_work.__all__, *api_stock.__all__]
