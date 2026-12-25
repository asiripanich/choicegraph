"""The world keeps a derived column between snapshots only while a step still to run reads it."""

from dataclasses import replace

from polars.testing import assert_frame_equal

from choicegraph.core.packages.depends import StepReads
from choicegraph.core.packages.runplan import LoopDecl, PlanLoop
from choicegraph.core.world.store import World
from derived_project import project


def watch(cg, monkeypatch) -> list[set[str]]:
    """The derived columns the cache holds when each step ends (the world drops what is not wanted then)."""
    held: list[set[str]] = []
    keep = World._keep_derived

    def spy(world, wanted):
        keep(world, wanted)
        held.append({d for _, d in world._derived})

    monkeypatch.setattr(World, "_keep_derived", spy)
    return held


def test_a_column_is_kept_only_until_the_last_step_that_reads_it(tmp_path, monkeypatch):
    cg = project(tmp_path, ["adult", "senior", "young", "senior"])
    held = watch(cg, monkeypatch)
    cg.simulate()
    # two entries per step: before it runs, then after it ends (what later steps still read)
    assert held[1] == set()  # a step works out the columns it reads and no others; adult is read by no later step
    assert held[3] == {"senior"}  # step 4 reads senior again
    assert held[5] == {"senior"}  # young's only reader has run
    assert held[7] == set()  # nothing is left once the run ends
    assert cg.world._derived == {}


def test_a_step_leaves_no_snapshot_behind_with_the_columns_it_read(tmp_path, monkeypatch):
    cg = project(tmp_path, ["adult", "*"])
    snapshots = []
    keep = World._keep_derived
    monkeypatch.setattr(World, "_keep_derived", lambda world, w: (keep(world, w), snapshots.append(world._snapshot))[0])
    cg.simulate()
    assert snapshots == [None] * 4  # two entries per step
    assert cg.view("persons")["adult"].to_list() == [False, True, True, True]


def test_a_column_a_later_formula_is_worked_out_from_is_kept(tmp_path, monkeypatch):
    cg = project(tmp_path, ["elder", "senior", "elder"])  # elder = senior and adult
    held = watch(cg, monkeypatch)
    cg.simulate()
    assert held[1] == {"adult", "senior", "elder"}  # steps 2 and 3 read senior and elder; adult is kept for elder
    assert held[3] == {"adult", "senior", "elder"}  # step 3 reads elder, which is worked out from both
    assert held[5] == set()


def test_the_derived_columns_of_a_table_read_whole_are_kept_for_the_next_step_that_does(tmp_path, monkeypatch):
    cg = project(tmp_path, ["*", "*", "adult", "*"])
    keep, wanted = World._keep_derived, []
    monkeypatch.setattr(World, "_keep_derived", lambda world, w: (wanted.append({d for _, d in w}), keep(world, w))[1])
    cg.simulate()
    assert wanted[1] == {"adult", "senior", "young", "elder"}  # step 2 reads them all again
    assert wanted[3] == {"adult"}  # step 4 is not the next one
    assert wanted[7] == set() == set(cg.world._derived)


def test_a_step_that_reads_a_whole_table_keeps_its_derived_columns_while_it_runs(tmp_path, monkeypatch):
    cg = project(tmp_path, ["*", "senior"])
    wanted: list[set[str]] = []
    keep = World._keep_derived
    monkeypatch.setattr(
        World, "_keep_derived", lambda world, w: (wanted.append({d for _, d in w or ()}), keep(world, w))[1]
    )
    cg.simulate()
    assert wanted[0] == {
        "adult",
        "senior",
        "young",
        "elder",
    }  # the step runs: it may read the table again after a write
    assert wanted[1] == {"senior"}  # it has run: only what a later step names stays


def test_a_step_in_a_loop_counts_the_loops_steps_as_later_until_the_loop_ends(tmp_path):
    cg = project(tmp_path, ["adult", "senior", "young"])
    adult, senior, _ = cg.declarations.packages["p"].steps
    plan = replace(cg.plan, loops=[PlanLoop(LoopDecl("again", 2), 0, 1)])
    reads = StepReads(cg.declarations, cg.graph.touched)

    def after(step):
        return {d for _, d in reads.wanted(step, plan, after=True)}

    assert after(adult) == {"adult", "senior", "young"}  # the loop's first step may run again
    assert after(senior) == {"young"}  # the last one is dropped when it ends: the loop starts from its tables again


def test_a_dropped_column_is_worked_out_again_with_the_same_values(tmp_path):
    cg = project(tmp_path / "a", ["adult", "senior"])
    cg.simulate()
    assert cg.world._derived == {}  # the run is over and nothing later reads anything
    again = cg.world.snapshot().table("persons")
    whole = project(tmp_path / "b", ["adult", "senior"])
    whole.world.snapshot()  # a world that is told nothing keeps what it works out
    assert whole.world._wanted is None
    assert_frame_equal(again, whole.world.snapshot().table("persons"))
    assert again["senior"].to_list() == [False, False, False, True]
    assert again["elder"].to_list() == [False, False, False, True]


def test_a_world_that_is_given_no_set_keeps_every_derived_column(tmp_path):
    cg = project(tmp_path, ["adult"])
    cg.world.snapshot().table("persons")
    assert {d for _, d in cg.world._derived} == {"adult", "senior", "young", "elder"}
    cg.world._keep_derived({("persons", "young")})
    assert {d for _, d in cg.world._derived} == {"young"}
    cg.world._changed()
    cg.world.snapshot().table("persons")  # the others are worked out again, not stored
    assert {d for _, d in cg.world._derived} == {"young"}


def test_a_project_that_does_not_describe_cleanly_keeps_everything(tmp_path, monkeypatch):
    cg = project(tmp_path, ["adult", "senior"])
    cg.graph.problems.append("made up")
    held = watch(cg, monkeypatch)
    cg.simulate()
    assert cg.world._wanted is None
    assert {"adult", "senior"} <= held[-1]  # nothing was dropped
