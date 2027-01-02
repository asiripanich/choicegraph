"""Several runs of a project at once (`run --seeds N`, `run --scenario a,b`, `study`), as many as the memory budget and
the cores allow: `run_each`, the command, works out which runs those are and keeps what their seeds share, `run_all`
makes them, also for a study (core.study).

Each run is a process of its own. Another one starts only while the runs going and the next one, each at its
estimate, fit the budget (`--memory`, `memory:`, or the memory available). The estimate is core.parallel.budget's for a
run in one piece. Once a run has finished, the most that one of them really took replaces it, so a project the figures
misjudge is corrected after its first run. A project whose households can't be counted runs its first one alone.
When two do not fit, the runs go one after another, each with the whole budget and every core.

Runs at once share the cores evenly. What each prints goes to its own run.log; this process says when a run
starts and ends, and prints the last lines of one that failed.

A scenario that starts from another one of them waits until that has ended: it takes the steps that it does not change from
that run (core.reused_steps), and its loop and its shadow prices start from what it ended on (core.saved.warm_start).
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from ..errors import SpecError
from ..machine import cores as _cores, interrupt
from ..machine.locks import lock_file
from ..machine.memory import parse_memory
from ..machine.start_process import python
from .check.graph import describe
from .parallel import budget
from .reporting.colour import mark, show
from .reporting.text_format import note
from .saved import odd_results, runs, seeds, study_runs, warm_start
from .saved.seeds import Record as SeedsRecord
from .settings.project_settings import ProjectDecl
from .settings.scenarios import is_path
from .start_run import (
    NotRun,
    base_folder,
    has_loop,
    option_pairs,
    package_list,
    parse_workers,
    refuse_unready,
    starts_warm,
)

SPARE = 0.9  # runs at once keep 10% of the budget spare: they reach their peaks at much the same steps
LAST_LINES = 15  # of the console of a run that failed


@dataclass
class Run:
    """One run to make: what the lines call it, its command line, and the folder it is saved to (None: not saved)."""

    what: str
    argv: list[str]
    folder: Path | None
    scenario: str | None = None  # of the project, None: as it is
    seed: int | None = None  # with --seeds: one of them
    after: Run | None = None  # one that comes before it, which must have ended
    code: int | None = None
    said: str = ""  # the last line of the console of one that failed
    seconds: float = 0.0
    peak_gb: float | None = None


def fit(estimate_gb: float | None, budget_gb: float | None, cores: int, left: int) -> int:
    """How many runs may go at once: 1 when the estimate or the budget is not known, or two do not fit."""
    if estimate_gb is None or budget_gb is None or estimate_gb <= 0:
        return 1
    return max(1, min(cores, left, int(SPARE * budget_gb / estimate_gb)))


@dataclass
class Machine:
    """What the runs share."""

    budget_gb: float | None
    cores: int
    estimate_gb: float | None  # of one run (None: not known until one has finished)
    at_once: int | None = None  # --at-once: this many, whatever the estimate says
    max_workers: int | None = None  # the tuned ceiling of blocks at once (budget.ceiling), which the runs share

    def how_many(self, left: int, measured_gb: float | None) -> int:
        if self.at_once is not None:
            return max(1, min(self.at_once, left))
        return fit(measured_gb or self.estimate_gb, self.budget_gb, self.cores, left)

    def environment(self, at_once: int) -> dict[str, str]:
        """The variables that give a run its part of the tuned ceiling, when there is one and it is not alone."""
        if at_once == 1 or self.max_workers is None:
            return {}
        return {budget.TUNED_ENV: str(max(1, self.max_workers // at_once))}

    def share(self, at_once: int) -> list[str]:
        """The flags that give a run its part of the cores and of the memory. A run alone has them all."""
        if at_once == 1:
            return []
        out = ["--cores", str(max(1, self.cores // at_once))]
        if self.budget_gb is not None:
            # never under its own estimate: it would then split itself into blocks
            out += ["--memory", f"{max(self.budget_gb / at_once, (self.estimate_gb or 0) * 1.05):.2f}"]
        return out


def _peak(folder: Path | None) -> float | None:
    if folder is None:
        return None
    try:
        return runs.read(folder).get("peak_gb")
    except (SpecError, ValueError):
        return None


def start(argv: list[str], out: IO[str] | None, env: dict[str, str] | None = None) -> subprocess.Popen:
    """`choicegraph ARGV` in a new process; out: a file for its console, instead of this process's."""
    return subprocess.Popen(
        python("-m", "choicegraph", *argv),
        stdout=out,
        stderr=None if out is None else subprocess.STDOUT,
        env={**os.environ, "PYTHONUNBUFFERED": "1", **({} if out is None else {"NO_COLOR": "1"}), **(env or {})},
    )


def quiet_run(decl: ProjectDecl, memory: str | None, cores: str | None, options: Iterable[str]) -> list[str]:
    """The command line of one of many runs, which prints nothing; `keeps` says its checkpoints. options: as --option has
    them."""
    out = ["run", str(decl.root), "--flow", decl.flow, "--quiet"]
    for flag, value in (("--memory", memory), ("--cores", cores)):
        out += [flag, str(value)] if value is not None else []
    for item in options:
        out += ["--option", item]
    return out


def keeps(others_start_from_it: bool) -> list[str]:
    """The checkpoints of one of many runs: after each stage where the others take steps from it (core.reused_steps), else none.
    A run that is asked for some runs every step itself, also those that it could take from the run of --base."""
    return ["--checkpoint", "stages" if others_start_from_it else "none"]


@contextlib.contextmanager
def alone(folder: Path, read: Callable[[Path], dict], command: str) -> Iterator[None]:
    """Hold the folder of a study or a batch: another command that writes it is refused, and one that was killed holds it no
    more. read: what the folder says of its runs."""

    def taken() -> None:
        raise NotRun(f"{folder} is being written by another `{command}`: wait for it")

    folder.parent.mkdir(parents=True, exist_ok=True)
    with lock_file(folder.with_name(f".{folder.name}.lock"), waiting=taken):
        if going := _still_going(folder, read):
            some = ", ".join(f"{name} ({process})" for name, process in going.items())
            raise NotRun(
                f"runs of a `{command}` that was killed are still going in {folder}: {some}; wait for them, or stop them. "
                "If one is not going any more, remove its folder"
            )
        yield


def _still_going(folder: Path, read: Callable[[Path], dict]) -> dict[str, str]:
    """The runs in the folder that a process still writes, and which one. Of one on another machine nobody can say
    here whether it still goes, so it counts."""
    out = {}
    try:
        there = read(folder)["runs"]
    except OSError:  # there is none yet, or another run
        return {}
    for name, run in there.items():
        where = study_runs.run_folder(folder, name)
        if run["status"] == "running" and runs.is_run(where):
            meta = runs.read(where)
            if runs.going(meta):
                away = meta.get("host") not in (None, runs.process()["host"])
                out[name] = f"process {meta['pid']}" + (f" on {meta['host']}" if away else "")
    return out


def run_all(
    todo: list[Run],
    machine: Machine,
    *,
    began: Callable[[Run], None] = lambda run: None,
    ended: Callable[[Run], None] = lambda run: None,
    say: Callable[[str], None] = show,
    brief: bool = False,
) -> None:
    """Make every run, several at once when they fit, and fill in how each ended. began and ended are called as a
    run starts and ends. brief: say only how many go at once and which failed, and print no run's console.

    When this stops itself, by Ctrl-C (which reaches the runs too) or an error, it waits for the runs still going, so
    that none writes to its folder afterwards. Told to end by another signal, which reached this process alone, it stops
    them first."""
    waiting = list(todo)
    going: dict[subprocess.Popen, tuple[Run, float, IO[str] | None]] = {}
    measured: float | None = None
    planned = 0
    try:
        while waiting or going:
            ready = [run for run in waiting if run.after is None or run.after.code is not None]
            many = machine.how_many(len(ready) + len(going), measured)
            while ready and len(going) < many:
                if going and any(console is None for *_, console in going.values()):
                    break  # the run going has this process's console, and every core: wait for it
                if many > 1 and many != planned:
                    say(_plan(machine, many, len(waiting) + len(going), measured))
                planned = many
                run = ready.pop(0)
                waiting.remove(run)
                if not brief:
                    say(mark("strong", f"== run {todo.index(run) + 1} of {len(todo)}: {run.what}"))
                began(run)
                apart = many > 1 or brief
                # closed when it ends
                console: IO[str] | None = tempfile.TemporaryFile("w+", encoding="utf-8") if apart else None
                argv = [*run.argv, *machine.share(many)]
                shared = {"env": env} if (env := machine.environment(many)) else {}
                with interrupt.held():  # a run that has started is one to wait for
                    going[start(argv, console, **shared)] = (run, time.perf_counter(), console)
            done = [p for p in going if p.poll() is not None]
            if not done:
                time.sleep(0.05)
                continue
            for process in done:
                run, t, console = going.pop(process)
                run.code, run.seconds, run.peak_gb = process.returncode, time.perf_counter() - t, _peak(run.folder)
                measured = max(measured or 0, run.peak_gb) if run.peak_gb else measured
                if console is not None:
                    _tell(run, console, say, brief)
                ended(run)
    except BaseException as why:
        _wait_for(list(going), why)
        raise


def _wait_for(going: list[subprocess.Popen], why: BaseException) -> None:
    """Wait for the runs that still go, also when this is stopped again, as the app does while a run takes long to stop."""
    for process in going if isinstance(why, interrupt.Ended) else ():
        process.terminate()
    try:
        for process in going:
            process.wait()
    except KeyboardInterrupt as again:
        _wait_for(going, again)


def _plan(machine: Machine, many: int, left: int, measured: float | None) -> str:
    if machine.at_once is not None:
        why = "--at-once"
    else:
        est, how = (measured, "at most, so far") if measured else (machine.estimate_gb, "estimated")
        why = f"{est:.1f} GB each {how}, in {machine.budget_gb:.1f} GB"
    return f"{many} runs at once ({why}), {max(1, machine.cores // many)} of {machine.cores} cores each; {left} to go"


def _tell(run: Run, console: IO[str], say: Callable[[str], None], brief: bool = False) -> None:
    peak = f", {run.peak_gb:.1f} GB" if run.peak_gb else ""
    if run.code == 0 and brief:
        pass
    elif run.code == 0:
        say(f"   {run.what}: {mark('good', 'finished')} in {run.seconds:.0f} s{peak}")
    else:
        console.seek(0)
        failed = mark("bad", f"failed (exit code {run.code})")
        say(f"   {run.what}: {failed} after {run.seconds:.0f} s; the end of its console:")
        lines = console.read().splitlines()
        for line in lines[-LAST_LINES:]:
            say(f"     {line}")
        run.said = next((line for line in reversed(lines) if line.strip()), "")
    console.close()


# --------------------------------------------------------------------------- scenarios and seeds
def listed(given: str) -> list[str]:
    """What --scenario names: one file, whose path may hold a comma, or the names between the commas. Not Path.is_file,
    which stops at a list longer than a file's name may be."""
    return [given] if os.path.isfile(given) else [n.strip() for n in given.split(",")]


def run_each(args) -> int:
    """`run --scenario a,b` and `run --seeds N`: each scenario with each seed in a process of its own, as many at
    once as fit the memory budget, else one after another (core.several_runs). A run that fails is reported and the
    others still run; the exit code is 1 when any failed. NotRun, before any starts, when one of them is refused."""
    names: list[str | None] = [args.scenario or None]
    if args.scenario:
        names = [*listed(args.scenario)]
    _refuse(args, names)
    base = None if args.base is None else base_folder(args.base, args.project)
    several = [_scenario(args, n) for n in names]  # a misspelt name stops the lot before anything runs
    several.sort(key=lambda s: len(s.starts_from))  # one that others start from goes before them
    todo = [run for s in several for run in _runs(args, s)]
    of = {s.name: s for s in several}
    if base is None and not args.cold:
        _in_turn(several, todo, takes_steps=args.checkpoint in (None, "none"))
    alone = args.blocks is not None or args.workers is not None  # its own blocks or workers: one run at a time
    options = option_pairs(args.option, "--option")
    machine = machine_for([s.decl for s in several], options, args.memory, args.at_once, alone)
    if args.seeds is not None:  # last: nothing after this refuses the runs
        _set_aside(args, several)

    def began(run: Run) -> None:
        s = of[run.scenario]
        if s.seeds and s.record is None:
            name = None if s.decl.scenario is None else s.decl.scenario.name
            s.record = seeds.Record(s.folder, s.decl.root, s.folder.name, name, s.seeds)

    def ended(run: Run) -> None:
        record = of[run.scenario].record
        if record is not None and run.seed is not None:
            record.add(run.seed, "finished" if run.code == 0 else "failed")

    t = time.perf_counter()
    try:
        run_all(todo, machine, began=began, ended=ended)
    except BaseException:
        for s in several:
            if s.record is not None and "pid" in s.record.meta:
                s.record.end("stopped")
        raise
    finally:
        _settle_seeds(several)
    show(mark("strong", f"== {len(todo)} runs in {time.perf_counter() - t:.0f} s:"))
    for run in todo:
        ok = mark("good", "finished") if run.code == 0 else mark("bad", f"failed (exit code {run.code})")
        show(f"  {run.what}: {ok} in {run.seconds:.0f} s, {run.folder or 'not saved'}")
        for found in odd_results.findings(run.folder) if run.code == 0 and run.folder else ():
            show(f"    {note(found.text, 'warning')}")
    if args.seeds is not None and args.scenario:
        _say_base_seeds(several, base)
    return 0 if all(run.code == 0 for run in todo) else 1


@dataclass
class _Scenario:
    """One of the scenarios of `run_each`."""

    name: str | None  # as --scenario had it; None: the project as it is
    decl: ProjectDecl
    folder: Path  # of its run, or of the runs of its seeds
    seeds: list[int]  # with --seeds
    replaced: runs.Replaced | None = None  # the runs that those of its seeds replace
    record: SeedsRecord | None = None  # its seeds.json, once the first of them starts

    @property
    def starts_from(self) -> list[str]:
        """The names of the scenarios that it starts from, the nearest first."""
        return [] if self.decl.scenario is None else self.decl.scenario.below


def _refuse(args, names: list[str | None]) -> None:
    """What cannot go with several runs."""
    if args.scenario and (any(not n for n in names) or len(set(names)) < len(names)):
        raise NotRun(f"--scenario {args.scenario}: name each scenario once, separated by commas (a,b)")
    if len(names) > 1 and any(is_path(n) for n in names if n):
        raise NotRun(
            f"--scenario {args.scenario}: a list names files of scenarios/; run a scenario given by its path alone"
        )
    several = "several scenarios" if len(names) > 1 else "--seeds"
    wrong = [("--out", args.out), ("--until", args.until), ("--name", args.name if len(names) > 1 else None)]
    given = [flag for flag, value in wrong if value]
    if given:
        where = "runs/<its name>" if len(names) > 1 else "runs/NAME/seed_K"
        raise NotRun(
            f"{', '.join(given)} cannot go with {several}: each is saved to {where}, "
            f"so run them one by one to {'name them' if '--name' in given else 'do that'}"
        )
    try:
        parse_workers(args.workers)
    except SpecError as exc:
        raise NotRun(str(exc)) from None
    if args.blocks is not None and args.blocks < 1:
        raise NotRun("--blocks is at least 1")
    if args.at_once is not None and args.at_once < 1:
        raise NotRun("--at-once is at least 1")
    if args.seeds is not None and (args.seeds < 1 or args.no_save):
        why = "is at least 1" if args.seeds < 1 else "needs the runs saved, so it cannot go with --no-save"
        raise NotRun(f"--seeds {args.seeds}: --seeds {why}")


def _scenario(args, name: str | None) -> _Scenario:
    decl = ProjectDecl.load(args.project, flow=args.flow, scenario=name, seed=args.seed)
    folder = runs.run_folder(decl.root, runs.saved_as(decl, args.name))
    return _Scenario(name, decl, folder, list(range(decl.seed, decl.seed + (args.seeds or 0))))


def _runs(args, s: _Scenario) -> list[Run]:
    """The run of a scenario, or one for each of its seeds."""
    argv = _without(args.argv, "--scenario", "--seeds", "--seed", "--name", "--at-once")
    argv += ["--scenario", s.name] if s.name else []
    if args.seeds is None:
        return [Run(f"scenario {s.name}", [*argv, *_seed(args.seed)], None if args.no_save else s.folder, s.name)]
    out = []
    for k in s.seeds:
        folder = seeds.folder_of(s.folder, k)
        out.append(Run(f"{s.folder.name}, seed {k}", [*argv, *_seed(k), "--out", str(folder)], folder, s.name, k))
    return out


def _in_turn(several: list[_Scenario], todo: list[Run], takes_steps: bool) -> None:
    """Let the run of a scenario wait for the one with its seed of the nearest scenario that it starts from: it takes steps
    from that run (core.reused_steps), and starts from what it ended on. takes_steps: not with --checkpoint, which makes every step
    run: only what starts from another run's road times or shadow prices waits then."""
    names, made = {s.name for s in several}, {(run.scenario, run.seed): run for run in todo}
    for s in several:
        before = next((name for name in s.starts_from if name in names), None)
        if before is not None and (takes_steps or starts_warm(s.decl)):
            for run in (run for run in todo if run.scenario == s.name):
                run.after = made[before, run.seed]


def _set_aside(args, several: list[_Scenario]) -> None:
    """Make room for the runs of the seeds, once check has found no problem in any scenario."""
    for s in several:
        options = option_pairs(args.option, "--option")
        graph = describe(args.project, package_list(args.packages), options, flow=args.flow, scenario=s.name)
        if graph.problems:
            raise NotRun("check found problems, so nothing was run:", graph.problems)
        refuse_unready(graph)
    for s, replaced in zip(several, runs.prepare_each([s.folder for s in several])):
        s.replaced = replaced
        if s.replaced is not None:
            show(s.replaced.note)


def _settle_seeds(several: list[_Scenario]) -> None:
    """`Saved.end`, for the runs of several seeds that the new ones replace."""
    for old in (s.replaced for s in several):
        if old is None:
            continue
        ended = seeds.run_metas(old.folder).values()
        if all(m.get("no_step") for m in ended):
            old.put_back()
            show(f"no step ran, so {old.folder} is left as it was")
        elif seeds.read(old.folder)["status"] == "finished":
            old.delete()
        elif said := old.after_a_failure():
            show(said)


def _say_base_seeds(several: list[_Scenario], base: Path | None) -> None:
    """Whether the run that each scenario is compared with has every seed of it, as `choicegraph compare` needs. base: the one
    --base gives."""
    for folder in dict.fromkeys(base or warm_start.base_run(s.decl) for s in several):
        have = set(seeds.finished(folder)) if seeds.is_seeds(folder) else set()
        if not {k for s in several for k in s.seeds} <= have:
            own = base is None and folder.name == warm_start.bases(several[0].decl)[-1]
            how = "run the same --seeds without --scenario" if own else "run it with the same --seeds"
            lacks = mark("care", f"{folder} was not run with these seeds")
            show(f"{lacks}; choicegraph compare needs it: {how}")


def machine_for(
    decls: list[ProjectDecl], options: dict, memory: str | None, at_once: int | None, alone: bool = False
) -> Machine:
    """The memory and the cores that several runs share, and what one of them is estimated to take. memory, at_once:
    --memory and --at-once, None when not given. alone: each run has the machine to itself, unless --at-once is given."""
    limit = budget.settle(parse_memory(memory, "--memory"), decls[0])
    highest = budget.ceiling(*decls[0].tuned)[0]
    budget_gb = None if limit is None else limit.gb
    if at_once is None and alone:
        return Machine(budget_gb, _cores.available(), None, 1, max_workers=highest)
    counts = [budget.count_households(d, options) for d in decls]
    known = []
    for n, d in zip(counts, decls):
        if n is not None:
            with budget.keeping(budget.kept_skims_gb(d, options)):
                known.append(budget.one_piece_gb(n, loop=has_loop(d)))
    estimate = max(known) if len(known) == len(decls) else None
    return Machine(budget_gb, _cores.available(), estimate, at_once, max_workers=highest)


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
