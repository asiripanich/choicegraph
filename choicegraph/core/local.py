"""local.yaml: this machine's settings, at the project root and not in Git.

    inputs: ~/data/mtc         # the folder of the input files, instead of inputs/ in the project
    skims: /fast/skims         # the folder of the skim stores, instead of the inputs folder
    runs: /scratch/runs        # the folder of the runs, instead of runs/ in the project
    sample: 1000               # as sample: in project.yaml: the households a run uses here
    options: {workplaces: w.csv}   # the project's own options, as options: in project.yaml

Every key may be left out, and nothing else goes here: seed, run and method change results, so they stay in
project.yaml. Precedence: project.yaml < local.yaml < scenario file < the command's own flags.
"""

from __future__ import annotations

import difflib
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from .._yaml import read_yaml
from ..spec import SpecError
from .options import FLAGS, INPUTS_OPTION, SKIMS_OPTION, refuse_settings

FILE = "local.yaml"
KEYS = ("inputs", "skims", "runs", "sample", "options")


@dataclass
class Local:
    options: dict = field(default_factory=dict)  # the project's options, and sample, inputs and skims (core.options)
    runs: Path | None = None  # where runs/ goes, instead of PROJECT/runs


def read(root: str | Path, known: Collection[str] | None = None) -> Local:
    """local.yaml of the project at `root` (nothing when there is none). With `known`, the project's
    own options, an option the project does not have is an error that names the closest one."""
    root = Path(root)
    path = root / FILE
    if not path.exists():
        return Local()
    raw = read_yaml(path) or {}
    if not isinstance(raw, dict) or set(raw) - set(KEYS):
        extra = sorted(set(raw) - set(KEYS)) if isinstance(raw, dict) else [raw]
        raise SpecError(
            f"{path}: local.yaml takes {', '.join(f'{k}:' for k in KEYS)}, not {', '.join(map(str, extra))}"
            " (seed, run and method change results, so they stay in project.yaml)"
        )
    options = raw.get("options") or {}
    if not isinstance(options, dict):
        raise SpecError(f"{path}: options: is a mapping of option names to values")
    refuse_settings(options, f"{path}: options")
    if known is not None:
        for key in options:
            if key not in known:
                close = difflib.get_close_matches(key, list(known), n=1)
                hint = f"; did you mean {close[0]!r}?" if close else ""
                raise SpecError(f"{path}: option {key!r} is not one of project.yaml's options{hint}")
    for key in (INPUTS_OPTION, SKIMS_OPTION, "runs"):
        if raw.get(key) is not None and not isinstance(raw[key], str):
            raise SpecError(f"{path}: {key}: is a folder, not {raw[key]!r}")
    runs = raw.get("runs")
    return Local(
        {**options, **{k: raw[k] for k in FLAGS if raw.get(k) is not None}},
        (root / str(runs)).expanduser() if runs else None,
    )


def runs_folder(root: str | Path) -> Path:
    """The folder that holds the project's runs."""
    return read(root).runs or Path(root) / "runs"
