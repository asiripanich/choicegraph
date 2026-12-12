"""Auto ownership: auto_ownership.yaml/.csv/coefficients, imported whole (simple MNL, 5 alternatives)."""

import polars as pl
from asim_mtc import importer as imp
from asim_mtc.common import cfg, yaml_cfg, SPECS

STEP = "auto_ownership"


def build(out=SPECS, lu_columns=()):
    y = yaml_cfg("auto_ownership.yaml")
    const = dict(y.get("CONSTANTS") or {})
    const.update(yaml_cfg("constants.yaml"))
    names = {c: f"orig.{c}" for c in lu_columns if c != "zone_id"}
    m = imp.import_spec(
        cfg(y["SPEC"]),
        imp.read_coefficients(cfg(y["COEFFICIENTS"])),
        model=STEP,
        unit="households",
        constants=const,
        names=names,
        od={"orig": "chooser.home_zone_id"},
    )
    m.write(out)
    return m


def run(state: dict, env) -> dict:
    hh = state["households"]
    b = env.model(STEP).bind(env.ctx({"households": hh}, {"households": "household_id"}))
    if env.mode == "fractional":  # expected value, kept for the fractional report
        state.setdefault("fractional", {})["auto_ownership"] = b.enumerate().with_columns(
            pl.lit("auto_ownership").alias("step")
        )
    choice = b.choose(env.streams.step(STEP))
    cars = pl.Series([int(c[-1]) for c in choice])
    state["households"] = hh.drop("auto_ownership", strict=False).with_columns(auto_ownership=cars)
    return state


if __name__ == "__main__":
    from asim_mtc.env import Env

    print(build(lu_columns=Env.load().lu.columns).rows)
