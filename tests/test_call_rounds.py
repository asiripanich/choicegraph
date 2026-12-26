"""A call on a model that chooses in rounds (a sequence: with a timetable) replays the step's rounds on scratch state."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.errors import DataError
from choicegraph.testing import LOG_DIGITS
from sequence_project import make, make_group  # the scheduling project: work tours, then the other tours, in rounds


@pytest.fixture()
def done(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    return cg


def logged(cg, model):
    return cg.log.choices(model).select("key", "option", "prob").sort("key")


def chosen_probability(cg, model, call=None):
    """The call's probability of each logged choice."""
    m = call or cg.model(model)
    probs = m.probabilities()
    alts = m.alternatives
    ranked = probs.with_columns(option=pl.col("alternative").replace_strict({a: i for i, a in enumerate(alts)}))
    return logged(cg, model).join(ranked, on=["key", "option"], suffix="_call").sort("key")


@pytest.mark.parametrize("model", ["work_schedule", "other_schedule"])
def test_the_probability_of_each_logged_choice_is_the_one_the_run_logged(done, model):
    got = chosen_probability(done, model)
    assert got.height == logged(done, model).height > 0
    assert np.allclose(got["prob"], got["prob_call"], rtol=0, atol=LOG_DIGITS)
    later = got.filter(pl.col("key").is_in([11, 12, 31]))  # the second and third tours: rounds after the first
    assert later.height and np.allclose(later["prob"], later["prob_call"], rtol=0, atol=LOG_DIGITS)


def test_a_call_before_the_step_has_run_is_refused_with_what_to_do(tmp_path):
    cg = choicegraph.open(make(tmp_path / "again"))
    cg.run_until("other_schedule")  # work_schedule has run, the other tours have not
    with pytest.raises(DataError, match="Run it past the step, or open a finished run"):
        cg.model("other_schedule").probabilities()
    cg.finish()
    assert cg.model("other_schedule").probabilities().height > 0


RENUMBER = """
import polars as pl

def renumber(step):
    tours = step.table("tours")
    step.world.update("tours", tours.select("tour_id", tour_num=pl.lit(1)))
"""


def test_a_call_after_a_step_that_numbered_the_tours_again_is_refused(tmp_path):
    root = make(tmp_path)
    package = root / "packages" / "travel"
    listed = (package / "package.yaml").read_text()
    step = "  - python: steps.renumber\n    reads: [tours]\n    writes: [tours.tour_num]\n"
    (package / "package.yaml").write_text(listed + step)
    (package / "steps.py").write_text(RENUMBER)
    cg = choicegraph.open(root)
    cg.run_until("renumber")
    before = cg.model("work_schedule").probabilities()
    assert before.height
    cg.finish()
    told = "chose in rounds by tours.tour_num, which travel.renumber has changed since"
    with pytest.raises(DataError, match=told):
        cg.model("work_schedule").probabilities()
    saved = choicegraph.load(cg.save(tmp_path / "out"))
    with pytest.raises(DataError, match=told):
        saved.model("work_schedule").probabilities()


def test_a_call_leaves_no_trace(done):
    p = done
    windows = {k: v.windows.copy() for k, v in p._held.timetables.items()}
    chains = {k: v.copy() for k, v in p._held.chains.items()}
    frames = dict(p.world._rows)
    rows = p.log.choices("work_schedule").height
    m = done.model("other_schedule")
    first = m.probabilities()
    m.shares()
    assert m.probabilities().equals(first)
    assert {k: v.windows.tolist() for k, v in p._held.timetables.items()} == {k: v.tolist() for k, v in windows.items()}
    assert {k: v.copy() for k, v in p._held.chains.items()} == chains
    assert all(p.world._rows[n] is df for n, df in frames.items())
    assert p.log.choices("work_schedule").height == rows


def test_the_runs_history_stands_when_the_coefficients_change(done):
    # person 1's work tours 10 and 11 are logged; a call with other coefficients still sees tour 10's hours
    # filled when it computes utilities for tour 11, so tour 11 has no chance of an hour in the middle of tour 10
    t = pl.concat([done.log.choices("work_schedule")]).filter(pl.col("key") == 10)
    m = done.model("work_schedule").with_coefficients({"b_dur": -0.4})
    alts = done._compiled(next(s for _, s, mm in done.models() if mm.name == "work_schedule"))[0].alternatives_table
    first = alts.with_row_index("i").filter(pl.col("i") == int(t["option"][0])).row(0, named=True)
    probs = m.probabilities().filter(pl.col("key") == 11).with_columns(i=pl.col("alternative").cast(pl.Int64))
    inside = alts.with_row_index("i").filter((pl.col("start") > first["start"]) & (pl.col("end") < first["end"]))["i"]
    assert not set(probs["i"].to_list()) & set(inside.to_list())
    assert m.shares().height and not m.probabilities().equals(done.model("work_schedule").probabilities())


def test_chunks_give_the_same_results_as_one_piece(tmp_path, done):
    cg = choicegraph.open(make(tmp_path / "chunked"))
    cg.decl.chunk_mb = 0.0005
    cg.simulate()
    a = cg.model("other_schedule").probabilities().sort("key", "alternative")
    b = done.model("other_schedule").probabilities().sort("key", "alternative")
    assert a.equals(b)


def test_shares_logsums_and_terms_work_on_rounds(done):
    m = done.model("work_schedule")
    assert m.shares(by="kind").height and m.logsums().height == 4
    t = m.terms([11])
    assert t["key"].unique().to_list() == [11] and t.height


def test_under_error_terms_a_call_still_matches_the_run(tmp_path):
    root = make(tmp_path / "eet")
    (root / "project.yaml").write_text((root / "project.yaml").read_text() + "method: eet\n")
    cg = choicegraph.open(root)
    cg.simulate()
    got = chosen_probability(cg, "other_schedule")
    assert got.height == 3 and np.allclose(got["prob"], got["prob_call"], rtol=0, atol=LOG_DIGITS)


@pytest.mark.parametrize("model", ["work", "joint", "atwork"])
def test_joint_tours_and_subtours_replay_too(tmp_path, model):  # the joint tour reads its participants windows
    cg = choicegraph.open(make_group(tmp_path))
    cg.simulate()
    got = chosen_probability(cg, model)
    assert got.height == 1 and np.allclose(got["prob"], got["prob_call"], rtol=0, atol=LOG_DIGITS)


def test_a_call_on_a_run_stopped_after_the_step_replays_its_rounds(tmp_path):
    cg = choicegraph.open(make(tmp_path / "stopped"))
    cg.run_until("other_schedule")  # work_schedule has run and logged its choices; the run goes on later
    got = chosen_probability(cg, "work_schedule")
    assert got.height == logged(cg, "work_schedule").height > 0
    assert np.allclose(got["prob"], got["prob_call"], rtol=0, atol=LOG_DIGITS)


def test_a_chain_of_subtours_starts_empty_in_a_call(tmp_path):  # the first round reads no choice of a later one
    root = make_group(tmp_path, kinds=("work", "atwork"))
    data = root / "data.py"
    data.write_text(
        data.read_text()
        .replace(
            '[10, 50, 60], "kind": ["work", "joint", "atwork"]', '[10, 60, 61], "kind": ["work", "atwork", "atwork"]'
        )
        .replace('"tour_num": [1, 1, 1]', '"tour_num": [1, 1, 2]')
        .replace('world.link("tours.tour_household", [50], [1])', "")
        .replace('world.link("tours.participants", [50, 50], [1, 2])', "")
        .replace("[60], [10]", "[60, 61], [10, 10]")
    )
    spec = root / "packages" / "travel" / "models" / "atwork.yaml"
    spec.write_text(
        spec.read_text()
        .replace("inside: [start, end],", "inside: [start, end], carry: [start, end],")
        .replace("  - p.b_free", "  - -p.b_dur * (alt.start < chooser.end_previous)\n  - p.b_free")
    )
    cg = choicegraph.open(root)
    cg.simulate()
    got = chosen_probability(cg, "atwork")
    assert got["key"].to_list() == [60, 61] and got["prob"].max() < 1 - 1e-6
    assert np.allclose(got["prob"], got["prob_call"], rtol=0, atol=LOG_DIGITS)
