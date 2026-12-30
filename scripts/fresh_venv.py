"""Build a virtual environment from nothing and run the suite in it.

The machine that develops a package is not the machine that installs it: a
library that happens to be there, an extra that was never declared, or an import
that only resolves because of an old editable install all pass here and fail
where the package is actually used. This builds the environment the way a user
would, installs the package with every extra it declares, and runs the suite.

It is a gate of the release script, and it is the slowest one: a tag can be
finished with ``--reuse-gates`` when this has already passed for the commit.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else ROOT
    target = Path(tempfile.mkdtemp(prefix="fieldmark-fresh-")) / "venv"
    try:
        print(f"building {target}")
        made = subprocess.run([sys.executable, "-m", "venv", str(target)], cwd=root)
        if made.returncode != 0:
            return made.returncode
        python = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        installed = subprocess.run(
            [str(python), "-m", "pip", "install", "--quiet", "-e", ".[dev]"], cwd=root
        )
        if installed.returncode != 0:
            return installed.returncode
        return subprocess.run([str(python), "-m", "pytest", "-q"], cwd=root).returncode
    finally:
        shutil.rmtree(target.parent, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
