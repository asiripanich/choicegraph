"""Joint tour frequency: how many joint tours of which purposes a household makes (21 alternatives).

ActivitySim: joint_tour_frequency.yaml / .csv / _coefficients.csv / _alternatives.csv,
joint_tour_frequency_annotate_households_preprocessor.csv, abm/models/joint_tour_frequency.py
(choosers = households with participates_in_jtf_model; tours from the chosen alternative via
process_joint_tours; point person = PNUM 1).

Port:
* the utility spec is imported directly. Its cells of the form "2 * coef_x" needed a small
  additive importer change (asim_mtc/importer.py: the factor goes on the data side).
* the preprocessor is Python (joint_common): its lambdas count persons by type and CDAP
  activity per household, and hh_time_window_overlap reads the timetable of mandatory tours;
  neither is an expression over one chooser row.
* run() adds households.joint_tour_frequency / num_hh_joint_tours and the joint tour rows.
"""

from __future__ import annotations

import time

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RESULTS, RUNS
from asim_mtc.models import joint_common as jc

STEP = "joint_tour_frequency"
TOUR_TYPES = ["shopping", "othmaint", "eatout", "social", "othdiscr"]
TRACES = {304071: RUNS / "trace" / "trace" / STEP, 2518598: RUNS / "trace_A_2518598" / "trace" / STEP}


def alternatives() -> pl.DataFrame:
    return pl.read_csv(cfg("joint_tour_frequency_alternatives.csv"), comment_prefix="#")


# ---------------------------------------------------------------- build
def build(out=SPECS):
    y = yaml_cfg("joint_tour_frequency.yaml")
    coefs = imp.read_coefficients(cfg(y["COEFFICIENTS"]))
    m = imp.import_spec(
        cfg(y["SPEC"]),
        coefs,
        model=STEP,
        unit="households",
        constants=constants("joint_tour_frequency.yaml"),
        header="joint tour frequency (imported from joint_tour_frequency.csv; "
        "preprocessor columns computed in asim_mtc/models/joint_tour_frequency.py)",
    )
    m.write(out)
    return {"rows": m.rows, "skipped": m.skipped}


# ---------------------------------------------------------------- glue
def chooser_table(households, persons, tours, lu) -> pl.DataFrame:
    """joint_tour_frequency_annotate_households_preprocessor, for the participating households.
    `tours` = the tours scheduled so far (mandatory tours with start/end)."""
    c = constants("joint_tour_frequency.yaml")
    full, part = c.get("PEMPLOY_FULL", 1), c.get("PEMPLOY_PART", 2)
    h = households.filter(pl.col("participates_in_jtf_model"))
    pe, pt, act = pl.col("pemploy"), pl.col("ptype"), pl.col("cdap_activity").cast(pl.String)
    counts = {}
    for a, tag in (("H", "home"), ("N", "nonmand"), ("M", "mand")):
        counts[f"cdap_{tag}_full_max3"] = (pe == full) & (act == a)
        counts[f"cdap_{tag}_part_max3"] = (pe == part) & (act == a)
        counts[f"cdap_{tag}_nonwork_max3"] = (pt == 4) & (act == a)
        counts[f"cdap_{tag}_retired_max3"] = (pt == 5) & (act == a)
        counts[f"cdap_{tag}_univ_driving_max3"] = pt.is_in([3, 6]) & (act == a)
        counts[f"cdap_{tag}_nondriving_child_max3"] = pt.is_in([7, 8]) & (act == a)
    h = jc.ptype_counts(h, persons, counts).with_columns(pl.col(k).clip(0, 3) for k in counts)
    ov = jc.hh_overlaps(h, persons, tours)
    h = h.join(
        ov.rename(
            {
                "aa": "time_window_overlap_adult",
                "cc": "time_window_overlap_child",
                "ac": "time_window_overlap_adult_child",
            }
        ),
        on="household_id",
        how="left",
    )
    h = h.with_columns(
        log_time_window_overlap_adult=_log1p16(h["time_window_overlap_adult"]),
        log_time_window_overlap_child=_log1p16(h["time_window_overlap_child"]),
        log_time_window_overlap_adult_child=_log1p16(h["time_window_overlap_adult_child"]),
        income_between_50_and_100=(pl.col("income") > 50000) & (pl.col("income") <= 100000),
        income_greater_than_100=pl.col("income") > 100000,
        income_missing=pl.lit(0),
    )
    h = h.join(
        lu.select(
            pl.col("zone_id").alias("home_zone_id"), pl.col("nmRetail").alias("non_motorized_retail_accessibility")
        ),
        on="home_zone_id",
        how="left",
    )
    return h


def _log1p16(x: pl.Series) -> pl.Series:
    """np.log1p of ActivitySim's int8 overlaps is float16; reproduced so traced utilities match exactly."""
    return pl.Series(np.log1p(x.to_numpy().astype(np.int8)).astype(np.float64))


def bind(env, ch):
    return env.model(STEP).bind(env.ctx({"households": ch}, {"households": "household_id"}))


def make_tours(choice: pl.DataFrame, persons: pl.DataFrame, households: pl.DataFrame, first_id: int) -> pl.DataFrame:
    """process_joint_tours: one row per tour of the chosen alternative, in the order of the
    alternatives file's columns; point person = PNUM 1; tour_id per the chain contract."""
    alts = alternatives()
    long = choice.join(alts, left_on="joint_tour_frequency", right_on="alt").unpivot(
        index="household_id", on=TOUR_TYPES, variable_name="tour_type", value_name="tour_type_count"
    )
    long = long.with_columns(
        _o=pl.col("tour_type").replace_strict({t: i for i, t in enumerate(TOUR_TYPES)}, return_dtype=pl.Int32)
    )
    long = long.filter(pl.col("tour_type_count") > 0).sort("household_id", "_o")
    t = long.select(pl.all().repeat_by(pl.col("tour_type_count"))).explode(pl.all())
    t = t.with_columns(
        tour_type_num=(pl.int_range(pl.len()).over("household_id", "tour_type") + 1).cast(pl.Int8),
        tour_num=(pl.int_range(pl.len()).over("household_id") + 1).cast(pl.Int8),
        tour_count=pl.len().over("household_id").cast(pl.Int8),
        tour_type_count=pl.col("tour_type_count").cast(pl.Int8),
    )
    pp = persons.filter(pl.col("PNUM") == 1).select("household_id", "person_id")
    t = t.join(pp, on="household_id", how="left").join(
        households.select("household_id", pl.col("home_zone_id").alias("origin")), on="household_id", how="left"
    )
    t = t.sort("household_id", "person_id", "tour_type", "tour_type_num").with_columns(
        tour_id=(first_id + pl.int_range(pl.len())).cast(pl.Int64)
    )
    return t.select(
        "person_id",
        pl.col("tour_type").cast(pl.String),
        "tour_type_count",
        "tour_type_num",
        "tour_num",
        "tour_count",
        pl.lit("joint").alias("tour_category"),
        pl.lit(1, pl.Int8).alias("number_of_participants"),
        pl.lit(None, pl.Int64).alias("destination"),
        pl.col("origin").cast(pl.Int64),
        "household_id",
        pl.lit(None, pl.Float64).alias("tdd"),
        pl.lit(None, pl.Float64).alias("start"),
        pl.lit(None, pl.Float64).alias("end"),
        pl.lit(None, pl.Float64).alias("duration"),
        "tour_id",
    )


def _concat_tours(tours: pl.DataFrame, new: pl.DataFrame) -> pl.DataFrame:
    if tours is None or tours.height == 0:
        return new
    new = new.with_columns(pl.col(c).cast(tours.schema[c]) for c in new.columns if c in tours.columns)
    return pl.concat([tours, new], how="diagonal_relaxed")


# ---------------------------------------------------------------- run
def run(state: dict, env) -> dict:
    """Micro: households.joint_tour_frequency ('0_tours' for households that do not take part),
    num_hh_joint_tours, and the joint tour rows (tour_category 'joint')."""
    hh, per, tours = state["households"], state["persons"], state.get("tours")
    ch = chooser_table(
        hh,
        per,
        tours
        if tours is not None
        else pl.DataFrame(schema={"person_id": pl.Int64, "start": pl.Float64, "end": pl.Float64}),
        env.lu,
    )
    b = bind(env, ch)
    choice = pl.DataFrame(
        {"household_id": ch["household_id"], "joint_tour_frequency": b.choose(env.streams.step(STEP)).astype(str)}
    )
    first = int(tours["tour_id"].max()) + 1 if tours is not None and tours.height else 1
    new = make_tours(choice, per, hh, first)
    n = new.group_by("household_id").agg(num_hh_joint_tours=pl.len().cast(pl.Int8))
    hh = hh.drop([c for c in ("joint_tour_frequency", "num_hh_joint_tours") if c in hh.columns])
    hh = (
        hh.join(choice, on="household_id", how="left")
        .join(n, on="household_id", how="left")
        .with_columns(pl.col("joint_tour_frequency").fill_null("0_tours"), pl.col("num_hh_joint_tours").fill_null(0))
    )
    state["households"], state["tours"] = hh, _concat_tours(tours, new)
    return state


# ---------------------------------------------------------------- check
def inputs(R):
    hh = st.read(R, "households", "mandatory_tour_scheduling")
    per = st.read(R, "persons", "mandatory_tour_scheduling")
    tours = st.read(R, "tours", "mandatory_tour_scheduling")
    return hh, per, tours


def check(n_seeds=10, env=None):
    """Expected vs ActivitySim's households.joint_tour_frequency (participating households),
    pooled over seeds; joint tours by purpose; traced utilities of two households."""
    from asim_mtc.env import Env

    env = env or Env.load()
    t0 = time.time()
    freq, purpose, ntours = [], [], []
    alts = None
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        hh, per, tours = inputs(R)
        ch = chooser_table(hh, per, tours, env.lu)
        b = bind(env, ch)
        P = b.probabilities()
        alts = [str(a) for a in b.alt_names]
        act = st.read(R, "households", STEP).select("household_id", pl.col(STEP).cast(pl.String))
        a = ch.select("household_id").join(act, on="household_id", how="left")[STEP].to_numpy()
        freq.append(chk.compare(P, alts, a, "jtf:alternative"))
        # joint tours by purpose (expected counts per household are sums over alternatives)
        A = alternatives().select(["alt"] + TOUR_TYPES)
        A = A.join(pl.DataFrame({"alt": alts, "_j": range(len(alts))}), on="alt").sort("_j")
        E = P @ A.select(TOUR_TYPES).to_numpy()
        obs = pl.DataFrame({"a": a}).join(A.rename({"alt": "a"}), on="a", how="left")
        for k, tt in enumerate(TOUR_TYPES):
            # variance of a count per household (0/1/2): E[c^2] - E[c]^2
            c = A[tt].to_numpy()
            var = (P @ (c**2) - E[:, k] ** 2).sum()
            exp = E[:, k].sum()
            o = int(obs[tt].sum())
            purpose.append(
                pl.DataFrame(
                    {
                        "step": ["jtf:tours_by_purpose"],
                        "alt": [tt],
                        "expected": [round(exp, 1)],
                        "asim": [o],
                        "sd": [round(float(np.sqrt(var)), 1)],
                        "z": [round((o - exp) / np.sqrt(var), 2)],
                    }
                )
            )
        n = np.array([0 if x == "0_tours" else int(x[0]) for x in alts])
        ntours.append(
            chk.compare(
                np.stack([P[:, n == k].sum(1) for k in (0, 1, 2)], 1),
                ["0", "1", "2"],
                np.array([x[0] for x in a]),
                "jtf:num_joint_tours",
            )
        )
    out = pl.concat([chk.pooled(freq), chk.pooled(ntours), chk.pooled(purpose)]).filter(
        pl.col("expected") + pl.col("asim") > 0
    )
    tr = trace_check(env)
    out = out.with_columns(
        pl.lit(tr["max_abs_diff"]).alias("trace_max_abs_util_diff"),
        pl.lit(round(time.time() - t0, 1)).alias("check_seconds"),
    )
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / f"check_{STEP}.csv")
    return out


def trace_check(env) -> dict:
    """Utilities of traced households (seed 0) vs ActivitySim's eval_mnl utilities trace."""
    hh, per, tours = inputs(RUNS / "seed0")
    rows = []
    for hid, folder in TRACES.items():
        f = next(iter(sorted(folder.glob("**/*utilities*.csv"))), None) if folder.exists() else None
        if f is None:
            continue
        ut = pl.read_csv(f)
        ch = chooser_table(hh.filter(pl.col("household_id") == hid), per, tours, env.lu)
        b = bind(env, ch)
        U = b.utilities()[0]
        asim = {str(r[0]): float(r[1]) for r in ut.iter_rows() if r[0] != "household_id"}  # transposed trace
        for j, alt in enumerate(b.alt_names):
            rows.append((hid, str(alt), asim.get(str(alt)), float(U[j])))
    df = pl.DataFrame(
        rows,
        schema=["household_id", "alt", "asim_utility", "stm_utility"],
        orient="row",
    ).with_columns(abs_diff=(pl.col("asim_utility") - pl.col("stm_utility")).abs())
    df.write_csv(RESULTS / f"check_{STEP}_trace.csv")
    return {"rows": df.height, "max_abs_diff": float(df["abs_diff"].max()) if df.height else float("nan")}


if __name__ == "__main__":
    print(build())
    print(check())
