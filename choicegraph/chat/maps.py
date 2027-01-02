"""The maps of the Results screen that a chat can open the app on: what the roads or the transit lines of a run carry, or one
table by where people live.

`page` turns what a person asked for, in their words, into the address of the map (ui/static/compare-state.js), and refuses a map that
the run does not have, as the chat can't see the page and would say that it is there.
"""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, NoReturn
from urllib.parse import urlencode

from ..errors import SpecError
from ..ui.plain_names import plain_name
from . import results
from .privacy_limits import Withheld

if TYPE_CHECKING:
    from ..ui.compare_results import Dashboard
    from ..ui.network import Roads

ROADS, TRANSIT = "roads", "transit"
DAY = "all"  # the whole day, in an address
SAID = 6  # names in one sentence


@dataclass(frozen=True)
class Asked:
    """show: roads, transit or a table's name. named: a road or a line by its name or number, or a row of the table; "" for all of
    it. time: a period, "all" for the whole day, "" for the busiest. change: how the run differs from its base, not what it carries."""

    show: str
    named: str = ""
    time: str = ""
    change: bool = False


def page(dashboard: "Dashboard", roads: "Roads", run: str, base: str, asked: Asked) -> tuple[str, str]:
    """The address of the map of a run beside its base, after the app's own, and what it shows, for the chat. A run that is its own base
    stands alone."""
    beside = "" if run == base else run
    if asked.change and not beside:
        raise SpecError(f"{run} stands beside no other run, so there is no change to show: leave change out")
    if asked.show in (ROADS, TRANSIT):
        found, said = _network(roads, base, beside, asked)
    else:
        found, said = _table(dashboard, base, beside, asked)
    state = {"base": base, "runs": beside, "of": beside, **found}
    return "#results?" + urlencode({k: v for k, v in state.items() if v}), said


def network(roads: "Roads", base: str, run: str, asked: Asked) -> tuple[Mapping, Mapping]:
    """What the runs put on the network (ui.network), and its roads or its lines. run: "" for the base alone."""
    if asked.change and not run:
        raise SpecError(f"{base} stands beside no other run, so there is no change to show: leave change out")
    view, onto = roads.view(base, run, anyway=False), asked.show
    if view["refused"]:
        raise SpecError(f"{run} can't stand beside {base}: {view['refused']}")
    its = view[onto] if not view["why"] else None
    if its is None:
        why = view["why"] or f"{base} put no trips on {'roads' if onto == ROADS else 'transit lines'}"
        raise SpecError(f"there is no map of the {'roads' if onto == ROADS else 'transit lines'}: {why}")
    return view, its


def _network(roads: "Roads", base: str, run: str, asked: Asked) -> tuple[dict[str, str], str]:
    onto = asked.show
    view, its = network(roads, base, run, asked)
    time, when = period(view["periods"], asked.time)
    found = {
        "show": "roads",
        "what": "" if onto == ROADS else TRANSIT,
        "see": "change" if asked.change else "",
        "time": time,
    }
    what = f"what the {'roads' if onto == ROADS else 'transit lines'} carry"
    if asked.change:
        what = (
            f"how the traffic on the {onto} changes" if onto == ROADS else "how the riders of the transit lines change"
        )
    if not asked.named:
        return found, f"the map of {what}{when}"
    runs = (run, base) if asked.change else (run or base,)
    if onto == ROADS:
        link, name = road_of(its, asked.named, runs)
        return {**found, "pick": f"link:{link}"}, f"the map of {what}{when}, at {name}"
    line, name = line_of(its["lines"], asked.named, runs)
    return {**found, "pick": f"line:{line}"}, f"the map of {what}{when}, at the line {name}"


def period(periods: Sequence[Mapping[str, str]], asked: str) -> tuple[str, str]:
    """A period as the address has it, and in words."""
    if not asked:
        return "", ""
    if asked.casefold() in (DAY, "day", "whole day"):
        return DAY, " over the whole day"
    for each in periods:
        if asked.casefold() in (each["name"].casefold(), each["said"].casefold()):
            said = each["said"]
            return each["name"], f" in {said}" if said == said.upper() else f" in the {said.lower()}"
    raise SpecError(f"no time {asked!r}: {', '.join(p['name'] for p in periods)}, or {DAY} for the whole day")


def road_of(roads: Mapping, asked: str, runs: tuple[str, ...]) -> tuple[int, str]:
    """The link of a road, by the name of the road or by its own number, and what the road is called. Of a road of many links, and of
    several roads whose names hold the words, the link that carries most over the day, or of two runs the one that changes most."""
    ids, names, called = roads["id"], roads["names"], roads["name"]
    if asked.isdigit() and int(asked) in ids:
        at = ids.index(int(asked))
        return ids[at], names[called[at]] if names and called[at] >= 0 else f"road {asked}"
    if not names:
        raise SpecError(f"no road {asked!r}: the roads of this project have numbers and no names")
    which = _meant(asked, names) or _none(asked, names, "road")
    among = set(which)
    most = _most(roads["runs"], "volume", [k for k, name in enumerate(called) if name in among], runs)
    return ids[most], names[called[most]] + _others(names, which, called[most])


def line_of(lines: Mapping, asked: str, runs: tuple[str, ...]) -> tuple[str, str]:
    """The id of a transit line, by its name or id, and what it is called: of several whose names hold the words the one with most riders,
    or of two runs the one that changes most."""
    ids, names = lines["id"], lines["name"]
    which = [k for k, line in enumerate(ids) if line.casefold() == asked.casefold()] or _meant(asked, names)
    most = _most(lines["runs"], "boardings", which or _none(asked, names, "transit line"), runs)
    return ids[most], names[most] + _others(names, which, most)


def _most(values: Mapping, measure: str, among: Iterable[int], runs: tuple[str, ...]) -> int:
    """Which of these carries most over the day in the run, or with a second run differs most from it."""

    def day(run: str, k: int) -> float:
        return sum(period[k] or 0 for period in values.get(run, {}).get(measure, ()))

    return max(among, key=lambda k: abs(day(runs[0], k) - sum(day(run, k) for run in runs[1:])))


def _others(names: Sequence[str], which: Sequence[int], most: int) -> str:
    left = list(dict.fromkeys(names[k] for k in which if names[k] != names[most]))
    return f" (the words also fit {_some(left)}: say so, as the person may mean another)" if left else ""


def _table(dashboard: "Dashboard", base: str, run: str, asked: Asked) -> tuple[dict[str, str], str]:
    if asked.time:
        raise SpecError(f"time is for the maps of the {ROADS} and of {TRANSIT}, and not for a table")
    view = dashboard.view(base, [run] if run else [], {})
    panels = view["panels"]
    panel = next((p for p in panels if asked.show in (p["name"], p["step"])), None)
    if panel is None:
        have = ", ".join(p["name"] for p in panels if not p["by_zone"])
        raise SpecError(f"nothing to show called {asked.show!r}: {ROADS}, {TRANSIT}, or a table: {have}")
    if asked.named and results._private(panel):  # its rows' names are places or ids
        raise Withheld(f"the rows of the table {panel['name']} are places or ids", "Leave named out to open the table.")
    asks, found = {"run": run, "panel": panel["name"]}, {"show": "map", "open": panel["name"]}
    said = f"the map of {plain_name(panel['name'].removesuffix('_count')).lower()} by where people live"
    if asked.named:
        nests = {r["said"] for r in panel["groups"]}  # an option that is called as its nest is in it
        rows = [(r, True) for r in panel["groups"]] + [
            (r, False) for r in panel["alternatives"] if r["said"] not in nests
        ]
        rows = [(r, nest) for r, nest in rows if not results._few(panel, r, run)]
        names = [str(r["said"] or r["label"]) for r, _ in rows]
        at = _one(asked.named, names)
        key = json.dumps(rows[at][0]["key"], separators=(",", ":"), ensure_ascii=False)
        asks |= {"key": key, "nest": "1" if rows[at][1] else ""}
        found["pick"] = f"nest:{key}" if rows[at][1] else key
        said += f", for {names[at]}"
    if why := dashboard.where(base, [run] if run else [], {}, (), asks)["why"]:
        raise SpecError(f"{panel['name']} can't be shown on a map: {why}")
    return found, said


def _meant(asked: str, names: Sequence[str]) -> list[int]:
    """The places of the names that a person may mean, whatever their case: those that are just that, else those that hold each of its
    words, else those that hold each as a part of a word."""
    want = asked.casefold().split()
    low = [name.casefold() for name in names]
    if same := [k for k, name in enumerate(low) if name.split() == want]:
        return same
    words = [set(re.findall(r"[^\s,;:()/]+", name)) for name in low]
    asks = set(re.findall(r"[^\s,;:()/]+", asked.casefold()))
    if not asks:
        return []
    if whole := [k for k, w in enumerate(words) if asks <= w]:
        return whole
    bare = [re.sub(r"\W", "", name) for name in low]  # I80 is I-80
    return [k for k, name in enumerate(bare) if all(re.sub(r"\W", "", a) in name for a in asks)]


def _one(asked: str, names: Sequence[str]) -> int:
    """The place of the one row that a person means."""
    near = _meant(asked, names) or _none(asked, names, "row")
    if len(near) > 1:
        raise SpecError(
            f"{asked!r} could be {len(near)} of them: {_some(names[k] for k in near)}. Ask the person which"
        )
    return near[0]


def _none(asked: str, names: Sequence[str], what: str) -> NoReturn:
    low = {name.casefold(): name for name in names}
    close = [low[n] for n in difflib.get_close_matches(asked.casefold(), low, n=5, cutoff=0.5)]
    raise SpecError(
        f"no {what} {asked!r}. " + (f"Did they mean {_some(close)}?" if close else f"There are {_some(names)}")
    )


def _some(names: Iterable[str]) -> str:
    every = list(names)
    more = f" and {len(every) - SAID} more" if len(every) > SAID else ""
    return "; ".join(every[:SAID]) + more
