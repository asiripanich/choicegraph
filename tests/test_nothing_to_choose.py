"""A chooser whose every alternative has a utility of minus infinity (log of a size of 0, or a shadow price that closes
the zone) stops the run and names what did it, and so does a utility of plus infinity. Before, both were given the
first alternative."""

import numpy as np
import polars as pl
import pytest

from choicegraph.core.choices.choice import choosing
from choicegraph.core.choices.entity_choice import _choices, parse_entity_choice, prices
from choicegraph.core.choices.entity_shadow_prices import Solve
from choicegraph.data import DataContext
from choicegraph.engine import SAMPLE_KEY, compile_model
from choicegraph.no_alternative import BlankUtilities, InfiniteUtilities, NoAlternative
from choicegraph.random_draws import RandomStreams
from choicegraph.shadow_prices import ShadowPrices
from choicegraph.spec import parse_spec
from choicegraph.spec_expressions import Ref
from toy_data import build_context
from toy_models import PLACE_OD, mode_model, place_sampler, place_spec

pytestmark = [
    pytest.mark.filterwarnings("ignore:divide by zero"),
    pytest.mark.filterwarnings("ignore:invalid value"),
]
N = 400
SIZE = "log(where(chooser.kind == 'odd', dest.empty, dest.jobs))"  # an odd tour finds a size of 0 in every zone
DIST = "p.b_dist * od.dist"
COEFS = {"b_dist": -0.3}


@pytest.fixture(scope="module")
def ctx():
    """The toy tours, one in four of them odd."""
    ctx = build_context(n_tours=N)
    ctx = ctx.with_table("zones", ctx.table("zones").with_columns(empty=pl.lit(0.0)))
    kinds = pl.Series(["work" if i % 4 else "odd" for i in range(N)])
    return ctx.with_table("tours", ctx.table("tours").with_columns(kind=kinds))


def named(utilities, **more):
    attributes = {"a": {"is_a": 1}, "b": {"is_b": 1}}
    raw = {"model": "m", "unit": "tours", "alternatives": ["a", "b"], "attributes": attributes, "utilities": utilities}
    return compile_model(parse_spec({**raw, **more}), {"k": 1.0})


def table(**columns):
    n = len(next(iter(columns.values())))
    frame = pl.DataFrame({"tour_id": np.arange(1, n + 1), **columns})
    return DataContext({"tours": frame}, {"tours": "tour_id"}, {})


def test_one_alternative_at_minus_infinity_is_closed_and_the_other_is_chosen():
    bound = named(["is_a * log(chooser.x)"]).bind(table(x=[0.0, 1.0]))
    assert bound.probabilities()[0].tolist() == [0.0, 1.0]


def test_every_alternative_at_minus_infinity_stops_and_names_the_term():
    data = table(x=[0.0, 1.0, 0.0])
    with pytest.raises(NoAlternative, match=r"m: 2 choosers have no available alternative, e\.g\. ids \[1, 3\]") as e:
        named(["is_b * p.k", "-p.k * -log(chooser.x)"]).bind(data)
    assert "log(chooser.x) above minus infinity (a) leaves 1 of 2" in str(e.value)
    # an availability clause takes one alternative and the term the other: both are named
    with pytest.raises(NoAlternative) as e:
        named(["is_b * log(chooser.x)"], availability={"a": "chooser.x > 0"}).bind(data)
    assert "chooser.x > 0 (a) leaves 1 of 2" in str(e.value)
    assert "log(chooser.x) above minus infinity (b) leaves 1 of 2" in str(e.value)


@pytest.mark.parametrize("terms", [["is_a * 1 / chooser.x"], ["is_b * -p.k * log(chooser.x)"]])
def test_plus_infinity_stops_and_names_the_term(terms):
    with pytest.raises(InfiniteUtilities, match=r"m: 1 choosers have infinite utilities, e\.g\. ids \[2\]") as e:
        named(terms).bind(table(x=[1.0, 0.0]))
    assert "is plus infinity for 1" in str(e.value)


def test_the_term_is_named_whole_when_a_quoted_value_holds_the_mark_of_an_alternative():
    """explain ends a term in " @ <alternative>"."""
    m = compile_model(
        parse_spec(
            {"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": ["p.g['x @ y'] / chooser.x"]}
        ),
        pl.DataFrame({"name": ["g"], "index": ["x @ y"], "value": [1.0]}),
    )
    with pytest.raises(InfiniteUtilities) as e:
        m.bind(table(x=[0.0]))
    assert "g[x @ y] * 1.0 / chooser.x (a) is plus infinity for 1" in str(e.value)
    assert m.bind(table(x=[2.0])).explain(1)["term"][0] == "g[x @ y] * 1.0 / chooser.x @ a"


def sampled(method):
    raw = {"model": "place_sample", "unit": "tours", "od": PLACE_OD, "alternatives_from": "zones"}
    sampler = compile_model(parse_spec({**raw, "alternatives": ["zone"], "utilities": [SIZE, DIST]}), COEFS)
    return compile_model(place_spec([SIZE, DIST], sample=4, method=method), COEFS, {SAMPLE_KEY: sampler})


@pytest.mark.parametrize(
    ("method", "cells"),  # cells: 0 is the compiled kernels, 10**9 NumPy
    [
        (None, 0),
        pytest.param("replacement", 0, marks=pytest.mark.slow),  # compiles the kernel that draws the sample
        pytest.param("poisson", 0, marks=pytest.mark.slow),
        *[(method, 10**9) for method in (None, "replacement", "poisson")],
    ],
)
def test_a_size_of_zero_everywhere_stops_a_zone_model_and_its_sample(ctx, monkeypatch, method, cells):
    monkeypatch.setattr("choicegraph.engine.UTILITY_KERNEL_MIN_CELLS", cells)
    model = compile_model(place_spec([SIZE, DIST]), COEFS) if method is None else sampled(method)
    draws = RandomStreams(1).step("s")
    with pytest.raises(NoAlternative, match="choosers have no available alternative") as e:
        model.bind(ctx, draws=draws, terms=False)
    assert "above minus infinity leaves 0 of 8" in str(e.value)
    # a bind that goes on past them (skip_failed_households, allow_zero_probs) gives them no zone and the rest theirs
    bound = model.bind(ctx, draws=draws, terms=False, skip_stranded=True)
    odd = ctx.table("tours")["kind"].to_numpy() == "odd"
    assert bound.stranded_error is not None and np.array_equal(np.sort(bound.stranded_error.ids), bound.ids[odd])
    assert np.allclose(bound.probabilities().sum(axis=1), np.where(odd, 0.0, 1.0))


def sampled_with_logsum(utilities, **more):
    raw = {"model": "place", "unit": "tours", "od": PLACE_OD, "alternatives_from": "zones", "alternatives": ["zone"]}
    raw |= {"sample": {"size": 4, "spec": "place_sample.yaml"}, "logsums": {"mode": "mode.yaml"}}
    spec = parse_spec({**raw, "utilities": utilities, **more})
    return compile_model(spec, COEFS, {"mode": mode_model(), SAMPLE_KEY: place_sampler()})


@pytest.mark.parametrize("cells", [4_000_000, 100])  # in a block of the diagnosis: every chooser, or 25 of them
def test_a_sampled_model_that_reads_a_logsum_says_who_has_nothing_to_choose(ctx, monkeypatch, cells):
    monkeypatch.setattr("choicegraph.no_alternative.DIAGNOSE_CELLS", cells)
    draws = RandomStreams(1).step("s")
    whole = sampled_with_logsum([DIST, "logsum.mode"]).bind(ctx, draws=draws)
    far = ~((whole.resolve(Ref("od", "dist"), True) < 5) & (whole.picks > 0)).any(axis=1)
    assert 0 < far.sum() < N
    model = sampled_with_logsum([DIST, "logsum.mode"], availability={"zone": "od.dist < 5"})
    with pytest.raises(NoAlternative, match=f"place: {far.sum()} choosers have no available alternative") as e:
        model.bind(ctx, draws=draws)
    assert "od.dist < 5 leaves 0" in str(e.value) and np.array_equal(e.value.ids, whole.ids[far])
    kept = model.bind(ctx, draws=draws, skip_stranded=True)
    assert kept.stranded_error is not None and np.array_equal(kept.stranded_error.ids, whole.ids[far])
    # a blank term beside the logsum is named for the choosers of every block
    x = np.where(np.arange(N) % 9 == 5, np.nan, 1.0)
    blank = ctx.with_table("tours", ctx.table("tours").with_columns(x=pl.Series(x)))
    with pytest.raises(BlankUtilities, match=r"b_dist \* chooser.x reads tours.x, empty for 44") as e:
        sampled_with_logsum(["logsum.mode", "p.b_dist * chooser.x"]).bind(blank, draws=draws)
    assert np.array_equal(e.value.ids, whole.ids[np.isnan(x)])


@pytest.mark.parametrize("sample", [False, True])
def test_shadow_prices_that_close_every_zone_in_reach_stop_and_say_so(ctx, sample):
    zones = ctx.table("zones")[ctx.id_column("zones")].to_numpy()
    raw = {"model": "place", "unit": "tours", "od": PLACE_OD, "alternatives_from": "zones", "alternatives": ["zone"]}
    raw |= {"utilities": [DIST], "shadow_pricing": {"supply": "dest.jobs"}}
    raw |= {"sample": {"size": 2, "spec": "place_sample.yaml"}} if sample else {"availability": {"zone": "od.dist < 4"}}
    subs = {}
    if sample:
        own = {k: raw[k] for k in ("unit", "od", "alternatives_from", "alternatives", "utilities")}
        subs = {SAMPLE_KEY: compile_model(parse_spec({"model": "place_sample", **own}), COEFS)}
    closed = np.where(np.arange(len(zones)) < len(zones) // 2, -np.inf, 0.0)[None, :]
    prices = ShadowPrices(zones, ("*",), closed, expected=True)
    model, draws = compile_model(parse_spec(raw), COEFS, subs), RandomStreams(1).step("s")
    with pytest.raises(NoAlternative, match="the shadow price .minus infinity where there is no supply. leaves"):
        model.bind(ctx, shadow=prices, draws=draws)
    kept = model.bind(ctx, shadow=prices, draws=draws, skip_stranded=True)
    none = np.isneginf(kept.utilities()).all(axis=1)
    assert kept.stranded_error is not None and np.array_equal(kept.stranded_error.ids, kept.ids[none])


def test_households_whose_dwellings_have_no_room_stop_the_run():
    raw = {"model": "home", "chooser": "households", "alternatives": "dwellings", "utility": ["p.b * price"]}
    raw |= {"available": "tier == chooser.tier", "coefficients": "home.csv"}
    model = parse_entity_choice({**raw, "shadow_pricing": {"supply": "free", "balance": "match"}})
    homes = pl.DataFrame({"household_id": np.arange(1, 11), "tier": [1] * 6 + [2] * 4, "weight": 1.0})
    dwellings = pl.DataFrame(
        {"dwelling_id": [11, 12, 21], "tier": [1, 1, 2], "price": [1.0, 2.0, 1.0], "free": [5, 5, 0]}
    )
    keys = {"households": "household_id", "dwellings": "dwelling_id"}
    data = DataContext({"households": homes, "dwellings": dwellings}, keys, zones="dwellings")
    bound = compile_model(model.spec, {"b": -1.0}).bind(data, homes)
    with pytest.warns(UserWarning, match="home: the expected demand is still more than 0.5% off .* max_iterations: in"):
        found = prices(model, bound, dwellings, Solve())
    with choosing("eet"), pytest.raises(NoAlternative, match=r"home: 4 choosers .* ids \[7, 8, 9, 10\]"):
        _choices(model, bound, RandomStreams(1), "micro", found)
