"""local.yaml: this machine's settings, at the project root and not in Git.

    inputs_dir: ~/data/mtc     # the folder of the input files, instead of inputs/ in the project
    skims_dir: /fast/skims     # the folder of the skim stores, instead of the inputs folder
    runs_dir: /scratch/runs    # the folder of the runs, instead of runs/ in the project
    memory: 16                 # GB the run may use, or a percent of the machine's (core.parallel.budget)
    cores: 4                   # the cores it may use, in threads and processes (machine.cores)
    chunk_mb: 256              # the memory budget of each model step, in MB (null: every chooser at once)
    heartbeat: 120             # seconds between the lines a run in blocks says how far it is (core.reporting.progress)
    sample: 1000               # as sample: in project.yaml: the households a run uses here
    options: {workplaces: w.csv}   # the project's own options, as options: in project.yaml
    ask: {model: claude-opus-5-6}  # the language model that Ask of the browser app asks, with address: and key: (ui/ask.py)

Every key may be left out. memory, cores, chunk_mb and heartbeat change how a run is done and never what it
chooses, so this is their only file; seed, run and method change results, so they stay in project.yaml.
Precedence: project.yaml < local.yaml < scenario file < the command's own flags.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from ..._near import near
from ..._yaml import read_yaml
from ...errors import SpecError
from ...machine import cores as _cores
from ...machine.memory import parse_memory
from ...yaml_lines import at_file
from ..packages.decl import DEFAULT_CHUNK_MB, chunk_mb
from ..reporting.progress import parse_heartbeat
from ..world.catalog import INPUTS_OPTION, SKIMS_OPTION
from .options import FLAGS, refuse_settings

FILE = "local.yaml"
MACHINE = ("memory", "cores", "chunk_mb", "heartbeat")  # how a run is done on this machine, never what it chooses
KEYS = (INPUTS_OPTION, SKIMS_OPTION, "runs_dir", *MACHINE, "sample", "options", "ask")


@dataclass
class Local:
    options: dict = field(
        default_factory=dict
    )  # the project's options, and sample, inputs_dir and skims_dir (core.settings.options)
    runs: Path | None = None  # where runs/ goes, instead of PROJECT/runs
    memory_gb: float | None = None  # the run's own memory in GB, None: the memory available less 10%
    cores: int | None = None  # None: every core
    chunk_mb: float | None = DEFAULT_CHUNK_MB  # None: one chunk
    heartbeat: float | None = None  # None: 120 seconds
    ask: dict = field(
        default_factory=dict, repr=False
    )  # model, address and key; never in `given`, which commands print
    given: dict = field(default_factory=dict)  # the MACHINE keys the file has, as written


def read(root: str | Path, known: Collection[str] | None = None) -> Local:
    """local.yaml of the project at `root` (nothing when there is none). With `known`, the project's
    own options, an option the project does not have is an error that names the closest one."""
    path = Path(root) / FILE
    if not path.exists():
        return Local()
    with at_file(path):
        raw = read_yaml(path, kind="local") or {}
        for key in raw.keys():  # a file that is a text has none, and at_file then says what it should be
            if key not in KEYS:
                stay = " (seed, run and method change results, so they stay in project.yaml)"
                takes = ", ".join(f"{k}:" for k in KEYS)
                raise SpecError(f"{key}: {FILE} takes {takes}, not {key}{near(str(key), KEYS, stay)}")
        options = raw.get("options") or {}
        refuse_settings(options, "options")
        for key in options:
            if known is not None and key not in known:
                raise SpecError(f"options.{key}: {key!r} is not one of project.yaml's options{near(key, known)}")
        runs = raw.get("runs_dir")
        return Local(
            {**options, **{k: raw[k] for k in FLAGS if raw.get(k) is not None}},
            (path.parent / runs).expanduser() if runs else None,
            parse_memory(raw.get("memory"), FILE),
            _cores.parse(raw.get("cores"), FILE),
            chunk_mb(raw.get("chunk_mb", DEFAULT_CHUNK_MB), FILE),
            parse_heartbeat(raw.get("heartbeat"), FILE),
            dict(raw.get("ask") or {}),
            {k: raw[k] for k in MACHINE if k in raw},
        )


def runs_folder(root: str | Path) -> Path:
    """The folder that holds the project's runs."""
    return read(root).runs or Path(root) / "runs"
