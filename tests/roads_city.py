"""The city of citydata.py with roads: a ring with a node on each zone, which AequilibraE assigns in a loop with the travel models."""

import importlib.util
import re
import sys
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from citydata import copy_city

# skipped on a Mac only: on Linux a missing AequilibraE must fail, not skip
needs_aequilibrae = pytest.mark.skipif(
    sys.platform == "darwin" and importlib.util.find_spec("aequilibrae") is None,
    reason="AequilibraE has no macOS wheels",
)

WITH = """
            matrices: demand
            periods: {AM: 1, IP: 2}
            links: {time: minutes, capacity: capacity, distance: 0.5}
            bpr: {alpha: 0.5, beta: 4}
            classes:
              car: {cost: "toll_{period}", skims: {time: car_time}}
            algorithm: bfw
            gap: 1e-5
            max_iterations: 200
            cores: 1
"""


RUN_ORDER = """run:
  - travel
  - roads
  - loop:
      name: demand_supply
      max_iterations: 8
      until: {demand_change: 0.05}
      steps: [travel.demand_supply, aequilibrae.assign]
"""
LOOP = f"""package: aequilibrae
steps:
  - stage: assign
    od_matrices:
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - use: aequilibrae.assign
    with:{WITH}"""


def project(tmp_path, capacity: float, loop: str = LOOP) -> Path:
    """The city's travel package with a ring of roads: each zone has a node on it, a minute away."""
    proj = tmp_path / "proj"
    copy_city(proj)
    pkg = proj / "packages" / "travel"
    text = (pkg / "package.yaml").read_text()
    (pkg / "package.yaml").write_text(
        text.replace(
            "  - model: models/tour_mode.yaml\n", "  - stage: demand_supply\n    model: models/tour_mode.yaml\n"
        )
    )
    aeq = proj / "packages" / "aequilibrae"
    aeq.mkdir()
    (aeq / "package.yaml").write_text(loop)
    (aeq / "supply.yaml").write_text("classes:\n  car: {modes: [drive_alone]}\n")
    roads = proj / "packages" / "roads"
    roads.mkdir()
    (roads / "package.yaml").write_text("package: roads\nsteps: []\n")
    (roads / "entities.yaml").write_text(
        "entities:\n  links:\n    key: link_id\n    attrs: [minutes, capacity, toll_AM, toll_IP]\n"
    )
    y = (proj / "project.yaml").read_text()
    (proj / "project.yaml").write_text(re.sub(r"^run: .*\n", RUN_ORDER, y, flags=re.M))
    zones = choicegraph.open(proj, options={"households": 1}).world.skim_catalog.base().zone_ids
    n = len(zones)
    nodes = [1000 + i for i in range(n)]
    ring = [(nodes[i], nodes[(i + 1) % n], 3.0) for i in range(n)]
    ways = ring + [(b, a, t) for a, b, t in ring]
    ways += [(int(z), k, 1.0) for z, k in zip(zones, nodes, strict=True)]
    ways += [(k, int(z), 1.0) for z, k in zip(zones, nodes, strict=True)]
    ways += [(999_999, nodes[0], 0.1), (nodes[2], 999_999, 0.1)]  # a zone the run doesn't have
    links = pl.DataFrame(ways, schema=["from_node", "to_node", "minutes"], orient="row").with_columns(
        link_id=pl.int_range(1, len(ways) + 1), capacity=pl.lit(capacity), toll_AM=pl.lit(0.0), toll_IP=pl.lit(0.0)
    )
    links.write_csv(proj / "links.csv")
    inputs = proj / "data.py"
    inputs.write_text(
        inputs.read_text()
        + f"""

_build = build


def build(world, **options):
    from pathlib import Path

    from choicegraph.extensions.aequilibrae import read_links

    _build(world, **options)
    zones = {[int(z) for z in zones]}
    read_links(world, Path({str(proj)!r}) / "links.csv", zones=zones, centroids=(999_000, 999_999))
"""
    )
    return proj
