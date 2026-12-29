"""Which commit the choicegraph that runs is, when it is not a release: what the docs and the app say in place of the
version's number."""

from __future__ import annotations

import functools
import subprocess
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parents[1]  # of a checkout; of an installed one, the folder that has its packages


@functools.cache  # once: what runs does not change
def commit(root: Path = ROOT) -> str | None:
    """The commit of choicegraph's checkout, unless it is the one that its version is tagged on. None for that release,
    and where there is no checkout."""
    if not (root / ".git").exists():  # so that the repository around a virtual environment is not taken for ours
        return None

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
