"""Destination choice specs: ActivitySim's size terms, mode choice logsum and sample of alternatives.

An ActivitySim destination spec reads columns that ActivitySim's engine makes: the size term it builds from
destination_choice_size_terms.csv, the shadow prices, how often a zone was drawn in the sample, and
`mode_choice_logsum`. `destination` rewrites an imported spec to choicegraph's form: the size term as
`p.size_X[segment] * dest.X + ...` with its weights in the coefficients file, the logsum as `logsum.<model>`, one
`zone` alternative, and zones available where a size column is positive. A term keeps its coefficient, and a -999 row
is a rule of `availability:`. Three rows are left out, because choicegraph does what they do on its own: the shadow
price, the correction for the sample, both with a coefficient of 1, and the -999 of a zone with no size. Any other
row that reads one of those columns is reported as not converted.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

import polars as pl

from . import shared_coefficients, spec as imp
from .configs import Configs, read_table
from .periods import Periods, by_value
from .segments import segment_value
from .translate_expressions import ImportError_

# as translate_expressions.py writes the column; a trip's is by its purpose, size_terms.get(zone, purpose)
SIZE = "chooser.size_term"
_SIZE = r"chooser\.size_term\b(?: \* chooser\.shadow_price_size_term_adjustment\b)?"
SHADOW_PRICE = "chooser.shadow_price_utility_adjustment"
CORRECTION = "log(chooser.pick_count / chooser.prob)"
ENGINE = re.compile(r"\bchooser\.(?:size_term|shadow_price_\w+|pick_count|prob)\b")
_P = re.compile(r"\bp\.(\w+)")  # a coefficient, as a utility reads it


def size_terms(cfgs: Configs, selector: str) -> dict[str, dict[str, float]]:
    """segment -> {size column: weight} for one model selector of destination_choice_size_terms.csv."""
    path = cfgs.path("destination_choice_size_terms.csv")
    if path is None:
        return {}
    df = read_table(path, "model_selector", "segment").filter(pl.col("model_selector") == selector)
    out: dict[str, dict[str, float]] = {}
    for row in df.iter_rows(named=True):
        weights = {c: float(v) for c, v in row.items() if c not in ("model_selector", "segment") and v}
        out[str(row["segment"])] = {c: weight for c, weight in weights.items() if weight}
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


def destination(got: imp.Imported, yml: dict, cfgs: Configs, *, selector: str | None) -> bool:
    """Rewrite `got` in place as a destination choice. Returns whether it corrects for its sample."""
    segment_col = yml.get("CHOOSER_SEGMENT_COLUMN_NAME")
    # a person's segment is a number; a tour's (SEGMENTS) is its type, also where the yaml has ids (MWCOG)
    given = {} if yml.get("SEGMENTS") else yml.get("SEGMENT_IDS") or {}
    ids = {str(k): str(v) for k, v in given.items()}
    sizes = {n: weights for n, weights in size_terms(cfgs, selector or "").items() if not ids or n in ids}
    names = list(sizes)
    index_of = {n: ids.get(n, n) for n in names}  # a segment's value in the chooser column
    alts = got.yaml["alternatives"]
    by_segment = len(alts) > 1 and any(a in sizes for a in alts)  # a spec column per segment
    one_column = len(alts) == 1 and alts[0] in sizes  # the only segment: its coefficients are plain
    key = {"from": f"chooser.{segment_col}"} if segment_col else None
    if by_segment and not key:
        raise ImportError_("a destination spec with a column per segment needs CHOOSER_SEGMENT_COLUMN_NAME")
    if by_segment and (lost := [n for n in ids if n not in sizes or n not in alts]):
        raise ImportError_(
            f"its spec or destination_choice_size_terms.csv has nothing for the segment {', '.join(lost)}"
        )
    if by_segment and key:  # one spec column per segment: the coefficient is indexed by it
        got.coefficients = to_long(got.coefficients, index_of)
        got.sources = shared_coefficients.to_long(got.sources, index_of)
        got.yaml["utilities"] = [_by_key(u, str(segment_col)) for u in got.yaml["utilities"]]
        got.yaml["keys"] = {segment_col: {**key, "values": [segment_value(i) for i in index_of.values()]}}
    elif one_column:
        got.coefficients = to_long(got.coefficients, {alts[0]: ""})
        got.sources = shared_coefficients.to_long(got.sources, {alts[0]: ""})
        got.yaml["utilities"] = [u.replace("[alt]", "") for u in got.yaml["utilities"]]
    elif len(names) > 1 and key:
        got.yaml["keys"] = {segment_col: {**key, "values": [segment_value(i) for i in index_of.values()]}}
    else:
        got.coefficients = got.coefficients.with_columns(pl.col("index").fill_null(""))
    got.coefficients = got.coefficients.select("name", "index", "value")

    size_key = str(segment_col) if (by_segment or len(names) > 1) and segment_col else None
    size = _size(got, sizes, index_of, size_key, f"the selector '{selector}'")
    logsum = f"logsum.{Path(str(yml['LOGSUM_SETTINGS'])).stem}" if yml.get("LOGSUM_SETTINGS") else None
    return _rewrite(got, size, str(segment_col) if by_segment else None, index_of, logsum)


def trip_destination(got: imp.Imported, yml: dict, cfgs: Configs) -> bool:
    """Rewrite trip_destination.csv (or its sample spec) as a destination choice of trips: its spec columns are the
    trip's primary purpose (a coefficient row per purpose), its size term is by the stop's own purpose, and the
    mode logsums are the trip mode choice from the origin to the stop and from the stop to the half tour's end.
    Returns whether it corrects for its sample."""
    sizes = size_terms(cfgs, "trip")
    alts = [str(a) for a in got.yaml["alternatives"]]
    index_of = {n: n for n in sizes}
    keys = {
        "primary_purpose": {"from": "chooser.primary_purpose", "values": alts},
        "purpose": {"from": "chooser.purpose", "values": list(sizes)},
    }
    # a column per primary purpose -> rows by it
    got.coefficients = to_long(got.coefficients, {a: a for a in alts}).with_columns(pl.col("index").fill_null(""))
    got.sources = shared_coefficients.to_long(got.sources, {a: a for a in alts})
    got.yaml["utilities"] = [_by_key(u, "primary_purpose") for u in got.yaml["utilities"]]
    size = _size(got, sizes, index_of, "purpose", "the selector 'trip'")
    corrected = _rewrite(got, size, "primary_purpose", {a: a for a in alts}, None)
    got.yaml["keys"] = keys
    return corrected


def parking(got: imp.Imported, yml: dict) -> None:
    """Rewrite parking_location_choice.csv as a choice among zones: its spec columns are the trip's segments (a
    coefficient row for each), and the only zones to choose from are those that ALTERNATIVE_FILTER_COLUMN_NAME marks."""
    segment = str(yml["CHOOSER_SEGMENT_COLUMN_NAME"])
    columns = [str(a) for a in got.yaml["alternatives"]]
    got.coefficients = to_long(got.coefficients, {a: a for a in columns}).with_columns(pl.col("index").fill_null(""))
    got.sources = shared_coefficients.to_long(got.sources, {a: a for a in columns})
    got.yaml["utilities"] = [_by_key(u, segment) for u in got.yaml["utilities"]]
    _rewrite(got, None, segment, {a: a for a in columns}, None)
    rules = [f"alt.{yml['ALTERNATIVE_FILTER_COLUMN_NAME']}", (got.yaml.get("availability") or {}).get("zone")]
    got.yaml["availability"] = {"zone": " and ".join(filter(None, rules))}
    got.yaml["keys"] = {segment: {"from": f"chooser.{segment}", "values": [segment_value(a) for a in columns]}}
    ends = {"orig": yml.get("TRIP_ORIGIN", "origin"), "dest": yml.get("TRIP_DESTINATION", "destination")}
    od = {end: f"chooser.{column}" for end, column in ends.items()} | {"via": "alt"}
    if reads_trip_period(got):
        od["period"] = "chooser.trip_period"
    got.insert({"alternatives_from": "zones", "od": od})


def reads_trip_period(got: imp.Imported) -> bool:
    """Does the spec read a skim without a period of its own (ARC's all have one, ov.SOV_FREE_DISTANCE__MD)."""
    text = str([got.yaml["utilities"], got.yaml.get("availability")])
    return re.search(r"\b(?:od|do|ov|vd)\.(?!\w+__)\w+", text) is not None


def _size(
    got: imp.Imported, sizes: dict[str, dict[str, float]], index_of: dict, key: str | None, which: str
) -> tuple[str, str] | None:
    """The size term as a sum of the zone's columns, whose weights go in the coefficients of `got`, and the condition
    that makes a zone available. None for a spec that reads no size term and a config that has none."""
    columns = sorted({c for s in sizes.values() for c in s})
    if not columns:
        if any(SIZE in str(text) for text in (*got.yaml["utilities"], *(u.condition for u in got.unavailable))):
            raise ImportError_(
                f"it reads the size term, and destination_choice_size_terms.csv has no size terms for {which}"
            )
        return None
    index = f"[{key}]" if key else ""
    rows = [
        {"name": f"size_{c}", "index": index_of[n] if key else "", "value": w.get(c, 0.0)}
        for n, w in sizes.items()
        for c in columns
    ]
    size_rows = pl.DataFrame(rows, schema=got.coefficients.schema)
    got.coefficients = pl.concat([got.coefficients, size_rows])
    got.sources = pl.concat([got.sources, shared_coefficients.size_cells(size_rows)])
    return " + ".join(f"p.size_{c}{index} * dest.{c}" for c in columns), _available(sizes, index_of, key)


def size_of(got: imp.Imported) -> str | None:
    """The size term that `destination` wrote in the utilities, p.size_X[key] * dest.X + ..., None without one."""
    one = r"p\.size_\w+(?:\[\w+\])? \* dest\.\w+"
    found = (re.search(rf"{one}(?: \+ {one})*", str(term)) for term in got.yaml["utilities"])
    return next((m.group() for m in found if m), None)


def _rewrite(
    got: imp.Imported, size: tuple[str, str] | None, key: str | None, value_of: dict, logsum: str | None
) -> bool:
    """The utilities and availability of the one alternative, a zone, from the rows that read what ActivitySim's
    engine makes. `key` is the chooser column whose value picks the spec's column (`value_of`, by column), None for
    a spec of one column. Returns whether the spec corrects for its sample."""
    values: dict[str, set[float]] = {}
    for r in got.coefficients.iter_rows(named=True):
        values.setdefault(r["name"], set()).add(r["value"])
    labels = dict(enumerate(got.labels))
    utilities: list = []
    corrected = False
    for i, term in enumerate(map(str, got.yaml["utilities"])):
        coefficient, data = _parts(term)
        name = re.match(r"p\.(\w+)", coefficient)
        one = values.get(name.group(1)) == {1.0} if name else float(coefficient) == 1.0
        if one and data == SHADOW_PRICE:
            continue
        if one and data in (CORRECTION, f"min({CORRECTION}, 60)"):
            corrected = True
            continue
        if size is not None and SIZE in term:
            term = re.sub(rf"log\(1 \+ {_SIZE}\)", f"log(1 + {size[0]})", term if name or not one else data)
            term = re.sub(_SIZE, f"({size[0]})", term)
        if ENGINE.search(term):
            got.skipped.append((labels.get(i, ""), term, _why(term)))
            continue
        utilities.append(term.replace("chooser.mode_choice_logsum", logsum) if logsum else term)

    columns = [str(a) for a in got.yaml["alternatives"]]
    rules: dict[str, list[str]] = {}  # what makes a zone unavailable -> the spec's columns it does so in
    kept: dict[tuple[str, str, str], list[str]] = {}  # the same, a row of the spec at a time
    for u in got.unavailable:
        condition = u.condition
        if size is not None and _needs_no_size(ast.parse(condition, mode="eval").body):
            continue  # a zone with no size, which is not available to anyone
        if ENGINE.search(condition):
            left = (u.label, condition, f"-999 where {_why(condition)}")
            if left not in got.skipped:
                got.skipped.append(left)
            continue
        condition = condition.replace("chooser.mode_choice_logsum", logsum) if logsum else condition
        rules.setdefault(condition, []).append(str(u.alternative))
        kept.setdefault((u.label, u.coefficient, condition), []).append(str(u.alternative))
    got.unavailable = []
    for (label, coefficient, condition), those in kept.items():
        everywhere = key is None or set(those) == set(columns)
        where = None if everywhere else tuple(dict.fromkeys(those))
        got.unavailable.append(imp.Unavailable(label, "zone", coefficient, where, condition))
    available = [size[1]] if size is not None else []
    for condition, those in rules.items():
        if key is not None and set(those) != set(columns):  # only for the choosers of some of the spec's columns
            picked = " or ".join(f"chooser.{key} == {segment_value(str(value_of.get(a, a)))!r}" for a in those)
            condition = f"({condition}) and ({picked})"
        available.append(f"not ({condition})")

    got.yaml["alternatives"] = ["zone"]
    got.yaml["utilities"] = utilities or [0]
    if available:
        got.yaml["availability"] = {"zone": " and ".join(available)}
    else:
        got.yaml.pop("availability", None)
    return corrected


def left_out_of_the_sample(got: imp.Imported, sample: imp.Imported) -> list[str] | None:
    """How the spec draws its sample by itself: the coefficients to leave out of it, besides its logsums, which is none
    where the sample's own spec has the rest of its terms. None where that spec has a term, a value or a rule that this
    one has not."""
    if sample.skipped or got.yaml.get("availability") != sample.yaml.get("availability"):
        return None
    for block in ("keys", "attributes"):
        have = got.yaml.get(block) or {}
        if any(have.get(name) != text for name, text in (sample.yaml.get(block) or {}).items()):
            return None
    drawn = Counter(_with_values(sample))
    kept: list[str] = []
    out: list[str] = []
    for term, values in zip(map(str, got.yaml["utilities"]), _with_values(got)):
        if drawn[values]:
            drawn[values] -= 1
            kept.append(term)
        elif "logsum." not in term:
            out.append(term)
    read = set(_P.findall(" ".join(kept)))
    names = [next((name for name in _P.findall(term) if name not in read), None) for term in out]
    return None if drawn.total() or None in names else [str(name) for name in names]


def _with_values(got: imp.Imported) -> list[str]:
    """The utilities with the values of each coefficient in place of its name."""
    values: dict[str, list] = {}
    for name, *cell in got.coefficients.select("name", "index", "value").sort("index").iter_rows():
        values.setdefault(name, []).append(cell)
    return [_P.sub(lambda m: str(values.get(m[1])), str(term)) for term in got.yaml["utilities"]]


def _parts(term: str) -> tuple[str, str]:
    """A term's coefficient and what it multiplies, as spec.py writes them: `p.x[key] * data`, `0.5 * data`, `p.x`."""
    tree = ast.parse(term, mode="eval").body
    if isinstance(tree, ast.BinOp) and isinstance(tree.op, ast.Mult):
        return ast.unparse(tree.left), ast.unparse(tree.right)
    return term, "1"


def _why(text: str) -> str:
    """Why a row that reads a column of ActivitySim's engine is not converted."""
    if "chooser.shadow_price_" in text:
        return "it reads a shadow price other than ActivitySim's specs do, and choicegraph adds the prices itself"
    if SIZE in text:
        return "it reads the size term, which availability: cannot"
    return "it reads the draws of the sample other than ActivitySim's correction does, which choicegraph adds itself"


def _needs_no_size(tree: ast.expr) -> bool:
    """Does a condition hold only where the size term is zero."""
    if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And):
        return any(_needs_no_size(v) for v in tree.values)
    if (
        isinstance(tree, ast.Call)
        and ast.unparse(tree.func) == "where"
        and [ast.unparse(a) for a in tree.args[1:]]
        in (
            ["1", "0"],
            ["True", "False"],
        )
    ):
        return _needs_no_size(tree.args[0])
    return re.fullmatch(rf"(?:{_SIZE}|log\(1 \+ {_SIZE}\)) (?:==|<=) 0", ast.unparse(tree)) is not None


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
    if mode := yml.get("LOGSUM_SETTINGS"):
        top["logsums"] = dict.fromkeys(("trip_mode_out", "trip_mode_back"), Path(str(mode)).name)
    if yml.get("SAMPLE_SIZE"):
        top["sample"] = {"size": int(yml["SAMPLE_SIZE"]), "spec": f"{model}_sample.yaml"}
    return top


def _by_key(utility: str, segment_col: str) -> str:
    return re.sub(r"\[alt\]", f"[{segment_col}]", utility)


def _available(sizes: dict, index_of: dict, segment_col: str | None) -> str:
    """At least one of the size columns that matter for the chooser's segment is positive."""
    sets = {n: tuple(sorted(w)) for n, w in sizes.items()}
    if segment_col is None or len(set(sets.values())) == 1:
        return " + ".join(f"dest.{c}" for c in next(iter(sets.values()))) + " > 0"
    by_total: dict[str, list] = {}
    for n, cols in sets.items():
        total = " + ".join(f"dest.{c}" for c in cols) or "0"  # weights that are all 0
        by_total.setdefault(total, []).append(segment_value(index_of[n]))
    return per_segment(by_total, segment_col) + " > 0"


def per_segment(values: dict[str, list], segment_col: str | None) -> str:
    """The expression that holds for a chooser's segment. values: expression -> the segments it is for, as the chooser's
    column has them. The last one is also for any other segment."""
    *rest, (out, _) = values.items()
    for expression, segments in reversed(rest):
        cond = " or ".join(f"chooser.{segment_col} == {v!r}" for v in segments)
        out = f"where({cond}, {expression}, {out})"
    return out


def top_keys(yml: dict, cfgs: Configs, *, unit: str, model: str) -> dict:
    """The spec keys a destination choice has beside its utilities: who chooses, from where, how."""
    top: dict = {}
    if yml.get("CHOOSER_FILTER_COLUMN_NAME"):
        top["filter"] = f"chooser.{yml['CHOOSER_FILTER_COLUMN_NAME']}"
    top["alternatives_from"] = "zones"
    orig = "chooser.origin" if unit == "tours" else f"chooser.{yml.get('CHOOSER_ORIG_COL_NAME', 'home_zone_id')}"
    top["od"] = {"orig": orig, "period": "MD"}
    if mode := yml.get("LOGSUM_SETTINGS"):
        top["logsums"] = {Path(str(mode)).stem: str(mode)}
    if yml.get("SAMPLE_SIZE"):
        top["sample"] = {"size": int(yml["SAMPLE_SIZE"]), "spec": f"{model}_sample.yaml", "cap_at_available": True}
    return top


def chooser_block(yml: dict, cfgs: Configs, columns: dict, *, unit: str) -> tuple[dict, dict]:
    """prepare: derived: of a destination choice, and its logsum_inputs: what ActivitySim sets on the
    choosers before it computes the tour mode logsum of each zone. `columns` are the ones that the configs do not
    give: those of wiring.yaml, and the person's and household's that the logsum's spec reads."""
    segment_col = yml.get("CHOOSER_SEGMENT_COLUMN_NAME")
    ids = {str(k): str(v) for k, v in (yml.get("SEGMENT_IDS") or {}).items()}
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
            cond = " or ".join(f"{segment_col} == {segment_value(v)}" for v in values)
            expr = f"where({cond}, '{p}', {expr})"
    elif purpose:
        expr = f"'{purpose}'"
    elif unit == "tours" and len(yml.get("SEGMENTS") or []) > 1:
        expr = "tour_type"  # a tour's purpose is its type
    else:
        expr = f"'{(yml.get('SEGMENTS') or ['atwork'])[0]}'"
    orig = str(yml.get("CHOOSER_ORIG_COL_NAME", "home_zone_id"))
    if unit == "tours":  # a tour starts where its person is
        orig = f"person.{orig}"
    periods = Periods.read(cfgs)
    block: dict = {"tour_purpose": expr, "origin": orig}
    inputs: dict = {}
    if unit == "persons":
        block["destination"] = orig
    if by_segment:
        col = "tour_type" if unit == "tours" else str(segment_col)
        out_h, in_h = yml["OUT_PERIOD"], yml["IN_PERIOD"]
        block["out_period"] = by_value(col, ((k, repr(periods.label(int(v)))) for k, v in out_h.items()))
        block["in_period"] = by_value(col, ((k, repr(periods.label(int(v)))) for k, v in in_h.items()))
        durations = [(k, str(int(in_h[k]) - int(out_h[k]))) for k in out_h if k in in_h]
        block["duration"] = by_value(col, durations)  # logsum_inputs: holds constants only
        if unit == "persons":  # ARC's mode choice reads df.start/df.end when it has them (a tour's)
            block["start"] = by_value(col, ((k, str(int(v))) for k, v in out_h.items()))
            block["end"] = by_value(col, ((k, str(int(v))) for k, v in in_h.items()))
    elif out_hour is not None and in_hour is not None:
        block["out_period"] = repr(periods.label(out_hour))
        block["in_period"] = repr(periods.label(in_hour))
        if unit == "persons":
            block["duration"] = in_hour - out_hour
            block["start"], block["end"] = out_hour, in_hour
        else:
            inputs = {"duration": in_hour - out_hour, "start": out_hour, "end": in_hour}
    block.update(columns)
    if unit == "tours":
        inputs["number_of_participants"] = 1
        block.pop("number_of_participants", None)
    return block, inputs


def _one(value) -> int | None:
    """An hour that a yaml gives as a number or per segment: the one hour all segments share."""
    if isinstance(value, dict):
        values = set(value.values())
        return int(values.pop()) if len(values) == 1 else None
    return None if value is None else int(value)
