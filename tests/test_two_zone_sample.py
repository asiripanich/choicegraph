"""sample: with two zone levels: the draws come from the large zones first, and are the ones
the sample model gives when it computes utilities for every small zone (the same model on skims copied out)."""

import numpy as np
import polars as pl
import pytest

from choicegraph import SkimStore
from choicegraph.core.choices.choice import choosing, run_prepared
from choicegraph.core.choices.chunks import chunked
from choicegraph.data import DataContext
from choicegraph.engine import SAMPLE_KEY, compile_model
from choicegraph.errors import DataError
from choicegraph.no_alternative import BlankUtilities, InfiniteUtilities, NoAlternative
from choicegraph.random_draws import RandomStreams
from choicegraph.shadow_prices import ShadowPrices
from choicegraph.skimstore import SkimStoreWriter
from choicegraph.spec import parse_spec
from choicegraph.two_zone_skims import SmallZones, TwoZoneSkims

LARGE = np.array([30, 10, 20, 50])
SMALL = np.arange(100, 124)
LARGE_OF = np.repeat([10, 50, 20, 30], [9, 1, 8, 6])  # each large zone's small zones are together
OD = {"orig": "chooser.home_zone", "period": "AM"}
SIZE = ["log(1 + dest.jobs * chooser.want_jobs + dest.homes * (1 - chooser.want_jobs))"]
DIST = ["p.b_dist * od.DIST", "p.b_low * od.DIST * chooser.low", "p.b_sq[chooser.purpose] * od.DIST ** 2"]
COEF = pl.DataFrame({"name": ["b_dist", "b_low", "b_sq", "b_sq"], "index": ["", "", "work", "shop"]}).with_columns(
    value=pl.Series([-0.12, -0.05, 0.002, 0.001])
)


def make(skims, zones=None, n=80):
    rng = np.random.default_rng(8)
    tours = pl.DataFrame(
        {
            "tour_id": np.arange(1, n + 1),
            "home_zone": rng.choice(SMALL, n),
            "dest_zone": rng.choice(SMALL, n),
            "low": rng.random(n),
            "want_jobs": rng.integers(0, 2, n),
            "purpose": rng.choice(["work", "shop"], n),
        }
    )
    if zones is None:
        zones = np.arange(24)
    table = pl.DataFrame({"zone_id": SMALL, "jobs": rng.integers(0, 40, 24), "homes": rng.integers(0, 9, 24)})
    table = table.with_columns(open=pl.Series(rng.random(24) < 0.5))[zones]
    return DataContext({"tours": tours, "zones": table}, {"tours": "tour_id", "zones": "zone_id"}, skims=skims)


@pytest.fixture(scope="module")
def skims(tmp_path_factory):
    """(two zone levels, the same skims copied out to every pair of small zones)"""
    root, dist = tmp_path_factory.mktemp("s"), np.random.default_rng(2).uniform(1, 25, (4, 4))
    at = [LARGE.tolist().index(z) for z in LARGE_OF]
    with SkimStoreWriter(root / "large", LARGE) as w:
        w.add("DIST", None, dist)
    with SkimStoreWriter(root / "copied", SMALL) as w:
        w.add("DIST", None, dist[np.ix_(at, at)])
    two = TwoZoneSkims(SkimStore(root / "large"), SmallZones(SMALL, LARGE_OF))
    return two, SkimStore(root / "copied")


def spec(name, utilities, **more):
    raw = {"model": name, "unit": "tours", "od": OD, "alternatives_from": "zones", "alternatives": ["zone"]}
    return parse_spec({**raw, "utilities": utilities, **more})


def place(size=5, cap=False, sampler=None, shadow=False, **more):
    mode = {
        "model": "mode",
        "unit": "tours",
        "od": {**OD, "dest": "chooser.dest_zone"},
        "alternatives": ["walk", "car"],
        "utilities": ["is_walk * p.b_walk * od.DIST", "is_car * p.b_car * od.DIST"],
        "attributes": {"walk": {"is_walk": 1}, "car": {"is_car": 1}},
    }
    mode = compile_model(parse_spec(mode), {"b_walk": -0.4, "b_car": -0.1})
    sampler = compile_model(sampler or spec("place_sample", [*SIZE, *DIST]), COEF)
    sample = {"size": size, "spec": "place_sample.yaml", "cap_at_available": cap}
    if shadow:
        more["shadow_pricing"] = {"segment": "chooser.purpose", "supply": "dest.jobs"}
    main = spec("place", [*SIZE, *DIST, "logsum.mode"], logsums={"mode": "mode.yaml"}, sample=sample, **more)
    return compile_model(main, COEF, {"mode": mode, SAMPLE_KEY: sampler})


def both(model, skims, **bind):
    draws = RandomStreams(4).step("place.sample")
    return tuple(model.bind(make(s), draws=draws, **bind) for s in skims)


def spread(b, values):
    """A model's values per drawn zone, at their place among all the zones."""
    out = np.zeros((b.n, 24))
    rows, cols = np.nonzero(b.picks)
    out[rows, b.drawn[rows, cols]] = values[rows, cols]
    return out


def same(two, full):
    assert two.drawn is not None and full.drawn is not None and two.J < 24
    assert np.array_equal(spread(two, two.picks), spread(full, full.picks))
    assert np.allclose(spread(two, two.pick_prob), spread(full, full.pick_prob), rtol=1e-12, atol=0)
    assert np.allclose(spread(two, two.probabilities()), spread(full, full.probabilities()), rtol=1e-11, atol=1e-15)
    assert np.allclose(two.logsums(), full.logsums(), rtol=1e-12)


def test_it_draws_what_computing_every_small_zone_draws(skims):
    two, full = both(place(), skims)
    same(two, full)
    assert two.utilities().shape == (80, 5)  # the main model never holds all 24 zones
    streams = RandomStreams(4)
    assert two.simulate(streams).equals(full.simulate(streams))


def test_availability_and_cap_at_available(skims):
    opened = spec("place_sample", [*SIZE, *DIST], availability={"zone": "dest.open and dest.jobs > 12"})
    near = spec("place_sample", [*SIZE, *DIST], availability={"zone": "od.DIST < 22"})
    for sampler in (opened, near):
        for cap in (False, True):
            two, full = both(place(size=9, cap=cap, sampler=sampler), skims)
            same(two, full)
    nowhere = spec("place_sample", SIZE, availability={"zone": "dest.jobs > 99"})
    with pytest.raises(DataError, match="80 choosers have no available alternative"):
        both(place(sampler=nowhere), skims)


@pytest.mark.parametrize(
    "utilities, rule", [([], "alt.zone_id != dest.zone_id"), (["alt.homes * (dest.jobs > 12)"], "dest.open")]
)
def test_a_choice_of_via_zone_reads_the_choosers_own_destination(skims, utilities, rule):
    """With `via: alt` the zones drawn are those between the ends of the trip, and `dest.` is a column of the chooser."""
    od = {**OD, "dest": "chooser.dest_zone", "via": "alt"}
    utilities = ["log(1 + alt.jobs)", "p.b_dist * ov.DIST", *utilities]
    more = {"od": od, "availability": {"zone": rule}}
    sampler = compile_model(spec("lot_sample", utilities, **more), COEF[:1])
    lot = spec("lot", utilities, sample={"size": 5, "spec": "lot_sample.yaml"}, **more)
    two, full = both(compile_model(lot, COEF[:1], {SAMPLE_KEY: sampler}), skims, skip_stranded=True)
    same(two, full)


@pytest.mark.filterwarnings("ignore:divide by zero")  # computing utilities for every small zone warns
def test_a_zone_worth_minus_infinity_counts_as_available(skims):
    # log of no jobs is never drawn, but the cap counts what availability: allows
    sampler = spec("place_sample", ["log(max(dest.jobs - 15, 0))", *DIST])
    two, full = both(place(size=23, cap=True, sampler=sampler), skims)
    same(two, full)
    assert (two.picks.sum(axis=1) == 23).all()


def test_choosers_without_a_zone_are_passed_over_when_the_bind_goes_on(skims):
    """As with skip_failed_households: the others draw what they would have drawn."""
    some = spec("place_sample", [*SIZE, *DIST], availability={"zone": "chooser.low > 0.1"})
    bound = both(place(sampler=some), skims, skip_stranded=True)
    none = make(skims[0]).table("tours")["low"].to_numpy() <= 0.1
    for b in bound:
        assert b.stranded_error is not None and b.stranded_error.ids.tolist() == b.ids[none].tolist() != []
        assert np.allclose(b.probabilities().sum(axis=1), ~none)
    assert np.array_equal(spread(bound[0], bound[0].picks), spread(bound[1], bound[1].picks))


@pytest.mark.parametrize("column, closed", [("low", 0), ("want_jobs", 0), ("low", 3)])
def test_a_blank_value_in_the_sample_model_stops_and_names_the_term(skims, column, closed):
    """By large zone (low) and by small zone (want_jobs); not for a chooser with no zone to go to."""
    sampler = spec("place_sample", [*SIZE, *DIST], availability={"zone": f"chooser.tour_id != {closed}"})
    model, draws = place(sampler=sampler), RandomStreams(4).step("place.sample")
    for level in skims:
        ctx = make(level)
        tours = ctx.table("tours").with_columns(pl.when(pl.col("tour_id") > 3).then(pl.col(column)).alias(column))
        ctx = ctx.with_table("tours", tours)
        with pytest.raises(BlankUtilities, match=f"{3 - (closed > 0)} choosers have blank util") as e:
            model.bind(ctx, draws=draws)
        assert f"reads tours.{column}, empty for" in str(e.value)


@pytest.mark.parametrize("term", [*DIST[1:2], SIZE[0], "chooser.low > 0", "dest.jobs >= 0 and chooser.low > 0"])
def test_a_sample_to_fit_to_leaves_out_who_has_a_blank_value(skims, term):
    """In a term or in the availability, by large zone or by small zone: the others draw what they would have drawn."""
    rule = {} if term in (*DIST, *SIZE) else {"availability": {"zone": term}}
    model = place(sampler=spec("place_sample", [*SIZE, *DIST], **rule))
    draws, observed = RandomStreams(4).step("place.sample"), np.full(80, 3)
    column = "want_jobs" if term in SIZE else "low"
    for level in skims:
        whole = make(level)
        blank = pl.col("tour_id").is_in([2, 5, 70])
        tours = whole.table("tours").with_columns(pl.when(~blank).then(pl.col(column)).alias(column))
        bind = {"draws": draws, "observed": observed}
        full = model.bind(whole, **bind)
        some = model.bind(whole.with_table("tours", tours), skip_stranded=True, **bind)
        assert isinstance(some.stranded_error, BlankUtilities) and some.stranded_error.ids.tolist() == [2, 5, 70]
        assert some.ids[some.blank].tolist() == [2, 5, 70] and not some.picks[some.blank].any()
        assert np.array_equal(spread(some, some.picks)[~some.blank], spread(full, full.picks)[~some.blank])


def test_a_sample_to_fit_coefficients_to(skims):
    """Draws with replacement whatever the spec says, and the zone each chooser chose once more."""
    chosen = np.random.default_rng(1).integers(0, 24, 80)
    two, full = both(place(cap=True), skims, observed=chosen)
    same(two, full)
    assert (two.picks.sum(axis=1) == 6).all() and (spread(two, two.picks)[np.arange(80), chosen] >= 1).all()


@pytest.mark.filterwarnings("ignore:divide by zero")
@pytest.mark.parametrize(
    ("utilities", "more", "why"),
    [
        ([*SIZE, *DIST], {"availability": {"zone": "od.DIST < 6"}}, "od.DIST < 6 leaves 0 of 24"),
        (["log(dest.jobs * (chooser.low > 0.2))", *DIST], {}, "above minus infinity leaves 0 of 24"),
    ],
)
def test_a_sample_with_nothing_to_draw_stops_or_is_skipped_as_every_small_zone_is(skims, utilities, more, why):
    model = place(sampler=spec("place_sample", utilities, **more))
    errors = []
    for one in skims:
        with pytest.raises(NoAlternative, match=why) as e:
            both(model, [one])
        errors.append(e.value)
    assert 0 < len(errors[0].ids) < 80 and set(errors[0].ids) == set(errors[1].ids)
    assert errors[0].lines() == errors[1].lines() and errors[0].model == "place_sample"
    two, full = both(model, skims, skip_stranded=True)
    same(two, full)
    for bound in (two, full):
        assert bound.stranded_error is not None and set(bound.stranded_error.ids) == set(errors[0].ids)


def test_a_blank_utility_of_the_sample_model_stops_unless_its_zone_is_closed(skims):
    def bind(one, model, tours=slice(None)):
        ctx = make(one)
        zones = ctx.table("zones").with_columns(pl.when(pl.col("zone_id") != 109).then(pl.col("jobs")))
        ctx = ctx.with_table("zones", zones)
        return model.bind(ctx, ctx.table("tours")[tours], draws=RandomStreams(4).step("place.sample"))

    for one in skims:
        with pytest.raises(BlankUtilities, match="place_sample: 80 choosers .*(\n.*)*reads dest.jobs, empty for 80"):
            bind(one, place())
        with pytest.raises(InfiniteUtilities, match=r"place_sample: \d+ choosers have infinite utilities"):
            bind(one, place(sampler=spec("place_sample", ["1 / (od.DIST * 0)"])))
    # zone 109 is alone in its large zone: the choosers it is too far from never meet the blank
    far = make(skims[0]).table("tours")
    far = np.flatnonzero(skims[1].lookup("DIST", far["home_zone"].to_numpy(), np.full(80, 109), "AM") >= 12)
    assert 0 < len(far) < 80
    near = spec("place_sample", [*SIZE, *DIST], availability={"zone": "od.DIST < 12"})
    same(*(bind(one, place(sampler=near), far) for one in skims))


def test_shadow_prices_are_drawn_with(skims):
    values = np.random.default_rng(6).normal(0, 1, (2, 24))
    values[0, 3] = values[1, 9:10] = -np.inf  # closed; zone 9 is alone in its large zone
    same(*both(place(shadow=True), skims, shadow=ShadowPrices(SMALL, ("work", "shop"), values)))


@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_a_model_step_logs_the_same_choices_and_reasons(skims, method):
    model = place()
    run = lambda s: run_prepared(
        model, lambda tours: (tours, make(s)), make(s).table("tours"), streams=RandomStreams(4), entity="zones"
    )
    with choosing(method):
        two, full = (run(s) for s in skims)
        with chunked(0.02):
            chunks = run(skims[0])
    for other in (full, chunks):
        assert np.array_equal(two.options, other.options) and np.array_equal(two.alt_ids, other.alt_ids)
        assert np.allclose(two.prob, other.prob) and np.allclose(two.logsum, other.logsum)
    if method == "eet":
        assert np.allclose(two.margin, full.margin)
    key = ["key", "term"]
    a, b = two.reasons.sort(key), full.reasons.sort(key)
    assert a.drop("value").equals(b.drop("value")) and np.allclose(a["value"], b["value"], atol=1e-12)


def test_large_zones_apart_in_the_table_are_drawn_as_often(skims):
    """Draws fall on zones in another order then, so each zone's share of evenly spread
    draws is compared with its probability."""
    table = np.random.default_rng(1).permutation(24)
    ctx = make(skims[0], zones=table)
    n = 20_000
    one = ctx.table("tours")[np.zeros(n, int)].with_columns(tour_id=pl.Series(np.arange(n)))

    class Even:
        def uniform(self, ids, k):
            return np.tile(((ids + 0.5) / n)[:, None], k)

    bound = place(size=1).bind(ctx, one, draws=Even())
    sampler = compile_model(spec("place_sample", [*SIZE, *DIST]), COEF)
    want = sampler.bind(make(skims[1], zones=table), one[:1]).probabilities()[0]
    assert np.abs(np.bincount(bound.drawn[:, 0], minlength=24) / n - want).max() < 1.01 / n
    assert np.allclose(bound.pick_prob[:, 0], want[bound.drawn[:, 0]], rtol=1e-12)


def test_a_sample_model_that_does_not_split_computes_every_zone(skims):
    mixed = spec("place_sample", ["log(1 + dest.jobs / od.DIST)", *DIST])
    with pytest.warns(UserWarning, match="mixes od.DIST with dest.jobs"):
        two, full = both(place(sampler=mixed), skims)
    same(two, full)


def test_results_by_zone_are_spread_over_every_zone(skims):
    two = both(place(), skims)[0]
    by_zone = spread(two, two.probabilities()).sum(axis=0)
    assert by_zone.shape == (24,) and by_zone.sum() == pytest.approx(80)
    priced = both(place(shadow=True), skims, shadow=ShadowPrices(SMALL, ("work", "shop"), np.zeros((2, 24))))[0]
    assert priced.shadow_supply_rows(("work", "shop")).shape == (2, 24)
