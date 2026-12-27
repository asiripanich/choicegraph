"""Blank (NaN) utilities stop a run, naming the model and the term, instead of becoming probability 0
and picking the first alternative."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
import joint_project
from choicegraph import DataError
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.no_alternative import BlankUtilities, NoAlternative
from choicegraph.spec import parse_spec
from kerneldata import bind_tours, run_plain, table_context, table_model
from toy_models import PLACE_OD, place_spec


@pytest.fixture(scope="module")
def ctx():
    return table_context()


def tours(x, bad=None):
    """tours with a column x that may be blank, and a household each."""
    n = len(x)
    ids = np.arange(1, n + 1)
    flag = pl.Series([None if v is None else v > 1 for v in x], dtype=pl.Boolean)  # true, false or null
    table = pl.DataFrame(
        {"tour_id": ids, "x": pl.Series(x, dtype=pl.Float64), "ok": np.ones(n, dtype=bool), "flag": flag}
    )
    return DataContext({"tours": table}, {"tours": "tour_id"}, {})


def named(utilities, availability=None):
    raw = {"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": utilities}
    if availability:
        raw["availability"] = availability
    return compile_model(parse_spec(raw), {"k": 1.0})


def test_a_term_that_reads_a_blank_column_stops_the_bind_and_names_it():
    data = tours([1.0, None, 2.0, None, None])
    with pytest.raises(
        BlankUtilities, match=r"m: 3 choosers have blank utilities \(NaN\), e\.g\. ids \[2, 4, 5\]"
    ) as e:
        named(["p.k * chooser.x"]).bind(data)
    assert isinstance(e.value, NoAlternative) and isinstance(e.value, DataError)
    assert "k * chooser.x (a) reads tours.x, empty for 3" in str(e.value)
    assert e.value.rows["id"].to_list() == [2, 4, 5]


def test_a_true_false_or_null_column_is_named_too():
    data = tours([1.0, None, 2.0])
    with pytest.raises(BlankUtilities) as e:
        named(["p.k * chooser.flag"]).bind(data)
    assert "k * chooser.flag (a) reads tours.flag, empty for 1" in str(e.value)


@pytest.mark.parametrize("term", ["chooser.flag * chooser.tour_id", "-chooser.flag", "min(chooser.flag, 1)"])
def test_a_blank_flag_in_arithmetic_is_named_too(term):
    with pytest.raises(BlankUtilities) as e:
        named([f"p.k * ({term})"]).bind(tours([1.0, None, 2.0]))
    assert e.value.ids.tolist() == [2] and "reads tours.flag, empty for 1" in str(e.value)


def test_a_comparison_with_a_blank_is_false_and_goes_on():
    """docs/models/spec.md, Blank utilities."""
    data = tours([1.0, None, 2.0])
    for term, expected in {
        "chooser.x < 2": [1, 0, 0],
        "chooser.x >= 2": [0, 0, 1],
        "chooser.x != 2": [1, 1, 0],
        "chooser.flag == True": [0, 0, 1],
        "where(chooser.x < 2, 5, 3)": [5, 3, 3],
        "isnull(chooser.x)": [0, 1, 0],
    }.items():
        assert named([f"p.k * ({term})"]).bind(data).utilities()[:, 0].tolist() == expected, term


def test_blank_in_an_unavailable_alternative_is_not_blank():
    data = tours([1.0, None, 2.0])
    # b reads x, which is blank for tour 2, but b is not available there
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a", "b"],
            "attributes": {"a": {"is_a": 1}, "b": {"is_b": 1}},
            "utilities": ["is_b * p.k * chooser.x"],
            "availability": {"a": "chooser.ok", "b": "not isnull(chooser.x) and chooser.x >= 0"},
        }
    )
    bound = compile_model(spec, {"k": 1.0}).bind(data)
    assert bound.avail[:, 1].tolist() == [True, False, True] and not np.isnan(bound.utilities()).any()


@pytest.mark.filterwarnings("ignore:invalid value")
def test_a_term_that_is_nan_with_no_empty_column_is_named_too():
    data = tours([1.0, 9.0])
    with pytest.raises(BlankUtilities) as e:
        named(["p.k * 2", "p.k * log(chooser.x - 5)"]).bind(data)  # the log of -4: no column is empty
    assert "k * log(chooser.x - 5) (a) is NaN for 1, though no column it reads is empty" in str(e.value)
    assert e.value.ids.tolist() == [1]


def test_a_compiled_kernel_stops_on_blank_utilities_too(ctx, plain_utilities):
    model = table_model(["p.b * chooser.via", "p.c * dest.jobs"])  # via is empty for about a third of the tours
    blank = int(ctx.table("tours")["via"].is_null().sum() + ctx.table("tours")["via"].is_nan().sum())
    assert blank
    for terms in (True, False):  # NumPy, then the kernel
        with pytest.raises(BlankUtilities) as e:
            bind_tours(model, ctx, terms)
        assert f"m: {blank} choosers have blank utilities (NaN)" in str(e.value)
        assert "b * chooser.via" in str(e.value)


def test_a_blank_in_an_unavailable_zone_is_not_blank_for_the_kernel(ctx, plain_utilities):
    model = table_model(["p.b * log(dest.jobs - 1000)"], availability="dest.jobs > 1000")
    with np.errstate(invalid="ignore"):
        for terms in (True, False):
            bound = bind_tours(model, ctx, terms)
            assert not np.isnan(bound.utilities()).any()


def test_joint_members_with_a_blank_term_stop_the_run():
    from choicegraph.extensions.activitysim.joint import compile_joint

    members = joint_project.MEMBERS.with_columns(
        pl.when(pl.col("person_id") == 3).then(None).otherwise(pl.col("x")).alias("x")
    )
    with pytest.raises(BlankUtilities, match="mem: 1 choosers have blank utilities"):
        compile_joint(joint_project.joint(), joint_project.member_model()).bind(joint_project.ctx(members), members)


def test_skip_failed_households_skips_the_households_of_blank_choosers(tmp_path):
    from no_alt_project import make

    cg = choicegraph.open(make(tmp_path / "a", "skip_failed_households: 2\n", blank=True))
    cg.simulate()
    assert cg._skip.skipped == 2 and sorted(cg.view("tours")["tour_id"].to_list()) == [1, 2, 4, 5, 6, 8, 9, 10]
    out = pl.read_parquet(cg.run_dir / "outputs" / "skipped_households.parquet").sort("household")
    assert out["household"].to_list() == [3, 7] and "reads tours.x" in out["diagnosis"][0]
    with pytest.raises(BlankUtilities, match=r"over skip_failed_households: 1 \(1\)"):
        choicegraph.open(make(tmp_path / "b", "skip_failed_households: 1\n", blank=True)).simulate()


def test_a_run_stops_by_default_and_writes_every_blank_row(tmp_path):
    from no_alt_project import make

    with pytest.raises(BlankUtilities) as e:
        choicegraph.open(make(tmp_path / "p", blank=True)).simulate()
    text = str(e.value)
    assert "choose: 2 choosers have blank utilities (NaN), e.g. ids [3, 7] (households 3, 7)" in text
    path = Path(text.split("every row and clause: ")[1].strip())
    assert path.parent.name == "blank_utilities" and pl.read_parquet(path)["tours"].to_list() == [3, 7]


@pytest.mark.parametrize("rule", [None, "chooser.x > -2"])
@pytest.mark.parametrize("fused", [False, True])
def test_a_sample_model_with_blank_utilities_stops_the_sample(fused, rule, monkeypatch):
    """The model that draws a sample names the term whether NumPy or the compiled sample kernel computes it; a sample to
    fit coefficients to leaves those choosers out and draws for the others."""
    from choicegraph import engine
    from choicegraph.engine import SAMPLE_KEY
    from choicegraph.rng import RandomStreams
    from toy_data import build_context

    base = build_context(n_tours=200)
    x = np.linspace(-1, 1, 200)
    x[::25] = np.nan  # 8 tours
    data = DataContext(
        {**base.tables, "tours": base.table("tours").with_columns(x=pl.Series(x))},
        base.ids,
        base.relations,
        base.skims,
        base.zones,
    )
    sampler = compile_model(
        parse_spec(
            {
                "model": "place_sample",
                "unit": "tours",
                "od": PLACE_OD,
                "alternatives_from": "zones",
                "alternatives": ["zone"],
                "utilities": ["log(dest.jobs)", "p.b_dist * chooser.x"],
            }
            | ({"availability": {"zone": rule}} if rule else {})
        ),
        {"b_dist": -0.3},
    )
    model = compile_model(place_spec(["log(dest.jobs)"], sample=4), {"b_dist": -0.3}, {SAMPLE_KEY: sampler})
    if fused:
        from choicegraph.kernels import runtime

        monkeypatch.setattr(runtime, "_load", run_plain)
        monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)
    what = "an availability that a blank value decides" if rule else r"blank utilities \(NaN\)"
    draws = RandomStreams(1).step("place.sample")
    with pytest.raises(DataError, match=rf"place_sample: \d+ choosers have {what}") as e:
        model.bind(data, draws=draws)
    assert f"{rule or 'b_dist * chooser.x'} reads tours.x" in str(e.value)
    assert not fused or "place_sample: 8 choosers" in str(e.value)  # all of them, not one for each group of like ones
    bound = model.bind(data, draws=draws, observed=np.zeros(200, int), skip_stranded=True)
    assert f"place_sample: 8 choosers have {what[:15]}" in str(bound.stranded_error)
    assert np.array_equal(np.flatnonzero(bound.blank), np.arange(0, 200, 25))
    assert np.array_equal(bound.picks.sum(axis=1), np.where(bound.blank, 0, 5))


@pytest.mark.parametrize("terms", [True, False])  # whether anyone's reasons are kept
def test_a_blank_logsum_stops_a_run_that_skips_failed_households(terms):
    """And not a fit, which asks to go past it."""
    from toy_data import build_context

    data = build_context(n_tours=40)
    x = pl.Series([None if i % 10 == 3 else 1.0 for i in range(40)])
    data = data.with_table("tours", data.table("tours").with_columns(x=x))
    raw = {"model": "mode", "unit": "tours", "alternatives": ["a", "b"], "utilities": ["chooser.x"]}
    raw["od"] = {**PLACE_OD, "dest": "chooser.dest_zone"}
    spec = place_spec(["log(dest.jobs)", "logsum.mode"], logsums={"mode": "mode.yaml"})
    model = compile_model(spec, {}, {"mode": compile_model(parse_spec(raw), {})})
    with pytest.raises(BlankUtilities, match="mode: 4 choosers have blank utilities"):
        model.bind(data, skip_stranded=True, terms=terms)
    if terms:
        bound = model.bind(data, skip_stranded=True, past_blanks=True)
        assert np.array_equal(np.flatnonzero(bound.blank), np.arange(3, 40, 10))
