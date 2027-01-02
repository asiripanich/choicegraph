"""`choicegraph prune PROJECT`: free the disk that the runs of a project take. Nothing goes unless it is asked for.

What can go, each a part of runs/ (never an input, a skim or a model):

    failed       a run that failed or was stopped; the finished run that it was to replace (NAME.before) comes back
    checkpoints  state/checkpoints of a run
    detail       state/ of a finished run, but for its shadow prices and checkpoints: its tables and choices
    run          a whole run, by its name

A pick is (kind, name): that of one run, or with no name, of every run where it can go without a second thought. The
checkpoints of the runs that others start from (`Survey.parents`) go only by name, and so does a whole run.

The space that is told is the space that is freed (`freed`): a file that several names share, as a scenario holds hard
links to what it took from its parent, is counted once, and only when all its names go.

A run that is going, or that a going run takes from, is left alone, and so is a folder whose run.json cannot be read.
"""

from __future__ import annotations

import gc
import os
import secrets
import stat
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..errors import ChoicegraphError, SpecError
from ..machine import interrupt
from ..machine.files import delete, insist
from .saved import run_state as saved_state, runs, seeds, study_runs, warm_start
from .settings import scenarios, segments
from .settings.project_settings import ProjectDecl
from .world.run_folder_layout import Layout

FAILED, CHECKPOINTS, DETAIL, RUN = "failed", "checkpoints", "detail", "run"
KINDS = (FAILED, CHECKPOINTS, DETAIL)  # that can go from every run at once, in the order they are listed
LOST = {
    FAILED: "each goes whole, logs too; nothing that finished",
    CHECKPOINTS: "carrying on from the middle of a run: after an edit, every step is computed again",
    DETAIL: "no more Explain, Who gains or new filters for them, nor Goal seek or road times that start from them",
    RUN: "the whole run, results and all",
}
_ENDED_BADLY = ("failed", "stopped", "deleted")  # deleted: a folder whose clearing was cut short
_OWN = (study_runs.FIRST, study_runs.AGAIN)  # the runs that the others of a study or a batch start from

Pick = tuple[str, "str | None"]


@dataclass(frozen=True)
class Run:
    """One run on disk, or the folder of several (seeds, a study, a batch)."""

    name: str  # NAME, NAME/seed_K or STUDY/base_007, as the commands take it
    folder: Path
    meta: dict  # its run.json, seeds.json, study.json or batch.json
    status: str | None
    several: str = ""  # the marker of a folder of several runs

    @property
    def top(self) -> str:
        """The folder of runs/ that it is, or is in."""
        return self.name.partition("/")[0]


@dataclass(frozen=True)
class Item:
    """What one pick takes of one run."""

    run: Run
    kind: str
    paths: tuple[Path, ...]
    scenarios: tuple[str, ...] = ()  # that start from the run, and would run every step
    restores: Path | None = None  # NAME.before, which comes back as NAME


@dataclass(frozen=True)
class Done:
    """What a prune did."""

    items: tuple[Item, ...]
    freed: int  # bytes
    notes: tuple[str, ...] = ()  # what could not go, or is less than it was


def picks(kinds: Sequence[str], names: Sequence[str]) -> list[Pick]:
    """What these kinds and these run names ask for: each kind of each run, or with no name, of every run; with no kind,
    the whole runs."""
    unknown = [kind for kind in kinds if kind not in (*KINDS, RUN)]
    if unknown:
        raise SpecError(f"prune: no kind {', '.join(unknown)}; there is {', '.join(KINDS)}")
    if not kinds:
        return [(RUN, name) for name in names]
    among: list[str | None] = [*names] or [None]
    return [(kind, name) for kind in kinds for name in among]


# --------------------------------------------------------------------------- what is there
class Survey:
    """The runs of a project as they are now."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        if not (self.root / "project.yaml").is_file():
            raise SpecError(f"{root}: no project.yaml")
        self.folder = runs.run_folder(self.root, None).parent
        self.runs: dict[str, Run] = {}  # every run, those inside a folder of several too
        self.unreadable: list[str] = []
        for top in sorted(p for p in self.folder.glob("*") if p.is_dir()):
            self._read(top)
        self.busy = self._busy()  # name of a folder of runs/ -> why nothing of it goes
        self.parents, self.starts = self._parents()  # names that others start from; name -> scenarios

    def _read(self, top: Path) -> None:
        marker = next((m for m in runs.MARKERS if (top / m).exists()), None)
        if marker is None:
            return
        several = "" if marker == "run.json" else marker
        try:
            meta = runs.said(top / marker)
        except (OSError, ValueError):
            self.unreadable.append(top.name)
            return
        self.runs[top.name] = Run(top.name, top, meta, runs.status(meta), several)
        if not several:
            return
        inner = top / study_runs.FOLDER if marker != seeds.FILE else top
        for found in sorted(inner.glob("*/run.json")):
            try:
                said = runs.said(found)
            except (OSError, ValueError):
                self.unreadable.append(f"{top.name}/{found.parent.name}")
                continue
            name = f"{top.name}/{found.parent.name}"
            self.runs[name] = Run(name, found.parent, said, runs.status(said))

    def inside(self, run: Run) -> list[Run]:
        """The runs of a folder of several; a run is its own."""
        if not run.several:
            return [run]
        return [r for r in self.runs.values() if r.top == run.name and r.name != run.name]

    def tops(self) -> list[Run]:
        return [r for r in self.runs.values() if r.name == r.top]

    def _busy(self) -> dict[str, str]:
        """The folders that a going run writes, or takes from."""
        busy: dict[str, str] = {}
        going = [r for r in self.runs.values() if runs.going(r.meta)]
        for r in going:
            busy[r.top] = "a run that is still going writes it"
        for r in going:
            meta = r.meta
            named = [(meta.get("carried_on") or {}).get("run"), (meta.get("warm_start") or {}).get("base")]
            named.append(meta.get("base_run"))
            if r.several == runs.BATCH and "base" in meta:
                named.append(meta["base"].get("name"))
            for given in named:
                if given:  # NAME, NAME/seed_K, or runs/NAME from the project's folder
                    parts = Path(str(given)).parts
                    top = parts[1] if len(parts) > 1 and parts[0] == runs.RUNS else parts[-1 if len(parts) > 2 else 0]
                    busy.setdefault(top, f"the run {r.name}, which is still going, starts from it")
        for name in list(busy):  # the run that a going one replaces
            busy.setdefault(name + runs.BEFORE, busy[name])
        return busy

    def _parents(self) -> tuple[set[str], dict[str, list[str]]]:
        """The names of the runs that others start from, and for each that is there the scenarios that would now."""
        parents = {runs.DEFAULT_NAME}
        starts: dict[str, list[str]] = {}
        try:
            decl = ProjectDecl.load(self.root)
            flows = [ProjectDecl.load(self.root, flow=flow) for flow in decl.flows] or [decl]
            names = scenarios.names(decl.chain)
        except (ChoicegraphError, OSError):  # a project that does not load has its runs still
            return parents, starts
        parents |= {runs.usual_name(of, None) for of in flows}
        for scenario in names:
            try:
                below = scenarios.read(decl.chain, scenario).below
            except (ChoicegraphError, OSError):
                continue
            for of in flows:
                bases = warm_start.bases(of, below)
                parents |= set(bases)
                if (nearest := next((b for b in bases if b in self.runs), None)) is not None:
                    starts.setdefault(nearest, []).append(scenario)
        return parents, {name: sorted(set(found)) for name, found in starts.items()}

    # ---------------------------------------------------------------- what a pick takes
    def items(self, asked: Iterable[Pick]) -> list[Item]:
        out: dict[tuple[str, str], Item] = {}
        for kind, name in asked:
            for item in self._pick(kind, name):
                whole = item.kind in (RUN, FAILED)  # a run goes once, however many picks take all of it
                key = (RUN if whole else item.kind, item.run.name)
                if key not in out or item.kind == FAILED:  # which brings NAME.before back
                    out[key] = item
        gone = [item.run.folder for item in out.values() if item.kind in (RUN, FAILED)]
        return [  # what is inside a run that goes as a whole goes with it
            item
            for item in out.values()
            if not any(folder == item.run.folder and item.kind not in (RUN, FAILED) for folder in gone)
            and not any(folder in item.run.folder.parents for folder in gone)
        ]

    def _pick(self, kind: str, name: str | None) -> Iterator[Item]:
        if name is None:
            among = [r for r in self.runs.values() if r.top not in self.busy]
        else:
            asked = self._named(name)
            among = [asked, *(self.inside(asked) if asked.several else ())]
        if kind == RUN:
            if name is not None:
                yield self._whole(among[0], RUN)
            return
        if kind == FAILED:
            for run in among:
                if run.several:
                    inner = self.inside(run)
                    if run.status in _ENDED_BADLY or not any(r.status == "finished" for r in inner):
                        if not any(r.status in ("finished", "checkpoint", "running") for r in inner):
                            yield self._whole(run, FAILED)
                elif run.status in _ENDED_BADLY:
                    yield self._whole(run, FAILED)
            return
        for run in among:
            if run.several or run.status not in ("finished", *(_ENDED_BADLY if kind == CHECKPOINTS else ())):
                continue
            here = Layout(run.folder)
            own = run.name != run.top and Path(run.name).name in _OWN
            if kind == CHECKPOINTS:
                if name is None and (run.top in self.parents or own):
                    continue
                if here.checkpoints.is_dir() and any(here.checkpoints.iterdir()):
                    yield Item(run, kind, (here.checkpoints,), self.scenarios_of(self.runs[run.top]))
            elif not own and here.state.is_dir():
                keep = (here.shadow, here.checkpoints)
                if paths := tuple(sorted(p for p in here.state.iterdir() if p not in keep)):
                    yield Item(run, kind, paths)

    def scenarios_of(self, run: Run) -> tuple[str, ...]:
        """The scenarios that start from the checkpoints of this run, when it has some."""
        has = any((c := Layout(r.folder).checkpoints).is_dir() and any(c.iterdir()) for r in self.inside(run))
        return tuple(self.starts.get(run.name, ())) if has else ()

    def _named(self, name: str) -> Run:
        given = str(name).replace("\\", "/").rstrip("/")
        given = given.removeprefix(f"{runs.RUNS}/")
        if (run := self.runs.get(given)) is None:
            if given in self.unreadable:
                raise SpecError(f"runs/{given}: its run.json cannot be read, so it is left alone")
            have = ", ".join(r.name for r in self.tops()) or "none yet"
            raise SpecError(f"{self.root} has no run {name} (runs: {have})")
        if run.top in self.busy:
            raise SpecError(f"runs/{run.name} is left alone: {self.busy[run.top]}")
        return run

    def _whole(self, run: Run, kind: str) -> Item:
        restores = None
        if kind == FAILED and run.name == run.top:
            before = self.runs.get(run.name + runs.BEFORE)
            if before is not None and before.status == "finished":
                restores = before.folder
        starts = () if kind == FAILED else self.scenarios_of(run)
        return Item(run, kind, (runs.real(run.folder),), starts, restores)


# --------------------------------------------------------------------------- the disk
def _files(path: Path) -> Iterator[str]:
    if path.is_dir() and not path.is_symlink():
        for top, _, names in os.walk(path):
            yield from (os.path.join(top, name) for name in names)
    else:
        yield str(path)


def freed(paths: Iterable[Path]) -> int:
    """The bytes that deleting these files and folders gives back: each file once, and none that has a name elsewhere."""
    found: dict[object, list[int]] = {}  # the file -> [its names among these, its names in all, its bytes]
    for file in {file for path in paths for file in _files(path)}:
        try:
            said = os.lstat(file)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(said.st_mode):
            continue
        which = (said.st_dev, said.st_ino) if said.st_ino else file  # a disk that numbers no files
        found.setdefault(which, [0, said.st_nlink, said.st_size])[0] += 1
    return sum(size for here, all_, size in found.values() if here >= all_)


def paths_of(items: Iterable[Item]) -> list[Path]:
    return [path for item in items for path in item.paths]


def about(items: Iterable[Item]) -> bool:
    """Whether what is freed will be a little less than `freed` says, as a run's tables are written before its rows go."""
    return any(i.kind == DETAIL and not (Layout(i.run.folder).outputs / runs.PANELS).is_file() for i in items)


# --------------------------------------------------------------------------- what can go
@dataclass(frozen=True)
class Offer:
    """One thing that can be asked for, with what it takes now."""

    pick: Pick
    what: str
    lost: str
    items: tuple[Item, ...]
    freed: int  # bytes, deleted alone


def offers(survey: Survey) -> list[Offer]:
    """Each kind that there is something of, and apart from those, the checkpoints of each run that others start from."""
    out = []

    def add(pick: Pick, what: str, lost: str, items: list[Item]) -> None:
        if items:
            out.append(Offer(pick, what, lost, tuple(items), freed(paths_of(items))))

    for kind in KINDS:
        items = survey.items([(kind, None)])
        n = len({item.run.name for item in items})
        runs_ = f"{n} run{'s' * (n != 1)}"
        what = {
            FAILED: f"{n} failed or stopped run{'s' * (n != 1)}",
            CHECKPOINTS: f"checkpoints of {runs_}",
            DETAIL: f"tables and choices of {runs_}",
        }[kind]
        add((kind, None), what, LOST[kind], items)
    for top in survey.tops():
        if top.name in survey.parents and top.name not in survey.busy:
            lost = LOST[CHECKPOINTS]
            if starts := survey.scenarios_of(top):
                lost = f"an edit, or running {', '.join(starts)}, then computes every step again"
            add((CHECKPOINTS, top.name), f"checkpoints of {top.name}", lost, survey.items([(CHECKPOINTS, top.name)]))
    return out


def used(folder: Path) -> int:
    """The bytes that a folder takes, each file once however many names it has in it."""
    found: dict[object, int] = {}
    for file in _files(folder):
        try:
            said = os.lstat(file)
        except FileNotFoundError:
            continue
        if stat.S_ISREG(said.st_mode):
            found[(said.st_dev, said.st_ino) if said.st_ino else file] = said.st_size
    return sum(found.values())


# --------------------------------------------------------------------------- deleting
def prune(root: str | Path, asked: Sequence[Pick]) -> Done:
    """Delete what these picks take of the runs of the project at `root`, as they are now."""
    survey = Survey(root)
    notes: list[str] = []
    first = survey.items(asked)
    told = freed(paths_of(first))
    added = 0  # the bytes of the tables that are written before the rows of a run go
    for item in first:  # while all of the run is there
        if item.kind == DETAIL:
            table = Layout(item.run.folder).outputs / runs.PANELS
            had = table.is_file()
            if why := _keep_tables(survey.root, item.run):
                notes.append(why)
            elif not had and table.is_file():
                added += table.stat().st_size
    gc.collect()  # which closes the files that were mapped to make them
    items = Survey(root).items(asked)  # making the tables put files in state/, which go with the rest
    done = []
    for item in items:
        try:
            with interrupt.held():
                _delete(item)
            done.append(item)
        except OSError as error:
            notes.append(
                f"{item.run.name}: could not delete {error.filename} ({error.strerror}): close what has it open"
            )
    stayed = freed(paths_of(item for item in items if item not in done))
    return Done(tuple(done), max(told - added - stayed, 0), tuple(notes))


def _delete(item: Item) -> None:
    folder = item.run.folder
    if item.kind in (RUN, FAILED):
        runs.clear(item.paths[0])  # of a link to a run on another disk, what it leads to: the link stays
        if (before := item.restores) is not None:
            if folder.is_symlink():
                folder.unlink()
            insist(lambda: before.rename(folder), folder.parent)
        return
    if item.kind == DETAIL:
        _without_detail(folder)  # first: cut short, the run says that it lacks what may be half gone
    for path in item.paths:
        delete(path)
    state = Layout(folder).state
    if state.is_dir() and not any(state.iterdir()):
        state.rmdir()


def _without_detail(folder: Path) -> None:
    """Say in run.json that the tables and choices went. The run is then as one that was run with save: {state: false},
    and has a new key, so that who had it open sees that it is no longer what it was."""
    meta = runs.said(folder / "run.json")
    meta.update(saved_run=False, pruned=["detail"], key=secrets.token_hex(8))
    meta["state"] = {**(meta.get("state") or {}), **saved_state.NOTHING}
    runs.put(folder / "run.json", meta)


def _keep_tables(root: Path, run: Run) -> str:
    """Before the tables of a run go, leave what the Results screen shows of them, for everyone and each segment
    (core.result_tables.results_only_runs). '' when that is done; else what to say."""
    from .compare_results.run_to_count import opened
    from .result_tables import results_only_runs

    if (Layout(run.folder).outputs / runs.PANELS).is_file() or run.meta.get("saved_run") is False:
        return ""
    try:
        decl = ProjectDecl.load(root, flow=run.meta.get("flow"))
        results_only_runs.write_with_lots(opened(run.folder), segments.read(decl.chain), run.folder)
    except Exception as error:  # the project's own Python may stop for any reason, and the disk is still wanted
        why = str(error).strip().partition("\n")[0]
        return f"{run.name}: Results shows its summaries only, as its tables could not be worked out ({why})"
    return ""
