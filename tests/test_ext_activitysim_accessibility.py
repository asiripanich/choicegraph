"""The activitysim accessibility kind: zone columns summed over every destination zone."""

import shutil
from pathlib import Path

import numpy as np
import pytest

import choicegraph
from choicegraph.core.graph import describe

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"

SPEC = """model: access
unit: zones
od: {orig: chooser.zone_id, period: AM, back_period: IP}
coefficients: access.csv
alternatives: [parking_access, near_parking]
attributes:
  parking_access: {is_parking_access: 1}
  near_parking: {is_near_parking: 1}
utilities:
  - is_parking_access * dest.parking_cost * exp((od.car_time + do.car_time) * p.decay)
  - is_near_parking * (dest.parking_cost * (od.dist <= p.near))
"""


@pytest.fixture
def project(tmp_path):
    proj = tmp_path / "proj"
    shutil.copytree(URBAN / "packages" / "travel", proj / "packages" / "travel")
    shutil.copy(URBAN / "data.py", proj / "data.py")
    text = (URBAN / "project.yaml").read_text().replace("packages: [demography, landuse, travel]", "packages: [travel]")
    (proj / "project.yaml").write_text(text.replace("each_year: [demography, landuse, travel]", "each_year: [travel]"))
    pkg = proj / "packages" / "travel"
    (pkg / "models" / "access.yaml").write_text(SPEC)
    (pkg / "models" / "access.csv").write_text('name,index,value\ndecay,"",-0.1\nnear,"",5.0\n')
    (pkg / "package.yaml").write_text(
        (pkg / "package.yaml")
        .read_text()
        .replace("steps:\n", "steps:\n  - model: models/access.yaml\n    kind: activitysim.accessibility\n", 1)
    )
    return proj


def test_columns_are_log_one_plus_the_sum_over_destinations(project):
    cg = choicegraph.open(project, households=50)
    cg.run("travel", 2025)
    zones = cg.view("zones", 2025).sort("zone_id")
    skims = cg.world.skims_for(2025)
    pos = skims.positions(zones["zone_id"].to_numpy())
    m = lambda name, period: np.asarray(skims.matrix(name, period), dtype=float)[np.ix_(pos, pos)]
    cost = zones["parking_cost"].to_numpy().astype(float)
    expected = np.log1p(np.exp((m("car_time", "AM") + m("car_time", "IP").T) * -0.1) @ cost)
    assert np.allclose(zones["parking_access"].to_numpy(), expected)
    assert np.allclose(zones["near_parking"].to_numpy(), np.log1p((m("dist", "AM") <= 5.0) @ cost))
    assert cg.log.frame.filter(cg.log.frame["model"] == "access").height == 0


def test_graph_shows_the_columns_it_writes(project):
    g = describe(project)
    assert not g.problems, g.problems
    node = next(n for n in g.nodes.values() if n.label == "access")
    assert "writes zones.parking_access, zones.near_parking" in node.detail
