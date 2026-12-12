"""Shared helpers for the location, frequency and destination steps.

Everything here is either spec import plumbing (turning ActivitySim's segmented
columns into a coefficient template) or table bookkeeping (size terms, tour rows,
time windows). No choice logic lives here: the choices are the imported specs.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph import compile_model, load_spec
from asim_mtc import importer as imp, choosers
from asim_mtc.common import cfg, yaml_cfg, constants, TOUR_FLAGS, SPECS
from asim_mtc.inputs import period_of_hour

SRC = SPECS / "_src"                    # rewritten ActivitySim CSVs that the importer reads
MODE_NONTOUR = "tour_mode_nontour"      # tour mode spec as ActivitySim evaluates it for location logsums
NONTOUR_FLAGS = dict(TOUR_FLAGS, _DF_IS_TOUR=False, _HAVE_PARENT_TOURS=False, **{"has:tour_category": False})


# ---------------------------------------------------------------- mode logsum sub-model
def build_mode_nontour(out=SPECS):
    """tour_mode_choice as compute_location_choice_logsums runs it: choosers are persons_merged
    rows (no tour columns), so the preprocessor's _DF_IS_TOUR / 'tour_category' in df.columns
    resolve to False: one participant, not joint, not mandatory, no free parking."""
    y = yaml_cfg("tour_mode_choice.yaml")
    const = constants("tour_mode_choice.yaml")
    pre = y["nontour_preprocessor"]["SPEC"]
    derived, skipped_pre = imp.import_preprocessor(cfg(pre if pre.endswith(".csv") else pre + ".csv"),
                                                   constants=const, flags=NONTOUR_FLAGS)
    coefs = imp.read_coefficients(cfg(y["COEFFICIENTS"]))
    template = imp.read_template(cfg(y["COEFFICIENT_TEMPLATE"]))
    m = imp.import_spec(cfg(y["SPEC"]), coefs, model=MODE_NONTOUR, unit="tours", constants=const,
                        nests=y["NESTS"], template=template, segment="chooser.tour_purpose",
                        derived=derived, flags=NONTOUR_FLAGS,
                        od={"orig": "chooser.origin", "dest": "chooser.destination",
                            "period": "chooser.out_period", "back_period": "chooser.in_period"})
    m.skipped = skipped_pre + m.skipped
    m.write(out)
    return m


def compiled(env, name: str, sub: str | None = None):
    """env.model() compiles without sub-models; destination models need the mode logsum one."""
    key = f"{name}+{sub}" if sub else name
    if key not in env._models:
        subs = {sub: env.model(sub)} if sub else None
        env._models[key] = compile_model(load_spec(SPECS / f"{name}.yaml"), submodels=subs)
    return env._models[key]


# ---------------------------------------------------------------- segmented spec columns
_APPLY = re.compile(r"^(@?)(.*)\.apply\(np\.(\w+)\)\s*$", re.S)


def segmented_csv(spec_csv, coefs: dict, seg_columns: dict, name: str, drop_if=("pick_count",)):
    """ActivitySim spec with one coefficient column per segment -> one Coefficient column.

    seg_columns: spec column -> segment value (chooser column value). Rows whose cells
    agree across segments keep that cell; others get a synthetic coefficient name that the
    template maps to each segment's coefficient. Returns (csv path, template or None,
    rewritten rows, dropped rows)."""
    df = pl.read_csv(spec_csv, infer_schema=False, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    lab = df.columns[0]
    rows, template, rewritten, dropped = [], {}, [], []
    for i, r in enumerate(df.iter_rows(named=True)):
        label = (r.get(lab) or "").strip()
        expr = (r.get("Expression") or "").strip()
        if not expr or label.startswith("#"):
            continue
        if any(s in expr for s in drop_if):
            dropped.append((label, expr, "sample-of-alternatives correction (no sampling: full choice set)"))
            continue
        m = _APPLY.match(expr)
        if m:                                       # importer has no .apply(np.f); same maths as np.f(x)
            new = f"@np.{m.group(3)}({m.group(2)})"
            rewritten.append((label, expr, new))
            expr = new
        cells = {seg: (r.get(col) or "").strip() for col, seg in seg_columns.items()}

        def norm(c):
            try:
                return float(c)
            except ValueError:
                return coefs[c] if coefs.get(c, 0) <= imp.UNAVAILABLE else c
        vals = {s: norm(c) for s, c in cells.items() if c != ""}
        uniq = set(vals.values())
        if len(uniq) == 1 and len(vals) == len(cells):
            v = uniq.pop()
            cell = v if isinstance(v, str) else repr(float(v))
        else:
            cell = f"seg_{name}_{i}"
            template[cell] = {str(s): (v if isinstance(v, str) else float(v)) for s, v in vals.items()}
            for s in cells:                         # empty cell = 0 for that segment
                template[cell].setdefault(str(s), 0.0)
        rows.append({"Label": label or f"row{i}", "Description": "", "Expression": expr, "Coefficient": cell})
    SRC.mkdir(parents=True, exist_ok=True)
    path = SRC / f"{name}.csv"
    pl.DataFrame(rows).write_csv(path)
    return path, (template or None), rewritten, dropped


def size_where(seg_col: str | None, size_names: dict) -> str:
    """size_term as a derived variable: the zone's size column of the chooser's segment.
    size_names: segment value -> size column suffix (zones.size_<suffix>)."""
    items = list(size_names.items())
    if seg_col is None or len(items) == 1:
        return f"dest.size_{items[0][1]}"
    out = f"dest.size_{items[-1][1]}"
    for s, suffix in reversed(items[:-1]):
        val = repr(s) if isinstance(s, str) else s
        out = f"where(chooser.{seg_col} == {val}, dest.size_{suffix}, {out})"
    return out


def import_location(spec_yaml: str, model: str, unit: str, seg_col: str | None, seg_columns: dict,
                    size_names: dict, orig_col: str, spec_key: str = "SPEC"):
    """Destination/location model, full choice set, size term and mode logsum sub-model.

    size_names: segment value -> size column suffix (zones.size_<suffix>)."""
    y = yaml_cfg(spec_yaml)
    const = constants(spec_yaml)
    coefs = imp.read_coefficients(cfg(y["COEFFICIENTS"]))
    path, template, rewritten, dropped = segmented_csv(cfg(y[spec_key]), coefs, seg_columns, model)
    size = size_where(seg_col, size_names)
    m = imp.import_spec(path, coefs, model=model, unit=unit, constants=const,
                        names={"shadow_price_size_term_adjustment": 1, "shadow_price_utility_adjustment": 0,
                               "mode_choice_logsum": f"logsum.{MODE_NONTOUR}"},
                        template=template, segment=f"chooser.{seg_col}" if template else None,
                        alternatives_from="zones", od={"orig": f"chooser.{orig_col}", "period": "MD"},
                        derived={"size_term": size})
    m.skipped = dropped + m.skipped
    m.rewritten = rewritten
    m.write(SPECS)
    return m


def import_sample(spec_yaml: str, model: str, unit: str, seg_col, seg_columns: dict, size_names: dict,
                  orig_col: str):
    """The SAMPLE_SPEC of a location model (no mode logsum) as <model>_sample: used only by the
    check, to compute what ActivitySim's sampled choice gives in expectation."""
    return import_location(spec_yaml, f"{model}_sample", unit, seg_col, seg_columns, size_names, orig_col,
                           spec_key="SAMPLE_SPEC")


# ---------------------------------------------------------------- size terms
def size_terms(lu: pl.DataFrame, selector: str) -> pl.DataFrame:
    """destination_choice_size_terms.csv for one model_selector: zones x segment (raw, no scaling,
    as ActivitySim with shadow pricing off). Columns size_<segment>."""
    st = pl.read_csv(cfg("destination_choice_size_terms.csv"), comment_prefix="#").filter(
        pl.col("model_selector") == selector)
    cols = [c for c in st.columns if c not in ("model_selector", "segment")]
    out = {}
    for r in st.iter_rows(named=True):
        out[f"size_{r['segment']}"] = sum(float(r[c]) * lu[c].cast(pl.Float64) for c in cols if float(r[c]) != 0) \
            if any(float(r[c]) != 0 for c in cols) else pl.Series(np.zeros(lu.height))
    return lu.with_columns(**out)


# ---------------------------------------------------------------- choosers
def persons_merged(persons, households, lu):
    p = choosers.merged(persons, households, "household_id")
    p = choosers.merged(p, lu.rename({"zone_id": "home_zone_id"}), "home_zone_id")
    if "auto_ownership" not in p.columns and "auto_ownership_input" in p.columns:
        p = p.with_columns(auto_ownership=pl.col("auto_ownership_input"))
    return p


def logsum_columns(df, orig_col, out_hour, in_hour, purpose):
    """What compute_location_choice_logsums adds: fixed periods and duration, the purpose segment."""
    out_p, in_p = period_of_hour(np.array([out_hour]))[0], period_of_hour(np.array([in_hour]))[0]
    purpose_expr = purpose if isinstance(purpose, pl.Expr) else pl.lit(purpose)
    return df.with_columns(origin=pl.col(orig_col).cast(pl.Int64), destination=pl.col(orig_col).cast(pl.Int64),
                           out_period=pl.lit(out_p), in_period=pl.lit(in_p),
                           duration=pl.lit(float(in_hour - out_hour)), tour_purpose=purpose_expr)


# ---------------------------------------------------------------- tours
def create_tours(counts: pl.DataFrame, parent_col: str, types: list, category: str) -> pl.DataFrame:
    """ActivitySim create_tours: one row per tour from a (parent x tour_type) count table.
    Order within a parent follows the alternatives' column order, as in ActivitySim."""
    long = counts.select(parent_col, *types).unpivot(index=parent_col, on=types, variable_name="tour_type",
                                                     value_name="n").filter(pl.col("n") > 0)
    order = {t: i for i, t in enumerate(types)}
    long = long.with_columns(_o=pl.col("tour_type").replace_strict(order, return_dtype=pl.Int32))
    long = long.sort(parent_col, "_o")
    rep = long.select(pl.all().repeat_by(pl.col("n"))).explode(pl.all())
    rep = rep.with_columns(tour_type_num=(pl.int_range(pl.len()).over(parent_col, "tour_type") + 1).cast(pl.Int8),
                           tour_type_count=pl.col("n").cast(pl.Int8),
                           tour_num=(pl.int_range(pl.len()).over(parent_col) + 1).cast(pl.Int8))
    rep = rep.with_columns(tour_count=pl.len().over(parent_col).cast(pl.Int8),
                           tour_category=pl.lit(category), number_of_participants=pl.lit(1, pl.Int8))
    return rep.drop("n", "_o")


def assign_tour_ids(tours: pl.DataFrame, new: pl.DataFrame) -> pl.DataFrame:
    """Chain contract: tour_id = max existing + 1.. in (household_id, person_id, tour_type, tour_type_num) order."""
    start = int(tours["tour_id"].max()) if tours is not None and tours.height else 0
    new = new.sort("household_id", "person_id", "tour_type", "tour_type_num")
    return new.with_columns(tour_id=pl.int_range(start + 1, start + 1 + new.height, dtype=pl.Int64))


def append_tours(tours, new):
    if tours is None or tours.height == 0:
        return new
    new = new.with_columns(*[pl.lit(None).cast(tours.schema[c]).alias(c) for c in tours.columns if c not in new.columns])
    cast = {c: tours.schema[c] for c in new.columns if c in tours.columns}
    new = new.with_columns(*[pl.col(c).cast(t, strict=False) for c, t in cast.items()])
    tours = tours.with_columns(*[pl.lit(None).cast(new.schema[c]).alias(c) for c in new.columns if c not in tours.columns])
    return pl.concat([tours, new.select(tours.columns)], how="vertical_relaxed")


# ---------------------------------------------------------------- time windows
MIN_P, MAX_P = 5, 23
I_START, I_END, I_MIDDLE = 2, 4, 7


def windows_from_tours(person_ids, spans) -> np.ndarray:
    """ActivitySim timetable: columns 4..24 (one padding period each side); a tour from s to e
    marks s START, (s, e) MIDDLE, e END (OR-ed), s == e START_END. spans: (person_id, start, end)."""
    ids = np.asarray(person_ids)
    pos = {int(p): i for i, p in enumerate(ids)}
    W = np.zeros((len(ids), MAX_P - MIN_P + 3), dtype=np.int8)
    for pid, s, e in spans:
        if pid not in pos or s is None or e is None or np.isnan(s):
            continue
        s, e = int(s), int(e)
        row = np.zeros(W.shape[1], dtype=np.int8)
        cs, ce = s - (MIN_P - 1), e - (MIN_P - 1)
        if s == e:
            row[cs] = I_START | I_END
        else:
            row[cs] = I_START
            row[cs + 1:ce] = I_MIDDLE
            row[ce] = I_END
        W[pos[pid]] |= row
    return W


def max_window(W: np.ndarray) -> np.ndarray:
    """person_max_window: longest run of periods that are not in the middle of a tour
    (the padding columns at both ends are excluded, as in ActivitySim's rle)."""
    avail = (W != I_MIDDLE)[:, 1:-1]
    best = np.zeros(len(W), dtype=np.int64)
    run = np.zeros(len(W), dtype=np.int64)
    for j in range(avail.shape[1]):
        run = np.where(avail[:, j], run + 1, 0)
        best = np.maximum(best, run)
    return best


class Timer:
    def __init__(self):
        self.t0 = time.perf_counter()

    def __call__(self):
        return round(time.perf_counter() - self.t0, 2)
