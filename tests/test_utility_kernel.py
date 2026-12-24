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
from choicegraph import SpecError, engine, utility_numba
from choicegraph.engine import compile_model
from choicegraph.rng import RandomStreams
from choicegraph.shadow import ShadowPrices
from choicegraph.spec import parse_spec
from choicegraph.engine import SAMPLE_KEY, BoundModel  # noqa: E402
from choicegraph.kernel_report import KernelRefused, collecting  # noqa: E402
from choicegraph.kernel_plan import NotPlanned  # noqa: E402
from choicegraph import kernel_runtime  # noqa: E402
from choicegraph.utility_numba import source  # noqa: E402
from choicegraph.utility_plan import plan_utilities, utility_inputs  # noqa: E402
from test_utility_plan import CASES, COEFS, OD, _drawn, _model, _spec, ast_text, ctx  # noqa: E402, F401
from test_timetable import tdd_alts  # noqa: E402
from test_zone_sampling import PLACE, _dest, _mode, _sampler  # noqa: E402
from choicegraph.data import DataContext  # noqa: E402
from choicegraph.timetable import Timetable  # noqa: E402


@pytest.fixture(autouse=True)
def nan_is_compared(monkeypatch):
    """These tests compare engines on blank (NaN) values too, so one must not stop the bind."""
    from choicegraph import engine as _engine

    monkeypatch.setattr(_engine, "BLANK_STOPS", False)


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
    monkeypatch.setattr(kernel_runtime, "_load", _plain)
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)


def _bind(model, ctx, terms, drawn=None):
    """The model on every tour, computed with or without term values, on all rows or the rows `drawn`."""
    bound = BoundModel(model, ctx, ctx.table("tours"), build=False, terms=terms)
    if drawn is not None:
        bound._hold_drawn(drawn)
        bound.picks, bound.pick_prob = np.ones(drawn.shape, np.int64), np.ones(drawn.shape)  # no correction
    bound._compute_utilities()
    return bound


def _both(model, ctx, drawn=None):
    """(the NumPy bind, the kernel's) of one model."""
    numpy_ = _bind(model, ctx, True, drawn)
    kernel = _bind(model, ctx, False, drawn)
    return numpy_, kernel


def _equal(numpy_, kernel):
    assert (kernel.avail == numpy_.avail).all()
    got, want = kernel._accumulate()[0][kernel.avail], numpy_._accumulate()[0][numpy_.avail]
    assert np.allclose(got, want, rtol=1e-12, atol=1e-12, equal_nan=True)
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


# ---------------------------------------------------------------- a long plain plan, a term at a time
def _long(n=34):
    """A model of many terms over the `kinds` table: household flags times alternative values, an "and" of
    both, an alternative's value alone and a fixed term, so a chooser's zero flag makes most of them zero."""
    terms = []
    for k in range(n):
        terms.append(
            [
                f"p.b * (chooser.flag * alt.price + {k})",
                f"p.c * (chooser.flag and alt.weight > {k / 10})",
                f"p.b * alt.weight * {k + 1}",
                f"(chooser.x > {k / 20 - 0.5}) * alt.price",
                f"p.c * (chooser.x > {k / 10 - 1} and alt.price > {k / 10 + 1})",
            ][k % 5]
        )
    return terms


def _with_kinds(ctx, **changes):
    kinds = ctx.table("kinds").with_columns(**{k: pl.Series(v) for k, v in changes.items()})
    return ctx.with_table("kinds", kinds)


def _long_model(coefs=COEFS):
    return compile_model(_spec(_long(), table="kinds", od={}), coefs)


def test_a_plan_with_many_terms_and_nothing_else_is_written_a_term_at_a_time():
    long = plan_utilities(_spec(_long(), table="kinds", od={}))
    assert utility_numba.by_term(long)
    text = source(long)
    assert "X[0, c]" in text and "A[t, " not in text  # the alternatives' values are read along a row
    assert text.count("for c in range(linear.shape[1]):") > len(long.terms)
    few = plan_utilities(_spec(_long(5), table="kinds", od={}))
    assert not utility_numba.by_term(few)
    assert not utility_numba.by_term(
        plan_utilities(_spec(_long(), table="kinds", od={}, availability="alt.weight > 0"))
    )
    assert not utility_numba.by_term(plan_utilities(_spec([*_long(), "p.b * od.dist"], table="zones")))


@pytest.mark.parametrize("drawn", [None, "drawn"])
def test_a_plan_written_a_term_at_a_time_gives_the_engines_utilities(ctx, plain, drawn):
    rows = _drawn(40, 6, width=5) if drawn else None
    _equal(*_both(_long_model(), ctx, rows))


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
@pytest.mark.parametrize("drawn", [None, "drawn"])
@pytest.mark.parametrize(
    "what", ["plain", "blank price", "infinite price", "blank coefficient", "infinite coefficient"]
)
def test_a_term_that_is_zero_adds_nothing_unless_the_other_factor_is_not_a_number(ctx, plain, monkeypatch, what, drawn):
    """The kernel skips a term that is zero for the chooser; where the alternative's value or the
    coefficient is NaN or infinite the engine's product is NaN, and so must the kernel's sum be.
    Written a term at a time or a cell at a time, the sums are the same bits."""
    data, coefs = ctx, COEFS
    if what == "blank price":
        data = _with_kinds(ctx, price=[np.nan, 3.0, 4.0, 5.0, 6.0, 7.0])
    elif what == "infinite price":
        data = _with_kinds(ctx, price=[1.0, 3.0, np.inf, 5.0, 6.0, 7.0])
    elif what == "blank coefficient":
        coefs = {**COEFS, "c": np.nan}
    elif what == "infinite coefficient":
        coefs = {**COEFS, "b": np.inf}
    rows = _drawn(40, 6, width=5) if drawn else None
    numpy_, kernel = _both(_long_model(coefs), data, rows)
    by_term = [a.tobytes() for a in kernel._accumulate()]
    if what != "plain":
        assert not np.isfinite(numpy_._accumulate()[0]).all()
    _equal(numpy_, kernel)
    monkeypatch.setattr(utility_numba, "BY_TERM_MIN", 10_000)  # the cell at a time
    _, by_cell = _both(_long_model(coefs), data, rows)
    assert by_term == [a.tobytes() for a in by_cell._accumulate()]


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

    monkeypatch.setattr(kernel_runtime, "_load", spy)
    _bind(_model(["p.b * od.dist", "p.c * do.asym"]), ctx, False)
    assert seen
    for matrices in seen:
        dist, asym = matrices  # od.dist is read where it is; do.asym, from each zone to the origin, as its transpose
        assert any(np.shares_memory(dist, ctx.skims.matrix("dist", label)) for label in ("AM", "IP"))
        assert any(np.array_equal(asym, ctx.skims.matrix("asym", label).T) for label in ("AM", "IP"))
        assert asym.flags.c_contiguous and not asym.flags.writeable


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
    (tmp_path / "project.yaml").write_text("data: data.py:build\nrun: [travel]\n")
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


def test_a_chunk_with_a_kept_chooser_is_computed_with_terms_and_the_choices_do_not_change(tmp_path, plain, monkeypatch):
    _project(tmp_path)
    binds = []
    real = BoundModel.__init__

    def spy(self, compiled, *a, **kw):
        real(self, compiled, *a, **kw)
        if compiled.spec.name == "place" and self.n > 2:  # not the probe of two choosers (chunk_rows)
            binds.append((self.terms, self.n))

    monkeypatch.setattr(BoundModel, "__init__", spy)

    def run(reasons):
        binds.clear()
        cg = choicegraph.open(tmp_path, options={"save.reasons": reasons})
        cg.run_package("travel")
        return cg, list(binds)

    everyone, with_terms = run("all")
    nobody, without = run("none")
    one, mixed = run("{persons: [7]}")
    assert with_terms and all(t for t, _ in with_terms)
    assert without and not any(t for t, _ in without)
    assert mixed and all(t for t, _ in mixed)  # the chunk holds a chooser whose reasons are kept
    key = ["model", "key"]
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


@pytest.mark.slow
@pytest.mark.parametrize("drawn", [None, "drawn"])
def test_the_compiled_kernel_written_a_term_at_a_time_gives_the_engines_utilities(ctx, monkeypatch, drawn):
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)
    rows = _drawn(40, 6, width=5) if drawn else None
    _equal(*_both(_long_model(), ctx, rows))


# ---------------------------------------------------------------- the compile command
def test_the_arrays_of_a_warm_up_have_the_types_of_a_run(ctx, monkeypatch):
    """Numba compiles for types: a kernel warmed by `choicegraph compile` for other types
    than a run's would compile again in the run."""
    model = _model(CASES["outbound"])
    plan = plan_utilities(model.spec)
    seen: list = []
    warm = lambda self, args, check=False: seen.append(args) or (0.0, False)
    monkeypatch.setattr(kernel_runtime.CompiledKernel, "warm", warm)
    monkeypatch.setattr(kernel_runtime, "_load", _plain)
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
    _equal(bind(True), one)
    monkeypatch.setattr(utility_plan, "GIVEN_BLOCK_BYTES", 8 * 190 * 5 * 7)  # five held givens: seven choosers a block
    blocks.clear()
    many = bind(False)
    assert len(blocks) > 5 and blocks[0] == (0, 7) and blocks[-1][1] == 60
    _equal(bind(True), many)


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
    warm = lambda self, args, check=False: seen.append(args) or (0.0, False)
    monkeypatch.setattr(kernel_runtime.CompiledKernel, "warm", warm)
    monkeypatch.setattr(kernel_runtime, "_load", _plain)
    utility_numba.warm(plan)
    bound = BoundModel(model, ctx, ctx.table("tours"), build=False, terms=False)
    shape = bound.n, bound.J
    utility_numba.kernel(plan)(
        utility_inputs(plan, bound), np.empty(shape), np.empty(shape), np.empty(shape, dtype=bool)
    )
    types_of = lambda args: [numba.typeof(a) for a in (*args[:8], *args[9], *args[10:])]  # noqa: E731
    assert types_of(seen[0]) == types_of(seen[1])


# ---------------------------------------------------------------- tables: sub-expressions of row and alternative values
# each reads the row values and the alternative's values together, in enough operations to pay for a table
FEW = [
    "log(1 + (chooser.kind == 'a') * dest.jobs + chooser.flag * dest.parking_cost"
    " + (chooser.kind == 'b') * alt.is_cbd + chooser.flag * alt.is_cbd)"
]  # four distinct combinations of row values
EVERY = [
    "log(2 + dest.jobs * abs(chooser.x) + dest.parking_cost * chooser.x ** 2 + alt.is_cbd * abs(chooser.x))"
]  # a combination for each chooser


def test_a_sub_expression_of_row_and_alternative_values_is_a_table_and_the_plan_still_gives_the_engines_utilities(ctx):
    from test_utility_plan import _same_as_engine

    for utilities in (FEW, EVERY, [*FEW, "p.b * od.dist", *EVERY]):
        plan, _ = _same_as_engine(_model(utilities), ctx)
        assert len(plan.tables) == len([u for u in utilities if "log(" in u]) and plan.terms[0][1][0] == "table"
        assert utility_plan.table_rows(plan)
    assert not plan_utilities(_spec(["p.b * dest.jobs * chooser.x"])).tables  # a product is quicker made than read
    assert not plan_utilities(_spec(["log(1 + dest.jobs)"])).tables  # no row value
    assert not plan_utilities(_spec(["log(1 + od.dist * chooser.x + dest.jobs * chooser.x + 1 + 2)"])).tables  # a skim


def test_the_same_sub_expression_in_two_places_is_one_table():
    plan = plan_utilities(_spec([FEW[0], f"p.b * {FEW[0]}"]))
    assert len(plan.tables) == 1 and plan.terms[0][1] == plan.terms[1][1] == ("table", 0)


@pytest.mark.parametrize("utilities", [FEW, EVERY, [*FEW, "p.b * od.dist * chooser.x", *EVERY]])
def test_the_kernel_with_tables_gives_the_engines_utilities(ctx, plain, utilities):
    for drawn in (None, _drawn(40, 8)):
        _equal(*_both(_model(utilities, availability="dest.jobs > 1000 or chooser.x > 0"), ctx, drawn))


def test_tables_are_worked_out_in_blocks_when_they_would_be_large(ctx, plain, monkeypatch):
    calls = []
    real = utility_numba._factorize
    monkeypatch.setattr(utility_numba, "_factorize", lambda v: calls.append(len(v)) or real(v))
    whole = _both(_model(EVERY), ctx)
    assert calls == [40]  # a table row for each of the 40 choosers fits
    _equal(*whole)
    monkeypatch.setattr(utility_numba, "TABLE_BYTES", 1)
    monkeypatch.setattr(utility_numba, "MIN_BLOCK", 5)
    calls.clear()
    blocks = _both(_model(EVERY), ctx)
    assert len(calls) > 4 and min(calls) <= 5  # split in halves, down to MIN_BLOCK
    _equal(*blocks)


def test_choosers_with_the_same_row_values_share_a_row_of_the_table():
    values = np.array([[1.0, 2.0], [1.0, 3.0], [1.0, 2.0], [np.nan, 2.0], [np.nan, 2.0], [-0.0, 2.0], [0.0, 2.0]])
    code, first = utility_numba._factorize(values)
    assert code[0] == code[2] and code[3] == code[4] and code[5] == code[6]  # NaN is one value, -0 is 0
    assert len({code[0], code[1], code[3], code[5]}) == 4 and len(first) == 4
    assert (code[first] == np.arange(4)).all()
    assert utility_numba._factorize(np.empty((0, 3)))[0].size == 0
    assert utility_numba._factorize(np.ones((3, 0)))[0].tolist() == [0, 0, 0]


def test_a_hash_that_two_rows_share_falls_back_to_sorting_the_values(monkeypatch):
    values = np.array([[1.0, 2.0], [3.0, 4.0], [1.0, 2.0]])
    real = np.unique

    def collide(a, *args, **kwargs):  # every row hashes alike
        if getattr(a, "dtype", None) == np.uint64:
            a = np.zeros_like(a)
        return real(a, *args, **kwargs)

    monkeypatch.setattr(np, "unique", collide)
    code, first = utility_numba._factorize(values)
    assert code[0] == code[2] != code[1] and len(first) == 2


# ---------------------------------------------------------------- legs read along a row
def test_a_leg_from_each_zone_to_the_chooser_is_given_transposed_and_read_along_a_row():
    plan = plan_utilities(_spec(["p.b * od.dist", "p.c * dp.dist", "p.b * do.dist"]))
    assert [utility_plan.reads_a_column(leg) for leg in plan.legs] == [False, True, True]  # od, dp, do
    text = source(plan)
    assert "cell(S[0], e0, a)" in text and "cell(S[1], e1, a)" in text and "cell(S[2], e0, a)" in text


# ---------------------------------------------------------------- the sample kernel
def _sample_model(utilities=None, availability=None, priced=False, **sample):
    """A model that samples its zones; `priced`, with shadow prices by the chooser's kind."""
    spec = {
        "model": "place",
        "unit": "tours",
        "od": OD,
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "utilities": ["p.b_dist * od.dist", "p.b_dist * dp.dist", *(utilities or FEW)],
        "sample": {"size": 6, "spec": "place_sample.yaml", **sample},
    }
    if priced:
        spec["shadow_pricing"] = {"segment": "chooser.kind", "supply": "dest.jobs"}
    sampler = {k: v for k, v in spec.items() if k not in ("sample", "shadow_pricing")} | {"model": "place_sample"}
    if availability:
        sampler["availability"] = {"zone": availability}
    return compile_model(
        parse_spec(spec), {"b_dist": -0.3}, {SAMPLE_KEY: compile_model(parse_spec(sampler), {"b_dist": -0.3})}
    )


def _bound(model, ctx, kernel: bool, monkeypatch, fused: bool = True):
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1 if kernel else 10**12)
    if not fused:
        monkeypatch.setattr(BoundModel, "_fused_sample", lambda *a, **k: None)
    return model.bind(ctx, draws=RandomStreams(5).step("place.sample"))


@pytest.mark.parametrize("utilities", [FEW, EVERY])
@pytest.mark.parametrize("cap", [False, True])
def test_the_sample_kernel_draws_the_sample_the_engine_draws(ctx, plain, monkeypatch, utilities, cap):
    model = _sample_model(utilities, availability="dest.jobs > 1000 or chooser.x > 0.5", cap_at_available=cap)
    plan, _ = model.submodels[SAMPLE_KEY].sample_kernel()
    assert plan.tables
    fused = _bound(model, ctx, True, monkeypatch)
    by_utilities = _bound(model, ctx, True, monkeypatch, fused=False)  # the sample model's utilities from a kernel
    numpy_ = _bound(model, ctx, False, monkeypatch)
    assert fused.picks.sum() > 0
    for other in (by_utilities, numpy_):
        assert np.array_equal(fused.drawn, other.drawn) and np.array_equal(fused.picks, other.picks)
        assert np.allclose(fused.pick_prob, other.pick_prob, rtol=1e-12, atol=0)


def test_the_sample_kernel_draws_for_every_chooser_of_a_group_of_like_choosers(ctx, plain, monkeypatch):
    model = _sample_model(["p.b_dist * dest.jobs / 1000"])
    bound = BoundModel(model, ctx, ctx.table("tours"), build=False)
    _, first, _ = bound._computed_alike(model.submodels[SAMPLE_KEY], None)
    assert 1 < len(first) < bound.n  # the sample model computes fewer rows than there are choosers
    fused, numpy_ = _bound(model, ctx, True, monkeypatch), _bound(model, ctx, False, monkeypatch)
    assert np.array_equal(fused.drawn, numpy_.drawn) and np.array_equal(fused.picks, numpy_.picks)


def _prices(ctx):
    zones = ctx.table("zones")[ctx.id_column("zones")].to_numpy()
    values = np.random.default_rng(3).normal(0, 1, (2, len(zones)))
    values[0, ::4] = values[1, 1::4] = -np.inf  # no supply, so closed
    return ShadowPrices(zones, ("a", "b"), values)


def _with_and_without(model, ctx, monkeypatch, method, shadow=None):
    """The model bound with its sample from the sample kernel, and from the probabilities NumPy works out."""
    out = []
    with np.errstate(over="ignore"):  # the kernel run as plain Python mixes its keys in NumPy's scalars
        for cells in (1, 10**12):
            monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", cells)
            draws = RandomStreams(5).step("place.sample")
            out.append(model.bind(ctx, draws=draws, sample_method=method, shadow=shadow, skip_stranded=True))
    return out


def _same_sample(a, b):
    assert a.picks.sum() > 0
    assert np.array_equal(a.drawn, b.drawn) and np.array_equal(a.picks, b.picks)
    assert np.allclose(a.pick_prob, b.pick_prob, rtol=1e-12, atol=0)


@pytest.mark.parametrize("cap", [False, True])
@pytest.mark.parametrize("priced", [False, True])
@pytest.mark.parametrize("method", ["poisson", "replacement"])
def test_the_sample_kernel_draws_poisson_samples_and_adds_shadow_prices_as_the_engine_does(
    ctx, plain, monkeypatch, method, priced, cap
):
    available = "dest.jobs > 1000 or chooser.x > 0.5"
    model, prices = _sample_model(FEW, available, priced, cap_at_available=cap), _prices(ctx) if priced else None
    real, ran = BoundModel._fused_sample, []
    monkeypatch.setattr(BoundModel, "_fused_sample", lambda *a: ran.append(real(*a)) or ran[-1])
    fused, numpy_ = _with_and_without(model, ctx, monkeypatch, method, prices)
    assert ran[0] is not None and ran[1] is None
    _same_sample(fused, numpy_)


def test_a_poisson_sample_of_the_kernel_that_comes_up_empty_takes_the_likeliest_zones(ctx, plain, monkeypatch):
    model = _sample_model(FEW, size=1)
    fused, numpy_ = _with_and_without(model, ctx, monkeypatch, "poisson")
    _same_sample(fused, numpy_)
    alone = (numpy_.picks.sum(axis=1) == 1) & (numpy_.pick_prob.max(axis=1) == 1.0)
    assert alone.sum() > 3  # with one draw each, about a third of the samples come up empty


def test_a_poisson_sample_with_more_zones_than_the_kernel_made_room_for_is_drawn_again(ctx, plain, monkeypatch):
    monkeypatch.setattr(utility_numba.PoissonDraws, "width", lambda self, limit: 2)
    fused, numpy_ = _with_and_without(_sample_model(FEW), ctx, monkeypatch, "poisson")
    assert fused.drawn.shape[1] > 2
    _same_sample(fused, numpy_)


def test_the_sample_kernel_reports_a_chooser_with_nothing_available_as_the_engine_does(ctx, plain, monkeypatch):
    model = _sample_model(availability="chooser.kind == 'a'")
    errors = []
    for kernel in (True, False):
        with pytest.raises(choicegraph.DataError, match="have no available alternative") as raised:
            _bound(model, ctx, kernel, monkeypatch)
        errors.append(str(raised.value))
    assert (
        errors[0].split(", e.g.")[0] == errors[1].split(", e.g.")[0]
    )  # the same count; the example ids are a few of them


def test_a_sample_model_with_givens_has_no_sample_kernel_and_is_computed_by_the_utility_kernel(monkeypatch):
    import ast

    real = utility_plan.plan_utilities

    def with_a_given(spec, text=frozenset()):
        plan = real(spec, text)
        plan.givens.append(ast.parse("1", mode="eval").body)
        return plan

    monkeypatch.setattr(utility_plan, "plan_utilities", with_a_given)
    sampler = _sample_model().submodels[SAMPLE_KEY]
    assert isinstance(sampler.sample_kernel(), str) and isinstance(sampler.utility_kernel(), tuple)


def test_the_arrays_of_a_sample_and_table_warm_up_have_the_types_of_a_run(ctx, monkeypatch):
    model = _sample_model([*FEW, *EVERY]).submodels[SAMPLE_KEY]
    plan = plan_utilities(model.spec)
    assert plan.tables and plan.legs
    seen: list = []
    warm = lambda self, args, check=False: seen.append(((self._name, self._compiled.__name__), args)) or (0.0, False)
    monkeypatch.setattr(kernel_runtime.CompiledKernel, "warm", warm)
    monkeypatch.setattr(kernel_runtime, "_load", _plain)
    utility_numba.warm_sample(plan)
    utility_numba.warm(plan)
    bound = BoundModel(model, ctx, ctx.table("tours"), build=False, terms=False)
    shape = bound.n, bound.J
    inputs = utility_inputs(plan, bound)
    utility_numba.kernel(plan)(inputs, np.empty(shape), np.empty(shape), np.empty(shape, dtype=bool))
    utility_numba.sample_kernel(plan)(inputs, np.arange(bound.n + 1), np.zeros((bound.n, 4)), False, 4)
    by_kernel: dict = {}
    for name, args in seen:
        by_kernel.setdefault(name, []).append(args)
    assert len(by_kernel) == 4  # the utilities, the sample, and the tables of each
    for runs in by_kernel.values():
        assert len(runs) >= 2  # the warm-up, then the run (once for each pair of periods)
        warm_args, run_args = runs[0], runs[1]
        for warm_arg, run_arg in zip(warm_args, run_args):
            if isinstance(warm_arg, tuple):  # the legs' matrices: the warm-up has a skim store's, read-only float32
                assert all(str(numba.typeof(m)) == "readonly array(float32, 2d, C)" for m in warm_arg)
            else:
                assert numba.typeof(warm_arg) == numba.typeof(run_arg)


@pytest.mark.slow
@pytest.mark.parametrize("utilities", [FEW, EVERY])
def test_the_compiled_sample_kernel_draws_the_engines_sample(ctx, monkeypatch, utilities):
    model = _sample_model(utilities, availability="dest.jobs > 1000 or chooser.x > 0.5", cap_at_available=True)
    fused, numpy_ = _bound(model, ctx, True, monkeypatch), _bound(model, ctx, False, monkeypatch)
    assert fused.picks.sum() > 0
    assert np.array_equal(fused.drawn, numpy_.drawn) and np.array_equal(fused.picks, numpy_.picks)
    assert np.allclose(fused.pick_prob, numpy_.pick_prob, rtol=1e-12, atol=0)
    _same_sample(*_with_and_without(_sample_model(utilities, None, True), ctx, monkeypatch, "poisson", _prices(ctx)))
    plan, _ = model.submodels[SAMPLE_KEY].sample_kernel()
    assert utility_numba.warm_sample(plan)[0] >= 0 and utility_numba.warm(plan)[0] >= 0  # and `choicegraph compile`


@pytest.mark.slow
@pytest.mark.parametrize("utilities", [FEW, EVERY])
def test_the_compiled_kernel_with_tables_gives_the_engines_utilities(ctx, monkeypatch, utilities):
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)
    model = _model([*utilities, "p.b * dp.dist"], availability="dest.jobs > 1000")
    _equal(*_both(model, ctx))
    _equal(*_both(model, ctx, drawn=_drawn(40, 8)))


def test_a_kernel_is_ready_by_the_types_numba_compiles_for():
    a = np.zeros((3, 2), dtype=np.float32)
    frozen = a.copy()
    frozen.flags.writeable = False
    others = [
        a.astype(np.float64),  # width
        a[:, 0],  # dimensions
        np.asfortranarray(a),  # layout
        a[:, ::2],  # not contiguous at all
        frozen,  # cannot be written
    ]
    types = [kernel_runtime._types((a, (frozen, 1)))] + [kernel_runtime._types((x, (frozen, 1))) for x in others]
    assert len(set(types)) == len(types)  # each of them is a type of its own
    assert kernel_runtime._types((a.copy(), (frozen, 1))) == types[0]  # a copy of the same kind is the same
    typeof = [numba.typeof(x) for x in (a, *others)]
    assert len(set(typeof)) == len(typeof)  # as Numba tells them apart
