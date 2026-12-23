"""local.yaml: this machine's settings, at the project root and not in Git.

    inputs_dir: ~/data/mtc     # the folder of the input files, instead of inputs/ in the project
    skims_dir: /fast/skims     # the folder of the skim stores, instead of the inputs folder
    runs_dir: /scratch/runs    # the folder of the runs, instead of runs/ in the project
    memory: 16                 # GB the run may use, or a percent of the machine's (core.budget)
    cores: 4                   # the cores it may use, in threads and processes (_cores)
    chunk_mb: 256              # the memory budget of each model step, in MB (null: every chooser at once)
    heartbeat: 120             # seconds between the lines a run in blocks says how far it is (core.progress)
    sample: 1000               # as sample: in project.yaml: the households a run uses here
    options: {workplaces: w.csv}   # the project's own options, as options: in project.yaml

Every key may be left out. memory, cores, chunk_mb and heartbeat change how a run is done and never what it
chooses, so this is their only file; seed, run and method change results, so they stay in project.yaml.
Precedence: project.yaml < local.yaml < scenario file < the command's own flags.
"""

from __future__ import annotations

import difflib
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from .. import _cores
from .._yaml import read_yaml
from ..spec import SpecError
from .budget import parse_memory
from .decl import DEFAULT_CHUNK_MB, chunk_mb
from .options import FLAGS, INPUTS_OPTION, SKIMS_OPTION, refuse_settings
from .progress import parse_heartbeat

FILE = "local.yaml"
MACHINE = ("memory", "cores", "chunk_mb", "heartbeat")  # how a run is done on this machine, never what it chooses
KEYS = (INPUTS_OPTION, SKIMS_OPTION, "runs_dir", *MACHINE, "sample", "options")


@dataclass
class Local:
    options: dict = field(
        default_factory=dict
    )  # the project's options, and sample, inputs_dir and skims_dir (core.options)
    runs: Path | None = None  # where runs/ goes, instead of PROJECT/runs
    memory_gb: float | None = None  # the run's own memory in GB, None: the memory available less 10%
    cores: int | None = None  # None: every core
    chunk_mb: float | None = DEFAULT_CHUNK_MB  # None: one chunk
    heartbeat: float | None = None  # None: 120 seconds
    given: dict = field(default_factory=dict)  # the MACHINE keys the file has, as written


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
    for key in (INPUTS_OPTION, SKIMS_OPTION, "runs_dir"):
        if raw.get(key) is not None and not isinstance(raw[key], str):
            raise SpecError(f"{path}: {key}: is a folder, not {raw[key]!r}")
    runs = raw.get("runs_dir")
    return Local(
        {**options, **{k: raw[k] for k in FLAGS if raw.get(k) is not None}},
        (root / str(runs)).expanduser() if runs else None,
        parse_memory(raw.get("memory"), str(path)),
        _cores.parse(raw.get("cores"), str(path)),
        chunk_mb(raw.get("chunk_mb", DEFAULT_CHUNK_MB), str(path)),
        parse_heartbeat(raw.get("heartbeat"), str(path)),
        {k: raw[k] for k in MACHINE if k in raw},
    )


def runs_folder(root: str | Path) -> Path:
    """The folder that holds the project's runs."""
    return read(root).runs or Path(root) / "runs"
