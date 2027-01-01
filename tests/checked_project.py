"""A tiny project with input tables and skims, for the tests of `check --data` and of its screen in the app."""

import numpy as np
import polars as pl

from choicegraph.skimstore import SkimStoreWriter

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [area]}
  households:
    key: household_id
    attrs: {income: {type: float, min: 0}, size: }
    links: {home_zone_id: {to: zones}}
"""
STEPS = """package: base
steps:
  - python: steps.use
    reads: [households.income, households.size, zones.area]
    writes: [households.income]
    skims: [time, cost]
"""


def write(folder, name, frame):
    pl.DataFrame(frame).write_csv(folder / f"{name}.csv")


def project(root, zones=(1, 2, 3), households=(), times=None):
    package = root / "packages" / "base"
    package.mkdir(parents=True)
    (package / "entities.yaml").write_text(ENTITIES, encoding="utf-8")
    (package / "package.yaml").write_text(STEPS, encoding="utf-8")
    (package / "steps.py").write_text("def use(step):\n    raise AssertionError('no model runs')\n", encoding="utf-8")
    (root / "project.yaml").write_text(
        "run: [base]\nsample: 1\nskims: skims\ninputs:\n  zones: {file: zones}\n  households: {file: households}\n",
        encoding="utf-8",
    )
    inputs = root / "inputs"
    inputs.mkdir()
    write(inputs, "zones", {"zone_id": list(zones), "area": [1.0] * len(zones)})
    homes = {"household_id": [1, 2, 3], "income": [1.0, 2.0, 3.0], "size": [1, 2, 3], "home_zone_id": [1, 2, 3]}
    write(inputs, "households", {**homes, **dict(households)})
    with SkimStoreWriter(inputs / "skims", [1, 2, 3]) as w:
        for period in ("AM", "PM"):
            w.add("time", period, np.full((3, 3), 5.0) if times is None else times)
        w.add("cost", None, np.full((3, 3), 1.0))
        w.add("unused", None, np.full((3, 3), np.nan))  # no step reads it
    return str(root)
