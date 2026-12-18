"""Where a column comes from and which steps use it: `choicegraph trace PROJECT tours.cars`.

Worked out from what each step reads and writes (core.depends), with no data loaded. A step that
adds rows to a table, or reads the whole table, meets every column of it and is listed as such.

    t = trace(describe("examples/mtc_small"), "tours.tour_mode")
    t.written   # the steps that write it, in run order
    t.read      # the steps that read it
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field

from ..spec import SpecError
from .depends import ALL
from .graph import SystemGraph


@dataclass
class Use:
    step: str  # node id
    package: str
    name: str  # the step's label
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
        raise SpecError(f"trace: name a column as table.column (such as tours.tour_mode), not {target!r}")
    return where, name


def trace(g: SystemGraph, target: str, derived: dict[str, dict[str, str]] | None = None) -> Trace:
    where, name = parse(target)
    out = Trace(target)
    known: set[str] = set()
    chooser = {e.dst: e.src.removeprefix("e:") for e in g.edges if e.kind == "chooser"}
    # a model's choices are the column of its chooser table that carries the model's name
    choices = {c for t in g.touched for w, c in t.writes if w == "log" and chooser.get(t.step) == where}
    for t in g.touched:
        n = g.nodes[t.step]
        number = n.order or 0
        for pairs, into in ((t.writes, out.written), (t.reads, out.read)):
            for w, c in pairs:
                known.add(f"{w}.{c}")
                if w == "log" and c in choices:
                    known.add(f"{where}.{c}")
                    w = where if c == name else w
                if w == where and c in (name, ALL):
                    into.append(Use(t.step, t.package, n.label, number, t.loop, c == ALL))
                    break
    if derived and name in derived.get(where, {}):
        out.derived = derived[where][name]
    columns = known | {f"{e}.{c}" for e, cols in (derived or {}).items() for c in cols}
    if not out.written and not out.read and out.derived is None and target not in columns:
        near = difflib.get_close_matches(target, sorted(c for c in columns if not c.endswith(f".{ALL}")), n=5)
        hint = f"; did you mean {', '.join(near)}?" if near else ""
        raise SpecError(f"trace: no step reads or writes {target}{hint}")
    return out


def format_text(t: Trace) -> str:
    def rows(uses: list[Use]) -> list[str]:
        lines = []
        for u in uses:
            how = " (the whole table)" if u.whole else ""
            loop = f", in loop {u.loop}" if u.loop else ""
            lines.append(f"  {u.package}.{u.name}{how}{loop}")
        return lines or ["  no step"]

    lines = [t.target]
    if t.derived:
        lines.append(f"  worked out by the table as {t.derived}")
    lines += ["written by:", *rows(t.written), "read by:", *rows(t.read)]
    return "\n".join(lines)
