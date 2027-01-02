"""The live screen: what a run shows on a terminal, redrawn in place from what its board knows (core.reporting.run_status).

    activitysim_mtc  base, 6 blocks, 3 at once                                    52s

    ✓  shared   4 steps, on 3 processes                                           17s
    ⠼  blocks   3 of 6 done  ━━━━━━━━━━━━━━━━━━━━╺━━━                  about 1m left
         b4  37/45  trip_destination    chunk 6 of 8      3s   0.39 GB
         b5  37/45  trip_destination    chunk 2 of 5      2s   0.39 GB
    ·  combine

    memory 1.2 of 13.6 GB   slowest so far: trip_destination 4.2 s

What the run prints while it is up (a step's own prints, a warning) goes above it, and to the run's log as ever; the last
screen stays when the run ends. Rich draws it, and is imported only here, when a run starts on a terminal: a file, a pipe,
`--verbose` and `-q` do without.
"""

from __future__ import annotations

import os
import sys
import time
from typing import TYPE_CHECKING, Any, TextIO

from ...machine.memory import own_bytes
from . import run_log
from .progress import span

if TYPE_CHECKING:
    from rich.console import Console, RenderableType
    from rich.table import Table
    from rich.text import Text

    from .run_status import Board, Phase

EVERY = 0.25  # seconds between two drawings
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
MARKS = {"done": "✓", "failed": "✗", "next": "·"}
PLAIN_SPIN, PLAIN_MARKS = "|/-\\", {"done": "+", "failed": "x", "next": "."}  # a terminal that is not UTF-8
BAR = 24  # characters


def wanted() -> bool:
    """Whether what the run prints goes to a terminal that can be drawn on."""
    return run_log.terminal().isatty() and os.environ.get("TERM") not in ("dumb", "unknown")


class Screen:
    """Draws the board every EVERY seconds until `stop`."""

    def __init__(self, board: Board) -> None:
        from rich.console import Console
        from rich.file_proxy import FileProxy
        from rich.live import Live

        self.set_up(board, Console(file=run_log.terminal(), highlight=False))
        self._before = _through(lambda stream: FileProxy(self.console, stream))
        self._live = Live(
            get_renderable=self.draw,
            console=self.console,
            refresh_per_second=1 / EVERY,
            redirect_stdout=False,  # done above, inside the Tee: the log gets what was printed, not how it is drawn
            redirect_stderr=False,
        )
        self._live.start(refresh=True)

    def set_up(self, board: Board, console: Console) -> None:
        self.board, self.console = board, console
        utf = console.encoding.lower().startswith("utf")
        self.spin, self.marks = (SPIN, MARKS) if utf else (PLAIN_SPIN, PLAIN_MARKS)
        self._wide = 20  # of the steps' names
        self._held: tuple[float, dict[str, float]] = (0.0, {})  # when the memory was read, and by which process

    def stop(self) -> None:
        try:
            self._live.stop()
        finally:
            for put, stream in self._before:
                put(stream)

    # ------------------------------------------------------------------------------------------------ the drawing
    def draw(self) -> RenderableType:
        from rich.console import Group
        from rich.text import Text

        board = self.board
        now = sorted(dict(board.now).items(), key=lambda x: (len(x[0]), x[0]))  # b2 before b10
        names = [p.name for p in [*board.past, board.phase_now] if p is not None] + list(board.ahead)
        wide = max((len(n) for n in names), default=0)
        room = max(self.console.size.height - 9 - len(board.ahead), 4)  # lines for the phases and the processes
        shown = now[: max(room - 3, 1)]
        past = board.past[-max(room - len(shown) - 2, 1) :]

        head = _grid(1, right=1)
        head.add_row(Text.assemble((board.title, "bold"), "  ", (board.about, "dim")), Text(span(board.spent), "bold"))
        phases = _grid(2, right=1)
        if len(past) < len(board.past):
            phases.add_row("", Text(f"{len(board.past) - len(past)} before", "dim"), "")
        for p in past:
            mark = Text(self.marks["failed"], "red") if p.failed else Text(self.marks["done"], "green")
            phases.add_row(mark, _named(p.name, wide, p.note), span(p.seconds))
        parts: list[RenderableType] = [Text(), head, Text(), phases]
        if board.phase_now is not None:
            phases.add_row(*self._current(board.phase_now, wide))
        if shown:
            parts.append(self._processes(shown, len(now)))
        if board.ahead:
            ahead = _grid(2, right=0)
            for name in board.ahead:
                ahead.add_row(Text(self.marks["next"], "dim"), Text(name, "dim"))
            parts.append(ahead)
        return Group(*parts, Text(), Text(self._foot(), "dim", no_wrap=True, overflow="ellipsis"))

    def _current(self, p: Phase, wide: int) -> tuple[Text, Table, Text]:
        from rich.progress_bar import ProgressBar
        from rich.text import Text

        spin = Text(self.spin[int(time.time() / EVERY) % len(self.spin)], "cyan")
        text = _grid(3, right=0)
        share = self.board.share()
        if p.blocks:
            note = f"{p.blocks[0]} of {p.blocks[1]} done"
        elif share is not None and p.steps is not None:
            note = f"{round(share * p.steps)} of {p.steps} steps"
        else:
            note = p.note
        if p.blocks is None and (p.steps or 0) < 2:
            share = None
        bar = "" if share is None else ProgressBar(total=1.0, completed=share, width=BAR, complete_style="cyan")
        text.add_row(Text(f"{p.name:<{wide}}", "bold", no_wrap=True), Text(note, no_wrap=True), bar)
        left = None if p.due is None else p.due - time.perf_counter()
        return (
            spin,
            text,
            Text(span(p.seconds)) if left is None or left < 60 else Text(f"about {round(left / 60)}m left", "cyan"),
        )

    def _processes(self, now: list, of: int) -> Table:
        from rich.table import Table
        from rich.text import Text

        held = self._memory()
        table = Table.grid(padding=(0, 2))
        table.add_column(width=2)
        table.add_column(no_wrap=True, style="cyan")
        table.add_column(no_wrap=True, justify="right", style="dim")
        self._wide = max(self._wide, *(len(at.name) for _, at in now))  # so that the columns stay put
        table.add_column(no_wrap=True, overflow="ellipsis", min_width=min(self._wide, self.console.width - 50))
        table.add_column(no_wrap=True, min_width=14, style="dim")
        table.add_column(no_wrap=True, justify="right", min_width=7)
        table.add_column(no_wrap=True, justify="right", min_width=8)
        for who, at in now:
            gb = held.get(who)
            table.add_row(
                *("", who, self.board.nth(who), at.name, at.chunked, span(time.time() - at.began)),
                "" if gb is None else f"{gb:.2f} GB",
            )
        if len(now) < of:
            table.add_row("", "", "", Text(f"and {of - len(now)} more", "dim"))
        return table

    def _memory(self) -> dict[str, float]:
        """GB held by each process that is in a step and by this one (""), read once a second."""
        if time.perf_counter() - self._held[0] > 1:
            pids = {who: at.pid for who, at in dict(self.board.now).items() if at.pid}
            pids.setdefault("", os.getpid())
            held = {who: own_bytes(pid) for who, pid in pids.items()}
            self._held = time.perf_counter(), {who: b / 1e9 for who, b in held.items() if b is not None}
        return self._held[1]

    def _foot(self) -> str:
        held, of, out = self._memory(), self.board.budget, []
        if held:
            out.append(f"memory {sum(held.values()):.1f}" + (" GB" if of is None else f" of {of:.1f} GB"))
        if self.board.slowest is not None:
            out.append("slowest so far: {} {:.1f} s".format(*self.board.slowest))
        return "   ".join(out)


def _grid(left: int, right: int) -> Table:
    """A borderless table: `left` columns and, at the far edge, `right` more."""
    from rich.table import Table

    table = Table.grid(padding=(0, 2), expand=right > 0)
    for k in range(left):
        last = k == left - 1 and right > 0
        table.add_column(no_wrap=True, overflow="ellipsis", ratio=1 if last else None)
    for _ in range(right):
        table.add_column(no_wrap=True, justify="right")
    return table


def _named(name: str, wide: int, note: str) -> Text:
    from rich.text import Text

    return Text.assemble(f"{name:<{wide}}  ", (note, "dim"))


def _through(wrap: Any) -> list[tuple[Any, TextIO]]:
    """Send what this process prints through `wrap(stream)`, inside the Tee that also writes it to the log. Returns how to
    put each stream back."""
    back: list[tuple[Any, TextIO]] = []
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        holder, attr = (stream, "stream") if isinstance(stream, run_log.Tee) else (sys, name)
        before = getattr(holder, attr)
        if not before.isatty():  # stderr sent to a file stays there
            continue
        back.append((lambda s, h=holder, a=attr: setattr(h, a, s), before))
        setattr(holder, attr, wrap(before))
    return back
