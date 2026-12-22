"""Destination choice specs: ActivitySim's size terms, mode choice logsum and sample of alternatives.

An ActivitySim destination spec has rows no utility term can stand for: the log of a size term
that ActivitySim builds from destination_choice_size_terms.csv, the shadow price and sampling
corrections that the engine applies itself, and `mode_choice_logsum`. `destination` rewrites an
imported spec to choicegraph's form: the size term as a `log(1 + p.size_X[segment] * dest.X ...)`
utility with its weights in the coefficients file, the logsum as `logsum.<model>`, one
`zone` alternative, availability when no size term is positive.
"""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl

from . import spec as imp
from . import ties
from .configs import Configs

SKIP = ("shadow_price_utility_adjustment", "shadow_price_size_term_adjustment", "chooser.size_term", "pick_count")


def size_terms(cfgs: Configs, selector: str) -> dict[str, dict[str, float]]:
    """segment -> {size column: weight} for one model selector of destination_choice_size_terms.csv."""
    path = cfgs.path("destination_choice_size_terms.csv")
    if path is None:
        return {}
    lines = [ln for ln in path.read_text().splitlines() if not ln.lstrip().startswith("#")]
    df = pl.read_csv("\n".join(lines).encode())
    out: dict[str, dict[str, float]] = {}
    for row in df.filter(pl.col("model_selector") == selector).iter_rows(named=True):
        out[str(row["segment"])] = {
            c: float(v) for c, v in row.items() if c not in ("model_selector", "segment") and v not in (None, 0)
        }
    return out


def to_long(coefficients: pl.DataFrame, index_of: dict[str, str]) -> pl.DataFrame:
    """Coefficients with one column per alternative into name, index, value rows indexed by `index_of`."""
    columns = [c for c in coefficients.columns if c in index_of]
    rows: list[dict] = []
    for r in coefficients.iter_rows(named=True):
        wide = [(c, r[c]) for c in columns if r[c] is not None]
        if wide:
            rows += [{"name": r["name"], "index": index_of[c], "value": v} for c, v in wide]
        else:
            rows.append({"name": r["name"], "index": r["index"], "value": r["value"]})
    have: dict[str, set] = {}
    for r in rows:
        have.setdefault(r["name"], set()).add(r["index"])
    for name, seen in have.items():  # a segment whose cell was a plain 0 has no row yet
        if seen != {""}:
            rows += [
                {"name": name, "index": i, "value": 0.0} for i in dict.fromkeys(index_of.values()) if i not in seen
            ]
    return pl.DataFrame(rows, schema={"name": pl.String, "index": pl.String, "value": pl.Float64})


def destination(
    got: imp.Imported, yml: dict, cfgs: Configs, *, unit: str, selector: str | None, model: str
) -> list[str]:
    """Rewrite `got` in place as a destination choice; returns notes for the report."""
    notes: list[str] = []
    segment_col = yml.get("CHOOSER_SEGMENT_COLUMN_NAME")
    ids = {str(k): str(v) for k, v in (yml.get("SEGMENT_IDS") or {}).items()}
    sizes = size_terms(cfgs, selector or "")
    if not sizes:
        notes.append(f"{model}: no size terms for '{selector}' in destination_choice_size_terms.csv")
    names = list(sizes)
    index_of = {n: ids.get(n, n) for n in names}  # a segment's value in the chooser column
    alts = got.yaml["alternatives"]
    by_segment = len(alts) > 1 and any(a in sizes for a in alts)  # a spec column per segment
    one_column = len(alts) == 1 and alts[0] in sizes  # the only segment: its coefficients are plain
    key = {"from": f"chooser.{segment_col}"} if segment_col else None
    if by_segment and not key:
        raise imp.ImportError_("a destination spec with a column per segment needs CHOOSER_SEGMENT_COLUMN_NAME")
    if by_segment and key:  # one spec column per segment: the coefficient is indexed by it
        got.coefficients = to_long(got.coefficients, index_of)
        got.sources = ties.to_long(got.sources, index_of)
        got.yaml["utilities"] = [_by_key(u, str(segment_col)) for u in got.yaml["utilities"]]
        got.yaml["keys"] = {segment_col: {**key, "values": [_number(i) for i in index_of.values()]}}
    elif one_column:
        got.coefficients = to_long(got.coefficients, {alts[0]: ""})
        got.sources = ties.to_long(got.sources, {alts[0]: ""})
        got.yaml["utilities"] = [u.replace("[alt]", "") for u in got.yaml["utilities"]]
    elif len(names) > 1 and key:
        got.yaml["keys"] = {segment_col: {**key, "values": [_number(i) for i in index_of.values()]}}
    else:
        got.coefficients = got.coefficients.with_columns(pl.col("index").fill_null(""))
    got.yaml["alternatives"] = ["zone"]
    got.coefficients = got.coefficients.select("name", "index", "value")

    # the rows that stand for engine features, and the logsum
    stem = Path(str(yml.get("LOGSUM_SETTINGS", "tour_mode_choice.yaml"))).stem
    util = [u for u in got.yaml["utilities"] if not any(s in u for s in SKIP)]
    util = [u.replace("chooser.mode_choice_logsum", f"logsum.{stem}") for u in util]
    # the size term, in place of ActivitySim's util_size_variable row
    columns = sorted({c for s in sizes.values() for c in s})
    if columns:
        selector_expr = f"[{segment_col}]" if (by_segment or len(names) > 1) and segment_col else ""
        terms = [f"p.size_{c}{selector_expr} * dest.{c}" for c in columns]
        expr = "log(1 + " + " + ".join(terms) + ")"
        at = next((i for i, u in enumerate(util) if f"logsum.{stem}" in u), len(util))
        util.insert(at, expr)
        rows = [
            {"name": f"size_{c}", "index": index_of[n] if selector_expr else "", "value": w.get(c, 0.0)}
            for n, w in sizes.items()
            for c in columns
        ]
        got.coefficients = pl.concat([got.coefficients, pl.DataFrame(rows, schema=got.coefficients.schema)])
        got.sources = pl.concat([got.sources, ties.held_cells(pl.DataFrame(rows, schema=got.coefficients.schema))])
        got.yaml["availability"] = {"zone": _available(sizes, index_of, segment_col, selector_expr != "")}
    else:
        got.yaml.pop("availability", None)
    got.yaml["utilities"] = util
    got.skipped = [s for s in got.skipped if "size_term" not in str(s[1])]
    got.unavailable = []  # the one -999 row, "no attractions", is the availability above
    if not got.skipped:
        got.yaml.pop("not_imported", None)
    return notes


def trip_destination(got: imp.Imported, yml: dict, cfgs: Configs, *, model: str, sample: bool) -> list[str]:
    """Rewrite trip_destination.csv (or its sample spec) as a destination choice of trips: its spec columns are the
    trip's primary purpose (a coefficient row per purpose), its size term is by the stop's own purpose, and the
    mode logsums are the trip mode choice from the origin to the stop and from the stop to the half tour's end."""
    notes: list[str] = []
    sizes = size_terms(cfgs, "trip")
    if not sizes:
        notes.append(f"{model}: no size terms for 'trip' in destination_choice_size_terms.csv")
    alts = list(got.yaml["alternatives"])
    purposes = list(sizes)
    keys = {
        "primary_purpose": {"from": "chooser.primary_purpose", "values": alts},
        "purpose": {"from": "chooser.purpose", "values": purposes},
    }
    got.coefficients = to_long(got.coefficients, {a: a for a in alts})  # a column per primary purpose -> rows by it
    got.sources = ties.to_long(got.sources, {a: a for a in alts})
    util = [u.replace("[alt]", "[primary_purpose]") for u in got.yaml["utilities"] if not any(s in u for s in SKIP)]
    columns = sorted({c for s in sizes.values() for c in s})
    if columns:  # in place of ActivitySim's util_size_term row
        terms = [f"p.size_{c}[purpose] * dest.{c}" for c in columns]
        at = next((i for i, u in enumerate(util) if "logsum." in u), len(util))
        util.insert(at, "log(1 + " + " + ".join(terms) + ")")
        rows = [{"name": f"size_{c}", "index": n, "value": w.get(c, 0.0)} for n, w in sizes.items() for c in columns]
        size_rows = pl.DataFrame(rows, schema=got.coefficients.schema)
        got.coefficients = pl.concat([got.coefficients.with_columns(pl.col("index").fill_null("")), size_rows])
        got.sources = pl.concat([got.sources, ties.held_cells(size_rows)])
    # the one availability every purpose shares: a size term above zero, and what the rows say
    rest = [v for v in dict.fromkeys((got.yaml.get("availability") or {}).values())]
    attractions = _available(sizes, {n: n for n in purposes}, "purpose", True) if columns else None
    parts = ([attractions] if attractions else []) + rest
    if len(rest) > 1:
        raise imp.ImportError_("trip destination's rows make different zones unavailable for different purposes")
    got.yaml.pop("availability", None)
    if parts:
        got.yaml["availability"] = {"zone": " and ".join(parts)}
    got.yaml["alternatives"] = ["zone"]
    got.yaml["utilities"] = util
    got.yaml["keys"] = keys
    got.skipped = [s for s in got.skipped if not any(w in str(s[1]) for w in ("size_terms",))]
    got.unavailable = []
    if not got.skipped:
        got.yaml.pop("not_imported", None)
    return notes


def trip_top_keys(yml: dict, model: str) -> dict:
    """The spec keys a trip destination has beside its utilities: the zones, the od pair, the logsums and the sample."""
    top: dict = {
        "alternatives_from": "zones",
        "od": {
            "orig": "chooser.origin",
            "primary": f"chooser.{yml.get('PRIMARY_DEST') or 'tour_leg_dest'}",
            "period": "chooser.trip_period",
        },
    }
    stem = Path(str(yml.get("LOGSUM_SETTINGS", "trip_mode_choice.yaml"))).name
    top["logsums"] = {"trip_mode_out": stem, "trip_mode_back": stem}
    if yml.get("SAMPLE_SIZE"):
        top["sample"] = {"size": int(yml["SAMPLE_SIZE"]), "spec": f"{model}_sample.yaml"}
    return top


def _number(value: str):
    return int(value) if re.fullmatch(r"-?\d+", value) else value


def _by_key(utility: str, segment_col: str) -> str:
    return re.sub(r"\[alt\]", f"[{segment_col}]", utility)


def _available(sizes: dict, index_of: dict, segment_col: str | None, segmented: bool) -> str:
    """At least one of the size columns that matter for the chooser's segment is positive."""
    sets = {n: tuple(sorted(w)) for n, w in sizes.items()}
    if not segmented or len(set(sets.values())) == 1:
        return " + ".join(f"dest.{c}" for c in next(iter(sets.values()))) + " > 0"
    by_set: dict[tuple, list] = {}
    for n, cols in sets.items():
        by_set.setdefault(cols, []).append(index_of[n])
    items = [(" + ".join(f"dest.{c}" for c in cols), values) for cols, values in by_set.items()]
    expr = items[-1][0]
    for total, values in reversed(items[:-1]):
        cond = " or ".join(f"chooser.{segment_col} == {_number(v)!r}" for v in values)
        expr = f"where({cond}, {total}, {expr})"
    return expr + " > 0"


def period_label(cfgs: Configs, hour: int) -> str:
    """The skim period (network_los.yaml skim_time_periods) that an hour of the day falls in: ActivitySim puts
    an hour in the period it ends, so hour 5 is in (3, 5]."""
    spec = cfgs.yaml("network_los").get("skim_time_periods") or {}
    edges, labels = spec.get("periods") or [], spec.get("labels") or []
    for label, lo, hi in zip(labels, edges, edges[1:]):
        if lo < hour <= hi or (hour == lo == edges[0]):
            return str(label)
    raise imp.ImportError_(f"hour {hour} is in no skim period of network_los.yaml")


def top_keys(yml: dict, cfgs: Configs, *, unit: str, model: str) -> dict:
    """The spec keys a destination choice has beside its utilities: who chooses, from where, how."""
    top: dict = {}
    if yml.get("CHOOSER_FILTER_COLUMN_NAME"):
        top["filter"] = f"chooser.{yml['CHOOSER_FILTER_COLUMN_NAME']}"
    top["alternatives_from"] = "zones"
    orig = "chooser.origin" if unit == "tours" else f"chooser.{yml.get('CHOOSER_ORIG_COL_NAME', 'home_zone_id')}"
    top["od"] = {"orig": orig, "period": "MD"}
    stem = Path(str(yml.get("LOGSUM_SETTINGS", "tour_mode_choice.yaml"))).stem
    top["logsums"] = {stem: str(yml.get("LOGSUM_SETTINGS", "tour_mode_choice.yaml"))}
    if yml.get("SAMPLE_SIZE"):
        top["sample"] = {"size": int(yml["SAMPLE_SIZE"]), "spec": f"{model}_sample.yaml", "cap_at_available": True}
    return top


def chooser_block(
    yml: dict, cfgs: Configs, base: dict, extra: dict, segment_col: str | None, ids: dict, *, unit: str
) -> tuple[dict, dict]:
    """prepare: derived: of a destination choice, and its logsum_inputs: what ActivitySim sets on the
    choosers before it computes the tour mode logsum of each zone. `base` is the fixed columns of
    wiring.yaml, `extra` the person and household columns the logsum's spec reads."""
    out_hour, in_hour = (_one(yml.get(k)) for k in ("OUT_PERIOD", "IN_PERIOD"))
    by_segment = (
        isinstance(yml.get("OUT_PERIOD"), dict) and isinstance(yml.get("IN_PERIOD"), dict) and out_hour is None
    )  # hours that differ by purpose (MWCOG): a where() over the segment column
    purpose = yml.get("LOGSUM_TOUR_PURPOSE")
    if isinstance(purpose, dict):  # by segment name
        groups: dict[str, list] = {}
        for seg, p in purpose.items():
            groups.setdefault(str(p), []).append(ids.get(str(seg), str(seg)))
        items = list(groups.items())
        expr = f"'{items[-1][0]}'"
        for p, values in reversed(items[:-1]):
            cond = " or ".join(f"{segment_col} == {_number(v)}" for v in values)
            expr = f"where({cond}, '{p}', {expr})"
    elif purpose:
        expr = f"'{purpose}'"
    elif unit == "tours" and len(yml.get("SEGMENTS") or []) > 1:
        expr = "tour_type"  # a tour's purpose is its type
    else:
        expr = f"'{(yml.get('SEGMENTS') or ['atwork'])[0]}'"
    orig = str(yml.get("CHOOSER_ORIG_COL_NAME", "home_zone_id"))
    if unit == "tours":  # a tour starts where its person is
        orig = f"person.{yml.get('ORIG_ZONE_ID') or orig}"
    block: dict = {"tour_purpose": expr, "origin": orig}
    inputs: dict = {}
    if unit == "persons":
        block["destination"] = orig
    if by_segment:
        col = "tour_type" if unit == "tours" else str(segment_col)
        out_h, in_h = yml["OUT_PERIOD"], yml["IN_PERIOD"]
        block["out_period"] = _where_segment(col, {k: f"'{period_label(cfgs, int(v))}'" for k, v in out_h.items()})
        block["in_period"] = _where_segment(col, {k: f"'{period_label(cfgs, int(v))}'" for k, v in in_h.items()})
        durations = {k: str(int(in_h[k]) - int(out_h[k])) for k in out_h if k in in_h}
        block["duration"] = _where_segment(col, durations)  # logsum_inputs: holds constants only
        if unit == "persons":  # ARC's mode choice reads df.start/df.end when it has them (a tour's)
            block["start"] = _where_segment(col, {k: str(int(v)) for k, v in out_h.items()})
            block["end"] = _where_segment(col, {k: str(int(v)) for k, v in in_h.items()})
    elif out_hour is not None and in_hour is not None:
        block["out_period"] = f"'{period_label(cfgs, out_hour)}'"
        block["in_period"] = f"'{period_label(cfgs, in_hour)}'"
        if unit == "persons":
            block["duration"] = in_hour - out_hour
            block["start"], block["end"] = out_hour, in_hour
        else:
            inputs = {"duration": in_hour - out_hour}
    block.update(extra)
    block.update(base)
    if unit == "tours":
        inputs["number_of_participants"] = 1
        block.pop("number_of_participants", None)
    return block, inputs


def _where_segment(col: str, by_segment: dict[str, str]) -> str:
    """where(col == 'a', x, where(col == 'b', y, z)): one expression per segment, the last one the default."""
    items = [(str(k), v) for k, v in by_segment.items()]
    expr = items[-1][1]
    for key, value in reversed(items[:-1]):
        expr = f"where({col} == '{key}', {value}, {expr})"
    return expr


def _one(value) -> int | None:
    """An hour that a yaml gives as a number or per segment: the one hour all segments share."""
    if isinstance(value, dict):
        values = set(value.values())
        return int(values.pop()) if len(values) == 1 else None
    return None if value is None else int(value)
