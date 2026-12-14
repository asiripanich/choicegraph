"""The location kind's shadow pricing (ActivitySim's ctramp, daysim and simulation
methods) on a tiny project: 1000 workers in two segments, five zones, and a pull
toward zone 5 that the targets don't share."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.choice import ChoiceResult
from choicegraph.core.graph import describe
from choicegraph.extensions.activitysim.location import _merge
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [jobs1, jobs2, pull]}
  persons:
    key: person_id
    attrs: [seg]
    links:
      work_zone: {to: zones}
"""

DATA = """
import polars as pl

def build(world, year, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4, 5],
        "jobs1": [100.0, 150.0, 200.0, 50.0, 100.0], "jobs2": [40.0, 60.0, 100.0, 150.0, 50.0],
        "pull": [0, 0, 0, 0, 1]}), year)
    n = 1000
    world.add("persons", pl.DataFrame({"person_id": list(range(1, n + 1)),
        "seg": [1] * 600 + [2] * 400}), year)
"""

TARGET = "where(chooser.seg == 1, dest.jobs1, dest.jobs2)"

SPEC = f"""
model: workplace_location
unit: persons
alternatives_from: zones
coefficients: workplace_location.csv
sample: {{size: 4, spec: workplace_location_sample.yaml}}
shadow_price:
  segment: chooser.seg
  target: {TARGET}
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


def make(tmp_path, with_=None):
    pkg = tmp_path / "packages" / "work"
    (pkg / "models").mkdir(parents=True)
    run = "{base: [work]}"
    (tmp_path / "project.yaml").write_text(
        f"packages: [work]\nbase_year: 2025\nseed: 3\ndata: data.py:build\nrun: {run}\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "workplace_location.yaml").write_text(SPEC)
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
    p = cg.view("persons", 2025)
    got = p.group_by("seg", "work_zone").len().sort("seg", "work_zone")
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
    proj = make(tmp_path, f"{{shadow_pricing: {{method: {method}, max_iterations: 15}}}}")
    got, cg = counts(proj)
    # the pull toward zone 5 is priced away: within sampling noise of each target
    assert np.all(np.abs(got - TARGETS) <= 4 * np.sqrt(TARGETS) + 5), got
    reasons = cg.log.view("workplace_location", year=2025, name="zone")
    assert reasons.height == 1000


def test_simulation_moves_choosers_out_of_zones_over_their_share(tmp_path):
    proj = make(tmp_path, "{shadow_pricing: {method: simulation, max_iterations: 10, target_threshold: 0}}")
    got, _ = counts(proj)
    share, want = got / got.sum(axis=1, keepdims=True), TARGETS / TARGETS.sum(axis=1, keepdims=True)
    # zone 5 closes once over its share; the rest fill toward theirs
    assert np.all(share[:, 4] <= want[:, 4] * 1.25), share
    plain, _ = counts(make(tmp_path / "plain"))
    assert got[:, 4].sum() < plain[:, 4].sum() / 2


@pytest.mark.parametrize("method", ["ctramp", "daysim", "simulation"])
def test_no_choosers_is_not_an_error(tmp_path, method):
    """A small sample can have no one to choose (no workers), so no segments either."""
    proj = make(tmp_path, f"{{shadow_pricing: {{method: {method}}}}}")
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    spec.write_text(spec.read_text().replace("unit: persons\n", "unit: persons\nfilter: chooser.seg > 2\n"))
    cg = choicegraph.open(proj)
    cg.simulate()
    assert cg.view("persons", 2025)["work_zone"].null_count() == 1000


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
    "with_, msg",
    [
        ("{shadow_pricing: {method: fancy}}", "one of"),
        ("{shadow_pricing: {tolerance: 1}}", "unknown"),
        ("{other: 1}", "shadow_pricing: and keep: only"),
        ("{keep: {reach: mode}}", "not one of the spec's logsums"),
        ("{shadow_pricing: {damping: 2}}", "damping"),
    ],
)
def test_option_errors(tmp_path, with_, msg):
    cg = choicegraph.open(make(tmp_path, with_))
    with pytest.raises(SpecError, match=msg):
        cg.simulate()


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
    proj = make(tmp_path, "{shadow_pricing: {method: simulation}, keep: {reach: mode}}")
    models = proj / "packages" / "work" / "models"
    (models / "mode.yaml").write_text(MODE)
    extra = "logsums: {mode: mode.yaml}\nprepare: {derived: {home: 1, destination: 1}}\nalternatives: [zone]"
    text = SPEC.replace("alternatives: [zone]", extra) + "  # the logsum\n"
    (models / "workplace_location.yaml").write_text(
        text.replace("availability:", "  - 0.1 * logsum.mode\navailability:")
    )
    cg = choicegraph.open(proj)
    cg.simulate()
    p = cg.view("persons", 2025)
    there = (p["work_zone"] == 5).to_numpy()
    assert 0 < there.sum() < len(p)
    assert np.allclose(p["reach"].to_numpy(), np.log1p(np.exp(1.5 * there * p["seg"].to_numpy())))


def test_simulation_needs_micro(tmp_path):
    cg = choicegraph.open(make(tmp_path, "{shadow_pricing: {method: simulation}}"))
    with pytest.raises(SpecError, match="micro"):
        cg.simulate(mode="fractional")


def test_needs_a_shadow_price_block(tmp_path):
    proj = make(tmp_path, "{shadow_pricing: {method: ctramp}}")
    spec = proj / "packages" / "work" / "models" / "workplace_location.yaml"
    text = spec.read_text().replace("shadow_price:\n  segment: chooser.seg\n  target: " + TARGET + "\n", "")
    spec.write_text(text)
    with pytest.raises(SpecError, match="shadow_price block"):
        choicegraph.open(proj).simulate()


def test_target_formula_reads_parameters_by_segment():
    """A target may read the segment's parameters, as an ActivitySim size term does."""
    from choicegraph import DataContext, compile_model, parse_spec

    spec = parse_spec(
        {
            "model": "w",
            "unit": "persons",
            "alternatives_from": "zones",
            "shadow_price": {"segment": "chooser.seg", "target": "p.size[chooser.seg] * dest.jobs1"},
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
    np.testing.assert_allclose(bound.shadow_target_rows(("1", "2", "3")), [[10, 20, 30], [5, 10, 15], [0, 0, 0]])


# ---------------------------------------------------------------- method: eet
def _with_eet(proj):
    (proj / "project.yaml").write_text((proj / "project.yaml").read_text() + "method: eet\n")
    return proj


@pytest.mark.slow
@pytest.mark.parametrize("method", ["ctramp", "simulation"])
def test_error_terms_with_shadow_prices_log_each_final_choices_margin(tmp_path, method):
    with_ = f"{{shadow_pricing: {{method: {method}, max_iterations: 3, target_threshold: 0}}}}"
    _, cg = counts(_with_eet(make(tmp_path, with_)))
    log = cg.log.frame.filter(pl.col("model") == "workplace_location").sort("key")
    assert log.height == 1000 and log["margin"].null_count() == 0 and (log["margin"] > 0).all()
    # in chunks: the same choices and the same margins
    small = _with_eet(make(tmp_path / "chunked", with_))
    (small / "project.yaml").write_text((small / "project.yaml").read_text() + "chunk_mb: 0.0005\n")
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

    merged = _merge(
        res([1, 2, 3], [10, 20, 30], np.array([0.1, 0.2, 0.3])), res([3, 1], [31, 11], np.array([3.0, 1.0]))
    )
    assert merged.options.tolist() == [11, 20, 31] and merged.margin.tolist() == [1.0, 0.2, 3.0]
    plain = _merge(res([1, 2], [10, 20], None), res([2], [21], None))  # Monte Carlo: no margin
    assert plain.margin is None
