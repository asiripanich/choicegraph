"""examples/mtc_loop: the MTC starter project with a road assignment loop. It lints clean without
its data, and keeps the starter's models, so it can't drift from them."""

from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.core.project import ProjectDecl

STARTER = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "mtc_loop"


def _steps(project: Path) -> list[dict]:
    return yaml.safe_load((project / "packages" / "activitysim" / "package.yaml").read_text())["steps"]


def _unstaged(step: dict) -> dict:
    step = {k: v for k, v in step.items() if k != "stage"}  # a loop's steps have no stages
    with_ = {
        k: v for k, v in step.get("with", {}).items() if k != "shadow_pricing"
    }  # the example's samples are too small for it
    return {**{k: v for k, v in step.items() if k != "with"}, **({"with": with_} if with_ else {})}


@pytest.mark.slow  # reading 33 specs takes several seconds
def test_lints_clean():
    d = describe(EXAMPLE)
    assert not d.problems, d.problems


def test_extends_the_starter_and_holds_only_what_it_changes():
    files = sorted(str(p.relative_to(EXAMPLE)) for p in (EXAMPLE / "packages").rglob("*") if p.is_file())
    assert files == [
        "packages/activitysim/package.yaml",
        "packages/activitysim/road_trips.yaml",
        "packages/activitysim/supply.py",
        "packages/mtc/entities.yaml",
    ]
    decl = ProjectDecl.load(EXAMPLE)
    assert [layer.folder for layer in decl.chain] == [EXAMPLE, STARTER]
    starter = ProjectDecl.load(STARTER)
    assert {k: v for k, v in decl.inputs.items() if k != "links"} == starter.inputs
    assert decl.options == {**starter.options, "links": "inputs/network/links.parquet"}
    assert decl.origins["inputs.zones"] == "activitysim/mtc" and decl.origins["inputs.links"] == "project.yaml"


def test_loop_holds_the_models_from_accessibility_to_trip_mode():
    steps = _steps(EXAMPLE)
    run = yaml.safe_load((EXAMPLE / "project.yaml").read_text())["run"]
    (loop,) = [e["loop"] for e in run if isinstance(e, dict)]
    assert loop["steps"] == ["activitysim"]  # every stage the run does not name
    assert [e for e in run if isinstance(e, str)] == ["activitysim.empty_roads", "activitysim.outputs"]
    stages = [s["stage"] for s in steps if "stage" in s]
    first = next(i for i, s in enumerate(steps) if s.get("stage") == "accessibility")
    end = next(i for i, s in enumerate(steps) if s.get("stage") == "assignment")
    inside = steps[first:end]  # the road trips and the assignment close the loop; the long-term choices open it
    starter = _steps(STARTER)
    s_first = next(i for i, s in enumerate(starter) if s.get("use") == "activitysim.accessibility")
    s_last = next(i for i, s in enumerate(starter) if s.get("od_matrices", {}).get("name") == "trip_matrices")
    assert [_unstaged(s) for s in inside] == [_unstaged(s) for s in starter[s_first:s_last]]
    assert steps[0]["python"] == "supply.free_flow"
    assert steps[end + 1]["python"] == "supply.assign"
    assert stages[0] == "empty_roads" and stages[-1] == "outputs" and stages.index("assignment") == len(stages) - 2
