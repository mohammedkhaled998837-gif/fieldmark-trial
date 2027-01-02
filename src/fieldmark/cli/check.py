"""One command that looks for records contradicting the book's own rules."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.domain.checks import CheckReport, run_checks
from fieldmark.errors import ValidationError


def checked(context: CliContext, *, limit: int = 200, rule: str | None = None) -> CheckReport:
    """Run the check, and refuse a limit or a rule it does not know."""
    try:
        return run_checks(context.store(), limit=limit, rule=rule)
    except ValueError as error:
        field = "rule" if rule is not None and str(error).startswith("no rule") else "limit"
        value = rule if field == "rule" else limit
        raise ValidationError(str(error), field=field, value=value) from error


@click.command(name="check")
@click.option("--limit", type=int, default=200, show_default=True, help="Most findings to list.")
@click.option("--rule", default=None, help="Only this rule, by name.")
@click.pass_obj
def command(context: CliContext, limit: int, rule: str | None) -> int:
    """Look for records that cannot be right, and name each one."""
    report = checked(context, limit=limit, rule=rule)
    summary = ", ".join(f"{rule}: {count}" for rule, count in report.rules.items())
    emit_report(
        context,
        report.findings,
        ("RULE", "RECORD", "DETAIL"),
        lambda finding: (finding.rule, finding.reference, finding.detail),
        "the book is consistent",
        totals={"findings": len(report.findings), "rules": dict(report.rules)},
        summary=f"{len(report.findings)} findings" + (f" ({summary})" if summary else ""),
    )
    return 0 if not report.findings else 1
