"""The compiled utilities of a model over an alternatives table (utility_numba): what
`BoundModel._accumulate` gets from a kernel instead of summing terms in NumPy.

The quick tests run the generated source as plain Python, which needs no compiling and uses
numpy's own functions, so they ask for the engine's numbers. The slow tests compile it with
Numba. The fixtures are those of test_utility_plan."""

import sys
import types
from pathlib import Path

import numba
import numpy as np
import polars as pl
import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "examples"), str(HERE)]

import choicegraph  # noqa: E402
from choicegraph import utility_plan  # noqa: E402
from choicegraph import RandomStreams, SpecError, compile_model, engine, parse_spec, utility_numba  # noqa: E402
from choicegraph.engine import SAMPLE_KEY, BoundModel  # noqa: E402
from choicegraph.kernel_report import KernelRefused, collecting  # noqa: E402
from choicegraph.logsum_plan import NotPlanned  # noqa: E402
from choicegraph import logsum_numba  # noqa: E402
from choicegraph.utility_numba import source  # noqa: E402
from choicegraph.utility_plan import plan_utilities, utility_inputs  # noqa: E402
from test_utility_plan import CASES, COEFS, OD, _drawn, _model, _spec, ast_text, ctx  # noqa: E402, F401
from test_timetable import tdd_alts  # noqa: E402
from test_zone_sampling import PLACE, _dest, _mode, _sampler  # noqa: E402
from choicegraph.data import DataContext  # noqa: E402
from choicegraph.timetable import Timetable  # noqa: E402


def _plain(text, function="logsums"):
    """The kernel source as a Python function, with nothing compiled."""
    fake = types.ModuleType("numba")
    fake.njit = lambda **options: lambda f: f
    real, sys.modules["numba"] = sys.modules["numba"], fake
    try:
        scope: dict = {}
        exec(compile(text, "<kernel>", "exec"), scope)
    finally:
        sys.modules["numba"] = real
    return scope[function]


@pytest.fixture
def plain(monkeypatch):
    """Kernels run as plain Python, for any number of cells."""
    monkeypatch.setattr(logsum_numba, "_load", _plain)
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)


def _bind(model, ctx, terms, drawn=None):
    """The model on every tour, computed with or without term values, on all rows or the rows `drawn`."""
    bound = BoundModel(model, ctx, ctx.table("tours"), build=False, terms=terms)
    if drawn is not None:
        bound._hold_drawn(drawn)
    bound._compute_utilities()
    return bound


def _both(model, ctx, drawn=None):
    """(the NumPy bind, the kernel's) of one model."""
    numpy_ = _bind(model, ctx, True, drawn)
    kernel = _bind(model, ctx, False, drawn)
    return numpy_, kernel


def _equal(numpy_, kernel):
    assert (kernel.avail == numpy_.avail).all()
    assert np.allclose(
        kernel._linear[kernel.avail], numpy_._linear[numpy_.avail], rtol=1e-12, atol=1e-12, equal_nan=True
    )
    assert np.allclose(kernel.fixed[kernel.avail], numpy_.fixed[numpy_.avail], rtol=1e-12, atol=1e-12, equal_nan=True)
    assert np.allclose(kernel.probabilities(), numpy_.probabilities(), rtol=1e-12, atol=1e-14)


# ---------------------------------------------------------------- the source
def test_two_specs_of_one_structure_give_one_source():
    utilities = ["p.b * dest.jobs", "p.c * od.dist * chooser.x"]
    one = plan_utilities(_spec(utilities, availability="dest.jobs > 1000", model="one"))
    other = plan_utilities(
        parse_spec(
            {
                "model": "another_name",
                "unit": "tours",
                "od": OD,
                "alternatives_from": "zones",
                "alternatives": ["whatever"],
                "utilities": ["p.d * dest.jobs", "p.e * od.dist * chooser.x"],
                "availability": {"whatever": "dest.jobs > 1000"},
            }
        )
    )
    assert source(one) == source(other)
    assert "one" not in source(one).split("def utilities")[0].replace("njit", "")  # nothing names the model


def test_a_value_only_the_available_alternative_reads_is_worked_out_inside_the_guard():
    text = source(plan_utilities(_spec(["p.b * od.dist", "p.c * dest.jobs"], availability="dest.jobs > 1000")))
    guard = text.index("if ")
    assert text.index("S[0]") > guard  # the skim is not read for an alternative that is not available
    assert text.count("S[0]") == 1


# ---------------------------------------------------------------- against the engine
@pytest.mark.parametrize("name", CASES)
def test_the_kernel_gives_the_engines_utilities_on_every_row(ctx, plain, name):
    _equal(*_both(_model(CASES[name]), ctx))


@pytest.mark.parametrize("name", CASES)
def test_the_kernel_gives_the_engines_utilities_on_the_rows_each_chooser_drew(ctx, plain, name):
    _equal(*_both(_model(CASES[name]), ctx, drawn=_drawn(40, 8)))


def test_availability_and_every_kind_of_value_together(ctx, plain):
    utilities = [t for kind in CASES.values() for t in kind if "p.size" not in t]
    model = _model(utilities, availability="dest.jobs > 1000 and not (chooser.x > 1.5 and od.dist > 10)")
    for drawn in (None, _drawn(40, 8, width=5)):
        numpy_, kernel = _both(model, ctx, drawn)
        assert 0 < numpy_.avail.mean() < 1
        _equal(numpy_, kernel)


def test_an_unavailable_alternative_whose_term_divides_by_zero_is_not_read(ctx, plain):
    # zone 101 has 30,000 jobs: its term divides by zero, and it is not available
    model = _model(["p.b * (chooser.x / (dest.jobs - 30000))", "p.c * vd.asym"], availability="dest.jobs < 30000")
    for drawn in (None, _drawn(40, 8, width=5)):
        numpy_, kernel = _both(model, ctx, drawn)
        assert (~numpy_.avail).any()
        _equal(numpy_, kernel)


def test_coefficients_indexed_by_data(ctx, plain):
    spec = _spec(["p.b[chooser.purpose] * dest.jobs", "p.c * od.dist"])
    purposes = sorted(set(ctx.table("tours")["purpose"].cast(str).to_list()))
    table = pl.DataFrame(
        {"name": ["b"] * len(purposes), "index": purposes, "value": np.linspace(0.1, 0.5, len(purposes))}
    )
    model = compile_model(spec, pl.concat([table, pl.DataFrame({"name": ["c"], "index": [""], "value": [-0.2]})]))
    _equal(*_both(model, ctx))


def test_a_table_that_is_not_zones(ctx, plain):
    utilities = ["p.b * alt.price * chooser.x", "p.c * (alt.cat == 'a') * alt.weight", "log(1 + alt.weight)"]
    model = _model(utilities, table="kinds", od={}, availability="alt.weight > 0.5")
    _equal(*_both(model, ctx))
    _equal(*_both(model, ctx, drawn=_drawn(40, 6, width=4)))


def test_the_kernel_is_used_only_by_a_bind_that_promised_no_terms_and_is_big_enough(ctx, plain, monkeypatch):
    model = _model(["p.b * dest.jobs", "p.c * od.dist"])
    ran = []
    real = engine.BoundModel._kernel_utilities
    monkeypatch.setattr(engine.BoundModel, "_kernel_utilities", lambda self: ran.append(real(self)) or ran[-1])
    with collecting() as report:
        _bind(model, ctx, True)
    assert ran[-1] is None  # a bind that may be asked for terms has its utilities computed in NumPy
    assert (report.engine, report.kernel) == ("numpy", {})
    with collecting() as report:
        _bind(model, ctx, False)
    assert ran[-1] is not None
    assert (report.engine, report.kernel, report.numpy) == ("kernel", {"m": 40 * 8}, {})
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 40 * 8 + 1)
    _bind(model, ctx, False)
    assert ran[-1] is None  # too few cells


def test_a_model_the_plan_refuses_falls_back_to_numpy(ctx, plain, monkeypatch):
    def refuse(spec, text=frozenset()):
        raise NotPlanned("a term nobody can read")

    monkeypatch.setattr(utility_plan, "plan_utilities", refuse)
    model = compile_model(_dest([*PLACE, "p.theta * dest.jobs"]), {"b_dist": -0.3, "theta": 0.6})
    assert model.utility_kernel() == "a term nobody can read"  # the reason, not a kernel
    with collecting() as report:
        bound = model.bind(ctx, terms=False)  # NumPy computes its utilities, and the run is told why
    assert np.allclose(bound.probabilities(), model.bind(ctx).probabilities())
    assert (report.engine, report.numpy["place"], report.kernel) == ("numpy", 40 * 8, {})
    assert "nobody can read" in report.why["place"]
    with pytest.raises(KernelRefused, match="nobody can read"), collecting(require=True):
        model.bind(ctx, terms=False)
    with collecting(require=True):  # a bind that may be asked for terms never asks for a kernel
        model.bind(ctx)


def test_the_skims_reach_the_kernel_where_they_are(ctx, plain, monkeypatch):
    seen = []

    def spy(text, function="logsums"):
        run = _plain(text, function)
        return lambda *args: seen.append(args[10]) or run(*args)  # S, the tuple of the legs' matrices

    monkeypatch.setattr(logsum_numba, "_load", spy)
    _bind(_model(["p.b * od.dist", "p.c * do.asym"]), ctx, False)
    assert seen
    for matrices in seen:
        assert all(
            any(np.shares_memory(m, ctx.skims.matrix(name, label)) for label in ("AM", "IP"))
            for m, name in zip(matrices, ("dist", "asym"))
        )


# ---------------------------------------------------------------- the terms promise
def test_a_bind_without_terms_refuses_what_needs_them(ctx):
    model = _model(["p.b * dest.jobs", "p.c * od.dist"])
    bound = model.bind(ctx, terms=False)
    P = bound.probabilities()
    with pytest.raises(SpecError, match="without them"):
        bound.contrasts(P, np.array([0, 1]), np.array([0, 1]))
    with pytest.raises(SpecError, match="the design array"):
        _ = bound.X
    with pytest.raises(SpecError, match="recomputed"):
        bound.recomputed(model, set())
    assert bound.contrasts(P, np.array([], dtype=np.int64), np.array([], dtype=np.int64)) == {}  # nothing explained
    again = model.bind(ctx)
    assert again.contrasts(P, np.array([0, 1]), np.array([0, 1]))  # with terms, as before


# ---------------------------------------------------------------- choices
@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_a_sampled_destination_model_draws_the_same_sample_and_makes_the_same_choices(ctx, plain, monkeypatch, method):
    model = compile_model(_dest(PLACE, sample=4), {"b_dist": -0.3}, {SAMPLE_KEY: _sampler()})
    streams = RandomStreams(3)
    on = model.simulate(ctx, streams, method=method)
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 10**12)  # NumPy everywhere
    off = model.simulate(ctx, streams, method=method)
    assert on.equals(off)
    drawn = lambda: model.bind(ctx, draws=streams.step("place.sample")).drawn  # noqa: E731
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)
    with_kernel = drawn()
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 10**12)
    assert np.array_equal(with_kernel, drawn())


def _project(tmp_path):
    """A project with one destination model drawing its sample, over 4,000 persons."""
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [travel]\nbase_year: 2025\ndata: data.py:build\nrun: {base: [travel]}\n"
    )
    (tmp_path / "data.py").write_text(
        "import polars as pl\n\ndef build(world, year, **_):\n"
        "    world.add('zones', pl.DataFrame({'zone_id': [1, 2, 3, 4, 5], 'jobs': [1.0, 2.0, 3.0, 4.0, 5.0]}), year)\n"
        "    world.add('persons', pl.DataFrame({'person_id': list(range(1, 4001))}), year)\n"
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


def test_a_chunk_with_a_kept_chooser_is_computed_with_terms_and_the_choices_do_not_change(tmp_path, plain, monkeypatch):
    _project(tmp_path)
    binds = []
    real = BoundModel.__init__

    def spy(self, compiled, *a, **kw):
        real(self, compiled, *a, **kw)
        if compiled.spec.name == "place" and self.n > 1:  # not the probes of one chooser
            binds.append((self.terms, self.n))

    monkeypatch.setattr(BoundModel, "__init__", spy)

    def run(reasons):
        binds.clear()
        cg = choicegraph.open(tmp_path, **{"log.reasons": reasons})
        cg.run("travel", 2025)
        return cg, list(binds)

    everyone, with_terms = run("all")
    nobody, without = run("none")
    one, mixed = run("{persons: [7]}")
    assert with_terms and all(t for t, _ in with_terms)
    assert without and not any(t for t, _ in without)
    assert mixed and all(t for t, _ in mixed)  # the chunk holds a chooser whose reasons are kept
    key = ["model", "year", "key"]
    assert nobody.log.frame.sort(key).equals(everyone.log.frame.sort(key))
    assert one.log.reasons.filter(pl.col("model") == "place").height > 0
    assert nobody.log.reasons.height == 0


# ---------------------------------------------------------------- compiled
@pytest.mark.slow
@pytest.mark.parametrize("name", ["row", "mixed", "return", "via", "functions"])
def test_the_compiled_kernel_gives_the_engines_utilities(ctx, monkeypatch, name):
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)
    model = _model(CASES[name], availability="dest.jobs > 1000")
    _equal(*_both(model, ctx))
    _equal(*_both(model, ctx, drawn=_drawn(40, 8)))


# ---------------------------------------------------------------- the compile command
def test_the_arrays_of_a_warm_up_have_the_types_of_a_run(ctx, monkeypatch):
    """Numba compiles for types: a kernel warmed by `choicegraph compile` for other types
    than a run's would compile again in the run."""
    model = _model(CASES["outbound"])
    plan = plan_utilities(model.spec)
    seen: list = []
    monkeypatch.setattr(logsum_numba, "_compile_once", lambda c, name, m, args: seen.append(args) or (0.0, False))
    monkeypatch.setattr(logsum_numba, "_load", _plain)
    utility_numba.warm(plan)
    bound = BoundModel(model, ctx, ctx.table("tours"), build=False, terms=False)
    shape = bound.n, bound.J
    utility_numba.kernel(plan)(
        utility_inputs(plan, bound), np.empty(shape), np.empty(shape), np.empty(shape, dtype=bool)
    )
    warm_args, run_args = seen[0], seen[1]  # the warm-up, and the first part of the run
    assert plan.legs and len(warm_args[8]) == len(run_args[8]) == len(plan.legs)
    types_of = lambda args: [numba.typeof(a) for a in (*args[:8], *args[9:])]  # noqa: E731
    assert types_of(warm_args) == types_of(run_args)
    assert str(numba.typeof(warm_args[8][0])) == "readonly array(float32, 2d, C)"  # a skim store's


# ---------------------------------------------------------------- givens
LOGSUM_TERMS = [
    *PLACE,
    "p.theta * logsum.mode",
    "(logsum.mode > -1.5) * dest.jobs / 1000",
    "where(od.dist > 3, logsum.mode, 0)",
]


def _logsum_model(**extra):
    return compile_model(
        _dest(LOGSUM_TERMS, logsums={"mode": "mode.yaml"}, **extra), {"b_dist": -0.3, "theta": 0.6}, {"mode": _mode()}
    )


def test_a_sub_model_logsum_is_a_given_inside_larger_expressions(ctx, plain):
    model = _logsum_model()
    plan = plan_utilities(model.spec)
    assert [ast_text(t) for t in plan.givens] == ["logsum.mode"]  # one value, however often it is read
    numpy_, kernel = _both(model, ctx)
    _equal(numpy_, kernel)
    _equal(*_both(model, ctx, drawn=_drawn(40, 8)))


def test_a_logsum_given_reaches_the_kernel_as_a_slice_of_the_binds_own_array(ctx, plain):
    model = _logsum_model()
    bound = BoundModel(model, ctx, ctx.table("tours"), build=False, terms=False)
    plan = plan_utilities(model.spec)
    data = utility_plan.utility_data(plan, bound)
    whole = bound._eval(plan.givens[0], True)
    (block,) = data.givens.block(5, 12)
    assert np.shares_memory(block, whole) and np.array_equal(block, whole[5:12])


def test_a_model_with_a_logsum_given_computes_in_a_kernel_under_require(ctx, plain):
    model = _logsum_model()
    with collecting(require=True) as report:
        model.bind(ctx, terms=False)
    assert report.engine == "kernel" and report.gave == {"place": ["logsum.mode"]}
    assert report.row()["kernel_note"] == "place: given logsum.mode"


@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_a_sampled_destination_model_with_a_logsum_makes_the_same_choices_with_the_kernel(
    ctx, plain, monkeypatch, method
):
    model = compile_model(
        _dest(LOGSUM_TERMS, sample=4, logsums={"mode": "mode.yaml"}),
        {"b_dist": -0.3, "theta": 0.6},
        {"mode": _mode(), SAMPLE_KEY: _sampler()},
    )
    streams = RandomStreams(3)
    on = model.simulate(ctx, streams, method=method)
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 10**12)
    assert on.equals(model.simulate(ctx, streams, method=method))


def _timetable_ctx(n=60):
    alts = tdd_alts()
    rng = np.random.default_rng(5)
    tours = pl.DataFrame(
        {
            "tour_id": np.arange(n),
            "person_id": np.arange(n) % 40,
            "x": rng.normal(size=n),
            "tour_num": 1 + np.arange(n) % 3,
        }
    )
    tt = Timetable.from_alternatives(alts, np.arange(40))
    busy = rng.choice(len(alts), 25)
    tt.assign(np.arange(25), alts["tdd"].to_numpy()[busy])
    ctx = DataContext(
        tables={"tours": tours, "tdd_alts": alts}, ids={"tours": "tour_id", "tdd_alts": "tdd"}, relations={}
    )
    ctx.timetables = {"tt": (tt, "person_id")}
    return ctx


SCHEDULE = [
    "p.b_dur * alt.duration",
    "p.b_adj * (tt.adjacent_before > 0)",
    "p.b_adj * (chooser.tour_num > 1) * tt.ends_at_start * chooser.x",
    "p.b_dur * where(tt.begins_at_end > 0, alt.start / 10, tt.adjacent_after)",
]


def _schedule_model():
    spec = parse_spec(
        {
            "model": "sched",
            "unit": "tours",
            "alternatives_from": "tdd_alts",
            "alternatives": ["tdd"],
            "utilities": SCHEDULE,
            "availability": {"tdd": "tt.fits and not (alt.start < chooser.x * 3 + 8 and chooser.tour_num > 1)"},
        }
    )
    coefs = pl.DataFrame({"name": ["b_dur", "b_adj"], "index": ["", ""], "value": [-0.3, 0.1]})
    return compile_model(spec, coefs)


def test_timetable_features_are_givens_and_a_block_boundary_changes_nothing(plain, monkeypatch):
    ctx = _timetable_ctx()
    model = _schedule_model()
    plan = plan_utilities(model.spec)
    assert {ast_text(t) for t in plan.givens} == {
        "tt.adjacent_before",
        "tt.ends_at_start",
        "tt.begins_at_end",
        "tt.adjacent_after",
        "tt.fits",
    }

    def bind(terms):
        return BoundModel(model, ctx, ctx.table("tours"), build=True, terms=terms)

    blocks = []
    real = utility_plan.Givens.block
    monkeypatch.setattr(utility_plan.Givens, "block", lambda self, a, b: blocks.append((a, b)) or real(self, a, b))
    one = bind(False)
    assert len(blocks) == 1
    monkeypatch.setattr(utility_plan, "GIVEN_BLOCK_BYTES", 8 * 190 * 5 * 7)  # five held givens: seven choosers a block
    blocks.clear()
    many = bind(False)
    assert len(blocks) > 5 and blocks[0] == (0, 7) and blocks[-1][1] == 60
    for kernel in (one, many):
        _equal(bind(True), kernel)  # a bind's linear part is dropped once it has made probabilities


def test_text_compared_across_chooser_and_alternative_is_a_given_once_the_data_shows_it_in_a_run(ctx, plain):
    model = _model(["p.b * (chooser.kind == alt.cat)", "p.c * alt.weight"], table="kinds", od={})
    assert model.text_values == frozenset()
    with collecting(require=True) as report:
        kernel = _bind(model, ctx, False)
    assert report.engine == "kernel" and report.gave["m"] == ["chooser.kind == alt.cat"]
    assert model.text_values  # the next bind plans with the comparison as a given from the start
    _equal(_bind(model, ctx, True), kernel)
    _equal(*_both(model, ctx, drawn=_drawn(40, 3)))


def test_warm_up_arrays_with_givens_have_the_types_of_a_run(ctx, monkeypatch):
    model = _logsum_model()
    plan = plan_utilities(model.spec)
    seen: list = []
    monkeypatch.setattr(logsum_numba, "_compile_once", lambda c, name, m, args: seen.append(args) or (0.0, False))
    monkeypatch.setattr(logsum_numba, "_load", _plain)
    utility_numba.warm(plan)
    bound = BoundModel(model, ctx, ctx.table("tours"), build=False, terms=False)
    shape = bound.n, bound.J
    utility_numba.kernel(plan)(
        utility_inputs(plan, bound), np.empty(shape), np.empty(shape), np.empty(shape, dtype=bool)
    )
    types_of = lambda args: [numba.typeof(a) for a in (*args[:8], *args[9], *args[10:])]  # noqa: E731
    assert types_of(seen[0]) == types_of(seen[1])
