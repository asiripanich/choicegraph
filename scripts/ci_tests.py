#!/usr/bin/env python
"""CI's test step: on a pull request, run only the tests a change affects; on main, run all and record.

    uv run python scripts/ci_tests.py            # what .github/workflows/tests.yml runs

How it works (pytest-testmon, which tracks which function bodies each test ran):

- A push to main (and a manual run on main) runs every test traced (`--testmon-noselect`, about 400 s
  instead of 220) and, when they all pass, saves testmon's database as the *record* of that commit.
- A pull request copies the record and runs `--testmon-nocollect`: the tests that ran a function whose
  body differs from the record's, the tests that are new, and nothing else. The record is only read.
- A pull request runs every test, as before, when it cannot trust the record: there is none, it comes
  from a commit this checkout lacks, or a file changed that testmon cannot see (`needs_full_run`).

The record lives in `CHOICEGRAPH_TESTMON` (restored from the Actions cache in CI; default
~/.cache/choicegraph-testmon). Cloud and local runs do not use this script. See AGENTS.md.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Python files whose code runs in spawned processes (testmon traces only the parent), or that
# change what every test does, or that test the tracing itself: a change to one runs everything.
ALWAYS_FULL = frozenset(
    {
        "tests/conftest.py",
        "choicegraph/compile_kernels.py",
        "choicegraph/core/blocks.py",
        "choicegraph/core/team.py",
        "choicegraph/core/combine.py",
        "choicegraph/core/passes.py",
        "choicegraph/core/merge.py",
    }
)
# Files no test reads and that no code runs from: a change to them needs no test.
NO_TESTS = ("docs/", "CHANGELOG.md", "README.md", "LICENSE", "NOTICE", "AGENTS.md")
# Tests that read what testmon cannot see (docs/*.md, AGENTS.md) and take about a second: a
# pull request always runs them, however little it changed.
READ_OTHER_FILES = ("tests/test_docs_examples.py", "tests/test_agents_md.py")


def needs_full_run(changed: list[str]) -> str | None:
    """Why a change needs every test, or None when testmon can pick the tests.

    testmon sees Python only: any other file that tests read (specs, starters, test data,
    `wiring.yaml`, the lockfile, workflows, scripts, benchmarks, examples) forces a full run, so the
    rule is a list of what is safe, not of what is not.
    """
    for path in changed:
        if path in ALWAYS_FULL:
            return f"{path} changed (runs in other processes, or changes every test)"
        if path.endswith(".py") and path.startswith(("choicegraph/", "tests/")):
            continue
        if path in NO_TESTS or path.startswith(NO_TESTS):
            continue
        return f"{path} changed (a file testmon cannot see)"
    return None


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def record_dir() -> Path:
    return Path(os.environ.get("CHOICEGRAPH_TESTMON") or Path.home() / ".cache" / "choicegraph-testmon")


def current_record(folder: Path) -> tuple[str, Path] | None:
    """(commit, database) of the record, or None."""
    try:
        sha = (folder / "current").read_text().strip()
    except OSError:
        return None
    db = folder / f"testmon-{sha}.db"
    return (sha, db) if sha and db.is_file() else None


def publish(db: Path, folder: Path, sha: str) -> None:
    """Make `db` the record of `sha`: whole files, renamed into place, so a reader sees the old record or the new."""
    folder.mkdir(parents=True, exist_ok=True)
    before = current_record(folder)
    tmp = folder / f".tmp-{os.getpid()}"
    src, dst = sqlite3.connect(db), sqlite3.connect(tmp)
    with dst:
        src.backup(dst)  # one consistent file, whatever the journal held
    src.close()
    dst.close()
    os.replace(tmp, folder / f"testmon-{sha}.db")
    (folder / ".tmp-current").write_text(sha + "\n")
    os.replace(folder / ".tmp-current", folder / "current")
    keep = {
        f"testmon-{sha}.db",
        before[1].name if before else "",
    }  # the previous one stays for a pull request that started before
    for stale in folder.glob("testmon-*.db"):
        if stale.name not in keep:
            stale.unlink(missing_ok=True)


def pytest(*args: str, db: Path | None = None) -> int:
    env = dict(os.environ)
    if db is not None:
        env["TESTMON_DATAFILE"] = str(db)
    cmd = ["uv", "run", "pytest", "-q", "--runslow", *args]
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT, env=env).returncode


def say(text: str) -> None:
    print(f"\n=== {text}\n", flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n\n")


def main() -> int:
    event, ref = os.environ.get("GITHUB_EVENT_NAME", ""), os.environ.get("GITHUB_REF", "")
    folder = record_dir()
    work = ROOT / ".testmondata-ci"
    for leftover in work.parent.glob(".testmondata-ci*"):
        leftover.unlink()

    if event != "pull_request":
        if ref == "refs/heads/main":
            sha = _git("rev-parse", "HEAD").strip()
            code = pytest("--testmon-noselect", db=work)
            if code == 0:
                publish(work, folder, sha)
                say(f"tests: every test ran traced; the record in {folder} is now commit {sha[:10]}")
            else:
                say("tests: failed; the record stays as it was (it is only saved from a green run on main)")
            return code
        say("tests: every test ran (not main, not a pull request, so no record is read or written)")
        return pytest()

    record = current_record(folder)
    if record is None:
        say(f"tests: every test ran: there is no record in {folder} yet (the next green run on main makes one)")
        return pytest()
    sha, db = record
    try:
        changed = _git("diff", "--name-only", sha, "HEAD").split()
    except subprocess.CalledProcessError:
        say(f"tests: every test ran: the record's commit {sha[:10]} is not in this checkout")
        return pytest()
    why = needs_full_run(changed)
    if why:
        say(f"tests: every test ran: {why} (since the record, commit {sha[:10]})")
        return pytest()

    shutil.copyfile(db, work)  # the pull request only reads the record
    code = pytest("--testmon-nocollect", db=work)
    if code == 5:  # nothing was affected
        code = 0
    if code == 0:
        code = pytest(*READ_OTHER_FILES)
    say(
        f"tests: only the tests that a change since main's commit {sha[:10]} affects ran "
        f"({len(changed)} files changed), and {', '.join(Path(p).name for p in READ_OTHER_FILES)}"
    )
    return code


if __name__ == "__main__":
    sys.exit(main())
