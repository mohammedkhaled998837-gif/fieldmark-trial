"""The install and the suite must both run in the environment just built."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

from scripts import fresh_venv


def test_install_and_suite_use_the_new_environment(tmp_path: Path) -> None:
    with patch.object(fresh_venv.subprocess, "run") as run:
        run.return_value.returncode = 0
        assert fresh_venv.main(["fresh_venv.py", str(tmp_path)]) == 0
    create, install, suite = run.call_args_list
    assert create.args[0][:3] == [sys.executable, "-m", "venv"]
    environment = Path(create.args[0][3])
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    assert install.args[0][:4] == [str(python), "-m", "pip", "install"]
    assert suite.args[0] == [str(python), "-m", "pytest", "-q"]
