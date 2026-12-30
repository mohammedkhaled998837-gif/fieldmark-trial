"""The money a service manager reads: the reporting names, in one place."""

from __future__ import annotations

from fieldmark.domain.reporting.accounts import (
    AccountReport,
    AccountRow,
    DebtBand,
    account_report,
    accounts_by_debt_age,
)
from fieldmark.domain.reporting.backlog import (
    BacklogBand,
    BacklogReport,
    PriorityBacklog,
    backlog_by_priority,
    backlog_report,
)
from fieldmark.domain.reporting.callbacks import (
    CallbackReport,
    CallbackRow,
    CustomerCallback,
    callback_report,
    callbacks_by_customer,
)
from fieldmark.domain.reporting.cash import (
    MethodCash,
    MonthCash,
    cash_by_method,
    cash_by_month,
)
from fieldmark.domain.reporting.certificates import (
    CertificateList,
    ExpiringCertificate,
    MonthCertificates,
    TechnicianCertificates,
    certificates_by_month,
    certificates_by_technician,
    expiring_certificates,
)
from fieldmark.domain.reporting.contract_cover import (
    ContractCoverage,
    CoverageReport,
    CoveredAsset,
    contract_coverage,
)
from fieldmark.domain.reporting.cover import CoverLine, CoverReport, cover_report
from fieldmark.domain.reporting.coverage import (
    CriticalityCount,
    UncoveredAsset,
    UncoveredList,
    uncovered_assets,
    uncovered_by_criticality,
)
from fieldmark.domain.reporting.coverage_gaps import (
    BillingGap,
    CustomerGaps,
    GapReport,
    billing_gaps,
    gaps_by_customer,
)
from fieldmark.domain.reporting.credit_notes import (
    CreditList,
    CreditRow,
    CustomerCredits,
    credit_notes,
    credits_by_customer,
)
from fieldmark.domain.reporting.crew import CrewReport, CrewRow, crew_report
from fieldmark.domain.reporting.dispatch import (
    DispatchBoard,
    TechnicianLoad,
    WaitingJob,
    dispatch_board,
)
from fieldmark.domain.reporting.documents import monthly_pack, statement
from fieldmark.domain.reporting.fixes import (
    FixReport,
    FixRow,
    StuckBand,
    fix_report,
    fixes_by_band,
)
from fieldmark.domain.reporting.given_away import (
    GivenAway,
    GivenAwayReport,
    GivenBand,
    given_away,
    given_away_by_band,
)
from fieldmark.domain.reporting.job_margin import (
    TechnicianMargin,
    TechnicianMarginReport,
    job_margin_by_technician,
)
from fieldmark.domain.reporting.job_mix import JobMixLine, JobMixReport, job_mix
from fieldmark.domain.reporting.lead_times import (
    LeadTime,
    LeadTimeBand,
    LeadTimeReport,
    lead_times,
    lead_times_by_band,
)
from fieldmark.domain.reporting.losses import (
    CustomerLoss,
    JobLoss,
    LossBandTotal,
    LossReport,
    jobs_at_a_loss,
    loss_band,
    losses_by_band,
    losses_by_customer,
)

__all__ = [
    "AccountReport",
    "AccountRow",
    "BacklogBand",
    "BacklogReport",
    "BillingGap",
    "CallbackReport",
    "CallbackRow",
    "CertificateList",
    "ContractCoverage",
    "CoverLine",
    "CoverReport",
    "CoverageReport",
    "CoveredAsset",
    "CreditList",
    "CreditRow",
    "CrewReport",
    "CrewRow",
    "CriticalityCount",
    "CustomerCallback",
    "CustomerCredits",
    "CustomerGaps",
    "CustomerLoss",
    "DebtBand",
    "DispatchBoard",
    "ExpiringCertificate",
    "FixReport",
    "FixRow",
    "GapReport",
    "GivenAway",
    "GivenAwayReport",
    "GivenBand",
    "JobLoss",
    "JobMixLine",
    "JobMixReport",
    "LeadTime",
    "LeadTimeBand",
    "LeadTimeReport",
    "LossBandTotal",
    "LossReport",
    "MethodCash",
    "MonthCash",
    "MonthCertificates",
    "PriorityBacklog",
    "StuckBand",
    "TechnicianCertificates",
    "TechnicianLoad",
    "TechnicianMargin",
    "TechnicianMarginReport",
    "UncoveredAsset",
    "UncoveredList",
    "WaitingJob",
    "account_report",
    "accounts_by_debt_age",
    "backlog_by_priority",
    "backlog_report",
    "billing_gaps",
    "callback_report",
    "callbacks_by_customer",
    "cash_by_method",
    "cash_by_month",
    "certificates_by_month",
    "certificates_by_technician",
    "contract_coverage",
    "cover_report",
    "credit_notes",
    "credits_by_customer",
    "crew_report",
    "dispatch_board",
    "expiring_certificates",
    "fix_report",
    "fixes_by_band",
    "gaps_by_customer",
    "given_away",
    "given_away_by_band",
    "job_margin_by_technician",
    "job_mix",
    "jobs_at_a_loss",
    "lead_times",
    "lead_times_by_band",
    "loss_band",
    "losses_by_band",
    "losses_by_customer",
    "monthly_pack",
    "statement",
    "uncovered_assets",
    "uncovered_by_criticality",
]
