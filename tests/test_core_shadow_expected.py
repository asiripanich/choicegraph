"""The core's expected method for a zone model's shadow prices, on the tiny project of the location kind's
tests: 1000 workers in two segments, five zones, and a pull toward zone 5 that the supply doesn't share."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.choices import expected
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError
from shadow_project import TARGET, TARGETS, core, counts, make


def shares(got):
    return got / got.sum(axis=1, keepdims=True)


@pytest.mark.parametrize("sample", [True, False])
def test_expected_brings_each_zones_share_to_its_supply(tmp_path, sample):
    proj = core(tmp_path, sample=sample)
    assert describe(proj).problems == []
    got, cg = counts(proj)
    want = shares(TARGETS)
    # the pull toward zone 5 is priced away: each zone's share within sampling noise of its supply's
    assert np.all(np.abs(shares(got) - want) <= 0.04), shares(got)
    plain, _ = counts(core(tmp_path / "plain", solve="", sample=sample))
    assert plain[:, 4].sum() > 2 * TARGETS[:, 4].sum()
    table = cg.results["workplace_location"].shadow
    assert set(table["method"]) == {"expected"} and table["converged"].all()
    assert table.height == 10 and table["modelled"].sum() == 1000
    # the price of zone 5 holds its pull back, for both segments
    z5 = table.filter(pl.col("zone") == 5)["value"].to_numpy()
    assert (z5 < -1).all(), z5


@pytest.mark.parametrize("ruled_out", ["availability", "utility"])
def test_a_zone_that_nobody_can_reach_gives_its_share_to_the_others(tmp_path, ruled_out):
    proj = core(tmp_path, sample=False)
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    if ruled_out == "availability":
        spec.write_text(spec.read_text().replace(f"zone: {TARGET} > 0", f"zone: {TARGET} > 0 and dest.zone_id != 4"))
    else:
        spec.write_text(spec.read_text().replace("utilities:\n", "utilities:\n  - -999 * (dest.zone_id == 4)\n"))
    got, cg = counts(proj)
    table = cg.results["workplace_location"].shadow
    assert table["converged"].all() and table["iterations"].max() < 50
    reached = np.where(np.arange(5) == 3, 0, TARGETS)
    assert np.all(np.abs(shares(got) - shares(reached)) <= 0.04), shares(got)
    zones = table.filter(pl.col("zone") != 4)
    assert np.isclose(zones["target"].sum(), 1000)


def test_a_zone_far_below_the_others_still_has_its_share(tmp_path):
    """With no prices nobody takes zone 4, to the last chooser that the rounds can count, and yet anyone could."""
    proj = core(tmp_path, sample=False)
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    spec.write_text(spec.read_text().replace("utilities:\n", "utilities:\n  - -30 * (dest.zone_id == 4)\n"))
    got, cg = counts(proj)
    assert cg.results["workplace_location"].shadow["converged"].all()
    assert np.all(np.abs(shares(got) - shares(TARGETS)) <= 0.04), shares(got)


@pytest.mark.parametrize("balance", ["match", "ceiling"])
def test_prices_far_too_low_in_another_run_leave_no_zone_out(tmp_path, balance):
    """A run with too few jobs lowers its prices round after round. A run that starts from them, and has room in zone 4,
    first sees all of the workers there and none in the zones that kept their price: those can be reached all the same."""
    proj = core(tmp_path, sample=False)
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    supply = f"  supply: 2 * {TARGET}\n  balance: {balance}\n"
    spec.write_text(spec.read_text().replace(f"  supply: {TARGET}\n", supply))
    cg = choicegraph.open(proj)
    cg.simulate()
    cg.save(proj / "runs" / "low")
    file = proj / "runs" / "low" / "state" / "shadow_prices" / "workplace_location.parquet"
    cold = pl.read_parquet(file)
    cold.with_columns(value=pl.when(pl.col("zone") == 4).then(0.0).otherwise(pl.col("value") - 44)).write_parquet(file)
    again = choicegraph.open(proj, options={"shadow_prices": "runs/low"})
    again.simulate()
    found = again.results["workplace_location"].shadow
    assert cold["converged"].all() and found["converged"].all()
    assert np.abs(found["target"] - cold["target"]).max() < 1e-6
    assert np.abs(found["modelled"] - cold["modelled"]).max() <= 5  # the choosers whose draw is at the edge


def test_the_prices_are_saved_and_a_call_uses_them(tmp_path):
    proj = core(tmp_path)
    cg = choicegraph.open(proj)
    cg.simulate()
    cg.save(tmp_path / "saved")
    back = choicegraph.load(tmp_path / "saved")
    saved = pl.read_parquet(tmp_path / "saved" / "state" / "shadow_prices" / "workplace_location.parquet")
    assert set(saved["method"]) == {"expected"}
    terms = back.model("workplace_location").terms([1])
    z5 = terms.filter((pl.col("term") == "shadow_price") & (pl.col("alternative").cast(pl.String) == "5"))
    price = saved.filter((pl.col("segment") == "1") & (pl.col("zone") == 5))["value"].item()
    assert z5.height and np.allclose(z5["value"].to_numpy(), price)
    plain = back.model("workplace_location", shadow=None).terms([1])
    assert not plain.filter(pl.col("term") == "shadow_price").height


def test_with_no_sample_the_prices_are_the_same_whatever_the_seed(tmp_path):
    """The rounds use expected demand, not draws: only the sample depends on the seed."""
    a, b = core(tmp_path / "a", sample=False), core(tmp_path / "b", sample=False)
    (b / "project.yaml").write_text((b / "project.yaml").read_text().replace("seed: 3", "seed: 11"))
    pa, pb = (counts(p)[1].results["workplace_location"].shadow["value"].to_numpy() for p in (a, b))
    assert np.array_equal(pa, pb)


def test_the_location_kind_runs_the_expected_method_too(tmp_path):
    got, cg = counts(make(tmp_path, "method: expected"))
    assert np.all(np.abs(shares(got) - shares(TARGETS)) <= 0.04)
    assert set(cg.results["workplace_location"].shadow["method"]) == {"expected"}


@pytest.mark.parametrize("balance", ["match", "ceiling"])
def test_segments_with_the_same_supply_share_one_price_per_zone(tmp_path, balance):
    """Both segments compete for the same jobs and only the first is pulled to zone 5: the zones' totals are held
    to the jobs, and the first segment still has more of zone 5 than the second."""
    jobs = np.array([200.0, 300.0, 400.0, 100.0, 100.0])
    scale = 1 if balance == "match" else 1000 / jobs.sum() * 1.2  # as a cap: a little more room than workers

    def shared(proj):
        spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
        for path in (spec, spec.with_name("workplace_location_sample.yaml")):
            text = path.read_text().replace(TARGET, "(dest.jobs1 * 2 - dest.jobs1 * dest.pull)")
            path.write_text(text.replace("p.pull * dest.pull", "p.pull * dest.pull * (chooser.seg == 1)"))
        text = spec.read_text().replace("  supply: ", f"  supply: {scale} * ")
        spec.write_text(text.replace("shadow_pricing:\n", f"shadow_pricing:\n  balance: {balance}\n"))
        return proj

    got, cg = counts(shared(core(tmp_path, sample=False)))
    zones = got.sum(axis=0)
    if balance == "match":
        assert np.all(np.abs(zones / 1000 - jobs / jobs.sum()) <= 0.04), zones
    else:
        cap = scale * jobs
        assert np.all(zones <= cap + 3 * np.sqrt(cap)), (zones, cap)
    by = shares(got)
    assert by[0, 4] > 2 * by[1, 4], by
    table = cg.results["workplace_location"].shadow
    assert table["converged"].all() and table.height == 10
    one, two = (table.filter(pl.col("segment") == s)["value"].to_numpy() for s in ("1", "2"))
    assert np.array_equal(one, two) and one[4] < 0


def test_words_that_say_what_to_do(tmp_path):
    with pytest.raises(SpecError, match="name kind: activitysim.location"):
        counts(core(tmp_path / "a", solve="method: ctramp"))
    with pytest.raises(SpecError, match="does not take"):
        counts(core(tmp_path / "b", solve="method: expected, percent_tolerance: 5"))
    with pytest.raises(SpecError, match="max_iterations need method:"):
        counts(core(tmp_path / "c", solve="max_iterations: 5"))


def test_a_model_with_no_sample_too_big_to_hold_is_told_to_sample(tmp_path, monkeypatch):
    monkeypatch.setattr(expected, "HOLD_GB", 1e-6)
    with pytest.raises(SpecError, match="give the spec sample:"):
        counts(core(tmp_path, sample=False))


def test_demand_is_each_choosers_probabilities_summed():
    held = [
        expected._Held(
            U=np.log(np.array([[1.0, 3.0], [1.0, 1.0]], np.float32)),
            cols=np.array([[0, 2], [1, 2]], np.int32),
            weight=np.ones(2, np.float32),
            row=np.array([0, 0]),
        )
    ]
    d = expected._demand(held, np.zeros((1, 3)))
    assert np.allclose(d, [[0.25, 0.5, 1.25]])
    closed = expected._demand(held, np.array([[0.0, 0.0, -np.inf]]))
    assert np.allclose(closed, [[1.0, 1.0, 0.0]])


@pytest.mark.parametrize("sample", [True, False])
def test_ceiling_holds_zone_5_to_its_supply_and_leaves_the_rest_alone(tmp_path, sample):
    def ceiling(proj):
        spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
        spec.write_text(
            spec.read_text().replace(f"  supply: {TARGET}\n", f"  supply: 2 * {TARGET}\n  balance: ceiling\n")
        )
        return proj

    got, cg = counts(ceiling(core(tmp_path, sample=sample)))
    plain, _ = counts(ceiling(core(tmp_path / "plain", solve="", sample=sample)))
    cap = 2 * TARGETS[:, 4]
    assert np.all(plain[:, 4] > cap * 1.2), plain[:, 4]
    # zone 5 comes down to its supply, within noise; no other zone is near its supply, so none has a price
    assert np.all(got[:, 4] <= cap + 3 * np.sqrt(cap)), got[:, 4]
    table = cg.results["workplace_location"].shadow
    assert table["converged"].all()
    assert table.filter(pl.col("zone") != 5)["value"].to_list() == [0.0] * 8
    assert (table.filter(pl.col("zone") == 5)["value"].to_numpy() < 0).all()
    assert table.filter(pl.col("zone") == 5)["target"].to_list() == cap.tolist()


def test_activitysim_methods_take_only_match(tmp_path):
    proj = make(tmp_path, "method: ctramp")
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    spec.write_text(spec.read_text().replace(f"  supply: {TARGET}\n", f"  supply: {TARGET}\n  balance: ceiling\n"))
    with pytest.raises(SpecError, match="needs method: expected"):
        choicegraph.open(proj).simulate()
