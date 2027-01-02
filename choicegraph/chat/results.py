"""What came out of a run, for an AI chat: totals and shares in ready lines, beside the run that it is read against.

The numbers are those of the Results screen (ui.compare_results). A line has what a number was and is, the change, and the range that
holds the average change of many runs 95 times in 100, so that the chat need not work anything out. Left out: every table by zone, one that names its rows by
ids, and everything that chat.privacy_limits refuses, which would tell of a handful of people.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..core.compare_results.results_screen import RUN, SEEDS
from ..core.saved import odd_results, runs
from ..core.settings import segments
from ..errors import SpecError
from ..ui.one_run_results import saved_folder
from ..ui.plain_names import plain_name
from . import privacy_limits
from .privacy_limits import FEW, PLACES as _PLACES, Withheld

if TYPE_CHECKING:
    from ..ui.compare_results import Dashboard

NO_RANGE = ", no range"
MORE_SEEDS = "A change with no range may be chance: run_scenario with seeds=5 gives it one."
CHANGES = 24  # of an answer without a table: the changes of shares that are told
EACH = 4  # of one table among them
ROWS = 60  # of one table
DRAWN = 8  # of the changes that are told, those in the chart
TABLE = 20  # rows of one table in the chart
AGAIN = "So the two are not quite alike. For a clean comparison the person runs the project again, and then the scenario: tell them."


@dataclass(frozen=True)
class Told:
    """An answer about a run: the text that the chat reads, and what chart.html draws of it."""

    text: str
    chart: dict


def told(dashboard: "Dashboard", run: str, against: str = "", table: str = "", segment: str = "") -> Told:
    """The totals of a run, and what changed most in it; table: every row of one table; segment: of a part of the people."""
    have = _finished(dashboard, run, against)
    filters = _filters(dashboard, segment) if segment else {}
    privacy_limits.answer(dashboard, have, (run, against), segment)
    view, base, note = _beside(dashboard, have, run, against, filters)
    privacy_limits.answer(dashboard, have, (run, base), segment)
    every = [*view["heads"], *view["panels"]]
    panels = [p for p in every if not _private(p) and not _unknown(p)]
    beside = "" if base == run else run
    of = f", of the segment {segment}" if segment else ""
    head = f"{run} ({have[run]['about']})" + (f", beside {base} ({have[base]['about']})" if beside else "") + of
    out, about = [f"{head}."], have[run]["about"] + of
    people = next((level for level in view["levels"] if level["table"] == "households"), None)
    if people is not None:
        kept = int(people["values"].get(beside, people["kept"]) or 0)
        several = have[run]["kind"] == SEEDS
        of_each = "Its numbers are means of runs with several seeds, each of" if several else "It holds"
        out.append(f"{of_each} {kept:,} households. Counts are of these, and are not scaled up.")
        about = f"{kept:,} households" + (", several seeds" if several else "") + of
    if beside:
        out.append(
            "The range after a change holds the average change of many runs 95 times in 100. It is of chance alone, not of errors "
            "in the coefficients or inputs."
        )
    notes = (note, view["other_households"]["says"], *view["warned"].values())
    out += [f"Note: {words.rstrip('.')}." for words in filter(None, notes)]
    if view["warned"]:
        out.append(AGAIN)
    out += _found(dashboard, dict.fromkeys((run, base)))
    chart = {"title": f"{run} beside {base}" if beside else run, "about": about, "run": run, "base": base}
    if table:
        shown = next((p for p in panels if table in (p["name"], p["step"])), None)
        if shown is None:
            hidden = next((p for p in every if table in (p["name"], p["step"])), None)
            if hidden is not None:
                raise Withheld(f"the table {hidden['name']} {_why_not(hidden)}")
            raise SpecError(f"no table {table!r}: {', '.join(p['name'] for p in panels)}")
        out += ["", f"{_title(shown)} ({shown['name']}; {_unit(shown)})", *_rows(shown, beside)]
        left = any(_few(shown, r, beside) for r in (*shown["alternatives"], *shown["groups"]))
        return Told(
            "\n".join([*out, *_unranged(out, have[run])]),
            {**chart, "parts": [_whole(shown, beside)], **({"note": privacy_limits.LEFT_OUT} if left else {})},
        )
    heads = [(p, r) for p in view["heads"] if p in panels for r in p["alternatives"] if not _few(p, r, beside)]
    gone = [_title(p) for p in view["heads"] if p in panels for r in p["alternatives"] if _few(p, r, beside)]
    out += ["", "Totals", *(f"- {_title(p)}: {_number_of(p, r, beside).said}" for p, r in heads)]
    if gone:
        out.append(
            f"Not shown, to protect privacy, as fewer than {FEW} are behind them: {', '.join(gone)}. Tell the person."
        )
    parts = [_part("Totals", [(_title(p), p, r) for p, r in heads], beside)]
    if beside:
        most = _most(panels, beside)
        named = [(f"{plain_name(p['step']) if p['step'] else _title(p)}, {_name(p, r)}", p, r) for p, r in most]
        out += ["", "What changed most, beyond what chance alone would change"]
        out += [f"- {name}: {_number_of(p, r, beside).said} [{p['name']}]" for name, p, r in named] or ["- nothing"]
        shares = [x for x in named if x[1]["value"] == "share"][:DRAWN]
        if shares:
            parts.append(_part("What changed most", shares, beside))
    tables = [p for p in view["panels"] if p in panels]
    if beside:  # the answer about the base says what each of them holds
        out += ["", f"Tables: {', '.join(p['name'] for p in tables)}"]
    else:
        out += ["", "Tables (name: what it says)", *(f"- {p['name']}: {_title(p)}" for p in tables)]
    if view["left_out"] and not beside:
        out += ["", "Not among them", *(f"- {name}: {why}" for name, why in view["left_out"].items())]
    left = bool(beside) and _hidden_change(panels, beside)
    if left:
        out += [
            "",
            f"{privacy_limits.LEFT_OUT} Some of them changed: the person can see which in the app. Tell the person.",
        ]
    if hidden := [p for p in every if not _private(p) and _unknown(p)]:
        out += ["", "Not shown, to protect privacy", *(f"- {p['name']}: it {_why_not(p)}" for p in hidden)]
    out += _unranged(out, have[run])
    return Told(
        "\n".join(out), {**chart, "parts": parts, **({"note": privacy_limits.LEFT_OUT} if gone or left else {})}
    )


def _unranged(lines: Sequence[str], run: Mapping) -> list[str]:
    """What gives a range to a change that one run has none for, such as of a largest value or of what Python works out."""
    return ["", MORE_SEEDS] if run["kind"] == RUN and any(NO_RANGE in line for line in lines) else []


def _found(dashboard: "Dashboard", names: Iterable[str]) -> list[str]:
    """What looks wrong in these runs (core.saved.odd_results), told before their numbers. Nothing where nothing does."""
    root = dashboard.workspace.root
    lines = [f"- {n}: {f.text}" for n in names for f in odd_results.findings(saved_folder(root, n), few=FEW)]
    return ["", "choicegraph found", *lines] if lines else []


def _filters(dashboard: "Dashboard", name: str) -> dict[str, str]:
    have = segments.read(dashboard.workspace._loaded().decl.chain)
    if name not in have:
        raise SpecError(f"no segment {name!r}: {', '.join(have) or 'the project has none (segments.yaml)'}")
    return dict(have[name].filters)


def _finished(dashboard: "Dashboard", *names: str) -> dict[str, dict]:
    """The runs that have results, by name, once each of `names` that is not empty is one of them."""
    have = {r["name"]: r for r in dashboard.board.runs() if r["kind"] in (RUN, SEEDS) and not r["study"]}
    for name in filter(None, names):
        if name not in have:
            raise SpecError(f"no finished run {name!r}: {', '.join(have) or 'there is none yet'}")
    return have


def base_of(dashboard: "Dashboard", run: str, against: str = "") -> str:
    """The run that a finished one is read against, or itself where there is none. against: the one that was named, if it can stand there."""
    return _beside(dashboard, _finished(dashboard, run, against), run, against, {})[1]


def _beside(
    dashboard: "Dashboard", have: Mapping[str, dict], run: str, against: str, filters: Mapping[str, str]
) -> tuple[dict, str, str]:
    """The run beside another: (the view, the base, what to say of it). The base is the one that is named, else the one that run --base
    gave, else the newest run of what the scenario starts from that is of the same people; a run of the project as it is stands alone."""
    if against:
        view = dashboard.view(against, [run], filters)
        if run not in {c["name"] for c in view["columns"]}:
            raise SpecError(
                str({**view["refused"], **view["cannot"]}.get(run) or f"{run} can't stand beside {against}")
            )
        return view, against, ""
    scenario = _scenario(have[run])
    note = ""
    if scenario:
        given, start = have[run]["base_run"], _starts_from(dashboard, scenario)
        note = f"No run of {start or 'the project as it is'} is there to read it against, so these are its own numbers."
        its = [r for r in have.values() if _scenario(r) == start and r["name"] != run]
        its = [have[given]] if given in have else its
        # one of as many seeds first: a run with one seed beside one with several shares that seed alone
        for base in sorted(its, key=lambda r: (r["about"] == have[run]["about"], str(r["ended"] or "")), reverse=True):
            view = dashboard.view(base["name"], [run], filters)
            if run in {c["name"] for c in view["columns"]}:
                return view, base["name"], ""
            note = str({**view["refused"], **view["cannot"]}.get(run) or note)
    return dashboard.view(run, [], filters), run, note


def _scenario(run: Mapping) -> str:
    return runs.scenario_name(dict(run))


def _starts_from(dashboard: "Dashboard", scenario: str) -> str:
    from ..ui.scenario_sheet import column_of

    try:
        return column_of(dashboard.workspace, scenario).extends
    except SpecError:  # it was deleted since
        return ""


# ---------------------------------------------------------------------- a table
def _private(panel: Mapping) -> bool:
    """Whether the rows of a table are places, or things by their ids."""
    if panel["by_zone"] or any(_PLACES.search(str(c)) for c in panel["by"]):
        return True
    rows = panel["alternatives"]  # a Python summary names no columns: rows with a bare number for a name are ids
    return panel["kind"] == "python" and len(rows) > 1 and all(str(r["label"]).isdigit() for r in rows)


def _unknown(panel: Mapping) -> bool:
    """Whether the chat can't tell how many are behind the numbers of a table, or they are one row's own."""
    if panel["value"] in ("min", "max"):
        return True
    one = not panel["by"] and not panel["bins"] and len(panel["alternatives"]) == 1  # a number of the whole run
    return not one and not panel.get("counted") and not panel.get("whole")


def _why_not(panel: Mapping) -> str:
    """Why a table is not shown, as words that follow its name or "it"."""
    if _private(panel):
        return "names its rows by places or ids"
    if panel["value"] in ("min", "max"):
        return "is of the smallest or largest value, which is one household's or person's own"
    return "does not say how many are behind each row, as a table that Python code works out may not"


def _title(panel: Mapping) -> str:
    return str(panel["said"] or panel["says"] or plain_name(panel["name"].removesuffix("_count"))).rstrip(".")


def _unit(panel: Mapping) -> str:
    if panel["bins"]:
        return f"shares by {panel['bins']['unit'] or plain_name(str(panel['bins']['of'])).lower()}"
    return "shares" if panel["value"] == "share" else "numbers"


def _name(panel: Mapping, row: Mapping) -> str:
    unit = f" {panel['bins']['unit']}" if panel["bins"] and panel["bins"]["unit"] else ""
    return str(row["said"] or row["label"]) + unit


def _rows(panel: Mapping, run: str) -> list[str]:
    """The rows of a table as lines."""
    rows = [r for r in panel["alternatives"] if not _few(panel, r, run)]
    out = [f"- {_name(panel, r) or _title(panel)}: {_number_of(panel, r, run).said}" for r in rows[:ROWS]]
    lost = len(panel["alternatives"]) - len(rows)
    if more := len(rows) - len(rows[:ROWS]) + int(panel["more"] or 0):
        out.append(f"- and {more} smaller ones")
    groups = [g for g in panel["groups"] if not _few(panel, g, run)]
    if groups:
        out += ["Together", *(f"- {_name(panel, g)}: {_number_of(panel, g, run).said}" for g in groups)]
    if lost:
        out.append(
            f"- not shown, to protect privacy: {lost} more row{'s' * (lost > 1)}, as fewer than {FEW} are behind each. "
            "Tell the person."
        )
    return out


def _few(panel: Mapping, row: Mapping, run: str) -> bool:
    """Whether a row is of a handful, in any run that is shown: beside a run where it is not, the change would tell of them."""
    given = [x for x in (row["values"].get(name) for name in {"", run}) if isinstance(x, (int, float))]
    if not given or row.get("few"):
        return True
    return bool(panel["whole"]) and any(0 < x < FEW for x in given)


def _most(panels: Sequence[Mapping], run: str) -> list[tuple[Mapping, Mapping]]:
    """The shares and counts that changed for sure, those that changed most first; few of each table."""
    found = []
    for panel in panels:
        if not panel["by"] and not panel["bins"]:
            continue  # it is one of the totals
        its = [(r, r["changes"].get(run) or {}) for r in panel["alternatives"] if not _few(panel, r, run)]
        sure = sorted(((_size(panel, r, c), r) for r, c in its if c.get("clear") and c["change"]), key=lambda x: -x[0])
        found += [(size, panel, r) for size, r in sure[:EACH]]
    found.sort(key=lambda x: (x[1]["value"] != "share", -x[0]))
    return [(panel, r) for _, panel, r in found[:CHANGES]]


def _hidden_change(panels: Sequence[Mapping], run: str) -> bool:
    """Whether a row that changed for sure is not told, as it is of a few: then the person is to know that the list lacks it."""
    return any(
        _few(panel, r, run) and bool((r["changes"].get(run) or {}).get("clear"))
        for panel in panels
        if panel["by"] or panel["bins"]
        for r in panel["alternatives"]
    )


def _size(panel: Mapping, row: Mapping, change: Mapping) -> float:
    was = row["values"].get("")
    return abs(change["change"]) if panel["value"] == "share" else abs(change["change"] / was) if was else 0.0


# ---------------------------------------------------------------------- what the chart draws
def _part(title: str, rows: Sequence[tuple[str, Mapping, Mapping]], run: str) -> dict:
    """Some rows under a title, all of them shares or none."""
    kind = "changes" if run else "tiles"
    unit = "points" if rows and rows[0][1]["value"] == "share" else "%"
    return {
        "title": title,
        "kind": kind,
        "unit": unit,
        "rows": [{"label": n, **_number_of(p, r, run).drawn} for n, p, r in rows],
    }


def _whole(panel: Mapping, run: str) -> dict:
    """One table: its groups first, then its rows, those that count most."""
    groups = [g for g in panel["groups"] if not _few(panel, g, run)]
    rows = [r for r in panel["alternatives"] if not _few(panel, r, run) and any(r["values"].get(n) for n in {"", run})]
    if not panel["bins"] and not panel["clock"]:  # hours and miles keep their order
        rows.sort(key=lambda r: -max(abs(x) for x in (r["values"].get(n) for n in {"", run}) if x is not None))
    drawn = [(_name(panel, r) or _title(panel), panel, r) for r in (*groups, *rows[:TABLE])]
    part: dict = _part(_title(panel), drawn, run) | {"kind": "changes" if run else "values"}
    if groups and rows:
        part["rows"][len(groups)]["apart"] = True
    left = len(rows) - len(rows[:TABLE]) + int(panel["more"] or 0)
    return part | {"more": f"and {left} smaller ones" if left else ""}


# ---------------------------------------------------------------------- a number
@dataclass(frozen=True)
class _Number:
    """A number of one run, or of two: as words, and as chart.html draws it."""

    said: str
    drawn: dict


def _number_of(panel: Mapping, row: Mapping, run: str) -> _Number:
    """went from 4.0% to 11.6% (+7.6 points, range +6.9 to +8.3)"""
    share, whole = panel["value"] == "share", bool(panel["whole"])
    was, now = row["values"].get(""), row["values"].get(run)
    if not run:
        text = _number(was, share, whole)
        return _Number(text, {"now": text, "x": was})
    texts = {"was": _number(was, share, whole), "now": _number(now, share, whole)}
    if not isinstance(was, (int, float)) or not isinstance(now, (int, float)):
        return _Number(f"{texts['was']} before, {texts['now']} now", {**texts, "by": "", "x": None})
    change = row["changes"].get(run) or {}
    low, high, clear = change.get("low"), change.get("high"), bool(change.get("clear"))
    if not share and not was:  # no percent of nothing
        return _Number(
            f"went from {texts['was']} to {texts['now']}",
            {**texts, "by": "new" if now else "same", "x": None if now else 0},
        )
    times = 100 if share else 100 / abs(was)
    x, ends = times * (now - was), None if low is None or high is None else (times * low, times * high)
    unit = " points" if share else "%"
    said = _signed(x) + unit
    drawn: dict = {**texts, "by": _signed(x) + ("" if share else "%"), "x": x}
    if ends is not None and not share and ends[0] < -100 and not clear:  # nothing falls by more than all of it
        text = (
            f"went from {texts['was']} to {texts['now']}, too few to say more"
            if was != now
            else f"stayed at {texts['now']}"
        )
        return _Number(text, {**texts, "by": "too few", "x": None})
    if change.get("nobody"):
        said += ", as no household changed it"
    elif ends is not None:
        each = "" if share else "%"
        said += f", range {_signed(ends[0])}{each} to {_signed(ends[1])}{each}" + (
            "" if clear else "; it could be chance"
        )
        between = f"{_signed(ends[0])} to {_signed(ends[1])}{unit}"
        drawn |= {"low": ends[0], "high": ends[1], "clear": clear, "range": between}
    else:
        said += NO_RANGE
    if was == now:
        still = "; no household changed it" if change.get("nobody") else ""
        return _Number(f"stayed at {texts['now']}{still}", drawn)
    return _Number(f"went from {texts['was']} to {texts['now']} ({said})", drawn)


def _number(x: object, share: bool, whole: bool) -> str:
    if not isinstance(x, (int, float)):
        return "nothing" if x is None else str(x)
    if share:
        return f"{100 * x:.1f}%"
    a = abs(x)
    return f"{x:,.{0 if whole or a >= 1000 or not x else 1 if a >= 100 else 2 if a >= 1 else 3}f}"


def _signed(x: float) -> str:
    """With its sign, and enough digits that a change is not said as 0.0."""
    a = abs(x)
    digits = 0 if a >= 100 or not a else 1 if a >= 0.05 else 2 if a >= 0.005 else min(5, -math.floor(math.log10(a)))
    return f"{x:+,.{digits}f}".replace("-", "\u2212") if a else "0"
