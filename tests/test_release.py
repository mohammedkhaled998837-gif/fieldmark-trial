"""The release script has to refuse, or it is not a gate.

Each test here is one way a tag could be made on a tree that is not releasable,
with a runner that answers the way the real commands would.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from release import (
    GATES,
    check_gates,
    check_tag_free,
    check_tree,
    check_version,
    main,
    packaged_version,
    release_refusals,
)

ROOT = Path(__file__).resolve().parent.parent


def fake_runner(*, status: dict[str, int] | None = None, output: dict[str, str] | None = None):
    """A runner that answers per command prefix and records what it was asked."""
    calls: list[tuple[str, ...]] = []
    wanted = status or {}
    texts = output or {}

    def run(command, root):
        calls.append(tuple(command))
        joined = " ".join(command)
        for prefix, code in wanted.items():
            if prefix in joined:
                return code, texts.get(prefix, "")
        for prefix, text in texts.items():
            if prefix in joined:
                return 0, text
        return 0, ""

    run.calls = calls  # type: ignore[attr-defined]
    return run


def test_the_package_version_is_read_from_the_one_place_it_lives() -> None:
    assert packaged_version(ROOT / "src" / "fieldmark" / "version.py")


def test_an_uncommitted_tree_is_refused(tmp_path: Path) -> None:
    runner = fake_runner(output={"git diff --name-only": "src/fieldmark/domain/billing.py"})
    refusals = check_tree(runner, tmp_path)
    assert refusals
    assert "uncommitted" in refusals[0].reason
    assert "src/fieldmark/domain/billing.py" in refusals[0].detail


def test_the_index_is_refreshed_before_the_tree_is_trusted(tmp_path: Path) -> None:
    """A stat cache nobody refreshed can call a changed file clean."""
    runner = fake_runner()
    check_tree(runner, tmp_path)
    assert ("git", "update-index", "--refresh") in runner.calls


def test_a_file_changed_behind_the_cache_is_still_refused(tmp_path: Path) -> None:
    """The check reads the files, not only the cache that remembers them."""
    import os
    import subprocess

    def git(*command: str) -> None:
        subprocess.run(("git", *command), cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", ".")
    git("config", "user.email", "dispatcher@example.com")
    git("config", "user.name", "Dispatcher")
    target = tmp_path / "notes.txt"
    target.write_text("one\n", encoding="utf-8")
    # Older than the index, so git has no reason of its own to read the file again.
    os.utime(target, (1_700_000_000, 1_700_000_000))
    git("add", "notes.txt")
    git("commit", "-q", "-m", "first")

    before = target.stat()
    target.write_text("two\n", encoding="utf-8")
    os.utime(target, (before.st_atime, before.st_mtime))

    def runner(command, root):
        finished = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
        return finished.returncode, finished.stdout

    refusals = check_tree(runner, tmp_path)
    assert refusals
    assert "notes.txt" in refusals[0].detail


def test_a_clean_tree_passes(tmp_path: Path) -> None:
    assert check_tree(fake_runner(), tmp_path) == []


def test_a_version_that_disagrees_with_the_package_is_refused(tmp_path: Path) -> None:
    version_file = tmp_path / "version.py"
    version_file.write_text('__version__ = "1.2.3"\n', encoding="utf-8")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [1.2.3] - 2026-01-01\n", encoding="utf-8")
    refusals = check_version("1.2.4", version_file=version_file, changelog=changelog)
    assert "the package version is not the one being tagged" in [item.reason for item in refusals]


def test_a_changelog_that_is_behind_is_refused(tmp_path: Path) -> None:
    version_file = tmp_path / "version.py"
    version_file.write_text('__version__ = "1.2.4"\n', encoding="utf-8")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [Unreleased]\n\n## [1.2.3] - 2026-01-01\n", encoding="utf-8")
    refusals = check_version("1.2.4", version_file=version_file, changelog=changelog)
    assert [item.reason for item in refusals] == [
        "the newest changelog entry is not the one being tagged"
    ]


def test_a_matching_version_and_changelog_pass(tmp_path: Path) -> None:
    version_file = tmp_path / "version.py"
    version_file.write_text('__version__ = "1.2.4"\n', encoding="utf-8")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [Unreleased]\n\n## [1.2.4] - 2026-01-02\n", encoding="utf-8")
    assert check_version("1.2.4", version_file=version_file, changelog=changelog) == []


def test_an_existing_tag_is_refused(tmp_path: Path) -> None:
    refusals = check_tag_free(fake_runner(status={"rev-parse": 0}), tmp_path, "v1.2.3")
    assert refusals
    assert "already exists" in refusals[0].reason


def test_a_red_gate_is_refused_and_named(tmp_path: Path) -> None:
    runner = fake_runner(status={"mypy": 1}, output={"mypy": "error: bad types"})
    refusals = check_gates(runner, tmp_path)
    assert [item.reason for item in refusals] == ["the types gate is red"]
    assert "bad types" in refusals[0].detail


def test_every_gate_runs_even_when_an_earlier_one_fails(tmp_path: Path) -> None:
    runner = fake_runner(status={"pytest": 1})
    check_gates(runner, tmp_path)
    ran = [" ".join(call) for call in runner.calls]
    assert len(ran) == len(GATES)


def test_the_command_refuses_to_tag_a_dirty_tree(tmp_path: Path, capsys) -> None:
    runner = fake_runner(output={"git status": " M README.md"})
    status = main(["release.py", "0.0.1", "--dry-run"], runner=runner, root=tmp_path)
    assert status == 1
    assert "REFUSED" in capsys.readouterr().err


def test_a_dry_run_never_tags(tmp_path: Path, capsys) -> None:
    version_file = tmp_path / "src" / "fieldmark" / "version.py"
    version_file.parent.mkdir(parents=True)
    version_file.write_text('__version__ = "9.9.9"\n', encoding="utf-8")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [9.9.9] - 2026-01-01\n", encoding="utf-8")
    runner = fake_runner(status={"rev-parse": 1})
    status = main(
        ["release.py", "9.9.9", "--dry-run"],
        runner=runner,
        root=tmp_path,
    )
    assert status == 0
    assert "dry run" in capsys.readouterr().out
    assert not any(call[1] == "tag" for call in runner.calls if len(call) > 1)


def test_the_whole_release_path_reports_every_refusal_at_once(tmp_path: Path) -> None:
    runner = fake_runner(status={"rev-parse": 0, "pytest": 1})
    refusals = release_refusals(runner, tmp_path, "0.0.0")
    reasons = {item.reason for item in refusals}
    assert "that tag already exists" in reasons
    assert "the tests gate is red" in reasons


@pytest.mark.parametrize("version", ["0.0.1", "1.0.0"])
def test_a_tag_is_never_created_for_a_version_the_package_does_not_carry(
    tmp_path: Path, version: str
) -> None:
    runner = fake_runner()
    assert release_refusals(runner, tmp_path, version)


def test_every_gate_ci_blocks_on_blocks_a_release(tmp_path: Path) -> None:
    """A gate that can refuse a push has to refuse a tag, or it is decoration."""
    names = {name for name, _ in GATES}
    assert {
        "tests",
        "coverage",
        "lint",
        "format",
        "types",
        "pylint",
        "security",
    } <= names


def test_the_coverage_gate_uses_the_same_floor_as_ci() -> None:
    """The number in the release script and the number in ci.yml are one number."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    floor = [line for line in workflow.splitlines() if "cov-fail-under" in line]
    assert floor, "ci.yml runs no coverage gate"
    assert "cov-fail-under=92" in floor[0]
    assert ("--cov-fail-under=92") in dict(GATES)["coverage"]


def test_the_ci_only_gates_are_in_the_workflow_and_still_block() -> None:
    """Two kinds of gate, and the workflow ones may not quietly stop blocking."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    lines = workflow.splitlines()

    for step in ("pip-audit over the runtime dependencies", "Build the image"):
        index = next(
            (number for number, line in enumerate(lines) if step in line),
            None,
        )
        assert index is not None, f"{step} is gone from ci.yml"
        block = "\n".join(lines[max(0, index - 3) : index + 1])
        assert "continue-on-error" not in block, f"{step} stopped blocking the push"


#: Each gate that runs without the network, the step CI gives it, and the gate
#: in this script that answers it. A gate here and not in the workflow is a gate
#: a push can skip; a gate in the workflow and not here is a tag that lands on a
#: red tree.
LOCAL_GATES = {
    "Ruff check": "lint",
    "Ruff format": "format",
    "Type check": "types",
    "Pylint": "pylint",
    "Security rules": "security",
    "Test with coverage gate": "coverage",
}

#: The gates that need the network or a docker daemon, which the release machine
#: does not have. They block the push and are named here so they cannot vanish.
CI_ONLY_GATES = ("pip-audit over the runtime dependencies", "Build the image")

#: The one measurement allowed to fail without blocking, and why: duplication is
#: mostly import headers in this tree, and the owner's rule is to record the
#: numbers and leave it red rather than shrink the code to move a metric.
ALLOWED_TO_FAIL = ("Duplication report",)


def _step_block(lines: list[str], name: str) -> str | None:
    index = next((number for number, line in enumerate(lines) if f"- name: {name}" in line), None)
    if index is None:
        return None
    following = []
    for line in lines[index + 1 :]:
        if line.strip().startswith("- name:"):
            break
        following.append(line)
    return "\n".join(following)


def test_every_local_gate_is_in_the_release_and_in_the_workflow() -> None:
    """The two lists are one list: a gate that blocks a push blocks a tag."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    lines = workflow.splitlines()
    release_gates = dict(GATES)

    for step, gate in LOCAL_GATES.items():
        block = _step_block(lines, step)
        assert block is not None, f"{step} is gone from ci.yml"
        assert "continue-on-error" not in block, f"{step} stopped blocking the push"
        assert gate in release_gates, f"{step} blocks a push but not a tag"


def test_the_ci_only_gates_block_and_are_named_as_ci_only() -> None:
    """They need the network or docker; they still have to block the push."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    lines = workflow.splitlines()
    release_gates = dict(GATES)

    for step in CI_ONLY_GATES:
        block = _step_block(lines, step)
        assert block is not None, f"{step} is gone from ci.yml"
        assert "continue-on-error" not in block, f"{step} stopped blocking the push"

    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "CI gates" in contributing
    assert "pip-audit" in contributing
    assert "container build" in contributing
    assert not set(CI_ONLY_GATES) & set(release_gates), (
        "a gate that needs the network or docker cannot run on the release machine"
    )


def test_nothing_else_is_allowed_to_fail_in_the_workflow() -> None:
    """A step that may fail has to be one of the recorded exceptions."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    lines = workflow.splitlines()
    tolerant = {
        line.split("- name:", 1)[1].strip()
        for number, line in enumerate(lines)
        if (
            "- name:" in line
            and "continue-on-error" in _step_block(lines, line.split("- name:", 1)[1].strip())
        )
        or ""
    }
    assert tolerant == set(ALLOWED_TO_FAIL), (
        f"steps allowed to fail: {sorted(tolerant)}; recorded: {sorted(ALLOWED_TO_FAIL)}"
    )


def test_the_audit_reads_the_runtime_set_and_not_the_toolchain() -> None:
    """A tool that never ships must not fail the audit a user's package runs."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from audit_runtime import _read_without_tomllib, runtime_requirements

    shipped = runtime_requirements()
    assert shipped
    assert all("pytest" not in item and "ruff" not in item for item in shipped)
    assert "click>=8.1" in shipped

    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert _read_without_tomllib(text) == shipped


def test_the_workflow_audits_the_runtime_set() -> None:
    """The step that blocks a push has to run the audit that reads that set."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/audit_runtime.py" in workflow
    assert "pip-audit --requirement requirements.lock" not in workflow


def test_a_gate_log_for_this_commit_is_taken_and_another_one_is_not(tmp_path: Path) -> None:
    """A recorded result stands only for the commit and the log that produced it."""
    import importlib.util
    import json
    import subprocess
    import sys

    script = ROOT / "scripts" / "release.py"
    spec = importlib.util.spec_from_file_location("release_under_test", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_under_test"] = module
    spec.loader.exec_module(module)

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "a@b.example"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "A"], cwd=repo, check=True)
    (repo / "file.txt").write_text("one\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "one"], cwd=repo, check=True)

    calls: list[tuple[str, ...]] = []

    def runner(command, root):
        calls.append(tuple(command))
        return 0, ""

    module.check_gates(runner, repo)
    assert calls, "the gates ran the first time"

    calls.clear()
    module.check_gates(runner, repo, reuse=True)
    assert calls == [], "a log for this commit and these gates is taken"

    log_path = repo / module.GATE_LOG
    log = json.loads(log_path.read_text(encoding="utf-8"))
    log["results"]["tests"] = "red"
    log_path.write_text(json.dumps(log), encoding="utf-8")
    calls.clear()
    module.check_gates(runner, repo, reuse=True)
    assert calls, "an edited log does not match its own digest, so the gates run again"

    module.check_gates(runner, repo)
    log = json.loads(log_path.read_text(encoding="utf-8"))
    log["recorded_at"] = "2020-01-01T00:00:00+00:00"
    log["digest"] = module.gate_digest(log["head"], log["results"])
    log_path.write_text(json.dumps(log), encoding="utf-8")
    calls.clear()
    module.check_gates(runner, repo, reuse=True)
    assert calls, "a log older than the limit is not a record of this tree"
