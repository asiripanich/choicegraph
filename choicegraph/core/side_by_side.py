"""Several runs of a project at once (`run --seeds N`, `run --scenario a,b`), as many as the memory budget and the
cores allow.

Each run is a process of its own. Another one starts only while the runs going and the next one, each at its
estimate, fit the budget (`--memory`, `memory:`, or the memory available). The estimate is core.parallel.budget's for a
run in one piece. Once a run has finished, the most that one of them really took replaces it, so a project the figures
misjudge is corrected after its first run. A project whose households can't be counted runs its first one alone.
When two do not fit, the runs go one after another, each with the whole budget and every core.

Runs at once share the cores evenly. What each prints goes to its own run.log; this process says when a run
starts and ends, and prints the last lines of one that failed.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from ..machine.spawn import python
from ..errors import SpecError
from .saved import runs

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
    code: int | None = None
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

    def how_many(self, left: int, measured_gb: float | None) -> int:
        if self.at_once is not None:
            return max(1, min(self.at_once, left))
        return fit(measured_gb or self.estimate_gb, self.budget_gb, self.cores, left)

    def share(self, at_once: int) -> list[str]:
        """The flags that give a run its part of the cores and of the memory. A run alone has them all."""
        if at_once == 1:
            return []
        out = ["--cores", str(max(1, self.cores // at_once))]
        if self.budget_gb is not None:  # never under its own estimate: it would then split itself into blocks
            out += ["--memory", f"{max(self.budget_gb / at_once, (self.estimate_gb or 0) * 1.05):.2f}"]
        return out


def _peak(folder: Path | None) -> float | None:
    if folder is None:
        return None
    try:
        return runs.read(folder).get("peak_gb")
    except (SpecError, ValueError):
        return None


def start(argv: list[str], out: IO[str] | None) -> subprocess.Popen:
    """`choicegraph ARGV` in a new process; out: a file for its console, instead of this process's."""
    return subprocess.Popen(
        python("-m", "choicegraph", *argv),
        stdout=out,
        stderr=None if out is None else subprocess.STDOUT,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )


def run_all(
    todo: list[Run],
    machine: Machine,
    *,
    began: Callable[[Run], None] = lambda run: None,
    ended: Callable[[Run], None] = lambda run: None,
    say: Callable[[str], None] = lambda line: print(line, flush=True),
) -> None:
    """Make every run, several at once when they fit, and fill in how each ended. began and ended are called as a
    run starts and ends. Ctrl-C reaches the runs too; this waits for them to write how they stopped."""
    waiting = list(todo)
    going: dict[subprocess.Popen, tuple[Run, float, IO[str] | None]] = {}
    measured: float | None = None
    planned = 0
    try:
        while waiting or going:
            many = machine.how_many(len(waiting) + len(going), measured)
            while waiting and len(going) < many:
                if going and any(console is None for *_, console in going.values()):
                    break  # the run going has this process's console, and every core: wait for it
                if many > 1 and many != planned:
                    say(_plan(machine, many, len(waiting) + len(going), measured))
                planned = many
                run = waiting.pop(0)
                say(f"== run {todo.index(run) + 1} of {len(todo)}: {run.what}")
                began(run)
                console: IO[str] | None = tempfile.TemporaryFile("w+") if many > 1 else None  # noqa: SIM115 -- closed when it ends
                argv = [*run.argv, *machine.share(many)]
                going[start(argv, console)] = (run, time.perf_counter(), console)
            done = [p for p in going if p.poll() is not None]
            if not done:
                time.sleep(0.05)
                continue
            for process in done:
                run, t, console = going.pop(process)
                run.code, run.seconds, run.peak_gb = process.returncode, time.perf_counter() - t, _peak(run.folder)
                measured = max(measured or 0, run.peak_gb) if run.peak_gb else measured
                if console is not None:
                    _tell(run, console, say)
                ended(run)
    except KeyboardInterrupt:
        for process in going:
            process.wait()
        raise


def _plan(machine: Machine, many: int, left: int, measured: float | None) -> str:
    if machine.at_once is not None:
        why = "--at-once"
    else:
        est, how = (measured, "at most, so far") if measured else (machine.estimate_gb, "estimated")
        why = f"{est:.1f} GB each {how}, in {machine.budget_gb:.1f} GB"
    return f"{many} runs at once ({why}), {max(1, machine.cores // many)} of {machine.cores} cores each; {left} to go"


def _tell(run: Run, console: IO[str], say: Callable[[str], None]) -> None:
    peak = f", {run.peak_gb:.1f} GB" if run.peak_gb else ""
    if run.code == 0:
        say(f"   {run.what}: finished in {run.seconds:.0f} s{peak}")
    else:
        console.seek(0)
        say(f"   {run.what}: failed (exit code {run.code}) after {run.seconds:.0f} s; the end of its console:")
        for line in console.read().splitlines()[-LAST_LINES:]:
            say(f"     {line}")
    console.close()
