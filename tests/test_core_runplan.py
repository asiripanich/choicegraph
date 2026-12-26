"""The run plan: one flat list of the steps a run runs, with the loops over them."""

import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages import runplan
from choicegraph.core.packages.depends import Touched
from choicegraph.core.steps.package_files import load_package
from choicegraph.errors import SpecError
from citydata import copy_city, copy_loop


def test_the_plan_lists_each_loaded_package_in_run_order_with_its_loop_span(tmp_path):
    cg = choicegraph.open(copy_loop(tmp_path / "loop"), options={"households": 20})
    plan = cg.plan
    labels = [cg.declarations.packages[p].steps[i].label for p, i in plan.steps]
    assert labels == ["make_tours", "tour_mode", "od_matrices.demand", "assign"]
    (loop,) = plan.loops
    assert (loop.name, loop.first, loop.last, loop.max_iterations) == ("demand_supply", 1, 3, 12)
    assert plan.loop_of(0) is None and plan.loop_of(2) is loop and plan.loop_at(1) is loop and plan.loop_at(2) is None
    assert plan.position("travel", 2) == 2 and plan.position("travel", 9) is None
    assert plan.loop_of_step("travel", 3) is loop
    assert plan.packages == ["travel"]


def test_a_package_only_another_flow_runs_is_not_in_the_plan_but_the_graph_shows_it(tmp_path):
    city = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    flows = "run:\n  short: [travel, housing]\n  whole: [travel, landuse, housing]"
    text = (city / "project.yaml").read_text().replace("run: [travel, landuse, housing]", flows)
    (city / "project.yaml").write_text(text)
    cg = choicegraph.open(city, options={"households": 20})
    assert cg.plan.packages == ["travel", "housing"]
    g = describe(city)
    flags = {t.package: t.in_plan for t in g.touched}
    assert flags == {"travel": True, "housing": True, "landuse": False}
    (city / "project.yaml").write_text(text.replace("  whole: [travel, landuse, housing]", ""))
    assert {t.package for t in describe(city).touched} == {"travel", "housing"}  # no flow names it: not read at all


def test_run_until_and_finish_walk_positions(tmp_path):
    whole = choicegraph.open(copy_city(tmp_path / "a"), options={"households": 30})
    whole.simulate()
    part = choicegraph.open(copy_city(tmp_path / "b"), options={"households": 30})
    part.run_until("tour_mode")
    at, in_loop = part._upto
    assert part.plan.steps[at] == (
        "travel",
        part.declarations.packages["travel"].steps.index(part._step("tour_mode")[1]),
    )
    assert not in_loop
    part.finish()
    assert part._upto is None
    assert part.log.choices().sort(["model", "key"]).equals(whole.log.choices().sort(["model", "key"]))


def test_run_until_inside_a_loop_says_so_and_holds_the_stop(tmp_path):
    cg = choicegraph.open(copy_loop(tmp_path / "loop"), options={"households": 20})
    cg.run_until("assign")
    assert cg._upto == (3, True)
    with pytest.raises(SpecError, match="stopped inside a loop before assign"):
        cg.run_until("tour_mode")


def test_a_step_context_knows_the_loop_that_runs_it(tmp_path):
    from choicegraph.core.steps.loop import LoopState
    from choicegraph.core.steps.step_context import StepContext

    cg = choicegraph.open(copy_loop(tmp_path / "loop"), options={"households": 20})
    pkg = cg.declarations.packages["travel"]
    ctx = StepContext(cg, pkg, pkg.steps[1], "micro")
    assert ctx.loop is None
    cg._loop = LoopState(cg.plan.loops[0])
    assert ctx.loop == "demand_supply"


def test_the_saved_plan_names_steps_by_label_and_loops_by_name(tmp_path):
    cg = choicegraph.open(copy_loop(tmp_path / "loop"), options={"households": 20})
    saved = runplan.saved(cg.declarations, cg.plan)
    assert saved["steps"] == ["travel.make_tours", "travel.tour_mode", "travel.od_matrices.demand", "travel.assign"]
    assert len(saved["stages"]) == 4
    (loop,) = saved["loops"].values()
    assert saved["loops"] == {"demand_supply": loop}
    assert (loop["first"], loop["last"], loop["max_iterations"]) == ("travel.tour_mode", "travel.assign", 12)


def _loop(first, last, n=5):
    return {"first": first, "last": last, "max_iterations": n, "demand_change": 0.01, "keep_versions": 2}


def test_compare_says_which_step_differs_and_ignores_what_comes_after_the_stop():
    was = {"steps": ["p.a", "p.b", "p.c"], "loops": {"l": _loop("p.b", "p.c")}}
    same = {"steps": ["p.a", "p.b", "p.c"], "loops": {"l": _loop("p.b", "p.c")}}
    assert runplan.compare(was, same, 3) is None
    moved = {"steps": ["p.a", "p.x", "p.c"], "loops": {}}
    assert runplan.compare(was, moved, 2) == "step 2 was p.b and is p.x"
    assert runplan.compare(was, moved, 1) is None  # after the stop, steps may change
    assert (
        runplan.compare(was, {"steps": ["p.a"], "loops": {}}, 2)
        == "the run now has 1 steps before it, not 2 (p.b is gone)"
    )
    assert runplan.compare(was, {**same, "loops": {"l": _loop("p.b", "p.b")}}, 3) == "loop l changed"
    assert runplan.compare(was, {**same, "loops": {"l": _loop("p.b", "p.c", 9)}}, 3) == "loop l changed"


def test_the_first_change_is_where_the_saved_and_live_plans_part():
    was = {"steps": ["p.a", "p.b", "p.c"], "loops": {"l": _loop("p.b", "p.c")}}
    assert runplan.first_change(was, was) is None
    assert runplan.first_change(was, {"steps": ["p.a", "p.x", "p.c"], "loops": {}}) == 1
    assert runplan.first_change(was, {**was, "loops": {"l": _loop("p.b", "p.c", 9)}}) == 1  # a loop's settings
    assert runplan.first_change(was, {**was, "steps": ["p.a", "p.b", "p.c", "p.d"]}) is None  # a step added after


def test_a_loop_put_over_steps_that_ran_is_a_change():
    was = {"steps": ["p.a", "p.b", "p.c"], "loops": {}}
    looped = {**was, "loops": {"l": _loop("p.b", "p.c")}}
    assert runplan.compare(was, looped, 1) is None  # all of it is still to run
    assert runplan.compare(was, looped, 2) == "loop l now goes over steps that already ran"
    wider = {**was, "loops": {"l": _loop("p.a", "p.c")}}
    assert runplan.compare(looped, wider, 1) == "loop l now goes over steps that already ran"


def test_the_first_change_is_the_first_of_all_there_are():
    steps = ["p.a", "p.b", "p.c", "p.d"]
    was = {"steps": steps, "loops": {"late": _loop("p.c", "p.d")}}
    both = {"early": _loop("p.a", "p.b"), "late": _loop("p.c", "p.d", 9)}
    assert runplan.first_change(was, {"steps": steps, "loops": both}) == 0  # a new loop, before one that changed
    settings = {"steps": [*steps[:3], "p.x"], "loops": {"early": _loop("p.a", "p.b", 9)}}
    assert runplan.first_change({"steps": steps, "loops": {"early": _loop("p.a", "p.b")}}, settings) == 0


def test_two_steps_of_a_package_may_not_share_a_label(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    step = "  - python: steps.a\n    reads: []\n    writes: []\n"
    (pkg / "package.yaml").write_text("package: p\nsteps:\n" + step * 2)
    with pytest.raises(SpecError, match="steps 1 and 2 are both called 'a'"):
        load_package(pkg)


def test_touched_defaults_to_a_step_of_the_run():
    assert Touched("s:p:0", "p").in_plan
