"""Where a run is saved, and the record it keeps of itself in run.json.

`choicegraph run PROJECT` saves to `PROJECT/runs/NAME`: NAME is `--name`, else the flow's name when project.yaml
names several flows and this one is not the first, else `base`. A run's
folder holds `run.json` first of all. It is written when the run starts (`status: running`, the
process, the time) and again when it ends (`finished`, `failed` with the message, or `stopped`), so
a reader knows what a folder is without opening anything else, and a second run is not started
over one that is still writing. A rerun under the same name replaces the run: the folder is cleared
first, and only a folder that holds a run.json is ever cleared.

A run folder also keeps `config/`: a copy of what the run was made from (project.yaml, the input adapter
and the project's own packages/), so a run opens with the specs and coefficients that made it even after
the project is edited, moved or renamed (`Project.load` reads them from there, and the inputs from the
recorded project folder). Extensions that ship with choicegraph are not copied: run.json records
choicegraph's version. local.yaml is not copied either; the options it set are in run.json.

Paths inside a run folder are relative to it (a skim version, the project), so a run folder can be
moved or zipped. The project is recorded relative to the run folder when the run is under it
(`../..`), else as an absolute path.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import yaml

from .._yaml import read_yaml
from ..spec import SpecError
from . import constants as constants_file
from . import entity_files, extends, scenarios
from .options import SAMPLE_OPTION
from .runplan import DEFAULT_FLOW

DEFAULT_NAME = "base"
RUNS = "runs"
MARKERS = ("run.json", "seeds.json")  # what makes a folder a saved run: one run, or a run per seed (core.seeds)
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


def check_name(name: str) -> str:
    """A run's name: letters, digits, `-`, `_` and `.`, not starting with a dot."""
    if not _NAME.fullmatch(name):
        raise SpecError(
            f"--name {name!r}: a run's name is letters, digits, '-', '_' and '.', and does not start with a dot"
        )
    return name


def default_name(decl) -> str:
    """A run's name when --name is not given: the name of its flow of run:, unless it is the project's default
    (the first flow written, or the only one), which is base. A scenario's run is named after the scenario
    (and its flow, when that is not the default: `dearer_driving.loop`)."""
    first = next(iter(decl.flows), DEFAULT_FLOW)
    flow = None if decl.flow == first else decl.flow
    scenario = decl.scenario.name if getattr(decl, "scenario", None) else None
    if scenario:
        return f"{scenario}.{flow}" if flow else scenario
    return flow or DEFAULT_NAME


def run_folder(root: str | Path, name: str | None) -> Path:
    """`runs/NAME` of a project folder: under the project, or where its local.yaml says."""
    from .local import runs_folder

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
    from . import seeds

    if Path(text).exists():
        return Path(text)
    root = Path(project) if project else find_project()
    if root is None:
        raise SpecError(
            f"{text} is no folder, and there is no project.yaml in this folder or above to look for a run "
            "of that name: give the run's folder, or run from inside the project"
        )
    name, _, seed = str(text).partition("/")  # runs/NAME/seed_K: one run of several seeds
    folder = run_folder(root, name)
    if seed and seeds.is_seeds(folder):
        if not seed.startswith(seeds.PREFIX) or not (folder / seed / "run.json").exists():
            have = ", ".join(f"{name}/{p.name}" for p in seeds.finished(folder).values()) or "none yet"
            raise SpecError(f"{root} has no run {text} (runs: {have})")
        return folder / seed
    if not folder.exists() or seed:
        names = sorted(p.parent.name for m in MARKERS for p in folder.parent.glob(f"*/{m}"))
        raise SpecError(
            f"{text} is no folder, and {root} has no run named {text} (runs: {', '.join(names) or 'none yet'})"
        )
    return folder


def _disk(folder: Path) -> int:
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


def list_runs(root: str | Path) -> list[dict]:
    """One record per run folder of the project (a folder that holds run.json or seeds.json), by name."""
    from . import seeds

    out = []
    for folder in sorted(p for p in run_folder(root, None).parent.glob("*") if p.is_dir()):
        marker = next((m for m in MARKERS if (folder / m).exists()), None)
        if marker is None:
            continue
        try:
            meta = seeds.summary(folder) if marker == seeds.FILE else json.loads((folder / marker).read_text())
        except (OSError, ValueError, KeyError):
            meta = {"status": "unreadable"}
        meta["status"] = status(meta)
        out.append({"name": folder.name, "meta": meta, "bytes": _disk(folder)})
    return out


def format_runs(rows: list[dict]) -> str:
    """The table `choicegraph list` prints."""

    def size(n: int) -> str:
        x = float(n)
        for unit in ("B", "KB", "MB", "GB"):
            if x < 1000 or unit == "GB":
                return f"{x:.0f} {unit}" if unit == "B" else f"{x:.1f} {unit}"
            x /= 1000
        return ""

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
                str(opts.get(SAMPLE_OPTION, "all")),
                str(m.get("scenario") or "-"),
                str(m.get("seed", "-")),
                size(r["bytes"]),
            ]
        )
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in table)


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
    run (the caller decides that), else absolute."""
    return Path(os.path.relpath(Path(path).resolve(), Path(folder).resolve())).as_posix()


def absolute(path: str | Path, folder: str | Path) -> Path:
    """A path read from a run folder's run.json: relative ones are relative to the folder."""
    p = Path(path)
    return p if p.is_absolute() else (Path(folder).resolve() / p).resolve()


# --------------------------------------------------------------------------- run.json
def read(folder: str | Path) -> dict:
    try:
        return json.loads((Path(folder) / "run.json").read_text())
    except OSError:
        from . import seeds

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


SLACK = 10.0  # seconds a run's process may seem to have begun after the run did: both times are rounded


def going(meta: dict) -> bool:
    """Whether the run of this run.json (or seeds.json) still goes: it says running, and the process that wrote it is
    there. The number of a process that is gone can be another program's by now, one that began after the run did."""
    pid = meta.get("pid")
    if meta.get("status") != "running" or not isinstance(pid, int) or not _alive(pid):
        return False
    ended, began = _process(pid)
    if ended:
        return False
    try:
        started = datetime.fromisoformat(str(meta.get("started"))).timestamp()
    except ValueError:
        return True
    return began is None or began <= started + SLACK


def _process(pid: int) -> tuple[bool, float | None]:
    """Whether a process has ended (and only waits for its parent to look), and when it began, in seconds since 1970
    (None where the system does not say)."""
    try:
        if sys.platform == "linux":
            fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()  # from the third field, its state
            up = time.clock_gettime(time.CLOCK_BOOTTIME)
            return fields[0] in "ZX", time.time() - up + int(fields[19]) / os.sysconf("SC_CLK_TCK")
        if sys.platform != "win32":
            out = subprocess.run(
                ["ps", "-p", str(pid), "-o", "stat=", "-o", "lstart="],
                capture_output=True, text=True, check=True, timeout=5, env={**os.environ, "LC_ALL": "C"},
            ).stdout.split(maxsplit=1)  # fmt: skip
            return out[0].startswith("Z"), time.mktime(time.strptime(out[1].strip(), "%a %b %d %H:%M:%S %Y"))
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return False, None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def git_state(root: str | Path) -> dict | None:
    """The project's git commit and whether it has uncommitted changes; None outside a git checkout."""
    try:
        run = lambda *a: subprocess.run(  # noqa: E731 -- one short call used twice
            ["git", "-C", str(root), *a], capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()
        return {"commit": run("rev-parse", "HEAD"), "dirty": bool(run("status", "--porcelain", "--", "."))}
    except (OSError, subprocess.SubprocessError):
        return None


def version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("choicegraph")
    except PackageNotFoundError:
        return "unknown"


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


def still_going(folder: Path) -> dict:
    """What a run.json that is written before its run has ended keeps of the one there: that the run goes, in this
    process, and since when. Empty when this process makes no run in the folder (Record.end says how a run ended)."""
    try:
        meta = json.loads((folder / "run.json").read_text())
    except (OSError, ValueError):
        return {}
    if meta.get("status") != "running" or meta.get("pid") != os.getpid():
        return {}
    return {"status": "running", "pid": meta["pid"], "started": meta["started"], "ended": None, "seconds": None}


class Record:
    """The run.json of a run being made: written as running, then finished, failed or stopped."""

    def __init__(self, folder: Path, meta: dict):
        self.folder = folder
        self.meta = meta
        self._t = time.perf_counter()

    @classmethod
    def start(cls, folder: Path, root: str | Path, name: str, seed: object, **more: object) -> "Record":
        folder.mkdir(parents=True, exist_ok=True)
        meta = {**identity(root, folder, name, seed, now()), **more, "status": "running", "pid": os.getpid()}
        record = cls(folder, meta)
        record._write()
        return record

    def _write(self) -> None:
        (self.folder / "run.json").write_text(json.dumps(self.meta, indent=1, default=str))

    def end(self, status: str, message: str | None = None, peak: float | None = None, no_step: bool = False) -> None:
        """Mark the run finished, failed (with the message) or stopped, keeping what run.json holds
        (project.save has written the rest by now when the run finished). no_step: it stopped before its first step."""
        try:
            current = read(self.folder)
        except SpecError:  # the folder was cleared under us; say nothing more
            return
        meta = {**current, "started": self.meta["started"]}
        meta.update(status=status, ended=now(), seconds=round(time.perf_counter() - self._t, 1))
        meta.pop("pid", None)
        if message:
            meta["message"] = message
        if no_step:
            meta["no_step"] = True
        if peak is not None:
            meta["peak_gb"] = round(peak / 1e9, 3)
        self.meta = meta
        self._write()


# --------------------------------------------------------------------------- config/
CONFIG = "config"


def write_config(decl, folder: str | Path) -> Path:
    """Copy what a run is made from into folder/config: project.yaml, constants.yaml (the constants, resolved over the parents'), the files of the input adapters
    (`data: inputs.py:build`, and `python:` of an inputs: entry) and the package files the project and the
    projects it extends hold (`packages/<name>`). They are read from decl.config and its chain. A project that
    extends another gets its project.yaml resolved (the parents' keys merged in, no extends:) and each file
    from the nearest project that has it, so the run never needs the parent again. An earlier copy is replaced.
    Installed extensions are not copied; run.json names choicegraph's version."""
    adapters = [decl.data, *(d.python for d in decl.inputs.values())]
    dest = Path(folder) / CONFIG
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    if len(decl.chain) == 1 and not decl.changed_rows:
        shutil.copy2(decl.config / "project.yaml", dest / "project.yaml")
    else:
        chain = " -> ".join(layer.label for layer in decl.chain[1:])
        over = f"resolved over its parents ({chain}); extends: is gone" if chain else "without its coefficients:"
        rows = "; the rows of coefficients: are in the packages' CSVs" if decl.changed_rows else ""
        text = yaml.safe_dump(extends.resolve(decl.config).raw, sort_keys=False, width=120)
        (dest / "project.yaml").write_text(f"# the project's project.yaml {over}{rows}\n{text}")
    if decl.constants:  # one file: the constants of the project and its parents, resolved
        (dest / constants_file.FILE).write_text(constants_file.dump(decl.constants))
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
        own = replace(decl, scenario=None)  # the scenario's rows stay in its CSV, below
        for rel, file in own.load_package(name).changed.items() if own.changed_rows else ():
            (dest / "packages" / name / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, dest / "packages" / name / rel)
    scenario = getattr(decl, "scenario", None)
    if scenario is not None:  # the scenario's file and its coefficient CSVs, read back with the run
        folder_of = dest / scenarios.FOLDER
        folder_of.mkdir(parents=True, exist_ok=True)
        shutil.copy2(scenario.file, folder_of / scenario.file.name)
        for csv in scenario.coefficients.values():
            rel = csv.relative_to(scenario.file.parent.resolve())  # scenarios.read keeps them under scenarios/
            (folder_of / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(csv, folder_of / rel)
    return dest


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
        f"# the entities.yaml files of the project and the projects it extends, united\n{text}"
    )


# --------------------------------------------------------------------------- replacing a run
BEFORE = ".before"  # runs/base.before: the run that a run of base replaces, until that one finishes


class Replaced:
    """The run a new one replaces, set aside until the new one finishes: deleted then, put back when the new one stops
    before its first step (a mistyped option), and kept beside it when it stops later."""

    def __init__(self, folder: Path, kept: Path, note: str, finished: bool):
        self.folder, self.kept, self.note, self.finished = folder, kept, note, finished

    def delete(self) -> None:
        shutil.rmtree(self.kept)

    def put_back(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)
        self.kept.rename(self.folder)

    def after_a_failure(self) -> str:
        """Keep the run beside the one that failed, if it had finished, and say where it is."""
        if not self.finished:  # another run that failed
            self.delete()
            return ""
        return f"the run it was to replace is kept in {self.kept} until a run of {self.folder.name} finishes"


def prepare(folder: str | Path, *, protect: tuple[Path, ...] = ()) -> Replaced | None:
    """Make `folder` ready for a run to be written into it. A folder that does not exist, or is empty,
    is left as it is (None). A folder that holds a run.json (or seeds.json) is a run: it is set aside as
    NAME.before, and what comes back says so (with the date it was made) and settles it when the new run ends. A run
    still being written (its process is alive) is refused, and so is any other folder that holds files. `protect` are
    folders the new run reads from (a checkpoint it carries on from), which must not be inside the one replaced."""
    folder = Path(folder)
    meta = _replaceable(folder, protect)
    if meta is None:
        return None
    kept = folder.with_name(folder.name + BEFORE)
    before = _replaceable(kept, protect)
    finished = _finished(meta)
    if before is not None and _finished(before) and not finished:
        # the last run of this name failed or was stopped: the finished one before it stays the one kept
        finished = True
        shutil.rmtree(folder)
    else:
        if before is not None:
            shutil.rmtree(kept)
        folder.rename(kept)
    when = (meta.get("started") or "")[:16].replace("T", " ")
    state = meta.get("status") or "unfinished"
    if "seeds" in meta:
        state = f"{len(meta['seeds'])} seeds, {state}"
    note = f"replacing the run in {folder}" + (f" from {when}" if when else "") + f" ({state})"
    return Replaced(folder, kept, note, finished)


def _finished(meta: dict) -> bool:
    return meta.get("status") in ("finished", "checkpoint")


def _replaceable(folder: Path, protect: tuple[Path, ...]) -> dict | None:
    """The run.json (or seeds.json) of a folder that a new run may replace; None when there is nothing in the way."""
    if not folder.exists():
        return None
    if not folder.is_dir():
        raise SpecError(f"{folder} is a file, not a folder: a run is saved to a folder")
    if not any(folder.iterdir()):
        return None
    marker = next((m for m in MARKERS if (folder / m).exists()), None)
    if marker is None:
        raise SpecError(
            f"{folder} already holds files that are not a saved run (no run.json), so it is not cleared: "
            "give another --name or --out, or remove it"
        )
    try:
        meta = json.loads((folder / marker).read_text())
    except (OSError, ValueError):
        meta = {}
    if going(meta):
        raise SpecError(
            f"{folder} is being written by a run that is still going (process {meta['pid']}); "
            "wait for it, or give this run another --name"
        )
    here = folder.resolve()
    for p in protect:
        if p.resolve() == here or here in p.resolve().parents:
            raise SpecError(
                f"{folder} holds {p}, which this run carries on from, so it cannot replace it: "
                "give the new run another --name (or --out)"
            )
    return meta
