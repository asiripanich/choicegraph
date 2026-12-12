"""CDAP (coordinated daily activity pattern): one joint M/N/H pattern per household.

ActivitySim: cdap.yaml, cdap_indiv_and_hhsize1.csv (member utilities),
cdap_interaction_coefficients.csv (pair/triple/all-member terms by person type),
cdap_fixed_relative_proportions.csv (members beyond MAX_HHSIZE = 5), library code
abm/models/cdap.py + abm/models/util/cdap.py (spec generation per household size,
cdap_rank, extra members).

Port: the framework has no notion of alternatives generated from member
combinations, so this step uses choicegraph/joint.py
(`type: joint`). Three specs are written to SPECS:

* cdap_indiv.yaml   imported directly from cdap_indiv_and_hhsize1.csv (member terms)
* cdap_extra.yaml   cdap_fixed_relative_proportions.csv as log-shares (overflow members)
* cdap.yaml         the joint spec: interaction rules copied row by row from
                    cdap_interaction_coefficients.csv, coefficients from cdap_coefficients.csv

Python glue: cdap_rank (which 5 members enter the joint choice: up to 2 workers,
up to 3 children, random backfill) and the annotate_persons/households_cdap columns.
"""

from __future__ import annotations

import math
import time

import numpy as np
import polars as pl
import yaml

from choicegraph.joint import compile_joint, load_joint_spec
from asim_mtc import importer as imp, asim_state as st, check as chk, choosers
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RESULTS, RUNS

STEP = "cdap_simulate"
MAX_HHSIZE = 5
WORKER, CHILD = (1, 2), (6, 7, 8)
TRACES = {
    304071: RUNS / "trace" / "trace" / "cdap" / "cdap",  # seed 0, 2-person household
    2025189: RUNS / "trace_A" / "trace" / "cdap" / "cdap",  # seed 0, 6-person household
    701902: RUNS / "trace_A_701902" / "trace" / "cdap" / "cdap",  # seed 0, non-worker + retiree
    2518598: RUNS / "trace_A_2518598" / "trace" / "cdap" / "cdap",
}  # seed 0, 4 persons incl. children


# ---------------------------------------------------------------- build
def build(out=SPECS):
    y = yaml_cfg("cdap.yaml")
    const = constants("cdap.yaml")
    coefs = imp.read_coefficients(cfg(y["COEFFICIENTS"]))
    # member terms: a plain simple_simulate spec (alternatives as columns)
    m = imp.import_spec(
        cfg(y["INDIV_AND_HHSIZE1_SPEC"]),
        coefs,
        model="cdap_indiv",
        unit="persons",
        constants=const,
        header="CDAP member utilities (imported from cdap_indiv_and_hhsize1.csv)",
    )
    m.write(out)
    # overflow members: relative proportions, written as log-shares
    write_proportions(cfg(y["FIXED_RELATIVE_PROPORTIONS_SPEC"]), "cdap_extra", out)
    # joint spec: one interaction rule per row of the interaction coefficients file
    ic = pl.read_csv(cfg(y["INTERACTION_COEFFICIENTS"]), comment_prefix="#", infer_schema=False)
    rules, used = [], set()
    for r in ic.iter_rows(named=True):
        act, types, coef = r["activity"].strip(), r["interaction_ptypes"].strip(), r["coefficient"].strip()
        if set(types) == {"*"}:
            rules.append({"alt": act, "all_members": len(types), "coef": coef})
        else:
            rules.append({"alt": act, "types": [int(t) for t in types], "coef": coef})
        used.add(coef)
    spec = {
        "model": "cdap",
        "type": "joint",
        "group": "household_id",
        "member": "person_id",
        "order": "cdap_rank",
        "member_type": "ptype",
        "member_alternatives": ["M", "N", "H"],
        "max_members": MAX_HHSIZE,
        "max_cardinality": 3,
        "member_model": "cdap_indiv",
        "overflow_model": "cdap_extra",
        "interactions_min_group": 2,  # 1-person households: member terms only (as ActivitySim)
        "coefficients": "cdap.csv",
    }
    lines = []  # one interaction rule per line, as in the CSV
    for r in rules:
        who = f"types: {r['types']}" if "types" in r else f"all_members: {r['all_members']}"
        lines.append(f"  - {{alt: {r['alt']}, {who}, coef: {r['coef']}}}")
    (out / "cdap.yaml").write_text(
        "# CDAP joint spec, generated from cdap_interaction_coefficients.csv\n"
        + yaml.dump(spec, sort_keys=False, width=120, default_flow_style=None)
        + "interactions:\n"
        + "\n".join(lines)
        + "\n"
    )
    pl.DataFrame({"name": sorted(used), "index": "", "value": [coefs[c] for c in sorted(used)]}).write_csv(
        out / "cdap.csv"
    )
    return {"member_rows": m.rows, "member_skipped": m.skipped, "interaction_rules": len(rules)}


def write_proportions(csv, name, out=SPECS):
    """A relative-proportions spec (rows of indicator expressions x shares per alternative,
    normalised, not exponentiated) as an MNL with U = log(sum_r x_r * share_r) and
    availability where that sum is positive: the same probabilities."""
    df = pl.read_csv(csv, infer_schema=False, comment_prefix="#")
    alts = [c for c in df.columns if c not in ("Description", "Expression")]
    util, avail = {}, {}
    for a in alts:
        parts = []
        for r in df.iter_rows(named=True):
            v = float(r[a])
            if v != 0:
                e = imp.translate(r["Expression"], {}, {}, {})
                import ast as _ast

                parts.append(f"{v!r} * ({_ast.unparse(e)})")
        total = " + ".join(parts) or "0"
        util[a] = f"log(max({total}, 1e-300))"
        avail[a] = f"({total}) > 0"
    spec = {
        "model": name,
        "type": "mnl",
        "unit": "persons",
        "coefficients": f"{name}.csv",
        "alternatives": alts,
        "utilities": util,
        "availability": avail,
    }
    (out / f"{name}.yaml").write_text(
        f"# relative proportions from {csv.name} as log-shares\n" + yaml.dump(spec, sort_keys=False, width=200)
    )
    pl.DataFrame({"name": ["unused"], "index": [""], "value": [0.0]}).write_csv(out / f"{name}.csv")


def model(env):
    """The compiled joint model (cached on the env)."""
    if "cdap" not in env._models:
        env._models["cdap"] = compile_joint(
            load_joint_spec(SPECS / "cdap.yaml"), env.model("cdap_indiv"), overflow=env.model("cdap_extra")
        )
    return env._models["cdap"]


# ---------------------------------------------------------------- glue
def cdap_rank(persons: pl.DataFrame, uniform) -> pl.DataFrame:
    """ActivitySim's assign_cdap_rank: up to 2 workers (full before part time), up to 3
    children (by ptype), then random backfill to 5; final order by (category, age).
    `uniform(person_ids)` gives the backfill draws. Ties are broken by person_id."""
    p = persons.select("person_id", "household_id", "ptype", "age").sort("household_id", "person_id")
    p = p.with_columns(_u=pl.Series(uniform(p["person_id"].to_numpy())))
    w = (
        p.filter(pl.col("ptype").is_in(WORKER))
        .sort("household_id", "ptype", "person_id")
        .group_by("household_id", maintain_order=True)
        .head(2)["person_id"]
    )
    c = (
        p.filter(pl.col("ptype").is_in(CHILD))
        .sort("household_id", "ptype", "person_id")
        .group_by("household_id", maintain_order=True)
        .head(3)["person_id"]
    )
    cat = (
        pl.when(pl.col("person_id").is_in(w.implode()))
        .then(1)
        .when(pl.col("person_id").is_in(c.implode()))
        .then(2)
        .otherwise(9)
    )
    p = p.with_columns(_cat=cat)
    top = p.sort("household_id", "_u").group_by("household_id", maintain_order=True).head(MAX_HHSIZE)["person_id"]
    p = p.with_columns(
        _cat=pl.when((pl.col("_cat") == 9) & pl.col("person_id").is_in(top.implode())).then(3).otherwise(pl.col("_cat"))
    )
    p = p.sort("household_id", "_cat", "age", "person_id").with_columns(
        cdap_rank=(pl.int_range(pl.len()).over("household_id") + 1).cast(pl.Int64)
    )
    return p.select("person_id", "cdap_rank")


def chooser_table(persons, households, lu, uniform):
    """persons_merged (persons + households + home-zone land use/accessibility) with cdap_rank."""
    t = choosers.merged(persons, households, "household_id")
    t = choosers.merged(t, lu.rename({"zone_id": "home_zone_id"}), "home_zone_id")
    return t.join(cdap_rank(persons, uniform), on="person_id", how="left")


def annotate(persons: pl.DataFrame, households: pl.DataFrame):
    """annotate_persons_cdap.csv and annotate_households_cdap.csv."""
    hid, act, ptype = pl.col("household_id"), pl.col("cdap_activity"), pl.col("ptype")
    p = persons.with_columns(
        travel_active=act != "H", under16_not_at_school=ptype.is_in([7, 8]) & act.is_in(["N", "H"])
    )
    other = lambda f: (f.cast(pl.Int32).sum().over(hid) - f.cast(pl.Int32)) > 0
    p = p.with_columns(
        has_preschool_kid_at_home=other((ptype == 8) & (act == "H")),
        has_school_kid_at_home=other((ptype == 7) & (act == "H")),
    )
    agg = p.group_by("household_id").agg(
        num_under16_not_at_school=pl.col("under16_not_at_school").sum().cast(pl.Int8),
        num_travel_active=pl.col("travel_active").sum().cast(pl.Int8),
        num_travel_active_adults=(pl.col("adult") & pl.col("travel_active")).sum().cast(pl.Int8),
        num_travel_active_preschoolers=((ptype == 8) & pl.col("travel_active")).sum().cast(pl.Int8),
    )
    cols = [c for c in agg.columns if c != "household_id"]
    h = households.drop(
        [
            c
            for c in cols
            + ["num_travel_active_children", "num_travel_active_non_preschoolers", "participates_in_jtf_model"]
            if c in households.columns
        ]
    )
    h = h.join(agg, on="household_id", how="left").with_columns(pl.col(c).fill_null(0) for c in cols)
    h = h.with_columns(
        num_travel_active_children=pl.col("num_travel_active") - pl.col("num_travel_active_adults"),
        num_travel_active_non_preschoolers=pl.col("num_travel_active") - pl.col("num_travel_active_preschoolers"),
        participates_in_jtf_model=pl.col("num_travel_active") > 1,
    )
    return p, h


# ---------------------------------------------------------------- run
def run(state: dict, env) -> dict:
    """Micro: one joint pattern per household, an activity per person. Adds persons.cdap_activity
    (+ annotate_persons_cdap) and the annotate_households_cdap columns."""
    persons, households = state["persons"], state["households"]
    rank_stream = env.streams.step("cdap_rank")
    ch = chooser_table(persons, households, env.lu, lambda ids: rank_stream.uniform(ids)[:, 0])
    b = model(env).bind(env.ctx({"persons": ch}, {"persons": "person_id"}), ch)
    members, _ = b.choose(env.streams.step(STEP))
    act = members.select("person_id", pl.col("cdap").alias("cdap_activity"))
    p = persons.drop([c for c in ("cdap_activity",) if c in persons.columns]).join(act, on="person_id", how="left")
    state["persons"], state["households"] = annotate(p, households)
    return state


# ---------------------------------------------------------------- check
def _bind(env, persons, households, seed_key):
    stream = __import__("choicegraph").RandomStreams(seed_key).step("cdap_rank")
    ch = chooser_table(persons, households, env.lu, lambda ids: stream.uniform(ids)[:, 0])
    return model(env).bind(env.ctx({"persons": ch}, {"persons": "person_id"}), ch), ch


def check(n_seeds=10, env=None, backfill_draws=20):
    """Expected (choicegraph probabilities on ActivitySim's choosers) vs ActivitySim's cdap_activity:
    by person type, pooled over seeds; household patterns for households of 1-3 persons; and the
    exact joint utilities of two traced households."""
    from asim_mtc.env import Env

    env = env or Env.load()
    t0 = time.time()
    by_type, patterns, overall, hh_level = [], [], [], []
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        per = st.read(R, "persons", "free_parking")
        hh = st.read(R, "households", "free_parking")
        act = st.read(R, "persons", STEP).select("person_id", "cdap_activity")
        b, ch = _bind(env, per, hh, 0)
        mp = b.member_probabilities()
        # households where the backfill draw decides who is modelled: average over draws
        big = ch.filter(pl.col("hhsize") > MAX_HHSIZE)["household_id"].unique()
        if big.len():
            pb = per.filter(pl.col("household_id").is_in(big.implode()))
            hb = hh.filter(pl.col("household_id").is_in(big.implode()))
            acc = None
            for k in range(backfill_draws):
                bk, _ = _bind(env, pb, hb, 1000 + k)
                f = bk.member_probabilities().sort("person_id")
                acc = f if acc is None else acc.with_columns(pl.col(a) + f[a] for a in ("M", "N", "H"))
            acc = acc.with_columns(pl.col(a) / backfill_draws for a in ("M", "N", "H"))
            mp = pl.concat([mp.filter(~pl.col("household_id").is_in(big.implode())), acc])
        mp = mp.join(per.select("person_id", "ptype"), on="person_id").join(act, on="person_id").sort("person_id")
        P = mp.select("M", "N", "H").to_numpy()
        overall.append(chk.compare(P, ["M", "N", "H"], mp["cdap_activity"].cast(pl.String), "cdap:all"))
        for pt in range(1, 9):
            m = (mp["ptype"] == pt).to_numpy()
            by_type.append(
                chk.compare(P[m], ["M", "N", "H"], mp["cdap_activity"].cast(pl.String).to_numpy()[m], f"cdap:ptype{pt}")
            )
        hh_level.append(_hh_level(b, ch, act))
        # household patterns in cdap_rank order, households of 1..3 persons
        ranked = ch.select("person_id", "household_id", "cdap_rank").join(act, on="person_id")
        pat = (
            ranked.sort("household_id", "cdap_rank")
            .group_by("household_id", maintain_order=True)
            .agg(pl.col("cdap_activity").cast(pl.String).str.join("").alias("asim"))
        )
        for size in (1, 2, 3):
            pp = b.pattern_probabilities(size).join(pat, on="household_id", how="left")
            labels = b.alternative_labels(size)
            patterns.append(
                chk.compare(pp.select(labels).to_numpy(), labels, pp["asim"].to_numpy(), f"cdap:pattern_hh{size}")
            )
    out = pl.concat([chk.pooled(overall), chk.pooled(by_type), chk.pooled(hh_level), chk.pooled(patterns)]).filter(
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


def _hh_level(b, ch, act) -> pl.DataFrame:
    """Persons by type x activity with the variance of each household's count taken from the
    joint distribution (members of a household are correlated, so the person-level sd of
    check.compare is too small). Households of up to MAX_HHSIZE persons (no backfill draw)."""
    small = set(ch.filter(pl.col("hhsize") <= MAX_HHSIZE)["household_id"].to_list())
    T = b.modelled["ptype"].to_numpy()
    A = b.modelled.join(act, on="person_id", how="left")["cdap_activity"].cast(pl.String).to_numpy()
    acc = {}
    for size, c in b.classes.items():
        keep = np.array([g in small for g in c["groups"]])
        P, rows, alts = b.probabilities(size)[keep], c["rows"][keep], c["alts"]
        for pt in range(1, 9):
            for ai, a in enumerate("MNH"):
                cnt = ((T[rows] == pt)[:, None, :] & (alts[None, :, :] == ai)).sum(2)
                E = (P * cnt).sum(1)
                x = acc.setdefault((pt, a), [0.0, 0.0, 0])
                x[0] += E.sum()
                x[1] += ((P * cnt**2).sum(1) - E**2).sum()
                x[2] += int(((T[rows] == pt) & (A[rows] == a)).sum())
    rows = [
        (f"cdap:ptype{pt}_hhvar", a, e, o, math.sqrt(v), (o - e) / math.sqrt(v) if v > 0 else 0.0)
        for (pt, a), (e, v, o) in acc.items()
    ]
    return pl.DataFrame(rows, schema=["step", "alt", "expected", "asim", "sd", "z"], orient="row")


def trace_check(env) -> dict:
    """Exact joint utilities of traced households (seed 0) vs ActivitySim's hhsize<k>_utils trace."""
    per = st.read(RUNS / "seed0", "persons", "free_parking")
    hh = st.read(RUNS / "seed0", "households", "free_parking")
    rows = []
    for hid, folder in TRACES.items():
        if not folder.exists():
            continue
        rank = pl.read_csv(next(folder.glob("cdap_rank-*.csv")))
        ranks = _trace_columns(rank)  # person_id -> ActivitySim cdap_rank
        p1 = per.filter(pl.col("household_id") == hid)
        h1 = hh.filter(pl.col("household_id") == hid)
        # bind with ActivitySim's own rank (so overflow members match)
        ch = choosers.merged(
            choosers.merged(p1, h1, "household_id"), env.lu.rename({"zone_id": "home_zone_id"}), "home_zone_id"
        ).with_columns(cdap_rank=pl.col("person_id").replace_strict(ranks, return_dtype=pl.Int64))
        b = model(env).bind(env.ctx({"persons": ch}, {"persons": "person_id"}), ch)
        s = min(len(p1), MAX_HHSIZE)
        ut = pl.read_csv(next(folder.glob(f"hhsize{s}_utils-*.csv")))
        asim = {r[0]: float(r[1]) for r in ut.iter_rows() if r[0] not in ("household_id",)}
        mine = dict(zip(b.alternative_labels(s), b.utilities(s)[0].tolist()))
        for alt, v in mine.items():
            a = asim[alt]
            rows.append((hid, alt, a, v, abs(a - v) if math.isfinite(v) else None))
    df = pl.DataFrame(rows, schema=["household_id", "pattern", "asim_utility", "stm_utility", "abs_diff"], orient="row")
    RESULTS.mkdir(parents=True, exist_ok=True)
    df.write_csv(RESULTS / "check_cdap_trace.csv")
    finite = df.filter(pl.col("abs_diff").is_not_null())
    return {
        "rows": df.height,
        "compared": finite.height,
        "max_abs_diff": float(finite["abs_diff"].max()) if finite.height else float("nan"),
        "unavailable_in_stm": df.filter(pl.col("abs_diff").is_null()).height,
        "asim_min_util_of_those": float(df.filter(pl.col("abs_diff").is_null())["asim_utility"].max())
        if df.filter(pl.col("abs_diff").is_null()).height
        else None,
    }


def _trace_columns(df: pl.DataFrame) -> dict:
    """A transposed ActivitySim trace (label, value_1, ...) -> {person_id: cdap_rank}."""
    rows = {r[0]: r[1:] for r in df.iter_rows()}
    return {int(float(p)): int(float(r)) for p, r in zip(rows["person_id"], rows["cdap_rank"])}


if __name__ == "__main__":
    print(build())
    t = time.time()
    print(check())
    print("check", round(time.time() - t, 1), "s")
