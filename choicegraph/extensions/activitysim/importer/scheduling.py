"""Tour scheduling: the columns of the start-and-end alternatives, and the mode choice logsum that a
mandatory tour's spec reads (ActivitySim's `mode_choice_logsum`, computed for every alternative's periods)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import polars as pl

from . import spec as imp
from .configs import Configs

SEGMENTS_FILE = "tour_departure_and_duration_segments.csv"


def period_edges(cfgs: Configs) -> list[tuple[int, str]]:
    """The skim periods of network_los.yaml as (last hour, label): ActivitySim puts an hour in the period
    it ends (3 < hour <= 5), and neighbours with one label are one period."""
    spec = cfgs.yaml("network_los").get("skim_time_periods") or {}
    edges, labels = spec.get("periods") or [], spec.get("labels") or []
    if not edges or len(edges) != len(labels) + 1:
        raise imp.ImportError_("network_los.yaml has no skim_time_periods")
    out: list[tuple[int, str]] = []
    for hi, label in zip(edges[1:], labels):
        if out and out[-1][1] == label:
            out[-1] = (int(hi), str(label))
        else:
            out.append((int(hi), str(label)))
    return out


def _chain(column: str, pairs: Sequence[tuple[Any, str]], test: str) -> str:
    """where(column <= 5, 'EA', where(column <= 9, 'AM', ... 'EV')): the last pair is the else."""
    expr = pairs[-1][1]
    for key, value in reversed(pairs[:-1]):
        expr = f"where({column} {test} {key if isinstance(key, int) else repr(key)}, {value}, {expr})"
    return expr


def tdd_columns(cfgs: Configs, parts: list[str]) -> dict[str, str]:
    """The derived columns of the tdd_alts table: the duration; with a logsum also the skim periods of the
    start and end hours and, for each tour type, the duration the logsum is computed for (from each
    period's representative start and end in tour_departure_and_duration_segments.csv)."""
    out = {"duration": "end - start"}
    if not parts:
        return out
    periods = period_edges(cfgs)
    for column, hour in (("out_period", "start"), ("in_period", "end")):
        out[column] = _chain(hour, [(hi, repr(label)) for hi, label in periods], "<=")
    path = cfgs.path(SEGMENTS_FILE)
    if path is None:  # ARC's: each alternative's own duration is read (logsum below)
        return out
    rows = pl.read_csv(path, comment_prefix="#", infer_schema=False).filter(pl.col("tour_purpose").is_not_null())
    for part in parts:
        mine = {r["time_period"]: r for r in rows.iter_rows(named=True) if r["tour_purpose"].strip() == part}
        if not mine:
            raise imp.ImportError_(f"{SEGMENTS_FILE} has no rows for {part} tours")
        try:
            end = [(label, str(int(mine[label]["end"]))) for _, label in periods]
            start = [(label, str(int(mine[label]["start"]))) for _, label in periods]
        except KeyError as exc:
            raise imp.ImportError_(f"{SEGMENTS_FILE} has no {part} row for period {exc}") from None
        out[f"ls_duration_{part}"] = f"{_chain('in_period', end, '==')}\n- {_chain('out_period', start, '==')}"
    return out


def logsum(got: imp.Imported, yml: dict, part: str, *, segments: bool = True, stem_file: str | None = None) -> bool:
    """Rewrite the spec's `mode_choice_logsum` as the engine's logsum of the tour mode choice, computed
    for each alternative's periods, and for the periods' representative duration where the configs give one (segments),
    else the alternative's own, as ActivitySim does. False when the spec has no such row."""
    file = str(stem_file or yml.get("LOGSUM_SETTINGS") or "tour_mode_choice.yaml")
    stem = Path(file).stem
    util = [u.replace("chooser.mode_choice_logsum", f"logsum.{stem}") for u in got.yaml["utilities"]]
    if not any(f"logsum.{stem}" in u for u in util):
        return False
    got.yaml["utilities"] = util
    got.yaml["logsums"] = {stem: file}
    duration = f"alt.ls_duration_{part}" if segments else "alt.duration"
    got.yaml["logsum_inputs"] = {
        stem: {"out_period": "alt.out_period", "in_period": "alt.in_period", "duration": duration}
    }
    return True


def max_duration(cfgs: Configs) -> int:
    """The longest tour the start-and-end alternatives allow: the hours (or half hours) a leg's stops can take."""
    path = cfgs.path("tour_departure_and_duration_alternatives.csv")
    if path is None:
        raise imp.ImportError_("tour_departure_and_duration_alternatives.csv is not in the configs folders")
    table = pl.read_csv(path, comment_prefix="#", infer_schema=False).select(pl.all().cast(pl.Int64))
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
