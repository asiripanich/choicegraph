"""Shared bits for importing the MTC example's ActivitySim configs."""
from __future__ import annotations
import os
from pathlib import Path
import yaml

HERE = Path(__file__).resolve().parents[1]          # examples/activitysim_mtc
# ActivitySim's prototype_mtc example (configs + data), see fetch_activitysim.sh
EXAMPLE = Path(os.environ.get("ASIM_EXAMPLE", HERE / "activitysim" / "prototype_mtc"))
CONFIGS = EXAMPLE / "configs"
SPECS = Path(os.environ.get("PORT_SPECS", HERE / "specs"))


def cfg(name: str) -> Path:
    return CONFIGS / name


def yaml_cfg(name: str) -> dict:
    with open(cfg(name)) as f:
        return yaml.safe_load(f) or {}


def constants(model_yaml: str | None = None) -> dict:
    c = dict(yaml_cfg("constants.yaml"))
    settings = yaml_cfg("settings.yaml")
    for k, v in settings.items():
        if not isinstance(v, (dict, list)):
            c[f"setting:{k}"] = v
    if model_yaml:
        c.update(yaml_cfg(model_yaml).get("CONSTANTS") or {})
    return c


LAND_USE_NAMES = {"orig": "orig", "dest": "dest"}

# what the importer resolves at import time for tour-level preprocessors
TOUR_FLAGS = {
    "_DF_IS_TOUR": True,
    "has:tour_category": True,
    "has:land_use.access_dist_transit": False,
    "df[dest_col_name]": "dest",
    "df[orig_col_name]": "orig",
    "reindex:land_use:dest": "dest",
    "reindex:land_use:orig": "orig",
    "reindex:tours:df.parent_tour_id": "parent",
    "lognormal_sd_zero": True,
}

RESULTS = Path(os.environ.get("PORT_RESULTS", HERE / "results"))
# ActivitySim reference runs (seed0, seed1, ... with checkpoints), see run_activitysim.sh
RUNS = Path(os.environ.get("ASIM_RUNS", HERE / "activitysim" / "runs"))
