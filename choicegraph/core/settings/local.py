"""local.yaml: this machine's settings, at the project root and not in Git.

    inputs_dir: ~/data/mtc     # the folder of the input files, instead of inputs/ in the project
    skims_dir: /fast/skims     # the folder of the skim stores, instead of the inputs folder
    runs_dir: /scratch/runs    # the folder of the runs, instead of runs/ in the project
    memory: 16                 # GB the run may use, or a percent of the machine's (core.parallel.budget)
    cores: 4                   # the cores it may use, in threads and processes (machine.cores)
    chunk_mb: 512              # the memory budget of each model step, in MB (null: every chooser at once)
    max_workers: 32            # the most blocks at once, as `choicegraph tune` found (max_workers_cores: on how many cores)
    heartbeat: 120             # seconds between the lines a run in blocks says how far it is (core.reporting.progress)
    sample: 1000               # as sample: in project.yaml: the households a run uses here
    options: {workplaces: w.csv}   # the project's own options, as options: in project.yaml

Every key may be left out. memory, cores, max_workers, chunk_mb and heartbeat change how a run is done and never what it
chooses, so this is their only file; seed, run and method change results, so they stay in project.yaml.
Precedence: project.yaml < local.yaml < scenario file < the command's own flags.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from ..._closest_name import near
from ..._yaml import read_yaml
from ...errors import SpecError
from ...machine import cores as _cores
from ...machine.memory import parse_memory
from ...yaml_lines import at_file
from ..packages.declarations import DEFAULT_CHUNK_MB, chunk_mb
from ..reporting.progress import parse_heartbeat
from ..world.skim_catalog import INPUTS_OPTION, SKIMS_OPTION
from .options import FLAGS, refuse_settings

FILE = "local.yaml"
MACHINE = (
    "memory",
    "cores",
    "max_workers",
    "max_workers_cores",
    "chunk_mb",
    "heartbeat",
)  # how a run is done on this machine, never what it chooses
KEYS = (INPUTS_OPTION, SKIMS_OPTION, "runs_dir", *MACHINE, "sample", "options")


@dataclass
class Local:
    options: dict = field(
        default_factory=dict
    )  # the project's options, and sample, inputs_dir and skims_dir (core.settings.options)
    runs: Path | None = None  # where runs/ goes, instead of PROJECT/runs
    memory_gb: float | None = None  # the run's own memory in GB, None: the memory available less 10%
    cores: int | None = None  # None: every core
    max_workers: int | None = None  # the most blocks at once (`choicegraph tune`), None: by the cores
    max_workers_cores: int | None = None  # the machine's cores when it was found
    chunk_mb: float | None = DEFAULT_CHUNK_MB  # None: one chunk
    heartbeat: float | None = None  # None: 120 seconds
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
            _whole(raw.get("max_workers"), "max_workers"),
            _whole(raw.get("max_workers_cores"), "max_workers_cores"),
            chunk_mb(raw.get("chunk_mb", DEFAULT_CHUNK_MB), FILE),
            parse_heartbeat(raw.get("heartbeat"), FILE),
            {k: raw[k] for k in MACHINE if k in raw},
        )


def _whole(value: object, key: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SpecError(f"{FILE}: {key} is a whole number from 1, not {value!r}")
    return value


TUNED = "# found by `choicegraph tune`"


def save_max_workers(root: str | Path, at_once: int, cores: int, comment: str) -> Path:
    """Write `max_workers:` and the cores it was found on to local.yaml of the project at `root`, leaving every other line
    as it is. comment: after the TUNED line that says who wrote them."""
    path = Path(root) / FILE
    was = path.read_text(encoding="utf-8") if path.exists() else None
    ours = ("max_workers:", "max_workers_cores:", TUNED)
    kept = [line for line in (was or "").splitlines() if not line.startswith(ours)]
    while kept and not kept[-1].strip():
        kept.pop()
    lines = [*kept, f"{TUNED}: {comment}", f"max_workers: {at_once}", f"max_workers_cores: {cores}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        read(root)
    except Exception:  # a file in a layout that a line cannot be added to: as it was
        if was is None:
            path.unlink()
        else:
            path.write_text(was, encoding="utf-8")
        raise
    return path


def runs_folder(root: str | Path) -> Path:
    """The folder that holds the project's runs."""
    return read(root).runs or Path(root) / "runs"
