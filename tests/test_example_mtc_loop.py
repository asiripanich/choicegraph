"""examples/mtc_loop: the MTC starter project with a road assignment loop. It lints clean without
its data, and keeps the starter's models, so it can't drift from them."""

from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.core.graph import describe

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


def test_keeps_the_starters_specs_and_coefficients():
    models = Path("packages", "activitysim", "models")
    ours = {p.relative_to(EXAMPLE / models) for p in (EXAMPLE / models).rglob("*") if p.is_file()}
    theirs = {p.relative_to(STARTER / models) for p in (STARTER / models).rglob("*") if p.is_file()}
    assert ours == theirs
    assert [p for p in ours if (EXAMPLE / models / p).read_bytes() != (STARTER / models / p).read_bytes()] == []
    starter, ours = (yaml.safe_load((d / "project.yaml").read_text())["inputs"] for d in (STARTER, EXAMPLE))
    assert {k: v for k, v in ours.items() if k != "links"} == starter


def test_loop_holds_the_models_from_accessibility_to_trip_mode():
    steps = _steps(EXAMPLE)
    loop = next(s["loop"] for s in steps if "loop" in s)
    inside = [
        s for s in loop["steps"][:-2]
    ]  # the road trips and the assignment close the loop; the long-term choices open it
    starter = _steps(STARTER)
    first = next(i for i, s in enumerate(starter) if s.get("use") == "activitysim.accessibility")
    last = next(i for i, s in enumerate(starter) if s.get("od_matrices", {}).get("name") == "trip_matrices")
    assert [_unstaged(s) for s in inside] == [_unstaged(s) for s in starter[first:last]]
    assert steps[0]["python"] == "supply.free_flow"
    assert loop["steps"][-1]["python"] == "supply.assign"
