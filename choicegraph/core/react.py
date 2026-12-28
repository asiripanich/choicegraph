"""`choicegraph react`: how strongly the model reacts to small changes, beside what is known from real life.

    reactions.yaml ── a test ──> a run with the base's draws, that changes only this
                                          │
    elasticity = ln(result after / before) / ln(by), with its range of chance
                                          │
                     beside the published range that the test names, if it has one

Every test of reactions.yaml (core.settings.reactions) is a run of a batch beside the base run (core.batch), in
runs/BASE-reactions/, and is made once. The ranges and what is looked at are read from the file as it is now, so to change
those runs nothing. The answer says inside or outside the range, never right or wrong: a range is what was seen in some
places and years, and a model of another place may well be outside it.

All of a run is chosen again, from the first step on. Where homes, workplaces or cars are among it (`chosen_again`), what it
says is of the long run.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..errors import SpecError
from . import batch
from .batch import Asked, asked
from .dashboard.board import Board
from .dashboard.rows import Measured, Shown, measured, plain
from .launch import NotRun
from .panels.index import Table
from .reporting.colour import mark, show
from .saved import batches, runs
from .settings import reactions, segments
from .settings.project_decl import ProjectDecl
from .settings.reactions import Reaction, Result
from .steps.steps import ModelStep
from .study_plan import held

KIND = "react"
INSIDE, OUTSIDE = "inside", "outside"


def called(base: Path) -> str:
    """The name of the batch of a base run."""
    return f"{base.name}-reactions"


# --------------------------------------------------------------------------- the runs
def changes(test: Reaction, decl: ProjectDecl) -> dict[str, Any]:
    """What the scenario of a test says."""
    out: dict[str, Any] = {}
    if test.constants:
        out["constants"] = test.new_constants(decl.constants)
    if test.skims:
        out["skims"] = {"times": _scaled(test, decl)}
    return out


def _scaled(test: Reaction, decl: ProjectDecl) -> dict[str, float]:
    """times: of the run. A skim that the project reads times a number already is read times both."""
    mine = dict.fromkeys(test.skims, test.by)
    if decl.scaling is None:
        return mine
    names = held(decl)
    if names is None:
        raise SpecError(f"{test.name}: the skim store is not made yet: run the project first")
    before = decl.scaling.of(names)
    own = type(decl.scaling)(mine, f"{test.at}: {test.name}").of(names)
    return {n: before.get(n, 1.0) * own.get(n, 1.0) for n in sorted({*before, *own})}


def _asked(tests: Mapping[str, Reaction], decl: ProjectDecl) -> tuple[list[Asked], dict[str, str]]:
    """The runs of the tests, and why a test has none."""
    todo, cannot = [], dict[str, str]()
    for name, test in tests.items():
        try:
            one = asked(name, changes(test, decl), test.title)
            batch.try_out(one, decl)
        except SpecError as exc:
            cannot[name] = _in_short(exc)
        else:
            todo.append(one)
    return todo, cannot


def _in_short(exc: SpecError) -> str:
    """The message without the scratch file that the test was tried in."""
    return re.sub(r"^(\S+: )*(?:\S*\.yaml(?::\d+)?: )+", "", str(exc).splitlines()[0])


def run(args) -> int:
    """The command: make the runs that are not there, and print the table. The exit code is 1 when a run failed."""
    decl, base = batch.base_of(args.project, args.base, args.flow)
    tests = _wanted(decl, args.test)
    todo, cannot = _asked(tests, decl)
    if args.plan:
        there, why = batch.standing(args.project, todo, kind=KIND, name=called(base), base=base)
        for test in tests.values():
            state = "is there" if there.get(test.name) else "is to be made"
            show(f"{mark('strong', test.name)}: {test.title}; {cannot.get(test.name) or f'its run {state}'}")
        show("nothing was run (--plan)" + (f"; {why}" if why else ""))
        return 0
    chosen = segments.one(decl.chain, args.segment) if args.segment is not None else None
    opened = batch.Batch.open(
        args.project,
        kind=KIND,
        name=called(base),
        base=base,
        memory=args.memory,
        cores=args.cores,
        at_once=args.at_once,
        again=args.again,
    )
    with opened as b:
        made = b.make(todo)
        failed = {name: b.why(name) for name, folder in made.items() if folder is None}
    said = answer(decl.root, base, {} if chosen is None else chosen.filters, only=list(tests))
    show("\n".join(["", *lines(said, chosen.name if chosen is not None else None)]))
    for name, why in failed.items():
        show(f"{mark('bad', name)}: its run failed: {why}")
    for name, why in cannot.items():
        show(f"{mark('bad', name)}: no run can be made: {why}")
    return int(bool(failed or cannot))


def _wanted(decl: ProjectDecl, names: Sequence[str] | None) -> dict[str, Reaction]:
    tests = reactions.read(decl.chain)
    if not tests:
        raise NotRun(f"the project has no {reactions.FILE}: write a test in it, or see docs/reactions.md")
    if lacks := [n for n in names or () if n not in tests]:
        raise NotRun(f"{reactions.FILE} has no test {lacks[0]!r}; it has {', '.join(tests)}")
    return {n: t for n, t in tests.items() if not names or n in names}


# --------------------------------------------------------------------------- what they say
@dataclass(frozen=True)
class Strength:
    """How strongly a result reacts."""

    elasticity: float
    low: float | None  # its range of chance; None where the run can't tell
    high: float | None

    @classmethod
    def of(cls, m: Measured, by: float) -> Strength:
        if not (m.base > 0 and m.value > 0):
            raise SpecError("the result is 0 before or after the change, so it has no elasticity")
        ratio, step = m.value / m.base, math.log(by)
        moved = None
        if m.base_lots is not None and m.value_lots is not None:
            moved = np.asarray((m.value_lots - ratio * m.base_lots) / m.base / (ratio * step))
        number = math.log(ratio) / step
        ends = Measured.range_of(number, moved)
        return cls(number, *(ends or (None, None)))


def answer(
    project: str | Path,
    base: str | Path | None = None,
    filters: Mapping[str, str] | None = None,
    only: Collection[str] | None = None,
    board: Callable[[Path], Board] = batch.board_of,
) -> dict[str, Any]:
    """What the runs that are there say, for the command and the app:

    base, folder     the base run, and the batch
    cannot           why no run can be made beside it now; empty when all is well. What was made before is said all the same
    changed          why the runs from before would all be made again; empty when they would not
    chosen_again     the models that a run chooses again, in their order
    tests            [{name, title, by, constants, skims, share, of: what the constants were and are, made, why,
                     reacts: [{name, title, summary, rows, range, range_for, source, link, note,
                               before, after, elasticity, low, high, verdict, why}]}]

    board: what reads the runs of the batch, which the app keeps from one question to the next.
    verdict: inside or outside the range; None without one, or when the range is for a part of the constants and share: does
    not say how large it is."""
    decl, base_folder, cannot = _base(project, base)
    tests = {n: t for n, t in reactions.read(decl.chain).items() if only is None or n in only}
    todo, wrong = _asked(tests, decl)
    folder = runs.run_folder(decl.root, called(base_folder))
    there: dict[str, Path | None] = {}
    changed = ""
    if runs.is_run(base_folder):
        there, changed = batch.found(decl, base_folder, todo, kind=KIND, name=folder.name, own=True)
    meta = batches.read(folder)["runs"] if batches.is_batch(folder) else {}
    shown = _look([n for n, at in there.items() if at is not None], filters, lambda: board(folder))
    out = []
    for name, test in tests.items():
        why = wrong.get(name) or ("" if there.get(name) else str((meta.get(name) or {}).get("message") or ""))
        reacts = [_reacts(test, one, shown.get(name)) for one in test.reacts]
        out.append(
            {
                "name": name,
                "title": test.title,
                "by": test.by,
                "constants": test.constants,
                "skims": test.skims,
                "share": test.share,
                "of": _before_after(test, decl),
                "made": there.get(name) is not None,
                "why": why.splitlines()[0] if why else "",
                "reacts": reacts,
            }
        )
    again = [s.label for n in decl.packages for s in decl.load_package(n).steps if isinstance(s, ModelStep)]
    return {
        "base": base_folder.name,
        "folder": folder.name,
        "cannot": cannot,
        "changed": changed,
        "chosen_again": again,
        "tests": out,
    }


def _base(project: str | Path, base: str | Path | None) -> tuple[ProjectDecl, Path, str]:
    try:
        return *batch.base_of(project, base), ""
    except NotRun as exc:
        decl = ProjectDecl.load(project)
        folder = runs.resolve_run(base, decl.root) if base is not None else runs.run_folder(decl.root, "base")
        return decl, folder, str(exc)


def _before_after(test: Reaction, decl: ProjectDecl) -> list[list]:
    try:
        new = test.new_constants(decl.constants)
    except SpecError:
        return []
    return [[n, decl.constants.values[n], new[n]] for n in new if not isinstance(new[n], dict)]


def _look(
    names: list[str], filters: Mapping[str, str] | None, opened: Callable[[], Board]
) -> dict[str, dict[str, Shown] | str]:
    """run -> panel -> the tables of the run beside those it is measured from; or why the run can't be read. An error when that is
    because of the filters: a run of a batch has kept what everyone did, and each segment that was saved before it."""
    if not names:
        return {}
    board = opened()
    out: dict[str, dict[str, Shown] | str] = {}
    for name in names:
        view = board.look(batches.START, [name], filters)
        if name in view.beside:
            out[name] = {s.panel.name: s for s in view.shown}
            continue
        why = str(view.said["cannot"].get(name) or view.said["refused"].get(name) or "")
        if filters:
            raise SpecError(why)
        out[name] = why
    return out


def _reacts(test: Reaction, one: Result, shown: Mapping[str, Shown] | str | None) -> dict[str, Any]:
    said: dict[str, Any] = {
        "name": one.name,
        "title": one.title,
        "summary": one.summary,
        "rows": one.rows,
        "range": list(one.range) if one.range else None,
        "range_for": one.range_for,
        "source": one.source,
        "link": one.link,
        "note": one.note,
        **dict.fromkeys(("before", "after", "elasticity", "low", "high", "verdict")),
        "why": "",
    }
    if shown is None:
        return said
    if isinstance(shown, str):
        return {**said, "why": shown}
    try:
        m = _measured(one, shown)
        s = Strength.of(m, test.by)
    except SpecError as exc:
        return {**said, "why": str(exc)}
    comparable = one.range is not None and not (one.range_for and test.constants and test.share is None)
    verdict = None
    if one.range is not None and comparable:
        verdict = INSIDE if one.range[0] <= s.elasticity <= one.range[1] else OUTSIDE
    return {
        **said,
        "before": m.base,
        "after": m.value,
        "elasticity": s.elasticity,
        "low": s.low,
        "high": s.high,
        "verdict": verdict,
    }


def _measured(one: Result, shown: Mapping[str, Shown]) -> Measured:
    if one.summary not in shown:
        raise SpecError(f"the runs have no table {one.summary}")
    s = shown[one.summary]
    was, now = s.columns[0].pairs[0]
    tables = [t for t in (was, now) if t is not None]
    value = one.value
    if value is None and tables and {"count", "share"} <= set(tables[0].frame.columns):
        value = "count"  # how many, not how large a part
    return measured(was, now, s.panel, _keys(one, s, tables), value)


def _keys(one: Result, shown: Shown, tables: Sequence[Table]) -> list[list]:
    """The keys of the rows that a result adds up."""
    named = shown.keys
    rows = {tuple(plain(x) for x in row): row for t in tables for row in t.frame.select(named).rows()} if named else {}
    if one.rows is None:
        return [list(k) for k in rows] if named else [[]]
    if not named:
        raise SpecError(f"{one.summary} is one number: leave out rows:")
    share_of = shown.panel.summary.share_of
    of = one.rows if isinstance(one.rows, dict) else {share_of if share_of in named else named[-1]: one.rows}
    if lacks := [c for c in of if c not in named]:
        raise SpecError(f"{one.summary} has no column {lacks[0]!r}; its rows are by {', '.join(named)}")
    groups = shown.panel.groups
    out = []
    for key, raw in rows.items():
        its = dict(zip(named, zip(key, raw, strict=True), strict=True))
        if all(its[c][0] in wanted or groups.get(its[c][1]) in wanted for c, wanted in of.items()):
            out.append(list(key))
    if not out:
        raise SpecError(f"{one.summary} has no such row: {', '.join(str(x) for wanted in of.values() for x in wanted)}")
    return out


# --------------------------------------------------------------------------- the table of the command
def number(x: float) -> str:
    return f"{x:+.2f}".replace("+0.00", "0.00").replace("-0.00", "0.00")


def lines(said: Mapping[str, Any], segment: str | None = None) -> list[str]:
    """The answer as `choicegraph react` prints it."""
    rows = [("when", "what reacts", "elasticity", "by chance", "in real life", "")]
    notes: list[str] = []
    for test in said["tests"]:
        first = test["title"]
        for one in test["reacts"]:
            real = f"{number(one['range'][0])} to {number(one['range'][1])}" if one["range"] else "no range"
            if one["elasticity"] is None:
                rows.append((first, one["title"], "-", "", real, one["why"] or test["why"] or "not run"))
            else:
                chance = "" if one["low"] is None else f"{number(one['low'])} to {number(one['high'])}"
                word = one["verdict"] or ""
                if one["range"] and not word:
                    word = f"range is for {one['range_for']}"
                    notes.append(
                        f"{test['name']}: the range is about {one['range_for']} alone; say in {reactions.FILE} which part "
                        f"of {' and '.join(test['constants'])} that is, as {test['name']}: {{share: 0.6}}"
                    )
                rows.append((first, one["title"], number(one["elasticity"]), chance, real, word))
            first = ""
    wide = [max(len(r[i]) for r in rows) for i in range(5)]
    out = [f"how the model reacts, beside the run {said['base']}" + (f", for {segment}" if segment else "")]
    for i, r in enumerate(rows):
        line = "  ".join(f"{c:<{w}}" if j < 2 else f"{c:>{w}}" for j, (c, w) in enumerate(zip(r, wide, strict=False)))
        out.append(mark("quiet", line) if i == 0 else f"{line}  {_coloured(r[5])}".rstrip())
    sources = dict.fromkeys(
        f"{one['title']}: {one['source']}" for t in said["tests"] for one in t["reacts"] if one["source"]
    )
    out += ["", "an elasticity of -0.20: 10% more makes it about 2% less"]
    out += [mark("quiet", f"  {s}") for s in sources]
    return out + list(dict.fromkeys(notes))


def _coloured(word: str) -> str:
    return mark("taken", word) if word == INSIDE else mark("other", word) if word == OUTSIDE else word
