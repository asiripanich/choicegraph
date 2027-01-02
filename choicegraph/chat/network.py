"""The map of the roads or of the transit lines that `choicegraph mcp` sends to a chat app, and what the language model is told of it.

The numbers are those of the part Network of the Results screen (ui.network). An answer of a tool has little room (a chat app puts
one that is too long into a file, and the page gets nothing), so the map has the roads that carry or change the most, packed as below, and
the page asks again for another time of day. Left out: a road that fewer than FEW use in any run that is shown (chat.privacy_limits).
"""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

import numpy as np

from ..errors import SpecError
from . import maps
from .maps import DAY, ROADS, TRANSIT
from .results import FEW

if TYPE_CHECKING:
    from ..ui.network import Roads

MOST = 6000  # roads, or pieces of lines, on the map
ROOM = 90_000  # letters of the map; a chat app that gets some 150,000 in one answer gives the page nothing
TOLD = 10  # roads or lines in the words
HIDDEN = "Roads and lines that fewer than {few} vehicles or riders use{either} are not shown, to protect privacy."
PLACES = 40  # names on the ground


@dataclass(frozen=True)
class Drawn:
    text: str
    map: dict


def drawn(roads: "Roads", run: str, base: str, asked: maps.Asked) -> Drawn:
    """asked.show: roads or transit. A run that is its own base stands alone."""
    beside = "" if run == base else run
    view, its = maps.network(roads, base, beside, asked)
    onto, shown = asked.show, run
    time = _busiest(view, base, onto) if not asked.time else maps.period(view["periods"], asked.time)[0]
    periods = [p["name"] for p in view["periods"]]
    at = list(range(len(periods))) if time == DAY else [periods.index(time)]
    measure = "volume" if onto == ROADS else "load"
    now = _sum(its["runs"].get(shown), measure, at, len(its["id"]))
    was = _sum(its["runs"].get(base), measure, at, len(its["id"])) if beside else None
    said = "the whole day" if time == DAY else view["periods"][at[0]]["said"]
    out: dict = {
        "what": onto,
        "change": asked.change,
        "run": shown,
        "base": base if beside else "",
        "time": time,
        "said": said,
        "things": "vehicles" if onto == ROADS else "riders",
        "periods": view["periods"],
        "can": {ROADS: view[ROADS] is not None, TRANSIT: view[TRANSIT] is not None},
        "all": int(len(now)),
        **_ground(roads, view, base),
    }
    always = np.empty(0, dtype=np.int64)
    if asked.named:
        pair = (shown, base) if asked.change else (shown,)
        if onto == ROADS:
            link = maps.road_of(its, asked.named, pair)[0]
            out["pick"], always = {"id": link}, np.array([its["id"].index(link)])
        else:
            out["pick"] = line_at(roads, run, base, maps.line_of(its["lines"], asked.named, pair)[0], time)
            always = np.array(out["pick"]["pieces"], dtype=np.int64)
    full = _most(its["runs"].get(shown), "full", at, len(now)) if onto == ROADS else None
    types = [] if onto == ROADS else _types(view, its, base)
    most = MOST
    while True:
        keep = _keep(now, was if asked.change else None, most, always)
        links = _links(view["nodes"], its, keep, now, was if asked.change else None, full, types)
        letters = len(json.dumps(links))
        if letters <= ROOM or most < 100:
            break
        most = int(0.97 * most * ROOM / letters)
    out |= links
    lines = _words(view, its, asked, now, was, at, shown, base)
    if (~_many(now, was) & (_larger(now, was) > 0)).any():
        out["note"] = HIDDEN.format(few=FEW, either=" in either run" if beside else "")
        lines.append(f"{out['note']} Tell the person.")
    head = f"The map of the {'roads' if onto == ROADS else 'transit lines'} of {shown}{f' beside {base}' if beside else ''}, {said}."
    return Drawn("\n".join([head, *lines]), out)


def lines_at(roads: "Roads", run: str, base: str, piece: int, time: str) -> dict:
    """The lines that run on one piece of the map, those with the most riders there first."""
    view, its = maps.network(roads, base, "" if run == base else run, maps.Asked(TRANSIT))
    if not 0 <= piece < len(its["id"]):
        raise SpecError(f"there is no piece {piece} of the transit lines")
    times = _times(view, time)
    found = roads.at(base, "" if run == base else run, False, "piece", its["id"][piece])["lines"]
    lines = [
        {
            "id": r["line"],
            "name": r["name"],
            "now": _in(r["riders"].get(run), times),
            "was": _in(r["riders"].get(base), times),
        }
        for r in found
    ]
    lines = [r for r in lines if _told(r["now"], r["was"])]
    return {"lines": sorted(lines, key=lambda r: -r["now"])}


def line_at(roads: "Roads", run: str, base: str, line: str, time: str) -> dict:
    """One line: the pieces that it runs on, and its boardings."""
    view, its = maps.network(roads, base, "" if run == base else run, maps.Asked(TRANSIT))
    times = _times(view, time)
    found = roads.at(base, "" if run == base else run, False, "line", line)
    own = set(found["pieces"])
    now, was = (_in(found["boardings"].get(r), times) for r in (run, base))
    enough = _told(now, was)
    return {
        "line": line,
        "name": found["name"],
        "type": found["type"],
        "pieces": [k for k, piece in enumerate(its["id"]) if piece in own],
        "now": now if enough else None,
        "was": was if enough else None,
    }


def _told(now: float, was: float) -> bool:
    """Whether what two runs carry can be told: some of it, and no handful in either."""
    return max(now, was) >= FEW and not any(0 < x < FEW for x in (now, was))


def _larger(now: np.ndarray, was: np.ndarray | None) -> np.ndarray:
    return now if was is None else np.maximum(now, was)


def _many(now: np.ndarray, was: np.ndarray | None) -> np.ndarray:
    """`_told` of each road or piece; was: None for one run alone."""
    out = _larger(now, was) >= FEW
    for side in (now, was):
        if side is not None:
            out &= (side <= 0) | (side >= FEW)
    return out


def _times(view: Mapping, time: str) -> list[str]:
    names = [p["name"] for p in view["periods"]]
    found = maps.period(view["periods"], time)[0]
    return names if found in ("", DAY) else [found]


def _in(by: Mapping[str, float] | None, times: Sequence[str]) -> int:
    return round(sum((by or {}).get(t) or 0 for t in times))


# --------------------------------------------------------------------------- the numbers
def _sum(runs: Mapping | None, measure: str, at: Sequence[int], n: int) -> np.ndarray:
    return _each(runs, measure, at, n).sum(axis=0)


def _most(runs: Mapping | None, measure: str, at: Sequence[int], n: int) -> np.ndarray:
    return _each(runs, measure, at, n).max(axis=0)


def _each(runs: Mapping | None, measure: str, at: Sequence[int], n: int) -> np.ndarray:
    rows = (runs or {}).get(measure)
    return np.zeros((1, n)) if not rows else np.nan_to_num(np.array([rows[k] for k in at], dtype=np.float64))


def _keep(now: np.ndarray, was: np.ndarray | None, many: int, always: np.ndarray) -> np.ndarray:
    """The places of those on the map: the busiest, and beside another run half of them those that change most. always: what was asked for,
    whatever it carries, so that a line has no gap."""
    most = _larger(now, was)
    there = np.flatnonzero(_many(now, was))
    first = [always]
    if was is not None:
        first.append(there[np.argsort(-np.abs(now - was)[there], kind="stable")][: many // 2])
    first.append(there[np.argsort(-most[there], kind="stable")])
    every = np.concatenate(first)
    _, at = np.unique(every, return_index=True)
    return np.sort(every[np.sort(at)][:many])


def _busiest(view: Mapping, base: str, onto: str) -> str:
    """The time of day that carries most in the base, as the app starts with."""
    by = view["totals"].get(base, {}).get("vehicle_distance" if onto == ROADS else "boardings", {})
    return max((p["name"] for p in view["periods"]), key=lambda p: by.get(p, 0.0))


def _types(view: Mapping, its: Mapping, base: str) -> list[str]:
    """The types of line in the order of their colours, that of the app: how far they carry how many, all day long in the base. So a type
    keeps its colour at every time of day."""
    x, y = (np.array(view["nodes"][k], dtype=np.float64) for k in "xy")
    long = np.hypot(*(p[np.array(its["from"])] - p[np.array(its["to"])] for p in (x, y)))
    far = (
        _sum(
            its["runs"].get(base) or next(iter(its["runs"].values()), None),
            "load",
            range(len(view["periods"])),
            len(long),
        )
        * long
    )
    kinds = np.array(its["type"])
    return sorted(its["types"], key=lambda t: -far[kinds == t].sum())


# --------------------------------------------------------------------------- what the page draws
def _links(
    nodes: Mapping,
    its: Mapping,
    keep: np.ndarray,
    now: np.ndarray,
    was: np.ndarray | None,
    full: np.ndarray | None,
    types: Sequence[str],
) -> dict:
    """The links from node to node, with the points of the nodes in the order in which the links use them. What fewer than FEW use has 0."""
    many = _many(now, was)
    ends = np.stack([np.array(its["from"])[keep], np.array(its["to"])[keep]], axis=1).ravel()
    used, first, there = np.unique(ends, return_index=True, return_inverse=True)
    order = np.argsort(first)
    place = np.empty(len(used), dtype=np.int64)
    place[order] = np.arange(len(used))
    at = place[there].reshape(-1, 2)
    out: dict = {
        "x": pack(np.array(nodes["x"])[used[order]]),
        "y": pack(np.array(nodes["y"])[used[order]]),
        "from": pack(at[:, 0]),
        "to": pack(at[:, 1] - at[:, 0]),
        "now": pack((now * many)[keep]),
    }
    if was is not None:
        out["was"] = pack(((was - now) * many)[keep])
    if full is None:
        kinds = np.array([types.index(t) for t in its["type"]], dtype=np.int64)
        # id: the place of a piece among all of them, as lines_at takes it
        return {**out, "types": [[t, its["types"][t]] for t in types], "type": pack(kinds[keep]), "id": pack(keep)}
    out |= {
        "full": pack(np.rint((full * many)[keep])),
        "names": [],
        "id": pack(np.array(its["id"], dtype=np.int64)[keep]),
    }
    if its["names"]:
        used, there = np.unique(np.array(its["name"])[keep], return_inverse=True)
        out |= {"names": ["" if k < 0 else its["names"][k] for k in used.tolist()], "name": pack(there)}
    return out


def pack(values: np.ndarray) -> str:
    """Whole numbers as text: each as its difference from the one before, in bytes of 7 bits with the lowest first, in base64. It takes a
    quarter of the letters of the same numbers in JSON."""
    step = np.diff(np.asarray(values).astype(np.int64), prepend=0)
    out = bytearray()
    for v in np.where(step < 0, -2 * step - 1, 2 * step).tolist():
        while v > 127:
            out.append(v & 127 | 128)
            v >>= 7
        out.append(v)
    return base64.b64encode(bytes(out)).decode("ascii")


def _ground(roads: "Roads", view: Mapping, base: str) -> dict:
    """Where the map is on the earth, and the names of the places on it."""
    if view["own"]:
        return {"unit": view["own"]["unit"], "globe": view["own"]["globe"], "places": []}
    places, _ = roads.households.ground(base)
    found: dict[str, list[tuple[float, float]]] = {}
    for name, x, y in zip(places.names, places.x or (), places.y or ()):
        if name and x is not None and y is not None:
            found.setdefault(name, []).append((x, y))
    of = sorted(found.items(), key=lambda at: -len(at[1]))[:PLACES]
    return {
        "unit": places.unit,
        "globe": None if isinstance(places.globe, str) else asdict(places.globe),
        "places": [
            {
                "name": n,
                "x": round(sum(p[0] for p in at) / len(at)),
                "y": round(sum(p[1] for p in at) / len(at)),
                "n": len(at),
            }
            for n, at in of
            if len(at) > 1  # a name of one zone alone would be that zone
        ],
    }


# --------------------------------------------------------------------------- what the language model reads
def _words(view, its, asked, now, was, at, run, base) -> list[str]:
    onto = asked.show
    if onto == ROADS:
        names = its["names"] or [f"road {i}" for i in its["id"]]
        called = its["name"] if its["names"] else range(len(its["id"]))
        full = _most(its["runs"].get(run), "full", at, len(now))
        a, b = now, was
    else:
        lines = its["lines"]
        names, called = lines["name"], range(len(lines["id"]))
        a = _sum(lines["runs"].get(run), "boardings", at, len(names))
        b = None if was is None else _sum(lines["runs"].get(base), "boardings", at, len(names))
        full = None
    size = np.abs(a - b) if asked.change and b is not None else a
    best: dict[int, int] = {}
    for k in np.argsort(-size, kind="stable").tolist():
        name = called[k]
        if name >= 0 and name not in best and _told(a[k], 0 if b is None else b[k]):
            best[name] = k
        if len(best) == TOLD:
            break
    what = "vehicles" if onto == ROADS else "boardings"
    out = [f"Those that {'change' if asked.change else 'carry'} most, {what}:"]
    for name, k in best.items():
        line = f"- {names[name]}: {a[k]:,.0f}"
        if b is not None:
            line += f", {b[k]:,.0f} in {base} ({'new' if not b[k] else f'{100 * (a[k] - b[k]) / b[k]:+.1f}%'})"
        if full is not None:
            line += f", {full[k]:.0f}% full"
        out.append(line)
    return out
