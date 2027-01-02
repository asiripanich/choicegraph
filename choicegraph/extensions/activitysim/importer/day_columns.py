"""The derived columns of trips by which `choicegraph ui` shows a household's day, which no model reads: `clock`, the hour at
which a period begins; `minutes`, how long a trip takes; `uses_car`, whether it takes one of the household's cars."""

from __future__ import annotations

import re

from .configs import Configs
from .periods import Periods
from .report import Report
from .translate_expressions import ImportError_

COLUMNS = ("clock", "minutes", "uses_car")
FIRST = 3  # ActivitySim's day begins at 3 in the morning, and the first of its periods with it
WALK, BIKE = 60 / 3, 60 / 12  # minutes for a mile, at ActivitySim's 3 and 12 miles an hour
_ALONE = re.compile(r"(DRIVE_?ALONE|SOV)\w*", re.IGNORECASE)
_LEFT = re.compile(r"(PNR|DRIVE)_\w+", re.IGNORECASE)  # the car stands at the station
_SHARED = re.compile(r"(SHARED?_?(RIDE)?_?|HOV|SR)\d\w*", re.IGNORECASE)
_SKIM = re.compile(r"\bod\.(\w+)")


def add_day_columns(entities: dict[str, dict], cfgs: Configs, spec: dict, report: Report) -> None:
    """Add them to the trips of entities.yaml, where the import made none of that name. spec: of trip_mode_choice, whose
    alternatives and skims say which modes are by car, and how long and how far a trip is."""
    trips = entities.setdefault("trips", {"key": "trip_id"})
    have = {*(trips.get("attrs") or ()), *(trips.get("derived") or {})}
    modes = [str(mode) for mode in spec.get("alternatives") or ()]
    add = dict(zip(COLUMNS, (_clock(cfgs), _minutes(cfgs, spec, modes), _uses_car(modes)), strict=True))
    add = {name: formula for name, formula in add.items() if formula and name not in have}
    trips["derived"] = {**(trips.get("derived") or {}), **add}
    if "clock" in add:
        report.notes.append(
            f"network_los.yaml counts the day in {_period_minutes(cfgs)} minutes: the app takes the first period to begin at "
            f"{FIRST}:00, as ActivitySim does (`clock` of trips in entities.yaml)"
        )
    if "minutes" in add:
        report.notes.append(
            "the app draws a trip as long as it takes by car, or on foot or by bike at 3 and 12 miles an hour; one by public "
            "transport takes longer than that (`minutes` of trips in entities.yaml)"
        )


def _period_minutes(cfgs: Configs) -> int:
    return int((cfgs.yaml("network_los").get("skim_time_periods") or {}).get("period_minutes") or 60)


def _clock(cfgs: Configs) -> str:
    """The hour at which the period of `depart` begins. "" for periods that are the hours of the day."""
    minutes = _period_minutes(cfgs)
    if minutes == 60:
        return ""
    return f"{FIRST} + (depart - 1) / 2" if minutes == 30 else f"{FIRST} + (depart - 1) * {minutes} / 60"


def _minutes(cfgs: Configs, spec: dict, modes: list[str]) -> str:
    """How long a trip takes in the middle of the day. "" where the mode choice reads no skim of the time by car."""
    skims = [name.partition("__")[0] for name in _SKIM.findall(str(spec))]
    car = next((s for s in skims if re.fullmatch(r"(SOV|DA)\w*TIME", s) and "TOLL" not in s), "")
    periods = Periods.read(cfgs)
    try:
        noon = periods.label(
            12 if _period_minutes(cfgs) == 60 else round((12 - FIRST) * 60 / _period_minutes(cfgs)) + 1
        )
    except ImportError_:
        return ""
    if not car:
        return ""

    def skim(name: str) -> str:
        return f"skim({name!r}, {noon!r}, origin, destination)"

    far = next((s for s in skims if s in ("SOV_DIST", "SOV_FREE_DISTANCE", "DIST")), "")
    out = skim(car)
    for mode, own, mile in (("BIKE", "DISTBIKE", BIKE), ("WALK", "DISTWALK", WALK)):
        miles = own if own in skims else far
        if mode in modes and miles:
            out = f"where(trip_mode == {mode!r}, {skim(miles)} * {mile:g}, {out})"
    return out


def _uses_car(modes: list[str]) -> str:
    """Whether a trip takes one of the household's cars for certain: a shared one may be a friend's, but for the household's
    own outing."""
    own = [m for m in modes if _ALONE.fullmatch(m) or _LEFT.fullmatch(m)]
    shared = [m for m in modes if _SHARED.fullmatch(m)]
    if not own:
        return ""
    return f"trip_mode in {own!r}" + (
        f" or (tour.tour_category == 'joint' and trip_mode in {shared!r})" if shared else ""
    )
