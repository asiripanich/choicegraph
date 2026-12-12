"""Tour mode choice: imported from the ActivitySim config, preprocessor included.

ActivitySim: tour_mode_choice.yaml + .csv + coefficients + template + annotate preprocessor,
3-level nested logit, coefficients templated by tour_purpose. Imported whole (no hand edits).
"""

import numpy as np
import polars as pl
from asim_mtc import importer as imp, asim_state as st, check as chk, choosers
from asim_mtc.common import cfg, yaml_cfg, constants, TOUR_FLAGS, SPECS, RESULTS, RUNS

ALTS_ORDER = None


def build(atwork: bool = False, out=SPECS):
    y = yaml_cfg("tour_mode_choice.yaml")
    const = constants("tour_mode_choice.yaml")
    flags = dict(TOUR_FLAGS, _HAVE_PARENT_TOURS=atwork)
    pre = y["preprocessor"]["SPEC"]
    derived, skipped_pre = imp.import_preprocessor(
        cfg(pre if pre.endswith(".csv") else pre + ".csv"), constants=const, flags=flags
    )
    coefs = imp.read_coefficients(cfg(y["COEFFICIENTS"]))
    template = imp.read_template(cfg(y["COEFFICIENT_TEMPLATE"]))
    m = imp.import_spec(
        cfg(y["SPEC"]),
        coefs,
        model="atwork_mode" if atwork else "tour_mode",
        unit="tours",
        constants=const,
        nests=y["NESTS"],
        template=template,
        segment="chooser.tour_purpose",
        derived=derived,
        flags=flags,
        od={
            "orig": "chooser.origin",
            "dest": "chooser.destination",
            "period": "chooser.out_period",
            "back_period": "chooser.in_period",
        },
    )
    m.skipped = skipped_pre + m.skipped
    m.write(out)
    return m


def run(state: dict, env, tours_filter=None) -> dict:
    """Micro: choose a mode for every non-atwork tour. Adds tour_mode and mode_choice_logsum."""
    tours = state["tours"]
    todo = tours.filter(pl.col("tour_category") != "atwork")
    ch = choosers.tours_for_mode(todo, state["persons"], state["households"], env.lu)
    b = env.model("tour_mode").bind(env.ctx({"tours": ch}, {"tours": "tour_id"}))
    res = pl.DataFrame(
        {
            "tour_id": ch["tour_id"],
            "tour_mode": b.choose(env.streams.step("tour_mode")),
            "mode_choice_logsum": b.logsums(),
        }
    )
    state["tours"] = tours.drop([c for c in ("tour_mode", "mode_choice_logsum") if c in tours.columns]).join(
        res, on="tour_id", how="left"
    )
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    model = env.model("tour_mode")
    frames, bypurp, worst = [], [], 0.0
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        tours = st.read(R, "tours", "non_mandatory_tour_scheduling")
        per = st.read(R, "persons", "non_mandatory_tour_frequency")
        hh = st.read(R, "households", "joint_tour_frequency")
        res = st.read(R, "tours", "tour_mode_choice_simulate")
        ch = choosers.tours_for_mode(tours, per, hh, env.lu)
        b = model.bind(env.ctx({"tours": ch}, {"tours": "tour_id"}))
        P = b.probabilities()
        alts = list(b.alt_names)
        got = ch.select("tour_id").join(
            res.select("tour_id", "tour_mode", "mode_choice_logsum"), on="tour_id", how="left"
        )
        worst = max(worst, float(np.abs(b.logsums() - got["mode_choice_logsum"].to_numpy()).max()))
        act = got["tour_mode"].to_numpy()
        frames.append(chk.compare(P, alts, act, "tour_mode"))
        for pur in sorted(set(ch["tour_purpose"].to_list())):
            m = (ch["tour_purpose"] == pur).to_numpy()
            bypurp.append(chk.compare(P[m], alts, act[m], f"tour_mode:{pur}"))
    out = pl.concat([chk.pooled(frames), chk.pooled(bypurp)]).filter(pl.col("expected") + pl.col("asim") > 0)
    out = out.with_columns(pl.lit(worst).alias("max_logsum_diff"))
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / "check_tour_mode.csv")
    return out


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", len(m.skipped), "skipped")
    print(check())
