"""Measure how many branches each function holds, and refuse a heavy one.

Cyclomatic complexity is the number of ways through a function: every ``if``,
loop, ``except`` and boolean join adds one. A function over fifteen is a
function a reader has to hold several paths of at once, and the branches are
where the untested cases live. ``radon`` is a dependency this project does not
take on for one number, so the count is written here, over the same standard
library the rest of the tooling uses.

Run it on its own to see the heaviest functions, or let the tests run it: the
suite refuses a function over the limit.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

LIMIT = 15

#: One for the function itself, plus one for each of these. An ``assert`` is
#: left out on purpose: it is not a path a caller can take, it is a claim that
#: either holds or stops the run, and counting them would say a test with ten
#: checks is ten ways through.
BRANCHES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.With,
    ast.AsyncWith,
    ast.IfExp,
    ast.comprehension,
)


def complexity(node: ast.AST) -> int:
    """How many paths a function holds, counting itself as the first."""
    score = 1
    for child in ast.walk(node):
        if isinstance(child, BRANCHES):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += len(child.values) - 1
        elif isinstance(child, ast.match_case):
            score += 1
    return score


def measured(paths: list[Path]) -> list[tuple[int, str, int, str]]:
    """Every function in these files: its complexity, where it is and its name."""
    found: list[tuple[int, str, int, str]] = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.append((complexity(node), str(path), node.lineno, node.name))
    return sorted(found, reverse=True)


def sources(root: Path) -> list[Path]:
    """Every Python file this project owns."""
    return sorted([*root.glob("src/**/*.py"), *root.glob("tests/*.py"), *root.glob("scripts/*.py")])


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent
    found = measured(sources(root))
    heaviest = found[:5]
    for score, path, line, name in heaviest:
        print(f"{score:3d} {Path(path).relative_to(root)}:{line} {name}")
    over = [row for row in found if row[0] > LIMIT]
    if over:
        for score, path, line, name in over:
            where = f"{Path(path).relative_to(root)}:{line}"
            print(f"OVER {LIMIT}: {score} {where} {name}", file=sys.stderr)
        return 1
    print(f"the heaviest function holds {heaviest[0][0]} branches, the limit is {LIMIT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
