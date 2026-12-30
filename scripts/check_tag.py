#!/usr/bin/env python3
"""Fail when a release tag and the packaged version disagree."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from fieldmark.version import __version__


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_tag.py <tag>", file=sys.stderr)
        return 2
    tag = argv[1]
    expected = f"v{__version__}"
    if tag != expected:
        print(f"tag {tag} does not match version {expected}", file=sys.stderr)
        return 1
    print(f"tag {tag} matches version {expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
