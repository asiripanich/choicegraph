"""Joint tour participation: which household members go on each joint tour.

ActivitySim: joint_tour_participation.yaml / .csv / _coefficients.csv,
joint_tour_participation_annotate_participants_preprocessor.csv, annotate_persons_jtp.csv,
abm/models/joint_tour_participation.py. Candidates are the members of the tour's household
(adults are left out of children-only tours and children of adults-only tours). Each candidate
draws participate / not_participate from a binary logit; a tour whose draw breaks the rule
(adults/children tour: more than one participant; mixed tour: at least one adult and at least
one child) draws again for all its candidates, up to 5000 times ("repeat until valid").

Port: the binary spec is imported directly as the member model. The repeat-until-valid loop
is replaced by an exact joint choice with choicegraph/joint.py:

    group = tour_id, members = candidates, member alternatives = participate / not_participate,
    no interaction terms, and the satisfaction rule as a `constraint`.

Drawing members independently and rejecting invalid combinations gives P(combination) =
prod p_i(a_i) / P(valid), which is the logit over the valid combinations with U = sum of
member utilities: that is what the joint model computes, with one draw per tour and no
iteration cap. The preprocessor (person time-window overlaps, flags) is Python.
"""

from __future__ import annotations

import time

import numpy as np
import polars as pl
import yaml

from choicegraph.joint import compile_joint, load_joint_spec
from asim_mtc import importer as imp, asim_state as st, check as chk, choosers
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RESULTS, RUNS
from asim_mtc.models import joint_common as jc
from asim_mtc.models.joint_tour_frequency import _log1p16

STEP = "joint_tour_participation"
MEMBER = "joint_tour_participation"  # member-level (binary) model
JOINT = "joint_tour_participation_joint"  # joint spec over the candidates of a tour
MAX_PARTICIPANT_PNUM = 100
SATISFIED = (
    "where(group.composition == 'mixed', "
    "n('participate', member.adult) > 0 and n('participate') > n('participate', member.adult), "
    "n('participate') > 1)"
)
TRACES = {2518598: RUNS / "trace_A_2518598" / "trace" / STEP}


# ---------------------------------------------------------------- build
def build(out=SPECS):
    y = yaml_cfg("joint_tour_participation.yaml")
    coefs = imp.read_coefficients(cfg(y["COEFFICIENTS"]))
    m = imp.import_spec(
        cfg(y["SPEC"]),
        coefs,
        model=MEMBER,
        unit="participants",
        constants=constants("joint_tour_participation.yaml"),
        header="joint tour participation, member utilities (imported from "
        "joint_tour_participation.csv; preprocessor columns computed in Python)",
    )
    m.write(out)
    spec = {
        "model": JOINT,
        "type": "joint",
        "group": "tour_id",
        "member": "participant_id",
        "order": "person_id",
        "member_alternatives": ["participate", "not_participate"],
        "member_model": MEMBER,
        "max_members": None,
        "constraint": SATISFIED,
    }
    (out / f"{JOINT}.yaml").write_text(
        "# joint tour participation as one joint choice per tour: ActivitySim's repeat-until-valid\n"
        "# participants_chooser is the same distribution as a logit over the valid combinations\n"
        + yaml.dump(spec, sort_keys=False, width=200)
    )
    return {"rows": m.rows, "skipped": m.skipped}


def model(env):
    if JOINT not in env._models:
        env._models[JOINT] = compile_joint(load_joint_spec(SPECS / f"{JOINT}.yaml"), env.model(MEMBER))
    return env._models[JOINT]


# ---------------------------------------------------------------- glue
def candidates(tours, persons, households, all_tours=None) -> pl.DataFrame:
    """joint_tour_participation_candidates + the annotate_participants preprocessor.
    `all_tours` (default `tours`) gives the scheduled tours for the time windows."""
    c = constants("joint_tour_participation.yaml")
    all_tours = tours if all_tours is None else all_tours
    jt = tours.filter(pl.col("tour_category") == "joint").select(
        "tour_id", "household_id", pl.col("tour_type").cast(pl.String), pl.col("composition").cast(pl.String)
    )
    pm = choosers.merged(persons, households, "household_id")
    pm = pm.filter(pl.col("num_hh_joint_tours") > 0)
    ov = jc.person_overlaps(pm, all_tours)
    pm = pm.join(ov, on="person_id", how="left")
    cand = jt.join(pm, on="household_id", how="inner")
    cand = cand.filter(
        ~(
            ((pl.col("composition") == "adults") & ~pl.col("adult"))
            | ((pl.col("composition") == "children") & pl.col("adult"))
        )
    )
    pt = pl.col("ptype")
    cand = cand.with_columns(
        participant_id=(pl.col("tour_id") * MAX_PARTICIPANT_PNUM + pl.col("PNUM")).cast(pl.Int64),
        time_window_overlap_adult=pl.col("aa"),
        time_window_overlap_child=pl.col("cc"),
        time_window_overlap_adult_child=pl.col("ac"),
        person_is_full=pt == c["PTYPE_FULL"],
        person_is_part=pt == c["PTYPE_PART"],
        person_is_univ=pt == c["PTYPE_UNIVERSITY"],
        person_is_nonwork=pt == c["PTYPE_NONWORK"],
        person_is_driving=pt == c["PTYPE_DRIVING"],
        person_is_school=pt == c["PTYPE_SCHOOL"],
        person_is_preschool=pt == c["PTYPE_PRESCHOOL"],
        tour_type_is_eat=pl.col("tour_type") == "eat",  # never true in prototype_mtc (kept as is)
        tour_type_is_disc=pl.col("tour_type") == "disc",
        tour_composition_is_adults=pl.col("composition") == "adults",
        tour_composition_is_children=pl.col("composition") == "children",
        tour_composition_is_mixed=pl.col("composition") == "mixed",
        home_is_suburban=~(pl.col("home_is_urban") | pl.col("home_is_rural")),
        high_income=pl.col("income_in_thousands") > 60,
        more_cars_than_workers=pl.col("auto_ownership") > pl.col("num_workers"),
    )
    cand = cand.with_columns(
        log_time_window_overlap_adult=_log1p16(cand["aa"]),
        log_time_window_overlap_child=_log1p16(cand["cc"]),
        log_time_window_overlap_adult_child=_log1p16(cand["ac"]),
    ).drop("aa", "cc", "ac")
    return cand.sort("tour_id", "person_id")


def bind(env, cand):
    ctx = env.ctx({"participants": cand}, {"participants": "participant_id"})
    return model(env).bind(ctx, cand)


def participants_table(members: pl.DataFrame, cand: pl.DataFrame) -> pl.DataFrame:
    p = (
        members.filter(pl.col(JOINT) == "participate")
        .select("participant_id")
        .join(cand.select("participant_id", "tour_id", "household_id", "person_id"), on="participant_id")
    )
    p = p.sort("tour_id", "person_id").with_columns(
        participant_num=(pl.int_range(pl.len()).over("tour_id") + 1).cast(pl.Int64)
    )
    return p.select("tour_id", "household_id", "person_id", "participant_num", "participant_id")


# ---------------------------------------------------------------- run
def run(state: dict, env) -> dict:
    """Micro: joint_tour_participants; tours.person_id (point person = participant_num 1) and
    tours.number_of_participants for joint tours; persons.num_joint_tours."""
    tours, persons = state["tours"], state["persons"]
    cand = candidates(tours, persons, state["households"])
    if cand.height:
        members, _ = bind(env, cand).choose(env.streams.step(STEP))
        parts = participants_table(members, cand)
    else:
        parts = pl.DataFrame(
            schema={
                "tour_id": pl.Int64,
                "household_id": pl.Int64,
                "person_id": pl.Int64,
                "participant_num": pl.Int64,
                "participant_id": pl.Int64,
            }
        )
    upd = parts.group_by("tour_id").agg(
        pl.col("person_id").filter(pl.col("participant_num") == 1).first().alias("_pp"), pl.len().alias("_n")
    )
    tours = (
        tours.join(upd, on="tour_id", how="left")
        .with_columns(
            person_id=pl.coalesce("_pp", "person_id"),
            number_of_participants=pl.coalesce(
                pl.col("_n").cast(tours.schema.get("number_of_participants", pl.Int8)), "number_of_participants"
            ),
        )
        .drop("_pp", "_n")
    )
    n = parts.group_by("person_id").agg(num_joint_tours=pl.len().cast(pl.Int8))
    persons = (
        persons.drop([c for c in ("num_joint_tours",) if c in persons.columns])
        .join(n, on="person_id", how="left")
        .with_columns(pl.col("num_joint_tours").fill_null(0))
    )
    state["tours"], state["persons"], state["joint_tour_participants"] = tours, persons, parts
    return state


# ---------------------------------------------------------------- check
def inputs(R):
    return (
        st.read(R, "tours", "joint_tour_composition"),
        st.read(R, "persons", "joint_tour_composition"),
        st.read(R, "households", "joint_tour_composition"),
    )


def check(n_seeds=10, env=None):
    """Expected vs ActivitySim: participation by person type and by tour composition x adult;
    number of participants per tour (by composition); member utilities of a traced household."""
    from asim_mtc.env import Env

    env = env or Env.load()
    t0 = time.time()
    by_type, by_comp, size = [], [], []
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        tours, per, hh = inputs(R)
        cand = candidates(tours, per, hh)
        b = bind(env, cand)
        mp = b.member_probabilities().select("participant_id", "participate")
        act = (
            st.read(R, "joint_tour_participants", STEP)
            .select("participant_id")
            .with_columns(took=pl.lit("participate"))
        )
        d = (
            cand.select("participant_id", "tour_id", "ptype", "adult", "composition")
            .join(mp, on="participant_id")
            .join(act, on="participant_id", how="left")
            .with_columns(pl.col("took").fill_null("not_participate"))
        )
        P = np.stack([d["participate"].to_numpy(), 1 - d["participate"].to_numpy()], 1)
        a = d["took"].to_numpy()
        for pt in range(1, 9):
            m = (d["ptype"] == pt).to_numpy()
            if m.any():
                by_type.append(chk.compare(P[m], ["participate", "not_participate"], a[m], f"jtp:ptype{pt}"))
        for comp in ("adults", "children", "mixed"):
            for ad in (True, False):
                m = ((d["composition"] == comp) & (d["adult"] == ad)).to_numpy()
                if m.any():
                    by_comp.append(
                        chk.compare(
                            P[m], ["participate", "not_participate"], a[m], f"jtp:{comp}:{'adult' if ad else 'child'}"
                        )
                    )
        # number of participants per tour, from the joint probabilities
        obs = (
            st.read(R, "tours", STEP)
            .filter(pl.col("tour_category") == "joint")
            .select("tour_id", pl.col("number_of_participants").cast(pl.Int64))
        )
        comp_of = dict(zip(cand["tour_id"].to_list(), cand["composition"].to_list()))
        for k, c in b.classes.items():
            Pk = b.probabilities(k)
            npart = (c["alts"] == 0).sum(axis=1)  # 0 = participate
            ks = list(range(2, 9))
            E = np.stack([Pk[:, npart == j].sum(1) for j in ks], 1)
            o = pl.DataFrame({"tour_id": c["groups"]}).join(obs, on="tour_id", how="left")["number_of_participants"]
            comps = np.array([comp_of[t] for t in c["groups"]])
            for comp in ("adults", "children", "mixed"):
                m = comps == comp
                if m.any():
                    size.append(
                        chk.compare(E[m], [str(j) for j in ks], o.to_numpy()[m].astype(str), f"jtp:size:{comp}")
                    )
                    size.append(chk.compare(E[m], [str(j) for j in ks], o.to_numpy()[m].astype(str), "jtp:size:all"))
    out = pl.concat([chk.pooled(by_type), chk.pooled(by_comp), chk.pooled(size)]).filter(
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
    """Member utilities (participate / not_participate) of traced candidates vs eval_mnl utilities."""
    tours, per, hh = inputs(RUNS / "seed0")
    rows = []
    for hid, folder in TRACES.items():
        f = next(iter(sorted(folder.glob("eval_mnl/utilities-*.csv"))), None) if folder.exists() else None
        if f is None:
            continue
        ut = pl.read_csv(f)
        cand = candidates(tours.filter(pl.col("household_id") == hid), per, hh, all_tours=tours)
        b = bind(env, cand)
        U = b.member_utilities
        ids = b.modelled["participant_id"].to_list()
        lab = ut[ut.columns[0]].to_list()
        for col in ut.columns[1:]:
            v = dict(zip(lab, ut[col].to_list()))
            i = ids.index(int(float(v["participant_id"])))
            for j, alt in enumerate(("participate", "not_participate")):
                rows.append((hid, int(float(v["participant_id"])), alt, float(v[alt]), float(U[i, j])))
    df = pl.DataFrame(
        rows, schema=["household_id", "participant_id", "alt", "asim_utility", "stm_utility"], orient="row"
    ).with_columns(
        abs_diff=pl.when(pl.col("stm_utility").is_infinite())
        .then(None)
        .otherwise((pl.col("asim_utility") - pl.col("stm_utility")).abs())
    )
    df.write_csv(RESULTS / f"check_{STEP}_trace.csv")
    return {"rows": df.height, "max_abs_diff": float(df["abs_diff"].max()) if df.height else float("nan")}


if __name__ == "__main__":
    print(build())
    print(check())
