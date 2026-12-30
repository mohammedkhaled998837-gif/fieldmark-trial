# Contributing

## Setting up

```bash
python3 -m pip install -e ".[dev]"
pytest -q
```

## The rules this codebase keeps

- **Layering.** Declarations and schema, then persistence, then domain rules,
  then a thin CLI. A command parses options, calls one domain operation and
  formats the result. Derivation belongs in the domain layer.
- **One write path.** Every statement goes through `Store`. A guard test fails
  if another module reaches for the driver directly.
- **Typed failures.** Raise a `FieldmarkError` subclass with a stable code.
  Never raise a bare `Exception` for something a user can cause.
- **No silent correction.** A value that breaks a rule is refused, not clamped,
  defaulted or rounded.
- **Tests assert outcomes.** Exit statuses, stored values, error codes and
  audit entries. A test that only checks a shape does not count as coverage.
- **Comments explain decisions.** A comment that restates the next line is
  deleted; a docstring that repeats the signature is deleted.

## Before opening a change

```bash
pytest -q
ruff check . && ruff format --check .
mypy
```

All three must pass. New behaviour needs a test that would fail without it.

## Duplication

`python scripts/duplication.py .` reports three measures: duplicate lines (raw
and filtered), repeated six-line blocks, and function pairs whose bodies are at
least 80% alike. CI gates on all three.

The ceilings are a ratchet. They may be lowered; raising one to turn a red gate
green is not allowed. A red gate is reported as red, with the measurement that
made it red.

Two of the three measures reward the opposite of good design: a command layer
built as a declarative table, or a family of resolvers that share one helper,
produces *more* alike function bodies and sibling functions than the same code
written by hand. So they are read as design consistency, not as duplication:
they are printed in every release note, their trend must be flat or falling
across three consecutive measurements, and they do not hold a release tag by
themselves. The filtered duplicate-line figure and the cross-file blocks are
real duplication, and those must be falling. The gate itself keeps failing on
all three; nothing is raised to make it pass.

Current ceilings, measured on the tree that introduced them:

| Measure | Ceiling | What the residue is |
| --- | --- | --- |
| Filtered duplicate lines | 16.4% | Click option declarations, `with store.transaction():` and other one-line idioms that read worse when hidden behind a helper |
| Repeated six-line blocks | 3 | Two test arrangements that differ only in the record they build |
| Near-duplicate function pairs | 7 | The three resolvers that share `_lookup`, and test functions with the same shape |

## Linters

Ruff owns style and formatting. Pylint runs beside it on errors and
warnings only, because a second analyser finds different mistakes: it caught
the CLI commands whose parameter names shadowed the command function itself.

```bash
uv run pylint src/fieldmark
```

## Keeping the dependencies current

The tools are named here because a reader has to know which ones the project
actually runs, not guess from a script name.

- **Locking and upgrading:** `uv` owns `uv.lock`. Run `uv lock --upgrade` on a
  branch, let CI run, and open one change per dependency family so a red build
  points at one package. `requirements.txt` and `requirements.lock` are exported
  from the same lock with `uv export`, so they never drift.
- **Auditing what ships:** `pip-audit`, run over the runtime dependencies by
  `scripts/audit_runtime.py`, and as a blocking step in CI. An advisory in a
  runtime dependency is fixed by upgrading; a development-only one is recorded
  in `SECURITY.md` with its identifier and why it cannot reach a user.
- **Who and when:** the maintainer does both before a release, and CI repeats
  the audit on every push so a new advisory shows up without anyone looking.

## Releasing

A tag says this commit is releasable, so the tag is made by one script and
nothing else:

```bash
uv run python scripts/release.py 0.19.0 --dry-run   # every check, no tag
uv run python scripts/release.py 0.19.0             # tag it
```

The suite has to pass in a virtual environment built from nothing, not only in
the one it was written in:

```bash
python3 -m venv /tmp/fresh && /tmp/fresh/bin/pip install -e ".[dev]"
/tmp/fresh/bin/python -m pytest -q
```

That is the check that catches a test-only library nobody declared. It found
`PyYAML`, which the workflow test reads.

A release on a large tree can outlast the call that started it. Each gate
writes its result to `.git/fieldmark-gates.json` as it passes, against the
commit it ran on, and a second call can finish the release with
`--reuse-gates`: the recorded results are taken only when they are for this
commit, every gate is in the log, the digest over the commit and the results
matches, and the log is younger than thirty minutes. A log from another tree, an
edited log or a stale one runs the gates again. Nothing is skipped, and the same
tests run to the same numbers either way.

It refuses to tag when the tree has uncommitted changes, when the version in
`src/fieldmark/version.py` or the newest `CHANGELOG.md` entry is not the one
being tagged, when the tag already exists, or when any gate is red. The gates
come in two kinds, and both kinds block.

The **local gates** block a tag, because the machine making the tag can run
them: the tests, the coverage floor, lint, format, types, pylint, the security
rules, and a fresh virtual environment built from nothing with the package
installed into it.

The **CI gates** block a push and run in `.github/workflows/ci.yml`, because
they need something the release machine does not have: `pip-audit` needs the
network and the container build needs a docker daemon. A tag does not promise
either of those, so they are not in the release script; a test reads the
workflow and fails if either step loses its blocking power, so nobody can
quietly turn one off.

The duplication report is the one measurement CI prints without failing on, and
the release script does not run it either, so the two agree about what blocks.

A released tag is never moved, deleted or recreated. A release that turns out
to be wrong is fixed by the release after it, and the reason is written in the
changelog.
