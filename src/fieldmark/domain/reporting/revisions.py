"""Quotes that came back revised, and how much the price moved.

A revision is not a mistake: the customer asked for something different, and the
book keeps both versions. Read together they show what changed between what was
first offered and what was offered next, which is the number a sales manager
wants when a deal takes three rounds.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store


@dataclass(frozen=True)
class Revision:
    """One quote and the version it replaced."""

    original_number: str
    revised_number: str
    original_cents: int
    revised_cents: int
    revised_status: str

    @property
    def change_cents(self) -> int:
        """How much the revised version moved the price."""
        return self.revised_cents - self.original_cents


@dataclass(frozen=True)
class StatusRevisions:
    """One state a revised quote sits in, and what the revisions did to the price."""

    status: str
    quotes: int
    original_cents: int
    revised_cents: int
    change_cents: int


def revisions_by_status(report: RevisionReport) -> list[StatusRevisions]:
    """Gather the revisions under the state the new version is in, biggest move first.

    A revision per row says what changed. By state it says whether the prices are
    being moved up before an acceptance or down to win one, which is the
    difference between a negotiating habit and a discounting one.
    """
    gathered: dict[str, StatusRevisions] = {}
    for row in report.rows:
        seen = gathered.get(row.revised_status)
        gathered[row.revised_status] = StatusRevisions(
            status=row.revised_status,
            quotes=1 if seen is None else seen.quotes + 1,
            original_cents=row.original_cents + (0 if seen is None else seen.original_cents),
            revised_cents=row.revised_cents + (0 if seen is None else seen.revised_cents),
            change_cents=row.change_cents + (0 if seen is None else seen.change_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-abs(item.change_cents), item.status))


@dataclass(frozen=True)
class RevisionReport:
    """Every revision in the book, newest quote first."""

    rows: list[Revision] = field(default_factory=list)

    @property
    def original_cents(self) -> int:
        """What the first versions were worth together."""
        return sum(row.original_cents for row in self.rows)

    @property
    def revised_cents(self) -> int:
        """What the revised versions are worth together."""
        return sum(row.revised_cents for row in self.rows)

    @property
    def change_cents(self) -> int:
        """The net move across every revision."""
        return self.revised_cents - self.original_cents


def revision_report(store: Store) -> RevisionReport:
    """Read every quote that supersedes another one."""
    rows = store.query_all(
        "SELECT o.number AS original_number, r.number AS revised_number,"
        " coalesce((SELECT sum(l.amount_cents) FROM quote_lines l WHERE l.quote_id = o.id), 0)"
        " AS original_cents,"
        " coalesce((SELECT sum(l.amount_cents) FROM quote_lines l WHERE l.quote_id = r.id), 0)"
        " AS revised_cents,"
        " r.status AS revised_status"
        " FROM quotes r JOIN quotes o ON o.id = r.supersedes_id"
        " ORDER BY r.number DESC"
    )
    return RevisionReport(
        rows=[
            Revision(
                original_number=row.text("original_number"),
                revised_number=row.text("revised_number"),
                original_cents=row.integer("original_cents"),
                revised_cents=row.integer("revised_cents"),
                revised_status=row.text("revised_status"),
            )
            for row in rows
        ]
    )


#: Where a band of price movement ends, in basis points of the first offer.
REVISION_BANDS: tuple[tuple[int, str], ...] = (
    (-1, "cheaper"),
    (0, "same price"),
    (999, "up to a tenth dearer"),
    (100_000, "over a tenth dearer"),
)


def revision_band(change_bp: int) -> str:
    """The band a revision's price movement falls in."""
    for edge, label in REVISION_BANDS:
        if change_bp <= edge:
            return label
    return REVISION_BANDS[-1][1]


@dataclass(frozen=True)
class BandRevisions:
    """One band of price movement, and the revisions sitting in it."""

    band: str
    quotes: int
    original_cents: int
    revised_cents: int
    change_cents: int


def revisions_by_band(report: RevisionReport) -> list[BandRevisions]:
    """Gather the revisions by how far the price moved, the biggest rise first.

    The status view says what became of the revised offer; the bands say what the
    second round did to the money. A deal that takes three rounds and comes out
    cheaper is a discount given late, and one that takes three rounds and comes
    out dearer is work that was underpriced to begin with. Every revision on the
    report lands in exactly one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(REVISION_BANDS)}
    gathered: dict[str, list[Revision]] = {}
    for row in report.rows:
        share = (
            0 if row.original_cents == 0 else round(10_000 * row.change_cents / row.original_cents)
        )
        gathered.setdefault(revision_band(share), []).append(row)
    bands = [
        BandRevisions(
            band=band,
            quotes=len(rows),
            original_cents=sum(row.original_cents for row in rows),
            revised_cents=sum(row.revised_cents for row in rows),
            change_cents=sum(row.change_cents for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (-order.get(item.band, 9), item.band))
