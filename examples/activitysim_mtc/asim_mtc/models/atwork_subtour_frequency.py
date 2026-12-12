"""At-work subtour frequency: atwork_subtour_frequency.yaml/.csv/coefficients (simple_simulate, 6 alts).

Choosers: work tours merged with persons_merged (home-zone land use, so auOpRetail/nmRetail are the
home zone's, as in ActivitySim). Preprocessor: num_maint_shop_escort and work_tour_is_SOV imported;
num_joint_discr / num_joint_maint_shop_eat (group-bys over joint_tour_participants merged with tours)
are Polars glue. Subtour rows (process_atwork_subtours) are glue: types in the alternatives' column
order per parent work tour, origin = parent destination, parent_tour_id.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk, choosers
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RUNS, TOUR_FLAGS
from asim_mtc.models import _dutil as du, _location as loc

STEP = "atwork_subtour_frequency"
TYPES = ["eat", "business", "maint"]
GLUE = {"_PARTICIPANTS", "num_joint_discr", "num_joint_maint_shop_eat"}


def build(out=SPECS):
    y = yaml_cfg(f"{STEP}.yaml")
    const = constants(f"{STEP}.yaml")
    derived, skipped = imp.import_preprocessor(
        cfg(y["preprocessor"]["SPEC"] + ".csv"), constants=const, skip=GLUE, flags=TOUR_FLAGS
    )
    m = imp.import_spec(
        cfg(y["SPEC"]),
        imp.read_coefficients(cfg(y["COEFFICIENTS"])),
        model=STEP,
        unit="tours",
        constants=const,
        derived=derived,
        flags=TOUR_FLAGS,
    )
    m.skipped = skipped + m.skipped
    m.write(out)
    return m


def alternatives() -> pl.DataFrame:
    return pl.read_csv(cfg(f"{STEP}_alternatives.csv"), comment_prefix="#")


def joint_counts(tours, jtp, person_ids) -> pl.DataFrame:
    out = pl.DataFrame({"person_id": person_ids})
    if jtp is None or jtp.height == 0:
        return out.with_columns(num_joint_discr=pl.lit(0), num_joint_maint_shop_eat=pl.lit(0))
    p = jtp.select("tour_id", "person_id").join(
        tours.select("tour_id", pl.col("tour_type").cast(pl.String)), on="tour_id", how="left"
    )
    c = p.group_by("person_id").agg(
        num_joint_discr=(pl.col("tour_type") == "othdiscr").sum(),
        num_joint_maint_shop_eat=pl.col("tour_type").is_in(["othmaint", "shopping", "eatout"]).sum(),
    )
    return out.join(c, on="person_id", how="left").with_columns(
        pl.col("num_joint_discr", "num_joint_maint_shop_eat").fill_null(0)
    )


def choosers_for(tours, persons, households, lu, jtp):
    wt = tours.filter(pl.col("tour_type").cast(pl.String) == "work")
    pm = du.persons_merged(persons, households, lu)
    ch = choosers.merged(wt, pm, "person_id")
    return ch.join(joint_counts(tours, jtp, ch["person_id"].unique()), on="person_id", how="left")


def bind(env, ch):
    return env.model(STEP).bind(env.ctx({"tours": ch}, {"tours": "tour_id"}))


def make_subtours(work_tours: pl.DataFrame, choice: pl.DataFrame) -> pl.DataFrame:
    """choice: tour_id (parent), atwork_subtour_frequency -> subtour rows (without tour_id)."""
    counts = choice.rename({"tour_id": "parent_tour_id"}).join(alternatives().rename({"alt": STEP}), on=STEP)
    t = du.create_tours(counts, "parent_tour_id", TYPES, "atwork")
    par = work_tours.select(
        pl.col("tour_id").alias("parent_tour_id"),
        "person_id",
        "household_id",
        pl.col("destination").cast(pl.Int64).alias("origin"),
    )
    return t.join(par, on="parent_tour_id", how="left")


def run(state: dict, env) -> dict:
    tours = state["tours"]
    ch = choosers_for(tours, state["persons"], state["households"], env.lu, state.get("joint_tour_participants"))
    b = bind(env, ch)
    choice = pl.DataFrame({"tour_id": ch["tour_id"], STEP: b.choose(env.streams.step(STEP))})
    new = make_subtours(ch, choice)
    # chain contract order, parent_tour_id breaks ties between two work tours of one person
    start = int(tours["tour_id"].max()) if tours.height else 0
    new = new.sort("household_id", "person_id", "tour_type", "tour_type_num", "parent_tour_id")
    new = new.with_columns(tour_id=pl.int_range(start + 1, start + 1 + new.height, dtype=pl.Int64))
    tours = (
        tours.drop(STEP, strict=False).join(choice, on="tour_id", how="left").with_columns(pl.col(STEP).fill_null(""))
    )
    if "parent_tour_id" not in tours.columns:
        tours = tours.with_columns(parent_tour_id=pl.lit(None, pl.Int64))
    state["tours"] = du.append_tours(tours, new)
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    t = du.Timer()
    alts = alternatives()
    frames, rows_diff = [], 0
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        ck = "tour_mode_choice_simulate"
        tin, per, hh = (st.read(R, x, ck) for x in ("tours", "persons", "households"))
        jtp = st.read(R, "joint_tour_participants", ck)
        res = st.read(R, "tours", STEP)
        ch = choosers_for(tin, per, hh, env.lu, jtp)
        b = bind(env, ch)
        P = b.probabilities()
        names = list(b.alt_names)
        act = (
            ch.select("tour_id")
            .join(res.select("tour_id", pl.col(STEP).cast(pl.String)), on="tour_id", how="left")[STEP]
            .to_numpy()
        )
        frames.append(chk.compare(P, names, act, STEP))
        for pt in sorted(ch["ptype"].unique().to_list()):
            m = (ch["ptype"] == pt).to_numpy()
            frames.append(chk.compare(P[m], names, act[m], f"{STEP}:ptype{pt}"))
        A = np.array([[alts.filter(pl.col("alt") == a)[ty][0] for ty in TYPES] for a in names], dtype=float)
        E = P @ A
        sub = res.filter(pl.col("tour_category").cast(pl.String) == "atwork")
        for k, ty in enumerate(TYPES):
            var = (P @ A[:, k] ** 2 - E[:, k] ** 2).sum()
            frames.append(
                pl.DataFrame(
                    {
                        "step": f"{STEP}:tours",
                        "alt": ty,
                        "expected": round(float(E[:, k].sum()), 1),
                        "asim": int((sub["tour_type"].cast(pl.String) == ty).sum()),
                        "sd": round(float(np.sqrt(var)), 1),
                        "z": 0.0,
                    }
                )
            )
        # bookkeeping: subtour rows from ActivitySim's own choices = ActivitySim's rows
        mine = make_subtours(
            ch, ch.select("tour_id").join(res.select("tour_id", pl.col(STEP).cast(pl.String)), on="tour_id")
        )
        key = ["parent_tour_id", "tour_type", "tour_type_num"]
        a = sub.with_columns(
            pl.col("tour_type").cast(pl.String),
            pl.col("tour_category").cast(pl.String),
            pl.col("parent_tour_id", "origin").cast(pl.Int64),
        )
        j = mine.join(a, on=key, how="full", suffix="_asim", coalesce=True)
        cols = [
            "person_id",
            "household_id",
            "origin",
            "tour_type_count",
            "tour_num",
            "tour_count",
            "tour_category",
            "number_of_participants",
        ]
        cols = [c for c in cols if c in a.columns]
        bad = j.filter(
            pl.any_horizontal(
                *[pl.col(c).cast(pl.String).ne_missing(pl.col(c + "_asim").cast(pl.String)) for c in cols]
            )
        )
        rows_diff += bad.height + abs(mine.height - a.height)
    out = loc.pooled_table(frames, {"tour_rows_differing": rows_diff, "check_seconds": t()})
    return loc.write(out, STEP)


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped)
    print(check())
