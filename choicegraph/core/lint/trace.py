"""Where a column comes from and which steps use it: `choicegraph trace tours.cars`.

Worked out from what each step reads and writes (core.packages.depends), with no data loaded. A step that
adds rows to a table, or reads the whole table, meets every column of it and is listed as such.

    t = trace(describe("examples/mtc_small"), "tours.tour_mode", declarations)
    t.written   # the steps that write it, in run order
    t.read      # the steps that read it
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field

from ...errors import SpecError
from ..packages.decl import Declarations
from ..packages.depends import ALL
from ..reporting.colour import mark
from ..steps.step_checks import known
from .graph import SystemGraph


@dataclass
class Use:
    step: str  # package.label
    number: int  # its place in its package
    loop: str | None
    whole: bool  # through the whole table (rows added, or all columns read), not this column alone


@dataclass
class Trace:
    target: str
    written: list[Use] = field(default_factory=list)
    read: list[Use] = field(default_factory=list)
    derived: str | None = None  # the formula, for a column the table works out from others

    def to_json(self) -> dict:
        from dataclasses import asdict

        return asdict(self)


def parse(target: str) -> tuple[str, str]:
    where, dot, name = target.partition(".")
    if not dot or not name:
        raise SpecError(f"name a column as table.column (such as tours.tour_mode), not {target!r}")
    return where, name


def trace(g: SystemGraph, target: str, decl: Declarations) -> Trace:
    """The steps of the drawn project that write and read the column `target`. decl: the tables it declares."""
    where, name = parse(target)
    out = Trace(target)
    chooser = {e.dst: g.nodes[e.src].label for e in g.edges if e.kind == "chooser"}
    # a model's choices are the column of its chooser table that carries the model's name
    chosen = {(chooser[t.step], c) for t in g.touched for w, c in t.writes if w == "log" and t.step in chooser}
    choices = {c for table, c in chosen if table == where}
    named = {f"{table}.{c}" for table, c in chosen}
    for t in g.touched:
        n = g.nodes[t.step]
        for pairs, into in ((t.writes, out.written), (t.reads, out.read)):
            named |= {f"{w}.{c}" for w, c in pairs}
            by_name = (where, name) in pairs or (name in choices and ("log", name) in pairs)
            if by_name or (where, ALL) in pairs:
                into.append(Use(f"{t.package}.{n.label}", n.order or 0, t.loop, whole=not by_name))
    if where in decl.entities:
        out.derived = decl.entities[where].derived.get(name)
    columns = named | {f"{table}.{c}" for table in decl.entities for c in known(decl, {}, table)}
    if target not in columns:  # a step that takes the whole table would seem to use any name
        have = sorted(c for c in columns if not c.endswith(f".{ALL}"))
        table = difflib.get_close_matches(where, {c.partition(".")[0] for c in have}, n=1)
        mine = [c for c in have if table and c.startswith(f"{table[0]}.")]
        near = difflib.get_close_matches(f"{table[0]}.{name}", mine, n=3) if table else []
        hint = f"; did you mean {' or '.join(near)}?" if near else ""
        raise SpecError(f"no table declares {target} and no step names it{hint}")
    return out


def format_text(t: Trace) -> str:
    def rows(uses: list[Use]) -> list[str]:
        lines = []
        for u in uses:
            how = mark("quiet", " (the whole table)" if u.whole else "")
            loop = mark("quiet", f", in loop {u.loop}" if u.loop else "")
            lines.append(f"  {u.step}{how}{loop}")
        return lines or [f"  {mark('care', 'no step')}"]

    lines = [mark("strong", t.target)]
    if t.derived:
        lines.append(f"  worked out by the table as {t.derived}")
    lines += [mark("strong", "written by:"), *rows(t.written), mark("strong", "read by:"), *rows(t.read)]
    return "\n".join(lines)
