"""examples/mtc/loop: the MTC starter project with a road assignment loop. It passes check without
its data, and keeps the starter's models, so it can't drift from them."""

from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.core.check.graph import describe
from choicegraph.core.settings.project_settings import ProjectDecl

STARTER = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "mtc" / "loop"


@pytest.fixture(scope="module")
def graph():
    return describe(EXAMPLE)


@pytest.mark.slow  # reading 33 specs takes several seconds
def test_passes_check(graph):
    assert not graph.problems, graph.problems


def test_extends_the_starter_and_holds_only_what_it_changes():
    files = sorted(p.relative_to(EXAMPLE).as_posix() for p in (EXAMPLE / "packages").rglob("*") if p.is_file())
    assert files == [
        "packages/aequilibrae/entities.yaml",
        "packages/aequilibrae/models/assign.yaml",
        "packages/aequilibrae/models/classes.yaml",
        "packages/aequilibrae/models/drivers.yaml",
        "packages/aequilibrae/models/free_flow.yaml",
        "packages/aequilibrae/models/road_trips.yaml",
        "packages/aequilibrae/models/road_users.yaml",
        "packages/aequilibrae/models/transit_assign.yaml",
        "packages/aequilibrae/models/transit_trips.yaml",
        "packages/aequilibrae/package.yaml",
    ]
    decl = ProjectDecl.load(EXAMPLE)
    assert [layer.folder for layer in decl.chain] == [EXAMPLE, STARTER]
    starter = ProjectDecl.load(STARTER)
    network = {"links", "transit_segments", "walk_links"}
    assert {k: v for k, v in decl.inputs.items() if k not in network} == starter.inputs
    assert {k: decl.inputs[k].file for k in network} == {k: f"network/{k}" for k in network}
    assert decl.origins["inputs.zones"] == "activitysim/mtc" and decl.origins["inputs.links"] == "project.yaml"


def test_the_demand_package_is_the_starters_but_for_shadow_pricing():
    """The assignment is in the aequilibrae package, so activitysim holds none of it: the starter's steps, with
    steps: in project.yaml taking out the shadow pricing that the example's samples are too small for."""
    steps = ProjectDecl.load(EXAMPLE).declarations(["activitysim"]).packages["activitysim"].steps
    starter = ProjectDecl.load(STARTER).declarations().packages["activitysim"].steps
    assert [(s.label, s.stage) for s in steps] == [(s.label, s.stage) for s in starter]
    changed = {"school_location", "workplace_location"}
    assert {s.label for s in starter if "shadow_pricing" in s.options} == changed
    for mine, theirs in zip(steps, starter, strict=True):
        if mine.label in changed:
            del theirs.options["shadow_pricing"]
        assert mine.options == theirs.options, mine.label


@pytest.mark.slow  # reading 33 specs takes several seconds
def test_the_loop_runs_the_demand_models_then_the_assignment(graph):
    run = yaml.safe_load((EXAMPLE / "project.yaml").read_text())["run"]
    (loop,) = [e["loop"] for e in run if isinstance(e, dict)]
    assert loop["steps"] == ["activitysim", "aequilibrae.assign"]  # every stage the run does not name, then roads
    assert [e for e in run if isinstance(e, str)] == [
        "aequilibrae.free_flow",
        "aequilibrae.transit",
        "aequilibrae.users",
        "activitysim.outputs",
    ]
    package = yaml.safe_load((EXAMPLE / "packages" / "aequilibrae" / "package.yaml").read_text())["steps"]
    assert package == {
        "free_flow": ["free_flow"],
        "assign": ["road_trips", "assign"],
        "transit": ["transit_trips", "transit_assign"],
        "users": ["drivers", "road_users"],
    }
    assert graph.order_text.startswith("aequilibrae.free_flow → loop demand_supply [activitysim: ")
    assert graph.order_text.endswith(
        "aequilibrae.assign] → aequilibrae.transit → aequilibrae.users → activitysim.outputs"
    )


@pytest.mark.slow
def test_the_graph_page_orders_steps_as_a_run_runs_them_not_package_by_package(graph):
    # the loop runs activitysim steps and then aequilibrae.assign, though aequilibrae is the first package
    assert graph.packages_in_order[0] == "aequilibrae"
    assert graph.nodes["s:aequilibrae:1"].position > graph.nodes["s:activitysim:1"].position
    at = {n.id: n.position for n in graph.nodes.values() if n.order}
    assert None not in at.values() and len(set(at.values())) == len(at)
    # no link from step to step runs backwards on the page, but for the feedback of the loop
    assert not [f"{x.src} > {x.dst}" for x in graph.depends if not x.feedback and at[x.src] >= at[x.dst]]
