"""What came out of a scenario, in sentences: its newest run beside the project's own, as the Results screen has them.

    answered(dashboard, scenario)   {run, base, facts, sentences, ...}: what choicegraph says by itself
    facts(view, run)                each number of these runs that a sentence can tell, with what it was and is
    filled(sentences, facts)        sentences with holes, {f3}, each hole filled by the fact of that name

A hole becomes "went from 4.0% to 11.6% (+7.6 points)", so who writes a sentence, a language model too (ask.py), chooses what is
told and never says a number, which way it went, or whether it could be chance: `faults` refuses a sentence that tries.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..core.dashboard.board import RUN, SEEDS
from ..core.settings import scenarios
from ..errors import ChoicegraphError, SpecError
from .files import plain, read
from .words import plain_name

if TYPE_CHECKING:
    from .dashboard import Dashboard

MOST_ROWS = 7  # facts of one table
FEW = 20  # a count under this, in both runs, is no fact: it tells of a handful of people
MOST = 90  # facts of one answer
TOLD = 6  # sentences that choicegraph writes by itself
_HOLE = re.compile(r"\{(f\d+)\}")
_WAY = re.compile(
    r"\b(more|less|fewer|most|least|higher|lower|bigger|smaller|larger|rises?|risen|rising|rose|falls?|fallen|falling|fell|"
    r"increas\w+|decreas\w+|grows?|grown|growing|grew|growth|shrinks?|shrank|shrunk|drops?|dropped|dropping|declin\w+|gains?|"
    r"gained|los[et]s?|losing|loss|reduc\w+|doubl\w+|tripl\w+|halv\w+|half|twice|up|down|unchanged|(?:no|any) change|"
    r"significan\w+|clearly|chance|percent|none|zero|one|two|three|four|five|six|seven|eight|nine|ten|dozens?|hundreds?|"
    r"thousands?|millions?|quarter|third)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Fact:
    """One number of the two runs."""

    id: str
    table: str  # what it is of, in words: Trips by mode
    row: str  # which of its rows: Local bus; "" of a table of one number
    was: float
    now: float
    share: bool
    whole: bool
    clear: bool | None  # whether its range leaves out zero; None: it has no range
    own: str  # the table's own name

    @property
    def change(self) -> float:
        return self.now - self.was

    @property
    def size(self) -> float:
        """How much it changed, to put facts in order: in points of a share, else in percent."""
        if self.share:
            return abs(100 * self.change)
        return abs(100 * self.change / self.was) if self.was else 0.0

    @property
    def text(self) -> str:
        """What a hole becomes."""
        was, now = (_number(x, self.share, self.whole) for x in (self.was, self.now))
        if was == now:
            return f"stayed at {now}"
        return f"went from {was} to {now} ({self.by}{', which could be chance' if self.clear is False else ''})"

    @property
    def by(self) -> str:
        if self.share:
            return f"{_signed(100 * self.change)} points"
        return f"{_signed(100 * self.change / self.was)}%" if self.was else f"+{_number(self.now, False, self.whole)}"

    @property
    def said(self) -> dict:
        of = {"id": self.id, "table": self.table, "row": self.row, "clear": self.clear}
        was, now = (_number(x, self.share, self.whole) for x in (self.was, self.now))
        return {**of, "was": was, "now": now, "change": "0" if was == now else self.by}


def _number(x: float, share: bool, whole: bool) -> str:
    """As the Results screen writes it (compare-numbers.js, `shown`)."""
    if share:
        return f"{100 * x:.1f}%"
    a = abs(x)
    if whole or a >= 1000 or x == 0:
        return f"{x:,.0f}"
    return f"{x:,.{0 if a >= 100 else 1 if a >= 10 else 2 if a >= 1 else 3}f}"


def _signed(x: float) -> str:
    digits = 0 if abs(x) >= 100 else 1 if abs(x) >= 0.05 else 2
    return f"{x:+,.{digits}f}".replace("-", "\u2212")


# ---------------------------------------------------------------------- the runs
def _runs(dashboard: "Dashboard", scenario: str) -> tuple[dict, dict]:
    """(what the two runs say beside each other, the scenario's run): its newest one, beside the newest of the scenario that it
    starts from, or of the project as it is, that is of the same people."""
    from .scenario_sheet import column_of

    start = column_of(dashboard.workspace, scenario).extends
    of = [r for r in dashboard.board.runs() if r["kind"] in (RUN, SEEDS) and not r["study"]]
    newest = sorted(of, key=lambda r: str(r["ended"] or ""), reverse=True)
    mine = next((r for r in newest if r["scenario"] == scenario), None)
    if mine is None:
        raise SpecError(f"{scenario} has no finished run yet")
    why = f"there is no run of {start or 'the project as it is'} to compare it with: run that too"
    for base in (r for r in newest if (r["scenario"] or "") == start):
        view = dashboard.view(base["name"], [mine["name"]], {})
        if mine["name"] in {c["name"] for c in view.get("columns", ())}:
            return view, mine
        why = {**view.get("refused", {}), **view.get("cannot", {})}.get(mine["name"]) or why
    raise SpecError(str(why))


def _changed_since(dashboard: "Dashboard", run: str, scenario: str) -> bool:
    """Whether the scenario, or one that it starts from, says something else by now than when it was run."""
    ws = dashboard.workspace
    config = dashboard.board.folder(run) / "config" / scenarios.FOLDER
    from .scenario_sheet import _columns, _starts_from, column_of

    try:
        column = column_of(ws, scenario)
        then = [(config / f"{c.name}.yaml", c.text) for c in (column, *_starts_from(column, _columns(ws)))]
        return any(file.is_file() and plain(read(file)) != text for file, text in then)
    except ChoicegraphError:  # it is not there any more
        return True


# ---------------------------------------------------------------------- what they say
def _zones(panel: Mapping) -> bool:
    """Whether the rows of a table are zones, which no answer tells of."""
    return bool(panel.get("by_zone")) or any("zone" in str(c) or "taz" in str(c).lower() for c in panel["by"])


def facts(view: Mapping, run: str) -> list[Fact]:
    """The numbers that changed, or could have: of each table those that changed most, but none by zone."""
    out: list[Fact] = []
    tables: list[tuple[Mapping, bool]] = [*((p, True) for p in view["heads"]), *((p, False) for p in view["panels"])]
    for panel, head in tables:
        if _zones(panel):
            continue
        title = str(panel["said"] if head else plain_name(panel["step"] or panel["name"].removesuffix("_count")))
        its = []
        for row in [*panel["groups"], *panel["alternatives"]]:
            was, now = row["values"].get(""), row["values"].get(run)
            change = row["changes"].get(run) or {}
            if not all(isinstance(x, (int, float)) for x in (was, now)):
                continue
            share, ranged = panel["value"] == "share", change.get("low") is not None
            clear = bool(change.get("clear")) if ranged else None
            words = "" if head else str(row["said"] or row["label"])
            fact = Fact("", title, words, was, now, share, bool(panel["whole"]), clear, str(panel["name"]))
            few = bool(panel["whole"]) and not share and max(was, now) < FEW
            if head or not few and fact.text[:6] != "stayed":
                its.append(fact)
        its.sort(key=lambda f: (f.clear is False, -abs(f.change)))
        sure = [f for f in its if f.clear is not False]
        out += sure[:MOST_ROWS] or its[:1]  # one of a table that chance alone may have changed, to say so
    heads = len(view["heads"])
    kept = [*out[:heads], *sorted(out[heads:], key=lambda f: (f.clear is False, -f.size))][:MOST]
    order = {id(f): k for k, f in enumerate(out)}
    return [_as(f, f"f{k}") for k, f in enumerate(sorted(kept, key=lambda f: order[id(f)]), 1)]


def _as(f: Fact, name: str) -> Fact:
    return Fact(name, f.table, f.row, f.was, f.now, f.share, f.whole, f.clear, f.own)


def _alone(found: Sequence[Fact]) -> list[str]:
    """The sentences that choicegraph writes by itself: the totals that changed, then the choices that changed most."""
    sure = [f for f in found if f.clear is not False and f.text[:6] != "stayed"]
    totals = sorted((f for f in sure if not f.row), key=lambda f: -f.size)[: TOLD // 2]
    others: list[Fact] = []
    for f in sorted((f for f in sure if f.row and f.share), key=lambda f: -f.size):
        of_it = sum(o.own == f.own for o in others)
        if of_it < 2 and all(o.row != f.row for o in others) and len(others) < TOLD - len(totals):
            others.append(f)
    return [*(f"{f.table} {{{f.id}}}." for f in totals), *(f"{f.table}, {f.row}: {{{f.id}}}." for f in others)]


# ---------------------------------------------------------------------- sentences with holes
def filled(sentences: Iterable[str], found: Collection[Fact]) -> list[str]:
    by_name = {f.id: f for f in found}
    out = [_HOLE.sub(lambda m: by_name[m[1]].text, s) for s in sentences]
    return [re.sub(r": (went|stayed) ", r" \1 ", s) for s in out]


def faults(sentences: Sequence[str], found: Collection[Fact]) -> list[str]:
    """What is wrong with sentences that somebody else wrote: a hole of no fact, a number, or a word that says which way."""
    names, out = {f.id for f in found}, []
    known = sorted({w for f in found for w in (f.row, f.table) if w}, key=len, reverse=True)
    for s in sentences:
        out += [f"there is no fact {name}" for name in _HOLE.findall(s) if name not in names]
        rest = _HOLE.sub(" ", s)
        for words in known:  # a row may be called "Shared car, 2"
            rest = re.sub(re.escape(words), " ", rest, flags=re.IGNORECASE)
        if re.search(r"[{}]", rest):
            out.append(f"a hole is written {{f1}}, and nothing else goes between braces: {s}")
        elif re.search(r"\d", rest):
            out.append(f"a number is written outside a hole: {s}")
        elif way := _WAY.search(rest):
            out.append(f"{way[0]!r} says how much, or which way, outside a hole: {s}")
    return out


def answered(dashboard: "Dashboard", scenario: str) -> dict:
    """What choicegraph says by itself of the newest run of a scenario."""
    view, mine = _runs(dashboard, scenario)
    found = facts(view, mine["name"])
    return {
        "scenario": scenario,
        "run": mine["name"],
        "base": view["base"],
        "old": _changed_since(dashboard, mine["name"], scenario),
        "sentences": filled(_alone(found), found),
        "facts": [f.said for f in found],
    }


def asked_of(dashboard: "Dashboard", scenario: str) -> tuple[list[Fact], dict[str, Any]]:
    """The facts themselves, for ask.py, with the runs that they are of."""
    view, mine = _runs(dashboard, scenario)
    return facts(view, mine["name"]), {"run": mine["name"], "base": view["base"]}
