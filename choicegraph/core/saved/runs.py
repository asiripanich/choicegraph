"""Where a run is saved, and the record it keeps of itself in run.json.

`choicegraph run PROJECT` saves to `PROJECT/runs/NAME`: NAME is `--name`, else the flow's name when project.yaml
names several flows and this one is not the first, else `base`. A run's
folder holds `run.json` first of all. It is written when the run starts (`status: running`, the
process, the time) and again when it ends (`finished`, `failed` with the message, or `stopped`), so
a reader knows what a folder is without opening anything else, and a second run is not started
over one that is still writing. A rerun under the same name replaces the run: the folder is cleared
first, and only a folder that holds a run.json is ever cleared.

`finished` is the last thing a save writes, so a folder that says so has every file. The `key` in run.json is new
each time a run begins or is saved in the folder (`Record.start`). It tells a run from another that took its
folder (`claim`), which every run looks for before each step. While a run goes, run.json also names its process, by id
and machine, and when that process wrote it (`going`).

A run folder also keeps `config/`: a copy of what the run was made from (project.yaml, the input adapter
and the project's own packages/), so a run opens with the specs and coefficients that made it even after
the project is edited, moved or renamed (`Project.load` reads them from there, and the inputs from the
recorded project folder). Extensions that ship with choicegraph are not copied: run.json records
choicegraph's version. local.yaml is not copied either; the options it set are in run.json.

Paths inside a run folder are relative to it (a skim version, the project), so a run folder can be
moved or zipped. The project is recorded relative to the run folder when the run is under it
(`../..`), else as an absolute path. A scenario is recorded by its name, with the names of those that it starts from
(`scenario_extends`), and a scenario file that is not one of scenarios/ by its path too (`scenario_file`, from the project's
folder when it is inside it).
"""

from __future__ import annotations

import contextlib
import errno
import filecmp
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from functools import partial
from pathlib import Path

import yaml

from ..._yaml import read_yaml
from ...errors import SpecError
from ...machine import interrupt
from ...machine.files import insist
from ...machine.start_process import alive, began_at
from ...spec_files import named_file, names_in_spec, with_named_specs
from ..editing import change_log
from ..packages import entity_files
from ..packages.declarations import PackageDecl
from ..packages.run_order import DEFAULT_FLOW
from ..reporting.colour import mark
from ..settings import extends, scenarios, segments
from ..tables import constants as constants_file, summaries
from ..world.inputs import SAMPLE_OPTION

DEFAULT_NAME = "base"
RUNS = "runs"
CONFIG = "config"  # a run's copy of what it was made from
# the line of run.log that says why a scenario's run takes no steps from another one (core.reused_steps); the app reads it
EVERY_STEP = "running every step: "
STUDY = "study.json"
BATCH = "batch.json"
PANELS = "panels.parquet"  # in outputs/: the tables of a run that keeps no rows (core.result_tables.results_only_runs)
# what makes a folder a saved run: one run, a run per seed (core.saved.seeds), or the runs of a study (core.saved.study_runs) or
# of a batch (core.saved.extra_run_files)
MARKERS = ("run.json", "seeds.json", STUDY, BATCH)
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_HOST = socket.gethostname()  # a container has a name of its own; read once, as a laptop's changes with its network


def check_name(name: str) -> str:
    """A run's name: letters, digits, `-`, `_` and `.`, not starting with a dot."""
    if not _NAME.fullmatch(name):
        raise SpecError(
            f"--name {name!r}: a run's name is letters, digits, '-', '_' and '.', and does not start with a dot"
        )
    return name


def default_name(decl) -> str:
    """A run's name when --name is not given."""
    return usual_name(decl, decl.scenario.name if getattr(decl, "scenario", None) else None)


def usual_name(decl, scenario: str | None) -> str:
    """The name that the run of a scenario, or of the project as it is, has unless --name gives another: the name of its flow of
    run:, unless it is the project's default (the first flow written, or the only one), which is base. A scenario's run is
    named after the scenario (and its flow, when that is not the default: `dearer_driving.loop`)."""
    first = next(iter(decl.flows), DEFAULT_FLOW)
    flow = None if decl.flow == first else decl.flow
    if scenario:
        return f"{scenario}.{flow}" if flow else scenario
    return flow or DEFAULT_NAME


def saved_as(decl, name: str | None) -> str:
    """The name a run is saved under: --name, else its default. A scenario called as the project's own run (base.yaml) would
    replace that run, so it needs a --name."""
    default = default_name(decl)
    if name is None and getattr(decl, "scenario", None) and default == default_name(replace(decl, scenario=None)):
        raise SpecError(
            f"{decl.scenario.label} would be saved to runs/{default}, which is the project's own run: give it a --name, or "
            "the file another name (from Python: save(folder))"
        )
    return name or default


def run_folder(root: str | Path, name: str | None) -> Path:
    """`runs/NAME` of a project folder: under the project, or where its local.yaml says."""
    from ..settings.local import runs_folder

    return runs_folder(root) / check_name(name or DEFAULT_NAME)


# --------------------------------------------------------------------------- finding things by name
def find_project(start: str | Path | None = None) -> Path | None:
    """The project the folder `start` (default: the current one) is in: the nearest folder at or above it
    that holds a project.yaml, the way git finds its root."""
    here = Path(start or Path.cwd()).resolve()
    return next((p for p in (here, *here.parents) if (p / "project.yaml").is_file()), None)


def resolve_run(text: str | Path, project: str | Path | None = None) -> Path:
    """The run folder a command was given: a path that exists wins, else `runs/NAME` of `project`, else of the
    project found from the current folder upwards."""
    from . import seeds, study_runs

    if Path(text).exists():
        return Path(text)
    root = Path(project) if project else find_project()
    if root is None:
        raise SpecError(
            f"{text} is no folder, and there is no project.yaml in this folder or above to look for a run "
            "of that name: give the run's folder, or run from inside the project"
        )
    name, _, seed = str(text).partition("/")  # runs/NAME/seed_K: one run of several seeds, or STUDY/base_007
    folder = run_folder(root, name)
    if seed and study_runs.is_study(folder):
        return study_runs.run_of(folder, seed)
    if seed and (folder / BATCH).is_file() and is_run(study_runs.run_folder(folder, seed)):
        return study_runs.run_folder(folder, seed)
    if seed and seeds.is_seeds(folder):
        if not seed.startswith(seeds.PREFIX) or not is_run(folder / seed):
            have = ", ".join(f"{name}/{p.name}" for p in seeds.finished(folder).values()) or "none yet"
            raise SpecError(f"{root} has no run {text} (runs: {have})")
        return folder / seed
    if not folder.exists() or seed:
        names = sorted(p.parent.name for m in MARKERS for p in folder.parent.glob(f"*/{m}"))
        raise SpecError(
            f"{text} is no folder, and {root} has no run named {text} (runs: {', '.join(names) or 'none yet'})"
        )
    return folder


def called(folder: Path) -> str:
    """What a run's folder is called in its project: NAME, or NAME/seed_K for one of several seeds."""
    whole = any((folder.parent / marker).exists() for marker in MARKERS)
    return f"{folder.parent.name}/{folder.name}" if whole else folder.name


def disk(folder: Path) -> int:
    """The bytes of a run's files. A run that is going may take a file or a folder away while they are counted."""
    size = 0
    for top, _, names in os.walk(folder):  # passes over a folder that is gone
        for name in names:
            try:
                said = os.lstat(os.path.join(top, name))
            except FileNotFoundError:
                continue
            if stat.S_ISREG(said.st_mode):
                size += said.st_size
    return size


def busiest_block(root: str | Path, packages: list[str]) -> tuple[str, float, int] | None:
    """(run, GB, households) of the busiest block of the newest finished run in blocks of the project at `root` that
    ran these `packages` on this system; None when no run says."""
    found: list[tuple[str, str, float, int]] = []
    for marker in run_folder(root, None).parent.glob("*/run.json"):
        try:
            meta = said(marker)
            block = meta.get("block")
            if meta.get("status") != "finished" or not block:
                continue
            if block["platform"] == sys.platform and block["packages"] == packages:
                found.append((meta.get("ended", ""), marker.parent.name, float(block["gb"]), int(block["households"])))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not found:
        return None
    _, name, gb, households = max(found)
    return (name, gb, households) if gb > 0 and households > 0 else None


def list_runs(root: str | Path) -> list[dict]:
    """One record per run folder of the project (a folder that holds one of MARKERS), by name."""
    from . import extra_run_files, seeds, study_runs

    several = {seeds.FILE: seeds.summary, STUDY: study_runs.summary, BATCH: extra_run_files.summary}

    out = []
    for folder in sorted(p for p in run_folder(root, None).parent.glob("*") if p.is_dir()):
        marker = next((m for m in MARKERS if (folder / m).exists()), None)
        if marker is None:
            continue
        try:
            meta = several[marker](folder) if marker in several else said(folder / marker)
        except (OSError, ValueError, KeyError):
            meta = {"status": "unreadable"}
        meta["status"] = status(meta)
        out.append({"name": folder.name, "meta": meta, "bytes": disk(folder)})
    return out


def size_of(bytes_: int) -> str:
    """A number of bytes as a reader takes it: 512 B, 1.2 MB, 3.4 GB."""
    x = float(bytes_)
    for unit in ("B", "KB", "MB"):
        if x < 1000:
            return f"{x:.0f} {unit}" if unit == "B" else f"{x:.1f} {unit}"
        x /= 1000
    return f"{x:.1f} GB"


def pruned(meta: dict) -> bool:
    """Whether `choicegraph prune` took the tables and choices of the run of this run.json."""
    return "detail" in meta.get("pruned", ())


def why_no_state(meta: dict) -> str:
    """What left a run whose run.json says saved_run: false without its tables and choices."""
    return "choicegraph prune" if pruned(meta) else "save: {state: false}"


def format_runs(rows: list[dict]) -> str:
    """The table `choicegraph list` prints, with marks (core.reporting.colour)."""

    table = [["name", "status", "started", "seconds", "peak GB", "sample", "scenario", "seed", "disk"]]
    for r in rows:
        m = r["meta"]
        opts = m.get("options") or {}
        status = m.get("status", "?")
        table.append(
            [
                r["name"],
                status,
                (m.get("started") or "")[:16].replace("T", " ") or "-",
                "-" if m.get("seconds") is None else f"{m['seconds']:g}",
                "-" if m.get("peak_gb") is None else f"{m['peak_gb']:g}",
                str(opts.get(SAMPLE_OPTION, "all")) if "options" in m else "-",
                str(m.get("scenario") or "-"),
                str(m.get("seed", "-")),
                size_of(r["bytes"]),
            ]
        )
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    heads, *lines = ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in table]
    out = [mark("quiet", heads)]
    name, status = widths[0], widths[1]
    for (_, how, *_), line in zip(table[1:], lines):
        ended = how.removeprefix("study, ")
        style = {"finished": "good", "failed": "bad", "running": "next"}.get(ended, "care")
        at = name + 2
        out.append(f"{mark('strong', line[:name])}  {mark(style, line[at : at + status])}{line[at + status :]}")
    return "\n".join(out)


# --------------------------------------------------------------------------- project and paths
def project_ref(root: str | Path, folder: str | Path) -> str:
    """How run.json names the project: relative to the run folder when the run is inside the project,
    else absolute."""
    root, folder = Path(root).resolve(), Path(folder).resolve()
    if folder == root or root in folder.parents:
        return Path(os.path.relpath(root, folder)).as_posix()
    return str(root)


def project_of(folder: str | Path, meta: dict | None = None) -> Path:
    """The project folder a saved run was made from (run.json's "project", from the run folder)."""
    folder = Path(folder)
    if meta is None:
        meta = read(folder)
    try:
        where = Path(meta["project"])
    except KeyError:
        raise SpecError(f"{folder} is not a saved run (run.json names no project)") from None
    return where if where.is_absolute() else (folder.resolve() / where).resolve()


def relative_to(path: str | Path, folder: str | Path) -> str:
    """`path` as it is written in a run folder: relative to the folder when it lies under the folder's
    run (the caller decides that), else absolute. On another drive of Windows it is absolute."""
    path, folder = Path(path).resolve(), Path(folder).resolve()
    return Path(os.path.relpath(path, folder) if path.drive == folder.drive else path).as_posix()


def absolute(path: str | Path, folder: str | Path) -> Path:
    """A path read from a run folder's run.json: relative ones are relative to the folder."""
    p = Path(path)
    return p if p.is_absolute() else (Path(folder).resolve() / p).resolve()


def in_project(path: str | Path, root: str | Path) -> str:
    """How run.json names a file or a folder that the project may hold: from the project's folder when it does, so that a
    project can be moved with its runs, else its whole path. `root / name` is the path again."""
    path, root = Path(path).resolve(), Path(root).resolve()
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def scenario_record(decl) -> dict:
    """What run.json says of the scenario a run runs (`scenario_of` reads it). scenario_extends: the names of those that it
    starts from, the nearest first. scenario_groups: the segments that it changes something for alone."""
    scenario = decl.scenario
    if scenario is None:
        return {"scenario": None}
    return {
        "scenario": scenario.name,
        **({"scenario_file": in_project(scenario.file, decl.root)} if scenarios.is_path(scenario.given) else {}),
        **({"scenario_extends": scenario.below} if scenario.below else {}),
        **({"scenario_groups": list(scenario.groups)} if scenario.groups else {}),
    }


def scenario_name(meta: dict) -> str:
    """The scenario that a run ran, as people call it: `work_modes.by_cars`, also of a file given by its path; "" without one."""
    return Path(str(meta.get("scenario") or "")).name.removesuffix(".yaml").removesuffix(".yml")


def scenario_of(folder: str | Path, meta: dict, root: str | Path) -> str | None:
    """What gives the scenario of a saved run again to the project at `root` as it is now: its name; or, for a file that
    was given by its path (run.json's scenario_file), that file, and the copy in the run's config/ once the file is gone."""
    if "scenario_file" not in meta:
        return meta.get("scenario")
    path, copy = Path(root).resolve() / meta["scenario_file"], Path(folder) / CONFIG / scenarios.shown(meta["scenario"])
    return str(copy if copy.is_file() and not path.is_file() else path)


# --------------------------------------------------------------------------- run.json
def is_run(folder: str | Path) -> bool:
    return (Path(folder) / "run.json").is_file()


def write(folder: Path, meta: dict) -> None:
    """Write run.json, with the key that the run in the folder has and its place in the change log (`Record.start`), and with
    this process while the status is running."""
    had = read(folder) if is_run(folder) else {}
    kept = {CHANGE_LOG: had[CHANGE_LOG]} if CHANGE_LOG in had else {}
    _dump(folder, {**meta, "key": had.get("key"), **kept})


def _dump(folder: Path, meta: dict) -> None:
    said = {k: v for k, v in meta.items() if k not in process()}
    if meta["status"] == "running":
        said.update(process())
    put(folder / "run.json", said)


def put(marker: Path, meta: dict) -> None:
    """Write a run.json or seeds.json in one step: when that fails the old one is still whole, and a copy of the run
    made with hard links keeps its own."""
    new = marker.with_name(marker.name + ".new")  # also for the first write: a reader never sees half of one
    text = json.dumps(meta, indent=1, default=str).encode()
    try:
        new.write_bytes(text)
    except OSError:
        new.unlink(missing_ok=True)
        if not marker.exists():
            raise
        _put_in_place(marker, text)
        return
    insist(lambda: new.replace(marker), marker.parent)


_BLOCK = 4096  # bytes: a file takes whole blocks of the disk, so one can grow to the end of its last on a full disk


def _put_in_place(marker: Path, text: bytes) -> None:
    """Write over the file itself, where the disk is full: only a text that takes no more room."""
    room = -(-marker.stat().st_size // _BLOCK) * _BLOCK
    if len(text) > room or marker.stat().st_nlink > 1:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(marker))
    with open(marker, "r+b") as f:
        f.write(text)
        f.truncate()


def said(marker: Path) -> dict:
    """What a run.json or seeds.json says. Windows refuses to read it in the instant in which its run replaces it."""
    return json.loads(insist(marker.read_bytes, marker.parent))


def process() -> dict:
    """What says which process writes a run, and when it wrote so. Two containers may both have a process 1."""
    return {"pid": os.getpid(), "host": _HOST, "written": now()}


def read(folder: str | Path) -> dict:
    try:
        return said(Path(folder) / "run.json")
    except OSError:
        from . import seeds, study_runs

        if study_runs.is_study(folder):
            name = Path(folder).name
            raise SpecError(f"{folder} holds the runs of a study: name one of them, such as {name}/base_000") from None
        if (Path(folder) / BATCH).is_file():
            raise SpecError(f"{folder} holds runs that choicegraph made to answer a question, not one run") from None
        if seeds.is_seeds(folder):
            one = next(iter(seeds.finished(folder).values()), Path(folder) / f"{seeds.PREFIX}0")
            raise SpecError(
                f"{folder} holds a run for each of {len(seeds.read(folder)['seeds'])} seeds: name one of them, "
                f"such as {folder}/{one.name}"
            ) from None
        if (Path(folder) / "project.yaml").exists():
            raise SpecError(
                f"{folder} is a project, not a saved run: name one of its runs, such as {Path(folder) / 'runs' / 'base'}"
            ) from None
        raise SpecError(f"{folder} is not a saved run (it has no run.json)") from None


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def status(meta: dict) -> str | None:
    """What run.json says of its run, or "stopped" when the process is gone and wrote no end."""
    if meta.get("status") == "running" and isinstance(meta.get("pid"), int) and not going(meta):
        return "stopped"
    return meta.get("status")


SLACK = 10.0  # seconds a run's process may seem to have begun after it wrote its run.json: both times are rounded


def going(meta: dict) -> bool:
    """Whether the run of this run.json (or seeds.json) still goes: it says running, and the process that wrote it is
    there. The number of a process that is gone can be another program's by now, one that began after this was written.
    Of a run of another machine or container (runs/ on a shared drive) it cannot say, so that counts as going."""
    pid = meta.get("pid")
    if meta.get("status") != "running" or not isinstance(pid, int):
        return False
    if meta.get("host") not in (None, _HOST):
        return True
    if not alive(pid):
        return False
    ended, began = began_at(pid)
    if ended:
        return False
    try:
        written = datetime.fromisoformat(str(meta.get("written") or meta.get("started"))).timestamp()
    except ValueError:
        return True
    return began is None or began <= written + SLACK


def git_state(root: str | Path) -> dict | None:
    """The project's git commit and whether it has uncommitted changes; None outside a git checkout."""
    try:
        run = lambda *a: subprocess.run(  # one short call used twice
            ["git", "-C", str(root), *a], capture_output=True, encoding="utf-8", timeout=10, check=True
        ).stdout.strip()
        return {"commit": run("rev-parse", "HEAD"), "dirty": bool(run("status", "--porcelain", "--", "."))}
    except (OSError, subprocess.SubprocessError):
        return None


def version() -> str:
    """Of the code that runs. It is read once, as choicegraph starts: what is installed may be found by a path that no longer leads
    there once the folder has changed, as in a browser tab."""
    from ... import __version__

    return __version__


def identity(root: str | Path, folder: Path, name: str, seed: object, started: str, git: bool = True) -> dict:
    """The part of run.json that says what this run is, the same at the start and at the end."""
    return {
        "name": name,
        "project": project_ref(root, folder),
        "seed": seed,
        "choicegraph": version(),
        **({"git": git_state(root)} if git else {}),
        "started": started,
    }


_KEYS: set[str] = set()  # of the runs this process began or saved
CHANGE_LOG = "change_log"  # in run.json: the last entry of the project's change log as the run began


class Record:
    """The run.json of a run being made: written as running, then finished, failed or stopped."""

    def __init__(self, folder: Path, meta: dict):
        self.folder = folder
        self.meta = meta
        self._t = time.perf_counter()

    def lost(self) -> bool:
        """Whether the folder holds a run that another process began there since."""
        return is_run(self.folder) and read(self.folder).get("key") not in _KEYS

    @classmethod
    def start(
        cls, folder: Path, root: str | Path, name: str, seed: object, git: bool = True, **more: object
    ) -> "Record":
        """Say that a run is being written to `folder` from here on, under a key of its own. git: False leaves out the
        project's commit, for a save, which writes it at its end. more: what else run.json says from the start on."""
        folder.mkdir(parents=True, exist_ok=True)
        had = read(folder) if is_run(folder) else {}
        began = had.get(CHANGE_LOG) if had.get("key") in _KEYS else None  # the run that is saved here now began here
        began = began or more.pop(CHANGE_LOG, None) or change_log.of(root).look()
        meta = {
            **identity(root, folder, name, seed, now(), git),
            **({CHANGE_LOG: began} if began else {}),
            **more,
            "status": "running",
            "key": secrets.token_hex(8),
        }
        _KEYS.add(meta["key"])
        _dump(folder, meta)
        return cls(folder, meta)

    def end(
        self,
        status: str,
        message: str | None = None,
        peak: float | None = None,
        no_step: bool = False,
        block: dict | None = None,
    ) -> None:
        """Mark the run finished, failed (with the message) or stopped, keeping what run.json holds
        (project.save has written the rest by now when the run finished). no_step: it stopped before its first step.
        block: the busiest block of a run in blocks, for busiest_block."""
        try:
            current = read(self.folder)
        except SpecError:  # the folder was cleared under us; say nothing more
            return
        meta = {**current, "started": self.meta["started"]}
        meta.update(status=status, ended=now(), seconds=round(time.perf_counter() - self._t, 1))
        if message:
            meta["message"] = message
        if no_step:
            meta["no_step"] = True
        if peak is not None:
            meta["peak_gb"] = round(peak / 1e9, 3)
        if block is not None:
            meta["block"] = block
        self.meta = meta
        write(self.folder, meta)


def claim(folder: Path, key: str | None = None) -> Callable[[], None]:
    """A check for who goes on using the files of the run that is in `folder` now, or of the one with this key: it raises
    once they are another run's, or those of a later save, or gone."""
    key = key or read(folder).get("key")

    def holds(where: Path) -> bool:
        return is_run(where) and read(where).get("key") == key

    def check() -> None:
        if holds(folder):
            return
        kept, where = beside(folder), ""
        if holds(kept):
            back = f"to go on with it, stop the new run, remove {folder} and rename {kept.name} to {folder.name}"
            where = f"; it is in {kept} until the new run is saved ({back})"
        raise SpecError(
            f"{folder} no longer holds this run: the folder was written again, or removed, since this project was "
            f"opened or loaded there{where}. Load the folder again to read what it holds now, and give runs that go "
            "side by side a folder each (--name, or run_dir= in Python)"
        )

    return check


# --------------------------------------------------------------------------- config/


def write_config(decl, folder: str | Path) -> Path:
    """Copy what a run is made from into folder/config: project.yaml, constants.yaml (the constants, resolved over the parents'), the files of the input adapters
    (`data: inputs.py:build`, and `python:` of an inputs: entry) and the package files the project and the
    projects it extends hold (`packages/<name>`). They are read from decl.config and its chain. A project that
    extends another gets its project.yaml resolved (the parents' keys merged in, no extends:) and each file
    from the nearest project that has it, so the run never needs the parent again. So do the files outside the packages
    that their specs name (_bring_outside).
    Installed extensions are not copied; run.json names choicegraph's version."""
    adapters = [decl.data, *(d.python for d in decl.inputs.values())]
    dest = Path(folder) / CONFIG
    dest.mkdir(parents=True)
    if len(decl.chain) == 1 and not decl.changed_rows:
        shutil.copy2(decl.config / "project.yaml", dest / "project.yaml")
    else:
        chain = " -> ".join(layer.label for layer in decl.chain[1:])
        over = f"resolved over its parents ({chain}); extends: is gone" if chain else "without its coefficients:"
        rows = "; the rows of coefficients: are in the packages' CSVs" if decl.changed_rows else ""
        text = yaml.safe_dump(extends.resolve(decl.config).raw, sort_keys=False, width=120)
        (dest / "project.yaml").write_text(f"# the project's project.yaml {over}{rows}\n{text}", encoding="utf-8")
    if decl.constants:  # one file: the constants of the project and its parents, resolved
        (dest / constants_file.FILE).write_text(constants_file.dump(decl.constants), encoding="utf-8")
    for ref in dict.fromkeys(a for a in adapters if a):
        file = ref.partition(":")[0]
        adapter = decl.find_config(file)
        if adapter is not None and adapter.is_file():
            (dest / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(adapter, dest / file)
    for name in decl.packages:
        for layer in decl.chain:  # nearest first: a file already copied is the one that wins
            src = layer.folder / "packages" / name
            if not src.is_dir():
                continue
            for rel in extends.package_files(src):
                target = dest / "packages" / name / rel
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src / rel, target)
        _unite_entities(decl, name, dest / "packages" / name)
        _unite_summaries(decl, name, dest / "packages" / name)
        own = replace(decl, scenario=None)  # the scenario's rows stay in its CSV, below
        for rel, file in own.load_package(name).changed.items() if own.changed_rows else ():
            (dest / "packages" / name / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, dest / "packages" / name / rel)
        if (dest / "packages" / name).is_dir():  # an installed extension's own specs name nothing outside it
            _bring_outside(own.load_package(name), dest)
    scenario = getattr(decl, "scenario", None)
    for layer in (
        scenario.layers if scenario is not None else ()
    ):  # its file and those it starts from, with their CSVs and specs
        for file, rel in layer.files():
            (dest / scenarios.FOLDER / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, dest / scenarios.FOLDER / rel)
    copies = {}  # a scenario's own folder of a package -> its copy
    for layer in scenario.layers if scenario is not None else ():
        for name in layer.specs.packages if layer.specs is not None else ():
            copies[layer.specs.folder / name] = dest / scenarios.FOLDER / layer.specs.name / name
    for name in decl.packages:
        if any(copy.name == name for copy in copies.values()):
            _bring_outside(decl.load_package(name), dest, copies)
    if scenario is not None and scenario.groups:  # who is in its groups
        have = segments.read(decl.chain)
        text = "".join(f"{line}\n" for name in scenario.groups for line in have[name].lines())
        (dest / segments.FILE).write_text(text, encoding="utf-8")
    return dest


def _bring_outside(package: PackageDecl, config: Path, copies: Mapping[Path, Path] = {}) -> None:
    """Copy into `config` the files that the package's specs name and that lie outside the package, such as a table of
    probabilities that a script writes to the project's inputs/. A file goes where the spec's copy finds it by the name it has.
    Where that is not in `config`, or another file is there, it goes beside the spec's copy, which then names it there.
    copies: where the copies of the folders are that are not in packages/."""
    for step in package.steps:
        folders = getattr(step, "folders", ())
        for spec in with_named_specs(step.target, folders) if folders else ():
            root = next((r for r in folders if spec.resolve().is_relative_to(r.resolve())), None)
            copy = (
                None
                if root is None
                else copies.get(root, config / "packages" / package.name) / spec.resolve().relative_to(root.resolve())
            )
            if copy is None or not copy.is_file():  # an installed extension's own, which names nothing outside it
                continue
            for name in names_in_spec(spec):
                file = named_file(spec, name, folders)
                if not file.is_file() or any(file.is_relative_to(r.resolve()) for r in folders):
                    continue
                place = (copy.parent / name).resolve()
                if not place.is_relative_to(config.resolve()) or (
                    place.is_file() and not filecmp.cmp(file, place, False)
                ):
                    place = copy.parent / f"{copy.stem}.{file.name}"
                    text = copy.read_text(encoding="utf-8")
                    named, there = rf"(?<![\w./-]){re.escape(name)}(?![\w.])", place.name.replace("\\", r"\\")
                    copy.write_text(re.sub(named, there, text), encoding="utf-8")
                place.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file, place)


def _unite_entities(decl, name: str, folder: Path) -> None:
    """Each project of the chain may add columns in its own packages/<name>/entities.yaml; the copy holds
    them as one file, so it adds to the installed extension's the way the chain's files did."""
    files = [
        layer.folder / "packages" / name / "entities.yaml"
        for layer in decl.chain
        if (layer.folder / "packages" / name / "entities.yaml").is_file()
    ]
    if len(files) < 2:
        return
    united = entity_files.merge_files([(read_yaml(f) or {}).get("entities") or {} for f in files], name)
    text = yaml.safe_dump({"entities": united}, sort_keys=False, width=120)
    (folder / "entities.yaml").write_text(
        f"# the entities.yaml files of the project and the projects it extends, united\n{text}", encoding="utf-8"
    )


def _unite_summaries(decl, name: str, folder: Path) -> None:
    """The same for models/summaries.yaml, whose summaries and targets merge by name along the chain."""
    files = [
        layer.folder / "packages" / name / "models" / "summaries.yaml"
        for layer in decl.chain
        if (layer.folder / "packages" / name / "models" / "summaries.yaml").is_file()
    ]
    dropped = getattr(decl, "dropped", {}).get(
        name, {}
    )  # what this run cannot work out of the parents' (core.check.graph)
    if len(files) < 2 and not dropped:
        return
    united = summaries.merge_files([(f, read_yaml(f) or {}) for f in files])
    for gone in dropped:
        for key in ("summaries", "targets"):
            united[key].pop(gone, None)
    left = f"; left out, as this run cannot work them out: {', '.join(dropped)}" if dropped else ""
    text = yaml.safe_dump({k: v for k, v in united.items() if v}, sort_keys=False, width=120)
    (folder / "models" / "summaries.yaml").write_text(
        f"# the summaries.yaml files of the project and the projects it extends, united{left}\n{text}",
        encoding="utf-8",
    )


# --------------------------------------------------------------------------- replacing a run
CALIBRATION = (
    "calibration"  # what a calibration did (core.calibration.calibrate), carried over when its scenario is run again
)
BEFORE = ".before"  # runs/base.before: the run that a run of base replaces, until that one finishes


def real(folder: Path) -> Path:
    """The folder itself, where `folder` is a link to one (runs/base on a bigger disk)."""
    junction = getattr(os.path, "isjunction", lambda _: False)  # Python 3.12, for Windows
    return folder.resolve() if folder.is_symlink() or junction(folder) else folder


class Replaced:
    """The run a new one replaces, set aside until the new one finishes: deleted then, put back when the new one stops
    before its first step (a mistyped option), and kept beside it when it stops later. A calibration puts it back
    whenever it stops (core.calibration.calibrate.Previous)."""

    def __init__(self, folder: Path, kept: Path, note: str, finished: bool):
        self.folder, self.kept, self.note, self.finished = folder, kept, note, finished

    def delete(self) -> None:
        """The new run finished. What a calibration wrote about itself in `calibration/` goes over to it when it has
        none, because `calibrate NAME --accept` reads it after the scenario has been run; the next calibration of
        the name replaces it."""
        own, theirs = self.folder / CALIBRATION, self.kept / CALIBRATION
        with contextlib.suppress(OSError):  # open in another program, on Windows or a network drive: the next run
            # deletes the rest
            if theirs.is_dir() and not own.exists() and self.folder.is_dir():
                insist(lambda: theirs.rename(own), theirs)
                shutil.rmtree(own / SCENARIO_BEFORE, ignore_errors=True)
            clear(self.kept)

    def put_back(self) -> None:
        if self.kept.exists():  # else someone put it back already, and it is the run in the folder
            with interrupt.held():  # cut short, it would leave the new run half deleted and the old one beside it
                clear(self.folder)
                insist(lambda: self.kept.rename(self.folder), self.kept)

    def after_a_failure(self) -> str:
        """Keep the run beside the one that failed, if it had finished, and say where it is."""
        if not self.finished:  # another run that failed
            self.delete()
            return ""
        return f"the run it was to replace is kept in {self.kept} until a run of {self.folder.name} finishes"


SCENARIO_BEFORE = "scenario_before"  # in calibration/ of a run set aside: its scenario, while it runs again


def prepare(folder: str | Path, *, protect: tuple[Path, ...] = (), many: str | None = None) -> Replaced | None:
    """Make `folder` ready for a run to be written into it. A folder that does not exist, or is empty,
    is left as it is (None). A folder that holds a run.json (or seeds.json) is a run: it is set aside as
    NAME.before, and what comes back says so (with the date it was made) and settles it when the new run ends. A run
    still being written (its process is alive) is refused, and so is any other folder that holds files. `protect` are
    folders the new run reads from (a checkpoint it carries on from), which must not be inside the one replaced. many: STUDY
    or BATCH, for the folder of a study or a batch, whose many runs only its own command replaces. Where `folder` is a link, the link stays, and
    the run is set aside beside the folder that it leads to."""
    named, folder = Path(folder), real(Path(folder))
    if BEFORE in (named.name[-len(BEFORE) :], folder.name[-len(BEFORE) :]):
        raise SpecError(
            f"{named}: a run's name does not end in {BEFORE}, which is where a run is kept while a new one replaces it: "
            "give the run another name"
        )
    meta = replaceable(folder, protect, many)
    if meta is None:
        if folder != named:  # the link may lead to a folder that is not there yet
            folder.mkdir(parents=True, exist_ok=True)
        return None
    if os.path.ismount(folder):  # Path.is_mount is not there on Windows
        raise SpecError(
            f"{folder} is where a disk is mounted, so the run there cannot be set aside for the new one: save to a folder "
            f"on that disk (--out {folder / 'NAME'}), or remove the files of the run first"
        )
    kept = beside(folder)
    before = replaceable(kept, protect, many)
    finished = _finished(meta)
    try:
        if before is not None and _finished(before) > finished:
            # the last run of this name failed or was stopped: the finished one before it stays the one kept
            finished = _finished(before)
            clear(folder)
        else:
            clear(kept)
            insist(lambda: folder.rename(kept), folder)
    except OSError as error:
        raise SpecError(
            f"{folder} cannot be set aside for the new run ({error.strerror}: {error.filename}). On Windows, and on a "
            "network drive, this is so while another program has that file open, such as a notebook that loaded the run "
            "or a spreadsheet: close it, or give the new run another --name"
        ) from None
    if folder != named:
        folder.mkdir()
    when = (meta.get("started") or "")[:16].replace("T", " ")
    state = meta.get("status") or "unfinished"
    if "seeds" in meta:
        state = f"{len(meta['seeds'])} seeds, {state}"
    note = (
        f"replacing the {'study' if many == STUDY else 'run'} in {folder}"
        + (f" from {when}" if when else "")
        + f" ({state})"
    )
    return Replaced(folder, kept, note, bool(finished))


def prepare_each(folders: list[Path]) -> list[Replaced | None]:
    """`prepare` for each of several runs that go together: when one is refused, none is set aside."""
    for folder in folders:
        if replaceable(real(folder)) is not None:
            replaceable(beside(folder))
    return [prepare(folder) for folder in folders]


def clear(folder: Path) -> None:
    """Delete a run's folder, if it is there. What makes it a run goes last, and no longer says it is finished: when
    this is cut short, a later run may still replace what is left, and nobody takes it for a whole run."""
    if folder.is_symlink():  # what it leads to is not ours to delete
        folder.unlink()
    if not folder.exists():
        return
    markers = [folder / m for m in MARKERS if (folder / m).exists()]
    for marker in markers:
        with contextlib.suppress(OSError):  # a full disk
            put(marker, {"status": "deleted"})
    for path in list(folder.iterdir()):
        if path not in markers:
            insist(partial(shutil.rmtree, path) if path.is_dir() and not path.is_symlink() else path.unlink, path)
    insist(lambda: shutil.rmtree(folder), folder)


def beside(folder: Path) -> Path:
    """Where the run in `folder` is set aside."""
    return (at := real(folder)).with_name(at.name + BEFORE)


def _finished(meta: dict) -> int:
    """How many runs a folder would lose: 0 or 1 of a run; of a study each that finished, however it ended itself."""
    if "wanted" in meta:
        return sum(run["status"] == "finished" for run in meta["runs"].values())
    return int(meta.get("status") in ("finished", "checkpoint"))


def _said_or_nothing(marker: Path) -> dict:
    try:
        return said(marker)
    except (OSError, ValueError):
        return {}


def _given_up(meta: dict) -> bool:
    """Whether a run that names a process of this id and machine is over. One that this process began is. Another was
    killed, as when a container starts again, unless it wrote its run.json since this process began: then it goes in
    another container with the same name."""
    if (meta.get("pid"), meta.get("host")) != (os.getpid(), _HOST):
        return False
    if "key" not in meta or meta["key"] in _KEYS:
        return True
    _, began = began_at(os.getpid())
    try:
        return began is None or datetime.fromisoformat(str(meta["written"])).timestamp() + 1 < began
    except (KeyError, ValueError):
        return True


def replaceable(folder: Path, protect: tuple[Path, ...] = (), many: str | None = None) -> dict | None:
    """The run.json (or seeds.json) of a folder that a new run may replace; None when there is nothing in the way."""
    if not folder.exists():
        return None
    if not folder.is_dir():
        raise SpecError(f"{folder} is a file, not a folder: a run is saved to a folder")
    if all(p.name in {m + ".new" for m in MARKERS} for p in folder.iterdir()):  # empty, or a first write cut short
        return None
    marker = next((m for m in MARKERS if (folder / m).exists()), None)
    if marker is None:
        raise SpecError(
            f"{folder} already holds files that are not a saved run (no run.json), so it is not cleared: "
            "give another --name or --out, or remove it"
        )
    if (marker if marker in (STUDY, BATCH) else None) != many:
        what = f"a run, not the study {folder.name}: remove it, or give the study's file another name"
        if many == BATCH:
            what = f"another run of the project, not the runs that are to go to {folder.name}: remove it, or rename it"
        elif marker == STUDY:
            what = f"the runs of the study {folder.name}: give this run another --name"
        elif marker == BATCH:
            what = f"runs that choicegraph made to answer a question ({folder.name}): give this run another --name"
        raise SpecError(f"{folder} holds {what}")
    try:
        meta = said(folder / marker)
    except (OSError, ValueError):
        meta = {}
    each = [meta, *(_said_or_nothing(run) for run in folder.glob("*/run.json"))]  # of several seeds, or a study's
    if still := next((m for m in each if going(m) and not _given_up(m)), None):
        away = "" if still.get("host") in (None, _HOST) else f" on another machine, {still['host']}"
        raise SpecError(
            f"{folder} is being written by a run that is still going (process {still['pid']}{away}); "
            "wait for it, or give this run another --name. If no run is going there, remove the folder"
        )
    here = folder.resolve()
    for p in protect:
        if p.resolve() == here or here in p.resolve().parents:
            raise SpecError(
                f"{folder} holds {p}, which this run carries on from, so it cannot replace it: "
                "give the new run another --name (or --out)"
            )
    return meta
