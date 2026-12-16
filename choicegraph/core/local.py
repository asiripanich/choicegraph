"""local.yaml: this machine's settings, at the project root and not in Git.

It takes two keys and nothing else: `options:` (the same keys as project.yaml's options, so a
path or a sample size) and `runs:` (another folder for the runs). Seed, packages and method
change results, so they stay in project.yaml. Precedence: project.yaml < local.yaml < scenario
file < `--option`.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path

from .._yaml import load_yaml
from ..spec import SpecError

FILE = "local.yaml"
KEYS = ("options", "runs")


@dataclass
class Local:
    options: dict = field(default_factory=dict)
    runs: Path | None = None  # where runs/ goes, instead of PROJECT/runs


def read(root: str | Path, known: dict | None = None) -> Local:
    """local.yaml of the project at `root` (nothing when there is none). With `known`, the project's
    own options, an option the project does not have is an error that names the closest one."""
    root = Path(root)
    path = root / FILE
    if not path.exists():
        return Local()
    raw = load_yaml(path.read_text()) or {}
    if not isinstance(raw, dict) or set(raw) - set(KEYS):
        extra = sorted(set(raw) - set(KEYS)) if isinstance(raw, dict) else [raw]
        raise SpecError(
            f"{path}: local.yaml takes options: and runs:, not {', '.join(map(str, extra))}"
            " (seed, packages and method change results, so they stay in project.yaml)"
        )
    options = raw.get("options") or {}
    if not isinstance(options, dict):
        raise SpecError(f"{path}: options: is a mapping of option names to values")
    if known is not None:
        for key in options:
            if key not in known:
                close = difflib.get_close_matches(key, list(known), n=1)
                hint = f"; did you mean {close[0]!r}?" if close else ""
                raise SpecError(f"{path}: option {key!r} is not one of project.yaml's options{hint}")
    runs = raw.get("runs")
    return Local(dict(options), (root / str(runs)).expanduser() if runs else None)


def runs_folder(root: str | Path) -> Path:
    """The folder that holds the project's runs."""
    return read(root).runs or Path(root) / "runs"
