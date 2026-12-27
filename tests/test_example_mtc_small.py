"""examples/mtc_small: the MTC starter project with a road assignment loop. It lints clean without
its data, and keeps the starter's models, so it can't drift from them."""

from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.settings.fetch import bringing, quoted
from choicegraph.core.settings.project_decl import ProjectDecl

STARTER = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "mtc_small"


@pytest.mark.slow  # reading 33 specs takes several seconds
def test_lints_clean():
    d = describe(EXAMPLE)
    assert not d.problems, d.problems


def test_extends_the_starter_and_holds_only_what_it_changes():
    files = sorted(p.relative_to(EXAMPLE).as_posix() for p in (EXAMPLE / "packages").rglob("*") if p.is_file())
    assert files == [
        "packages/aequilibrae/entities.yaml",
        "packages/aequilibrae/models/assign.yaml",
        "packages/aequilibrae/models/classes.yaml",
        "packages/aequilibrae/models/free_flow.yaml",
        "packages/aequilibrae/models/road_trips.yaml",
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


def test_a_command_brings_the_shapes_that_the_map_names():
    decl = ProjectDecl.load(EXAMPLE)
    inputs = EXAMPLE / "inputs"
    assert decl.zone_map.places[0] == inputs / "zones.geojson"
    brings = bringing(decl.fetch, decl.zone_map.places[0], inputs)
    assert brings.name == "the shapes of the zones"
    assert brings.shown(inputs).endswith(f" {quoted(str(inputs / 'zones.geojson'))}")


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
def test_the_loop_runs_the_demand_models_then_the_assignment():
    run = yaml.safe_load((EXAMPLE / "project.yaml").read_text())["run"]
    (loop,) = [e["loop"] for e in run if isinstance(e, dict)]
    assert loop["steps"] == ["activitysim", "aequilibrae.assign"]  # every stage the run does not name, then roads
    assert [e for e in run if isinstance(e, str)] == [
        "aequilibrae.free_flow",
        "aequilibrae.transit",
        "activitysim.outputs",
    ]
    package = yaml.safe_load((EXAMPLE / "packages" / "aequilibrae" / "package.yaml").read_text())["steps"]
    assert package == {
        "free_flow": ["free_flow"],
        "assign": ["road_trips", "assign"],
        "transit": ["transit_trips", "transit_assign"],
    }
    graph = describe(EXAMPLE)
    assert graph.order_text.startswith("aequilibrae.free_flow → loop demand_supply [activitysim: ")
    assert graph.order_text.endswith("aequilibrae.assign] → aequilibrae.transit → activitysim.outputs")


def _backwards(project: Path) -> list[str]:
    """The step-to-step links, apart from feedback, that the graph page would draw running backwards."""
    d = describe(project)
    at = {n.id: n.position for n in d.nodes.values() if n.order}
    assert all(p is not None for p in at.values()) and len(set(at.values())) == len(at)
    return [f"{x.src} > {x.dst}" for x in d.depends if not x.feedback and at[x.src] >= at[x.dst]]


@pytest.mark.slow
def test_the_graph_page_orders_steps_as_a_run_runs_them_not_package_by_package():
    # the loop runs activitysim steps and then aequilibrae.assign, though aequilibrae is the first package
    d = describe(EXAMPLE)
    assert d.packages_in_order[0] == "aequilibrae"
    assert d.nodes["s:aequilibrae:1"].position > d.nodes["s:activitysim:1"].position
    assert _backwards(EXAMPLE) == []
