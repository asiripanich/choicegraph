"""Step dependencies (core/depends.py) and the stages steps belong to (stage:)."""

import json
import shutil
from pathlib import Path

import pytest

from choicegraph.core.decl import load_package
from choicegraph.core.graph import describe, to_json
from choicegraph.spec import SpecError

ROOT = Path(__file__).resolve().parents[1]
URBAN = ROOT / "examples" / "urban"
PROJECTS = ROOT / "choicegraph" / "extensions" / "activitysim" / "projects"


def arrows(g, **where):
    """(from, to) -> columns, by step name."""
    name = {i: n.label for i, n in g.nodes.items()}
    return {
        (name[d.src], name[d.dst]): d.columns for d in g.depends if all(getattr(d, k) == v for k, v in where.items())
    }


def test_the_example_citys_dependencies():
    g = describe(URBAN)
    assert arrows(g, implied=False, feedback="") == {
        ("survival", "birth"): ["persons rows"],
        ("birth", "start_work"): ["persons rows"],
        ("start_work", "make_tours"): ["persons.has_licence", "persons.worker"],
        ("household_move", "vacant_dwellings"): ["households.moving"],
        ("vacant_dwellings", "residential_location"): ["zones.vacant_dwellings"],
        ("residential_location", "tour_mode"): ["households.home_zone"],  # through a derived column and two links
        ("firm_relocation", "vacant_floorspace"): ["firms.relocating"],
        ("vacant_floorspace", "firm_location"): ["buildings.vacant_floorspace"],
        ("make_tours", "tour_mode"): ["tours rows"],
        ("tour_mode", "accessibility"): ["tour_mode choices"],  # the only model the step's code names
    }
    # accessibility is published last, so the models before it read last year's
    assert arrows(g, feedback="year") == {
        ("accessibility", "residential_location"): ["travel.logsum"],
        ("accessibility", "firm_location"): ["travel.logsum"],
    }
    assert ("survival", "start_work") in arrows(g, implied=True)  # survival -> birth -> start_work
    writes = {n.label: n.writes for n in g.nodes.values()}
    assert writes["firm_location"] == ["buildings.price", "firms.building"] and writes["tour_mode"] == []


def test_json_holds_dependencies_stages_and_writes():
    out = json.loads(to_json(describe(URBAN)))
    assert {"src", "dst", "columns", "implied", "feedback"} == set(out["depends"][0])
    step = next(n for n in out["nodes"] if n["label"] == "make_tours")
    assert step["stage"] == "travel" and step["writes"] == ["tours rows"]


def travel(tmp_path, old, new):
    """The example city's travel package alone, with one change."""
    proj = tmp_path / "proj"
    shutil.copytree(URBAN, proj, ignore=shutil.ignore_patterns("demography", "landuse", "__pycache__"))
    y = proj / "project.yaml"
    y.write_text(y.read_text().replace("[demography, landuse, travel]", "[travel]"))
    pkg = proj / "packages" / "travel" / "package.yaml"
    assert old in pkg.read_text()
    pkg.write_text(pkg.read_text().replace(old, new))
    return proj


LOOP = """  - loop:
      name: supply
      max_iterations: 3
      steps:
        - model: models/tour_mode.yaml
        - od_matrices: {from: tours, mode: tour_mode, origin: home_zone, destination: dest_zone, classes: supply.yaml#classes}
        - python: steps.assign
          reads: [od_matrices.demand]
          writes: [skims.car_time]
"""


def test_a_loop_feeds_its_skims_back_and_is_a_stage(tmp_path):
    proj = travel(tmp_path, "  - model: models/tour_mode.yaml\n", LOOP)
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
        "accessibility": "after supply",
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
    steps = package(tmp_path, None, "Long-term choices", None, "Trips", None).steps
    assert [s.stage for s in steps] == ["p", "Long-term choices", "Long-term choices", "Trips", "Trips"]
    assert all("stage" not in s.options for s in steps)


def test_bad_stages_are_refused(tmp_path):
    with pytest.raises(SpecError, match=r"steps\[2\]: two stages are named 'Trips'"):
        package(tmp_path, "Trips", "Tours", "Trips")
    for bad in ("", 3):
        with pytest.raises(SpecError, match="stage: is a name"):
            package(tmp_path, bad)
    inner = LOOP.replace("- model: models/tour_mode.yaml", "- stage: Modes\n          model: models/tour_mode.yaml")
    proj = travel(tmp_path, "  - model: models/tour_mode.yaml\n", inner)
    with pytest.raises(SpecError, match="a loop is one stage, named after the loop"):
        load_package(proj / "packages" / "travel")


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
    assert all(order[a] < order[b] for a, b in every)  # one base year: nothing feeds back
    assert len({n.stage for n in g.nodes.values() if n.order}) == 10
