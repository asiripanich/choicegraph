"""`choicegraph.Calibration` and `choicegraph.calibrate`: what is around the passes of a calibration (core.calibration). Its files
are checked, its run has a folder, the last result waits until this one is done, and what it found can be read back."""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import Any

import polars as pl

from ..errors import SpecError
from ..machine import cores, interrupt
from ..machine.memory import memory
from .calibration import calibrate as passes_of, survey_targets
from .calibration.progress import GOES_ON, Progress
from .calibration.solve import reason_text
from .check.graph import describe
from .fit_checks import doubtful_values
from .project import Project
from .reporting.colour import mark, show
from .reporting.progress import FILE as EVENTS, working
from .reporting.text_format import signed, ticked
from .saved import runs
from .settings import calibration
from .settings.options import given as given_options
from .settings.project_settings import ProjectDecl
from .start_run import NotRun, RunRequest, Saved, refuse_unready
from .tables import targets


@dataclass(frozen=True)
class Ended:
    """How a calibration ended: the folder of its run, and what stopped it."""

    folder: Path
    seconds: float
    error: BaseException | None = None


def execute(
    root: str | Path, calibration_name: str, name: str | None, options: dict[str, Any], passes: int | None, resume: bool
) -> Ended:
    """Calibrate, and say how it goes. name: the run's, where it is not the calibration's. A mistake in what is asked is raised
    before anything is written. What stops a calibration on its way is said, and returned."""
    cal = calibration.read(ProjectDecl.load(root).chain, calibration_name)
    decl = ProjectDecl.load(root, flow=cal.flow)
    name = name or cal.name
    folder = runs.run_folder(decl.root, name)
    done = Progress.read(folder) if resume else None
    if resume and done is None:
        raise SpecError(f"calibrate {cal.name} --resume: {folder} holds no pass of a calibration to carry on from")
    if done is not None:
        options = {**done.asked["options"], **options}
    # everything the files say is checked first: a mistake in one leaves the earlier calibration's result as it is
    calibration.scenario(decl.root, cal.name).free()
    graph = describe(root, None, options, flow=cal.flow)
    problems: list = graph.problems
    if not problems:
        cal = survey_targets.worked_out(decl, cal)
        light = Project(decl, None, options, build=False)
        light.graph = graph
        at, problems = passes_of.problems(light, cal)
        if done is not None and at is not None:
            done.check(at, options, passes or cal.passes)
    if problems:
        raise NotRun("check found problems, so nothing was run:", problems)
    if done is None:  # one that carries on starts from a checkpoint
        refuse_unready(graph)
    saved = Saved(RunRequest(project=root, name=name, flow=cal.flow, options=options), decl)
    try:  # the run this one replaces is set aside; a run of the name that is still going is refused
        saved.begin()
    except BaseException:
        saved.end("failed")  # puts the run it was to replace back
        raise
    # the last result stays until this one is done: put back if this run is stopped or fails
    previous = passes_of.Previous.keep(decl.root, cal.name, saved)
    if previous.recovered:
        print(f"the scenario of calibration {cal.name}, left aside by a run that was killed, was put back first")
    assert saved.folder is not None
    own = saved.folder / passes_of.FOLDER
    shutil.rmtree(own, ignore_errors=True)  # an earlier calibration's, now replaced
    work = own / "work"
    if done is not None:  # what it did stays there also when this run is stopped before its first pass ends
        done.write(own)
    began, t = runs.now(), time.perf_counter()
    try:
        with working(None, events=saved.folder / EVENTS):  # its passes' steps, for programs that follow the run
            result = passes_of.run(
                decl, cal, work, passes=passes, run_id=name, into=saved.folder, keep=own, done=done, **options
            )
        project = result.project
        project.name = saved.name
        shutil.rmtree(saved.folder / runs.CONFIG, ignore_errors=True)  # save writes the calibrated project's own
        project._save_over(saved.folder)
        out = passes_of.write(result, saved.folder)
        if not project.plan.loops:  # a loop's road times are files of the pass that made them: kept with it
            shutil.rmtree(work, ignore_errors=True)
        best = result.passes[result.kept - 1]
        inside, rows = best.inside, best.rows  # of those not left out
        took = mark("good", f"done in {time.perf_counter() - t:.1f} s")
        met = mark("good" if inside == rows else "care", f"{inside} of {rows}")
        show(f"{took} after {len(result.passes)} passes: {met} target rows inside ({reason_text(result.reason)})")
        for shift, value in zip(result.plan.shifts, result.x):
            at_limit = value <= shift.lo + 1e-9 or value >= shift.hi - 1e-9
            show(
                f"  {shift.name}: {signed(f'{value:+.4f}', value)}{mark('care', ' (at its limit)' if at_limit else '')}"
            )
        page = mark("next", str(out / "report.html"))
        show(f"saved the calibrated run to {saved.folder}; what the calibration did is in {page}")
        drawn = targets.lines_of(saved.folder)
        if drawn:
            show("as the saved run drew them (a drawn value differs from its expected one by drawing noise):")
        for text in drawn:
            show(f"  targets: {text}")
        if result.scenario is not None:
            where = result.scenario.relative_to(decl.root).as_posix()
            show(
                ticked(
                    f"the shifts are the scenario {cal.name} ({where}): `choicegraph run --scenario {cal.name}` runs "
                    f"them, `choicegraph calibrate {cal.name} --accept` makes them the project's own"
                )
            )
        else:
            print("no coefficient moved, so no scenario was written")
        saved.end("finished", peak=memory().peak)
        previous.drop()
    except BaseException as exc:
        with interrupt.held():  # pressed twice, or asked again by the app: the last result would be left half put back
            try:
                saved.over(exc)
            finally:
                saved.close()
                kept = previous.kept
                previous.restore()
                if kept:
                    print(f"the last result of calibration {cal.name} is put back as it was", flush=True)
                _say_resume(folder, cal, name, began, passes)
        return Ended(folder, time.perf_counter() - t, exc)
    finally:
        saved.close()
    _sense(Project(decl, None, options, build=False), out)
    return Ended(folder, time.perf_counter() - t)


def _sense(project: Project, out: Path) -> None:
    """Say what to doubt in what was found, and keep it beside the rest."""
    found = doubtful_values.after_calibration(project, out)
    doubtful_values.write(out, found)
    for line in doubtful_values.lines(found):
        show(mark("care", line) if found else line)


def _say_resume(folder: Path, cal: calibration.Calibration, run: str, began: str, asked: int | None) -> None:
    """After a calibration that began then has stopped: how to carry on, when a pass of it was done."""
    try:
        done = Progress.read(folder)
    except SpecError:
        return
    if done is not None and done.reason in GOES_ON and done.when >= began:
        how = f"choicegraph calibrate {cal.name} --resume" + (f" --name {run}" if run != cal.name else "")
        if asked and done.passes >= cal.passes:  # without it, no pass would follow
            how += f" --passes {asked}"
        passes = "1 pass is" if done.passes == 1 else f"{done.passes} passes are"
        show(f"its {passes} kept: {mark('next', how)} carries on from there")


def accept(root: str | Path, calibration_name: str, name: str | None = None) -> list[str]:
    """Make what the run `name` of a calibration found the project's own. Returns what was done, a line each."""
    cal = calibration.read(ProjectDecl.load(root).chain, calibration_name)
    decl = ProjectDecl.load(root, flow=cal.flow)
    return passes_of.accept(decl, cal, runs.run_folder(decl.root, name or cal.name))


# ------------------------------------------------------------------------------------- from Python
@dataclass(frozen=True)
class CalibrationResult:
    """What a calibration found, read from the folder of its run. The tables are those that `choicegraph calibrate` writes to
    `runs/NAME/calibration/`."""

    folder: Path
    """The saved run, with the new coefficients."""
    seconds: float | None = None
    """How long it took; None for one that was loaded."""
    _about: dict = field(default_factory=dict, repr=False)

    @property
    def name(self) -> str:
        """The calibration, of `calibrations/`."""
        return self._about["name"]

    @property
    def reason(self) -> str:
        """Why it stopped: every target is met, or why not."""
        return self._about["reason"]

    @property
    def met(self) -> bool:
        """Whether every row that it aimed at is inside its tolerance."""
        return bool(self.targets.filter(pl.col("objective"))["inside"].all())

    @property
    def scenario(self) -> str | None:
        """The scenario that holds the new coefficients; None when none moved."""
        return self.name if self._about["scenario"] else None

    @cached_property
    def targets(self) -> pl.DataFrame:
        """Each row of each target: `target`, `tolerance`, `before`, `after`, and whether it is `inside`. `objective` is False
        for a row that is only reported."""
        return self._table("targets")

    @cached_property
    def shifts(self) -> pl.DataFrame:
        """How far each shift moved, and whether it stands `at_limit`."""
        return self._table("shifts")

    @cached_property
    def coefficients(self) -> pl.DataFrame:
        """Each coefficient that moved, `before` and `after`."""
        return self._table("cells")

    @cached_property
    def warnings(self) -> pl.DataFrame:
        """What to doubt before it is kept, a line each: the `rule`, the `coefficients` and what it `says`. They stop nothing."""
        return doubtful_values.read(self.folder / passes_of.FOLDER)

    @cached_property
    def passes(self) -> pl.DataFrame:
        """How near each pass came to the targets."""
        return self._table("passes")

    def load(self) -> Project:
        """The saved run, opened, as `choicegraph.load(folder)` opens it."""
        return Project.load(self.folder)

    def accept(self) -> list[str]:
        """Make the new coefficients the project's own and take the scenario away, as `choicegraph calibrate NAME --accept`
        does. It changes the project's files. Returns what was done, a line each."""
        return accept(runs.project_of(self.folder), self.name, self.folder.name)

    def _table(self, name: str) -> pl.DataFrame:
        text = dict.fromkeys(("row", "name", "index", "alt", "loss", "note"), pl.String)
        return pl.read_csv(
            self.folder / passes_of.FOLDER / f"{name}.csv", schema_overrides=text, infer_schema_length=None
        )


def load_calibration(folder: str | Path) -> CalibrationResult:
    """Open what a finished calibration found, from the folder of its run: `load_calibration("demo/runs/modes")`."""
    folder = Path(folder).absolute()
    about = folder / passes_of.FOLDER / passes_of.ABOUT
    if not about.is_file():
        raise SpecError(f"{folder} holds no finished calibration")
    return CalibrationResult(folder, None, json.loads(about.read_text(encoding="utf-8")))


def calibrate(
    project: str | Path,
    calibration: str,
    *,
    name: str | None = None,
    passes: int | None = None,
    resume: bool = False,
    sample: int | str | Path | list[int] | None = None,
    inputs_dir: str | Path | None = None,
    skims_dir: str | Path | None = None,
    options: dict[str, Any] | None = None,
) -> CalibrationResult:
    """Move coefficients until the summaries of a run meet their targets, as `choicegraph calibrate` does.
    `calibrate("demo", "modes")` reads `calibrations/modes/calibration.yaml`. The other arguments are the command's flags.

    Returns a CalibrationResult, also when some targets are not met: `met` says so. The new coefficients wait in a scenario,
    and the project stays as it is until `accept()`. Raises what stopped it, or NotRun when it was refused before it started."""
    root = Path(project).absolute()
    if said := cores.apply(ProjectDecl.load(root).cores, None)[1]:
        print(said, flush=True)
    asked = given_options(options, sample, inputs_dir, skims_dir)
    done = execute(root, calibration, name, asked, passes, resume)
    if done.error is not None:
        raise done.error
    return replace(load_calibration(done.folder), seconds=done.seconds)
