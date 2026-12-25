"""The location kind's shadow pricing (ActivitySim's ctramp, daysim and simulation
methods) on a tiny project: 1000 workers in two segments, five zones, and a pull
toward zone 5 that the targets don't share."""

import re

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.choice import ChoiceResult
from choicegraph.core.graph import describe
from choicegraph.extensions.activitysim.location import merge_results
from choicegraph.data import DataError
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [jobs1, jobs2, pull]}
  persons:
    key: person_id
    attrs: [seg]
    links:
      workplace_zone_id: {to: zones}
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4, 5],
        "jobs1": [100.0, 150.0, 200.0, 50.0, 100.0], "jobs2": [40.0, 60.0, 100.0, 150.0, 50.0],
        "pull": [0, 0, 0, 0, 1]}))
    n = 1000
    world.add("persons", pl.DataFrame({"person_id": list(range(1, n + 1)),
        "seg": [1] * 600 + [2] * 400}))
"""

TARGET = "where(chooser.seg == 1, dest.jobs1, dest.jobs2)"

SPEC = f"""
model: workplace_location
unit: persons
alternatives_from: zones
coefficients: workplace_location.csv
sample: {{size: 4, spec: workplace_location_sample.yaml}}
shadow_pricing:
  segment: chooser.seg
  supply: {TARGET}
alternatives: [zone]
utilities:
  - log(1 + {TARGET})
  - p.pull * dest.pull
availability:
  zone: {TARGET} > 0
"""

SAMPLE = f"""
model: workplace_location_sample
unit: persons
alternatives_from: zones
coefficients: workplace_location.csv
alternatives: [zone]
utilities:
  - log(1 + {TARGET})
  - p.pull * dest.pull
availability:
  zone: {TARGET} > 0
"""


def solved(spec, solve):
    """The spec with how its shadow prices are found: "method: ctramp, max_iterations: 15" in its shadow_pricing: block."""
    lines = "".join(f"  {line}\n" for line in solve.split(", ")) if solve else ""
    return spec.replace("shadow_pricing:\n", "shadow_pricing:\n" + lines)


def make(tmp_path, solve="", with_=None):
    pkg = tmp_path / "packages" / "work"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 3\ndata: data.py:build\nrun: [work]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "workplace_location.yaml").write_text(solved(SPEC, solve))
    (pkg / "models" / "workplace_location_sample.yaml").write_text(SAMPLE)
    (pkg / "models" / "workplace_location.csv").write_text("name,index,value\npull,,1.5\n")
    step = "  - use: activitysim.workplace_location\n    spec: models/workplace_location.yaml\n"
    if with_ is not None:
        step += f"    with: {with_}\n"
    (pkg / "package.yaml").write_text(f"package: work\nsteps:\n{step}")
    return tmp_path


def counts(proj):
    cg = choicegraph.open(proj)
    cg.simulate()
    p = cg.view("persons")
    got = p.group_by("seg", "workplace_zone_id").len().sort("seg", "workplace_zone_id")
    out = np.zeros((2, 5))
    for seg, z, n in got.iter_rows():
        out[seg - 1, z - 1] = n
    return out, cg


TARGETS = np.array([[100, 150, 200, 50, 100], [40, 60, 100, 150, 50]], float)


def test_without_shadow_pricing_zone_5_draws_too_many(tmp_path):
    proj = make(tmp_path)
    assert describe(proj).problems == []
    got, _ = counts(proj)
    assert got[:, 4].sum() > 2 * TARGETS[:, 4].sum()


@pytest.mark.parametrize("method", ["ctramp", "daysim"])
def test_ctramp_and_daysim_bring_counts_to_the_targets(tmp_path, method):
    proj = make(tmp_path, f"method: {method}, max_iterations: 15")
    got, cg = counts(proj)
    # the pull toward zone 5 is priced away: within sampling noise of each target
    assert np.all(np.abs(got - TARGETS) <= 4 * np.sqrt(TARGETS) + 5), got
    reasons = cg.log.view("workplace_location", name="zone")
    assert reasons.height == 1000


def test_simulation_moves_choosers_out_of_zones_over_their_share(tmp_path):
    proj = make(tmp_path, "method: simulation, max_iterations: 10, target_threshold: 0")
    got, _ = counts(proj)
    share, want = got / got.sum(axis=1, keepdims=True), TARGETS / TARGETS.sum(axis=1, keepdims=True)
    # zone 5 closes once over its share; the rest fill toward theirs
    assert np.all(share[:, 4] <= want[:, 4] * 1.25), share
    plain, _ = counts(make(tmp_path / "plain"))
    assert got[:, 4].sum() < plain[:, 4].sum() / 2


@pytest.mark.parametrize("method", ["ctramp", "daysim", "simulation"])
def test_no_choosers_is_not_an_error(tmp_path, method):
    """A small sample can have no one to choose (no workers), so no segments either."""
    proj = make(tmp_path, f"method: {method}")
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    spec.write_text(spec.read_text().replace("unit: persons\n", "unit: persons\nfilter: chooser.seg > 2\n"))
    cg = choicegraph.open(proj)
    cg.simulate()
    assert cg.view("persons")["workplace_zone_id"].null_count() == 1000


def test_ctramp_term_is_the_size_factor():
    """ctramp multiplies the size term: log(1 + f * T) - log(1 + T) added to the utility."""
    from choicegraph.extensions.activitysim.location import _ShadowPricing

    sp = _ShadowPricing.__new__(_ShadowPricing)
    sp.method, sp.segments, sp.zone_ids = "ctramp", ("1",), np.array([1, 2])
    sp.target, sp.values = np.array([[10.0, 0.0]]), np.array([[2.0, 3.0]])
    term = sp._prices().values
    assert np.allclose(np.log1p(10.0) + term[0, 0], np.log1p(20.0))
    assert term[0, 1] == 0.0


@pytest.mark.parametrize(
    "solve, with_, msg",
    [
        ("method: fancy", None, "one of"),
        ("method: ctramp, tolerance: 1", None, "unknown"),
        ("tolerance: 1", None, "tolerance need method:"),
        ("", "{other: 1}", "keep: and logsum_as: only"),
        ("", "{keep: {reach: mode}}", "not one of the spec's logsums"),
        ("method: ctramp, damping: 2", None, "damping"),
        ("method: ctramp, scale_targets: 2", None, "scale_targets"),
        (
            "method: simulation, max_iterations: banana",
            None,
            "max_iterations is a whole number, 0 or more, not 'banana'",
        ),
        ("method: ctramp, max_iterations: 2.5", None, "max_iterations is a whole number"),
        ("method: ctramp, max_iterations_saved: -1", None, "max_iterations_saved is a whole number"),
        ("method: simulation, fail_threshold: few", None, "fail_threshold is a number, 0 or more, not 'few'"),
        ("method: expected, damping: some", None, "damping is a number above 0, not 'some'"),
        ("method: expected, max_iterations: banana", None, "max_iterations must be a whole number"),
        ("", "{keep: mode}", "keep: says which of the spec's logsums"),
    ],
)
def test_option_errors(tmp_path, solve, with_, msg):
    project = make(tmp_path, solve, with_)
    with pytest.raises(SpecError, match=msg):
        choicegraph.open(project).simulate()
    assert any(re.search(msg, p) for p in describe(project).problems)  # lint says so before the run


MODE = """
model: mode
unit: persons
od: {orig: chooser.home, dest: chooser.destination}
coefficients: workplace_location.csv
alternatives: [bus, car]
utilities:
  - is_car * p.pull * dest.pull * chooser.seg
attributes:
  car: {is_car: 1}
"""


def test_keep_stores_a_logsum_at_the_zone_each_chose(tmp_path):
    """The mode logsum is log(1 + exp(1.5 x pull x seg)), so it differs by zone and by person."""
    proj = make(tmp_path, "method: simulation", "{keep: {reach: mode}}")
    models = proj / "packages" / "work" / "models"
    (models / "mode.yaml").write_text(MODE)
    extra = "logsums: {mode: mode.yaml}\nprepare: {derived: {home: 1, destination: 1}}\nalternatives: [zone]"
    text = solved(SPEC, "method: simulation").replace("alternatives: [zone]", extra) + "  # the logsum\n"
    (models / "workplace_location.yaml").write_text(
        text.replace("availability:", "  - 0.1 * logsum.mode\navailability:")
    )
    cg = choicegraph.open(proj)
    cg.simulate()
    p = cg.view("persons")
    there = (p["workplace_zone_id"] == 5).to_numpy()
    assert 0 < there.sum() < len(p)
    assert np.allclose(p["reach"].to_numpy(), np.log1p(np.exp(1.5 * there * p["seg"].to_numpy())))


def test_simulation_needs_micro(tmp_path):
    cg = choicegraph.open(make(tmp_path, "method: simulation"))
    with pytest.raises(SpecError, match="micro"):
        cg.simulate(mode="fractional")


def test_a_method_needs_a_supply_to_fit(tmp_path):
    proj = make(tmp_path, "method: ctramp")
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    spec.write_text(spec.read_text().replace("  segment: chooser.seg\n  supply: " + TARGET + "\n", ""))
    with pytest.raises(SpecError, match="shadow_pricing: needs a mapping with 'supply'"):
        choicegraph.open(proj).simulate()


def test_null_in_steps_runs_without_shadow_prices(tmp_path):
    proj = make(tmp_path / "off", "method: ctramp")
    with (proj / "project.yaml").open("a") as f:
        f.write("steps:\n  work.workplace_location: {shadow_pricing: null}\n")
    off, cg = counts(proj)
    plain, _ = counts(make(tmp_path / "plain"))
    assert (off == plain).all() and cg.results["workplace_location"].shadow is None


def test_target_formula_reads_parameters_by_segment():
    """A target may read the segment's parameters, as an ActivitySim size term does."""
    from choicegraph.data import DataContext
    from choicegraph.engine import compile_model
    from choicegraph.spec import parse_spec

    spec = parse_spec(
        {
            "model": "w",
            "unit": "persons",
            "alternatives_from": "zones",
            "shadow_pricing": {"segment": "chooser.seg", "supply": "p.size[chooser.seg] * dest.jobs1"},
            "alternatives": ["zone"],
            "utilities": ["log(1 + dest.jobs1)"],
        }
    )
    coefs = pl.DataFrame({"name": ["size", "size"], "index": ["1", "2"], "value": [1.0, 0.5]})
    zones = pl.DataFrame({"zone_id": [1, 2, 3], "jobs1": [10.0, 20.0, 30.0]})
    persons = pl.DataFrame({"person_id": [1, 2, 3], "seg": [2, 1, 2]})
    ctx = DataContext(
        {"zones": zones, "persons": persons}, {"zones": "zone_id", "persons": "person_id"}, {}, None, "zones"
    )
    bound = compile_model(spec, coefs).bind(ctx)
    np.testing.assert_allclose(bound.shadow_supply_rows(("1", "2", "3")), [[10, 20, 30], [5, 10, 15], [0, 0, 0]])


# ---------------------------------------------------------------- saved prices, samples
def shadow(cg):
    return cg.results["workplace_location"].shadow


def in_a_loop(proj, n):
    """The location step alone in a loop: nothing it reads changes between iterations."""
    path = proj / "project.yaml"
    path.write_text(
        path.read_text().replace(
            "run: [work]\n", f"run:\n  - loop: {{name: again, max_iterations: {n}, steps: [work]}}\n"
        )
    )
    return proj


def more_jobs(proj, times):
    """The same workers, with every target multiplied: the workers are a sample."""
    text = (proj / "data.py").read_text()
    text = text.replace(
        '"pull": [0, 0, 0, 0, 1]}))',
        f'"pull": [0, 0, 0, 0, 1]}}).with_columns(pl.col("jobs1", "jobs2") * {times}))',
    )
    (proj / "data.py").write_text(text)
    return proj


# daysim's own tolerance is 10% by default, looser than the fit's 5%, so it can stop short of it
SOLVE = "method: {}, max_iterations: 15, daysim_percent_tolerance: 1{}"


@pytest.mark.parametrize("method", ["ctramp", "daysim"])
def test_a_loop_starts_from_the_iteration_before(tmp_path, method):
    once, cold = counts(make(tmp_path / "once", SOLVE.format(method, "")))
    assert shadow(cold)["converged"].all() and shadow(cold)["iterations"][0] > 1
    again, warm = counts(in_a_loop(make(tmp_path / "loop", SOLVE.format(method, "")), 3))
    assert shadow(warm)["iterations"].unique().to_list() == [1]  # the prices fit from the start
    assert shadow(warm)["value"].equals(shadow(cold)["value"])
    assert (again == once).all()


def test_the_simulation_method_gives_the_same_choices_in_every_loop_iteration(tmp_path):
    solve = "method: simulation, max_iterations: 10, target_threshold: 0"
    once, _ = counts(make(tmp_path / "once", solve))
    again, _ = counts(in_a_loop(make(tmp_path / "loop", solve), 2))
    assert (again == once).all()


@pytest.mark.parametrize("method", ["ctramp", "daysim"])
def test_a_run_starts_from_a_saved_run(tmp_path, method):
    proj = make(tmp_path, SOLVE.format(method, ""))
    _, base = counts(proj)
    base.save(tmp_path / "runs" / "base")
    cg = choicegraph.open(proj, options={"shadow_prices": "runs/base"})  # relative to the project
    cg.simulate()
    assert shadow(cg)["iterations"][0] == 1 < shadow(base)["iterations"][0]
    assert cg.view("persons").equals(base.view("persons"))


def test_a_run_without_its_world_still_keeps_its_prices(tmp_path):
    proj = make(tmp_path, SOLVE.format("ctramp", ""))
    base = choicegraph.open(proj, options={"save.state": False})
    base.simulate()
    folder = base.save(tmp_path / "runs" / "base")
    assert not (folder / "state" / "world").exists()
    assert (folder / "state" / "shadow_prices" / "workplace_location.parquet").exists()


def test_saved_prices_for_some_zones_and_segments(tmp_path):
    proj = make(tmp_path, SOLVE.format("ctramp", ", max_iterations_saved: 1"))
    _, base = counts(proj)
    folder = base.save(tmp_path / "runs" / "base")
    path = folder / "state" / "shadow_prices" / "workplace_location.parquet"
    pl.read_parquet(path).filter((pl.col("segment") == "1") & (pl.col("zone") != 5)).write_parquet(path)
    cg = choicegraph.open(proj, options={"shadow_prices": str(folder)})
    cg.simulate()
    value, saved = shadow(cg)["value"].to_numpy().reshape(2, 5), shadow(base)["value"].to_numpy().reshape(2, 5)
    assert np.allclose(value[0, :4], saved[0, :4]) and value[0, 4] == 1 and (value[1] == 1).all()
    assert shadow(cg)["iterations"][0] == 1  # max_iterations_saved


def test_prices_that_cannot_be_used_are_refused(tmp_path):
    proj = make(tmp_path, SOLVE.format("ctramp", ""))
    with pytest.raises(DataError, match="names runs/none"):
        choicegraph.open(proj, options={"shadow_prices": "runs/none"}).simulate()
    counts(proj)[1].save(tmp_path / "runs" / "base")
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    spec.write_text(spec.read_text().replace("ctramp", "daysim"))
    with pytest.raises(DataError, match="holds prices of the method ctramp"):
        choicegraph.open(proj, options={"shadow_prices": "runs/base"}).simulate()
    spec.write_text(spec.read_text().replace("method: daysim", "method: simulation"))
    with pytest.warns(UserWarning, match="starts afresh"):
        choicegraph.open(proj, options={"shadow_prices": "runs/base"}).simulate()


@pytest.mark.parametrize("method", ["ctramp", "daysim"])
def test_a_sample_of_the_workers_fits_the_scaled_targets(tmp_path, method):
    got, cg = counts(more_jobs(make(tmp_path / "a", SOLVE.format(method, "")), 20))
    assert np.all(np.abs(got - TARGETS) <= 4 * np.sqrt(TARGETS) + 5), got
    assert np.allclose(shadow(cg)["target"].to_numpy().reshape(2, 5).sum(axis=1), [600, 400])
    # as ActivitySim without SCALE_SIZE_TABLE: a sample never reaches the full targets
    _, plain = counts(more_jobs(make(tmp_path / "b", SOLVE.format(method, ", scale_targets: false")), 20))
    assert not shadow(plain)["converged"].any()


# ---------------------------------------------------------------- method: eet
def _with_eet(proj):
    (proj / "project.yaml").write_text((proj / "project.yaml").read_text() + "method: eet\n")
    return proj


@pytest.mark.slow
@pytest.mark.parametrize("method", ["ctramp", "simulation"])
def test_error_terms_with_shadow_prices_log_each_final_choices_margin(tmp_path, method):
    solve = f"method: {method}, max_iterations: 3, target_threshold: 0"
    _, cg = counts(_with_eet(make(tmp_path, solve)))
    log = cg.log.frame.filter(pl.col("model") == "workplace_location").sort("key")
    assert log.height == 1000 and log["margin"].null_count() == 0 and (log["margin"] > 0).all()
    # in chunks: the same choices and the same margins
    small = _with_eet(make(tmp_path / "chunked", solve))
    (small / "local.yaml").write_text("chunk_mb: 0.0005\n")
    _, chunked = counts(small)
    assert chunked.log.frame.filter(pl.col("model") == "workplace_location").sort("key").equals(log)
    # saved and read back
    cg.save(tmp_path / "saved")
    back = choicegraph.load(tmp_path / "saved").log.frame.filter(pl.col("model") == "workplace_location")
    assert back.sort("key").select("key", "option", "margin").equals(log.select("key", "option", "margin"))


def test_a_chooser_who_chose_again_takes_the_new_choices_margin():
    def res(keys, options, margin):
        n = len(keys)
        one = np.ones(n)
        return ChoiceResult("m", "persons", np.array(keys), np.array(options), one, one, one, "micro", margin=margin)

    merged = merge_results(
        res([1, 2, 3], [10, 20, 30], np.array([0.1, 0.2, 0.3])), res([3, 1], [31, 11], np.array([3.0, 1.0]))
    )
    assert merged.options.tolist() == [11, 20, 31] and merged.margin.tolist() == [1.0, 0.2, 3.0]
    plain = merge_results(res([1, 2], [10, 20], None), res([2], [21], None))  # Monte Carlo: no margin
    assert plain.margin is None
