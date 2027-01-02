"""How far a run is, and what it says of it: `Board`, in the hub, and `Lines`, in each process of a run in blocks.

On a terminal the board is drawn as a screen (core.reporting.screen). Anywhere else a run in blocks says it in lines:

    -> blocks
    21:26:07  b5   24/42  trip_mode_choice                 96.3 s   3.55 GB  123 chunks
    21:26:40  blocks, 1m 46s: 4 of 16 done
              b6   24/42  trip_mode_choice                 1m 33s  chunk 118 of 123
              b7   11/42  workplace_location               12s
    block 5 of 16 done in 131.0 s, 3.61 GB peak; the other blocks need about 4m

A line for each phase and block, a line for a step that took over LONG seconds, and every `every` seconds what runs now
(`--heartbeat`). `--verbose` prints a line for every step. Whatever is not shown goes to the run's log
(core.reporting.run_log), which also has the whole table of the steps.

Each process tells the hub the step it starts and the chunk it is in (`progress.working`), over the pipe that brings its
result; `Board.tell` keeps the last word of each.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, TextIO

from . import colour, run_log
from .colour import mark
from .progress import HEARTBEAT, LONG, At, Heartbeat, clock, size, span

if TYPE_CHECKING:
    from ..packages.declarations import PackageDecl
    from .screen import Screen


@dataclass
class Phase:
    """A phase of a run in blocks, a pass of a loop or a package of a run in one piece."""

    name: str
    steps: int | None = None  # the steps each of its processes runs
    note: str = ""
    blocks: tuple[int, int] | None = None  # the blocks done, of how many
    began: float = field(default_factory=time.perf_counter)
    ended: float | None = None
    failed: bool = False
    due: float | None = None  # when the blocks are likely done (time.perf_counter)

    @property
    def seconds(self) -> float:
        return (self.ended or time.perf_counter()) - self.began


class Board:
    """The hub's: the phase that runs, its processes and the step each is in. `with board:` while the run goes, it says how
    far it is: on a terminal (`live`) as a screen drawn in place (core.reporting.screen), else as lines."""

    def __init__(
        self,
        show: bool = True,
        verbose: bool = False,
        every: float | None = None,
        live: bool = False,
        title: str = "",
        about: str = "",
        budget: float | None = None,
        ahead: Sequence[str] = (),
    ) -> None:
        self.show, self.verbose, self.live = show, verbose, live and show and not verbose
        self.every = HEARTBEAT if every is None else every
        self.title, self.about = title, about  # what heads the screen: the project, and how it runs
        self.budget = budget  # GB the run may use
        self.ahead = list(ahead)  # the phases to come
        self.past: list[Phase] = []
        self.phase_now: Phase | None = None
        self.now: dict[str, At] = {}  # the step each process is in
        self.began = False  # whether a step has started
        self.slowest: tuple[str, float] | None = None  # the step that took longest, and its seconds
        self._began = time.perf_counter()
        self._ended: float | None = None
        self._ran: dict[str, int] = {}  # the steps each has ended
        self._pass_from = 0  # where in `past` the phases of the pass that runs now start
        self._heart: Heartbeat | None = None
        self._screen: Screen | None = None

    def __enter__(self) -> Board:
        if self.live:
            from .screen import Screen

            self._screen = Screen(self)
        elif self.show and self.every > 0:
            self._heart = Heartbeat(self.every, self.beat)
        return self

    def __exit__(self, kind: type[BaseException] | None, *exc: object) -> None:
        self._close(failed=kind is not None)
        self._ended = time.perf_counter()
        self.now.clear()
        if self._heart is not None:
            self._heart.cancel()
        if self._screen is not None:
            self._screen.stop()

    @property
    def steps(self) -> int | None:
        """The steps each process of the phase runs."""
        return None if self.phase_now is None else self.phase_now.steps

    @property
    def spent(self) -> float:
        return (self._ended or time.perf_counter()) - self._began

    def say(self, line: str, detail: bool = False) -> None:
        """Print the line; one that is a `detail` goes to the log alone, unless the run is verbose. The screen shows what
        the lines say, so with one they all go to the log."""
        run_log.say(line, self.show and not self.live and (self.verbose or not detail))

    def phase(self, name: str, steps: int | None = None, note: str = "") -> None:
        """The run enters a phase, whose processes run `steps` steps each."""
        self._open(name, steps, note)
        self.say(f"{mark('strong', f'-> {name}')}{note}")

    def _open(self, name: str, steps: int | None, note: str) -> None:
        self._close()
        if name in self.ahead:
            self.ahead.remove(name)
        self.now, self._ran = {}, {}
        self.phase_now = Phase(name, steps, note.strip(" ,()"))

    def _close(self, failed: bool = False) -> None:
        p, self.phase_now = self.phase_now, None
        if p is None:
            return
        p.ended, p.failed = time.perf_counter(), failed
        done = f"{round((self.share_of(p) or 0) * p.steps)} of " if failed and p.steps else ""
        many = "" if p.steps is None else f"{done}{p.steps} step{'' if p.steps == 1 else 's'}"
        p.note = ", ".join(x for x in (f"{p.blocks[0]} of {p.blocks[1]} done" if p.blocks else many, p.note) if x)
        self.past.append(p)

    def loop_pass(self, name: str, done: str | None = None) -> None:
        """A pass of a loop begins, or has ended (done: what to say of it): one line in place of those of its phases."""
        self._close()
        if done is None:
            self._pass_from = len(self.past)
            return
        phases = self.past[self._pass_from :]
        if phases:
            self.past[self._pass_from :] = [Phase(name, None, done, None, phases[0].began, time.perf_counter())]
        self._pass_from = len(self.past)

    def tell(self, who: str, at: At | None) -> None:
        """Process `who` is in the step `at`, or has ended the one it was in."""
        if at is not None:
            self.now[who] = at
            self.began = True
            return
        was = self.now.pop(who, None)
        if was is not None:
            self._ran[who] = self._ran.get(who, 0) + 1
            took = time.time() - was.began
            if self.slowest is None or took > self.slowest[1]:
                self.slowest = was.name, took

    def tell_alone(self, at: At | None) -> None:
        """`tell` of a run in one piece, whose phases are its packages."""
        if at is not None and (self.phase_now is None or self.phase_now.name != at.package):
            self._open(at.package, at.total, "")
        if at is not None:
            self._ran[""] = at.number - 1
        self.tell("", at)

    def gone(self, who: str) -> None:
        """Process `who` has ended."""
        self.now.pop(who, None)
        self._ran.pop(who, None)

    def nth(self, who: str) -> str:
        """24/42: the step process `who` is in."""
        return _nth(self._ran.get(who, 0) + 1, self.steps)

    def share(self) -> float | None:
        """How much of the phase that runs is done, by its steps."""
        return None if self.phase_now is None else self.share_of(self.phase_now)

    def share_of(self, p: Phase) -> float | None:
        if not p.steps:
            return None
        done, of = p.blocks or (0, max(len(self.now), len(self._ran), 1))
        return min((done * p.steps + sum(dict(self._ran).values())) / (of * p.steps), 1.0)

    def beat(self) -> None:
        """Say how far the phase is: the blocks done, and the step each process is in."""
        p = self.phase_now
        if p is None:
            return
        done = "" if p.blocks is None else f": {p.blocks[0]} of {p.blocks[1]} done"
        lines = [f"{mark('quiet', clock())}  {p.name}, {span(p.seconds)}{done}"]
        now = sorted(dict(self.now).items(), key=lambda x: (len(x[0]), x[0]))  # b2 before b10
        wide = max((len(at.name) for _, at in now), default=0)
        for who, at in now:
            text = f"          {_who(who)}{self.nth(who)}  {at.name:<{wide}}  {span(time.time() - at.began):>7}  {at.chunked}"
            lines.append(mark("quiet", text.rstrip()))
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
            self._say(pkg, name, mark("bad", f"stopped after {seconds:.1f} s"))

    def _say(self, pkg: PackageDecl, name: str, text: str) -> None:
        wide = max(len(s.label) for s in pkg.steps)
        at = f"{clock()}  {_who(self.who)}{_nth(self._ran, self.steps)}"
        colour.show(f"{mark('quiet', at)}  {name:<{wide}}  {text}".rstrip(), self.out)


def _who(who: str) -> str:
    return f"{who:<3}  " if who else ""


def _nth(n: int, of: int | None) -> str:
    return f"{n}" if of is None else f"{n:>{len(str(of))}}/{of}"
