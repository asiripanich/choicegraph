# Checks, CI and setup

Read this before you change a workflow, a dependency or lint settings, or when a check fails or an install does.

## What CI runs

`scripts/container_checks.sh` runs CI's lint and test jobs (lint and tests on Python 3.11 by default; name 3.12, 3.13 or 3.14 to test those), in
Linux Docker containers or, without Docker, directly on the machine; when GitHub Actions can't run, run it once the PR is ready to
merge and record the results in the PR.

`.github/workflows/tests.yml` and `docs-check.yml` run on GitHub's own runners (`ubuntu-latest`, and `windows-latest` and `macos-latest` for the tests), never on a
self-hosted one, because a PR from a fork runs them. The kernel cache comes from `actions/cache`.

`main` can require three checks, which every pull request has: `tests passed` and `browser passed` (the last job of each workflow, green too when only documentation changed) and `sphinx build`. `rerun.yml` asks again for a Mac that GitHub did not give; it never runs a failed test again. The one failed test that is run again, once and inside its own run, is a test of `tests/test_browser_tab.py` whose page crashed in WebKit on macOS, a fault of that engine (`tests/crashed_page.py`). The warnings at the end of the run name it.

`pr-text.yml` fails a pull request whose title, description or commit messages hold a private link or path (`scripts/check_pr_text.py` has the list), and runs again when the description is edited. Its job `no private links` also fails a description whose video cover shows as raw text: write a cover in HTML, `<a href="VIDEO"><img src="COVER" alt="..." width="640"></a>`, never in Markdown.

`browser.yml` clicks through `choicegraph ui` in real browsers (`tests/test_browser.py`, marker `browser`): change a label or a screen of the app and run it with `--browser chrome`.

`scripts/ui_tab/` runs the app inside a browser tab with no server, on Pyodide: `app_in_tab.py` has the app and a run in a worker each (on a phone one worker does both, for its memory), `browser_replacements.py` what stands in for what
Python lacks there (threads, Parquet), `page.js` and `worker.js` join them, and `build.py` makes the page of the docs, with `agencies.py` for ActivitySim's examples in it and `roads.py` for the one with road traffic, whose AequilibraE `aequilibrae_wasm/compile.py` compiles (Linux only; a new version of Pyodide or AequilibraE needs new addresses there). `packed_skims.py` holds the travel times of Brisbane with all its zones in a tenth of the room. `tests/test_ui_tab.py` tests it without a browser and
`tests/test_browser_tab.py` in one (it downloads Python, or takes it from the folder in `PYODIDE`, and keeps the compiled AequilibraE in the one in `CHOICEGRAPH_TAB_CACHE`). A new option of `write_parquet` or `read_parquet` in the core goes in `browser_replacements.py` too. Pyodide has an older Polars (1.33.1) than `pyproject.toml` asks for: code that the tab runs uses nothing that is new in 2.x. Python is 32-bit in a tab, so a whole-number NumPy array that meets an Int64 column needs `dtype=np.int64`.

`docs.yml` also builds the site, with the app in a tab, for a pull request that changes `docs/`, `choicegraph/ui/` or `scripts/ui_tab/`,
and `preview.yml` uploads it to Cloudflare Pages and puts the links at the end of the description (`scripts/preview_link.py`). Only the
owner's pull requests from this repository get one, and nothing is committed. `preview.yml` holds the key to Cloudflare, so it runs
main's copy alone and no file of the pull request; the key is in the environment `preview`, which only main may use. A preview is
public, search engines leave it out, and Cloudflare deletes an old one after 30 days unless it is among the newest 100.

`nightly.yml` fits the 24 models of `examples/mtc/estimate` at night when code changed: `tests/test_example_mtc_estimation.py` has the log-likelihoods it expects and the command.

Every run, PR or main, runs every test (`pytest -q --runslow`): a PR on Python 3.11, split over several machines (`--part`), main and a run started by hand on 3.11 to 3.14 (Windows: 3.11 and 3.14). macOS has one job, on 3.14, on main and in a run started by hand but not on a PR, as GitHub is short of Macs: start one by hand on the branch of a change that is about macOS, and look at main's run after a merge. On a PR the first job that fails cancels the others of its workflow: a cancelled check is not green. Locally, run only the quick relevant tests.

## Dependencies and lint

uv manages the environment: change dependencies with `uv add`/`uv remove` (or edit
`pyproject.toml` and run `uv lock`) and commit `uv.lock`. Run lint, the format check and mypy
before pushing; CI runs the same commands. Ruff checks for bugs, unused `noqa` comments and the order of
imports, and `uv run ruff format .` sets the style (config in `pyproject.toml`). Fix a finding
rather than silencing it; a `# noqa` or `# type: ignore[code]` needs a reason after it.

Type new functions' parameters and returns; narrow `X | None` with a check instead of
ignoring it.

Run `uv run pre-commit install` once per clone. Its hook runs `ruff check --fix` and
`ruff format` on the files you stage (`.pre-commit-config.yaml`, the same ruff version as
the dev group). It is a fast local check only; CI's `ruff check .` and `ruff format --check .` stay the gate.

## AequilibraE on a Mac

AequilibraE on a Mac compiles from source (under a minute): `brew install libomp`, then `uv sync --extra aequilibrae`.

No llvm, `CC` or `CXX`. A sandboxed agent (error: `Unknown linker(s)`, or `~/.cache/uv` not writable) needs:

```
export UV_CACHE_DIR="$TMPDIR/uv-cache"    # keep it set for later uv commands
AR="$(xcode-select -p)/Toolchains/XcodeDefault.xctoolchain/usr/bin/ar" uv sync --extra aequilibrae
```
