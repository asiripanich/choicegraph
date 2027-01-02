"""Which commit the choicegraph that runs is, when it is not a release: what the docs and the app say in place of the
version's number."""

from __future__ import annotations

import functools
import json
import subprocess
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parents[1]  # of a checkout; of an installed one, the folder that has its packages


@functools.cache  # once: what runs does not change
def commit(root: Path = ROOT) -> str | None:
    """The commit of the choicegraph that runs: of its checkout, or of the git repository that it was installed from.
    None for the commit that its version is tagged on, which is a release, and where no commit can be told."""
    if not (root / ".git").exists():  # so that the repository around a virtual environment is not taken for ours
        return _installed_from()

    def git(*args: str) -> str:
        said = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, encoding="utf-8", timeout=10, check=True
        )
        return said.stdout.strip()

    try:
        if f"v{__version__}" in git("tag", "--points-at", "HEAD").split():
            return None
        return git("rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return None


def _installed_from() -> str | None:
    """What an install from git says of itself. The page that runs the app in a tab says the same (scripts/ui_tab/build.py)."""
    try:
        vcs = json.loads(distribution("choicegraph").read_text("direct_url.json") or "{}").get("vcs_info", {})
    except (PackageNotFoundError, ValueError):
        return None
    return None if vcs.get("requested_revision") == f"v{__version__}" else vcs.get("commit_id")


def said() -> dict[str, str | None]:
    """What a page of the app shows beside its name (ui/static/version.js)."""
    return {"version": __version__, "commit": commit()}
