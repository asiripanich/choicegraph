"""How a run starts, whoever asks for it: `execute` takes a RunRequest, decides between one piece and blocks, and does
everything around the steps (the run's folder, run.json, run.log, the kernels, the warm start, what is said at the end).
`choicegraph run` makes the request from its flags, and `choicegraph.run` from its arguments."""

from __future__ import annotations

import contextlib
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, fields, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO

from ..spec import SpecError
from . import interrupt, runlog
from .options import given as given_options
from .runplan import LoopEntry

if TYPE_CHECKING:
    from . import blocks, budget, runs
    from .board import Board
    from .checkpoints import Checkpoint
    from .graph import SystemGraph
    from .project import Project
    from .project_decl import ProjectDecl


def package_list(text: str | None) -> list[str] | None:
    return [p.strip() for p in text.split(",") if p.strip()] if text else None


def option_value(text: str):
    for cast in (int, float):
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


def run_each(args) -> int:
    """`run --scenario a,b` and `run --seeds N`: each scenario with each seed in a process of its own, as many at
    once as fit the memory budget, else one after another (core.side_by_side). A run that fails is reported and the
    others still run; the exit code is 1 when any failed. NotRun, before any starts, when one of them is refused."""
    from . import runs, seeds
    from .graph import describe
    from .project_decl import ProjectDecl
    from .side_by_side import Run, run_all
    from .warm import base_name

    names: list[str | None] = [n.strip() for n in args.scenario.split(",")] if args.scenario else [None]
    if args.scenario and (any(not n for n in names) or len(set(names)) < len(names)):
        raise NotRun(f"--scenario {args.scenario}: name each scenario once, separated by commas (a,b)")
    several = "several scenarios" if len(names) > 1 else "--seeds"
    wrong = [("--out", args.out), ("--until", args.until), ("--name", args.name if len(names) > 1 else None)]
    given = [flag for flag, value in wrong if value]
    if given:
        where = "runs/<its name>" if len(names) > 1 else "runs/NAME/seed_K"
        raise NotRun(
            f"{', '.join(given)} cannot go with {several}: each is saved to {where}, "
            f"so run them one by one to {'name them' if '--name' in given else 'do that'}"
        )
    if args.at_once is not None and args.at_once < 1:
        raise NotRun("--at-once is at least 1")
    if args.seeds is not None and (args.seeds < 1 or args.no_save):
        why = "is at least 1" if args.seeds < 1 else "needs the runs saved, so it cannot go with --no-save"
        raise NotRun(f"--seeds {args.seeds}: --seeds {why}")
    # a misspelt name stops the lot before anything runs
    decls = {n: ProjectDecl.load(args.project, flow=args.flow, scenario=n, seed=args.seed) for n in names}
    folders = {n: runs.run_folder(d.root, args.name or runs.default_name(d)) for n, d in decls.items()}
    own = _without(args.argv, "--scenario", "--seeds", "--seed", "--name", "--at-once")
    todo: list[tuple[str, str | None, int | None, list[str]]] = []  # what it is, scenario, seed, command
    for n, folder in folders.items():
        chosen = [*own, "--scenario", n] if n else own
        if args.seeds is None:
            todo.append((f"scenario {n}", n, None, [*chosen, *_seed(args.seed)]))
            continue
        for seed in range(decls[n].seed, decls[n].seed + args.seeds):
            out = ["--out", str(seeds.folder_of(folder, seed))]
            todo.append((f"{folder.name}, seed {seed}", n, seed, [*chosen, *_seed(seed), *out]))
    for n in names if args.seeds is not None else []:  # checked before the runs they replace are cleared
        options = option_pairs(args.option, "--option")
        problems = describe(args.project, package_list(args.packages), options, flow=args.flow, scenario=n).problems
        if problems:
            raise NotRun("lint found problems, so nothing was run:", problems)
    replaced = {n: runs.prepare(folders[n]) for n in names if args.seeds is not None}
    for old in replaced.values():
        if old is not None:
            print(old.note, flush=True)
    each = {}  # Run -> its scenario and seed
    todo_runs = []
    for what, n, k, argv in todo:
        saved_to = None if args.no_save else folders[n] if k is None else seeds.folder_of(folders[n], k)
        todo_runs.append(Run(what, argv, saved_to))
        each[id(todo_runs[-1])] = (n, k)
    records: dict[str | None, seeds.Record] = {}

    def began(run: Run) -> None:
        n, k = each[id(run)]
        if k is not None and n not in records:
            ks = [seed for _, m, seed, _ in todo if m == n and seed is not None]
            records[n] = seeds.Record(folders[n], decls[n].root, folders[n].name, n, ks)

    def ended(run: Run) -> None:
        n, k = each[id(run)]
        if k is not None:
            records[n].add(k, "finished" if run.code == 0 else "failed")

    t = time.perf_counter()
    try:
        run_all(todo_runs, _machine(args, list(decls.values())), began=began, ended=ended)
    except KeyboardInterrupt:
        for record in records.values():
            if "pid" in record.meta:
                record.end("stopped")
        _settle_seeds(replaced)
        raise
    _settle_seeds(replaced)
    print(f"== {len(todo_runs)} runs in {time.perf_counter() - t:.0f} s:")
    for run in todo_runs:
        ok = "finished" if run.code == 0 else f"failed (exit code {run.code})"
        print(f"  {run.what}: {ok} in {run.seconds:.0f} s, {run.folder or 'not saved'}")
    if args.seeds is not None and args.scenario:
        base = runs.run_folder(decls[names[0]].root, base_name(decls[names[0]]))
        have = set(seeds.finished(base)) if seeds.is_seeds(base) else set()
        if not {k for _, _, k, _ in todo} <= have:
            print(
                f"{base} was not run with these seeds; choicegraph compare needs it: run the same --seeds without --scenario"
            )
    return 0 if all(run.code == 0 for run in todo_runs) else 1


def _settle_seeds(replaced: dict[str | None, runs.Replaced | None]) -> None:
    """`Saved.end`, for the runs of several seeds that the new ones replace."""
    from . import seeds

    for old in replaced.values():
        if old is None:
            continue
        ended = seeds.run_metas(old.folder).values()
        if all(m.get("no_step") for m in ended):
            old.put_back()
            print(f"no step ran, so {old.folder} is left as it was")
        elif seeds.read(old.folder)["status"] == "finished":
            old.delete()
        elif said := old.after_a_failure():
            print(said)


def _machine(args, decls: list):
    """The memory and the cores that several runs share (core.side_by_side), and what one of them is estimated to
    take. A run that is given its own blocks or workers has the machine to itself."""
    from .. import _cores
    from . import budget
    from .side_by_side import Machine

    asked = budget.parse_memory(args.memory, "--memory")
    if asked is None:
        asked = decls[0].memory_gb
    budget_gb = asked if asked is not None else budget.default_budget_gb()
    if args.at_once is None and (args.blocks is not None or args.workers is not None):
        return Machine(budget_gb, _cores.available(), None, 1)
    options = option_pairs(args.option, "--option")
    counts = [budget.count_households(d, options) for d in decls]
    known = [budget.one_piece_gb(n, loop=has_loop(d)) for n, d in zip(counts, decls) if n is not None]
    return Machine(budget_gb, _cores.available(), max(known) if len(known) == len(decls) else None, args.at_once)


def has_loop(decl) -> bool:
    """Whether the flow the project runs has a loop of demand and supply."""
    return any(isinstance(entry, LoopEntry) for entry in decl.run or ())


def _seed(seed: int | None) -> list[str]:
    return [] if seed is None else ["--seed", str(seed)]


def _without(argv: list[str], *flags: str) -> list[str]:
    """The command line without these flags and their values."""
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a in flags:
            skip = True
        elif not a.startswith(tuple(f"{f}=" for f in flags)):
            out.append(a)
    return out


class NotRun(SpecError):
    """A run that was refused before anything ran. `problems`: what lint, or the plan for blocks, found."""

    def __init__(self, text: str, problems: Sequence[str] = ()):
        super().__init__("\n  - ".join([text, *problems]))
        self.problems = list(problems)


@dataclass(frozen=True)
class RunRequest:
    """What a run is asked to do: the flags of `choicegraph run`, or the arguments of `choicegraph.run`. What is left
    out is decided by project.yaml and the machine (`execute`)."""

    project: str | Path | None = None  # None: resume_from knows it
    packages: list[str] | None = None
    options: dict[str, Any] = field(default_factory=dict)
    flow: str | None = None
    scenario: str | None = None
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
    compile: bool = True
    quiet: bool = False
    verbose: bool = False
    # what lint found the run cannot work out of the summaries of the projects it extends (core.graph)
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
        from .project_decl import ProjectDecl

        assert self.project is not None
        decl = ProjectDecl.load(self.project, flow=self.flow, scenario=self.scenario, seed=self.seed)
        return replace(decl, dropped=self.dropped) if self.dropped else decl

    def given(self, *names: str) -> list[str]:
        """Which of these the request sets, as flags."""
        flags = {"resume_from": "--from", "options": "--option"}
        return [flags.get(n, f"--{n.replace('_', '-')}") for n in names if getattr(self, n) not in (None, False, {})]

    def check(self) -> None:
        """Refuse what cannot go together, before anything is read."""
        if bool(self.project) == bool(self.resume_from):
            raise NotRun("give the project to run, or --from a checkpoint (which knows its project), not both")
        if self.resume_from:
            given = self.given("packages", "options", "mode", "until", "flow", "scenario", "seed")
            if given:
                raise NotRun(
                    f"{', '.join(given)} cannot go with --from: "
                    "the checkpoint holds the packages, flow, scenario, options, mode and seed it ran with"
                )
            if not (self.name or self.out or not self.save):
                raise NotRun(
                    f"--from starts a new run and leaves {self.resume_from} as it is, so name it: "
                    f"choicegraph run --from {self.resume_from} --name NAME (or --out FOLDER, or --no-save)"
                )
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
        from .project import Project

        if self.folder is None:
            raise SpecError("the run was not saved, so there is nothing to load")
        return Project.load(self.folder)


def execute(request: RunRequest) -> RunResult:
    """Run a project: the one way a run starts, from the command line or from Python. In one piece or in blocks, as
    the request or the memory budget says; saved to its folder with run.json and run.log; what happens is printed.

    Raises NotRun when the run is refused before it starts. An error in the run is said, kept in run.json and
    returned in the result."""
    request.check()
    runlog.forget()
    memory, workers = _asked(request)
    if source := request.resume_from:
        found = _checkpoint(request)
        if found is None:
            return RunResult("nothing to rerun")
        request, checkpoint = found
        return _carry_out(request, partial(_resumed, checkpoint=checkpoint), (Path(source),))
    request, graph = _lint(request)
    split = _split(request, memory, workers, graph)
    if split is not None:
        return _carry_out(request, partial(_in_blocks, split=split))
    _check_steps(request, graph)
    return _carry_out(request, partial(_in_one_piece, graph=graph))


def _lint(request: RunRequest) -> tuple[RunRequest, SystemGraph]:
    """The project checked before it runs, and the request with what lint left out of the parents' summaries,
    which is said (it is in the run's log too)."""
    from .graph import describe

    assert request.project is not None
    options = None if request.resume_from else request.options  # a checkpoint's were checked when it ran
    graph = describe(request.project, request.packages, options, flow=request.flow, scenario=request.scenario)
    if graph.problems:
        raise NotRun("lint found problems, so nothing was run:", graph.problems)
    if request.scenario and not request.resume_from:  # a calibration's scenario that a killed pass left as its trial
        from . import calibration, runs

        root = request.decl().root
        scenario = calibration.scenario_file(root, request.scenario)
        if calibration.ours(scenario):
            from .calibrate import killed_trial

            run = calibration.run_of(scenario) or request.scenario
            said = killed_trial(root, request.scenario, runs.run_folder(root, run))
            if said:
                raise NotRun(f"--scenario {request.scenario}: {said}")
    for package, names in graph.dropped.items():
        for name, why in names.items():
            runlog.say(f"summaries: {package}.{name}, from the project this one extends, is left out: it {why}")
    return replace(request, dropped=graph.dropped), graph


def _check_steps(request: RunRequest, graph: SystemGraph) -> None:
    """The steps that --until and --checkpoint (or save: checkpoints:) name are in the run. Said before it starts, so
    a misspelt name neither replaces a finished run nor leaves out a checkpoint."""
    from .project import Project

    decl = request.decl()
    named = [("--until", request.until)] if request.until else []
    try:
        named += [("--checkpoint", name) for name in _checkpoints(request, decl).names]
        if named:
            project = Project(decl, request.packages, request.options, build=False, graph=graph)
            for flag, name in named:
                project._in_run(name, flag)
    except SpecError as exc:
        raise NotRun(str(exc)) from None


def _checkpoints(request: RunRequest, decl: ProjectDecl) -> Checkpoint:
    """The checkpoints asked for: --checkpoint and --checkpoint-keep, else save: in project.yaml."""
    from .checkpoints import parse

    every = parse(request.checkpoint, "--checkpoint") if request.checkpoint else decl.save.checkpoints
    return replace(every, keep=request.checkpoint_keep) if request.checkpoint_keep else every


@dataclass
class _Done:
    """What the body of a run hands back to _carry_out."""

    status: str
    peak_gb: float | None


def _carry_out(
    request: RunRequest,
    body: Callable[[RunRequest, ProjectDecl, Saved, Callable[[], None]], _Done],
    protect: tuple[Path, ...] = (),
) -> RunResult:
    """The part every run shares: its folder and run.json from start to end, its log, the kernels compiled ahead, and
    what is said and kept when it stops. `body` does the running."""
    decl = request.decl()
    saved = Saved(request, decl, protect)
    try:
        saved.begin()
    except SpecError as exc:
        raise NotRun(str(exc)) from None
    background = None if not request.compile or request.resume_from else compile_ahead(request)

    def kernels_ready() -> None:
        nonlocal background
        if background is not None:
            said, background = background.wait(), None
            if said:
                print(f"kernels: {said}", flush=True)

    try:
        done = body(request, decl, saved, kernels_ready)
        saved.end(done.status, peak=None if done.peak_gb is None else done.peak_gb * 1e9)
        return RunResult(done.status, saved.folder, saved.seconds(), done.peak_gb)
    except BaseException as exc:  # noqa: BLE001 - whatever stopped the run is said, and kept in run.json and run.log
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
    from . import runs
    from .layout import Layout
    from .project import Project

    mode = request.mode or "micro"
    with tempfile.TemporaryDirectory(prefix="choicegraph-run-", ignore_cleanup_errors=True) as scratch:
        project = Project(
            decl,
            request.packages,
            request.options,
            run_id=request.name or runs.default_name(decl),
            run_dir=saved.folder if saved.folder is not None else Path(scratch) / "run",  # skim versions and matrices
            graph=graph,  # the one lint made: the run's cache keeps the columns it says later steps read
        )
        if saved.folder is not None and project._save_state:
            saving = Layout(saved.folder, flat=bool(request.until))  # --until saves a checkpoint
            project.log._stream_to(saving.log, None if saving.flat else saving.record)
        else:
            project.log._stream_to(Path(scratch) / "log")
        kernels_ready()
        print(f"running {decl.name} ({mode})", flush=True)
        flows = f"flow {decl.flow} of {', '.join(decl.flows)}: " if len(decl.flows) > 1 else ""
        print(f"run order: {flows}{project.plan.order(project.declarations)}", flush=True)
        if request.until:
            return _walk(request, project, saved, mode, partial(project.run_until, request.until, mode=mode))
        return _walk(request, project, saved, mode, partial(project.simulate, mode=mode))


def _resumed(request: RunRequest, decl: ProjectDecl, saved: Saved, kernels_ready, *, checkpoint: Path) -> _Done:
    """The rest of a run, from a checkpoint of it."""
    from .project import Project

    project = Project.resume(checkpoint, saved.folder)
    try:
        print(f"resuming {project.decl.name} from {checkpoint}", flush=True)
        return _walk(request, project, saved, project._mode, project.finish)
    finally:
        if saved.folder is None:  # it made a temporary folder: gone when this ends
            shutil.rmtree(project.run_dir, ignore_errors=True)


def _walk(request: RunRequest, project: Project, saved: Saved, mode: str, go: Callable[[], object]) -> _Done:
    """Run a project that is ready, in this process, say how it went and save it."""
    from .layout import Layout
    from .progress import memory, rows_to, working

    project.name = saved.name
    project._config_kept = None if saved.folder is None or saved.checkpoint else saved.folder
    project._warm = warm_start(request, project, mode, saved.folder)
    every = _checkpoints(request, project.decl)
    if every.on and not request.until:
        if saved.folder is not None:
            project.checkpoint_to(Layout(saved.folder).checkpoints, every.steps, every.keep)
        else:
            print("project.yaml asks for checkpoints, which a run with --no-save does not make")
    board = saved.board()
    with (
        contextlib.nullcontext() if request.quiet or board.live else rows_to(runlog.terminal()),
        contextlib.nullcontext() if saved.log is None else rows_to(saved.log),  # -q too
        board if board.live else contextlib.nullcontext(),
        working(None, board.tell_alone, loop_pass=board.loop_pass),
    ):
        go()
    peak = memory().peak
    held = "" if peak is None else f", {peak / 1e9:.2f} GB peak"
    print(f"done in {saved.seconds():.1f} s: {project.log.count():,} choice rows{held}")
    if project._skip.skipped:
        _say_skipped(project._skip.summary(), saved)
    if not request.quiet:
        print(f"slowest: {project.progress.slowest()}")
    if saved.folder is not None:
        project.save(saved.folder)
        if request.until:
            print(f"stopped before {request.until}; checkpoint saved to {saved.folder}")
            print(f"carry on with: choicegraph run --from {saved.folder} --name NAME")
        else:
            kept = ["the world and the choice log"] if project._save_state else []
            written = len(list(Layout(saved.folder).tables()))
            kept += [f"{written} tables"] if written else []
            print(f"saved {' and '.join(kept) or 'the summaries'}, with steps.csv, to {saved.folder}")
            _say_targets(saved.folder)
    return _Done("checkpoint" if request.until else "finished", None if peak is None else peak / 1e9)


def _say_targets(folder: Path) -> None:
    """How the run's summaries stand against their targets, a line each (core.targets)."""
    from .targets import lines_of

    for text in lines_of(folder):
        print(f"targets: {text}")


def _say_skipped(n: dict, saved: Saved) -> None:
    from .layout import Layout

    where = (
        f": {Layout(saved.folder).outputs / 'skipped_households.parquet'}"
        if saved.folder
        else " (--no-save keeps no list of them)"
    )
    print(f"skipped {n['households']:,} households ({n['share']:.4%}) with no available alternative{where}")


def _checkpoint(request: RunRequest) -> tuple[RunRequest, Path] | None:
    """The checkpoint to carry on from, and the request with the project, flow and scenario its run ran. None when it
    is to start at the first stale step and nothing is stale (it says so)."""
    from . import checkpoints, runs
    from .layout import Layout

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
    request = replace(
        request, project=project, flow=ran.get("flow"), scenario=ran.get("scenario"), seed=ran.get("seed")
    )
    request, _ = _lint(request)
    return request, found


def _before_stale(run: Path) -> Path | None:
    """The checkpoint to carry on from after an edit: the latest before the first stale step. None when nothing is
    stale. Says which steps are."""
    from .status import checkpoint_before_stale, format_text, status

    st = status(run)
    print(format_text(st))
    if not st.stale:
        print("nothing to rerun")
        return None
    found = checkpoint_before_stale(run, st)
    first = st.stale[0]
    if found is None:
        raise SpecError(
            f"no checkpoint of {run} is before {first.step}, the first stale step. Run the project again "
            f"from its start, with --checkpoint all (or save: {{checkpoints: all}} in project.yaml) so a later edit has one to start from"
        )
    print(f"carrying on from {found.name}, the latest checkpoint before {first.step}")
    return found


# ----------------------------------------------------------------------------------------- in blocks
@dataclass
class _Split:
    """A run in blocks, decided: the plan, how many blocks, and how many run at once."""

    plan: blocks.Plan
    blocks: int
    at_once: int
    picked: budget.Pick | None  # the memory estimate


def _asked(request: RunRequest) -> tuple[float | None, int | str | None]:
    """The memory (GB) and the workers the request asks for, None where it does not; refused beside what only a run
    in one piece does."""
    from .. import _cores
    from . import budget

    try:
        memory = budget.parse_memory(request.memory, "--memory")
        workers = parse_workers(request.workers)
    except SpecError as exc:
        raise NotRun(str(exc)) from None
    if _cores.capped() and isinstance(workers, int) and workers > _cores.available():
        cores = _cores.available()
        print(
            f"--workers {workers}: the run has {cores} core{'s' if cores > 1 else ''} (--cores), so {cores} at once",
            flush=True,
        )
        workers = cores if cores > 1 else None  # one core: one process
    asked = {"--workers": workers, "--blocks": request.blocks, "--memory": memory}
    flags = [flag for flag, value in asked.items() if value is not None]
    others = request.given("resume_from", *ONE_PIECE)
    if flags and others:
        raise NotRun(
            f"{', '.join(others)} cannot go with {', '.join(flags)}: blocks run to the end and save their part"
        )
    return memory, workers


ONE_PIECE = ("until", "checkpoint", "checkpoint_keep")  # what only a run in one piece does


def _split(request: RunRequest, memory: float | None, workers: int | str | None, graph: SystemGraph) -> _Split | None:
    """Whether the run goes in blocks, by the memory it may use (core.budget): None to run in one piece. A run in one
    piece that fits the budget is not announced unless the budget was asked for (`--memory`, `memory:`).
    `--workers N` runs N blocks at once, in blocks even when one piece would fit; `--blocks` overrides the number of
    blocks."""
    from . import budget
    from ..data import DataError

    if request.blocks is not None and request.blocks < 1:
        raise NotRun("--blocks is at least 1")
    try:
        decl = request.decl()
        households = budget.count_households(decl, request.options)
    except (SpecError, DataError, OSError, KeyError, ValueError) as exc:
        if request.memory is None and request.blocks is None and workers is None:
            return None  # the run reports it
        raise NotRun(str(exc)) from None
    asked = memory if memory is not None else decl.memory_gb
    budget_gb = asked if asked is not None else budget.default_budget_gb()
    how = "asked for" if asked is not None else budget._default_how
    if request.given(*ONE_PIECE):  # these run in one piece; still say the memory the run has
        if budget_gb is not None:
            count = f"; {households:,} households" if households is not None else ""
            runlog.say(f"memory: {budget_gb:.1f} GB ({how}){count}; this run goes in one piece")
        return None
    if request.blocks is None and workers is None:
        if budget_gb is None:
            return None
        if households is None:
            if asked is not None:
                print(
                    "memory: the households cannot be counted before the run (inputs: has no households file), so the "
                    "run is in one piece; give --blocks B to run in blocks",
                    flush=True,
                )
            return None
        one_piece = budget.one_piece_gb(households, loop=has_loop(decl))
        if one_piece <= budget_gb:
            runlog.say(
                f"memory: {budget_gb:.1f} GB ({how}); {households:,} households fit in one piece "
                f"(about {one_piece:.1f} GB)"
            )
            return None
    return _divide(request, decl, workers, households, budget_gb, asked is not None, graph)


def _divide(
    request: RunRequest,
    decl: ProjectDecl,
    workers: int | str | None,
    households: int | None,
    budget_gb: float | None,
    asked: bool,
    graph: SystemGraph,
) -> _Split | None:
    """How many blocks, and how many at once. None: the plan cannot split (or blocks would not help), so the run goes
    on in one piece."""
    from . import blocks, budget
    from .project import Project
    from ..data import DataError

    def say_plan(plan: blocks.Plan) -> None:
        for line in plan.lines():  # what each phase runs is a detail
            runlog.say(line, request.verbose or plan.split is None or line in plan.notes)

    def say_pick(picked: budget.Pick) -> None:
        for line in picked.lines():  # what each phase should take is a detail
            runlog.say(line, request.verbose or not line.startswith(picked.ESTIMATE))

    try:
        plan = blocks.make_plan(Project(decl, request.packages, request.options, build=False, graph=graph), graph)
    except (SpecError, DataError, KeyError, ValueError) as exc:
        raise NotRun(str(exc)) from None
    count = request.blocks
    auto = count is None and workers is None  # the budget picks the blocks
    if plan.problems and not auto:
        raise NotRun("blocks cannot run this project, so nothing was run:", plan.problems)
    estimate = None  # what the budget says of the plan, when the households and the budget are known
    if households is not None and budget_gb is not None:
        estimate = partial(budget.pick, households, budget_gb, plan=plan, given=asked)
    picked = None
    if workers is not None:
        if plan.split is None:
            say_plan(plan)
            print(
                f"--workers {workers}: every step of this project has households meet, so blocks cannot split it; "
                "the run goes in one piece",
                flush=True,
            )
            return None
        # --workers auto: what the budget picks, when one piece does not fit
        by_budget = estimate() if workers == "auto" and estimate is not None and households else None
        notes: list[str] = []
        if by_budget is not None and by_budget.blocks is not None:
            count, at_once = by_budget.blocks, by_budget.at_once
        else:  # a number of workers, or auto with one piece that fits: as many as the cores
            want = workers if isinstance(workers, int) else budget.cores_at_once()
            count, at_once, notes = budget.for_workers(households, budget_gb, want, count, shared=not plan.shared_alone)
        if estimate is not None:
            picked = estimate(blocks=count, at_once=at_once)
            picked.notes += notes
            say_pick(picked)
        else:
            for line in notes:
                runlog.say(line)
        say_plan(plan)
        return _Split(plan, count, min(at_once, count), picked)
    if estimate is not None:
        picked = estimate(blocks=count)
        if auto:
            say_pick(picked)
            count = picked.blocks
    if count is None:
        return None
    say_plan(plan)
    if plan.split is None:  # every step meets: one piece, as without the flag
        return None
    if picked is not None and not auto:
        say_pick(picked)
    return _Split(plan, count, min(picked.at_once if picked else 1, count), picked)


def _in_blocks(request: RunRequest, decl: ProjectDecl, saved: Saved, kernels_ready, *, split: _Split) -> _Done:
    """The project in three phases (core.blocks), each in processes of its own."""
    from . import blocks, budget, runs
    from .project import Project

    kernels_ready()  # compiled before the blocks start, so that they do not all compile
    mode = request.mode or "micro"
    print(f"running {decl.name} ({mode}) in {split.blocks} blocks, {split.at_once} at once", flush=True)
    if saved.folder:
        print(f"every step of every block: {saved.folder / runlog.FILE}", flush=True)
    probe = Project(decl, request.packages, request.options, build=False)
    probe.world.skim_catalog.build_stores()  # here, once, and not by the first block that needs it
    warm = warm_start(request, probe, mode, saved.folder)
    if decl.save.checkpoints.on:
        print("project.yaml asks for checkpoints, which a run in blocks does not make")
    assert request.project is not None
    board = saved.board(
        f"{split.blocks} blocks, {split.at_once} at once",
        budget=None if split.picked is None else split.picked.budget_gb,
        ahead=() if split.plan.loop is not None else ("shared", "blocks", "combine"),
    )
    with board:
        outcome = blocks.run(
            request.project,
            request.packages,
            split.plan,
            split.blocks,
            split.at_once,
            mode=mode,
            run_id=request.name or runs.default_name(decl),
            out=saved.folder,
            name=saved.name,
            options=request.options,
            quiet=request.quiet,
            board=board,
            flow=request.flow,
            scenario=request.scenario,
            seed=request.seed,
            warm=warm,
            warm_prices=probe._warm_prices,
        )
    print(f"done in {saved.seconds():.1f} s: {blocks.describe(outcome)}")
    report = budget.report(split.picked, outcome.phase_peaks_gb, outcome.block_peaks_gb, outcome.block_households)
    for k, line in enumerate(report):  # the first line has each phase's peak
        runlog.say(line, request.verbose or k == 0)
    if outcome.skipped["households"]:
        _say_skipped(outcome.skipped, saved)
    if saved.folder:
        print(f"saved the run to {saved.folder}")
        _say_targets(saved.folder)
    return _Done("finished", max((v for v in outcome.phase_peaks_gb.values() if v is not None), default=None))


# ----------------------------------------------------------------------------------------- shared pieces
def warm_start(request: RunRequest, project: Project, mode: str, into: Path | None):
    """Where a scenario's loop starts (core.warm): the base run's final road times, or the project's skims with
    --cold or when there is no base to start from; and where its shadow prices start (project._warm_prices). Says
    which on the run's first lines."""
    from . import warm

    about = (project.decl, project.packages, project.options, mode)
    found, line = warm.find(*about, loop=bool(project.plan.loops), cold=request.cold, into=into)
    if line:
        print(line, flush=True)
    prices, said = warm.base_prices(*about, cold=request.cold, into=into)
    if said:
        print(said, flush=True)
    project._warm_prices = prices
    return found


def parse_workers(value) -> int | str | None:
    """`--workers`: None (not given, or 1: one process), a number above 1, or "auto". A wrong value raises SpecError."""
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
    return n if n > 1 else None


def compile_ahead(request: RunRequest):
    """Start compiling the kernels the cache lacks, in the background, while the run loads its data
    (`--no-compile` skips it). None when the store cannot be built or looked at: then the kernels
    compile when a step first needs them."""
    from ..compile_kernels import start
    from .project import Project

    try:
        return start(Project(request.decl(), request.packages, request.options, build=False))
    except Exception as exc:  # a run that will stop will say why itself
        print(f"kernels: not compiled ahead of the run ({type(exc).__name__}: {exc})", flush=True)
        return None


def heartbeat(request: RunRequest, decl: ProjectDecl) -> float | None:
    """`--heartbeat`, else `heartbeat:` in local.yaml (None: the default, 120 s). A wrong value raises SpecError."""
    from .progress import parse_heartbeat

    return decl.heartbeat if request.heartbeat is None else parse_heartbeat(request.heartbeat, "--heartbeat")


class Saved:
    """Where a run is saved, and the run.json that says how it is going: running when it starts,
    then finished, failed or stopped (core.runs). No folder when the run is not saved (--no-save)."""

    def __init__(self, request: RunRequest, decl: ProjectDecl, protect: tuple[Path, ...] = ()):
        from . import runs, seeds

        if request.name:
            runs.check_name(request.name)
        default = runs.default_name(decl)  # the flow's name, unless it is the default flow: then base
        self.folder: Path | None = (
            None
            if not request.save
            else Path(request.out)
            if request.out
            else runs.run_folder(decl.root, request.name or default)
        )
        self.name = request.name or (self.folder.name if request.out and self.folder else default)
        if request.out and self.folder and seeds.set_of(self.folder):  # one seed of runs/NAME: NAME/seed_K
            self.name = f"{self.folder.parent.name}/{self.name}"
        self.decl, self.root, self.seed, self.protect = decl, decl.root, decl.seed, protect
        self.quiet, self.verbose, self.heartbeat = request.quiet, request.verbose, heartbeat(request, decl)
        self.checkpoint = bool(request.until)  # --until saves a checkpoint, which is read against the live project
        self.record: runs.Record | None = None
        self.replaced: runs.Replaced | None = None  # the run that was in the folder, until this one ends
        self._board: Board | None = None
        self.log: TextIO | None = None  # run.log, while the run goes
        self._logging: contextlib.AbstractContextManager | None = None
        self._t = time.perf_counter()

    def seconds(self) -> float:
        """How long the run has taken."""
        return time.perf_counter() - self._t

    def begin(self) -> None:
        """Set the run this one replaces aside, say so, and write run.json as running. run.log keeps what
        is printed from here (core.runlog)."""
        from . import runs

        if self.folder is None:
            return
        say_local(self.root)
        say_extends(self.decl, lambda line: runlog.say(line, self.verbose))
        self.replaced = runs.prepare(self.folder, protect=self.protect)
        if self.replaced is not None:
            print(self.replaced.note, flush=True)
        self.record = runs.Record.start(self.folder, self.root, self.name, self.seed)
        if not self.checkpoint:  # what the run is made from, kept before anything can fail
            runs.write_config(self.decl, self.folder)
        self._logging = runlog.logged(self.folder / runlog.FILE)
        self.log = self._logging.__enter__()

    def board(self, how: str = "", budget: float | None = None, ahead: Sequence[str] = ()) -> Board:
        """What says how far the run is: a screen on a terminal, else lines. how: the way it runs."""
        from .board import Board
        from .screen import wanted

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

    def end(self, status: str, message: str | None = None, peak: float | None = None) -> None:
        """Write how the run ended, and settle the run it was to replace: deleted when this one finished, back in its
        place when no step of this one started, and else kept beside it."""
        if self.record is None:
            return
        failed = status in ("failed", "stopped")
        self.record.end(status, message, peak, no_step=failed and not self.began)
        self.record = None
        replaced, self.replaced = self.replaced, None
        if replaced is None:
            return
        if not failed:
            replaced.delete()
        elif self.began:
            said = replaced.after_a_failure()
            if said:
                print(said, flush=True)
        else:
            print(f"no step ran, so {replaced.folder} is left as it was", flush=True)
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
        """Say where the run stopped and why (core.failure), mark it failed, and keep the traceback in run.log. A run
        that is not saved prints it, unless the error's text says all."""
        from . import failure

        sys.stdout.flush()
        print(failure.report(exc, self.root), file=sys.stderr, flush=True)
        trace, offered = failure.trace(exc), not failure.of(exc).expected
        kept = self.replaced is None or self.began  # run.log, which `end` deletes when it puts the replaced run back
        if self.log is not None and self.folder is not None and kept:
            if offered:
                print(f"full traceback: {self.folder / runlog.FILE}", file=sys.stderr, flush=True)
            self.log.write(trace)
        elif offered:
            print(trace, file=sys.stderr, end="")
        self.end("failed", failure.summary(exc))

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
    scenario: str | None = None,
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
    from .. import _cores
    from .project_decl import ProjectDecl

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
            compile=compile,
            quiet=quiet,
            verbose=verbose,
        )
    )
    if done.error is not None:
        raise done.error
    return done


def say_local(root) -> None:
    """The first line of a run or lint: what this machine's local.yaml sets."""
    from . import local

    here = local.read(root)
    if sets := {**here.options, **here.given}:
        print(f"local.yaml sets {', '.join(f'{k}={v}' for k, v in sets.items())}")
    if here.runs:
        print(f"local.yaml puts the runs in {here.runs}")


def say_extends(decl, say: Callable[[str], None] = print) -> None:
    """The first lines of a run or lint about extends: the chain, and every file the project replaces or adds."""
    from . import coefficient_rows, extends

    for line in extends.report(decl.chain, decl.packages, decl.step_changes) + coefficient_rows.said(decl.changed_rows):
        say(line)
