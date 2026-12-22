"""How a run is launched: in one piece, in blocks, on workers, or one scenario at a time (what `choicegraph run` does
before and around Project.run)."""

from __future__ import annotations

import contextlib
import os
import sys
import time
from pathlib import Path
from typing import TextIO

from ..spec import SpecError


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
            raise SystemExit(f"{flag} {item!r}: write it as name=value")
        out[k] = option_value(v)
    return out


def run_scenarios(args) -> int:
    """`run --scenario a,b`: each scenario in a process of its own, one after another, so that each has the whole
    memory budget and every core and gives all of it back when it ends. A scenario that fails is reported and the
    next one still runs; the exit code is 1 when any failed."""
    from . import runs
    from .project_decl import ProjectDecl

    names = [n.strip() for n in args.scenario.split(",")]
    if any(not n for n in names) or len(set(names)) < len(names):
        print(f"stopped: --scenario {args.scenario}: name each scenario once, separated by commas (a,b)")
        return 1
    given = [flag for flag, value in [("--name", args.name), ("--out", args.out), ("--until", args.until)] if value]
    if given:
        print(
            f"stopped: {', '.join(given)} cannot go with several scenarios: each is saved to runs/<its name>, "
            f"so run them one by one to name them"
        )
        return 1
    try:  # a misspelt name stops the lot before anything runs
        folders = {
            name: runs.run_folder(decl.root, runs.default_name(decl))
            for name in names
            for decl in [ProjectDecl.load(args.project, flow=args.flow, scenario=name)]
        }
    except SpecError as exc:
        print(f"stopped: {exc}")
        return 1
    outcome: list[tuple[str, int, float]] = []
    for k, name in enumerate(names, 1):
        print(f"== scenario {k} of {len(names)}: {name}", flush=True)
        t = time.perf_counter()
        code = _run_child([*_without_scenario(args.argv), "--scenario", name])
        outcome.append((name, code, time.perf_counter() - t))
    print(f"== {len(names)} scenarios:")
    for name, code, seconds in outcome:
        where = "not saved" if args.no_save else str(folders[name])
        print(f"  {name}: {'finished' if code == 0 else f'failed (exit code {code})'} in {seconds:.0f} s, {where}")
    return 0 if all(code == 0 for _, code, _ in outcome) else 1


def _without_scenario(argv: list[str]) -> list[str]:
    """The command line without its --scenario."""
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a == "--scenario":
            skip = True
        elif not a.startswith("--scenario="):
            out.append(a)
    return out


def _run_child(argv: list[str]) -> int:
    """`choicegraph ARGV` in a new process, its output this one's; its exit code."""
    import subprocess

    return subprocess.run([sys.executable, "-m", "choicegraph", *argv]).returncode


def warm_start(args, project, mode: str, into: Path | None):
    """Where a scenario's loop starts (core.warm): the base run's final road times, or the project's skims with
    --cold or when there is no base to start from; and where its shadow prices start (project.warm_prices). Says
    which on the run's first lines."""
    from . import warm

    found, line = warm.find(
        project.decl,
        project.packages,
        project.options,
        mode,
        loop=bool(project.plan.loops),
        cold=bool(getattr(args, "cold", False)),
        into=into,
    )
    if line:
        print(line, flush=True)
    prices, said = warm.base_prices(
        project.decl,
        project.packages,
        project.options,
        mode,
        cold=bool(getattr(args, "cold", False)),
        into=into,
    )
    if said:
        print(said, flush=True)
    project.warm_prices = prices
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


def route(args) -> int | None:
    """Where a run goes by the memory it may use (core.budget): None to run in one piece as before, else the exit
    code of the run in blocks. A run in one piece that fits the budget is not announced unless the budget was asked
    for (`--memory`, `memory:`). `--workers N` runs N blocks at once, in blocks even when one piece would fit;
    `--blocks` overrides the number of blocks."""
    from .. import _cores
    from . import budget
    from .project_decl import ProjectDecl
    from ..data import DataError

    try:
        cli_memory = budget.parse_memory(args.memory, "--memory")
        workers = parse_workers(args.workers)
    except SpecError as exc:
        print(f"stopped: {exc}")
        return 1
    if _cores.capped() and isinstance(workers, int) and workers > _cores.available():
        cores = _cores.available()
        print(
            f"--workers {workers}: the run has {cores} core{'s' if cores > 1 else ''} (--cores), so {cores} at once",
            flush=True,
        )
        workers = cores if cores > 1 else None  # one core: one process
    flags = [
        f
        for f, value in [("--workers", workers), ("--blocks", args.blocks), ("--memory", args.memory)]
        if value is not None
    ]
    others = [
        flag
        for flag, value in [
            ("--from", args.resume_from),
            ("--until", args.until),
            ("--checkpoint", args.checkpoint),
            ("--checkpoint-keep", args.checkpoint_keep),
        ]
        if value
    ]
    if flags and others:
        print(
            f"stopped: {', '.join(others)} cannot go with {', '.join(flags)}: blocks run to the end and save their part"
        )
        return 1
    if others and args.project:  # these run in one piece; still say the memory the run has
        _say_memory(args, cli_memory)
    if others or not args.project:
        return None
    if args.blocks is not None and args.blocks < 1:
        print("stopped: --blocks is at least 1")
        return 1
    try:
        decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
    except (SpecError, DataError, OSError, KeyError, ValueError) as exc:
        if not flags:
            return None  # the run reports it
        print(f"stopped: {exc}")
        return 1
    asked = cli_memory if cli_memory is not None else decl.memory_gb
    budget_gb = asked if asked is not None else budget.default_budget_gb()
    options = option_pairs(args.option, "--option")
    households = budget.count_households(decl, options)
    if args.blocks is None and workers is None:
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
        if budget.one_piece_gb(households) <= budget_gb:
            how = "asked for" if asked is not None else budget._default_how
            print(
                f"memory: {budget_gb:.1f} GB ({how}); {households:,} households fit in one piece "
                f"(about {budget.one_piece_gb(households):.1f} GB)",
                flush=True,
            )
            return None
    return _run_in_blocks(args, budget_gb, asked is not None, households, workers)


def _say_memory(args, cli_memory: float | None) -> None:
    """The memory line for a run that goes in one piece whatever the budget (--until, --from, --checkpoint)."""
    from . import budget
    from .project_decl import ProjectDecl
    from ..data import DataError

    try:
        decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
        asked = cli_memory if cli_memory is not None else decl.memory_gb
        gb = asked if asked is not None else budget.default_budget_gb()
        if gb is None:
            return
        how = "asked for" if asked is not None else budget._default_how
        households = budget.count_households(decl, option_pairs(args.option, "--option"))
    except (SpecError, DataError, OSError, KeyError, ValueError):
        return
    count = f"; {households:,} households" if households is not None else ""
    print(f"memory: {gb:.1f} GB ({how}){count}; this run goes in one piece", flush=True)


def _run_in_blocks(
    args, budget_gb: float | None, asked: bool, households: int | None, workers: int | str | None = None
) -> int | None:
    """`run --blocks B`, `run --workers N`, or a run whose memory budget asks for blocks: the project in three phases
    (core.blocks). None: the plan cannot split (or blocks would not help), so the run goes on in one piece."""
    from . import blocks, budget, runlog, runs
    from .graph import describe
    from .layout import Layout
    from .project import Project
    from .project_decl import ProjectDecl
    from ..data import DataError

    packages, options = package_list(args.packages), option_pairs(args.option, "--option")
    graph = describe(args.project, packages, options, flow=args.flow, scenario=args.scenario)
    if graph.problems:
        print("lint found problems, so nothing was run:", *graph.problems, sep="\n  - ")
        return 1
    try:
        plan = blocks.make_plan(
            Project(
                ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario), packages, build=False, **options
            ),
            graph,
        )
    except (SpecError, DataError, KeyError, ValueError) as exc:
        print(f"stopped: {exc}")
        return 1
    auto = args.blocks is None and workers is None  # the budget picks the blocks
    if plan.problems and not auto:
        print("blocks cannot run this project, so nothing was run:", *plan.problems, sep="\n  - ")
        return 1
    picked = None
    at_once = None  # how many blocks run at once: --workers, else what the budget picks, else 1
    if workers is not None:
        if plan.split is None:
            for line in plan.lines():
                print(line, flush=True)
            print(
                f"--workers {workers}: every step of this project has households meet, so blocks cannot split it; "
                "the run goes in one piece",
                flush=True,
            )
            return None
        by_budget = None  # --workers auto: what the budget picks, when one piece does not fit
        if workers == "auto" and households and budget_gb:
            by_budget = budget.pick(households, budget_gb, plan=plan, given=asked)
        notes: list[str] = []
        if by_budget is not None and by_budget.blocks is not None:
            args.blocks, at_once = by_budget.blocks, by_budget.at_once
        else:  # a number of workers, or auto with one piece that fits: as many as the cores
            want = workers if isinstance(workers, int) else budget.cores_at_once()
            args.blocks, at_once, notes = budget.for_workers(
                households, budget_gb, want, args.blocks, shared=not plan.shared_alone
            )
        if households is not None and budget_gb is not None:
            picked = budget.pick(households, budget_gb, plan=plan, given=asked, blocks=args.blocks, at_once=at_once)
            picked.notes += notes
            for line in picked.lines():
                print(line, flush=True)
        else:
            for line in notes:
                print(line, flush=True)
    elif households is not None and budget_gb is not None:
        picked = budget.pick(households, budget_gb, plan=plan, given=asked, blocks=args.blocks)
        if auto:
            for line in picked.lines():
                print(line, flush=True)
            if picked.blocks is None:
                return None
            args.blocks = picked.blocks
    elif auto:
        return None
    for line in plan.lines():
        print(line, flush=True)
    if plan.split is None:  # every step meets: one piece, as without the flag
        return None
    at_once = min(at_once or (picked.at_once if picked else 1), args.blocks)
    if picked is not None and not auto and workers is None:
        for line in picked.lines():
            print(line, flush=True)
    decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
    saved = Saved(args, decl)
    try:
        saved.begin()
    except SpecError as exc:
        print(f"stopped: {exc}")
        return 1
    t = time.perf_counter()
    background = None if args.no_compile else compile_ahead(args)
    try:
        if background is not None:  # compiled before the blocks start, so that they do not all compile
            said = background.wait()
            if said:
                print(f"kernels: {said}", flush=True)
            background = None
        mode = args.mode or "micro"
        print(f"running {decl.name} ({mode}) in {args.blocks} blocks, {at_once} at once", flush=True)
        if saved.folder:
            print(f"every step of every block: {saved.folder / runlog.FILE}", flush=True)
        probe = Project(decl, packages, build=False, **options)
        warm = warm_start(args, probe, mode, saved.folder)
        if decl.checkpoint.on:
            print("project.yaml asks for checkpoints, which a run in blocks does not make")
        outcome = blocks.run(
            args.project,
            packages,
            plan,
            args.blocks,
            at_once,
            mode=mode,
            run_id=args.name or runs.default_name(decl),
            out=saved.folder,
            name=saved.name,
            options=options,
            quiet=args.quiet,
            flow=args.flow,
            scenario=args.scenario,
            heartbeat=heartbeat(args, decl),
            warm=warm,
            warm_prices=probe.warm_prices,
        )
        print(f"done in {time.perf_counter() - t:.1f} s: {blocks.describe(outcome)}")
        for line in budget.report(picked, outcome.phase_peaks_gb, outcome.block_peaks_gb, outcome.block_households):
            print(line)
        if outcome.skipped["households"]:
            where = (
                Layout(saved.folder).outputs / "skipped_households.parquet"
                if saved.folder
                else "--no-save keeps no list of them"
            )
            print(
                f"skipped {outcome.skipped['households']:,} households ({outcome.skipped['share']:.4%}) with no "
                f"available alternative: {where}"
            )
        if saved.folder:
            print(f"saved the run to {saved.folder}")
            peaks = [v for v in outcome.phase_peaks_gb.values() if v is not None]
            saved.end("finished", peak=max(peaks) * 1e9 if peaks else None)
    except KeyboardInterrupt:
        saved.end("stopped", "interrupted")
        raise
    except Exception as exc:  # noqa: BLE001 - whatever stopped the run is said, and kept in run.json and run.log
        saved.failed(exc)
        return 1
    finally:
        if background is not None:
            background.wait()
        saved.close()
    return 0


def compile_ahead(args):
    """Start compiling the kernels the cache lacks, in the background, while `run` loads its data
    (`--no-compile` skips it). None when the store cannot be built or looked at: then the kernels
    compile when a step first needs them."""
    from ..compile_kernels import start
    from .project import Project
    from .project_decl import ProjectDecl

    try:
        project = Project(
            ProjectDecl.load(args.project, flow=args.flow),
            package_list(args.packages),
            build=False,
            **option_pairs(args.option, "--option"),
        )
        return start(project)
    except Exception as exc:  # a run that will stop will say why itself
        print(f"kernels: not compiled ahead of the run ({type(exc).__name__}: {exc})", flush=True)
        return None


def checkpoint_project(folder: str | Path) -> str:
    """The project folder a saved run or checkpoint was made from."""
    from . import runs

    try:
        return str(runs.project_of(folder))
    except SpecError as exc:
        raise ValueError(str(exc)) from None


def heartbeat(args, decl) -> float | None:
    """`--heartbeat`, else `heartbeat:` in project.yaml (None: the default, 120 s). A wrong value raises SpecError."""
    from .progress import parse_heartbeat

    if getattr(args, "heartbeat", None) is not None:
        return parse_heartbeat(args.heartbeat, "--heartbeat")
    return decl.heartbeat


class Saved:
    """Where a run is saved, and the run.json that says how it is going: running when it starts,
    then finished, failed or stopped (core.runs). No folder when the run is not saved (--no-save)."""

    def __init__(self, args, decl, protect: tuple[Path, ...] = ()):
        from . import runs

        if args.name:
            runs.check_name(args.name)
        default = runs.default_name(decl)  # the flow's name, unless it is the default flow: then base
        self.folder: Path | None = (
            None if args.no_save else Path(args.out) if args.out else runs.run_folder(decl.root, args.name or default)
        )
        self.name = args.name or (self.folder.name if args.out and self.folder else default)
        self.decl, self.root, self.seed, self.protect = decl, decl.root, decl.seed, protect
        self.checkpoint = bool(args.until)  # --until saves a checkpoint, which is read against the live project
        self.record: runs.Record | None = None
        self.log: TextIO | None = None  # run.log, while the run goes
        self._logging: contextlib.AbstractContextManager | None = None

    def begin(self) -> None:
        """Clear the run this one replaces, say so, and write run.json as running. run.log keeps what
        is printed from here (core.runlog)."""
        from . import progress, runlog, runs

        if self.folder is None:
            return
        say_local(self.root)
        say_extends(self.decl)
        note = runs.prepare(self.folder, protect=self.protect)
        if note:
            print(note, flush=True)
        self.record = runs.Record.start(self.folder, self.root, self.name, self.seed)
        if not self.checkpoint:  # what the run is made from, kept before anything can fail
            runs.write_config(self.decl, self.folder)
        self._logging = runlog.logged(self.folder / runlog.FILE)
        self.log = self._logging.__enter__()
        (self.folder / progress.FILE).write_text("")  # each process of the run appends its steps' lines
        os.environ[progress.PROGRESS_ENV] = str(self.folder / progress.FILE)

    def end(self, status: str, message: str | None = None, peak: float | None = None) -> None:
        if self.record is not None:
            self.record.end(status, message, peak)
            self.record = None

    def failed(self, exc: Exception) -> None:
        """Say where the run stopped and why (core.failure), mark it failed, and keep the traceback in run.log. A run
        that is not saved prints it, unless the error's text says all."""
        from . import failure, runlog

        print(failure.report(exc, self.root), flush=True)
        trace, offered = failure.trace(exc), not failure.of(exc).expected
        if self.log is not None and self.folder is not None:
            if offered:
                print(f"full traceback: {self.folder / runlog.FILE}", flush=True)
            self.log.write(trace)
        elif offered:
            print(trace, file=sys.stderr, end="")
        self.end("failed", failure.summary(exc))

    def close(self) -> None:
        from .progress import PROGRESS_ENV

        os.environ.pop(PROGRESS_ENV, None)
        if self._logging is not None:
            self._logging.__exit__(None, None, None)
            self._logging = self.log = None


def say_local(root) -> None:
    """The first line of a run or lint: what this machine's local.yaml sets."""
    from . import local

    here = local.read(root)
    if here.options:
        print(f"local.yaml sets {', '.join(f'{k}={v}' for k, v in here.options.items())}")
    if here.runs:
        print(f"local.yaml puts the runs in {here.runs}")


def say_extends(decl) -> None:
    """The first lines of a run or lint about extends: the chain, and every file the project replaces or adds."""
    from . import extends

    for line in extends.report(decl.chain, decl.packages, decl.step_changes):
        print(line)
