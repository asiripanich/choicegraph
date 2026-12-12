"""Non-mandatory tour frequency: non_mandatory_tour_frequency.yaml/.csv + 8 PTYPE coefficient files,
the alternatives table (96 rows) and the extension probabilities.

Import:
* The spec is an interaction_simulate spec over the alternatives table: imported with
  alternatives_from: nmtf_alts, the alternative columns (escort, ..., tot_tours) as alt.<col>.
* Every row names the same coefficient in all 8 PTYPE columns; the values come from the
  segment's coefficient file. Imported as a template indexed by chooser.ptype (one CSV column).
* Preprocessor: 6 rows imported as derived variables after rewriting 'persons.' -> 'df.' (the
  importer only knows df.); the rows that need the time-window table (person_max_window) or
  group-bys over tours (num_hh_joint_*_tours) are Polars glue columns (max_window, num_hh_joint_*).
* Extension (extend_tour_counts): a probability-table "model" written in choicegraph as an MNL with
  utility p.ext[...] = log-probability per alternative, indexed by (ptype, has_mandatory_tour, has_joint_tour,
  nonmandatory_tour_type), see build_extension().
"""

from __future__ import annotations

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RUNS
from asim_mtc.models import _dutil as du, _location as loc

STEP = "non_mandatory_tour_frequency"
EXT = "nmtf_extension"
TYPES = ["escort", "shopping", "othmaint", "othdiscr", "eatout", "social"]
GLUE = {
    "max_window",
    "_JOINT_TOURS",
    "num_hh_joint_tours",
    "num_hh_joint_shop_tours",
    "num_hh_joint_eatout_tours",
    "num_hh_joint_maint_tours",
    "num_hh_joint_social_tours",
    "num_hh_joint_othdiscr_tours",
}


def alternatives() -> pl.DataFrame:
    a = pl.read_csv(cfg("non_mandatory_tour_frequency_alternatives.csv"))
    return a.with_columns(alt_id=pl.int_range(pl.len(), dtype=pl.Int64))


def build(out=SPECS):
    y = yaml_cfg(f"{STEP}.yaml")
    const = constants(f"{STEP}.yaml")
    # preprocessor: persons.<col> -> df.<col> (importer gap), glue rows skipped on purpose
    pre = pl.read_csv(cfg(y["preprocessor"]["SPEC"] + ".csv"), infer_schema=False, comment_prefix=None)
    pre = pre.with_columns(pl.col("Expression").str.replace_all(r"\bpersons\.", "df."))
    du.SRC.mkdir(parents=True, exist_ok=True)
    pre.write_csv(du.SRC / f"{STEP}_preprocessor.csv")
    derived, skipped = imp.import_preprocessor(du.SRC / f"{STEP}_preprocessor.csv", constants=const, skip=GLUE)
    # spec: one coefficient name per row, value by PTYPE file -> template on chooser.ptype
    spec = pl.read_csv(cfg(y["SPEC"]), infer_schema=False)
    segs = {s["NAME"]: s for s in y["SPEC_SEGMENTS"]}
    files = {str(s["PTYPE"]): imp.read_coefficients(cfg(s["COEFFICIENTS"])) for s in segs.values()}
    template, rows = {}, []
    for r in spec.iter_rows(named=True):
        names = {r[n].strip() for n in segs if r[n]}
        assert len(names) == 1, r
        c = names.pop()
        template[c] = {pt: f[c] for pt, f in files.items()}
        rows.append({"Label": r["Label"], "Description": "", "Expression": r["Expression"], "Coefficient": c})
    pl.DataFrame(rows).write_csv(du.SRC / f"{STEP}.csv")
    altcols = [c for c in alternatives().columns if c != "alt_id"]
    m = imp.import_spec(
        du.SRC / f"{STEP}.csv",
        {},
        model=STEP,
        unit="persons",
        constants=const,
        names={c: f"alt.{c}" for c in altcols},
        template=template,
        segment="chooser.ptype",
        alternatives_from="nmtf_alts",
        derived=derived,
    )
    m.skipped = skipped + m.skipped
    m.write(out)
    build_extension(out)
    return m


def build_extension(out=SPECS):
    """extend_tour_counts as a spec: P(+k tours) from the cumulative table, utility = log(p) stored as the parameter."""
    t = pl.read_csv(cfg("non_mandatory_tour_frequency_extension_probs.csv"))
    rows = []
    for r in t.iter_rows(named=True):
        cum = [r["0_tours"], r["1_tours"], r["2_tours"]]
        p = [cum[0], cum[1] - cum[0], cum[2] - cum[1]]
        key = f"{r['ptype']}|{r['has_mandatory_tour']}|{r['has_joint_tour']}|{r['nonmandatory_tour_type']}"
        rows += [("ext", f"x{k}|{key}", float(np.log(max(p[k], 1e-300)))) for k in range(3)]  # log-probability
    pl.DataFrame(rows, schema=["name", "index", "value"], orient="row").write_csv(SPECS / f"{EXT}.csv")
    idx = "chooser.ptype, chooser.has_mandatory_tour, chooser.has_joint_tour, chooser.nonmandatory_tour_type"
    spec = {
        "model": EXT,
        "type": "mnl",
        "unit": "persons",
        "coefficients": f"{EXT}.csv",
        "alternatives": ["x0", "x1", "x2"],
        "utilities": {f"x{k}": f"p.ext['x{k}', {idx}]" for k in range(3)},
    }
    (SPECS / f"{EXT}.yaml").write_text(imp.dump_yaml(spec))


# ---------------------------------------------------------------- choosers
def joint_counts(tours: pl.DataFrame | None, persons: pl.DataFrame) -> pl.DataFrame:
    """num_hh_joint_*_tours (household counts of joint tours; 'maint' as in the CSV, which matches none)."""
    out = persons.select("person_id", "household_id")
    jt = (
        tours.filter(pl.col("tour_category").cast(pl.String) == "joint").with_columns(
            pl.col("tour_type").cast(pl.String)
        )
        if tours is not None
        else None
    )
    spec = {
        "num_hh_joint_tours": None,
        "num_hh_joint_shop_tours": "shopping",
        "num_hh_joint_eatout_tours": "eatout",
        "num_hh_joint_maint_tours": "maint",
        "num_hh_joint_social_tours": "social",
        "num_hh_joint_othdiscr_tours": "othdiscr",
    }
    for col, ty in spec.items():
        if jt is None or jt.height == 0:
            out = out.with_columns(pl.lit(0).alias(col))
            continue
        sub = jt if ty is None else jt.filter(pl.col("tour_type") == ty)
        c = sub.group_by("household_id").agg(pl.len().alias(col))
        out = out.join(c, on="household_id", how="left").with_columns(pl.col(col).fill_null(0))
    return out.drop("household_id")


def windows_for(persons, tours, jtp) -> np.ndarray:
    """Time windows after mandatory and joint scheduling (timetable rebuilt from tour start/end)."""
    spans = []
    if tours is not None and "start" in tours.columns:
        t = tours.filter(pl.col("start").is_not_null())
        mand = t.filter(pl.col("tour_category").cast(pl.String) != "joint")
        spans += list(zip(mand["person_id"].to_list(), mand["start"].to_list(), mand["end"].to_list()))
        if jtp is not None and jtp.height:
            j = jtp.select("tour_id", "person_id").join(
                t.filter(pl.col("tour_category").cast(pl.String) == "joint").select("tour_id", "start", "end"),
                on="tour_id",
            )
            spans += list(zip(j["person_id"].to_list(), j["start"].to_list(), j["end"].to_list()))
    return du.windows_from_tours(persons["person_id"].to_numpy(), spans)


def choosers_for(persons, households, lu, tours, jtp=None, windows=None):
    pm = du.persons_merged(persons, households, lu).filter(pl.col("cdap_activity").cast(pl.String).is_in(["M", "N"]))
    if windows is None:
        windows = windows_for(pm, tours, jtp)
    pm = pm.with_columns(max_window=pl.Series(du.max_window(windows)))
    return pm.join(joint_counts(tours, pm), on="person_id", how="left")


def bind(env, ch):
    return env.model(STEP).bind(
        env.ctx({"persons": ch, "nmtf_alts": alternatives()}, {"persons": "person_id", "nmtf_alts": "alt_id"})
    )


# ---------------------------------------------------------------- extension and tours
def extension_choosers(ch: pl.DataFrame, counts: pl.DataFrame, t_idx: int) -> pl.DataFrame:
    """counts must carry _tot0, the total before any extension (ActivitySim computes it once)."""
    a = alternatives()
    ty = TYPES[t_idx]
    if "_tot0" not in counts.columns:
        counts = counts.with_columns(_tot0=sum(pl.col(c) for c in TYPES))
    elig = counts.filter(pl.col("_tot0").is_between(1, 4) & (pl.col(ty) == a[ty].max()))
    pre = ch.select("person_id", "ptype", "num_mand", "num_joint_tours").with_columns(
        has_mandatory_tour=(pl.col("num_mand") > 0).cast(pl.Int64),
        has_joint_tour=(pl.col("num_joint_tours") > 0).cast(pl.Int64),
        nonmandatory_tour_type=pl.lit(t_idx + 1),
    )
    return elig.select("person_id").join(pre, on="person_id", how="left")


def extend(env, ch, counts):
    model = env.model(EXT)
    counts = counts.with_columns(_tot0=sum(pl.col(c) for c in TYPES))
    for i, ty in enumerate(TYPES):
        e = extension_choosers(ch, counts, i)
        if e.height == 0:
            continue
        b = model.bind(env.ctx({"persons": e}, {"persons": "person_id"}))
        add = np.array([int(x[1]) for x in b.choose(env.streams.step(f"{EXT}_{ty}"))])
        upd = pl.DataFrame({"person_id": e["person_id"], "_add": add})
        counts = (
            counts.join(upd, on="person_id", how="left")
            .with_columns((pl.col(ty) + pl.col("_add").fill_null(0)).alias(ty))
            .drop("_add")
        )
    return counts.drop("_tot0")


def make_tours(persons, counts):
    t = du.create_tours(counts, "person_id", TYPES, "non_mandatory")
    p = persons.select("person_id", "household_id", pl.col("home_zone_id").alias("origin"))
    return t.join(p, on="person_id", how="left")


def annotate(persons, tours):
    """annotate_persons_nmtf.csv"""
    t = tours.with_columns(pl.col("tour_type").cast(pl.String), pl.col("tour_category").cast(pl.String))
    cnt = t.group_by("person_id").agg(
        num_non_mand=(pl.col("tour_category") == "non_mandatory").sum(),
        num_escort_tours=(pl.col("tour_type") == "escort").sum(),
        num_eatout_tours=(pl.col("tour_type") == "eatout").sum(),
        num_shop_tours=(pl.col("tour_type") == "shopping").sum(),
        num_maint_tours=(pl.col("tour_type") == "othmaint").sum(),
        num_discr_tours=(pl.col("tour_type") == "othdiscr").sum(),
        num_social_tours=(pl.col("tour_type") == "social").sum(),
    )
    cols = cnt.columns[1:]
    p = persons.drop(cols + ["num_non_escort_tours"], strict=False).join(cnt, on="person_id", how="left")
    p = p.with_columns(*[pl.col(c).fill_null(0).cast(pl.Int8) for c in cols])
    return p.with_columns(num_non_escort_tours=pl.col("num_non_mand") - pl.col("num_escort_tours"))


def run(state: dict, env) -> dict:
    ch = choosers_for(
        state["persons"], state["households"], env.lu, state.get("tours"), state.get("joint_tour_participants")
    )
    b = bind(env, ch)
    alt = b.choose(env.streams.step(STEP)).astype(np.int64)
    a = alternatives()
    counts = pl.DataFrame({"person_id": ch["person_id"], "alt_id": alt}).join(a.select("alt_id", *TYPES), on="alt_id")
    counts = extend(env, ch, counts.drop("alt_id"))
    new = du.assign_tour_ids(state.get("tours"), make_tours(state["persons"], counts))
    state["tours"] = du.append_tours(state.get("tours"), new.with_columns(composition=pl.lit("")))
    freq = pl.DataFrame({"person_id": ch["person_id"], STEP: alt.astype(np.int16)})
    p = state["persons"].drop(STEP, strict=False).join(freq, on="person_id", how="left")
    state["persons"] = annotate(p.with_columns(pl.col(STEP).fill_null(0)), state["tours"])
    return state


# ---------------------------------------------------------------- check
def _ptype_windows(R, persons):
    w = st.read(R, "person_windows", "joint_tour_scheduling")
    idc = "person_id" if "person_id" in w.columns else w.columns[-1]
    cols = [str(c) for c in range(4, 25)]
    w = persons.select("person_id").join(
        w.rename({idc: "person_id"}) if idc != "person_id" else w, on="person_id", how="left"
    )
    return w.select(cols).fill_null(0).to_numpy().astype(np.int8)


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    t = du.Timer()
    a = alternatives()
    A = a.select(TYPES).to_numpy().astype(float)
    tot = A.sum(1)
    maxed = A == A.max(0)
    ext_model = env.model(EXT)
    frames, win_diff, tour_rows_diff = [], 0, 0
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        per = st.read(R, "persons", "joint_tour_scheduling")
        hh = st.read(R, "households", "joint_tour_scheduling")
        tours_in = st.read(R, "tours", "joint_tour_scheduling")
        jtp = st.read(R, "joint_tour_participants", "joint_tour_scheduling")
        res_p = st.read(R, "persons", STEP)
        res_t = st.read(R, "tours", STEP)
        pm = du.persons_merged(per, hh, env.lu).filter(pl.col("cdap_activity").cast(pl.String).is_in(["M", "N"]))
        W_asim = _ptype_windows(R, pm)
        W_mine = windows_for(pm, tours_in, jtp)
        win_diff += int((du.max_window(W_asim) != du.max_window(W_mine)).sum())
        ch = choosers_for(per, hh, env.lu, tours_in, jtp, windows=W_asim)
        b = bind(env, ch)
        P = b.probabilities()
        act = ch.select("person_id").join(res_p.select("person_id", STEP), on="person_id", how="left")[STEP].to_numpy()
        names = [int(x) for x in b.alt_names]
        assert names == list(range(len(a)))
        frames.append(chk.compare(P, names, act, STEP))
        for pt in range(1, 9):
            m = (ch["ptype"] == pt).to_numpy()
            if m.any():
                frames.append(chk.compare(P[m], list(range(len(a))), act[m], f"{STEP}:ptype{pt}"))
        # tours per person by type, after extension: expected = sum_a P[n,a] (count + eligible*maxed*E[ext])
        E_ext = np.zeros((ch.height, len(TYPES)))
        V_ext = np.zeros((ch.height, len(TYPES)))
        for i, ty in enumerate(TYPES):
            e = extension_choosers(
                ch,
                pl.DataFrame(
                    {
                        "person_id": ch["person_id"],
                        **{c: [int(A[:, k].max())] * ch.height for k, c in enumerate(TYPES)},
                    }
                ).with_columns(**{c: (1 if c == ty else 0) for c in TYPES if c != ty}),
                i,
            )
            pe = ext_model.bind(env.ctx({"persons": e}, {"persons": "person_id"})).probabilities()
            E_ext[:, i] = pe @ np.array([0, 1, 2])
            V_ext[:, i] = pe @ np.array([0, 1, 4]) - E_ext[:, i] ** 2
        elig = ((tot >= 1) & (tot <= 4))[:, None] & maxed  # alts x types
        exp_cnt = P @ A + (P @ elig.astype(float)) * E_ext
        m2 = P @ (A**2) + (P @ (elig * (2 * A)).astype(float)) * E_ext + (P @ elig.astype(float)) * (V_ext + E_ext**2)
        var = m2 - exp_cnt**2
        nm = res_t.filter(pl.col("tour_category").cast(pl.String) == "non_mandatory").with_columns(
            pl.col("tour_type").cast(pl.String)
        )
        for k, ty in enumerate(TYPES):
            frames.append(
                pl.DataFrame(
                    {
                        "step": f"{STEP}:tours",
                        "alt": ty,
                        "expected": round(float(exp_cnt[:, k].sum()), 1),
                        "asim": int((nm["tour_type"] == ty).sum()),
                        "sd": round(float(np.sqrt(var[:, k].sum())), 1),
                        "z": 0.0,
                    }
                )
            )
        # extension alone, on ActivitySim's own frequency choices
        counts = pl.DataFrame({"person_id": ch["person_id"], "alt_id": act}).join(
            a.select("alt_id", *TYPES), on="alt_id"
        )
        cnt_asim = nm.group_by("person_id", "tour_type").agg(pl.len().alias("n"))
        for i, ty in enumerate(TYPES):
            e = extension_choosers(ch, counts, i)
            if e.height == 0:
                continue
            pe = ext_model.bind(env.ctx({"persons": e}, {"persons": "person_id"})).probabilities()
            got = (
                e.select("person_id")
                .join(cnt_asim.filter(pl.col("tour_type") == ty), on="person_id", how="left")
                .join(counts.select("person_id", ty), on="person_id")
            )
            add = (got["n"].fill_null(0) - got[ty]).to_numpy()
            frames.append(chk.compare(pe, [0, 1, 2], add, f"{STEP}:extension:{ty}"))
        # bookkeeping: tour rows rebuilt from ActivitySim's own (extended) counts = ActivitySim's rows
        wide = cnt_asim.pivot(on="tour_type", index="person_id", values="n").fill_null(0)
        wide = wide.with_columns(*[pl.lit(0, pl.UInt32).alias(c) for c in TYPES if c not in wide.columns])
        mine = make_tours(per, wide)
        key = ["person_id", "tour_type", "tour_type_num"]
        j = mine.join(
            nm.with_columns(pl.col("tour_category").cast(pl.String)), on=key, how="full", suffix="_asim", coalesce=True
        )
        cols = [
            "tour_type_count",
            "tour_num",
            "tour_count",
            "tour_category",
            "number_of_participants",
            "origin",
            "household_id",
        ]
        bad = j.filter(
            pl.any_horizontal(
                *[pl.col(c).cast(pl.String).ne_missing(pl.col(c + "_asim").cast(pl.String)) for c in cols]
            )
        )
        tour_rows_diff += bad.height + abs(mine.height - nm.height)
    out = loc.pooled_table(
        frames, {"max_window_differing": win_diff, "tour_rows_differing": tour_rows_diff, "check_seconds": t()}
    )
    return loc.write(out, STEP)


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped)
    print(check())
