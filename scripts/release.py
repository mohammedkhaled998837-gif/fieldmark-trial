#!/usr/bin/env python3
"""The only way a tag is made.

A tag is a promise that this commit is releasable: the tree is committed, the
version in the package and the newest changelog entry agree with the tag, the
tag does not already exist, and every gate that judges the code is green. This
script refuses to tag unless all of that holds, and ``--dry-run`` runs the same
checks without touching a tag.

An existing tag is never moved, deleted or recreated: a release that turns out
to be wrong is fixed by the release after it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "src" / "fieldmark" / "version.py"
CHANGELOG = ROOT / "CHANGELOG.md"


def tool(name: str) -> str:
    """The tool installed beside the interpreter running this script."""
    beside = Path(sys.executable).parent / name
    return str(beside) if beside.exists() else name


#: Every gate that can say the code is not releasable, in the order they run.
GATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # The same gates CI runs, in the same order, so a tag can never land on a
    # tree whose continuous integration is red: a gate that can refuse a push
    # refuses a release too, or it is not a gate.
    ("tests", (sys.executable, "-m", "pytest", "-q")),
    ("coverage", (sys.executable, "-m", "pytest", "-q", "--cov", "--cov-fail-under=92")),
    ("lint", (tool("ruff"), "check", ".")),
    ("format", (tool("ruff"), "format", "--check", ".")),
    ("types", (tool("mypy"),)),
    ("pylint", (tool("pylint"), "src/fieldmark")),
    ("security", (tool("ruff"), "check", "--select", "S", "src/fieldmark")),
    # The environment the package is installed into, not the one it is written
    # in: a dependency nobody declared passes every gate above and fails here.
    ("fresh-venv", (sys.executable, "scripts/fresh_venv.py")),
)

Runner = Callable[[Sequence[str], Path], "tuple[int, str]"]

#: Where the gate results for one commit are kept. It sits inside the git
#: directory, so it is not a file of the project and never shows up in a diff,
#: and it is thrown away with the clone it belongs to.
GATE_LOG = Path(".git") / "fieldmark-gates.json"

#: How old a recorded gate result may be before it has to be run again: a tree
#: that was green half a day ago says nothing about the tree now.
GATE_LOG_MINUTES = 30

#: Files hashed per call, which keeps the command line short enough for Windows.
HASH_BATCH = 64


def gate_digest(head: str, results: dict[str, str]) -> str:
    """One hash over the commit and the gate results, so a log cannot be edited."""
    material = json.dumps({"head": head, "results": results}, sort_keys=True)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def recorded_gates(root: Path) -> dict:
    """The gate log for this checkout, or nothing when there is not one."""
    path = root / GATE_LOG
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record_gate(root: Path, name: str, result: str) -> None:
    """Put one gate's result in the log against the commit it was run on."""
    status, head = run_command(("git", "rev-parse", "HEAD"), root)
    if status != 0:
        return
    head = head.strip()
    log = recorded_gates(root)
    if log.get("head") != head:
        log = {"head": head, "results": {}, "recorded_at": ""}
    log["results"][name] = result
    log["recorded_at"] = datetime.now(timezone.utc).isoformat()
    log["digest"] = gate_digest(head, log["results"])
    (root / GATE_LOG).write_text(json.dumps(log, indent=2, sort_keys=True), encoding="utf-8")


@dataclass(frozen=True)
class Refusal:
    """Why the release cannot go ahead, and what the operator should look at."""

    reason: str
    detail: str


def run_command(command: Sequence[str], root: Path) -> tuple[int, str]:
    """Run a command in the repository, returning its status and its output."""
    completed = subprocess.run(list(command), cwd=root, capture_output=True, text=True, check=False)
    return completed.returncode, (completed.stdout + completed.stderr).strip()


def packaged_version(path: Path = VERSION_FILE) -> str:
    """The version the package reports about itself."""
    match = re.search(r'__version__ = "([^"]+)"', path.read_text(encoding="utf-8"))
    if match is None:
        raise SystemExit(f"{path} records no __version__")
    return match.group(1)


def changelog_version(path: Path = CHANGELOG) -> str:
    """The newest released entry, ignoring an Unreleased section."""
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^## \[(\d+\.\d+\.\d+)\]", line)
        if match is not None:
            return match.group(1)
    raise SystemExit(f"{path} holds no released version")


def rewritten_paths(runner: Runner, root: Path) -> list[str]:
    """Tracked files whose contents differ from the index, whatever their dates say.

    On Windows an edit that keeps the size and the timestamp survives an index
    refresh, so git is asked to hash the files as it would when adding them.
    """
    status, listing = runner(("git", "ls-files", "--stage", "-z"), root)
    if status != 0:
        return ["<git ls-files failed>"]
    tracked: dict[str, str] = {}
    for row in listing.split("\0"):
        if row.startswith("100"):
            metadata, path = row.split("\t", 1)
            tracked[path] = metadata.split()[1]
    paths = list(tracked)
    changed: list[str] = []
    for offset in range(0, len(paths), HASH_BATCH):
        batch = paths[offset : offset + HASH_BATCH]
        status, output = runner(("git", "hash-object", "--", *batch), root)
        # Line-ending warnings come back in the same text as the hashes.
        hashes = re.findall(r"^[0-9a-f]{40,64}$", output, re.MULTILINE)
        if status != 0 or len(hashes) != len(batch):
            return ["<git hash-object failed>"]
        changed.extend(
            path for path, digest in zip(batch, hashes, strict=True) if digest != tracked[path]
        )
    return changed


def uncommitted_paths(runner: Runner, root: Path) -> list[str]:
    """Files with changes that are not committed, staged ones included.

    ``git status`` answers from the index's stat cache, and a cache nobody has
    refreshed can report a changed file as clean, which would let a tag land on
    a tree holding work that was never committed. The index is refreshed first,
    then the worktree and the index are both compared against HEAD, and either
    difference refuses the release. A tree that looks clean is then confirmed by
    the contents of its files.
    """
    # ``update-index --refresh`` exits non-zero when it had work to do, which is
    # exactly the state this check is about, so its status is not an error here.
    runner(("git", "update-index", "--refresh"), root)
    changed: list[str] = []
    for command in (
        ("git", "diff", "--name-only"),
        ("git", "diff", "--cached", "--name-only"),
    ):
        status, output = runner(command, root)
        if status != 0:
            return ["<git diff failed>"]
        changed.extend(line.strip() for line in output.splitlines() if line.strip())
    return sorted(set(changed)) or rewritten_paths(runner, root)


def tag_exists(runner: Runner, root: Path, tag: str) -> bool:
    status, _ = runner(("git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"), root)
    return status == 0


def check_tree(runner: Runner, root: Path) -> list[Refusal]:
    dirty = uncommitted_paths(runner, root)
    if dirty:
        return [
            Refusal(
                "the tree has uncommitted changes",
                "commit or revert these first: " + ", ".join(dirty[:5]),
            )
        ]
    return []


def check_version(
    wanted: str, *, version_file: Path = VERSION_FILE, changelog: Path = CHANGELOG
) -> list[Refusal]:
    found: list[Refusal] = []
    if not version_file.exists():
        return [Refusal("the package version file is missing", str(version_file))]
    if not changelog.exists():
        return [Refusal("the changelog is missing", str(changelog))]
    packaged = packaged_version(version_file)
    if packaged != wanted:
        found.append(
            Refusal(
                "the package version is not the one being tagged",
                f"version.py says {packaged}, the tag would say {wanted}",
            )
        )
    newest = changelog_version(changelog)
    if newest != wanted:
        found.append(
            Refusal(
                "the newest changelog entry is not the one being tagged",
                f"CHANGELOG says {newest}, the tag would say {wanted}",
            )
        )
    return found


def check_tag_free(runner: Runner, root: Path, tag: str) -> list[Refusal]:
    if tag_exists(runner, root, tag):
        return [
            Refusal(
                "that tag already exists",
                f"{tag} is already in the repository; a released tag is never moved"
                " or recreated, so the next release is the one that fixes it",
            )
        ]
    return []


def check_gates(runner: Runner, root: Path, *, reuse: bool = False) -> list[Refusal]:
    """Run every gate, or take the recorded results when they are for this commit.

    A release on a big tree can outlast the call that started it, so the results
    are recorded against the commit as each gate finishes. ``reuse`` takes them
    only when every one of them is there, for this exact commit, with the digest
    that commit produced, and no older than the limit: anything else runs the
    gates again rather than trust a log from another tree.
    """
    found: list[Refusal] = []
    recorded = recorded_gates(root) if reuse else {}
    for name, command in GATES:
        if recorded.get("results", {}).get(name) == "green" and _log_trustworthy(root, recorded):
            continue
        status, output = runner(command, root)
        record_gate(root, name, "green" if status == 0 else "red")
        if status != 0:
            tail = " | ".join(output.splitlines()[-3:])
            found.append(Refusal(f"the {name} gate is red", tail))
    return found


def _log_trustworthy(root: Path, log: dict) -> bool:
    """Whether a recorded result may stand for a gate run now."""
    if not log:
        return False
    status, head = run_command(("git", "rev-parse", "HEAD"), root)
    if status != 0 or log.get("head") != head.strip():
        return False
    if log.get("digest") != gate_digest(log["head"], log.get("results", {})):
        return False
    try:
        recorded_at = datetime.fromisoformat(log["recorded_at"])
    except (KeyError, ValueError):
        return False
    return datetime.now(timezone.utc) - recorded_at < timedelta(minutes=GATE_LOG_MINUTES)


def release_refusals(
    runner: Runner, root: Path, wanted: str, *, reuse: bool = False
) -> list[Refusal]:
    """Every reason this release cannot go ahead, empty when it can."""
    tag = f"v{wanted}"
    return [
        *check_tree(runner, root),
        *check_version(
            wanted,
            version_file=root / "src" / "fieldmark" / "version.py",
            changelog=root / "CHANGELOG.md",
        ),
        *check_tag_free(runner, root, tag),
        *check_gates(runner, root, reuse=reuse),
    ]


def write_bundle(runner: Runner, root: Path) -> int:
    """Write the whole history to one file, so a reader can measure it.

    A working copy is not the repository: the tags, the branches and every
    version a file ever had live in the objects, and a measurement that cannot
    see them is measuring half the work. The bundle carries all of it.
    """
    # A fixed, world-writable directory is what a caller asked for: the bundle
    # is a copy of a repository that is already on this machine, and the name
    # is the repository's own.
    target = Path("/tmp") / f"{root.name}.bundle"  # noqa: S108
    # git refuses to overwrite a bundle, and a run that was killed leaves its
    # lock behind, so both the file and the lock go before a new one is written:
    # a bundle from an earlier release is not the history this tag stands on.
    for stale in (target, target.with_suffix(target.suffix + ".lock")):
        if stale.exists():
            stale.unlink()
    status, output = runner(("git", "bundle", "create", str(target), "--all"), root)
    if status != 0:
        print(f"bundle failed: {output}", file=sys.stderr)
        return 1
    print(f"bundle at {target}")
    return 0


def create_tag(runner: Runner, root: Path, wanted: str) -> int:
    status, output = runner(("git", "tag", "-a", f"v{wanted}", "-m", f"Release {wanted}"), root)
    if status != 0:
        print(f"tagging failed: {output}", file=sys.stderr)
        return 1
    print(f"tagged v{wanted}")
    return 0


def main(argv: list[str], runner: Runner = run_command, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description="Tag a release, or refuse to.")
    parser.add_argument("version", help="The version to tag, without the leading v.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run every check and report, without making a tag.",
    )
    parser.add_argument(
        "--reuse-gates",
        action="store_true",
        help="Take the gates recorded for this commit, when the log is this commit's"
        " and younger than the limit, instead of running them again.",
    )
    args = parser.parse_args(argv[1:])
    wanted = args.version.removeprefix("v")

    refusals = release_refusals(runner, root, wanted, reuse=args.reuse_gates)
    if refusals:
        for refusal in refusals:
            print(f"REFUSED: {refusal.reason} - {refusal.detail}", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"dry run: every check passed, v{wanted} would be tagged")
        return 0
    tagged = create_tag(runner, root, wanted)
    if tagged != 0:
        return tagged
    return write_bundle(runner, root)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
