"""A batch: a few runs that choicegraph makes by itself, each a change of the project beside one base run, to answer a
question about that run.

    with Batch.open(project, kind="trial", name="base-trials") as b:
        b.make([asked("dearer_fuel", {"constants": {"costPerMile": 20}}), ...])     # as many at once as fit
        b.measure("dearer_fuel", "car_miles").change                                # and .range, by chance alone

    base run ──┬─> dearer_fuel       every run has the base's households, seed and options, so it differs from the base
               ├─> dearer_fares      by what it changes and nothing else
               └─> ...               each: its tables are read, with what every lot of households adds, then it is thinned

Which runs a question needs may depend on what the first ones say: `make` can be called again. What is there is never made
twice: a run is known by what it changes (`Batch.find`), in this batch from before, or among the project's saved scenario runs.
Stopped, the same question carries on. Its runs are of one base run and one version of choicegraph: when the base was run
again since, they are made again.

A run with a road loop or shadow prices starts from those that the base ended on. Then the changes are measured from the
project as it is, run once more from there (`Batch.start`): how far the base's loop had still to go would look like an effect.

runs/NAME/ is laid out as core.saved.extra_run_files says, and one command at a time writes it.
"""

from __future__ import annotations

import contextlib
import gc
import hashlib
import json
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from ..errors import SpecError
from ..machine import interrupt
from ..skimstore import MANIFEST
from . import several_runs
from .compare import edited_since
from .compare_results.results_screen import Board
from .compare_results.rows import Measured, measured
from .compare_results.run_to_count import opened
from .reporting.colour import mark, show
from .reporting.text_format import and_, note
from .result_tables import results_only_runs
from .saved import extra_run_files, runs, seeds, study_runs, warm_start
from .saved.compare_two_runs import other_people, scenario_ran, told_differently
from .saved.extra_run_files import AGAIN, START
from .saved.results import Results
from .saved.resume import sha256_of
from .settings import groups, scenario_specs, segments
from .settings.options import STATE_OPTION
from .settings.project_settings import ProjectDecl
from .settings.scenarios import SUFFIX, Scenario
from .start_run import NotRun, has_loop
from .status import status
from .world.inputs import table_file
from .world.run_folder_layout import Layout
from .world.skim_catalog import store_folders

READER = "a batch of runs"


@dataclass(frozen=True)
class Asked:
    """One run to make: a scenario file and the CSVs beside it."""

    name: str  # of the run in its batch
    files: Mapping[str, str]  # <name>.yaml and the coefficient CSVs beside it -> what they say
    whole: bool = False  # keep all its tables, for filters and the map

    def __post_init__(self) -> None:
        runs.check_name(self.name)
        if self.name in (START, AGAIN) or f"{self.name}{SUFFIX}" not in self.files:
            raise SpecError(f"{self.name}: no name for a run of a batch, or it has no {self.name}{SUFFIX}")


def asked(name: str, changes: Mapping[str, Any], description: str = "", whole: bool = False) -> Asked:
    """The run of these changes: what a scenario file holds, by its headings."""
    said = {**({"description": description} if description else {}), **changes}
    return Asked(name, {f"{name}{SUFFIX}": yaml.safe_dump(said, sort_keys=False, width=120)}, whole)


@dataclass
class Batch:
    """The runs of one question, while its folder is held (`Batch.open`)."""

    folder: Path
    decl: ProjectDecl  # with the flow and the seed of the base run
    base: Path  # the folder of the base run
    record: study_runs.Record
    machine: several_runs.Machine
    argv: list[str]  # what every run's command line begins with
    board: Board  # knows the batch's runs by their names, and what they stand beside as extra_run_files.START
    start: Path  # the run that every change is measured from: the base, or the project once more from where it ended

    @classmethod
    @contextlib.contextmanager
    def open(
        cls,
        project: str | Path,
        *,
        kind: str,
        name: str,
        base: str | Path | None = None,
        flow: str | None = None,
        memory: str | None = None,
        cores: str | None = None,
        at_once: int | None = None,
        again: bool = False,
    ) -> Iterator[Batch]:
        """Hold runs/NAME for the runs of a question. kind: which question, in one word. base: the run it is about, by name or
        folder; None: the project's own. again: make every run again. NotRun when the base run is missing, is not what the
        project says now, or keeps no tables."""
        decl, base_folder = base_of(project, base, flow)
        folder = runs.run_folder(decl.root, name)
        meta = runs.read(base_folder)
        settings = _settings(kind, base_folder, meta, folder)
        with several_runs.alone(folder, extra_run_files.read, f"choicegraph {kind}"), interrupt.when_ended():
            earlier = _earlier(folder, settings, again)
            record = study_runs.Record(folder, decl.root, settings, earlier, extra_run_files.FILE)
            record.meta.setdefault("wanted", list((earlier or {}).get("wanted") or ()))
            record.meta.setdefault("about", dict((earlier or {}).get("about") or {}))
            record.write()
            given = {k: v for k, v in meta["options"].items() if meta["option_sources"].get(k) == "--option"}
            machine = several_runs.machine_for([decl], given, memory, at_once)
            machine.estimate_gb = meta.get("peak_gb") or machine.estimate_gb
            items = [
                f"{k}={json.dumps(v) if isinstance(v, bool) else v}" for k, v in given.items() if k != STATE_OPTION
            ]
            argv = [*several_runs.quiet_run(decl, memory, cores, items), "--no-compile"]
            if decl.origins.get("seed") == "--seed":  # the base was run with a seed of its own
                argv += ["--seed", str(meta["seed"])]
            if packages := (meta.get("state") or {}).get("packages"):  # only those that the command named
                argv += ["--packages", ",".join(packages)]
            argv += ["--base", str(base_folder), "--option", f"{STATE_OPTION}=true"]
            out = cls(folder, decl, base_folder, record, machine, argv, Board(decl.root), base_folder)
            ended = "failed"
            try:
                out._begin()
                yield out
                ended = "finished"
            except KeyboardInterrupt:
                ended = "stopped"
                raise
            finally:
                out.board = Board(decl.root)  # it maps files of the runs
                with contextlib.suppress(OSError):
                    record.end(ended)

    def _begin(self) -> None:
        """Know the runs that are there, and make the one that the changes are measured from, where that is another."""
        there = extra_run_files.folders(self.folder, self.record.meta)
        for name in [n for n in self.record.meta["runs"] if n not in there and not (n == AGAIN and START in there)]:
            del self.record.meta["runs"][name]
        self.start = there[START]
        if starts_warm(self.decl, self.base):
            text = yaml.safe_dump({"description": "the project as it is, from where its run ended"})
            once_more = _Run(AGAIN, {f"{AGAIN}{SUFFIX}": text}, True, "")
            if self._known.finished(AGAIN) is None:
                show(f"{mark('strong', AGAIN)}: the project as it is once more, from where its run ended")
                self._make([once_more])
            again = self._known.finished(AGAIN)
            if again is None:
                raise NotRun(f"the project as it is failed, so nothing else was run: {self.why(AGAIN)}")
            self.start = again
        for name, folder in {**there, START: self.start}.items():
            self.board.also(name, folder)

    # ---------------------------------------------------------------- making runs
    def make(self, runs_: Iterable[Asked]) -> dict[str, Path | None]:
        """Make those that are not there yet, as many at once as fit: name -> the folder of the run, None for one that failed
        (`why`). A run that changes the same as one that is there is that run."""
        todo, out = [], dict[str, Path | None]()
        wanted: list[str] = self.record.meta["wanted"]
        for one in runs_:
            run = _run(one, self.decl)
            wanted += [one.name] if one.name not in wanted else []
            found = self._there(run)
            if found is None:
                todo.append(run)
            else:
                out[one.name] = found
                self.board.also(one.name, found)
        self.record.write()
        if todo:
            self._make(todo)
        for run in todo:
            out[run.name] = self._known.finished(run.name)
            if (folder := out[run.name]) is not None:
                self.board.also(run.name, folder)
        return out

    def find(self, one: Asked) -> Path | None:
        """The finished run with these changes, whatever it is called."""
        return self._there(_run(one, self.decl))

    def why(self, name: str) -> str:
        """Why a run failed."""
        return str((self.record.meta["runs"].get(name) or {}).get("message") or "see its run.log").splitlines()[0]

    # ---------------------------------------------------------------- what they say
    @property
    def about(self) -> dict:
        """What the question keeps in batch.json for itself."""
        return self.record.meta["about"]

    def say(self, **about: object) -> None:
        self.record.meta["about"].update(about)
        self.record.write()

    def measure(
        self,
        name: str,
        panel: str,
        keys: Sequence[Sequence[object]] = ((),),
        value: str | None = None,
        filters: Mapping[str, str] | None = None,
    ) -> Measured:
        """One number of a run beside `start`: rows of a panel of the Results screen, added up. keys: of the rows, such as
        [("WALK",)]; a panel of one number has the row (). value: count or share, None for the one that the panel shows."""
        return measure(self.board, name, panel, keys, value, filters)

    # ---------------------------------------------------------------- inside
    @property
    def _known(self) -> _Known:
        return _Known(self.decl, self.folder, self.base, self.start, self.record.meta["runs"])

    def _there(self, run: _Run) -> Path | None:
        """A finished run with the same changes; one of the project's scenarios becomes a run of the batch."""
        known = self._known
        if (folder := known.kept(run)) is not None or (folder := known.saved(run)) is None:
            return folder
        key, taken = runs.read(folder).get("key"), runs.relative_to(folder, self.folder)
        self.record.set(run.name, run.digest, "finished", taken=taken, key=key, whole=True)
        show(f"{mark('strong', run.name)}: the run {folder.name} is of the same changes, so it is not made again")
        return folder

    def _make(self, todo: Sequence[_Run]) -> None:
        changes = self.folder / extra_run_files.CHANGES
        planned, each = {}, []
        again = self._known.finished(AGAIN) if starts_warm(self.decl, self.base) else None
        for run in todo:
            run.write(changes)
            folder = extra_run_files.run_folder(self.folder, run.name).absolute()
            file = (changes / f"{run.name}{SUFFIX}").absolute()
            planned[run.name] = run
            argv = [*self.argv, "--scenario", str(file), "--out", str(folder), *several_runs.keeps(run.name == AGAIN)]
            argv += ["--steps-from", str(again)] if again is not None and run.name != AGAIN else []
            each.append(several_runs.Run(run.name, argv, folder))

        def began(made: several_runs.Run) -> None:
            self.record.set(made.what, planned[made.what].digest, "running")

        def ended(made: several_runs.Run) -> None:
            self._ended(made, planned[made.what])

        try:
            several_runs.run_all(each, self.machine, began=began, ended=ended, brief=True)
        except KeyboardInterrupt:
            done = len(extra_run_files.folders(self.folder, self.record.meta)) - 1
            show(f"\nstopped; {done} runs are kept, and the same command carries on from them")
            raise

    def _ended(self, made: several_runs.Run, run: _Run) -> None:
        """Read a run that ended, thin it, and say in batch.json how it went."""
        assert made.folder is not None
        about: dict[str, object] = {"seconds": round(made.seconds, 1), "peak_gb": made.peak_gb}
        if run.whole:
            about["whole"] = True
        why = ""
        if made.code != 0:
            told = runs.read(made.folder).get("message") if runs.is_run(made.folder) else None
            why = str(told or made.said or f"it ended with code {made.code}")
        else:
            try:
                other = edited_since(Results.of(self.base, READER), Results.of(made.folder, READER))
                if other:
                    why = f"the project was edited while the runs were made ({', '.join(dict.fromkeys(other))})"
                elif not run.whole:
                    thin(made.folder, segments.read(self.decl.chain))
            except (SpecError, OSError, ValueError, KeyError, pl.exceptions.PolarsError) as exc:
                why = f"its results cannot be read: {exc}"
        if why:
            self.record.set(run.name, run.digest, "failed", **about, message=why)
        else:
            self.record.set(run.name, run.digest, "finished", **about)
            show(f"   {run.name}: {mark('good', 'finished')} in {made.seconds:.0f} s")


@dataclass(frozen=True)
class _Run:
    """A run, and what tells it from others."""

    name: str
    files: Mapping[str, str]
    whole: bool
    digest: str

    def write(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in self.files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")


def try_out(one: Asked, decl: ProjectDecl) -> None:
    """Raise what is wrong with a run before any is made: a batch makes none of the runs it is asked for then."""
    _run(one, decl)


def _run(one: Asked, decl: ProjectDecl) -> _Run:
    """The run of `one`, with a digest of all that decides it besides the project: what its file changes, and the tables and
    skims that it names."""
    run = _Run(one.name, one.files, one.whole, "")
    said, files = _read(run, decl)
    stamps = [(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in files]
    return replace(run, digest=hashlib.sha256(json.dumps([said, stamps]).encode()).hexdigest()[:16])


def _read(run: _Run, decl: ProjectDecl) -> tuple[str, list[Path]]:
    """What the run changes (`_said`), and the files of its own that it reads: the tables of its inputs:, and its skims.
    A mistake in its scenario is an error here."""
    with tempfile.TemporaryDirectory(prefix="choicegraph-batch-") as scratch:
        run.write(Path(scratch))
        file = str(Path(scratch) / f"{run.name}{SUFFIX}")
        decl = ProjectDecl.load(decl.root, flow=decl.flow, scenario=file)
        scenario = decl.scenario
        assert scenario is not None
        said = _said(scenario)  # reads its CSVs, while they are there
    out = [table_file(decl.inputs[t], decl.root, decl.options) for t in scenario.inputs if decl.inputs[t].file]
    if scenario.skims is not None:
        out += [f / MANIFEST for f in store_folders(decl.skims, decl.root, decl.options)]
    return said, [f for f in out if f.is_file()]


@dataclass(frozen=True)
class _Known:
    """Where a run of the same changes is, if there is one. It writes nothing."""

    decl: ProjectDecl
    folder: Path  # of the batch
    base: Path
    start: Path
    runs: Mapping[str, dict]  # those of batch.json

    def finished(self, name: str) -> Path | None:
        """The folder of the batch's run of this name, when it finished and is still there."""
        run = self.runs.get(name)
        if run is None or run["status"] != "finished":
            return None
        folder = (
            runs.absolute(run["taken"], self.folder)
            if "taken" in run
            else extra_run_files.run_folder(self.folder, name)
        )
        return folder if extra_run_files.still(folder, run) else None

    def kept(self, run: _Run) -> Path | None:
        """Of this batch."""
        for name in sorted(self.runs, key=lambda n: n != run.name):
            one = self.runs[name]
            if name != AGAIN and one["digest"] == run.digest and (one.get("whole") or not run.whole):
                if (folder := self.finished(name)) is not None:
                    return folder
        return None

    def saved(self, run: _Run) -> Path | None:
        """Of the project's scenarios."""
        scenarios = sorted(p.parent for p in self.folder.parent.glob("*/run.json"))
        return next((folder for folder in scenarios if self._same(folder, run)), None)

    def _same(self, folder: Path, run: _Run) -> bool:
        """Whether a saved run of the project is what this run would be."""
        try:
            meta = runs.read(folder)
            if meta.get("status") != "finished" or not meta.get("scenario") or not Layout(folder).world.is_dir():
                return False
            saved, start = Results(folder, meta), Results.of(self.start, READER)
            scenario = scenario_ran(saved)
            if scenario is None:
                return False
            said, files = _read(run, self.decl)
            if _said(scenario) != said:
                return False
            if starts_warm(self.decl, self.base):
                # steps that it took from another run were not started from where the base ended
                if any(meta.get(k) != start.meta.get(k) for k in ("warm_start", "warm_prices")) or "carried_on" in meta:
                    return False
            began = datetime.fromisoformat(str(meta["started"])).timestamp()
            if any(f.stat().st_mtime > began for f in files):  # another file by now
                return False
            return not other_people(start, saved) and not told_differently(
                Results.of(self.base, READER), saved, prices=False
            )
        except (SpecError, OSError, ValueError, KeyError):
            return False


def standing(
    project: str | Path,
    asked_: Iterable[Asked],
    *,
    kind: str,
    name: str,
    base: str | Path | None = None,
    flow: str | None = None,
) -> tuple[dict[str, Path | None], str]:
    """What is there already of the runs of a question, and what stands in the way of it: name -> the finished run of the same
    changes, None for one that is still to be made. The text is empty when all is well; else the base run cannot be asked, or
    the runs from before are beside another one and would be made again. Holds nothing and writes nothing, for a screen."""
    wanted = list(asked_)
    try:
        decl, base_folder = base_of(project, base, flow)
    except NotRun as exc:
        return {one.name: None for one in wanted}, str(exc)
    return found(decl, base_folder, wanted, kind=kind, name=name)


def found(
    decl: ProjectDecl, base: Path, asked_: Iterable[Asked], *, kind: str, name: str, own: bool = False
) -> tuple[dict[str, Path | None], str]:
    """`standing` of a base run that is known. own: only the runs that the batch has, and not a scenario of the project that
    could be one of them."""
    folder = runs.run_folder(decl.root, name)
    was, changed = {}, ""
    if extra_run_files.is_batch(folder):
        was = extra_run_files.read(folder)
        if differs := _differs(was, _settings(kind, base, runs.read(base), folder)):
            changed, was = differs if study_runs.finished(was) else "", {}
    known = _Known(decl, folder, base, base, was.get("runs", {}))
    if starts_warm(decl, base):
        known = replace(known, start=known.finished(AGAIN) or base)
    todo = [_run(one, decl) for one in asked_]
    return {run.name: known.kept(run) or (None if own else known.saved(run)) for run in todo}, changed


# --------------------------------------------------------------------------- the base run
def base_of(project: str | Path, base: str | Path | None, flow: str | None = None) -> tuple[ProjectDecl, Path]:
    """The base run that a question is about, and the project with its flow and seed. NotRun when nothing can stand beside it."""
    decl = ProjectDecl.load(project, flow=flow)
    folder = runs.resolve_run(base, decl.root) if base is not None else warm_start.base_run(decl)
    if seeds.is_seeds(folder):
        folder = next(iter(seeds.finished(folder).values()), folder)
    called = folder.name if base is None else str(base)
    if not runs.is_run(folder):
        raise NotRun(f"there is no run {called} yet to change something in: run the project first (choicegraph run)")
    meta = runs.read(folder)
    if meta.get("status") != "finished":
        raise NotRun(f"the run {called} is {runs.status(meta) or 'not finished'}: it is asked of a finished run")
    if meta.get("scenario"):
        raise NotRun(f"the run {called} is of the scenario {meta['scenario']}: it is asked of the project as it is")
    if not meta.get("saved_run", True) or not Layout(folder).world.is_dir():
        raise NotRun(f"the run {called} kept no tables: run it again with --option save.state=true")
    decl = ProjectDecl.load(project, flow=meta["flow"])
    if decl.seed != meta["seed"]:
        decl = ProjectDecl.load(project, flow=meta["flow"], seed=meta["seed"])
    now = status(folder, decl.root)
    out = list(dict.fromkeys(f"{s.step}: {s.reason}" for s in now.stale if s.own))
    out += [f"{step} is no longer a step of the project" for step in now.gone]
    if out:
        raise NotRun(f"the project was edited since the run {called}, so run it again first. What changed:", out)
    return decl, folder.absolute()


def starts_warm(decl: ProjectDecl, base: Path) -> bool:
    """Whether a run beside the base starts from what it ended on: the road times of a loop, or its shadow prices."""
    return has_loop(decl) or Layout(base).shadow.is_dir()


def _settings(kind: str, base: Path, meta: dict, folder: Path) -> dict:
    """What the runs of a batch are made beside: they are kept while this is the same."""
    named = {"folder": runs.relative_to(base, folder), "name": runs.called(base), "key": meta.get("key")}
    return {"kind": kind, "base": named, "seed": meta["seed"], "flow": meta["flow"]}


def _earlier(folder: Path, settings: dict, again: bool) -> dict | None:
    """batch.json of the runs that are there to go on from. Where they are beside another run, they go."""
    runs.replaceable(folder, many=runs.BATCH)  # says what is in the way
    if not extra_run_files.is_batch(folder):
        return None
    was = extra_run_files.read(folder)
    differs = _differs(was, settings)
    if not differs and not again:
        return was
    if study_runs.finished(was) and not again:
        show(note(f"{folder.name}: {differs}, so they are made again"))
    runs.clear(folder)
    return None


def _differs(was: dict, settings: dict) -> str:
    """Why the runs of a batch cannot be gone on from; empty when they can."""
    differs = [k for k, v in {**settings, "choicegraph": runs.version()}.items() if was.get(k) != v]
    if not differs:
        return ""
    other = "with another version of choicegraph" if differs == ["choicegraph"] else "beside another run"
    return f"the runs from before were made {other}"


# --------------------------------------------------------------------------- one run
def thin(folder: Path, saved: Mapping[str, segments.Segment]) -> None:
    """Leave of a finished run its tables, for everyone and for each segment, with what every lot of households adds."""
    results_only_runs.write_with_lots(opened(folder), saved, folder)
    gc.collect()  # what the index mapped of the files that go
    meta = runs.read(folder)
    study_runs.thin(folder)
    runs.write(folder, {**meta, "saved_run": False})


def measure(
    board: Board,
    name: str,
    panel: str,
    keys: Sequence[Sequence[object]] = ((),),
    value: str | None = None,
    filters: Mapping[str, str] | None = None,
) -> Measured:
    """`Batch.measure`, of a batch that nobody holds: board is `board_of` it."""
    view = board.look(START, [name], filters)
    if name not in view.beside:
        raise SpecError(next(iter({**view.said["refused"], **view.said["cannot"]}.values())))
    shown = next((s for s in view.shown if s.panel.name == panel), None)
    if shown is None:
        have = and_(sorted(s.panel.name for s in view.shown))
        raise SpecError(
            view.said["left_out"].get(panel) or f"there is no summary or decision {panel}; there are {have}"
        )
    column = next((c for c in shown.columns if c.name == name), None)
    was, now = column.pairs[0] if column else (None, None)
    return measured(was, now, shown.panel, keys, value)


def board_of(folder: str | Path) -> Board:
    """The runs of a saved batch by name, and what they stand beside as `extra_run_files.START`."""
    meta = extra_run_files.read(folder)
    return Board(runs.project_of(folder, meta), extra_run_files.folders(folder, meta))


def _said(scenario: Scenario) -> str:
    """What a scenario changes, in one way whoever wrote it."""

    def number(x: object) -> object:
        if isinstance(x, dict):
            return {str(k): number(v) for k, v in sorted(x.items(), key=lambda item: str(item[0]))}
        return float(x) if isinstance(x, int | float) and not isinstance(x, bool) else x

    rows: dict[str, list] = {}
    for named in scenario.rows:
        if named.value is not None:
            rows.setdefault(named.model, []).append([named.value[0], float(named.value[1])])
        else:
            table = pl.read_csv(named.file, infer_schema=False)
            rows.setdefault(named.model, []).append(
                sorted(json.dumps(r) for r in table.select(sorted(table.columns)).rows())
            )
    inputs: dict[str, list] = {}  # each scenario that this one starts from may change a part of an entry
    for layer in scenario.layers:
        for table_name, entry in layer.inputs.items():
            inputs.setdefault(table_name, []).append(number({"file": entry} if isinstance(entry, str) else entry))
    times = None if scenario.scaling is None else scenario.scaling.patterns
    own = list(groups.written(scenario.groups, None).items())  # in their order: of two, the first counts
    specs = {rel: sha256_of(path) for rel, path in scenario_specs.files_of(scenario).items()}
    parts = [
        scenario.constants,
        rows,
        inputs,
        scenario.skims,
        times,
        scenario.options,
        own,
        *([specs] if specs else []),
        *([steps] if (steps := [layer.steps for layer in scenario.layers if layer.steps]) else []),
    ]
    return json.dumps([number(p) if isinstance(p, dict) else p for p in parts], sort_keys=True, default=str)
