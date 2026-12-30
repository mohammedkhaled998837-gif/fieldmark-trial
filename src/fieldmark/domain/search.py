"""Finding a record when you only remember what it was about.

Every other command asks for a code. That works until the person looking is a
manager who remembers "the chiller at the depot", not that the tag was CH-04.
This reads the five tables a name lives in and returns the rows whose code, name
or summary contains what was typed, tagged with the kind of record each one is.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.validation import require_text

# Each entry is the kind of record, the statement that finds it, and the label
# a person reads. The statements are written out rather than assembled, so the
# only thing that varies at runtime is the search text itself.
LOOKUPS: tuple[tuple[str, str, str], ...] = (
    (
        "customer",
        "SELECT code AS reference, name AS label FROM customers"
        " WHERE code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' ORDER BY code",
        "account",
    ),
    (
        "site",
        "SELECT code AS reference, name AS label FROM sites"
        " WHERE code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' ORDER BY code",
        "place",
    ),
    (
        "asset",
        "SELECT code AS reference, name AS label FROM assets"
        " WHERE code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\'"
        " OR serial_number LIKE ? ESCAPE '\\' ORDER BY code",
        "equipment",
    ),
    (
        "workorder",
        "SELECT code AS reference, summary AS label FROM work_orders"
        " WHERE code LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\' ORDER BY reported_at DESC",
        "job",
    ),
    (
        "contract",
        "SELECT code AS reference, name AS label FROM service_contracts"
        " WHERE code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' ORDER BY code",
        "agreement",
    ),
    (
        "invoice",
        "SELECT number AS reference, status AS label FROM invoices"
        " WHERE number LIKE ? ESCAPE '\\' OR status LIKE ? ESCAPE '\\' ORDER BY number",
        "billing",
    ),
    (
        "quote",
        "SELECT number AS reference, status AS label FROM quotes"
        " WHERE number LIKE ? ESCAPE '\\' OR status LIKE ? ESCAPE '\\' ORDER BY number",
        "priced work",
    ),
)


@dataclass(frozen=True)
class Found:
    """One record that matched, and what kind of record it is."""

    kind: str
    reference: str
    label: str
    about: str


@dataclass(frozen=True)
class SearchResult:
    """What the search turned up, in the order the lookups ran."""

    query: str
    matches: list[Found] = field(default_factory=list)

    @property
    def kinds(self) -> dict[str, int]:
        """How many of each kind matched, for a one-line summary."""
        counts: dict[str, int] = {}
        for match in self.matches:
            counts[match.kind] = counts.get(match.kind, 0) + 1
        return counts


def _pattern(wanted: str) -> str:
    """The search text as a LIKE pattern, with its own wildcards taken out.

    A code with a percent sign in it - a discount line, a part called ``20%`` -
    used to reach the pattern as a wildcard, so searching for it matched every
    record in the book. The three characters LIKE reads are escaped here and the
    statements say which character escapes them.
    """
    escaped = wanted.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def find(store: Store, query: str, *, limit: int = 50) -> SearchResult:
    """Find records whose code, name or summary contains ``query``."""
    wanted = require_text(query, field="query", maximum=80)
    if limit <= 0:
        raise ValueError("the limit has to be at least one")
    pattern = _pattern(wanted)
    matches: list[Found] = []
    for kind, statement, about in LOOKUPS:
        placeholders = statement.count("?")
        rows = store.query_all(statement, tuple(pattern for _ in range(placeholders)))
        for row in rows:
            matches.append(
                Found(
                    kind=kind,
                    reference=row.text("reference"),
                    label=row.text("label"),
                    about=about,
                )
            )
            if len(matches) >= limit:
                return SearchResult(query=wanted, matches=matches)
    return SearchResult(query=wanted, matches=matches)
