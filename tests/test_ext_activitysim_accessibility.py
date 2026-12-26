"""The activitysim accessibility kind: zone columns summed over every destination zone."""

import numpy as np
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.steps.team import _Member
from citydata import copy_city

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
    copy_city(proj)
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
    cg = choicegraph.open(project, options={"households": 50})
    cg.run_package("travel")
    zones = cg.view("zones").sort("zone_id")
    skims = cg.world.current_skims()
    pos = skims.positions(zones["zone_id"].to_numpy())
    m = lambda name, period: np.asarray(skims.matrix(name, period), dtype=float)[np.ix_(pos, pos)]
    cost = zones["parking_cost"].to_numpy().astype(float)
    expected = np.log1p(np.exp((m("car_time", "AM") + m("car_time", "IP").T) * -0.1) @ cost)
    assert np.allclose(zones["parking_access"].to_numpy(), expected)
    assert np.allclose(zones["near_parking"].to_numpy(), np.log1p((m("dist", "AM") <= 5.0) @ cost))
    assert cg.log.frame.filter(cg.log.frame["model"] == "access").height == 0


def test_a_destination_that_is_not_available_adds_nothing(project):
    spec = project / "packages" / "travel" / "models" / "access.yaml"
    text = SPEC.replace("(dest.parking_cost * (od.dist <= p.near))", "dest.parking_cost")
    rule = "availability: {near_parking: (od.dist <= 5) and (dest.parking_cost > 0)}"
    spec.write_text(text.replace("alternatives:", f"{rule}\nalternatives:"))
    cg = choicegraph.open(project, options={"households": 50})
    cg.run_package("travel")
    zones, skims = cg.view("zones"), cg.world.current_skims()
    pos = skims.positions(zones["zone_id"].to_numpy())
    cost = zones["parking_cost"].to_numpy()
    left = (np.asarray(skims.matrix("dist", "AM"))[np.ix_(pos, pos)] <= 5) & (cost > 0)
    assert set(left.any(axis=1)) == {True, False} and not left.all(axis=1).any()  # some zones have none left
    assert np.allclose(zones["near_parking"].to_numpy(), np.log1p(left @ cost))


@pytest.mark.parametrize("size", [4, 30])  # 30: more processes than zones
def test_the_processes_of_the_shared_phase_work_out_a_share_of_the_zones_each(project, size):
    """Every process holds all the zones, and would work out all of them."""
    asked: list[tuple[str, np.ndarray]] = []

    class Process(_Member):
        def gather(self, what, value):
            asked.append((what, value))
            raise InterruptedError  # the other processes are not here to answer

    cg = choicegraph.open(project, options={"households": 50})
    for rank in range(size):
        cg._team = Process(rank, size, None, None)
        with pytest.raises(InterruptedError):
            cg.run_package("travel")
    assert {what for what, _ in asked} == {"accessibility access"} and len(asked) == size
    assert sorted({part.shape[0] for _, part in asked}) == ([6, 7] if size == 4 else [0, 1])
    whole = choicegraph.open(project, options={"households": 50})
    whole.run_package("travel")
    columns = whole.view("zones").select("parking_access", "near_parking").to_numpy()
    assert np.array_equal(np.concatenate([part for _, part in asked]), columns)


def test_graph_shows_the_columns_it_writes(project):
    g = describe(project)
    assert not g.problems, g.problems
    node = next(n for n in g.nodes.values() if n.label == "access")
    assert "writes zones.near_parking, zones.parking_access" in node.detail
