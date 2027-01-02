#!/usr/bin/env python3
"""Measure duplicated code in the tracked Python tree.

Three measurements, because each catches a different mistake:

* **exact lines** - a line copied verbatim into a second place;
* **six-line blocks** - a function copied with a rename or two, which no line
  counter notices;
* **near-duplicate functions** - two functions whose bodies are at least 80%
  alike, which is where one home for a piece of knowledge should have been.

The script only measures. It never rewrites code, and it exits non-zero when a
ceiling is crossed, so a pipeline can gate on it.
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

MIN_LINE_LENGTH = 12
MIN_FUNCTION_LINES = 8
NEAR_DUPLICATE_RATIO = 0.80
SUBSTANTIVE_LENGTH = 20
BLOCK_SIZE = 6
TRIVIAL_PREFIXES = ("import ", "from ", "return", "raise", "else:", "try:", "pass")
STRUCTURAL = {"", ")", "}", "]", "(", "{", "[", '"""', "'''", "):", "],", "),", "},"}


@dataclass(frozen=True)
class FunctionBody:
    """A function reduced to what it does, for comparison."""

    path: str
    name: str
    line: int
    text: str


def tracked_files(root: Path) -> list[Path]:
    """Every Python file git tracks, or every one on disk outside a checkout."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "*.py"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return sorted(root.rglob("*.py"))
    return [root / line for line in completed.stdout.splitlines() if line.strip()]


def read_code_lines(path: Path) -> list[str]:
    """Lines that carry code: no blanks, no comment-only lines."""
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(stripped)
    return lines


def count_duplicate_lines(paths: list[Path], *, filtered: bool) -> tuple[int, int]:
    """Return (duplicated lines, total lines) for one of the two measures."""
    counter: Counter[str] = Counter()
    for path in paths:
        for line in read_code_lines(path):
            if filtered and (len(line) < MIN_LINE_LENGTH or line in STRUCTURAL):
                continue
            if filtered and line.startswith(TRIVIAL_PREFIXES):
                continue
            counter[line] += 1
    total = sum(counter.values())
    duplicated = sum(count - 1 for count in counter.values() if count > 1)
    return duplicated, total


def is_substantive(line: str) -> bool:
    """A line that carries a decision, not just punctuation or a decorator."""
    stripped = line.strip()
    if len(stripped) < SUBSTANTIVE_LENGTH:
        return False
    if stripped in STRUCTURAL or stripped.startswith(("@", ")", "]", "}")):
        return False
    return any(character.isalpha() for character in stripped)


def repeated_blocks(paths: list[Path]) -> list[tuple[int, list[str]]]:
    """Six-line windows that appear more than once, with where they appear.

    A window counts only when most of it carries decisions. Windows made of
    closing brackets and decorator openings repeat in any codebase and would
    otherwise drown the measure in noise that no refactor can remove.
    """
    seen: dict[str, list[str]] = defaultdict(list)
    for path in paths:
        lines = read_code_lines(path)
        for start in range(0, max(0, len(lines) - BLOCK_SIZE + 1)):
            window = lines[start : start + BLOCK_SIZE]
            if sum(1 for line in window if is_substantive(line)) < BLOCK_SIZE // 2:
                continue
            key = "\n".join(window)
            seen[key].append(f"{path.name}:{start + 1}")
    return [
        (len(places), places)
        for places, key in ((places, key) for key, places in seen.items())
        if len(places) > 1
    ]


def function_bodies(paths: list[Path]) -> list[FunctionBody]:
    """Every function long enough for a comparison to mean something."""
    bodies = []
    for path in paths:
        try:
            module = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        source = path.read_text(encoding="utf-8").splitlines()
        for node in ast.walk(module):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            start = node.body[0].lineno if node.body else node.lineno
            end = max(
                (getattr(child, "end_lineno", start) or start for child in node.body),
                default=start,
            )
            segment = source[start - 1 : end]
            if len(segment) < MIN_FUNCTION_LINES:
                continue
            bodies.append(
                FunctionBody(
                    path=path.name,
                    name=node.name,
                    line=node.lineno,
                    text="\n".join(line.strip() for line in segment),
                )
            )
    return bodies


def positions(text: str) -> dict[str, int]:
    """Where each letter stands in ``text``, one bit for each place."""
    found: dict[str, int] = {}
    for place, letter in enumerate(text):
        found[letter] = found.get(letter, 0) | 1 << place
    return found


def common_letters(places: dict[str, int], length: int, other: str) -> int:
    """The most letters two texts share in the same order.

    The blocks ``SequenceMatcher`` lines up are one such run of letters, so its
    ratio is never above the one this gives. ``places`` and ``length`` describe
    the first text. Each letter of the other is one step over all its places.
    """
    whole = (1 << length) - 1
    free = whole
    for letter in other:
        hit = free & places.get(letter, 0)
        free = ((free + hit) | (free - hit)) & whole
    return length - free.bit_count()


def near_duplicate_pairs(
    bodies: list[FunctionBody],
) -> list[tuple[float, FunctionBody, FunctionBody]]:
    """Pairs of functions whose bodies are at least 80% alike."""
    pairs = []
    letters = [Counter(body.text) for body in bodies]
    for index, first in enumerate(bodies):
        places = positions(first.text)
        for other in range(index + 1, len(bodies)):
            second = bodies[other]
            # No pair is more alike than its lengths, its letters and their order
            # allow. Lining two long texts up takes seconds, so the pairs that
            # cannot reach the mark leave first.
            length = len(first.text) + len(second.text)
            if 2 * min(len(first.text), len(second.text)) < NEAR_DUPLICATE_RATIO * length:
                continue
            if 2 * (letters[index] & letters[other]).total() < NEAR_DUPLICATE_RATIO * length:
                continue
            if 2 * common_letters(places, len(first.text), second.text) < (
                NEAR_DUPLICATE_RATIO * length
            ):
                continue
            ratio = SequenceMatcher(None, first.text, second.text, autojunk=False).ratio()
            if ratio >= NEAR_DUPLICATE_RATIO:
                pairs.append((round(ratio, 3), first, second))
    pairs.sort(key=lambda pair: -pair[0])
    return pairs


def build_report(root: Path) -> dict[str, object]:
    paths = [path for path in tracked_files(root) if path.exists()]
    raw_duplicated, raw_total = count_duplicate_lines(paths, filtered=False)
    filtered_duplicated, filtered_total = count_duplicate_lines(paths, filtered=True)
    blocks = repeated_blocks(paths)
    pairs = near_duplicate_pairs(function_bodies(paths))
    return {
        "files": len(paths),
        "raw_duplicate_lines": raw_duplicated,
        "raw_total_lines": raw_total,
        "raw_percent": round(100 * raw_duplicated / raw_total, 2) if raw_total else 0.0,
        "filtered_duplicate_lines": filtered_duplicated,
        "filtered_total_lines": filtered_total,
        "filtered_percent": round(100 * filtered_duplicated / filtered_total, 2)
        if filtered_total
        else 0.0,
        "repeated_blocks": len(blocks),
        "block_places": [places for _, places in blocks][:20],
        "near_duplicate_pairs": len(pairs),
        "near_pairs": [
            {
                "ratio": ratio,
                "a": f"{first.path}:{first.line} {first.name}",
                "b": f"{second.path}:{second.line} {second.name}",
            }
            for ratio, first, second in pairs[:20]
        ],
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Measure duplication in a Python tree.")
    parser.add_argument("root", nargs="?", default=".", help="Project root.")
    parser.add_argument("--json", action="store_true", help="Emit the report as JSON.")
    parser.add_argument(
        "--max-line-dup",
        type=float,
        default=4.0,
        help="Ceiling for the filtered duplicate-line percentage.",
    )
    parser.add_argument(
        "--max-blocks", type=int, default=12, help="Ceiling for repeated six-line blocks."
    )
    parser.add_argument(
        "--max-near", type=int, default=2, help="Ceiling for near-duplicate function pairs."
    )
    args = parser.parse_args(argv[1:])

    report = build_report(Path(args.root).resolve())
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"files measured: {report['files']}")
        print(
            f"duplicate lines (raw): {report['raw_duplicate_lines']} of "
            f"{report['raw_total_lines']} = {report['raw_percent']}%"
        )
        print(
            f"duplicate lines (filtered): {report['filtered_duplicate_lines']} of "
            f"{report['filtered_total_lines']} = {report['filtered_percent']}%"
        )
        print(f"repeated six-line blocks: {report['repeated_blocks']}")
        for places in report["block_places"][:5]:
            print("  " + ", ".join(places))
        print(f"near-duplicate function pairs: {report['near_duplicate_pairs']}")
        for pair in report["near_pairs"][:5]:
            print(f"  {pair['ratio']}  {pair['a']}  ~  {pair['b']}")

    failures = []
    if report["filtered_percent"] > args.max_line_dup:
        failures.append(
            f"filtered duplicate lines {report['filtered_percent']}% over {args.max_line_dup}%"
        )
    if report["repeated_blocks"] > args.max_blocks:
        failures.append(f"{report['repeated_blocks']} repeated blocks over {args.max_blocks}")
    if report["near_duplicate_pairs"] > args.max_near:
        failures.append(
            f"{report['near_duplicate_pairs']} near-duplicate pairs over {args.max_near}"
        )
    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
