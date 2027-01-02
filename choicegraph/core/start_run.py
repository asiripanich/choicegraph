"""How a run starts, whoever asks for it: `execute` takes a RunRequest, decides between one piece and blocks, and does
everything around the steps (the run's folder, run.json, run.log, the kernels, the warm start, what is said at the end).
`choicegraph run` makes the request from its flags, and `choicegraph.run` from its arguments."""

from __future__ import annotations

import contextlib
import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, fields, replace
from functools import partial
from pathlib import Path
from typing import Any

from ..errors import BlocksError, DataError, SpecError
from ..kernels import when_to_use
from ..machine import cores as _cores, interrupt
from ..machine.files import discard, scratch
from ..machine.memory import memory, parse_memory
from ..machine.shared_log import Log
from ..machine.system_limits import most_processes
from .calibration.calibrate import killed_trial
from .check.graph import SystemGraph, describe
from .packages.run_order import LoopEntry
from .parallel import blocks, budget
from .parallel.block_plan import Plan, make_plan
from .project import Project
from .reporting import failure, run_log
from .reporting.colour import mark, show
from .reporting.progress import FILE as EVENTS, parse_heartbeat, rows_to, working
from .reporting.run_status import Board
from .reporting.screen import wanted
from .reporting.text_format import note, said
from .result_tables.results_only_runs import left_to_combine, to_keep
from .reused_steps import Taken, take
from .saved import checkpoints, odd_results, resume, run_state, runs, seeds, warm_start
from .settings import calibration, coefficient_rows, extends, fitted_values, local, scenarios, segments
from .settings.options import STATE_OPTION, given as given_options
from .settings.project_settings import ProjectDecl
from .settings.save import AUTO, Checkpoint, Passes, parse_checkpoints
from .settings.scenarios import children
from .status import checkpoint_before_stale, format_text, status
from .steps.steps import ModelStep
from .tables.targets import lines_of
from .world.run_folder_layout import WORKING, Layout


def package_list(text: str | None) -> list[str] | None:
    return [p.strip() for p in text.split(",") if p.strip()] if text else None


# 007 and 2020_10, which Python reads as 7 and 202010: a zero in front, or a _ that does not part thousands (50_000)
_NAME = re.compile(r"[+-]?(0[\d_]|\d{4,}_|.*_(?!\d{3}(?!\d)))")


def option_value(text: str) -> int | float | bool | str:
    """What name=value on the command line gives: a number, true or false, else the text as it is typed. A name that
    only looks like a number is text, as it may be part of a file's name."""
    for cast in () if _NAME.match(text) else (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    return {"true": True, "false": False}.get(text.lower(), text)


def option_pairs(items: list[str] | None, flag: str) -> dict:
    out = {}
    for item in items or []:
        k, sep, v = item.partition("=")
        if not sep or not k:
            raise SpecError(f"{flag} {item!r}: write it as name=value")
        out[k] = option_value(v)
    return out


def has_loop(decl) -> bool:
    """Whether the flow the project runs has a loop of demand and supply."""
    return any(isinstance(entry, LoopEntry) for entry in decl.run or ())


def starts_warm(decl: ProjectDecl) -> bool:
    """Whether a run can start from what another one ended on (core.saved.warm_start): the road times of a loop, or shadow prices."""
    steps = (step for name in decl.packages for step in decl.load_package(name).steps)
    return has_loop(decl) or any(
        isinstance(step, ModelStep) and getattr(step.load(), "shadow_pricing", None) is not None for step in steps
    )


class NotRun(SpecError):
    """A run that was refused before anything ran. `problems`: what check, or the plan for blocks, found."""

    def __init__(self, text: str, problems: Sequence[str] = ()):
        super().__init__("\n  - ".join([text, *problems]))
        self.problems = list(problems)


def refuse_unready(graph: SystemGraph, until: int | None = None) -> None:
    """Refuse a run that would stop for a file or a Python package that is not there, before anything is made ready for it.
    until: the place in the run order of the step it stops at, after which a step may lack what it needs."""
    steps = graph.plan.steps if until is None else graph.plan.steps[: until + 1]
    gone = [t for t in graph.to_get if t.steps is None or not set(steps).isdisjoint(t.steps)]
    if gone:
        raise NotRun("something the run needs is not on this machine, so nothing was run:", [str(t) for t in gone])


@dataclass(frozen=True)
class RunRequest:
    """What a run is asked to do: the flags of `choicegraph run`, or the arguments of `choicegraph.run`. What is left
    out is decided by project.yaml and the machine (`execute`)."""

    project: str | Path | None = None  # None: resume_from knows it
    packages: list[str] | None = None
    options: dict[str, Any] = field(default_factory=dict)
    flow: str | None = None
    scenario: str | Path | None = None  # a name, or the path of a scenario file (.yaml)
    seed: int | None = None  # instead of project.yaml's
    mode: str | None = None  # micro
    name: str | None = None
    out: str | Path | None = None  # exactly this folder, instead of PROJECT/runs/NAME
    save: bool = True
    until: str | None = None
    resume_from: str | Path | None = None
    resume_after: str | None = None
    checkpoint: str | None = None
    checkpoint_keep: str | None = None
    blocks: int | None = None
    workers: int | str | None = None
    memory: float | str | None = None
    heartbeat: float | str | None = None
    cold: bool = False
    base: str | Path | None = None  # the run a scenario starts from, by name or folder, instead of runs/base
    steps_from: str | Path | None = (
        None  # the folder of the run that it takes steps from, where that is another (core.reused_steps)
    )
    compile: bool = True
    quiet: bool = False
    verbose: bool = False
    # what check found the run cannot work out of the summaries of the projects it extends (core.check.graph)
    dropped: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def from_args(cls, args) -> RunRequest:
        """The command line of `choicegraph run`."""
        same = {f.name for f in fields(cls)} - {"packages", "options", "save", "compile", "dropped"}
        return cls(
            packages=package_list(args.packages),
            options=option_pairs(args.option, "--option"),
            save=not args.no_save,
            compile=not args.no_compile,
            **{name: getattr(args, name) for name in same},
        )

    def decl(self) -> ProjectDecl:
        assert self.project is not None
        decl = ProjectDecl.load(self.project, flow=self.flow, scenario=self.scenario, seed=self.seed)
        return replace(decl, dropped=self.dropped) if self.dropped else decl

    def given(self, *names: str) -> list[str]:
        """Which of these the request sets, as flags; --checkpoint none, against project.yaml's, asks for nothing."""
        flags = {"resume_from": "--from", "options": "--option"}
        asked = {n: getattr(self, n) for n in names if (n, getattr(self, n)) != ("checkpoint", "none")}
        # by identity: a seed of 0 is given, and 0 == False
        given = [n for n, value in asked.items() if value is not None and value is not False and value != {}]
        return [flags.get(n, f"--{n.replace('_', '-')}") for n in given]

    def check(self) -> None:
        """Refuse what cannot go together, before anything is read."""
        if bool(self.project) == bool(self.resume_from):
            raise NotRun("give the project to run, or --from a checkpoint (which knows its project), not both")
        if self.resume_from:
            given = self.given("packages", "options", "mode", "until", "flow", "scenario", "base", "seed")
            if given:
                raise NotRun(
                    f"{', '.join(given)} cannot go with --from: "
                    "the checkpoint holds the packages, flow, scenario, base run, options, mode and seed it ran with"
                )
            if not (self.name or self.out or not self.save):
                raise NotRun(
                    f"--from starts a new run and leaves {self.resume_from} as it is, so name it: "
                    f"choicegraph run --from {self.resume_from} --name NAME (or --out FOLDER, or --no-save)"
                )
        if self.base is not None and not self.scenario:
            raise NotRun("--base gives the run that a scenario starts from, so it goes with --scenario")
        if self.steps_from is not None and self.base is None:
            raise NotRun(
                "--steps-from goes with --base, the run whose shadow prices and road times the scenario starts from"
            )
        if self.base is not None and self.cold:
            raise NotRun("--base gives the run to start from and --cold starts from none, so give one of them")
        if not self.save:
            given = self.given("out", "name", "until", "checkpoint", "checkpoint_keep")
            if given:
                raise NotRun(f"--no-save keeps nothing, so it cannot go with {', '.join(given)}")
        if self.resume_after and not self.resume_from:
            raise NotRun("--resume-after chooses a checkpoint of the run --from names")
        if self.until and (self.checkpoint or self.checkpoint_keep):
            raise NotRun("--until saves one checkpoint; --checkpoint saves them as a whole run goes")


@dataclass(frozen=True)
class RunResult:
    """How a run ended, and where it is saved."""

    status: str  # finished; the command also has checkpoint (it stopped before --until), failed and nothing to rerun
    folder: Path | None = None  # None: not saved
    seconds: float = 0.0
    peak_gb: float | None = None  # the largest memory of its own a process of the run held
    error: BaseException | None = None  # what stopped a run that failed

    def load(self) -> Project:
        """The saved run, opened, as `choicegraph.load(folder)` opens it."""
        if self.folder is None:
            raise SpecError("the run was not saved, so there is nothing to load")
        return Project.load(self.folder)


def execute(request: RunRequest) -> RunResult:
    """Run a project: the one way a run starts, from the command line or from Python. In one piece or in blocks, as
    the request or the memory budget says; saved to its folder with run.json and run.log; what happens is printed.

    Raises NotRun when the run is refused before it starts. An error in the run is said, kept in run.json and
    returned in the result."""
    request.check()
    run_log.forget()
    memory, workers = _asked(request)
    if request.base is not None:
        request = replace(request, base=base_folder(request.base, request.project))
    checkpoint, carry_out, taken = None, _carry_out, None
    if source := request.resume_from:
        found = _checkpoint(request)
        if found is None:
            return RunResult("nothing to rerun")
        request, checkpoint, graph = found
        carry_out = partial(_carry_out, protect=(Path(source),), carried_on=checkpoints.origin(checkpoint))
    else:
        request, graph = _check(request)
        _check_mode(request, graph)
        _check_segments(request)
    _check_steps(request, graph)
    if request.scenario and not source:
        taken = _taken(request, graph)
    if taken is not None:
        checkpoint = taken.checkpoint
        carry_out = partial(_carry_out, protect=(checkpoint,), carried_on=checkpoints.origin(checkpoint))
    split = _split(request, memory, workers, graph, checkpoint)
    if split is not None:
        _say_own_numbers(split)
        done = carry_out(request, partial(_in_blocks, split=split, checkpoint=checkpoint, taken=taken))
        if not (split.chosen and isinstance(done.error, BlocksError)):
            return done
        run_log.forget()
        show(note("the run was in blocks to use the cores, and this project cannot be: it starts again in one piece"))
    if checkpoint is not None:
        return carry_out(request, partial(_resumed, checkpoint=checkpoint, taken=taken))
    return carry_out(request, partial(_in_one_piece, graph=graph))


def _taken(request: RunRequest, graph: SystemGraph) -> Taken | None:
    """What the run of a scenario takes from the run that it starts from (core.reused_steps), and the line that says so or why it
    runs every step."""
    decl = request.decl()
    into = Saved.folder_of(request, decl)
    found, why = None, ""
    if request.cold:
        why = "--cold asks for it"
    elif request.until or (request.checkpoint and _checkpoints(request, decl).on):
        why = "--until stops it on the way" if request.until else "it saves the checkpoints that --checkpoint asks for"
    else:
        beside = Path(request.steps_from) if request.steps_from else None
        mode = request.mode or "micro"
        found, why = take(decl, graph, request.packages, request.options, mode, request.base, into, beside)
    run_log.say(found.line() if found is not None else mark("quiet", f"{runs.EVERY_STEP}{why}"))
    return found


def base_folder(base: str | Path, project: str | Path | None) -> Path:
    """The folder of the run that --base gives, by its name or its folder: one run, or one for each of several seeds."""
    try:
        folder = runs.resolve_run(base, project)
        if not seeds.is_seeds(folder):
            runs.read(folder)
    except SpecError as exc:
        raise NotRun(f"--base {base}: {exc}") from None
    return folder.absolute()


def _check(request: RunRequest) -> tuple[RunRequest, SystemGraph]:
    """The project checked before it runs, and the request with what check left out of the parents' summaries,
    which is said (it is in the run's log too)."""
    assert request.project is not None
    options = None if request.resume_from else request.options  # a checkpoint's were checked when it ran
    graph = describe(request.project, request.packages, options, flow=request.flow, scenario=request.scenario)
    aside = [] if _leaves_tables(request) else [p for p in graph.problems if Path(p.file or "").name == segments.FILE]
    if len(aside) < len(graph.problems):  # what is missing is said too: a problem may come of it
        raise NotRun("check found problems, so nothing was run:", [*graph.problems, *map(str, graph.to_get)])
    if not request.resume_from:  # a checkpoint holds the tables, and was made with the files there
        refuse_unready(graph, _last_step(request, graph))
    for problem in aside:
        run_log.say(note(f"{problem}; the run goes on, as it does not read that file"))
    for line in graph.said_by_run:
        run_log.say(note(line))
    decl = request.decl() if request.scenario and not request.resume_from else None
    for layer in decl.scenario.layers if decl is not None and decl.scenario is not None else ():
        if not fitted_values.written_by(layer.file, calibration.MARK):
            continue
        # a calibration's scenario that a killed pass left as its trial
        assert decl is not None
        name = layer.name
        said = killed_trial(decl.root, name, runs.run_folder(decl.root, calibration.run_of(layer.file) or name))
        if said:
            raise NotRun(f"--scenario {request.scenario}: {said}")
    for package, names in graph.dropped.items():
        for name, why in names.items():
            run_log.say(
                mark("quiet", f"summaries: {package}.{name}, from the project this one extends, is left out: it {why}")
            )
    return replace(request, dropped=graph.dropped), graph


def _last_step(request: RunRequest, graph: SystemGraph) -> int | None:
    """The place in the run order of the step that --until names."""
    if not request.until:
        return None
    project = Project(request.decl(), request.packages, request.options, build=False, graph=graph)
    try:
        return graph.plan.position(*project._in_run(request.until, "--until"))
    except SpecError as exc:
        raise NotRun(str(exc)) from None


def _leaves_tables(request: RunRequest) -> bool:
    """Whether the run works out its tables as it ends, for everyone and each segment (core.result_tables.results_only_runs)."""
    return request.save and not request.decl().save.keeps_state(request.options.get(STATE_OPTION))


def _check_segments(request: RunRequest) -> None:
    """The segments of a run that leaves its tables are right, also when it runs some of the packages, which check does not
    check the segments of."""
    if not _leaves_tables(request):
        return
    try:
        decl = request.decl()
        to_keep(decl, decl.declarations(request.packages), request.options)
    except SpecError as exc:
        raise NotRun(str(exc)) from None


def _check_mode(request: RunRequest, graph: SystemGraph) -> None:
    """--mode fractional: the steps that a run gets to all do without one choice for each chooser."""
    if request.mode != "fractional":
        return
    project = Project(request.decl(), request.packages, request.options, build=False, graph=graph)
    stop = len(project.plan)
    if request.until:
        try:
            stop = project.plan.position(*project._in_run(request.until, "--until")) or 0
        except SpecError as exc:
            raise NotRun(str(exc)) from None
    if wrong := project._not_fractional(request.mode, project.plan, 0, stop):
        raise NotRun("--mode fractional does not fit these steps, so nothing was run:", wrong)


def _check_steps(request: RunRequest, graph: SystemGraph) -> None:
    """The steps that --until and --checkpoint (or save: checkpoints:) name are in the run. Said before it starts, so
    a misspelt name neither replaces a finished run nor leaves out a checkpoint."""
    decl = request.decl()
    named = [("--until", request.until)] if request.until else []
    try:
        every = _checkpoints(request, decl)
        if request.checkpoint and every.on and not decl.save.keeps_state(request.options.get(STATE_OPTION)):
            raise SpecError("--checkpoint needs the tables and the choices, so not save: {state: false}")
        named += [("--checkpoint", name) for name in every.names]
        if named:
            project = Project(decl, request.packages, request.options, build=False, graph=graph)
            for flag, name in named:
                project._in_run(name, flag)
    except SpecError as exc:
        raise NotRun(str(exc)) from None


def _checkpoints(request: RunRequest, decl: ProjectDecl) -> Checkpoint:
    """The checkpoints asked for: --checkpoint and --checkpoint-keep, else save: in project.yaml."""
    every = parse_checkpoints(request.checkpoint, "--checkpoint") if request.checkpoint else decl.save.checkpoints
    if every.steps == AUTO:
        every = replace(every, steps="stages" if _others_start_from(request, decl) else "none")
    return replace(every, keep=request.checkpoint_keep) if request.checkpoint_keep else every


def _others_start_from(request: RunRequest, decl: ProjectDecl) -> bool:
    """Whether scenarios take steps from this run when nobody says another (core.saved.warm_start.bases): the project's own run under
    its own name, or that of a scenario that another one starts from."""
    if not request.save or request.until or not decl.save.keeps_state(request.options.get(STATE_OPTION)):
        return False
    folder = Path(request.out) if request.out else runs.run_folder(decl.root, request.name or runs.default_name(decl))
    folder = seeds.set_of(folder) or folder
    if folder.resolve() != runs.run_folder(decl.root, runs.default_name(decl)).resolve():
        return False
    name = None if decl.scenario is None else decl.scenario.name
    return name is None or any(children(layer.folder / scenarios.FOLDER, name) for layer in decl.chain)


@dataclass
class _Done:
    """What the body of a run hands back to _carry_out."""

    status: str
    peak_gb: float | None
    block: dict | None = None  # the busiest block of a run in blocks: gb, households, platform, packages


def _carry_out(
    request: RunRequest,
    body: Callable[[RunRequest, ProjectDecl, Saved, Callable[[], None]], _Done],
    protect: tuple[Path, ...] = (),
    carried_on: dict | None = None,
) -> RunResult:
    """The part every run shares: its folder and run.json from start to end, its log, the kernels compiled ahead, and
    what is said and kept when it stops. `body` does the running. carried_on: what run.json says of the run that it goes on from."""
    decl = request.decl()
    saved = Saved(request, decl, protect, carried_on)
    try:
        saved.begin()
    except SpecError as exc:
        raise NotRun(str(exc)) from None
    except OSError as exc:  # a full disk, a folder that cannot be written
        raise NotRun(f"the run cannot be written to {saved.folder}, so nothing was run: {exc}") from None
    background = compile_ahead(request) if request.compile else None

    def kernels_ready() -> None:
        nonlocal background
        if background is not None:
            compiled, background = background.wait(), None
            if compiled:
                show(mark("quiet", f"kernels: {compiled}"))

    try:
        done = body(request, decl, saved, kernels_ready)
        saved.end(done.status, peak=None if done.peak_gb is None else done.peak_gb * 1e9, block=done.block)
        if done.status == "finished" and saved.folder is not None:
            _say_findings(saved.folder)
        return RunResult(done.status, saved.folder, saved.seconds(), done.peak_gb)
    except BaseException as exc:  # whatever stopped the run is said, and kept in run.json and run.log
        saved.over(exc)
        return RunResult("failed", saved.folder, saved.seconds(), error=exc)
    finally:
        if background is not None:  # the run stopped before it needed them: leave them whole in the cache
            background.wait()
        saved.close()


# ----------------------------------------------------------------------------------------- in one piece
def _in_one_piece(request: RunRequest, decl: ProjectDecl, saved: Saved, kernels_ready, *, graph: SystemGraph) -> _Done:
    """Every household in this process. Choices and reasons go to disk as each step logs them, so memory holds one
    step; when the run doesn't keep them, they go to a folder that is deleted when it ends."""
    mode = request.mode or "micro"
    with scratch("choicegraph-run-") as folder:
        project = Project(
            decl,
            request.packages,
            request.options,
            run_id=request.name or runs.default_name(decl),
            run_dir=saved.folder if saved.folder is not None else folder / "run",  # skim versions and matrices
            graph=graph,  # the one check made: the run's cache keeps the columns it says later steps read
        )
        if saved.folder is not None and project._save_state:
            saving = Layout(saved.folder, flat=bool(request.until))  # --until saves a checkpoint
            project.log._stream_to(saving.log, None if saving.flat else saving.record)
        else:
            project.log._stream_to(folder / "log")
        kernels_ready()
        show(f"{mark('strong', f'running {decl.name}')} ({mode})")
        flows = f"flow {decl.flow} of {', '.join(decl.flows)}: " if len(decl.flows) > 1 else ""
        show(f"{mark('quiet', 'run order:')} {flows}{project.plan.order(project.declarations)}")
        project.warm = warm_start.find(project, mode, cold=request.cold, base=request.base, into=saved.folder)
        _say_start(project.warm)
        if request.until:
            return _walk(request, project, saved, partial(project.run_until, request.until, mode=mode))
        return _walk(request, project, saved, partial(project.simulate, mode=mode))


def _resumed(
    request: RunRequest, decl: ProjectDecl, saved: Saved, kernels_ready, *, checkpoint: Path, taken: Taken | None
) -> _Done:
    """The rest of a run, from a checkpoint of it, or of the run that this one takes steps from."""
    kernels_ready()
    under = None if taken is None else taken.under
    project = Project._resume(checkpoint, saved.folder, cold=request.cold, under=under)
    project._carried_on = saved.carried_on
    try:
        show(_header(project.decl.name, project._mode, None if taken else checkpoint))
        _say_start(project.warm)
        return _walk(request, project, saved, project.finish)
    finally:
        if saved.folder is None:  # it made a temporary folder: gone when this ends
            discard(project.run_dir)


def _walk(request: RunRequest, project: Project, saved: Saved, go: Callable[[], object]) -> _Done:
    """Run a project that is ready, in this process, say how it went and save it."""
    project.name = saved.name
    if saved.folder is not None:
        project._take(saved.folder)
    every = _checkpoints(request, project.decl)
    if every.on and not request.until:
        if saved.folder is not None:
            project.checkpoint_to(Layout(saved.folder).checkpoints, every.steps, every.keep)
        else:
            show(note("project.yaml asks for checkpoints, which a run with --no-save does not make"))
    if saved.folder is None and project._keep_passes.on:
        show(note("save: passes asks for the passes of the loop, which a run with --no-save does not keep"))
        project._keep_passes = Passes()
    board = saved.board()
    with (
        contextlib.nullcontext() if request.quiet or board.live else rows_to(run_log.terminal(), coloured=True),
        contextlib.nullcontext() if saved.log is None else rows_to(saved.log),  # -q too
        board if board.live else contextlib.nullcontext(),
        working(
            None,
            board.tell_alone,
            loop_pass=board.loop_pass,
            events=None if saved.folder is None else saved.folder / EVENTS,
        ),
    ):
        go()
    peak = memory().peak
    held = "" if peak is None else f", {peak / 1e9:.2f} GB peak"
    show(f"{mark('good', f'done in {saved.seconds():.1f} s')}: {project.log.count():,} choice rows{held}")
    if project._skip.skipped:
        _say_skipped(project._skip.summary(), saved)
    if not request.quiet:
        show(f"{mark('quiet', 'slowest:')} {project.progress.slowest()}")
    if saved.folder is not None:
        project.save(saved.folder)
        if request.until:
            show(f"stopped before {mark('strong', str(request.until))}; checkpoint saved to {saved.folder}")
            _say_how_to_go_on(project, saved.folder)
        else:
            if not project._save_state:
                run_state.drop(saved.folder)  # nobody calls a model of this project any more
            kept = ["the world and the choice log"] if project._save_state else []
            written = len(list(Layout(saved.folder).tables()))
            kept += [f"{written} tables"] if written else []
            show(f"saved {' and '.join(kept) or 'the summaries'}, with steps.csv, to {mark('next', str(saved.folder))}")
            _say_targets(saved.folder)
    return _Done("checkpoint" if request.until else "finished", None if peak is None else peak / 1e9)


def _say_how_to_go_on(project: Project, folder: Path) -> None:
    """After --until: the command that runs the rest, or why there is none."""
    at, looped = project._upto or (0, False)
    if not looped:
        show(f"carry on with: {mark('next', f'choicegraph run --from {folder} --name NAME')}")
        return
    loop = project.plan.loop_of(at)
    assert loop is not None
    before = f", such as --until {project._label_at(loop.first - 1)}" if loop.first else ""
    show(
        f"it stands in the last pass of loop {loop.name}, to load and call its models; no run can carry on from there, "
        f"only from a checkpoint before the loop{before}"
    )


def _say_targets(folder: Path) -> None:
    """How the run's summaries stand against their targets, a line each (core.tables.targets)."""
    for text in lines_of(folder):
        show(f"{mark('quiet', 'targets:')} {text}")


def _say_findings(folder: Path) -> None:
    """What looks wrong in the run, a warning each (core.saved.odd_results). The households left out are said already."""
    for found in odd_results.findings(folder):
        if found.code != odd_results.LEFT_OUT:
            show(note(found.text, "warning"))


def _say_skipped(n: dict, saved: Saved) -> None:
    where = f": {Layout(saved.folder).skipped}" if saved.folder else " (--no-save keeps no list of them)"
    skipped = f"skipped {n['households']:,} households ({n['share']:.4%}) with no available alternative{where}"
    show(f"{mark('care', 'warning:')} {skipped}")


def _checkpoint(request: RunRequest) -> tuple[RunRequest, Path, SystemGraph] | None:
    """The checkpoint to carry on from, and the request with what its run ran: the project, its flow, scenario, packages and
    options. None when it is to start at the first stale step and nothing is stale (it says so)."""
    source = Path(request.resume_from or "")
    try:
        if request.save:
            target = Path(request.out) if request.out else runs.run_folder(runs.project_of(source), request.name)
            if target.resolve() == source.resolve():
                raise SpecError(
                    f"--from {source} would write the new run over {source}, which is left as it is: "
                    f"give it another name, as in: choicegraph run --from {source} --name {target.name}2"
                )
        found = None
        if not request.resume_after and Layout(source).checkpoints.exists():  # a run's folder, not one checkpoint
            found = _before_stale(source)
            if found is None:
                return None
        found = found or checkpoints.find(source, request.resume_after)
        ran = runs.read(found)
        project = runs.project_of(found)
    except (ValueError, SpecError) as exc:
        raise NotRun(str(exc)) from None
    saved = ran.get("state") or {}  # as Project._open has them
    request = replace(
        request,
        project=project,
        flow=ran.get("flow"),
        scenario=runs.scenario_of(found, ran, project),
        seed=ran.get("seed"),
        packages=saved.get("packages", ran["packages"]),
        options={**ran["options"], **saved.get("given", {})},
        mode=saved.get("mode"),
    )
    request, graph = _check(request)
    return request, found, graph


def _before_stale(run: Path) -> Path | None:
    """The checkpoint to carry on from after an edit: the latest before the first stale step. None when nothing is
    stale. Says which steps are."""
    st = status(run)
    show(format_text(st))
    if not st.stale:
        show(mark("care", "nothing found to rerun") if st.unseen else mark("good", "nothing to rerun"))
        return None
    found = checkpoint_before_stale(run, st)
    first = st.stale[0]
    if found is None:
        raise SpecError(
            f"no checkpoint of {run} is before {first.step}, the first stale step. Run the project again "
            f"from its start, with --checkpoint all (or save: {{checkpoints: all}} in project.yaml) so a later edit has one to start from"
        )
    show(f"carrying on from {mark('strong', found.name)}, the latest checkpoint before {first.step}")
    return found


# ----------------------------------------------------------------------------------------- in blocks
@dataclass
class _Split:
    """A run in blocks, decided: the plan, how many blocks, and how many run at once."""

    plan: Plan
    blocks: int
    at_once: int
    picked: budget.Pick | None  # the memory estimate
    chosen: bool = False  # by the run itself, where one piece would fit too


def _asked(request: RunRequest) -> tuple[float | None, int | str | None]:
    """The memory (GB) and the workers the request asks for, None where it does not; refused beside what only a run
    in one piece does."""
    try:
        memory = parse_memory(request.memory, "--memory")
        workers = parse_workers(request.workers)
    except SpecError as exc:
        raise NotRun(str(exc)) from None
    if _cores.capped() and isinstance(workers, int) and workers > _cores.available():
        cores = _cores.available()
        show(
            note(
                f"--workers {workers}: the run has {cores} core{'s' if cores > 1 else ''} (--cores), so {cores} at once"
            )
        )
        workers = cores
    if isinstance(workers, int) and workers > most_processes():
        most = most_processes()
        show(
            note(
                f"--workers {workers}: Python before 3.13 can wait for no more than {most} processes on Windows, so "
                f"{most} at once"
            )
        )
        workers = most
    asked = {"--workers": None if workers == 1 else workers, "--blocks": request.blocks, "--memory": memory}
    flags = [flag for flag, value in asked.items() if value is not None]
    if flags and request.until:
        raise NotRun(f"--until cannot go with {', '.join(flags)}: a run in blocks goes to its end")
    return memory, workers


def _split(
    request: RunRequest,
    memory: float | None,
    workers: int | str | None,
    graph: SystemGraph,
    checkpoint: Path | None = None,
) -> _Split | None:
    """Whether the run goes in blocks, by its cores and the memory it may use (core.parallel.budget): None to run in one
    piece. `--workers N` runs N blocks at once, in blocks even when that is no faster, and `--workers 1` one at a time;
    `--blocks` overrides the number of blocks. checkpoint: the one that it carries on from."""
    if request.blocks is not None and request.blocks < 1:
        raise NotRun("--blocks is at least 1")
    try:
        decl = request.decl()
        households = budget.count_households(decl, request.options)
        kept = budget.kept_skims_gb(decl, request.options)
    except (SpecError, DataError, OSError, KeyError, ValueError) as exc:
        if request.memory is None and request.blocks is None and workers is None:
            return None  # the run reports it
        raise NotRun(str(exc)) from None
    with budget.keeping(kept):
        return _split_in(request, decl, households, memory, workers, graph, checkpoint)


def _split_in(
    request: RunRequest,
    decl: ProjectDecl,
    households: int | None,
    memory: float | None,
    workers: int | str | None,
    graph: SystemGraph,
    checkpoint: Path | None,
) -> _Split | None:
    """`_split`, with the figures holding what each process keeps of the skims."""
    limit = budget.settle(memory, decl)
    if request.until:  # it runs in one piece; still say the memory the run has
        if limit is not None:
            count = f"; {households:,} households" if households is not None else ""
            run_log.say(mark("quiet", f"memory: {limit.gb:.1f} GB ({limit.how}){count}; this run goes in one piece"))
        return None
    if request.blocks is None and workers in (None, 1):
        if limit is None:
            return None
        if households is None:
            if limit.asked:
                show(
                    "memory: the households cannot be counted before the run (inputs: has no households file), so the "
                    "run is in one piece; give --blocks B to run in blocks"
                )
            return None
        one_piece = budget.one_piece_gb(households, loop=has_loop(decl))
        if one_piece <= limit.gb and (
            why := budget.why_whole(households, _cores.available(), budget.ceiling(*decl.tuned)[0])
        ):
            fit = f"{households:,} households in one piece (about {one_piece:.1f} GB): {why}"
            run_log.say(mark("quiet", f"memory: {limit.gb:.1f} GB ({limit.how}); {fit}"))
            return None
    with budget.learnt(runs.busiest_block(decl.root, list(request.packages or decl.packages))):
        return _divide(request, decl, workers, households, limit, graph, checkpoint)


def _divide(
    request: RunRequest,
    decl: ProjectDecl,
    workers: int | str | None,
    households: int | None,
    limit: budget.Budget | None,
    graph: SystemGraph,
    checkpoint: Path | None,
) -> _Split | None:
    """How many blocks, and how many at once: as --workers or --blocks asks, else as the cores and the budget allow. None:
    blocks cannot split the plan, or would not help, so the run goes on in one piece."""
    alone = workers == 1  # one block at a time
    if alone:
        workers = None
    try:
        project = Project(decl, request.packages, request.options, build=False, graph=graph)
        plan = make_plan(project, graph)
    except (SpecError, DataError, KeyError, ValueError) as exc:
        raise NotRun(str(exc)) from None
    if plan.problems and request.blocks == 1:
        show(note("--blocks 1: blocks cannot run this project, so it runs in one piece"))
        return None
    if plan.problems and (request.blocks is not None or workers is not None):
        raise NotRun("blocks cannot run this project, so nothing was run:", plan.problems)
    if checkpoint is not None and not _goes_on_in_blocks(plan, checkpoint):
        divided = request.blocks is not None or workers is not None or alone
        if divided and plan.split is not None and plan.left_from < len(plan.steps):
            step = plan.steps[plan.left_from]
            show(note(f"the run goes on in one piece: a run in blocks can start from no checkpoint after {step}"))
        return None
    plan = _with_checkpoints(request, decl, project, plan)
    asked = to_keep(decl, project.declarations, request.options) if request.save else None
    if asked is not None and (n := left_to_combine(project.declarations, project.packages, asked)):
        plan.whole_summaries["the dashboard"] = f"{n} of the tables it keeps read skims or whole columns"
    if workers is not None:
        return _by_workers(request, plan, workers, households, limit, decl.tuned)
    picked = None  # what the budget says of the plan, when the households and the budget are known
    if households is not None and limit is not None:
        picked = budget.pick(
            households, limit, plan=plan, cores=1 if alone else None, blocks=request.blocks, tuned=decl.tuned
        )
    if request.blocks is not None:
        _say_plan(request, plan)
        if plan.split is None:  # every step meets: one piece, as without the flag
            return None
        if picked is not None:
            _say_pick(request, picked)
        return _Split(plan, request.blocks, picked.at_once if picked else 1, picked)
    if picked is None:
        return None
    _say_pick(request, picked)
    if picked.blocks is None:
        return None
    _say_plan(request, plan)
    return _Split(plan, picked.blocks, picked.at_once, picked, chosen=picked.one_piece_gb <= picked.budget.gb)


def _goes_on_in_blocks(plan: Plan, checkpoint: Path) -> bool:
    """Whether a run in blocks can carry on from a checkpoint (Plan.left_from). One that no run can carry on from is not
    one either: the run in one piece says why."""
    upto = (runs.read(checkpoint).get("state") or {}).get("upto")
    return upto is not None and not upto[1] and upto[0] <= plan.left_from


def _with_checkpoints(request: RunRequest, decl: ProjectDecl, project: Project, plan: Plan) -> Plan:
    """The plan, with a note when a run in blocks makes fewer checkpoints than are asked for. Without one that is named, a
    run that nobody asked to divide stays in one piece."""
    every = _checkpoints(request, decl)
    if not request.checkpoint and decl.save.checkpoints.steps == AUTO:
        return plan  # nobody asked
    if not every.on or not request.save or plan.split is None or plan.left_from == len(plan.steps):
        return plan
    last = plan.left_from
    late = [
        name for name in every.names if (project.plan.position(*project._in_run(name, "--checkpoint")) or 0) >= last
    ]
    if every.names and not late:
        return plan
    why = f"a run in blocks makes no checkpoint after {plan.steps[last]}, which leaves work for the end of the run"
    if project.plan.loop_of(last) is not None:
        why = f"a run in blocks makes no checkpoint in or after a loop, and {plan.steps[last]} is in one"
    because = f"{why}, as asked for {' and '.join(late)}" if late else ""
    return replace(plan, notes=[*plan.notes, why], whole_because=plan.whole_because or because)


def _by_workers(
    request: RunRequest,
    plan: Plan,
    workers: int | str,
    households: int | None,
    limit: budget.Budget | None,
    tuned: tuple[int | None, int | None],
) -> _Split | None:
    """`--workers N`: N blocks at once, even when one piece would be as fast. `--workers auto`: what the cores and the budget
    allow, and as many as the cores for a run that would go in one piece."""
    if plan.split is None:
        _say_plan(request, plan)
        show(
            note(
                f"--workers {workers}: every step of this project has households meet, so blocks cannot split it; "
                "the run goes in one piece"
            )
        )
        return None
    picked = None
    notes: list[str] = []
    if households is not None and limit is not None and workers == "auto":  # which asks for as many at once as fit
        asked = replace(limit, asked=True)
        picked = budget.pick(households, asked, plan=plan, blocks=request.blocks, tuned=tuned)
    if picked is not None and picked.blocks is not None:
        blocks, at_once = picked.blocks, picked.at_once
    else:
        want = workers if isinstance(workers, int) else budget.cores_at_once(tuned)
        shared = not plan.shared_alone
        blocks, at_once, notes = budget.for_workers(households, limit, want, request.blocks, shared=shared)
    if households is not None and limit is not None:
        picked = budget.pick(households, limit, plan=plan, blocks=blocks, at_once=at_once)
        picked.notes += notes
        _say_pick(request, picked)
    _say_plan(request, plan)
    return _Split(plan, blocks, at_once, picked)


def _say_plan(request: RunRequest, plan: Plan) -> None:
    for line in plan.lines():  # what each phase runs is a detail
        run_log.say(line, request.verbose or plan.split is None or line in plan.notes)


def _say_own_numbers(split: _Split) -> None:
    """Where the project's own Python would get a block's mean or total, which nothing in the results shows."""
    said = split.plan.own_note(shared=split.plan.shared_processes(split.at_once, split.blocks) > 1)
    if said and split.blocks > 1:
        run_log.say(note(said))


def _say_pick(request: RunRequest, picked: budget.Pick) -> None:
    for line in picked.lines():  # what each phase should take is a detail
        shown = line if line.strip() in picked.notes or line.endswith("over the budget") else mark("quiet", line)
        run_log.say(shown, request.verbose or not line.startswith(picked.ESTIMATE))


def _in_blocks(
    request: RunRequest,
    decl: ProjectDecl,
    saved: Saved,
    kernels_ready,
    *,
    split: _Split,
    checkpoint: Path | None,
    taken: Taken | None,
) -> _Done:
    """The project in phases (core.parallel.blocks), each in processes of its own, or what a checkpoint leaves of them."""
    kernels_ready()  # compiled before the blocks start, so that they do not all compile
    mode = request.mode or "micro"
    how = f"in {split.blocks} blocks, {split.at_once} at once"
    show(f"{_header(decl.name, mode, None if taken else checkpoint)}, {how}")
    if saved.folder:
        show(f"{mark('quiet', 'every step of every block:')} {mark('next', str(saved.folder / run_log.FILE))}")
    probe = Project(decl, request.packages, request.options, build=False)
    probe.world.skim_catalog.build_stores()  # here, once, and not by the first block that needs it
    ran = None if checkpoint is None else runs.read(checkpoint)
    ahead = ["shared", *(p.name for p in split.plan.parts()), "combine"] if split.plan.loop is None else []
    if ran is not None:
        assert checkpoint is not None
        probe._upto = tuple(ran["state"]["upto"])
        if taken is None:  # which was checked (core.reused_steps)
            resume.check(probe, ran["state"], checkpoint)  # here, once, and not in every block
        ahead = [name for name in ahead if name in _phases_left(split.plan, probe._upto[0])]
    before = None if taken else ran
    start = warm_start.find(probe, mode, cold=request.cold, base=request.base, into=saved.folder, ran=before)
    _say_start(start)
    board = saved.board(
        how.removeprefix("in "),
        budget=None if split.picked is None else split.picked.budget.gb,
        ahead=ahead,
    )
    with board:
        outcome = blocks.run(
            request,
            split.plan,
            split.blocks,
            split.at_once,
            out=saved.folder,
            name=saved.name,
            warm=start,
            board=board,
            own=None if split.picked is None else split.picked.own,
            checkpoints=_checkpoints(request, decl),
            checkpoint=checkpoint,
            carried_on=saved.carried_on,
            under=None if taken is None else taken.under,
        )
    show(f"{mark('good', f'done in {saved.seconds():.1f} s')}: {blocks.describe(outcome)}")
    report = budget.report(split.picked, outcome.phase_peaks_gb, outcome.block_peaks_gb, outcome.block_households)
    for k, line in enumerate(report):  # the first line has each phase's peak
        run_log.say(line, request.verbose or k == 0)
    if outcome.skipped["households"]:
        _say_skipped(outcome.skipped, saved)
    if saved.folder:
        show(f"saved the run to {mark('next', str(saved.folder))}")
        _say_targets(saved.folder)
    peak = max((v for v in outcome.phase_peaks_gb.values() if v is not None), default=None)
    return _Done("finished", peak, _busiest(request, decl, outcome))


def _header(name: str, mode: str, checkpoint: Path | None) -> str:
    """The first line of a run. checkpoint: the one that it is the rest of a run from."""
    if checkpoint is None:
        return f"{mark('strong', f'running {name}')} ({mode})"
    return f"{mark('strong', f'resuming {name}')} from {checkpoint}"


def _phases_left(plan: Plan, position: int) -> set[str]:
    """The names of the phases that a run which carries on at this position of the plan still has."""
    assert plan.split is not None
    parts = {p.name for p in plan.parts() if p.stop > position}
    return parts | {"combine"} | ({"shared"} if position < plan.split.position else set())


# ----------------------------------------------------------------------------------------- shared pieces
def _busiest(request: RunRequest, decl: ProjectDecl, outcome) -> dict | None:
    """What the busiest block took, for the next run's estimate (saved.runs.busiest_block)."""
    peaks = [(gb, n) for gb, n in zip(outcome.block_peaks_gb, outcome.block_households) if gb and n]
    if not peaks:
        return None
    gb, households = max(peaks)
    packages = list(request.packages or decl.packages)
    return {"gb": round(gb, 3), "households": households, "platform": sys.platform, "packages": packages}


def _say_start(start: warm_start.Warm) -> None:
    """Where a scenario's loop and its shadow prices start, on the run's first lines."""
    for line in start.lines:
        show(line)


def parse_workers(value) -> int | str | None:
    """`--workers`: None (not given), a number (1: one block at a time), or "auto". A wrong value raises SpecError."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if text == "auto":
        return "auto"
    try:
        n = int(text)
    except ValueError:
        raise SpecError(f"--workers is a number or auto, not {value!r}") from None
    if n < 1:
        raise SpecError(f"--workers is at least 1, not {n}")
    return n


def compile_ahead(request: RunRequest):
    """Start compiling the kernels the cache lacks, in the background, while the run loads its data
    (`--no-compile` skips it). None when the store cannot be built or looked at: then the kernels
    compile when a step first needs them. None too without Numba, which is said."""
    if not when_to_use.NUMBA:
        show(note(f"kernels: {when_to_use.WITHOUT}"))
        return None
    from .compile_kernels import start  # here: it loads Numba, 0.2 s that the commands which run no model do without

    try:
        return start(Project(request.decl(), request.packages, request.options, build=False))
    except Exception as exc:  # a run that will stop will say why itself
        show(note(f"kernels: not compiled ahead of the run ({type(exc).__name__}: {exc})"))
        return None


def heartbeat(request: RunRequest, decl: ProjectDecl) -> float | None:
    """`--heartbeat`, else `heartbeat:` in local.yaml (None: the default, 120 s). A wrong value raises SpecError."""
    return decl.heartbeat if request.heartbeat is None else parse_heartbeat(request.heartbeat, "--heartbeat")


class Saved:
    """Where a run is saved, and the run.json that says how it is going: running when it starts,
    then finished, failed or stopped (core.saved.runs). No folder when the run is not saved (--no-save)."""

    def __init__(
        self, request: RunRequest, decl: ProjectDecl, protect: tuple[Path, ...] = (), carried_on: dict | None = None
    ):
        if request.name:
            runs.check_name(request.name)
        self.folder = self.folder_of(request, decl)
        self.name = request.name or (self.folder.name if request.out and self.folder else runs.default_name(decl))
        if request.out and self.folder and seeds.set_of(self.folder):  # one seed of runs/NAME: NAME/seed_K
            self.name = f"{self.folder.parent.name}/{self.name}"
        self.decl, self.root, self.seed, self.protect = decl, decl.root, decl.seed, protect
        self.quiet, self.verbose, self.heartbeat = request.quiet, request.verbose, heartbeat(request, decl)
        self.carried_on = carried_on  # of --from: the run and the step that it goes on from
        self.checkpoint = bool(request.until)  # --until saves a checkpoint, which is read against the live project
        self.record: runs.Record | None = None
        self.replaced: runs.Replaced | None = None  # the run that was in the folder, until this one ends
        self._board: Board | None = None
        self.log: Log | None = None  # run.log, while the run goes
        self._logging: contextlib.AbstractContextManager | None = None
        self._t = time.perf_counter()

    @staticmethod
    def folder_of(request: RunRequest, decl: ProjectDecl) -> Path | None:
        """The folder that a run is saved to; None for one that is not saved."""
        if not request.save:
            return None
        return Path(request.out) if request.out else runs.run_folder(decl.root, runs.saved_as(decl, request.name))

    def seconds(self) -> float:
        """How long the run has taken."""
        return time.perf_counter() - self._t

    def begin(self) -> None:
        """Set the run this one replaces aside, say so, and write run.json as running. run.log keeps what
        is printed from here (core.reporting.run_log)."""
        if self.folder is None:
            return
        say_local(self.root)
        say_extends(self.decl, lambda line: run_log.say(said(line), self.verbose))
        self.replaced = runs.prepare(self.folder, protect=self.protect)
        try:
            self._write_start(self.folder)
        except BaseException:  # the run that was there goes back
            self.close()
            if self.replaced is not None:
                self.replaced.put_back()
            else:
                runs.clear(runs.real(self.folder))
            raise
        if self.replaced is not None:
            show(self.replaced.note)

    def _write_start(self, folder: Path) -> None:
        """What a run writes before its first step."""
        about = {"flow": self.decl.flow, **runs.scenario_record(self.decl)}
        if self.carried_on is not None:
            about["carried_on"] = self.carried_on
        self.record = runs.Record.start(folder, self.root, self.name, self.seed, **about)
        if not self.checkpoint:  # what the run is made from, kept before anything can fail
            runs.write_config(self.decl, folder)
        self._logging = run_log.logged(folder / run_log.FILE)
        self.log = self._logging.__enter__()
        (folder / EVENTS).write_text("", encoding="utf-8")  # each process of the run appends its steps' lines

    def board(self, how: str = "", budget: float | None = None, ahead: Sequence[str] = ()) -> Board:
        """What says how far the run is: a screen on a terminal, else lines. how: the way it runs."""
        self._board = Board(
            show=not self.quiet,
            verbose=self.verbose,
            every=self.heartbeat,
            live=wanted(),
            title=self.decl.name,
            about=", ".join(x for x in (self.name, how) if x),
            budget=budget,
            ahead=ahead,
        )
        return self._board

    @property
    def began(self) -> bool:
        """Whether a step has started."""
        return self._board is not None and self._board.began

    def end(
        self, status: str, message: str | None = None, peak: float | None = None, block: dict | None = None
    ) -> None:
        """Write how the run ended, and settle the run it was to replace: deleted when this one finished, back in its
        place when no step of this one started, and else kept beside it."""
        if self.record is None:
            return
        if self.record.lost():
            show(f"{self.folder} holds another run now, which is left as it is")
            self.record = self.replaced = self.folder = None
            return
        failed = status in ("failed", "stopped")
        self.record.end(status, message, peak, no_step=failed and not self.began, block=block)
        self.record = None
        replaced, self.replaced = self.replaced, None
        if replaced is None:
            return
        if not failed:
            replaced.delete()
        elif self.began:
            kept = replaced.after_a_failure()
            if kept:
                show(kept)
        else:
            show(f"no step ran, so {replaced.folder} is left as it was")
            self.close()  # run.log goes with the folder
            replaced.put_back()
            self.folder = None  # it holds another run

    def over(self, exc: BaseException) -> None:
        """An error ended the run: say it and keep it. Ctrl-C and an exit go on, raised."""
        if isinstance(exc, KeyboardInterrupt) or interrupt.asked():
            self.end("stopped", "interrupted")
            raise KeyboardInterrupt from exc
        if isinstance(exc, SystemExit):
            raise exc
        self.failed(exc)  # also Polars' PanicException, which is no Exception

    def failed(self, exc: BaseException) -> None:
        """Say where the run stopped and why (core.reporting.failure), mark it failed, and keep the traceback in
        run.log. A run that is not saved prints it, unless the error's text says all."""
        sys.stdout.flush()
        show(failure.report(exc, self.root), sys.stderr)
        trace, offered = failure.trace(exc), not failure.of(exc).expected
        kept = self.replaced is None or self.began  # run.log, which `end` deletes when it puts the replaced run back
        if self.log is not None and self.folder is not None and kept:
            self.log.write(trace)
            self.log.flush()
            if self.log.lost is not None:
                show(f"{self.folder / run_log.FILE} is not whole: {self.log.lost}", sys.stderr)
            elif offered:
                show(f"full traceback: {mark('next', str(self.folder / run_log.FILE))}", sys.stderr)
        elif offered:
            print(trace, file=sys.stderr, end="")
        try:
            self.end("failed", failure.summary(exc))
        except OSError as full:
            show(f"{self.folder}: run.json cannot say that the run failed: {full}", sys.stderr)
        if self.folder is not None and (left := [p for name in WORKING if (p := self.folder / name).is_dir()]):
            size = sum(runs.disk(p) for p in left) / 1e9
            show(f"what its blocks saved ({size:.1f} GB) stays in {self.folder} until a run of that name finishes")

    def close(self) -> None:
        if self._logging is not None:
            self._logging.__exit__(None, None, None)
            self._logging = self.log = None


def run(
    project: str | Path,
    *,
    name: str | None = None,
    out: str | Path | None = None,
    flow: str | None = None,
    scenario: str | Path | None = None,
    seed: int | None = None,
    packages: str | list[str] | None = None,
    mode: str = "micro",
    sample: int | str | Path | list[int] | None = None,
    inputs_dir: str | Path | None = None,
    skims_dir: str | Path | None = None,
    memory: float | str | None = None,
    workers: int | str | None = None,
    blocks: int | None = None,
    cold: bool = False,
    base: str | Path | None = None,
    compile: bool = True,
    quiet: bool = False,
    verbose: bool = False,
    options: dict[str, Any] | None = None,
) -> RunResult:
    """Run a project as `choicegraph run` does and save it. The arguments are that command's flags (`compile=False` is
    `--no-compile`): `run("demo", name="trial", sample=1000)`. `options` holds the project's own options, as `--option`
    gives them: `options={"workplaces": "jobs.csv"}`. The memory budget decides between one piece and blocks.

    Returns a RunResult: `folder`, `seconds`, `peak_gb`, and `load()` for the saved run opened as a Project. Raises
    what stopped the run, or NotRun when it was refused before it started."""
    # absolute: the working folder may change before the run is loaded
    project, out = Path(project).absolute(), None if out is None else Path(out).absolute()
    _, note = _cores.apply(ProjectDecl.load(project, flow=flow, scenario=scenario).cores, None)
    if note:
        print(note, flush=True)
    done = execute(
        RunRequest(
            project=project,
            packages=[packages] if isinstance(packages, str) else packages,
            options=given_options(options, sample, inputs_dir, skims_dir),
            flow=flow,
            scenario=scenario,
            seed=seed,
            mode=mode,
            name=name,
            out=out,
            memory=memory,
            workers=workers,
            blocks=blocks,
            cold=cold,
            base=base,
            compile=compile,
            quiet=quiet,
            verbose=verbose,
        )
    )
    if done.error is not None:
        raise done.error
    return done


def say_local(root) -> None:
    """The first line of a run or check: what this machine's local.yaml sets."""
    here = local.read(root)
    if sets := {**here.options, **here.given}:
        show(mark("quiet", f"local.yaml sets {', '.join(f'{k}={v}' for k, v in sets.items())}"))
    if here.runs:
        show(mark("quiet", f"local.yaml puts the runs in {here.runs}"))


def say_extends(decl, say: Callable[[str], None] = print) -> None:
    """The first lines of a run or check about extends: the chain, and every file the project replaces or adds."""
    for line in extends.report(decl.chain, decl.packages, decl.without_scenario().step_changes) + coefficient_rows.said(
        decl.changed_rows
    ):
        say(line)
