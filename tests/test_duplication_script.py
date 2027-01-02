"""The early exits of the duplication script never drop a pair the full measure keeps."""

from __future__ import annotations

import runpy
from difflib import SequenceMatcher
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

SCRIPT = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "duplication.py"))
TEXT = st.text(alphabet="ab cd", max_size=40)


@settings(deadline=None, max_examples=300)
@given(TEXT, TEXT)
def test_the_bound_is_never_below_what_the_matcher_lines_up(first: str, second: str) -> None:
    blocks = SequenceMatcher(None, first, second, autojunk=False).get_matching_blocks()
    lined_up = sum(block.size for block in blocks)
    bound = SCRIPT["common_letters"](SCRIPT["positions"](first), len(first), second)
    assert lined_up <= bound <= min(len(first), len(second))


def test_the_longest_shared_run_of_letters_is_counted() -> None:
    first = "the quick fox"
    places = SCRIPT["positions"](first)
    assert SCRIPT["common_letters"](places, len(first), first) == len(first)
    assert SCRIPT["common_letters"](places, len(first), "tqf") == 3
    assert SCRIPT["common_letters"](places, len(first), "zzz") == 0
