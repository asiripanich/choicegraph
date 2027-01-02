"""Tour scheduling: which spec ActivitySim schedules a tour with, the columns of the start-and-end alternatives, and the
mode choice logsum that a mandatory tour's spec reads (ActivitySim's `mode_choice_logsum`, computed for every
alternative's periods)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from . import spec as imp
from .configs import Configs, header, read_table
from .periods import Periods, by_value
from .translate_expressions import ImportError_

SEGMENTS_FILE = "tour_departure_and_duration_segments.csv"


@dataclass(frozen=True)
class Part:
    """The tours that one step schedules: those of some tour types, which ActivitySim gives one spec."""

    name: str  # the step is <model>_<name>
    spec: str  # the spec's name in SPEC_SEGMENTS
    tours: tuple[str, ...]  # their types, as TOUR_SPEC_SEGMENTS has them
    filter: str  # the test that picks them


def parts(wired: dict, yml: dict, cfgs: Configs) -> tuple[list[Part], list[str]]:
    """The steps of a tour scheduling model, in the order ActivitySim schedules a person's tours in, and what the report
    says of a tour type or a spec that is left over. ActivitySim finds a tour's type in TOUR_SPEC_SEGMENTS, which names
    its spec, and the spec's files in SPEC_SEGMENTS under that name. It reads no SPEC beside them.
    wired: wiring.yaml's spec: and tours: of the model."""
    spec_of = {str(k): str(v) for k, v in (yml.get("TOUR_SPEC_SEGMENTS") or {}).items()}
    specs = yml.get("SPEC_SEGMENTS") or {}
    if not spec_of:
        if specs:
            raise ImportError_(
                "SPEC_SEGMENTS without TOUR_SPEC_SEGMENTS, which ActivitySim stops on: it says no tour's spec"
            )
        return [], []
    if lost := sorted({spec for spec in spec_of.values() if spec not in specs}):
        raise ImportError_(f"TOUR_SPEC_SEGMENTS names {', '.join(lost)}, which SPEC_SEGMENTS does not have")
    base, test = (wired.get("spec") or {}).get("filter"), wired["tours"]
    # a person's non-mandatory tours are numbered in the order of their types, and scheduled by number
    types = list(test) if isinstance(test, dict) else _tour_types(cfgs) or list(spec_of)
    hours = _hours(cfgs) if yml.get("LOGSUM_SETTINGS") else {}
    runs: list[list[str]] = []  # types that follow each other with one spec, and one set of hours for its logsum
    for tour in (t for t in types if t in spec_of):
        alike = runs and (spec_of[runs[-1][0]], hours.get(runs[-1][0])) == (spec_of[tour], hours.get(tour))
        if alike:
            runs[-1].append(tour)
        else:
            runs.append([tour])
    out = []
    for run in runs:
        spec = spec_of[run[0]]
        alone = sum(spec_of[other[0]] == spec for other in runs) == 1 or run[0] == spec
        picks = [test[t] if isinstance(test, dict) else f"chooser.tour_type == '{t}'" for t in run]
        pick = (wired.get("together") or {}).get(" and ".join(run)) or " or ".join(picks)
        if base:
            pick = f"({base}) and " + (f"({pick})" if len(run) > 1 else pick)
        out.append(Part(spec if alone else f"{spec}_{run[0]}", spec, tuple(run), pick))
    notes = [
        f"TOUR_SPEC_SEGMENTS gives no spec for the {tour} tours, so ActivitySim gives them no hours, nor does the project"
        for tour in types
        if tour not in spec_of
    ]
    notes += [
        f"TOUR_SPEC_SEGMENTS has {tour}, which is no type of the model's tours, so its spec {spec_of[tour]} is not used for it"
        for tour in spec_of
        if tour not in types
    ]
    used = {part.spec for part in out}
    notes += [
        f"SPEC_SEGMENTS has {spec}, which TOUR_SPEC_SEGMENTS gives to no tour of the model, so nothing uses it"
        for spec in map(str, specs)
        if spec not in used
    ]
    return out, notes


def _tour_types(cfgs: Configs) -> list[str]:
    """The non-mandatory tour types, in the order a person's tours are numbered."""
    path = cfgs.path("non_mandatory_tour_frequency_alternatives.csv")
    if path is None:
        return []
    return [c for c in header(path) if c != "tot_tours"]


def _hours(cfgs: Configs) -> dict[str | None, dict[str, tuple[str, str]]]:
    """tour_departure_and_duration_segments.csv: tour type -> period -> the start and end that stand for it. None: the
    rows of every type that has none of its own."""
    path = cfgs.path(SEGMENTS_FILE)
    if path is None:
        return {}
    out: dict[str | None, dict[str, tuple[str, str]]] = {}
    for row in read_table(path, "time_period", "start", "end").iter_rows(named=True):
        if row["time_period"]:
            tour = (row.get("tour_purpose") or "").strip() or None
            out.setdefault(tour, {})[row["time_period"].strip()] = (row["start"].strip(), row["end"].strip())
    return out


def tdd_columns(cfgs: Configs, parts: Sequence[Part], reads_hours: bool) -> dict[str, str]:
    """The derived columns of the tdd_alts table that a logsum reads: the duration, the skim periods of the
    start and end hours and, for each part's tours, the duration the logsum is computed for (from each
    period's representative start and end in tour_departure_and_duration_segments.csv), and these two if it reads them."""
    periods = Periods.read(cfgs)
    out = {
        "duration": "end - start",
        "out_period": periods.expression("start"),
        "in_period": periods.expression("end"),
    }
    hours = _hours(cfgs)
    if not hours:  # ARC's: each alternative's own duration is read (logsum below)
        return out
    for part in parts:
        mine = hours.get(part.tours[0]) or hours.get(None)
        if not mine:
            raise ImportError_(f"{SEGMENTS_FILE} has no rows for {part.tours[0]} tours")
        try:
            start, end = ([(label, str(int(mine[label][i]))) for _, label in periods.ends] for i in (0, 1))
        except KeyError as exc:
            raise ImportError_(f"{SEGMENTS_FILE} has no {part.tours[0]} row for period {exc}") from None
        out[f"ls_duration_{part.name}"] = f"{by_value('in_period', end)}\n- {by_value('out_period', start)}"
        if reads_hours:
            out |= {
                f"ls_{at}_{part.name}": by_value(f"{way}_period", of)
                for at, way, of in (("start", "out", start), ("end", "in", end))
            }
    return out


def logsum(got: imp.Imported, yml: dict, part: Part, *, segments: bool = True, reads_hours: bool = False) -> bool:
    """Rewrite the spec's `mode_choice_logsum` as the engine's logsum of the tour mode choice, computed
    for each alternative's periods, and for the periods' representative duration where the configs give one (segments),
    else the alternative's own, as ActivitySim does. reads_hours: the mode choice asks for a tour's start and end too,
    which it has with segments alone. False when the spec has no such row."""
    file = str(yml.get("LOGSUM_SETTINGS") or "tour_mode_choice.yaml")
    stem = Path(file).stem
    util = [u.replace("chooser.mode_choice_logsum", f"logsum.{stem}") for u in got.yaml["utilities"]]
    if not any(f"logsum.{stem}" in u for u in util):
        return False
    got.yaml["utilities"] = util
    got.yaml["logsums"] = {stem: file}
    given: dict[str, str | bool] = {
        "out_period": "alt.out_period",
        "in_period": "alt.in_period",
        "duration": "alt.duration",
    }
    if segments:
        given |= {
            column: f"alt.ls_{column}_{part.name}"
            for column in ("duration", *(("start", "end") if reads_hours else ()))
        }
    elif reads_hours:
        given["has_hours"] = False
    got.yaml["logsum_inputs"] = {stem: given}
    return True


def max_duration(cfgs: Configs) -> int:
    """The longest tour the start-and-end alternatives allow: the hours (or half hours) a leg's stops can take."""
    path = cfgs.file("tour_departure_and_duration_alternatives.csv")
    assert path is not None
    table = read_table(path, "start", "end").select(pl.col("start", "end").cast(pl.Int64))
    return int((table["end"] - table["start"]).max())  # type: ignore[arg-type]


def schedule_alternatives(cfgs: Configs) -> pl.DataFrame:
    """trip_scheduling_choice's alternatives: every pair of hours a tour spends on its stops out and back that fit
    in the longest tour. ActivitySim builds them for each tour in code (the main leg takes the rest)."""
    longest = max_duration(cfgs)
    pairs = [(out, back) for out in range(longest + 1) for back in range(longest + 1 - out)]
    return pl.DataFrame(
        {
            "alt": range(len(pairs)),
            "outbound_duration": [o for o, _ in pairs],
            "inbound_duration": [i for _, i in pairs],
        }
    )


GENERATED = {
    "trip_scheduling_choice_alternatives.csv": schedule_alternatives
}  # files wiring.yaml names that no config has
