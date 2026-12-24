"""Compiled logsums (logsum_plan, logsum_numba): a mode model's logsum for every chooser
and zone from one generated kernel, the same as the NumPy engine gives.

The quick tests run the generated source as plain Python, which needs no compiling and
uses numpy's own exp and log, so they ask for the engine's numbers exactly. The slow
tests compile it with Numba."""

import ast
import stat
import sys
import types

import numpy as np
import polars as pl
import pytest


from choicegraph.engine import compile_model
from choicegraph.rng import RandomStreams
from choicegraph.spec import parse_spec
from choicegraph.spec_files import load_spec
from choicegraph import _cache, engine, kernel_report, kernel_runtime, logsum_numba, logsum_plan
from choicegraph.data import DataContext, Skims
from choicegraph.spec_tree import Ref
from choicegraph.kernel_plan import Leg, NotPlanned
from choicegraph.logsum_plan import LogsumInputs, plan_logsums, varies_for
from choicegraph.no_alternative import BlankUtilities, NoAlternative
from toy_data import SPECS, build_context

OD = {
    "orig": "chooser.home_zone",
    "dest": "chooser.dest_zone",
    "period": "chooser.period",
    "back_period": "chooser.back_period",
}


def _plain(text, function="compute"):
    """The kernel source as a Python function, with nothing compiled."""
    fake = types.ModuleType("numba")
    fake.njit = lambda **options: lambda function: function
    real, sys.modules["numba"] = sys.modules["numba"], fake
    try:
        scope: dict = {}
        exec(compile(text, "<kernel>", "exec"), scope)
    finally:
        sys.modules["numba"] = real
    return scope[function]


@pytest.fixture
def plain(monkeypatch):
    """Kernels run as plain Python, for any number of pairs."""
    monkeypatch.setattr(kernel_runtime, "_load", _plain)
    monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", 0)


@pytest.fixture(scope="module")
def ctx():
    base = build_context(n_tours=120)
    zone_ids = base.skims.zone_ids
    mats = dict(base.skims._m)
    rng = np.random.default_rng(5)
    for period in ("AM", "IP"):
        mats[("asym", period)] = rng.uniform(1, 30, (len(zone_ids), len(zone_ids)))
    tours = base.table("tours").with_columns(
        back_period=pl.Series(rng.choice(["AM", "IP"], base.table("tours").height)).cast(pl.Categorical),
        x=pl.Series(rng.uniform(-2, 2, base.table("tours").height)),
    )
    return DataContext({**base.tables, "tours": tours}, base.ids, base.relations, Skims(zone_ids, mats), base.zones)


def _every_pair(ctx, n):
    zone_ids = ctx.table("zones")["zone_id"].to_numpy()[::-1].copy()  # not the skims' order
    pair = np.arange(n * len(zone_ids))
    return zone_ids, pair // len(zone_ids), pair % len(zone_ids)


def _by_numpy(model, ctx, tours, zone_ids, row, zone):
    pairs = tours[row].with_columns(pl.Series("dest_zone", zone_ids[zone]))
    return model.bind(ctx, pairs, apply_filter=False).logsums()


def _from_numpy(model, ctx, tours, zone_ids, row, zone):
    """The logsum of each pair (choosers[row[q]], zone_ids[zone[q]]) as the pair's origin."""
    pairs = tours[row].with_columns(pl.Series("home_zone", zone_ids[zone]))
    return model.bind(ctx, pairs, apply_filter=False).logsums()


A_Z = {"alternatives": ["a", "z"], "attributes": {"a": {"is_a": 1}, "z": {"is_z": 1}}}  # a term for one: is_a * ...


def _model(utilities, coefficients=None, **extra):
    spec = parse_spec({"model": "m", "unit": "tours", "od": OD, "utilities": utilities, **extra})
    return compile_model(spec, {"b": 0.1} if coefficients is None else coefficients)


# ---------------------------------------------------------------- the plan
def test_plan_sorts_values_by_what_they_vary_with():
    plan = plan_logsums(load_spec(SPECS / "tour_mode.yaml"))
    assert [(leg.name, leg.frm, leg.to, leg.period) for leg in plan.legs] == [
        (name, "orig", "alt", "period") for name in ("car_time", "car_cost", "dist", "pt_ivt", "pt_fare", "pt_wait")
    ]
    assert len(plan.zones) == 1  # dest.parking_cost
    assert [m for m, _ in plan.root] == ["alt", "alt", "nest"]  # pt and walk, then the car nest
    assert [str(r) for r in plan.index_refs] == ["chooser.purpose"]


def test_plan_keeps_the_four_legs_apart():
    m = _model(["is_a * p.b * (od.asym + do.asym + od_back.asym + do_out.asym)"], **A_Z)
    ways = [("orig", "alt", "period"), ("alt", "orig", "back_period"), ("orig", "alt", "back_period")]
    assert plan_logsums(m.spec).legs == [Leg("asym", *way) for way in (*ways, ("alt", "orig", "period"))]


@pytest.mark.parametrize(
    "spec, why",
    [
        (
            {"alternatives_from": "zones", "alternatives": ["zone"], "utilities": ["p.b * od.dist"]},
            "named alternatives",
        ),
        ({"alternatives": ["a", "z"], "utilities": ["p.b * dp.dist"], "od": {**OD, "primary": "chooser.x"}}, "dp.dist"),
        (
            {"alternatives": ["a", "z"], "utilities": ["p.b * where(od.dist > 1, chooser.purpose == 'work', 'x')"]},
            "text",
        ),
    ],
)
def test_what_a_plan_does_not_cover(spec, why):
    with pytest.raises(NotPlanned, match=why):
        plan_logsums(parse_spec({"model": "m", "unit": "tours", "od": OD, **spec}))


def test_source_is_the_same_each_time_and_names_no_data():
    plan = plan_logsums(load_spec(SPECS / "tour_mode.yaml"))
    text = logsum_numba.source(plan)
    assert text == logsum_numba.source(plan_logsums(load_spec(SPECS / "tour_mode.yaml")))
    assert "cache=True" in text and "nogil=True" in text
    assert not [a for a in load_spec(SPECS / "tour_mode.yaml").alternative_names if a in text]  # nor what is chosen
    assert text.count("_nrt=False") == text.count("@njit")  # no function counts references to its arrays


def test_source_is_built_to_compile_quickly():
    """Numba and LLVM take far longer over one large function, and over a name assigned
    in several blocks, than over small functions of names assigned once (step A6)."""
    plan = plan_logsums(load_spec(SPECS / "tour_mode.yaml"))
    tree = ast.parse(logsum_numba.source(plan))
    functions = {f.name: f for f in tree.body if isinstance(f, ast.FunctionDef)}
    assert [n for n in functions if n.startswith("alt")] == [f"alt{j}" for j in range(len(plan.alternatives))]
    for function in functions.values():
        names = [
            t.id
            for node in ast.walk(function)
            if isinstance(node, ast.Assign)
            for t in node.targets
            if isinstance(t, ast.Name)
        ]
        assert len(names) == len(set(names)), f"{function.name} assigns a name twice"
    # a comparison or a flag is a number made without branching
    flags = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.IfExp)
        and isinstance(node.body, ast.Constant)
        and isinstance(node.orelse, ast.Constant)
        and (node.body.value, node.orelse.value) == (1.0, 0.0)
    ]
    assert not flags


# ---------------------------------------------------------------- against the engine
def test_kernel_gives_the_engines_logsums(ctx, plain):
    """A nested logit with coefficients by purpose, related tables, zone columns and
    periods that differ by tour."""
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    got = mode.kernel_logsums(ctx, tours, row, zone_ids, zone)
    want = _by_numpy(mode, ctx, tours, zone_ids, row, zone)
    assert np.array_equal(got, want)


def test_kernel_gives_the_engines_logsums_from_each_zone(ctx, plain):
    """With the origin varying (a trip's return leg: from each drawn zone to the tour's end),
    zones are origins, the chooser's own zone is the destination, and the legs swap."""
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    got = mode.kernel_logsums(ctx, tours, row, zone_ids, zone, varies="orig")
    assert np.array_equal(got, _from_numpy(mode, ctx, tours, zone_ids, row, zone))
    assert not np.array_equal(got, mode.kernel_logsums(ctx, tours, row, zone_ids, zone))  # not the same pairs


def test_every_leg_and_zone_value_swaps_with_the_origin_varying(ctx, plain):
    m = _model(
        [
            "is_a * p.b * (od.asym + 2 * do.asym + 3 * od_back.asym + 4 * do_out.asym)",
            "is_z * p.b * (orig.parking_cost + 0.1 * dest.jobs / 1000 + chooser.x) * od.dist",
        ],
        **A_Z,
    )
    plan = plan_logsums(m.spec, "orig")
    assert plan.varies == "orig" and plan_logsums(m.spec).varies == "dest"
    assert {(leg.frm, leg.to) for leg in plan.legs} == {("alt", "orig"), ("orig", "alt")}
    assert {(leg.name, leg.frm, leg.to) for leg in plan.legs if leg.name == "dist"} == {("dist", "alt", "orig")}
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    got = m.kernel_logsums(ctx, tours, row, zone_ids, zone, varies="orig")
    assert np.array_equal(got, _from_numpy(m, ctx, tours, zone_ids, row, zone))


def test_a_leg_fixed_to_a_period_reads_that_period_whatever_the_choosers_periods_are(ctx, plain):
    """od.asym__IP: the skim at IP for every chooser, in the plan's legs and in the kernel's matrices."""
    m = _model(
        [
            "is_a * p.b * (od.asym__IP + do.asym__AM - od_back.dist__AM)",
            "is_z * p.b * (od.asym__IP + od.asym)",
        ],
        **A_Z,
    )
    plan = plan_logsums(m.spec)
    assert {(leg.name, leg.pinned) for leg in plan.legs} == {
        ("asym", "IP"),
        ("asym", "AM"),
        ("dist", "AM"),
        ("asym", None),
    }
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    got = m.kernel_logsums(ctx, tours, row, zone_ids, zone)
    assert np.array_equal(got, _by_numpy(m, ctx, tours, zone_ids, row, zone))
    pinned_only = _model(["is_a * p.b * (od.asym__IP + do.asym__AM)", "is_z * p.b * od.dist__IP"], **A_Z)
    got = pinned_only.kernel_logsums(ctx, tours, row, zone_ids, zone)
    assert np.array_equal(got, _by_numpy(pinned_only, ctx, tours, zone_ids, row, zone))


def test_a_logsum_from_each_zone_needs_the_origin_in_a_chooser_column():
    m = _model(["is_a * p.b * od.dist"], od={**OD, "orig": "hh.home_zone"}, **A_Z)
    with pytest.raises(NotPlanned, match="od.orig is not a chooser column"):
        plan_logsums(m.spec, "orig")


def test_which_logsum_inputs_take_the_zone_as_the_origin():
    m = _model(["is_a * p.b * od.dist"], **A_Z)
    zone = Ref("alt", "zone_id")
    assert varies_for(m.spec, {"home_zone": zone}) == "orig"
    assert varies_for(m.spec, {"home_zone": zone}, "zone_id") == "orig"
    assert varies_for(m.spec, {"home_zone": zone}, "other") is None  # not the zone's id
    assert varies_for(m.spec, {"dest_zone": zone}) is None  # the destination: the usual kernel
    assert varies_for(m.spec, {"home_zone": zone, "period": Ref("alt", "period")}) is None
    assert varies_for(m.spec, {}) is None


def test_every_operation_reads_as_the_engine_reads_it(ctx, plain, monkeypatch):
    monkeypatch.setattr("choicegraph.engine.BLANK_STOPS", False)  # one of them divides by zero
    m = _model(
        [
            "is_a * p.b * where(od.asym > 10 and not (do.asym < 5 or chooser.x > 1), od.dist, -do.dist)",
            "is_a * p.b * min(od.asym, do.asym, 12, chooser.x * od.dist)",
            "is_a * p.b * max(od.dist - 3, 0) ** 2",
            "is_a * p.b * clip(od.asym - do.asym, -4, chooser.x + 5)",
            "is_a * p.b * abs(od.asym - 15) / (1 + sqrt(do.asym))",
            "is_a * p.b * log(1 + od.dist * dest.jobs / 1000)",
            "is_a * p.b * exp(-od.dist / 10) * (2 < od.dist <= 9)",
            "is_a * p.b * boxcox(od.asym, 0.5)",
            "is_a * p.b * boxcox(do.asym, 0)",
            "is_a * p.b * (dest.is_cbd in [1, 3]) * (dest.is_cbd not in [0]) * od.dist",
            "is_a * p.b * ((od.dist != do.dist) + (od.dist == od_back.dist) + (od.asym >= do_out.asym))",
            "is_a * p.b * od.dist / (dest.is_cbd * chooser.x)",  # a division by zero: inf or nan, as in numpy
            "is_z * p.b * dest.parking_cost * hh.income_k",
        ],
        **A_Z,
    )
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    got = m.kernel_logsums(ctx, tours, row, zone_ids, zone)
    with np.errstate(all="ignore"):
        want = _by_numpy(m, ctx, tours, zone_ids, row, zone)
    assert np.array_equal(got, want, equal_nan=True)
    assert np.isfinite(want).sum() > len(want) // 2


def test_nests_of_eight_or_more_add_up_in_numpys_order(ctx, plain):
    """numpy's sum adds eight or more numbers in pairs; the kernel adds them the same way."""
    names = [f"a{k}" for k in range(19)]
    utilities = ["p.b * od.asym * k"]
    own = {"alternatives": names, "attributes": {name: {"k": 1 + k / 7} for k, name in enumerate(names)}}
    scale = pl.DataFrame({"name": ["b", "mu"], "index": ["*", "big"], "value": [0.37, 0.6]})
    nested = _model(utilities, scale, nests={"big": names[:11], "root": ["big", *names[11:]]}, **own)
    flat = _model(utilities, {"b": 0.37}, **own)
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    for m in (nested, flat):
        got = m.kernel_logsums(ctx, tours, row, zone_ids, zone)
        assert np.array_equal(got, _by_numpy(m, ctx, tours, zone_ids, row, zone))


def _both_stop(kind, m, ctx, tours):
    """The errors the kernel and NumPy raise for every pair of tour and zone, checked to say the same."""
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    with pytest.raises(kind) as kernel:
        m.kernel_logsums(ctx, tours, row, zone_ids, zone)
    with pytest.raises(kind) as numpy_:
        _by_numpy(m, ctx, tours, zone_ids, row, zone)
    assert kernel.type is numpy_.type and kernel.value.rows.equals(numpy_.value.rows)
    assert kernel.value.ids.tolist() == np.unique(numpy_.value.ids).tolist()  # NumPy names a tour once for each zone
    return str(kernel.value)


@pytest.mark.filterwarnings("ignore:divide by zero")  # the plain kernel's log of no alternatives
def test_a_chooser_with_no_alternative_is_reported(ctx, plain):
    m = _model(
        ["is_a * p.b * od.dist", "is_z * p.b * do.dist"], availability={"a": "od.dist < 0", "z": "chooser.x > 9"}, **A_Z
    )
    text = _both_stop(NoAlternative, m, ctx, ctx.table("tours"))
    assert "m: 120 choosers have no available alternative, e.g. ids" in text and "od.dist < 0 (a) leaves 1 of 2" in text


@pytest.mark.filterwarnings("ignore:divide by zero")
@pytest.mark.filterwarnings("ignore:invalid value")
def test_a_blank_utility_is_reported_before_a_chooser_with_no_alternative(ctx, plain):
    m = _model(["is_a * p.b * log(chooser.x)", "is_z * p.b * do.dist"], availability={"z": "chooser.x > 9"}, **A_Z)
    tours = ctx.table("tours").with_columns(x=pl.Series([0.0, -1.0, 1.0] * 40))
    assert "m: 40 choosers have blank utilities" in _both_stop(BlankUtilities, m, ctx, tours)


@pytest.mark.filterwarnings("ignore:invalid value")
def test_blank_utilities_are_reported_with_the_term(ctx, plain):
    """A term that is NaN for an available alternative is a stop, not a logsum of nothing."""
    m = _model(["is_a * p.b * od.dist", "is_z * p.b * log(chooser.x)"], **A_Z)  # log of a negative x
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    blank = int((tours["x"] <= 0).sum())
    assert blank
    with pytest.raises(BlankUtilities, match=rf"m: {blank} choosers have blank utilities \(NaN\)") as e:
        m.kernel_logsums(ctx, tours, row, zone_ids, zone)
    assert "b * log(chooser.x) (z) is NaN for" in str(e.value) or "reads tours.x" in str(e.value)


def test_a_model_without_a_plan_has_no_kernel(ctx, plain):
    m = _model(["is_a * p.b * dp.dist"], od={**OD, "primary": "chooser.home_zone"}, **A_Z)
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    assert m.kernel_logsums(ctx, tours, row, zone_ids, zone) is None


def test_destination_model_reads_the_kernels_logsums(ctx, plain, monkeypatch):
    """The engine's destination x mode logsums, with and without a sample of zones."""
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    dest = compile_model(load_spec(SPECS / "work_destination.yaml"), submodels={"tour_mode": mode})
    tours = ctx.table("tours").filter(pl.col("purpose") == "work")
    rng = np.random.default_rng(2)
    picks = (rng.integers(0, 3, (tours.height, 8)), np.full((tours.height, 8), 1 / 8))
    sampled = compile_model(
        parse_spec(
            {
                "model": "sampled",
                "unit": "tours",
                "alternatives_from": "zones",
                "od": {"orig": "chooser.home_zone", "period": "chooser.period"},
                "alternatives": ["zone"],
                "utilities": ["p.b * logsum.tour_mode", "dest.log_jobs"],
                "sample": {"size": 3, "spec": "none.yaml"},
            }
        ),
        {"b": 0.5},
        submodels={"tour_mode": mode},
    )
    computed = {}
    for name, pairs in (("kernel", 0), ("numpy", 10**9)):
        monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", pairs)
        with np.errstate(all="ignore"):
            computed[name] = (
                dest.bind(ctx, tours).utilities(),
                sampled.bind(ctx, tours, picks=picks).utilities(),
            )
    assert np.array_equal(computed["kernel"][0], computed["numpy"][0])
    assert np.array_equal(computed["kernel"][1], computed["numpy"][1])


def test_a_sample_computes_a_logsum_from_each_drawn_zone_in_the_kernel(ctx, plain, monkeypatch):
    """logsum_inputs: {tour_mode: {home_zone: alt.zone_id}} (a trip's return leg): the
    sub-model's kernel with the origin varying, the same logsums as one row per pair."""
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    tours = ctx.table("tours")
    rng = np.random.default_rng(3)
    picks = (rng.integers(0, 3, (tours.height, 8)), np.full((tours.height, 8), 1 / 8))
    spec = {
        "model": "sampled",
        "unit": "tours",
        "alternatives_from": "zones",
        "od": {"orig": "chooser.home_zone", "period": "chooser.period"},
        "alternatives": ["zone"],
        "utilities": ["p.b * logsum.tour_mode", "dest.log_jobs"],
        "sample": {"size": 3, "spec": "none.yaml"},
        "logsum_inputs": {"tour_mode": {"home_zone": "alt.zone_id"}},
    }
    sampled = compile_model(parse_spec(spec), {"b": 0.5}, submodels={"tour_mode": mode})
    got = {}
    for name, pairs in (("kernel", 0), ("numpy", 10**9)):
        monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", pairs)
        with kernel_report.collecting() as report, np.errstate(all="ignore"):
            got[name] = sampled.bind(ctx, tours, picks=picks).utilities(), report
    assert np.array_equal(got["kernel"][0], got["numpy"][0])
    assert got["kernel"][1].kernel.get("tour_mode", 0) > 0 and "tour_mode" not in got["kernel"][1].numpy
    assert got["numpy"][1].numpy.get("tour_mode", 0) > 0 and "tour_mode" not in got["numpy"][1].kernel
    assert set(mode.__dict__["_logsum_kernels"]) == {"orig"}  # the origin kernel, none for the destination


# ---------------------------------------------------------------- rows with their own destination
def _own_ends(ctx, monkeypatch, mode, kernel_rows, require=False):
    """The rows a model with logsum_inputs: hands to _logsums_in_blocks, computed both ways."""
    dest = compile_model(load_spec(SPECS / "work_destination.yaml"), submodels={"tour_mode": mode})
    tours = ctx.table("tours")
    rng = np.random.default_rng(7)
    n = 3 * tours.height  # every tour three times, each with a destination, period and origin of its own
    zones = ctx.table("zones")["zone_id"].to_numpy()
    rows = pl.concat([tours] * 3).with_columns(
        dest_zone=pl.Series(rng.choice(zones, n)),
        home_zone=pl.Series(rng.choice(zones, n)),
        period=pl.Series(rng.choice(["AM", "IP"], n)).cast(pl.Categorical),
        back_period=pl.Series(rng.choice(["AM", "IP"], n)).cast(pl.Categorical),
    )
    bound = dest.bind(ctx, tours)
    monkeypatch.setattr(engine, "KERNEL_ROWS", kernel_rows)
    got = {}
    for name, pairs in (("kernel", 0), ("numpy", 10**9)):
        monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", pairs)
        with kernel_report.collecting(require) as report:
            got[name] = bound._logsums_in_blocks(mode, n, lambda s: rows[s], unit="tours"), report
    return got, n


def test_rows_with_their_own_ends_compute_in_the_kernel(ctx, plain, monkeypatch):
    """Varying origins, destinations and periods: the kernel's logsums are NumPy's."""
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    got, n = _own_ends(ctx, monkeypatch, mode, kernel_rows=100)  # several blocks, the last one short
    (kernel, by_kernel), (numpy, by_numpy) = got["kernel"], got["numpy"]
    np.testing.assert_allclose(kernel, numpy, rtol=1e-12)
    assert by_kernel.kernel == {"tour_mode": n} and not by_kernel.numpy
    assert by_numpy.numpy == {"tour_mode": n} and not by_numpy.kernel


def test_rows_fall_back_to_numpy_when_the_plan_refuses(ctx, plain, monkeypatch):
    """No kernel for the model: every row has its utilities computed in NumPy, the refusal is noted, and
    kernels=require turns it into an error."""
    refusing = _model(["is_a * p.b * dp.dist", "is_z * p.b"], od={**OD, "primary": "chooser.home_zone"}, **A_Z)
    got, n = _own_ends(ctx, monkeypatch, refusing, kernel_rows=100)
    (kernel, report), (numpy, _) = got["kernel"], got["numpy"]
    assert np.array_equal(kernel, numpy)
    assert report.numpy == {"m": n} and not report.kernel and "dp.dist" in report.why["m"]
    with pytest.raises(kernel_report.KernelRefused):
        _own_ends(ctx, monkeypatch, refusing, kernel_rows=100, require=True)


# ---------------------------------------------------------------- compiled
@pytest.mark.slow
def test_compiled_kernel_matches_the_engine(ctx, monkeypatch, tmp_path):
    """The same source through Numba, on every thread, kept in the cache folder. Numba's
    exp and log are the C library's, numpy's may be its own, so the match is to rounding."""
    monkeypatch.setattr(_cache, "_FOLDER", tmp_path)  # a folder of its own for the source it writes
    (tmp_path / "kernels").mkdir()
    monkeypatch.setattr(kernel_runtime, "_SLICE", (64, 64))  # several slices, so the threads run
    monkeypatch.setattr(logsum_numba, "_SORT_MIN", 64)
    monkeypatch.setattr(kernel_runtime, "_LOADED", {})  # another test may have loaded this kernel
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    got = mode.kernel_logsums(ctx, tours, row, zone_ids, zone)
    want = _by_numpy(mode, ctx, tours, zone_ids, row, zone)
    np.testing.assert_allclose(got, want, rtol=1e-13)
    (kept,) = (tmp_path / "kernels").glob("choicegraph_kernel_*.py")
    assert kept.read_text() == logsum_numba.source(plan_logsums(mode.spec))
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600


@pytest.mark.slow
def test_compiled_kernel_with_the_origin_varying_matches_the_engine(ctx, monkeypatch, tmp_path):
    monkeypatch.setattr(_cache, "_FOLDER", tmp_path)
    (tmp_path / "kernels").mkdir()
    monkeypatch.setattr(kernel_runtime, "_LOADED", {})
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    tours = ctx.table("tours")
    zone_ids, row, zone = _every_pair(ctx, tours.height)
    got = mode.kernel_logsums(ctx, tours, row, zone_ids, zone, varies="orig")
    np.testing.assert_allclose(got, _from_numpy(mode, ctx, tours, zone_ids, row, zone), rtol=1e-13)
    assert len(list((tmp_path / "kernels").glob("choicegraph_kernel_*.py"))) == 1  # its own source


@pytest.mark.slow
def test_choices_do_not_change_with_the_kernel(monkeypatch):
    micro = build_context(n_tours=1500)
    chosen = {}
    for name, pairs in (("kernel", 0), ("numpy", 10**9)):
        monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", pairs)
        mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
        dest = compile_model(load_spec(SPECS / "work_destination.yaml"), submodels={"tour_mode": mode})
        chosen[name] = dest.simulate(micro, RandomStreams(3), chunk_size=400)
        assert bool(mode.__dict__.get("_logsum_kernels")) == (name == "kernel")
    assert chosen["kernel"].height > 1000 and chosen["kernel"]["work_destination"].n_unique() == 8
    assert chosen["kernel"].equals(chosen["numpy"])


def test_pairs_are_taken_origin_by_origin():
    """The order is the stable sort of the pairs by their chooser's origin, found from the
    choosers when the pairs come chooser by chooser."""
    g = np.random.default_rng(2)
    orig = g.integers(0, 9, 50)
    row = np.sort(g.integers(0, 50, 400))
    blank = np.empty(0)

    def pairs(row, orig):
        return LogsumInputs(row, row, orig, row, row, blank, blank, blank, ())

    want = np.argsort(orig[row], kind="stable")
    assert np.array_equal(logsum_numba._by_origin(pairs(row, orig)), want)
    mixed = g.permutation(row)  # not chooser by chooser: the pairs themselves are sorted
    assert np.array_equal(logsum_numba._by_origin(pairs(mixed, orig)), np.argsort(orig[mixed], kind="stable"))
    assert logsum_numba._by_origin(pairs(row, np.sort(orig))) is None  # in order already


# ---------------------------------------------------------------- small fixes
def test_a_value_over_a_nullable_column_plans_and_matches_numpy(ctx, plain):
    """A boolean column with nulls reaches an expression as objects holding numbers."""
    tours = ctx.table("tours")
    flag = pl.Series("flag", [None if k % 3 == 0 else bool(k % 2) for k in range(tours.height)], dtype=pl.Boolean)
    with_flag = DataContext(
        {**ctx.tables, "tours": tours.with_columns(flag)}, ctx.ids, ctx.relations, ctx.skims, ctx.zones
    )
    m = _model(["is_a * p.b * (not chooser.flag) * od.asym", "is_z * p.b * where(not chooser.flag, do.asym, 2)"], **A_Z)
    tours = with_flag.table("tours")
    zone_ids, row, zone = _every_pair(with_flag, tours.height)
    got = m.kernel_logsums(with_flag, tours, row, zone_ids, zone)
    assert got is not None
    with np.errstate(all="ignore"):
        want = _by_numpy(m, with_flag, tours, zone_ids, row, zone)
    np.testing.assert_allclose(got, want, rtol=1e-12, atol=1e-12, equal_nan=True)


def test_a_null_itself_is_refused_where_it_would_read_as_a_number(ctx):
    tours = ctx.table("tours")
    flag = pl.Series("flag", [None if k % 3 == 0 else bool(k % 2) for k in range(tours.height)], dtype=pl.Boolean)
    with_flag = DataContext(
        {**ctx.tables, "tours": tours.with_columns(flag)}, ctx.ids, ctx.relations, ctx.skims, ctx.zones
    )
    m = _model(["is_a * p.b * where(chooser.flag, od.dist, 1)", "is_z * p.b * 0"], **A_Z)
    zone_ids, row, zone = _every_pair(with_flag, with_flag.table("tours").height)
    assert m.kernel_logsums(with_flag, with_flag.table("tours"), row, zone_ids, zone) is None


def test_text_in_a_value_is_still_refused():
    m = _model(["is_a * p.b * where(od.dist > 1, chooser.purpose, 'x')", "is_z * p.b * 0"], **A_Z)
    with pytest.raises(NotPlanned, match="not a number|text"):
        plan_logsums(m.spec)


def test_two_names_for_one_spec_share_one_source():
    def plan(name):
        spec = {
            "model": name,
            "unit": "tours",
            "od": OD,
            "utilities": ["is_a * p.b * od.dist", "is_z * p.b * 0"],
            **A_Z,
        }
        return plan_logsums(parse_spec(spec))

    one, two = plan("trip_mode_out"), plan("trip_mode_back")
    assert one.model != two.model
    assert logsum_numba.source(one) == logsum_numba.source(two)
    assert "trip_mode" not in logsum_numba.source(one)


# ---------------------------------------------------------------- utilities of named alternatives
def _binds(model, ctx, choosers=None):
    """(the NumPy bind, the kernel's) of a model on every chooser: terms are kept, or promised never to be asked."""
    out = []
    for terms in (True, False):
        bound = engine.BoundModel(
            model, ctx, ctx.table("tours") if choosers is None else choosers, build=False, terms=terms
        )
        bound._compute_utilities()
        out.append(bound)
    return out


def _same(numpy_, kernel):
    """The three arrays `_accumulate` makes, where an alternative is available, and what follows from them."""
    assert (kernel.avail == numpy_.avail).all()
    linear, reference = kernel._accumulate()[0], numpy_._accumulate()[0]
    got, want = np.where(kernel.avail, linear, 0.0), np.where(numpy_.avail, reference, 0.0)
    np.testing.assert_allclose(got, want, rtol=1e-12, atol=1e-12)
    got, want = np.where(kernel.avail, kernel.fixed, 0.0), np.where(numpy_.avail, numpy_.fixed, 0.0)
    np.testing.assert_allclose(got, want, rtol=1e-12, atol=1e-12)
    assert kernel.fixed.flags.f_contiguous == numpy_.fixed.flags.f_contiguous  # the sums that follow round alike
    assert linear.flags.f_contiguous == reference.flags.f_contiguous
    with np.errstate(all="ignore"):
        np.testing.assert_allclose(kernel.probabilities(), numpy_.probabilities(), rtol=1e-12, atol=1e-14)
        np.testing.assert_allclose(kernel.logsums(), numpy_.logsums(), rtol=1e-12, atol=1e-12)


@pytest.fixture
def rows(monkeypatch):
    """The utilities of named alternatives run as plain Python kernels, for any number of cells."""
    monkeypatch.setattr(kernel_runtime, "_load", _plain)
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)
    monkeypatch.setattr(logsum_plan, "ROW_KERNEL_MIN_WORK", 0)  # the toy models are far smaller than the rule asks


def test_a_nested_mode_choice_gets_the_engines_utilities_from_the_kernel(ctx, rows):
    """Coefficients by purpose and alternative, related tables, nests and unavailable alternatives."""
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    numpy_, kernel = _binds(mode, ctx)
    assert (~numpy_.avail).any() and numpy_.avail.any()
    with kernel_report.collecting() as report:
        fresh = engine.BoundModel(mode, ctx, ctx.table("tours"), build=False, terms=False)
        fresh._compute_utilities()
    assert report.kernel == {"tour_mode": numpy_.n * numpy_.J} and not report.numpy
    _same(numpy_, kernel)


def test_a_model_with_only_an_origin_reads_no_skim_and_no_zone():
    """Car ownership has an origin for a zone column, no destination: its plan has no leg and no zone value."""
    plan = plan_logsums(load_spec(SPECS / "car_ownership.yaml"))
    assert not plan.legs and not plan.zones and plan.rows


def test_no_od_at_all_is_planned(ctx, rows):
    m = compile_model(
        parse_spec(
            {
                "model": "m",
                "unit": "tours",
                "alternatives": ["a", "z"],
                "attributes": A_Z["attributes"],
                "utilities": ["is_a * p.b * chooser.x", "is_z * p.b * 0.5"],
            }
        ),
        {"b": 0.3},
    )
    plan = plan_logsums(m.spec)
    assert not plan.legs and not plan.zones and plan.rows
    _same(*_binds(m, ctx))


def test_a_plain_model_is_not_worth_a_kernel(ctx, rows, monkeypatch):
    """Few terms and no skims: NumPy computes it, which is not a refusal, even under kernels=require."""
    monkeypatch.setattr(logsum_plan, "ROW_KERNEL_MIN_WORK", 20)
    plain_model = _model(["is_a * p.b * chooser.x", "is_z * p.b * 0.5"], od={}, **A_Z)
    heavy = compile_model(load_spec(SPECS / "tour_mode.yaml"))  # 40 terms and 12 skims
    assert not logsum_plan.worth_a_row_kernel(plan_logsums(plain_model.spec))
    assert logsum_plan.worth_a_row_kernel(plan_logsums(heavy.spec))
    with kernel_report.collecting(require=True) as report:
        engine.BoundModel(plain_model, ctx, ctx.table("tours"), build=False, terms=False)._compute_utilities()
    # its rows count as NumPy's, which the step shows as plain `numpy`; it never had a kernel, so no refusal and no note
    assert not report.kernel and report.numpy == {"m": 240} and not report.why
    assert report.row()["engine"] == "numpy" and report.row()["kernel_note"] is None


def test_the_od_a_plan_reads_must_be_declared():
    m = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a", "z"],
            "attributes": A_Z["attributes"],
            "utilities": ["is_a * p.b * od.dist", "is_z * p.b"],
        }
    )
    with pytest.raises(NotPlanned, match="od: has no orig and dest"):
        plan_logsums(m)


@pytest.mark.filterwarnings("ignore:divide by zero")  # the plain kernel's log of no alternatives
def test_a_stranded_chooser_has_no_alternative_in_the_kernel_as_in_numpy(ctx, rows):
    m = _model(
        ["is_a * p.b * od.dist", "is_z * p.b * do.dist"],
        availability={"a": "od.dist < 0", "z": "chooser.x > 0.5"},
        **A_Z,
    )
    m.allow_stranded = True
    numpy_, kernel = _binds(m, ctx)
    assert (~numpy_.avail.any(axis=1)).any() and numpy_.avail.any()
    _same(numpy_, kernel)


def test_a_model_the_plan_refuses_is_scored_in_numpy_and_says_so(ctx, rows):
    m = _model(["is_a * p.b * dp.dist", "is_z * p.b"], od={**OD, "primary": "chooser.home_zone"}, **A_Z)
    with kernel_report.collecting() as report:
        bound = engine.BoundModel(m, ctx, ctx.table("tours"), build=False, terms=False)
        bound._compute_utilities()
    assert "dp.dist" in report.why["m"] and not report.kernel
    with pytest.raises(kernel_report.KernelRefused):
        with kernel_report.collecting(require=True):
            engine.BoundModel(m, ctx, ctx.table("tours"), build=False, terms=False)._compute_utilities()


@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_choices_do_not_change_when_a_mode_choice_scores_in_the_kernel(ctx, rows, monkeypatch, method):
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    streams = RandomStreams(3)
    on = mode.simulate(ctx, streams, method=method)
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 10**12)  # NumPy everywhere
    off = mode.simulate(ctx, streams, method=method)
    assert on.equals(off)


def test_a_kernel_bind_with_no_terms_still_cannot_be_recomputed(ctx, rows):
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    _, kernel = _binds(mode, ctx)
    with pytest.raises(Exception, match="terms=False"):
        kernel.recomputed(mode, set())


def test_the_logsums_and_the_utilities_are_one_function():
    """One compile serves a mode choice that is a model and a logsum sub-model."""
    tree = ast.parse(logsum_numba.source(plan_logsums(load_spec(SPECS / "tour_mode.yaml"))))
    names = [f.name for f in tree.body if isinstance(f, ast.FunctionDef) and f.name != "cell"]
    assert names[-1] == "compute" and len([n for n in names if n.startswith("alt")]) == 4 and len(names) == 5


@pytest.mark.slow
def test_compiled_utilities_match_the_engine(ctx, monkeypatch, tmp_path):
    """The utilities loop through Numba on every thread, from the module the logsum loop is in: it
    compiles the same functions once, and gives the arrays the NumPy engine does."""
    monkeypatch.setattr(_cache, "_FOLDER", tmp_path)
    (tmp_path / "kernels").mkdir()
    monkeypatch.setattr(kernel_runtime, "_SLICE", (16, 16))  # several slices, so the threads run
    monkeypatch.setattr(logsum_numba, "_SORT_MIN", 16)
    monkeypatch.setattr(kernel_runtime, "_LOADED", {})
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)
    monkeypatch.setattr(logsum_plan, "ROW_KERNEL_MIN_WORK", 0)
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    numpy_, kernel = _binds(mode, ctx)
    assert (~kernel.avail).any()
    _same(numpy_, kernel)
    kernel_rows = engine.BoundModel(mode, ctx, ctx.table("tours"), build=False, terms=False)
    kernel_rows._compute_utilities()  # a second bind: the compiled kernel is found, not compiled again
    assert len(list((tmp_path / "kernels").glob("choicegraph_kernel_*.py"))) == 1
