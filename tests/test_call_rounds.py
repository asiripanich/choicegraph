"""A call on a model that chooses in rounds (a sequence: with a timetable) replays the step's rounds on scratch state."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from test_core_sequence import make  # the scheduling project: work tours, then the other tours, in rounds


@pytest.fixture()
def done(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    return cg


def logged(cg, model):
    return cg.log.choices(model, 2025).select("key", "option", "prob").sort("key")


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
    assert np.allclose(got["prob"], got["prob_call"], rtol=0, atol=1e-12)
    later = got.filter(pl.col("key").is_in([11, 12, 31]))  # the second and third tours: rounds after the first
    assert later.height and np.allclose(later["prob"], later["prob_call"], rtol=0, atol=1e-12)


def test_a_call_before_the_step_equals_a_call_after_the_run(tmp_path, done):
    cg = choicegraph.open(make(tmp_path / "again"))
    cg.run_until("other_schedule")  # work_schedule has run, the other tours have not
    before = cg.model("other_schedule").probabilities().sort("key", "alternative")
    after = done.model("other_schedule").probabilities().sort("key", "alternative")
    assert before.equals(after)


def test_a_call_leaves_no_trace(done):
    p = done
    windows = {k: v.windows.copy() for k, v in p._timetables.items()}
    chains = {k: dict(v) for k, v in p._chains.items()}
    frames = {n: df for n, df in p.world._rows.items()}
    rows = p.log.choices("work_schedule", 2025).height
    m = done.model("other_schedule")
    first = m.probabilities()
    m.shares()
    assert m.probabilities().equals(first)
    assert {k: v.windows.tolist() for k, v in p._timetables.items()} == {k: v.tolist() for k, v in windows.items()}
    assert {k: dict(v) for k, v in p._chains.items()} == chains
    assert all(p.world._rows[n] is df for n, df in frames.items())
    assert p.log.choices("work_schedule", 2025).height == rows


def test_the_runs_history_stands_when_the_coefficients_change(done):
    # person 1's work tours 10 and 11 are logged; a call with other coefficients still sees tour 10's hours
    # filled when it scores tour 11, so tour 11 has no chance of an hour in the middle of tour 10
    t = pl.concat([done.log.choices("work_schedule", 2025)]).filter(pl.col("key") == 10)
    m = done.model("work_schedule").with_coefficients({"b_dur": -0.4})
    alts = done.compiled(next(s for _, s, mm in done.models() if mm.name == "work_schedule"))[0].alternatives_table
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


def test_under_error_terms_a_call_still_matches_the_run_and_a_call_before_it(tmp_path):
    root = make(tmp_path / "eet")
    (root / "project.yaml").write_text((root / "project.yaml").read_text() + "method: eet\n")
    cg = choicegraph.open(root)
    cg.run_until("other_schedule")
    before = cg.model("other_schedule").probabilities().sort("key", "alternative")
    cg.finish()
    got = chosen_probability(cg, "other_schedule")
    assert got.height == 3 and np.allclose(got["prob"], got["prob_call"], rtol=0, atol=1e-12)
    assert cg.model("other_schedule").probabilities().sort("key", "alternative").equals(before)


@pytest.mark.parametrize("model", ["work", "joint", "atwork"])
def test_joint_tours_and_subtours_replay_too(tmp_path, model):
    from test_core_sequence import make_group

    cg = choicegraph.open(make_group(tmp_path))
    cg.simulate()
    got = chosen_probability(cg, model)
    assert got.height == 1 and np.allclose(got["prob"], got["prob_call"], rtol=0, atol=1e-12)
    # the joint tour reads its participants' windows, which the work tour of person 1 has filled
    again = choicegraph.open(make_group(tmp_path / "again"))
    again.run_until(model)
    assert (
        again.model(model)
        .probabilities()
        .sort("key", "alternative")
        .equals(cg.model(model).probabilities().sort("key", "alternative"))
    )
