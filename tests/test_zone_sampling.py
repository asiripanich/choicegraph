"""sample: a destination model chooses among a sample of zones drawn from a simpler
model, with ActivitySim's correction min(log(pick_count / prob), 60)."""

import numpy as np
import polars as pl
import pytest


from choicegraph import SpecError
from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec
from choicegraph.data import DataError
from choicegraph.engine import SAMPLE_KEY
from choicegraph.rng import RandomStreams
from choicegraph.spec import Ref, load_sample_spec, load_spec
from toy_data import build_context

OD = {"orig": "chooser.home_zone", "period": "chooser.period"}
PLACE = ["log(dest.jobs)", "p.b_dist * od.dist"]


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=3000)


def _dest(utility, sample=None, logsums=None, method=None):
    raw = {
        "model": "place",
        "unit": "tours",
        "od": OD,
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "utilities": utility,
    }
    if sample is not None:
        raw["sample"] = {"size": sample, "spec": "place_sample.yaml"} | ({"method": method} if method else {})
    if logsums:
        raw["logsums"] = logsums
    return parse_spec(raw)


def _sampler():
    return compile_model(
        parse_spec(
            {
                "model": "place_sample",
                "unit": "tours",
                "od": OD,
                "alternatives_from": "zones",
                "alternatives": ["zone"],
                "utilities": PLACE,
            }
        ),
        {"b_dist": -0.3},
    )


def _mode():
    return compile_model(
        parse_spec(
            {
                "model": "mode",
                "unit": "tours",
                "od": {**OD, "dest": "chooser.dest_zone"},
                "alternatives": ["walk", "car"],
                "utilities": ["is_walk * p.b_walk * od.dist", "is_car * p.b_time * od.car_time"],
                "attributes": {"walk": {"is_walk": 1}, "car": {"is_car": 1}},
            }
        ),
        {"b_walk": -1.0, "b_time": -0.1},
    )


def _by_zone(bound, values=None):
    """A sampled model holds only the zones each chooser drew: its values (the times each
    was drawn when none are given) at their place among every zone."""
    values = bound.picks if values is None else values
    out = np.zeros((bound.n, len(bound.every_alt_id)), dtype=values.dtype)
    rows, cols = np.nonzero(bound.picks)
    out[rows, bound.drawn[rows, cols]] = values[rows, cols]
    return out


def test_with_the_same_model_each_zone_is_chosen_as_often_as_it_was_drawn(ctx):
    # V_i + log(n_i / p_i) = logsum + log(n_i), so the choice probability is n_i / draws:
    # exact per chooser, and the true probability on average
    model = compile_model(_dest(PLACE, sample=4), {"b_dist": -0.3}, {SAMPLE_KEY: _sampler()})
    bound = model.bind(ctx, draws=RandomStreams(1).step("place.sample"))
    assert bound.J == 4 and bound.utilities().shape == (3000, 4)  # only the zones drawn, of 8
    assert (bound.picks.sum(axis=1) == 4).all()
    assert np.allclose(bound.probabilities(), bound.picks / 4)
    full = compile_model(_dest(PLACE), {"b_dist": -0.3}).bind(ctx).probabilities()
    assert np.abs(_by_zone(bound, bound.probabilities()).mean(axis=0) - full.mean(axis=0)).max() < 0.01


def test_logsums_are_worked_out_for_drawn_zones_only(ctx):
    utility = [*PLACE, "p.theta * logsum.mode"]
    coefs = {"b_dist": -0.3, "theta": 0.6}
    subs = {"mode": _mode()}
    sampled = compile_model(
        _dest(utility, sample=3, logsums={"mode": "mode.yaml"}), coefs, {**subs, SAMPLE_KEY: _sampler()}
    ).bind(ctx, draws=RandomStreams(5).step("s"))
    full = compile_model(_dest(utility, logsums={"mode": "mode.yaml"}), coefs, subs).bind(ctx)
    drawn = sampled.picks > 0
    correction = np.log(sampled.picks / np.where(drawn, sampled.pick_prob, 1.0), where=drawn, out=np.zeros(drawn.shape))
    U_s, U_f = sampled.utilities(), np.take_along_axis(full.utilities(), sampled.drawn, axis=1)
    assert np.allclose(U_s[drawn], U_f[drawn] + correction[drawn])
    assert (sampled.probabilities()[~drawn] == 0).all()


def test_a_chooser_with_nothing_to_draw_is_told_so_when_the_model_reads_a_logsum(ctx):
    closed = parse_spec(
        {
            "model": "place_sample",
            "unit": "tours",
            "od": OD,
            "alternatives_from": "zones",
            "alternatives": ["zone"],
            "utilities": PLACE,
            "availability": {"zone": "chooser.tour_id % 7 != 1"},
        }
    )
    spec = _dest([*PLACE, "logsum.mode"], sample=3, logsums={"mode": "mode.yaml"})
    subs = {"mode": _mode(), SAMPLE_KEY: compile_model(closed, {"b_dist": -0.3})}
    model, draws = compile_model(spec, {"b_dist": -0.3}, subs), RandomStreams(5).step("s")
    bound = model.bind(ctx, draws=draws, terms=False, skip_stranded=True)  # as with skip_failed_households
    none = bound.ids % 7 == 1
    assert bound.stranded_error is not None and np.array_equal(bound.stranded_error.ids, bound.ids[none])
    assert "the sample drawn leaves 0 of 3" in str(bound.stranded_error)
    assert np.allclose(bound.probabilities().sum(axis=1), ~none)


def test_draws_depend_only_on_the_chooser(ctx):
    model = compile_model(_dest(PLACE, sample=3), {"b_dist": -0.3}, {SAMPLE_KEY: _sampler()})
    streams = RandomStreams(9)
    whole = model.simulate(ctx, streams)
    chunked = model.simulate(ctx, streams, chunk_size=700)
    assert whole.equals(chunked)


def test_the_sample_model_computes_like_choosers_once(ctx, monkeypatch):
    """The sample model reads the home zone and the period: it is bound to one chooser of
    each pair of them, in blocks, and every chooser still draws their own sample."""
    from choicegraph import engine

    model = compile_model(_dest(PLACE, sample=3), {"b_dist": -0.3}, {SAMPLE_KEY: _sampler()})
    draws = RandomStreams(9).step("place.sample")
    tours = ctx.table("tours")
    pairs = tours.select("home_zone", "period").n_unique()
    assert pairs < tours.height / 10
    computed = []
    real = engine.CompiledModel.bind

    def bind(self, ctx, choosers=None, **kw):
        if self.spec.name == "place_sample":
            computed.append(choosers.height)
        return real(self, ctx, choosers, **kw)

    monkeypatch.setattr(engine.CompiledModel, "bind", bind)
    whole = model.bind(ctx, draws=draws)
    assert computed == [pairs]
    monkeypatch.setattr(engine, "SAMPLE_BLOCK_MB", 0)  # a block of one group
    blocks = model.bind(ctx, draws=draws)
    assert computed[1:] == [1] * pairs
    alone = [model.bind(ctx, tours[i : i + 1], draws=draws) for i in (0, 7, 2999)]
    for b in (blocks, *alone):
        rows = [0, 7, 2999] if b is blocks else np.flatnonzero(np.isin(whole.ids, b.ids))
        mine = slice(None) if b is not blocks else rows
        assert np.array_equal(b.drawn[mine], whole.drawn[rows]) and np.array_equal(b.picks[mine], whole.picks[rows])
        assert np.allclose(b.pick_prob[mine], whole.pick_prob[rows], rtol=1e-12)
    assert np.array_equal(blocks.drawn, whole.drawn)


def test_a_run_in_chunks_computes_each_group_once(ctx, monkeypatch):
    """Between chunks the sample model's rows are kept, so a group has its utilities computed in the first
    chunk that holds one of its choosers. The choices are those of one chunk."""
    from choicegraph import engine

    model = compile_model(_dest(PLACE, sample=3), {"b_dist": -0.3}, {SAMPLE_KEY: _sampler()})
    pairs = ctx.table("tours").select("home_zone", "period").n_unique()
    computed = []
    real = engine.CompiledModel.bind

    def bind(self, ctx, choosers=None, **kw):
        if self.spec.name == "place_sample":
            computed.append(choosers.height)
        return real(self, ctx, choosers, **kw)

    monkeypatch.setattr(engine.CompiledModel, "bind", bind)
    whole = model.simulate(ctx, RandomStreams(9))
    assert computed == [pairs]
    del computed[:]
    assert model.simulate(ctx, RandomStreams(9), chunk_size=500).equals(whole)
    assert sum(computed) == pairs and len(computed) <= 6
    del computed[:]
    monkeypatch.setattr(
        engine, "SAMPLE_BLOCK_MB", 0
    )  # no room to keep a row: every chunk computes utilities for its groups
    assert model.simulate(ctx, RandomStreams(9), chunk_size=500).equals(whole)
    assert sum(computed) > 3 * pairs


def test_a_sampled_model_needs_draws_and_a_destination_model(ctx):
    model = compile_model(_dest(PLACE, sample=3), {"b_dist": -0.3}, {SAMPLE_KEY: _sampler()})
    with pytest.raises(DataError, match="needs random draws"):
        model.bind(ctx)
    with pytest.raises(SpecError, match="sample needs a destination model"):
        parse_spec(
            {
                "model": "m",
                "unit": "tours",
                "alternatives": ["a", "b"],
                "utilities": [0],
                "sample": {"size": 3, "spec": "s.yaml"},
            }
        )
    with pytest.raises(SpecError, match="whole number"):
        _dest(PLACE, sample=0)
    with pytest.raises(SpecError, match="sample.method: expected replacement or poisson; got 'gibbs'"):
        _dest(PLACE, sample=3, method="gibbs")


def test_the_sample_model_must_choose_among_the_same_zones_for_the_same_choosers(tmp_path):
    (tmp_path / "place.yaml").write_text(
        "model: place\nunit: tours\nalternatives_from: zones\nalternatives: [zone]\n"
        "utilities: [log(dest.jobs)]\nsample: {size: 30, spec: place_sample.yaml}\n"
    )
    (tmp_path / "place_sample.yaml").write_text(
        "model: place_sample\nunit: persons\nalternatives_from: zones\nalternatives: [zone]\n"
        "utilities: [log(dest.jobs)]\n"
    )
    with pytest.raises(SpecError, match="must choose among zones for tours"):
        load_sample_spec(load_spec(tmp_path / "place.yaml"))


def test_a_project_step_draws_its_sample(tmp_path, monkeypatch):
    import choicegraph
    from choicegraph.engine import BoundModel
    from choicegraph.core.graph import describe

    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("data: data.py:build\nrun: [travel]\nmethod: monte_carlo\n")
    (tmp_path / "data.py").write_text(
        "import polars as pl\n\ndef build(world, **_):\n"
        "    world.add('zones', pl.DataFrame({'zone_id': [1, 2, 3, 4, 5], 'jobs': [1.0, 2.0, 3.0, 4.0, 5.0]}))\n"
        "    world.add('persons', pl.DataFrame({'person_id': list(range(1, 4001))}))\n"
    )
    (pkg / "entities.yaml").write_text(
        "entities:\n  zones: {key: zone_id, attrs: [jobs]}\n"
        "  persons: {key: person_id, attrs: [], links: {work_zone: {to: zones}}}\n"
    )
    zone = "alternatives_from: zones\nalternatives: [zone]\nutilities: [log(dest.jobs)]\ncoefficients: coef.csv\n"
    (pkg / "models" / "place.yaml").write_text(
        "model: place\nunit: persons\nsample: {size: 2, spec: place_sample.yaml}\n" + zone
    )
    (pkg / "models" / "place_sample.yaml").write_text("model: place_sample\nunit: persons\n" + zone)
    (pkg / "models" / "coef.csv").write_text("name,value\n")
    (pkg / "package.yaml").write_text("package: travel\nsteps:\n  - model: models/place.yaml\n    link: work_zone\n")
    g = describe(tmp_path)
    assert not g.problems
    assert any("draws 2 zones from place_sample" in line for n in g.nodes.values() for line in n.detail)
    cg = choicegraph.open(tmp_path)
    cg.run_package("travel")
    option = cg.log.frame.filter(cg.log.frame["model"] == "place")["option"].to_numpy()
    assert set(option) <= {1, 2, 3, 4, 5}
    # same model drawn from: each zone is chosen in proportion to jobs, in expectation
    assert abs((option == 5).mean() - 5 / 15) < 0.03
    # with error terms a sample that names no method is a poisson sample
    used = []
    real = BoundModel._poisson_sample
    monkeypatch.setattr(BoundModel, "_poisson_sample", lambda self, *a: used.append(1) or real(self, *a))
    cg.run_package("travel")
    assert not used
    (tmp_path / "project.yaml").write_text((tmp_path / "project.yaml").read_text().replace("monte_carlo", "eet"))
    eet = choicegraph.open(tmp_path)
    eet.run_package("travel")
    log = eet.log.frame.filter(pl.col("model") == "place")
    assert used and log["margin"].null_count() == 0
    assert abs((log["option"] == 5).mean() - 5 / 15) < 0.05  # two draws of five zones: close, not exact


def test_cap_at_available_draws_no_more_than_the_zones_a_chooser_can_choose(ctx):
    # as ActivitySim, which drops zones with no size before it sets the sample size
    raw = {
        "model": "place",
        "unit": "tours",
        "od": OD,
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "utilities": PLACE,
    }
    column = ctx.id_column("zones")
    a, b = ctx.table("zones")[column].to_list()[:2]
    two = {"zone": f"dest.{column} == {a} or dest.{column} == {b}"}
    sampler = compile_model(parse_spec({**raw, "model": "place_sample", "availability": two}), {"b_dist": -0.3})
    model = compile_model(
        parse_spec({**raw, "availability": two, "sample": {"size": 30, "spec": "place_sample.yaml"}}),
        {"b_dist": -0.3},
        {SAMPLE_KEY: sampler},
    )
    bound = model.bind(ctx, draws=RandomStreams(1).step("place.sample"))
    assert (bound.picks.sum(axis=1) == min(30, bound.J)).all()  # without cap_at_available
    capped = {**raw, "availability": two, "sample": {"size": 30, "spec": "place_sample.yaml", "cap_at_available": True}}
    model = compile_model(parse_spec(capped), {"b_dist": -0.3}, {SAMPLE_KEY: sampler})
    bound = model.bind(ctx, draws=RandomStreams(1).step("place.sample"))
    assert (bound.picks.sum(axis=1) == 2).all()


def test_explain_shows_a_sampled_choosers_own_sample_and_error_terms(ctx):
    model = compile_model(_dest(PLACE, sample=4), {"b_dist": -0.3}, {SAMPLE_KEY: _sampler()})
    bound = model.bind(ctx, draws=RandomStreams(1).step("place.sample"))
    stream = RandomStreams(1).step("place")
    chosen = bound.choose(stream, "eet")
    for i in (0, 5, 40):
        table = bound.explain(bound.ids[i], errors=stream)
        drawn = {str(a) for a, n in zip(bound.alt_ids[i], bound.picks[i]) if n}
        total = table.filter(pl.col("term") == "= utility + error").sort("contribution")
        assert set(total["alternative"]) == drawn  # the zones this chooser drew, and no others
        assert total["alternative"][-1] == str(chosen[i])


def test_correction_false_leaves_the_correction_out(ctx):
    raw = {
        "model": "place",
        "unit": "tours",
        "od": OD,
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "utilities": PLACE,
    }
    sampler = compile_model(parse_spec({**raw, "model": "place_sample"}), {"b_dist": -0.3})

    def bind(**more):
        spec = parse_spec({**raw, "sample": {"size": 2, "spec": "place_sample.yaml", **more}})
        model = compile_model(spec, {"b_dist": -0.3}, {SAMPLE_KEY: sampler})
        return model.bind(ctx, draws=RandomStreams(1).step("place.sample"))

    corrected, plain = bind(), bind(correction=False)
    drawn = plain.picks > 0
    assert (plain.picks == corrected.picks).all()
    expected = corrected.utilities() - corrected.sample_correction()
    assert np.allclose(plain.utilities()[drawn], expected[drawn])
    with pytest.raises(SpecError, match="sample.correction: expected true or false"):
        bind(correction="no")


# ---------------------------------------------------------------- method: poisson
def _poisson(ctx, size=6, seed=1, **kw):
    model = compile_model(_dest(PLACE, sample=size, **kw), {"b_dist": -0.3}, {SAMPLE_KEY: _sampler()})
    return model, RandomStreams(seed).step("place.sample")


def test_a_poisson_sample_takes_each_zone_on_its_own_draw(ctx):
    model, draws = _poisson(ctx, method="poisson")
    bound = model.bind(ctx, draws=draws)
    assert set(np.unique(bound.picks)) == {0, 1} and (bound.picks.sum(axis=1) >= 1).all()
    Q = _sampler().bind(ctx).probabilities()
    picks, pick_prob = _by_zone(bound), _by_zone(bound, bound.pick_prob)
    kept = (picks > 0) & (~np.isclose(pick_prob, 1.0) | (Q > 0.99))  # not the few whose sample came up empty
    assert np.allclose(pick_prob[kept], (1 - (1 - Q) ** 6)[kept])  # drawn at least once in 6 draws
    assert abs(picks.mean() - (1 - (1 - Q) ** 6).mean()) < 0.01
    assert np.allclose(bound.sample_correction()[bound.picks > 0], -np.log(bound.pick_prob[bound.picks > 0]))
    # close to choosing among every zone (not exact, as drawing with replacement from the same model is)
    full = compile_model(_dest(PLACE), {"b_dist": -0.3}).bind(ctx).probabilities()
    assert np.abs(_by_zone(bound, bound.probabilities()).mean(axis=0) - full.mean(axis=0)).max() < 0.02
    # the spec's method wins; a spec that names none takes the run's
    assert (_by_zone(model.bind(ctx, draws=draws, sample_method="replacement")) == picks).all()
    plain, _ = _poisson(ctx)
    assert (_by_zone(plain.bind(ctx, draws=draws, sample_method="poisson")) == picks).all()
    assert plain.bind(ctx, draws=draws).picks.max() > 1  # replacement: a zone can be drawn twice


def test_a_zone_stays_in_a_poisson_sample_when_other_zones_change(ctx):
    """Zone 101 gains jobs. With poisson, no chooser loses zone 101 from their sample, and a
    chooser's other zones can only drop out (their chance fell). Draws with replacement
    reshuffle: some choosers gain a zone other than zone 101."""
    grown = pl.when(pl.col("zone_id") == 101).then(3).otherwise(1)
    more = ctx.with_table("zones", ctx.table("zones").with_columns(jobs=pl.col("jobs") * grown))
    for method, stable in (("poisson", True), ("replacement", False)):
        model, draws = _poisson(ctx, size=3, method=method)
        b0, b1 = model.bind(ctx, draws=draws), model.bind(more, draws=draws)
        before, after = _by_zone(b0) > 0, _by_zone(b1) > 0
        # leave out the few whose sample came up empty and took the likeliest zones instead
        clear = ~((b0.pick_prob == 1.0).any(axis=1) | (b1.pick_prob == 1.0).any(axis=1))
        first = b0.every_alt_id.tolist().index(101)
        others = np.arange(before.shape[1]) != first
        gained_other = (after & ~before)[clear][:, others].any()
        if stable:
            assert clear.mean() > 0.9 and (after[:, first] >= before[:, first])[clear].all() and not gained_other
        else:
            assert gained_other


def test_an_empty_poisson_sample_takes_the_most_likely_zones(ctx):
    model, draws = _poisson(ctx, size=1, method="poisson")
    bound = model.bind(ctx, draws=draws)
    Q = _sampler().bind(ctx).probabilities()
    fell_back = np.isclose(bound.pick_prob, 1.0).any(axis=1) & (Q.max(axis=1) < 0.99)
    assert fell_back.any() and (bound.picks.sum(axis=1) >= 1).all()
    assert (bound.picks[fell_back].sum(axis=1) == 1).all()  # as many as they would have drawn
    assert (_by_zone(bound)[fell_back].argmax(axis=1) == Q[fell_back].argmax(axis=1)).all()


def test_a_chooser_with_one_zone_to_draw_takes_it_without_a_warning(ctx):
    lone = pl.when(pl.col("zone_id") == 101).then(pl.col("jobs")).otherwise(0.0)
    only = ctx.with_table("zones", ctx.table("zones").with_columns(jobs=lone))
    spec = _dest(["log(dest.jobs + 1)", "p.b_dist * od.dist"], sample=3, method="poisson")
    sampler = compile_model(
        parse_spec(
            {
                "model": "place_sample",
                "unit": "tours",
                "od": OD,
                "alternatives_from": "zones",
                "alternatives": ["zone"],
                "utilities": ["0"],
                "availability": {"zone": "dest.jobs > 0"},
            }
        ),
        {},
    )
    with np.errstate(all="raise"):
        bound = compile_model(spec, {"b_dist": -0.3}, {SAMPLE_KEY: sampler}).bind(
            only, draws=RandomStreams(1).step("place.sample")
        )
    assert (
        (bound.picks.sum(axis=1) == 1).all() and (bound.picks[:, 0] == 1).all() and (bound.pick_prob[:, 0] == 1).all()
    )


def test_explain_draws_the_sample_the_runs_method_drew(ctx):
    model, draws = _poisson(ctx)  # the spec names no method
    bound = model.bind(ctx, draws=draws, sample_method="poisson")
    for i in (0, 5, 40):
        table = bound.explain(bound.ids[i])
        shown = set(table.filter((pl.col("term") == "= utility") & pl.col("available"))["alternative"])
        assert shown == {str(a) for a, n in zip(bound.alt_ids[i], bound.picks[i]) if n}


@pytest.mark.slow  # compiles the Numba kernel
def test_a_large_poisson_sample_draws_the_same_zones_compiled(ctx, monkeypatch):
    """Past PARALLEL_PICK_MIN cells the poisson sample runs compiled, with the same draws."""
    import choicegraph.engine as engine
    from choicegraph import _eet
    from choicegraph.rng import alt_keys

    model, draws = _poisson(ctx, method="poisson")
    small = model.bind(ctx, draws=draws)
    monkeypatch.setattr(engine, "PARALLEL_PICK_MIN", 1)
    large = model.bind(ctx, draws=draws)
    assert (large.picks == small.picks).all() and np.allclose(large.pick_prob, small.pick_prob, rtol=1e-12, atol=0)
    # the kernel against StepStream.uniform, with zones certain, impossible and very unlikely
    rng = np.random.default_rng(4)
    Q = rng.dirichlet(np.ones(50), size=400)
    Q[:, 0], Q[:5, 1], Q[5:10, 2] = 0.0, 1.0, 1e-18
    k = rng.integers(1, 40, size=400)
    ids, keys = np.arange(400, dtype=np.uint64) * 7919, alt_keys(np.arange(50) + 100)
    Q[10] = 0.0  # a chooser with nothing possible is not empty-handed
    take, q, empty = np.empty(Q.shape, dtype=np.int64), np.empty(Q.shape), np.empty(400, dtype=np.uint8)
    _eet.poisson_take(Q, k, ids, keys, draws.key, take, q, empty)
    with np.errstate(divide="ignore"):
        expected = np.where(Q >= 1.0, 1.0, -np.expm1(k[:, None] * np.log1p(-np.minimum(Q, 1.0))))
    assert np.allclose(q[5:10, 2], k[5:10] * 1e-18, rtol=1e-12)  # kept exact for very unlikely zones
    assert np.allclose(q, expected, rtol=1e-12, atol=0) and (q[:, 0] == 0).all() and (q[:5, 1] == 1).all()
    assert np.array_equal(take, (draws.uniform(ids, keys) < q).astype(np.int64))
    assert np.array_equal(empty, ~take.any(axis=1) & (Q > 0).any(axis=1))


@pytest.mark.parametrize("method", ["replacement", "poisson"])
def test_a_sample_to_fit_coefficients_to(ctx, method):
    """At the coefficients people chose by among every zone, the choice among the samples has no slope: summed over the
    zones each could have chosen, by their chance, so that only the draws are random."""
    truth, streams = {"b_dist": -0.9}, RandomStreams(1)
    every = compile_model(_dest(PLACE), truth).bind(ctx)
    P, U, Q = every.probabilities(), every.utilities(), _sampler().bind(ctx).probabilities()
    x = np.stack([np.broadcast_to(every._resolve(Ref("dest", "jobs"), True), P.shape), every.X[:, :, 0]])
    model = compile_model(_dest(PLACE, sample=4, method=method), truth, {SAMPLE_KEY: _sampler()})
    draws = streams.step("place.sample")
    drawn = _by_zone(model.bind(ctx, draws=draws, sample_method="replacement")) if method == "replacement" else None
    slope, when_missing = np.zeros((2, every.n)), np.zeros((2, every.n))
    for zone in range(P.shape[1]):
        bound = model.bind(ctx, draws=draws, observed=np.full(every.n, zone))
        times, q = _by_zone(bound), _by_zone(bound, bound.pick_prob)
        assert (times.sum(axis=1) == 5).all() and (times[:, zone] >= 1).all()
        assert drawn is None or np.array_equal(np.delete(times, zone, 1), np.delete(drawn, zone, 1))
        # each has its probability in the sample model, also a zone that was put in without a draw
        assert np.allclose(q[times > 0], Q[times > 0], rtol=1e-12, atol=0)
        slope += P[:, zone] * (x[:, :, zone] - (_by_zone(bound, bound.probabilities()) * x).sum(axis=2))
        # and with the chosen zone put in only when it was not drawn
        times[:, zone] = np.maximum(times[:, zone] - 1, 1)
        w = np.exp(U) * times / Q
        when_missing += P[:, zone] * (x[:, :, zone] - (w * x).sum(axis=2) / w.sum(axis=1))
    z, z_missing = (s.mean(axis=1) / s.std(axis=1) * every.n**0.5 for s in (slope, when_missing))
    assert np.abs(z).max() < 3 and abs(z_missing[1]) > 8, (z, z_missing)  # the distance coefficient would be off
