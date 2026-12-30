"""Filling the markers a query template leaves for a rule written elsewhere.

Some rules are the same SQL in more than one report: the balance on an invoice,
the live statuses that count as money, the scope a margin is measured through.
Writing them out again per report is how two reports end up disagreeing, so a
query leaves a ``{marker}`` where the rule belongs and gets filled from the one
definition. Only fragments this codebase writes are substituted; every value a
caller supplies is bound, never filled in here.
"""

from __future__ import annotations


def fill(template: str, **fragments: str) -> str:
    """Replace each ``{name}`` marker with the fragment of that name."""
    filled = template
    for name, fragment in fragments.items():
        filled = filled.replace("{" + name + "}", fragment)
    return filled
