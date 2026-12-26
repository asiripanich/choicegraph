"""Step dependencies (core/packages/depends.py) and the stages steps belong to (stage:)."""

import json
import re
from pathlib import Path

import pytest

from choicegraph.core.lint.graph import describe
from choicegraph.core.lint.render import to_json
from choicegraph.core.steps.package_files import load_package
from choicegraph.errors import SpecError
from citydata import CITY, copy_city

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ROOT / "choicegraph" / "extensions" / "activitysim" / "projects"


def arrows(g, **where):
    """(from, to) -> columns, by step name."""
    name = {i: n.label for i, n in g.nodes.items()}
    return {
        (name[d.src], name[d.dst]): d.columns for d in g.depends if all(getattr(d, k) == v for k, v in where.items())
    }


def test_the_example_citys_dependencies():
    g = describe(CITY)
    assert arrows(g, implied=False, feedback="") == {
        ("make_tours", "tour_mode"): ["tours rows"],
        ("tour_mode", "accessibility"): ["tour_mode choices"],  # the only model the step's code names
        ("accessibility", "firm_location"): ["travel.logsum"],  # travel runs first, so the others read its measure
        ("accessibility", "residential_location"): ["travel.logsum"],
        ("firm_relocation", "vacant_floorspace"): ["firms.relocating"],
        ("vacant_floorspace", "firm_location"): ["buildings.vacant_floorspace"],
        ("household_move", "vacant_dwellings"): ["households.moving"],
        ("vacant_dwellings", "residential_location"): ["zones.vacant_dwellings"],
    }
    assert arrows(g, feedback="iteration") == {}  # no loop in the city
    assert ("make_tours", "accessibility") in arrows(g, implied=True)  # make_tours -> tour_mode -> accessibility
    writes = {n.label: n.writes for n in g.nodes.values()}
    assert writes["firm_location"] == ["buildings.price", "firms.building"] and writes["tour_mode"] == []


def test_a_step_that_reads_a_table_whole_follows_what_its_derived_columns_read(tmp_path):
    """persons.income is worked out from the households, which the step does not name."""
    proj = copy_city(tmp_path / "city")
    travel = proj / "packages" / "travel"
    reads = "\n\ndef reads(step):\n    step.table('persons')\n"
    raises = "\n\ndef raises(households):\n    return households.select('hh_id', income=pl.col('income') * 2)\n"
    (travel / "steps.py").write_text((travel / "steps.py").read_text() + reads + raises)
    entities = (travel / "entities.yaml").read_text()
    (travel / "entities.yaml").write_text(
        entities.replace("      licensed_adult:", "      income: household.income\n      licensed_adult:")
    )
    package = (travel / "package.yaml").read_text()
    (travel / "package.yaml").write_text(
        package
        + "  - {python: steps.raises, reads: [households], writes: [households.income]}\n"
        + "  - {python: steps.reads, reads: [persons], writes: []}\n"
    )
    g = describe(proj)
    assert g.problems == [] and arrows(g)["raises", "reads"] == ["households.income"]


def test_json_holds_dependencies_stages_and_writes():
    out = json.loads(to_json(describe(CITY)))
    assert {"src", "dst", "columns", "implied", "feedback"} == set(out["depends"][0])
    step = next(n for n in out["nodes"] if n["label"] == "make_tours")
    assert step["stage"] == "travel" and step["writes"] == ["tours rows"]


def travel(tmp_path, old, new):
    """The example city's travel package alone, with one change."""
    proj = tmp_path / "proj"
    copy_city(proj)
    pkg = proj / "packages" / "travel" / "package.yaml"
    assert old in pkg.read_text()
    pkg.write_text(pkg.read_text().replace(old, new))
    return proj


LOOP = """  - stage: supply
    model: models/tour_mode.yaml
  - od_matrices: {from: tours, mode: tour_mode, origin: home_zone, destination: dest_zone, classes: supply.yaml#classes}
  - python: steps.assign
    reads: [od_matrices.demand]
    writes: [skims.car_time]
"""
RUN = """run:
  - travel.travel
  - loop: {name: supply, max_iterations: 3, steps: [travel.supply]}
  - travel.after_supply
"""


def test_a_loop_feeds_its_skims_back(tmp_path):
    proj = travel(tmp_path, "  - model: models/tour_mode.yaml\n", LOOP)
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(
        pkg.read_text().replace(
            "  - python: steps.accessibility\n", "  - stage: after_supply\n    python: steps.accessibility\n"
        )
    )
    path = proj / "project.yaml"
    path.write_text(re.sub(r"^run: .*\n", RUN, path.read_text(), flags=re.M))
    (proj / "packages" / "travel" / "supply.yaml").write_text("classes: {all: {}}\n")
    with open(proj / "packages" / "travel" / "steps.py", "a") as f:
        f.write("\n\ndef assign(step):\n    step.matrices('demand')\n")
    g = describe(proj)
    assert not g.problems, g.problems
    forward = arrows(g, implied=False, feedback="")
    assert forward[("tour_mode", "od_matrices.demand")] == ["tour_mode choices"]
    assert forward[("od_matrices.demand", "assign")] == ["od_matrices.demand"]
    assert arrows(g, feedback="iteration") == {("assign", "tour_mode"): ["skims.car_time"]}
    stages = {n.label: n.stage for n in g.nodes.values() if n.order}
    assert stages == {
        "make_tours": "travel",
        "tour_mode": "supply",
        "od_matrices.demand": "supply",
        "assign": "supply",
        "accessibility": "after_supply",
    }


def package(tmp_path, *stages):
    """A package with one step per stage named (None: no stage:)."""
    steps = [
        {"python": f"steps.s{i}", "reads": [], "writes": [], **({"stage": s} if s is not None else {})}
        for i, s in enumerate(stages)
    ]
    (tmp_path / "package.yaml").write_text(json.dumps({"package": "p", "steps": steps}))
    return load_package(tmp_path)


def test_a_stage_runs_until_the_next_one(tmp_path):
    steps = package(tmp_path, None, "long_term", None, "trips", None).steps
    assert [s.stage for s in steps] == ["p", "long_term", "long_term", "trips", "trips"]
    assert all("stage" not in s.options for s in steps)


def test_bad_stages_are_refused(tmp_path):
    with pytest.raises(SpecError, match=r"two stages are named 'trips'"):
        package(tmp_path, "trips", "tours", "trips")
    for bad in ("", 3, "Long-term choices"):
        with pytest.raises(SpecError, match="a stage's name is made of"):
            package(tmp_path, bad)


@pytest.mark.slow
def test_mtc_dependencies_and_stages():
    g = describe(PROJECTS / "mtc")
    every, drawn = arrows(g), arrows(g, implied=False)
    assert len(drawn) < len(every) / 4  # what the interactive page leaves out
    # kinds say what they write and read besides their spec
    assert "tours rows" in every["mandatory_tour_frequency", "mandatory_tour_scheduling_work"]
    assert "trips rows" in every["stop_frequency", "trip_purpose"]
    assert "vehicles.body_type" in every["vehicle_type_choice", "vehicle_allocation"]
    assert "tours.start" in every["mandatory_tour_scheduling_work", "trip_scheduling"]
    assert every["mandatory_tour_scheduling_work", "mandatory_tour_scheduling_school"] == ["persons time windows"]
    # every model that fills part of a column counts, not only the last
    for model in ("joint_tour_destination", "non_mandatory_tour_destination", "atwork_subtour_destination"):
        assert "tours.destination" in every[model, "trip_destination"]
    order = {n.label: n.order for n in g.nodes.values()}
    assert all(order[a] < order[b] for a, b in every)  # one run: nothing feeds back
    assert len({n.stage for n in g.nodes.values() if n.order}) == 11  # the starter's ten and outputs
