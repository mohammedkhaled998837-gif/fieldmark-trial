# Guard files

Files that carry a promise the code cannot enforce on its own, and the test that
fails when one of them is deleted or gutted. `tests/test_guards.py` holds the
list; this page says why each entry is there.

| File | What it guards | Held by |
| --- | --- | --- |
| `README.md` | The command table a new reader follows, including `report tax` | `tests/test_guards.py::test_a_guard_file_still_says_what_it_promised` |
| `docs/command-reference.md` | The worked example, executed line by line by `tests/test_docs_examples.py`, and every command it names | both files above |
| `CONTRIBUTING.md` | The release procedure, and the duplication ceilings with the reason they are where they are | `tests/test_guards.py` |
| `SECURITY.md` | How to report a vulnerability | `tests/test_guards.py` |
| `CHANGELOG.md` | The unreleased section a release reads its version from, and one entry under every release heading: an empty release is an entry filed under the wrong heading | `tests/test_guards.py`, `tests/test_release.py` and `tests/test_hygiene.py` |
| `scripts/release.py` | The only path to a tag | `tests/test_release.py` (each refusal) and `tests/test_guards.py` |
| `.github/workflows/ci.yml` | Which gates block and which report | `tests/test_surfaces.py` and `tests/test_guards.py` |
| `docs/guards.md` | This page | `tests/test_guards.py` |
| `scripts/complexity.py` | The branch count behind the fifteen-path ceiling, measured the same way every time | `tests/test_guards.py::test_no_function_holds_more_than_fifteen_paths` |

A guard file is never deleted and never replaced: a change to one is an edit
inside it, and the suite has to still find what it promised.
