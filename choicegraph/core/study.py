"""`choicegraph study NAME`: the runs of studies/NAME.yaml, and what they say (core.study_results).

    study file ──> Plan (core.study_plan): what varies, the draws, every run of the study
                     │
                base_000 the project as it is, by itself: the others start from its road times and prices
                     │
         free_transit_000, then base_001, free_transit_001, base_002, ...   as many at once as fit
                     │  each: its numbers are read, then its folder is thinned
                ranges/, effects.csv, report.html

Every run is `choicegraph run` with a scenario file of its own (core.settings.study_draws), so those of a scenario have the same
households and the same luck, and differ by what was drawn. The draws of a study with N runs are the first N of those with more, so
`--runs` adds runs to the ones there.

runs/NAME/ keeps the runs that finished (core.saved.study_runs), and the command given again makes the others. Runs of
two different projects never mix: it carries on only while the kept runs are what the study and the project say now
(`_changed`), and a run that read another file than base_000, as the project was edited meanwhile, stops the study
(`_use`). segments.yaml may change: what a run left for a segment is found by its filters (core.compare_results.studies), so
the runs that lack one are counted and said, and stay. One command at a time writes a study, and the runs that a
killed one left behind end first (core.several_runs `alone`).
"""

from __future__ import annotations

import contextlib
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from ..errors import ChoicegraphError, DataError, SpecError
from ..machine import cores as _cores, interrupt
from ..machine.files import insist
from . import several_runs, study_results
from .compare import edited_since
from .compare_results.run_to_count import opened
from .compare_results.studies import FOLDER as PANELS, segments_of
from .reporting.colour import mark, show
from .reporting.text_format import note
from .result_tables.results_only_runs import filters_of
from .saved import runs, study_runs
from .saved.compare_two_runs import other_households, said_of_households
from .saved.results import Results
from .saved.study_ranges import TOTALS, Found, Grid, beside, changes, numbers, ranges, shares_within
from .saved.study_runs import AGAIN, FIRST
from .settings import scenarios, segments, studies
from .settings.options import STATE_OPTION, given as given_options
from .settings.project_settings import ProjectDecl
from .settings.studies import BASE, ESTIMATED
from .settings.uncertain_numbers import Value
from .start_run import NotRun, option_pairs
from .status import status
from .study_plan import Plan, Planned, folder_of
from .world.run_folder_layout import Layout

FAILED_FIRST = 3  # when this many drawn runs end and none ever finished, the others would fail too
SAID_EVERY = 30.0  # seconds between two lines that say how far the study is


# --------------------------------------------------------------------------- from Python
@dataclass(frozen=True)
class StudyResult:
    """A study that ran, read from its folder as tables (Polars data frames). In each, `scenario` is `base` for the project
    itself, a scenario's name, or a scenario's change, such as `free_transit beside base`."""

    folder: Path

    @cached_property
    def ranges(self) -> dict[str, pl.DataFrame]:
        """How far each result can move. A table for the totals and one for each summary, by name, with `project`, `low`, `middle`,
        `high`, `mean` and `sd`, and what moves it most. Empty when no drawn run finished."""
        files = sorted((self.folder / study_results.RANGES).glob("*.csv"))
        return {path.stem: pl.read_csv(path, infer_schema_length=None) for path in files}

    @property
    def totals(self) -> pl.DataFrame | None:
        """`ranges["totals"]`, the one-number results."""
        return self.ranges.get(TOTALS)

    @cached_property
    def effects(self) -> pl.DataFrame | None:
        """Every input's part in every result."""
        path = self.folder / study_results.EFFECTS
        return pl.read_csv(path, infer_schema_length=None) if path.is_file() else None

    @cached_property
    def inputs(self) -> pl.DataFrame:
        """What each draw gave every input. Draw 0 is the project as it is."""
        return pl.read_csv(self.folder / study_runs.INPUTS, infer_schema_length=None)

    @cached_property
    def values(self) -> pl.DataFrame | None:
        """Every number of every run, a row each, by scenario, draw, table, row and value."""
        path = self.folder / study_runs.VALUES
        return pl.read_parquet(path) if path.is_file() else None

    @cached_property
    def runs(self) -> pl.DataFrame:
        """Each run that the study wants, with its `status` (finished, failed or not run), `seconds`, `peak_gb` and `message`, which
        says what stopped it. A failed run is left out of the other tables."""
        meta = study_runs.read(self.folder)
        there = [(name, meta["runs"].get(name) or {"status": "not run"}) for name in meta.get("wanted") or ()]
        types = {"status": pl.String, "seconds": pl.Float64, "peak_gb": pl.Float64, "message": pl.String}
        rows = [{"run": name, **{c: one.get(c) for c in types}} for name, one in there]
        return pl.DataFrame(rows, schema={"run": pl.String, **types}, strict=False)

    @property
    def report(self) -> Path:
        """The results as a page."""
        return self.folder / study_results.REPORT


@dataclass(frozen=True)
class _Asked:
    """What `choicegraph study` is given, from Python."""

    option: list[str]
    again: bool
    memory: str | None
    at_once: int | None
    cores: str | None = None  # local.yaml's


def study(
    project: str | Path,
    name: str,
    *,
    runs: int | None = None,
    again: bool = False,
    flow: str | None = None,
    sample: int | str | Path | None = None,
    inputs_dir: str | Path | None = None,
    skims_dir: str | Path | None = None,
    memory: float | str | None = None,
    at_once: int | None = None,
    options: dict[str, Any] | None = None,
) -> StudyResult:
    """Run `studies/NAME.yaml` of a project as `choicegraph study` does, and give its results as tables. The arguments are
    that command's flags: `study("demo", "fares_and_fuel", runs=20)`. Called again, it makes only the runs that are missing.

    Returns a StudyResult, also when some runs failed: its `runs` says which. Raises NotRun when the study was refused before
    it started, and a ChoicegraphError when it stopped before every run was tried."""
    if at_once is not None and at_once < 1:
        raise NotRun("at_once is at least 1")
    root = Path(project).absolute()
    _, said = _cores.apply(ProjectDecl.load(root, flow=flow).cores, None)
    if said:
        show(note(said))
    option = _as_flags(given_options(options, sample, inputs_dir, skims_dir))
    args = _Asked(option, again, None if memory is None else str(memory), at_once)
    plan = Plan.of(str(root), name, flow, option_pairs(option, "options"), runs, make_skims=True)
    for line in plan.lines():
        show(line)
    _, stopped = _go(plan, args)
    if stopped is not None:
        raise ChoicegraphError(f"{stopped}\n{plan.folder} keeps the runs that finished")
    return StudyResult(plan.folder)


def load_study(folder: str | Path) -> StudyResult:
    """A study that ran, by its folder, such as PROJECT/runs/fares_and_fuel. Nothing is run."""
    where = Path(folder).absolute()
    if not study_runs.is_study(where):
        raise SpecError(f"{folder} holds no study (it has no {study_runs.FILE})")
    return StudyResult(where)


def _as_flags(given: dict[str, Any]) -> list[str]:
    """Options as --option has them, as each run of a study is a command of its own."""
    for name, value in given.items():
        if not isinstance(value, str | int | float | Path):
            raise SpecError(f"{name}: {value!r}: a study takes text, a number, or true or false here")
    return [f"{name}={value}" for name, value in given.items()]


# --------------------------------------------------------------------------- the command
def run_study(args) -> int:
    """Make the runs of the study that are still to make, and print what they all say. The exit code is 1 when a run
    failed, or the study stopped before it had them all."""
    given = option_pairs(args.option, "--option")
    plan = Plan.of(args.project, args.study, args.flow, given, args.runs, make_skims=not args.plan)
    for line in plan.lines():
        show(line)
    if args.plan:
        for more in [*plan.check(), *_without_segments(plan, _kept(plan, args.again))]:
            show(note(more))
        if any(plan.skims[s] is None and c.skims for s, c in plan.changes.items()):
            show(note("the skim store is not made yet, so the names under skims: are not checked; the study makes it"))
        done = len(_finished(plan, _kept(plan, args.again)))
        show(f"nothing was run (--plan); {done} of {len(plan.runs)} runs are there")
        return 0
    try:
        return _go(plan, args)[0]
    except OSError as exc:  # a full disk
        stopped = mark("bad", "the study stopped:")
        show(f"{stopped} {exc}. {_carries_on(args)} carries on from the runs that finished", sys.stderr)
        return 1


def _go(plan: Plan, args) -> tuple[int, str | None]:
    """Make the runs and print what they say: the exit code, and why the study stopped before it had tried them all."""
    command = f"choicegraph study {plan.study.name}"
    with several_runs.alone(plan.folder, study_runs.read, command), interrupt.when_ended():
        return _carry_on(plan, args)


def _carry_on(plan: Plan, args) -> tuple[int, str | None]:
    stopped = None
    _put_back(plan)
    kept = _kept(plan, args.again)
    if kept is not None and kept["keep"] != plan.study.keep:
        show(note(f"the runs that are there were made with keep: {kept['keep']}, and stay as they are"))
    for more in _without_segments(plan, kept):
        show(note(more))
    if len(_finished(plan, kept)) < len(plan.runs):
        for more in plan.check():
            show(note(more))
        replaced = runs.prepare(plan.folder, many=runs.STUDY) if kept is None else None
        if replaced is not None:
            show(replaced.note)
        record = study_runs.Record(plan.folder, plan.decl.root, plan.settings, kept)
        ended = "stopped"
        try:
            ended, stopped = _make(plan, record, args)
        finally:
            with contextlib.suppress(OSError):
                record.meta["segments"] = segments_of(plan.folder, record.meta)
                record.end(ended)
            _settle(plan, record)
        kept = record.meta
    assert kept is not None
    return _tell(plan, kept, args), stopped


def _carries_on(args) -> str:
    return "the same command without --again" if args.again else "the same command"


def _put_back(plan: Plan) -> None:
    """The study that --again was replacing when it was killed, before a run of the new one had finished."""
    before = runs.beside(plan.folder)
    if not study_runs.is_study(before) or not study_runs.finished(study_runs.read(before)):
        return
    if plan.folder.exists():
        if not study_runs.is_study(plan.folder):
            return
        there = study_runs.read(plan.folder)
        if "status" not in there or _ended(plan.folder, there):  # one that can't be read may have runs too
            return
        runs.clear(plan.folder)
    insist(lambda: before.rename(plan.folder), before)
    show(f"no run of the study that was to replace it had finished, so {plan.folder} is as it was")


def _ended(folder: Path, meta: dict) -> list[str]:
    """The runs that finished, also those that did when the study itself was gone already."""
    return [
        name
        for name, run in meta["runs"].items()
        if run["status"] == "finished"
        or (run["status"] == "running" and runs.is_run(at := study_runs.run_folder(folder, name)))
        and runs.read(at).get("status") == "finished"
    ]


def _settle(plan: Plan, record: study_runs.Record) -> None:
    """The study that --again replaced goes once this one has all its runs, and comes back when this one has none."""
    before = runs.beside(plan.folder)
    if not study_runs.is_study(before):
        return
    if len(_finished(plan, record.meta)) == len(plan.runs) or not study_runs.finished(study_runs.read(before)):
        runs.clear(before)
    elif _ended(plan.folder, record.meta):
        show(f"the study it replaces is kept in {before} until this one has all its runs")
    else:
        runs.clear(plan.folder)
        insist(lambda: before.rename(plan.folder), before)
        show(f"no run finished, so {plan.folder} is left as it was")


def _kept(plan: Plan, again: bool) -> dict | None:
    """study.json of the runs to carry on from; None to start afresh, over what is in the folder."""
    if not study_runs.is_study(plan.folder):
        runs.replaceable(plan.folder, many=runs.STUDY)  # says what is in the way
        return None
    if again:
        return None
    kept = study_runs.read(plan.folder)
    if "status" not in kept:
        raise NotRun(
            f"{plan.folder / study_runs.FILE} cannot be read, so its runs are not known: put it right, or run "
            "the study with --again to make them all again"
        )
    if not _ended(plan.folder, kept):
        return None
    changed = _changed(plan, kept)
    if changed:
        before = runs.beside(plan.folder)
        if study_runs.is_study(before) and (have := len(study_runs.finished(study_runs.read(before)))):
            changed.append(f"the study that these runs were to replace is still in {before}, with {have} runs")
        raise NotRun(
            f"the {len(_ended(plan.folder, kept))} runs in {plan.folder} are not what this study would run now. Run it "
            "with --again to replace them all, or copy the study's file under another name to keep both. What changed:",
            changed,
        )
    return kept


def standing(plan: Plan) -> tuple[int, list[str]]:
    """How many runs of the study are there for it to carry on from, and what changed since they were made: with that it starts
    only with --again."""
    if not study_runs.is_study(plan.folder):
        return 0, []
    kept = study_runs.read(plan.folder)
    if "status" not in kept:
        return 0, [f"{study_runs.FILE} cannot be read"]
    ended = _ended(plan.folder, kept)
    changed = _changed(plan, kept) if ended else []
    return len(ended) if changed else len(_finished(plan, kept)), changed


def _finished(plan: Plan, kept: dict | None, same: bool = True) -> list[Planned]:
    """The runs of the plan that are there with their numbers. same: only those that are still what the plan says."""
    out = []
    for run in plan.runs:
        one = (kept or {"runs": {}})["runs"].get(run.name)
        if one is None or one["status"] != "finished" or (same and one["digest"] != run.digest):
            continue
        if study_runs.has_numbers(study_runs.run_folder(plan.folder, run.name)):
            out.append(run)
    return out


def _without_segments(plan: Plan, kept: dict | None) -> list[str]:
    """The segments that runs which are there have no tables for, as these ended before the segment was saved or changed.
    That makes no other result of theirs wrong, so it is said and the study goes on."""
    if kept is None:
        return []
    folders = [study_runs.run_folder(plan.folder, name) for name in study_runs.finished(kept)]
    ended = [filters_of(f).values() for f in folders if not Layout(f).world.is_dir()]  # one that keeps its rows has any
    out = []
    for name, segment in plan.segments.items():
        lack = sum(not any(segments.same(filters, segment.filters) for filters in of) for of in ended)
        if lack:
            out.append(
                f"{lack} of the {len(ended)} drawn runs that are there have no tables for the segment {name}, which was "
                "saved or changed since; --again makes them again"
            )
    return out


def _changed(plan: Plan, kept: dict) -> list[str]:
    """Why the runs that are there are not those of the plan, in words; empty when they are."""
    now, out = plan.settings, []
    if kept["choicegraph"] != runs.version():
        return [f"choicegraph {kept['choicegraph']}, now {runs.version()}"]  # which may write study.json otherwise
    for key in ("seed", "flow"):
        if kept[key] != now[key]:
            out.append(f"{key}: {kept[key]}, now {now[key]}")
    for what, key in (("", "vary"), ("option ", "options")):
        was, is_ = kept[key], now[key]
        for name in {**was, **is_}:
            if was.get(name) != is_.get(name):
                out.append(f"{what}{name}: {was.get(name, 'not set')}, now {is_.get(name, 'not set')}")
    for scenario in [s for s in kept["skims"] if s in now["skims"]]:
        if kept["skims"][scenario] != now["skims"][scenario]:
            out.append(f"the skims of {scenario}")
    if kept["summaries"] != now["summaries"]:
        out.append("the project's summaries, or the Python of one")
    folders = [study_runs.run_folder(plan.folder, name) for name in _ended(plan.folder, kept)]
    one = next((f for f in folders if runs.is_run(f)), None)  # base_000, as it is the first
    if one is not None:
        project = status(one, plan.decl.root)
        out += list(dict.fromkeys(f"the project: {s.reason}" for s in project.stale if s.own))
        out += [f"the project: {step} is no longer a step of it" for step in project.gone]
    if out:
        return out
    same = {run.name for run in _finished(plan, kept)}
    other = {run.scenario for run in _finished(plan, kept, same=False) if run.name not in same}
    return [plan.study.label if s == BASE else scenarios.shown(s) for s in sorted(other)]


# --------------------------------------------------------------------------- making the runs
class _Stop(Exception):
    """The study stops: going on would only fail again."""


class _Edited(SpecError):
    """A run read another project than the first one did."""


@dataclass
class _Making:
    """The runs being made: study.json kept up to date, each finished run read and thinned, and how far it is said."""

    plan: Plan
    record: study_runs.Record
    todo: int
    good: int  # drawn runs that finished, also before
    planned: dict[str, Planned] = field(default_factory=dict)
    done: int = 0  # by this command
    seconds: float = 0.0
    going: int = 0
    most: int = 1  # runs at once
    said: float = 0.0

    def began(self, run: several_runs.Run) -> None:
        self.going += 1
        self.most = max(self.most, self.going)
        self.record.set(run.what, self.planned[run.what].digest, "running")

    def ended(self, run: several_runs.Run) -> None:
        assert run.folder is not None
        self.going, self.done, self.seconds = self.going - 1, self.done + 1, self.seconds + run.seconds
        about = {"seconds": round(run.seconds, 1), "peak_gb": run.peak_gb}
        if run.code == 0:
            try:
                self.good += _use(self.plan, self.record, self.planned[run.what], **about)
            except _Edited as exc:
                raise _Stop(
                    f"{run.what}: {exc}, so the study stops here. Undo the edit and give the same command to carry on, "
                    "or make every run again with --again"
                ) from None
        else:
            self.record.set(run.what, self.planned[run.what].digest, "failed", **about, message=_message(run))
        if self.done >= FAILED_FIRST and not self.good:
            raise _Stop(f"the first {self.done} drawn runs all failed, so the study stops here")
        now, left = time.perf_counter(), self.todo - self.done
        if left and (self.done == 1 or now - self.said >= SAID_EVERY):
            wait = self.seconds / self.done * left / min(self.most, left)
            show(f"{self.done} of {self.todo} runs done, {mark('next', f'about {_time(wait)} left')}")
            self.said = now


def _message(run: several_runs.Run) -> str:
    """What stopped a run, as its run.json says, or its console for a run that was refused."""
    assert run.folder is not None
    return str(runs.read(run.folder).get("message") or run.said) if runs.is_run(run.folder) else run.said


def _use(plan: Plan, record: study_runs.Record, run: Planned, **about: object) -> bool:
    """Keep the numbers of a run that finished, drop what takes room in its folder, and say in study.json whether it can
    be used. _Edited: the run did not read what the first one did, so the two can't be put together."""
    folder, first = (study_runs.run_folder(plan.folder, name) for name in (run.name, FIRST))
    whole = plan.study.keep == studies.RUNS or run.name in (FIRST, AGAIN)
    try:
        of = Results.of(folder, "a study")
        other = plan.edited(of) if run.name == FIRST else edited_since(Results.of(first, "a study"), of)
        if other:
            raise _Edited(f"the project was edited while the study ran ({', '.join(dict.fromkeys(other))})")
        if not study_runs.has_numbers(folder):  # there when a study was killed before the folder was thinned
            before = first / study_runs.NUMBERS
            new = folder / f"{study_runs.NUMBERS}.new"
            numbers(folder, pl.read_parquet(before) if before.is_file() else None).write_parquet(new)
            new.replace(folder / study_runs.NUMBERS)
        if not whole:
            study_runs.thin(folder)
    except _Edited as exc:
        record.set(run.name, run.digest, "failed", **about, message=str(exc))
        raise
    except (SpecError, OSError, ValueError, KeyError, pl.exceptions.PolarsError) as exc:
        record.set(run.name, run.digest, "failed", **about, message=f"its results cannot be read: {exc}")
        return False
    record.set(run.name, run.digest, "finished", **about)
    return True


def _make(plan: Plan, record: study_runs.Record, args) -> tuple[str, str | None]:
    """Make the runs that are not there yet: base_000 first, by itself, then the others at once. Returns how the study
    ended, and why it stopped before it had tried them all."""
    try:
        _take_up(plan, record)
        there = {run.name for run in _finished(plan, record.meta)}
        todo = [run for run in plan.runs if run.name not in there]
        if there:
            show(f"{len(there)} of {len(plan.runs)} runs are there already; {len(todo)} to go")
        for run in plan.runs:
            run.write(plan.folder / study_runs.CHANGES)
        _write_inputs(plan)
        shutil.rmtree(plan.folder / PANELS, ignore_errors=True)  # of the runs that were there
        machine = several_runs.machine_for([plan.decl], plan.given, args.memory, args.at_once)
        argv = _argv(plan, args)
        if todo and todo[0].name == FIRST:
            first = todo.pop(0)
            log = study_runs.run_folder(plan.folder, FIRST) / "run.log"
            show(f"{mark('strong', FIRST)}, the project as it is; how far it is: {mark('next', str(log))}")
            _run(plan, record, [first], argv, replace(machine, at_once=1))
            one = record.meta["runs"][FIRST]
            if one["status"] != "finished":
                raise _Stop(f"{FIRST}, the project as it is, failed, so the study stops here")
            finished = mark("good", "finished")
            show(f"{FIRST}: {finished} in {_time(one['seconds'])}, {one['peak_gb'] or 0:.1f} GB")
        if todo:
            _try_segments(plan)
        peaks = [run.get("peak_gb") or 0 for run in record.meta["runs"].values()]
        machine.estimate_gb = max(peaks) or machine.estimate_gb
        failed = {name for name, run in record.meta["runs"].items() if run["status"] == "failed"}
        todo.sort(key=lambda run: run.name in failed)  # the others first: they may well do better
        _run(plan, record, todo, argv, machine)
    except _Stop as why:
        show(mark("bad", str(why)))
        return "failed", str(why)
    except KeyboardInterrupt:
        done = len(_finished(plan, record.meta))
        show(f"\nstopped; {done} of {len(plan.runs)} runs are kept, and {_carries_on(args)} carries on from them")
        raise
    failed_ = any(run["status"] == "failed" for run in record.meta["runs"].values())
    return "failed" if failed_ else "finished", None


def _try_segments(plan: Plan) -> None:
    """Stop at a segment whose filters do not work on the rows of the project's own run, as a word for a column of
    numbers: every drawn run would end without its tables."""
    if not plan.segments or plan.study.keep == studies.RUNS:
        return
    index = opened(study_runs.run_folder(plan.folder, FIRST))
    for name, segment in plan.segments.items():
        try:
            index.masks(segment.filters)
        except (SpecError, DataError, pl.exceptions.PolarsError) as exc:
            said = str(exc).splitlines()[0]
            raise _Stop(
                f"{segment.at}: {name}: {said}. No run could work out this segment, so the study stops here: put it right "
                "and give the same command"
            ) from None


def _take_up(plan: Plan, record: study_runs.Record) -> None:
    """Runs that had finished when the study before was killed, or stopped, and were not read yet."""
    for run in plan.runs:
        folder = study_runs.run_folder(plan.folder, run.name)
        one = record.meta["runs"].get(run.name)
        if one is None or one["status"] != "running" or one["digest"] != run.digest or not runs.is_run(folder):
            continue
        meta = runs.read(folder)
        if meta.get("status") == "finished":
            with contextlib.suppress(_Edited):  # it is made again
                _use(plan, record, run, seconds=meta.get("seconds", 0.0), peak_gb=meta.get("peak_gb"))


def _argv(plan: Plan, args) -> Callable[[Planned], list[str]]:
    """The command line of a run."""
    always = several_runs.quiet_run(plan.decl, args.memory, args.cores, args.option or ())
    base, again = (study_runs.run_folder(plan.folder, name).absolute() for name in (FIRST, AGAIN))
    warm = any(run.name == AGAIN for run in plan.runs)

    def argv(run: Planned) -> list[str]:
        first = run.name in (FIRST, AGAIN)  # what the others are measured from, and take steps from
        whole = first or plan.study.keep == studies.RUNS
        out = [
            *always,
            *several_runs.keeps(first),
            "--out",
            str(study_runs.run_folder(plan.folder, run.name).absolute()),
        ]
        out += ["--option", f"{STATE_OPTION}={'true' if whole else 'false'}"]
        if run.files:  # base_000 compiled what the project's models need
            file = (plan.folder / study_runs.CHANGES / f"{run.name}.yaml").absolute()
            out += ["--scenario", str(file), "--base", str(base), "--no-compile"]
            out += ["--steps-from", str(again)] if warm and not first else []
        return out

    return argv


def _run(
    plan: Plan,
    record: study_runs.Record,
    todo: list[Planned],
    argv: Callable[[Planned], list[str]],
    machine: several_runs.Machine,
) -> None:
    good = sum(run.name != FIRST for run in _finished(plan, record.meta))
    making = _Making(plan, record, len(todo), good, {run.name: run for run in todo})
    each = [several_runs.Run(r.name, argv(r), study_runs.run_folder(plan.folder, r.name)) for r in todo]
    again = next((run for run in each if run.what == AGAIN), None)
    for run in each:  # the others take steps from it
        run.after = None if run is again else again
    several_runs.run_all(each, machine, began=making.began, ended=making.ended, brief=True)


def _time(seconds: float) -> str:
    """40 s, 8 min, 1 h 20 min."""
    if seconds < 90:
        return f"{seconds:.0f} s"
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 90 else f"{minutes // 60} h {minutes % 60} min"


# --------------------------------------------------------------------------- what they say
def _tell(plan: Plan, kept: dict, args) -> int:
    """Put the runs together, write what they say to the study's folder and print the main of it."""
    there = _finished(plan, kept)
    failed = [run for run in plan.runs if (kept["runs"].get(run.name) or {}).get("status") == "failed"]
    if any(run.draw for run in there):
        found = results(plan, there)
        show("")
        for line in study_results.lines(found):
            show(line)
        show("")
        show(f"the results as a page: {mark('next', str(plan.folder / study_results.REPORT))}")
    if failed:
        lost = mark("bad", f"{len(failed)} of {len(plan.runs)} runs failed")
        show(f"{lost} and are left out; {_carries_on(args)} tries them again:")
        for run in failed[:5]:
            said = (kept["runs"][run.name].get("message") or "see its run.log").splitlines()[0]
            show(f"  {run.name}: {said}")
    return 1 if failed or len(there) < len(plan.runs) else 0


def results(plan: Plan, there: list[Planned]) -> dict[str, Found]:
    """The ranges of the base, of each scenario and of its changes beside what it starts from, written to the study's folder."""
    files: dict[str, dict[int, Path]] = {BASE: {}}
    for run in there:  # base_again, when there is one, comes after base_000 and is draw 0 in its place
        path = study_runs.run_folder(plan.folder, run.name) / study_runs.NUMBERS
        files.setdefault(run.scenario, {})[run.draw] = path
    shares = shares_within(study_runs.run_folder(plan.folder, there[0].name))
    each = {scenario: Grid.of(of, shares) for scenario, of in files.items()}
    base, seen = plan.changes[BASE], _write_inputs(plan)

    def inputs(of: Grid) -> dict[str, np.ndarray]:
        return {i: np.asarray([seen[k - 1][i] for k in of.runs if k]) for i in plan.study.movers}

    found = {BASE: ranges(each[BASE], inputs(each[BASE]))}
    for scenario in plan.study.scenarios:
        if scenario in each:
            found[scenario] = ranges(each[scenario], inputs(each[scenario]))
            before = study_runs.base_of(plan.extends, scenario, each)
            both = changes(each[scenario], each[before])
            pair = [_first_of(files[name], study_results.called(name)) for name in (before, scenario)]
            note_ = said_of_households([(pair[0], pair[1])]) if other_households(*pair) else ""
            found[beside(scenario, before)] = replace(ranges(both, inputs(both)), note=note_)
    study_results.write(found, plan.folder)
    own = {i: base.own(i) for i in plan.study.inputs}
    about: study_results.About = {
        "name": plan.study.name,
        "description": plan.study.description,
        "project": plan.decl.name,
        "varies": plan.varies,
        "own": {i: _own(v) for i, v in own.items() if v is not None},
    }
    study_results.report(found, inputs(each[BASE]), about, plan.folder)
    every = [
        pl.scan_parquet(path).select(pl.lit(scenario).alias("scenario"), pl.lit(draw).alias("draw"), pl.all())
        for scenario, of in files.items()
        for draw, path in of.items()
    ]
    pl.concat(every).sink_parquet(plan.folder / study_runs.VALUES)
    return found


def _first_of(files: dict[int, Path], name: str) -> Results:
    """The run of the first draw of these, {draw: its numbers}, under this name."""
    run = Results.of(files[min(files)].parent, "a study")
    return Results(run.folder, {**run.meta, "name": name})


def _own(value: object) -> float | str:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else str(value)


def _write_inputs(plan: Plan) -> list[dict[str, Value]]:
    """inputs.csv: what every input is in each draw, and in draw 0, the project as it is: 1 where the input is how many
    times as large its numbers are. Returns what each draw gave them, without draw 0."""
    base = plan.changes[BASE]
    seen = [{i: base.seen(i, drawn) for i, drawn in draw.items()} for draw in plan.draws]
    as_it_is = {}
    for i, r in plan.study.inputs.items():
        own = base.own(i)
        as_it_is[i] = own if own is not None else 1.0 if r.percent else None
    if plan.study.estimations:
        as_it_is[ESTIMATED] = 0
    rows = [{"draw": 0, **as_it_is}, *({"draw": k, **draw} for k, draw in enumerate(seen, 1))]
    pl.DataFrame(rows, infer_schema_length=None, strict=False).write_csv(plan.folder / study_runs.INPUTS)
    return seen


def format_studies(project: str, flow: str | None) -> list[str]:
    """What `choicegraph study` prints without a name: the project's studies."""
    decl = ProjectDecl.load(project, flow=flow)
    names = studies.names(decl.chain)
    if not names:
        return [f"{project} has no studies: write studies/NAME.yaml, which says what numbers vary and by how much"]
    rows = []
    for name in names:
        study = studies.read(decl.chain, name)
        folder = folder_of(decl, name)
        there = (
            study_runs.summary(folder)["status"].removeprefix("study, ") if study_runs.is_study(folder) else "not run"
        )
        inputs = f"{study.runs} draws of {', '.join(study.movers)}"
        rows.append((name, inputs, there, study.description))
    width = [max(len(row[i]) for row in rows) for i in range(3)]
    return [
        f"{mark('strong', name.ljust(width[0]))}  {'  '.join(c.ljust(w) for c, w in zip(row, [*width[1:], 0]))}".rstrip()
        for name, *row in rows
    ]
