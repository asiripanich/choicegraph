"""What a run in blocks says on the console: `Board`, in the hub, and `Lines`, in each process it starts.

    -> blocks
    21:26:07  b5   24/42  trip_mode_choice                 96.3 s   3.55 GB  123 chunks
    21:26:40  blocks, 1m 46s: 4 of 16 done
              b6   24/42  trip_mode_choice                 1m 33s  chunk 118 of 123
              b7   11/42  workplace_location               12s
    block 5 of 16 done in 131.0 s, 3.61 GB peak; the other blocks need about 4m

A line for each phase and block, a line for a step that took over LONG seconds, and every `every` seconds what runs now
(`--heartbeat`). `--verbose` prints a line for every step. Whatever is not shown goes to the run's log (core.runlog), which
also has the whole table of the steps.

Each process tells the hub the step it starts and the chunk it is in (`progress.working`), over the pipe that brings its
result; `Board.tell` keeps the last word of each.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, TextIO

from . import runlog
from .progress import HEARTBEAT, At, Heartbeat, clock, size, span

if TYPE_CHECKING:
    from .decl import PackageDecl

LONG = 10.0  # seconds a step takes before it is worth a line of its own


class Board:
    """The hub's: the phase that runs, its processes and the step each is in."""

    def __init__(self, show: bool = True, verbose: bool = False, every: float | None = None) -> None:
        self.show, self.verbose = show, verbose
        self.every = HEARTBEAT if every is None else every
        self.name = ""  # the phase that runs now
        self.steps: int | None = None  # the steps each of its processes runs
        self.blocks: tuple[int, int] | None = None  # the blocks done, of how many
        self._began = time.perf_counter()
        self._now: dict[str, At] = {}  # the step each process is in
        self._ran: dict[str, int] = {}  # the steps each has ended
        self._heart: Heartbeat | None = None

    def start(self) -> None:
        """Say every now and then how far the run is, until `stop`."""
        if self.show and self.every > 0:
            self._heart = Heartbeat(self.every, self.beat)

    def stop(self) -> None:
        if self._heart is not None:
            self._heart.cancel()

    def say(self, line: str, detail: bool = False) -> None:
        """Print the line; one that is a `detail` goes to the log alone, unless the run is verbose."""
        runlog.say(line, self.show and (self.verbose or not detail))

    def phase(self, name: str, steps: int | None = None, note: str = "") -> None:
        """The run enters a phase, whose processes run `steps` steps each."""
        self.name, self.steps, self.blocks = name, steps, None
        self._began = time.perf_counter()
        self._now, self._ran = {}, {}
        self.say(f"-> {name}{note}")

    def tell(self, who: str, at: At | None) -> None:
        """Process `who` is in the step `at`, or has ended the one it was in."""
        if at is not None:
            self._now[who] = at
        elif self._now.pop(who, None) is not None:
            self._ran[who] = self._ran.get(who, 0) + 1

    def gone(self, who: str) -> None:
        """Process `who` has ended."""
        self._now.pop(who, None)
        self._ran.pop(who, None)

    def beat(self) -> None:
        """Say how far the phase is: the blocks done, and the step each process is in."""
        done = "" if self.blocks is None else f": {self.blocks[0]} of {self.blocks[1]} done"
        lines = [f"{clock()}  {self.name}, {span(time.perf_counter() - self._began)}{done}"]
        now = sorted(self._now.items(), key=lambda x: (len(x[0]), x[0]))  # b2 before b10
        wide = max((len(at.name) for _, at in now), default=0)
        for who, at in now:
            step = _nth(self._ran.get(who, 0) + 1, self.steps)
            text = f"          {_who(who)}{step}  {at.name:<{wide}}  {span(time.time() - at.began):>7}  {at.chunked}"
            lines.append(text.rstrip())
        self.say("\n".join(lines))


class Lines:
    """A process's: a line as each of its steps ends, `21:26:07  b5  24/42  trip_mode_choice  96.3 s  3.55 GB  123 chunks`:
    every step when the run is verbose, else those that took over LONG seconds."""

    def __init__(self, out: TextIO, who: str, steps: int | None, verbose: bool) -> None:
        self.out, self.who, self.steps, self.verbose = out, who, steps, verbose
        self._ran = 0

    def ended(self, pkg: PackageDecl, name: str, seconds: float, held: float | None, chunks: int | None) -> None:
        self._ran += 1
        if self.verbose or seconds >= LONG:
            many = "" if chunks is None else f"{chunks:,} chunks"
            self._say(pkg, name, f"{seconds:7.1f} s  {size(held)}  {many}")

    def stopped(self, pkg: PackageDecl, name: str, seconds: float) -> None:
        self._ran += 1
        if self.verbose:
            self._say(pkg, name, f"stopped after {seconds:.1f} s")

    def _say(self, pkg: PackageDecl, name: str, text: str) -> None:
        wide = max(len(s.label) for s in pkg.steps)
        line = f"{clock()}  {_who(self.who)}{_nth(self._ran, self.steps)}  {name:<{wide}}  {text}"
        print(line.rstrip(), file=self.out, flush=True)


def _who(who: str) -> str:
    return f"{who:<3}  " if who else ""


def _nth(n: int, of: int | None) -> str:
    return f"{n}" if of is None else f"{n:>{len(str(of))}}/{of}"
