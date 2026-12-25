"""`choicegraph study NAME`: the runs of studies/NAME.yaml, and what they say (core.study_results).

    study file ──> Plan: what varies, the draws, every run of the study
                     │
                base_000 the project as it is, by itself: the others start from its road times and prices
                     │
         free_transit_000, then base_001, free_transit_001, base_002, ...   as many at once as fit
                     │  each: its numbers are read, then its folder is thinned
                ranges/, effects.csv, report.html

Every run is `choicegraph run` with a scenario file of its own (core.settings.drawn), so all have the same households and
the same luck, and differ by what was drawn. The draws of a study with N runs are the first N of those with more, so
`--runs` adds runs to the ones there. runs/NAME/ keeps the runs that finished (core.saved.study_runs): the command given
again makes the others. It carries on only while the kept runs are what the study and the project say now (`_changed`).
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path

import numpy as np
import polars as pl

from ..errors import SpecError
from . import side_by_side, study_results
from .launch import NotRun, option_pairs
from .lint.graph import describe
from .saved import runs, study_runs
from .settings import scenarios, studies
from .settings.drawn import Changes, Draws
from .settings.options import STATE_OPTION
from .settings.project_decl import ProjectDecl
from .settings.ranges import Value, uniforms
from .settings.studies import BASE, Study
from .status import status
from .study_results import Found, beside, changes, numbers, ranges
from .world.catalog import SkimCatalog, build_catalog, held_skims, store_folders

FAILED_FIRST = 3  # when this many drawn runs end and none finished, the others would fail too
SAID_EVERY = 30.0  # seconds between two lines that say how far the study is


@dataclass(frozen=True)
class Planned:
    """One run of a study."""

    scenario: str  # BASE: the project without one
    draw: int  # 0: nothing is drawn
    files: dict[str, str]  # the scenario file and the CSVs beside it, by name; none for base_000
    digest: str  # of what they say

    @property
    def name(self) -> str:
        return study_runs.run_name(self.scenario, self.draw)


@dataclass
class Plan:
    """A study in its project: what varies, what is drawn, and the runs. Nothing is written."""

    study: Study
    decl: ProjectDecl
    given: dict  # --option
    folder: Path
    changes: dict[str, Changes]  # of each scenario, BASE first
    draws: Sequence[Draws]
    skims: dict[str, str | None]  # scenario -> the digest of its skim store

    @classmethod
    def of(cls, project: str, name: str, flow: str | None, given: dict, runs_: int | None, make_skims: bool) -> Plan:
        """The study `name` of a project. runs_: --runs, instead of the file's. make_skims: convert the project's matrices
        into its skim store first when that is still to do; without it such skims are not checked."""
        decl = ProjectDecl.load(project, flow=flow)
        study = studies.read(decl.chain, name)
        if runs_ is not None:
            study = replace(study, runs=studies.whole(runs_, "--runs"))
        changes_, digests = {}, {}
        for scenario in (BASE, *study.scenarios):
            of = decl if scenario == BASE else ProjectDecl.load(project, flow=flow, scenario=scenario)
            names, digests[scenario] = _skims(of, given, make_skims)
            changes_[scenario] = Changes.of(study, of, names)
        u = uniforms(study.runs, len(study.inputs), decl.seed)
        columns = [r.drawn(u[:, j]) for j, r in enumerate(study.inputs.values())]
        draws = [dict(zip(study.inputs, row)) for row in zip(*columns)]
        named = study.name if runs.default_name(decl) == runs.DEFAULT_NAME else f"{study.name}.{decl.flow}"
        return cls(study, decl, given, runs.run_folder(decl.root, named), changes_, draws, digests)

    @cached_property
    def runs(self) -> list[Planned]:
        """Every run, in the order they are made: a run that has its pair beside it says more than one that has not."""
        out = [Planned(BASE, 0, {}, "")]
        for draw in range(self.study.runs + 1):
            for scenario, of in self.changes.items():
                if (scenario, draw) == (BASE, 0):
                    continue
                drawn = f"draw {draw} of the study {self.study.name}" if draw else "nothing drawn"
                said = drawn if scenario == BASE else f"{scenario}, {drawn}"
                name = study_runs.run_name(scenario, draw)
                files, digest = of.files(self.draws[draw - 1] if draw else None, name, said)
                out.append(Planned(scenario, draw, files, digest))
        return out

    @property
    def settings(self) -> dict:
        """What study.json says of the study: with the runs' digests, all that decides its results but the project."""
        base = self.changes[BASE]
        return {
            "description": self.study.description,
            "wanted": len(self.runs),
            "scenarios": list(self.study.scenarios),
            "vary": {i: f"{base.said(i)}, {r.said}" for i, r in self.study.inputs.items()},
            "keep": self.study.keep,
            "seed": self.decl.seed,
            "flow": self.decl.flow,
            "options": {k: str(v) for k, v in {**self.decl.options, **self.given}.items() if not k.startswith("save.")},
            "skims": self.skims,
        }

    def lint(self) -> None:
        """Refuse the study when lint finds a problem in the project, or in a scenario with the first draw."""
        with tempfile.TemporaryDirectory(prefix="choicegraph-study-") as scratch:
            for run in [self.runs[0], *(r for r in self.runs if r.draw == 1)]:
                _write(run, Path(scratch))
                scenario = Path(scratch) / f"{run.name}.yaml" if run.files else None
                options = self.given or None
                found = describe(self.decl.root, None, options, flow=self.decl.flow, scenario=scenario).problems
                if found:
                    raise NotRun(f"lint found problems in {run.scenario}, so nothing was run:", found)

    def lines(self) -> list[str]:
        """The study in words."""
        study, base = self.study, self.changes[BASE]
        rows = [("varies", "in the project", "drawn")]
        rows += [(name, base.said(name), range_.said) for name, range_ in study.inputs.items()]
        width = [max(len(row[i]) for row in rows) for i in range(2)]
        with_ = f", for the project and for {', '.join(study.scenarios)}" if study.scenarios else ""
        draws = f"{study.runs} draw{'s' if study.runs > 1 else ''}"
        return [
            f"study {study.name}{f': {study.description.strip()}' if study.description else ''}",
            *(f"  {a.ljust(width[0])}  {b.ljust(width[1])}  {c}" for a, b, c in rows),
            f"{draws}{with_}: {len(self.runs)} runs, saved to {self.folder}",
            *(f"note: {note}" for note in base.notes(self.draws)),
        ]


def _skims(decl: ProjectDecl, given: dict, make: bool) -> tuple[set[str] | None, str | None]:
    """The names of the skims that the runs read, and the digest of their store; None for a store that is not made."""
    options = {**decl.options, **given}
    catalog: SkimCatalog = build_catalog(decl.skims, decl.root, options)
    if make:
        catalog.build_stores()
    folders = store_folders(decl.skims, decl.root, options)
    if not folders or not all((f / "manifest.json").is_file() for f in folders):
        return None, None
    return held_skims(folders), catalog.digest()


def _write(run: Planned, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in run.files.items():
        (folder / name).write_text(text, encoding="utf-8")


# --------------------------------------------------------------------------- the command
def run_study(args) -> int:
    """Make the runs of the study that are still to make, and print what they all say. The exit code is 1 when a run
    failed."""
    given = option_pairs(args.option, "--option")
    plan = Plan.of(args.project, args.study, args.flow, given, args.runs, make_skims=not args.plan)
    for line in plan.lines():
        print(line, flush=True)
    kept, set_aside = _kept(plan, args.again)
    if any(plan.skims[s] is None and c.skims for s, c in plan.changes.items()):
        print("note: the skim store is not made yet, so the names under skims: are not checked; the study makes it")
    if args.plan:
        plan.lint()
        done = len(_finished(plan, kept))
        print(f"nothing was run (--plan); {done} of {len(plan.runs)} runs are there")
        return 0
    if len(_finished(plan, kept)) < len(plan.runs):
        plan.lint()
        replaced = runs.prepare(plan.folder, study=True) if set_aside else None
        if replaced is not None:
            print(replaced.note, flush=True)
        record = study_runs.Record(plan.folder, plan.decl.root, plan.settings, kept)
        ended = "stopped"
        try:
            ended = _make(plan, record, args)
        finally:
            record.end(ended)
            if replaced is not None:
                _settle(replaced, plan, record)
        kept = record.meta
    return _tell(plan, kept or {"runs": {}})


def _settle(replaced: runs.Replaced, plan: Plan, record: study_runs.Record) -> None:
    """The study that --again replaces goes once this one has all its runs, and comes back when this one has none."""
    if len(_finished(plan, record.meta)) == len(plan.runs) or not study_runs.finished(study_runs.read(replaced.kept)):
        replaced.delete()
    elif study_runs.finished(record.meta):
        print(f"the study it is to replace is kept in {replaced.kept}")
    else:
        replaced.put_back()
        print(f"no run finished, so {replaced.folder} is left as it was")


def _kept(plan: Plan, again: bool) -> tuple[dict | None, bool]:
    """study.json of the runs to carry on from, None to start afresh; and whether a study in the folder goes."""
    if not study_runs.is_study(plan.folder):
        return None, plan.folder.exists()  # `prepare` says what is in the way, if anything is
    kept = study_runs.read(plan.folder)
    if runs.status(kept) == "running":
        raise NotRun(f"{plan.folder} is being written by a study that is still going (process {kept['pid']})")
    if again or not _finished(plan, kept, same=False):
        return None, True
    changed = _changed(plan, kept)
    if changed:
        done = len(study_runs.finished(kept))
        raise NotRun(
            f"the {done} runs in {plan.folder} are not what this study would run now. Run it with --again to replace "
            "them all, or copy the study's file under another name to keep both. What changed:",
            changed,
        )
    return kept, False


def _finished(plan: Plan, kept: dict | None, same: bool = True) -> list[Planned]:
    """The runs of the plan that are there with their numbers. same: only those that are still what the plan says."""
    out = []
    for run in plan.runs:
        one = (kept or {"runs": {}})["runs"].get(run.name)
        if one is None or one["status"] != "finished" or (same and one["digest"] != run.digest):
            continue
        if (study_runs.run_folder(plan.folder, run.name) / study_runs.NUMBERS).is_file():
            out.append(run)
    return out


def _changed(plan: Plan, kept: dict) -> list[str]:
    """Why the runs that are there are not those of the plan, in words; empty when they are."""
    now, out = plan.settings, []
    if kept["choicegraph"] != runs.version():
        out.append(f"choicegraph {kept['choicegraph']}, now {runs.version()}")
    for key in ("seed", "flow"):
        if kept[key] != now[key]:
            out.append(f"{key}: {kept[key]}, now {now[key]}")
    for what, key in (("", "vary"), ("option ", "options")):
        was, is_ = kept[key], now[key]
        for name in {**was, **is_}:
            if was.get(name) != is_.get(name):
                out.append(f"{what}{name}: {was.get(name, 'not set')}, now {is_.get(name, 'not set')}")
    for scenario in set(kept["skims"]) & set(now["skims"]):
        if kept["skims"][scenario] != now["skims"][scenario]:
            out.append(f"the skims of {scenario}")
    base = study_runs.run_folder(plan.folder, study_runs.run_name(BASE, 0))
    if runs.is_run(base) and runs.read(base).get("status") == "finished":
        out += list(dict.fromkeys(f"the project: {s.reason}" for s in status(base, plan.decl.root).stale if s.own))
    if out:
        return out
    same = {run.name for run in _finished(plan, kept)}
    other = {run.scenario for run in _finished(plan, kept, same=False) if run.name not in same}
    return [plan.study.label if s == BASE else scenarios.shown(s) for s in sorted(other)]


# --------------------------------------------------------------------------- making the runs
class _Stop(Exception):
    """The study stops: going on would only fail again."""


@dataclass
class _Making:
    """The runs being made: study.json kept up to date, each finished run read and thinned, and how far it is said."""

    plan: Plan
    record: study_runs.Record
    todo: int
    planned: dict[str, Planned] = field(default_factory=dict)
    done: int = 0  # by this command
    good: int = 0
    seconds: float = 0.0
    going: int = 0
    most: int = 1  # runs at once
    said: float = 0.0

    def began(self, run: side_by_side.Run) -> None:
        self.going += 1
        self.most = max(self.most, self.going)
        self.record.set(run.what, self.planned[run.what].digest, "running")

    def ended(self, run: side_by_side.Run) -> None:
        assert run.folder is not None
        self.going, self.done, self.seconds = self.going - 1, self.done + 1, self.seconds + run.seconds
        how, message = "finished" if run.code == 0 else "failed", _message(run.folder)
        if run.code == 0:
            try:
                _keep_numbers(run.folder, whole=self.plan.study.keep == studies.RUNS or run.what == _first())
            except (SpecError, OSError, ValueError, pl.exceptions.PolarsError) as exc:
                how, message = "failed", f"its results cannot be read: {exc}"
        about = {"seconds": round(run.seconds, 1), "peak_gb": run.peak_gb}
        self.record.set(
            run.what, self.planned[run.what].digest, how, **about, **({"message": message} if message else {})
        )
        self.good += how == "finished"
        if self.done >= FAILED_FIRST and not self.good:
            raise _Stop(f"the first {self.done} drawn runs all failed, so the study stops here")
        self._say()

    def _say(self) -> None:
        now, left = time.perf_counter(), self.todo - self.done
        if left and (self.done == 1 or now - self.said >= SAID_EVERY):
            wait = self.seconds / self.done * left / min(self.most, left)
            print(f"{self.done} of {self.todo} runs done, about {_time(wait)} left", flush=True)
            self.said = now


def _first() -> str:
    return study_runs.run_name(BASE, 0)


def _message(folder: Path) -> str:
    """What stopped a run, as its run.json says."""
    return str(runs.read(folder).get("message") or "") if runs.is_run(folder) else ""


def _keep_numbers(folder: Path, whole: bool) -> None:
    """Keep the numbers of a finished run, then drop what takes room in its folder, unless it stays whole."""
    path = folder / study_runs.NUMBERS
    new = path.with_suffix(".new")
    numbers(folder).write_parquet(new)
    if not whole:
        study_runs.thin(folder)
    new.replace(path)


def _make(plan: Plan, record: study_runs.Record, args) -> str:
    """Make the runs that are not there yet: base_000 first, by itself, then the others at once. Returns how the study
    ended."""
    _take_up(plan, record)
    there = {run.name for run in _finished(plan, record.meta)}
    todo = [run for run in plan.runs if run.name not in there]
    if there:
        print(f"{len(there)} of {len(plan.runs)} runs are there already; {len(todo)} to go", flush=True)
    for run in plan.runs:
        _write(run, plan.folder / study_runs.CHANGES)
    machine = side_by_side.machine_for([plan.decl], plan.given, args.memory, args.at_once)
    argv = _argv(plan, args)
    first = [run for run in todo if run.name == _first()]
    try:
        if first:
            folder = study_runs.run_folder(plan.folder, _first())
            print(f"{_first()}, the project as it is; how far it is: {folder / 'run.log'}", flush=True)
            _run(plan, record, first, argv, replace(machine, at_once=1))
            one = record.meta["runs"][_first()]
            if one["status"] != "finished":
                raise _Stop(f"{_first()}, the project as it is, failed, so the study stops here")
            print(f"{_first()}: finished in {_time(one['seconds'])}, {one['peak_gb'] or 0:.1f} GB", flush=True)
        peaks = [run.get("peak_gb") or 0 for run in record.meta["runs"].values()]
        machine.estimate_gb = max(peaks) or machine.estimate_gb
        _run(plan, record, [run for run in todo if run not in first], argv, machine)
    except _Stop as why:
        print(why, flush=True)
        return "failed"
    except KeyboardInterrupt:
        done = len(_finished(plan, record.meta))
        print(f"\nstopped; {done} of {len(plan.runs)} runs are kept, and the same command carries on from them")
        raise
    failed = any(run["status"] == "failed" for run in record.meta["runs"].values())
    return "failed" if failed else "finished"


def _take_up(plan: Plan, record: study_runs.Record) -> None:
    """Runs that had finished when the study before was killed, their numbers not read yet."""
    for run in plan.runs:
        folder = study_runs.run_folder(plan.folder, run.name)
        one = record.meta["runs"].get(run.name)
        if one is None or one["status"] != "running" or one["digest"] != run.digest or not runs.is_run(folder):
            continue
        meta = runs.read(folder)
        if meta.get("status") == "finished":
            _keep_numbers(folder, whole=plan.study.keep == studies.RUNS or run.name == _first())
            record.set(run.name, run.digest, "finished", seconds=meta["seconds"], peak_gb=meta.get("peak_gb"))


def _argv(plan: Plan, args) -> Callable[[Planned], list[str]]:
    """The command line of a run."""
    always = ["run", str(plan.decl.root), "--flow", plan.decl.flow, "--quiet"]
    for flag, value in (("--memory", args.memory), ("--cores", args.cores)):
        always += [flag, str(value)] if value is not None else []
    for item in args.option or []:
        always += ["--option", item]
    base = study_runs.run_folder(plan.folder, _first()).absolute()

    def argv(run: Planned) -> list[str]:
        whole = run.name == _first() or plan.study.keep == studies.RUNS
        out = [*always, "--out", str(study_runs.run_folder(plan.folder, run.name).absolute())]
        out += ["--option", f"{STATE_OPTION}={'true' if whole else 'false'}"]
        if run.files:  # base_000 compiled what the project's models need
            file = (plan.folder / study_runs.CHANGES / f"{run.name}.yaml").absolute()
            out += ["--scenario", str(file), "--base", str(base), "--no-compile"]
        return out

    return argv


def _run(
    plan: Plan,
    record: study_runs.Record,
    todo: list[Planned],
    argv: Callable[[Planned], list[str]],
    machine: side_by_side.Machine,
) -> None:
    making = _Making(plan, record, len(todo), {run.name: run for run in todo})
    each = [side_by_side.Run(r.name, argv(r), study_runs.run_folder(plan.folder, r.name)) for r in todo]
    side_by_side.run_all(each, machine, began=making.began, ended=making.ended, brief=True)


def _time(seconds: float) -> str:
    """40 s, 8 min, 1 h 20 min."""
    if seconds < 90:
        return f"{seconds:.0f} s"
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 90 else f"{minutes // 60} h {minutes % 60} min"


# --------------------------------------------------------------------------- what they say
def _tell(plan: Plan, kept: dict) -> int:
    """Put the runs together, write what they say to the study's folder and print the main of it."""
    there = _finished(plan, kept)
    failed = [run for run in plan.runs if (kept["runs"].get(run.name) or {}).get("status") == "failed"]
    if any(run.draw for run in there):
        found = results(plan, there)
        print()
        for line in study_results.lines(found):
            print(line)
        print()
        print(f"the results as a page: {plan.folder / study_results.REPORT}")
    if failed:
        print(f"{len(failed)} of {len(plan.runs)} runs failed and are left out; the same command tries them again:")
        for run in failed[:5]:
            said = (kept["runs"][run.name].get("message") or "see its run.log").splitlines()[0]
            print(f"  {run.name}: {said}")
    return 1 if failed or len(there) < len(plan.runs) else 0


def results(plan: Plan, there: list[Planned]) -> dict[str, Found]:
    """The ranges of the base, of each scenario and of its changes beside the base, written to the study's folder."""
    each: dict[str, dict[int, pl.DataFrame]] = {}
    for run in there:
        path = study_runs.run_folder(plan.folder, run.name) / study_runs.NUMBERS
        each.setdefault(run.scenario, {})[run.draw] = pl.read_parquet(path)
    base = plan.changes[BASE]
    seen = [{i: base.seen(i, drawn) for i, drawn in draw.items()} for draw in plan.draws]

    def inputs(of: dict[int, pl.DataFrame]) -> dict[str, np.ndarray]:
        return {i: np.asarray([seen[k - 1][i] for k in sorted(of) if k]) for i in plan.study.inputs}

    found = {BASE: ranges(each.get(BASE, {}), inputs(each.get(BASE, {})))}
    for scenario in plan.study.scenarios:
        if scenario in each:
            found[scenario] = ranges(each[scenario], inputs(each[scenario]))
            both = changes(each[scenario], each.get(BASE, {}))
            found[beside(scenario)] = ranges(both, inputs(both))
    study_results.write(found, plan.folder)
    own = {i: base.own(i) for i in plan.study.inputs}
    about: study_results.About = {
        "name": plan.study.name,
        "description": plan.study.description,
        "project": plan.decl.name,
        "varies": {i: r.said for i, r in plan.study.inputs.items()},
        "own": {i: v if isinstance(v, str) else float(v) for i, v in own.items() if v is not None},
    }
    study_results.report(found, inputs(each.get(BASE, {})), about, plan.folder)
    _write_inputs(plan, seen, own)
    every = [
        df.select(pl.lit(scenario).alias("scenario"), pl.lit(draw).alias("draw"), pl.all())
        for scenario, of in each.items()
        for draw, df in of.items()
    ]
    pl.concat(every).write_parquet(plan.folder / study_runs.VALUES)
    return found


def _write_inputs(plan: Plan, seen: list[dict[str, Value]], own: dict[str, Value | None]) -> None:
    """inputs.csv: what every input is in each draw, and in draw 0, the project as it is: 1 where the input is how many
    times as large its numbers are."""
    as_it_is = {
        i: v if v is not None else 1.0 if r.percent else None
        for (i, r), v in zip(plan.study.inputs.items(), own.values())
    }
    rows = [{"draw": 0, **as_it_is}, *({"draw": k, **draw} for k, draw in enumerate(seen, 1))]
    pl.DataFrame(rows, infer_schema_length=None, strict=False).write_csv(plan.folder / study_runs.INPUTS)


def format_studies(project: str, flow: str | None) -> list[str]:
    """What `choicegraph study` prints without a name: the project's studies."""
    decl = ProjectDecl.load(project, flow=flow)
    names = studies.names(decl.chain)
    if not names:
        return [f"{project} has no studies: write studies/NAME.yaml, which says what numbers vary and by how much"]
    rows = []
    for name in names:
        study = studies.read(decl.chain, name)
        folder = runs.run_folder(decl.root, name)
        there = (
            study_runs.summary(folder)["status"].removeprefix("study, ") if study_runs.is_study(folder) else "not run"
        )
        inputs = f"{study.runs} draws of {', '.join(study.inputs)}"
        rows.append((name, inputs, there, study.description.strip()))
    width = [max(len(row[i]) for row in rows) for i in range(3)]
    return ["  ".join(c.ljust(w) for c, w in zip(row, [*width, 0])).rstrip() for row in rows]
