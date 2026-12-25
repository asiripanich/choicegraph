"""The fast bind path gives the same numbers as the straightforward one.

bind() groups time periods once per bind (PeriodGroups) and codes parameter
indexes as integers once per bind. The reference versions below are the
code these replaced: every result must match them bit for bit.
"""

import ast

import numpy as np
import polars as pl
import pytest

from choicegraph.data import DataContext, PeriodGroups, factorise, key_text, key_texts
from choicegraph.engine import compile_model
from choicegraph.errors import DataError
from choicegraph.evaluator import Evaluator
from choicegraph.shadow import ShadowPrices
from choicegraph.spec import parse_spec
from choicegraph.spec_files import load_spec
from choicegraph.spec_tree import Ref
from toy_data import MODE7, SPECS, build_context, build_fractional_context


# ---------------------------------------------------------------- reference implementations
class _RawPeriods(np.ndarray):
    """Plain per-row period labels; broadcast() as the original engine did."""

    def broadcast(self, shape):
        return np.broadcast_to(np.asarray(self)[:, None], shape)


def _reference_od(self, key):
    value = self.spec.od.get(key)
    if isinstance(value, Ref):
        out = self.resolve(value, template=False)
    else:
        out = np.full(self.n, value)
    return np.asarray(out).view(_RawPeriods) if key in ("period", "back_period") else out


def _reference_param(self, node, template):
    sub = node if isinstance(node, ast.Subscript) else None
    name = (sub.value if sub else node).attr
    idx = []
    if sub is not None:
        elts = sub.slice.elts if isinstance(sub.slice, ast.Tuple) else [sub.slice]
        for e in elts:
            if isinstance(e, ast.Constant):
                idx.append(np.full(self.n, str(e.value), dtype=object))
            else:
                idx.append(self.resolve(Ref(e.value.id, e.attr), template=False).astype(str).astype(object))
    cache_key = ("param", ast.unparse(node))
    if cache_key not in self._cache:
        if not idx:
            values = np.full(self.n, self.compiled.parameter(name, ()))
        else:
            joined = idx[0] if len(idx) == 1 else np.array(["/".join(t) for t in zip(*idx)], dtype=object)
            uniq, inverse = np.unique(joined.astype(str), return_inverse=True)
            lookup = np.array(
                [self.compiled.parameter(name, tuple(u.split("/")) if len(idx) > 1 else (u,)) for u in uniq]
            )
            values = lookup[inverse.ravel()] if self.n else np.empty(0)
        self._cache[cache_key] = values
    values = self._cache[cache_key]
    return values[:, None] if template else values


def _results(model, ctx):
    b = model.bind(ctx)
    return {"beta": b.beta, "utilities": b.utilities(), "probabilities": b.probabilities(), "logsums": b.logsums()}


def _check_same(model, ctx, monkeypatch):
    fast = _results(model, ctx)
    with monkeypatch.context() as m:
        m.setattr(Evaluator, "od", _reference_od)
        m.setattr(Evaluator, "_param", _reference_param)
        ref = _results(model, ctx)
    for key in fast:
        assert np.array_equal(fast[key], ref[key], equal_nan=True), key


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=1500)


# ---------------------------------------------------------------- whole models
@pytest.mark.parametrize(
    "spec",
    [
        MODE7,  # indexed parameters by alternative and income group
        SPECS / "tour_mode.yaml",  # parameters indexed by tour purpose
    ],
)
def test_mode_and_choice_models_match_the_reference(ctx, spec, monkeypatch):
    _check_same(compile_model(load_spec(spec)), ctx, monkeypatch)


def test_destination_model_with_logsums_matches_the_reference(ctx, monkeypatch):
    dest = compile_model(
        load_spec(SPECS / "work_destination.yaml"),
        submodels={"tour_mode": compile_model(load_spec(MODE7))},
    )
    _check_same(dest, ctx, monkeypatch)


@pytest.mark.parametrize("spec", [SPECS / "car_ownership.yaml"])
def test_fractional_segments_match_the_reference(spec, monkeypatch):
    _check_same(compile_model(load_spec(spec)), build_fractional_context(), monkeypatch)


@pytest.mark.parametrize("ages", [90, 3000], ids=["few keys", "more keys than choosers"])
def test_indexed_coefficients_match_the_reference(tmp_path, monkeypatch, ages):
    rng = np.random.default_rng(5)
    n = 1500
    age, band = rng.integers(0, ages, n), rng.choice(["low", "high"], n)
    (tmp_path / "c.csv").write_text(
        "name,index,value\n" + "".join(f"b,{a}/{g},{rng.normal()}\n" for a in range(ages) for g in ("low", "high"))
    )
    (tmp_path / "mode.yaml").write_text(
        "model: mode\nunit: persons\nalternatives: [walk, car]\nattributes: {walk: {walks: 1}}\n"
        'utilities: ["walks * p.b[chooser.age, chooser.band]"]\ncoefficients: c.csv\n'
    )
    persons = pl.DataFrame({"person_id": np.arange(n), "age": age, "band": band})
    _check_same(
        compile_model(load_spec(tmp_path / "mode.yaml")),
        DataContext({"persons": persons}, {"persons": "person_id"}),
        monkeypatch,
    )


# ---------------------------------------------------------------- skim lookups
def _cells(skims, name, orig, dest, period):
    """A lookup one cell at a time, straight from the matrices."""
    zones = list(zip(skims.positions(orig).ravel(), skims.positions(dest).ravel(), period.ravel()))
    return np.array([skims.matrix(name, p)[o, d] for o, d, p in zones]).reshape(orig.shape)


def test_grouped_period_lookup_equals_row_by_row(ctx):
    skims = ctx.skims
    rng = np.random.default_rng(11)
    n = 5000
    orig, dest = rng.choice(skims.zone_ids, n), rng.choice(skims.zone_ids, n)
    period = rng.choice(skims.periods(), n)
    labels, codes = np.unique(period, return_inverse=True)
    groups = PeriodGroups(labels, codes)
    for name in sorted(skims.names()):
        direct = _cells(skims, name, orig, dest, period)
        assert np.array_equal(skims.lookup(name, orig, dest, groups), direct), name
        assert np.array_equal(skims.lookup(name, orig, dest, period), direct), name  # a label for each row
        one = np.full(n, labels[0])
        assert np.array_equal(skims.lookup(name, orig, dest, labels[0]), _cells(skims, name, orig, dest, one)), name


def test_a_lookup_refuses_a_period_the_skims_lack(ctx):
    one = ctx.skims.zone_ids[:1]
    for zones in (one, one[:0]):  # a lookup of no rows too
        with pytest.raises(DataError, match="skim 'car_time' has no period 'XX'"):
            ctx.skims.lookup("car_time", zones, zones, "XX")


def test_grouped_period_lookup_broadcasts_over_alternatives(ctx):
    skims = ctx.skims
    rng = np.random.default_rng(12)
    n, J = 300, len(skims.zone_ids)
    shape = (n, J)
    orig = rng.choice(skims.zone_ids, n)
    period = rng.choice(skims.periods(), n)
    labels, codes = np.unique(period, return_inverse=True)
    o = np.broadcast_to(orig[:, None], shape)
    d = np.broadcast_to(skims.zone_ids[None, :], shape)
    fast = skims.lookup("car_time", o, d, PeriodGroups(labels, codes).broadcast(shape))
    slow = _cells(skims, "car_time", o, d, np.broadcast_to(period[:, None], shape))
    assert fast.shape == shape
    assert np.array_equal(fast, slow)


# ---------------------------------------------------------------- a block of the matrix
def _zone_model(period, back_period, terms, **od):
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives_from": "zones",
            "alternatives": ["zone"],
            "od": {"orig": "chooser.home", "period": period, "back_period": back_period, **od},
            "utilities": [f"p.one * ({t})" for t in terms],
        }
    )
    return compile_model(spec, {"one": 1.0})


def _zone_context(coded: bool):
    from choicegraph.data import CodedMatrix, Skims

    rng = np.random.default_rng(3)
    zone_ids = np.array([40, 7, 19, 3, 88, 21])  # neither sorted nor one after another
    Z = len(zone_ids)
    mats = {}
    for period in ("AM", "IP"):
        m = rng.random((Z, Z)).astype(np.float32)  # not symmetric: the two directions differ
        if coded:
            values, codes = np.unique(m, return_inverse=True)
            mats[("time", period)] = CodedMatrix(codes.reshape(Z, Z).astype(np.uint8), values)
        else:
            mats[("time", period)] = m
    tours = pl.DataFrame(
        {
            "tour_id": np.arange(1, 41),
            "home": rng.choice(zone_ids, 40),
            "period": rng.choice(["AM", "IP"], 40),
            "am": ["AM"] * 40,
        }
    )
    zones = pl.DataFrame({"zone_id": zone_ids[::-1].copy()})  # the alternatives in another order than the skims
    return DataContext(
        {"tours": tours, "zones": zones}, {"tours": "tour_id", "zones": "zone_id"}, {}, Skims(zone_ids, mats), "zones"
    )


# each leg with its own weight, so a leg read the wrong way round or at the wrong period changes the sum
TERMS = ["od.time", "2 * do.time", "4 * od_back.time", "8 * do_out.time", "16 * od.time__IP - 32 * do.time__IP"]


@pytest.mark.parametrize("coded", [False, True], ids=["float32", "coded"])
@pytest.mark.parametrize(
    "period, back_period, blocks",
    [
        ("chooser.am", "IP", True),  # one period for every chooser, in a column and as a constant
        ("chooser.period", "chooser.period", False),  # periods differ between choosers: only the fixed-period skims
    ],
    ids=["one period", "periods differ"],
)
def test_skims_to_every_alternative_read_as_a_block_are_the_cells_read_one_by_one(
    monkeypatch, coded, period, back_period, blocks
):
    ctx, model = _zone_context(coded), _zone_model(period, back_period, TERMS)
    read = []
    block = Evaluator._skim_block

    def counted(self, ref, per, outbound):
        out = block(self, ref, per, outbound)
        read.append((str(ref), out is not None))
        return out

    monkeypatch.setattr(Evaluator, "_skim_block", counted)
    fast = model.bind(ctx).utilities()
    as_block = {name for name, done in read if done}
    legs = {name for name, _ in read}
    assert legs == {"od.time", "do.time", "od_back.time", "do_out.time", "od.time__IP", "do.time__IP"}
    assert as_block >= {"od.time__IP", "do.time__IP"}  # a fixed period is one period whatever the choosers'
    assert (as_block == legs) == blocks
    monkeypatch.setattr(Evaluator, "_skim_block", lambda *a: None)
    assert np.array_equal(fast, model.bind(ctx).utilities())
    assert fast.shape == (40, 6)


@pytest.mark.parametrize("coded", [False, True], ids=["float32", "coded"])
def test_legs_to_every_via_zone_read_as_a_block_are_the_cells_read_one_by_one(monkeypatch, coded):
    ends = {"via": "alt", "dest": "chooser.home"}
    model = _zone_model("chooser.am", "IP", ["ov.time", "2 * vd.time", "4 * dv.time", "8 * vo.time"], **ends)
    ctx = _zone_context(coded)
    fast = model.bind(ctx).utilities()
    monkeypatch.setattr(Evaluator, "_skim_block", lambda *a: None)
    assert np.array_equal(fast, model.bind(ctx).utilities())


def test_two_zone_levels_are_never_read_as_a_block():
    """Skims between small zones have no whole matrix: `whole` is another object, and the cells are looked up."""
    ctx, model = _zone_context(False), _zone_model("chooser.am", "IP", ["od.time"])

    class Wrapped(type(ctx.skims)):
        @property
        def whole(self):
            return ctx.skims

    inner = ctx.skims
    wrapped = Wrapped(inner.zone_ids, inner._m)
    bound = model.bind(DataContext(ctx.tables, ctx.ids, {}, wrapped, "zones"))
    ref = next(r for r in model.spec.requires() if r.ns == "od")
    assert bound._skim_block(ref, bound.od("period"), True) is None
    assert np.array_equal(bound.utilities(), model.bind(ctx).utilities())


@pytest.mark.parametrize(
    "values",
    [["work", "Work", "eat", "", "work"], ["\uffff", "\U0001f600", "z", "\xe9"], ["b", None, "a"], [True, None, 3], []],
    ids=["text", "code points", "a null", "mixed", "empty"],
)
def test_text_is_coded_in_the_order_numpy_sorts_it(values):
    column = np.array(values, dtype=object)
    labels, codes = np.unique(column.astype(str), return_inverse=True)
    found, at = factorise(column)
    assert found.tolist() == labels.tolist() and found.dtype.kind == "U"
    assert at.tolist() == codes.tolist() and at.dtype == np.int64


def test_periods_are_grouped_alike_however_they_are_given():
    labels = ["AM", "PM", "AM", "EA"]
    for given in (labels, np.array(labels), np.array(labels, dtype=object)):
        groups = PeriodGroups.of(given, (4,))
        assert groups.labels.tolist() == ["AM", "EA", "PM"] and groups.codes.tolist() == [0, 2, 0, 1]
    blank = PeriodGroups.of(np.array(["PM", float("nan"), 5, "PM"], dtype=object), (4,))  # as Pandas may hold text
    assert blank.labels.tolist() == ["5", "PM", "nan"] and blank.codes.tolist() == [1, 2, 0, 1]
    one = PeriodGroups.of("AM", (2, 3))
    assert one.labels.tolist() == ["AM"] and one.codes.tolist() == [[0, 0, 0]] * 2
    wide = PeriodGroups.of(np.array([["PM"], ["AM"]], dtype=object), (2, 3))
    assert wide.codes.tolist() == [[1, 1, 1], [0, 0, 0]]


def test_numbers_are_coded_in_the_order_of_the_numbers():
    labels, codes = factorise(np.array([10, 2, 10, -1]))
    assert labels.tolist() == ["-1", "2", "10"] and codes.tolist() == [2, 1, 2, 0]


def test_a_whole_number_has_the_same_label_as_a_float():
    """NumPy reads a column of codes with an empty cell as floats."""
    labels, codes = factorise(np.array([10.0, 2.0, np.nan, -1.0, 0.0, -0.0, 2.5, np.nan]))
    assert labels.tolist() == ["-1", "0", "2", "2.5", "10", "nan"]
    assert codes.tolist() == [4, 2, 5, 0, 1, 1, 3, 5]
    assert factorise(np.array([0.1, 3.0], dtype=np.float32))[0].tolist() == ["0.1", "3"]


@pytest.mark.parametrize(
    ("column", "texts"),
    [
        (pl.Series([1, 2, None]), ["1", "2", None]),
        (pl.Series([1.0, 2.5, None]), ["1", "2.5", None]),
        (pl.Series(["1.0", "None", None]), ["1", "None", None]),
        (pl.Series(["b", "a", None], dtype=pl.Enum(["b", "a"])), ["b", "a", None]),
        (pl.Series([True, None, False]), ["True", None, "False"]),
        (pl.Series([], dtype=pl.Float64), []),
    ],
    ids=["whole numbers", "floats", "text", "enum", "true or false", "empty"],
)
def test_key_texts_of_a_column(column, texts):
    got = key_texts(column)
    assert got.to_list() == texts and got.dtype == pl.String


@pytest.mark.parametrize("row", ["true", "True", True])
def test_a_true_or_false_column_finds_its_row_however_the_word_is_written(row):
    raw = {"model": "m", "unit": "persons", "alternatives": ["car", "bus"], "utilities": ["p.t[chooser.k, alt]"]}
    rows = {"name": ["t", "t"], "index": [str(row), "*"], "value": [None, None], "car": [2.0, 0.5], "bus": 0.0}
    ctx = DataContext({"persons": pl.DataFrame({"person_id": [1, 2], "k": [True, False]})}, {"persons": "person_id"})
    bound = compile_model(parse_spec(raw), pl.DataFrame(rows)).bind(ctx)
    assert bound.utilities()[:, 0].tolist() == [2.0, 0.5]
    assert (key_texts(pl.Series([True, False, None])) == key_text(row)).to_list() == [True, False, None]
    assert (key_texts(pl.Series(["true", "false"])) == key_text(row)).to_list() == [True, False]


def test_a_segment_has_one_label_whether_or_not_a_chooser_beside_it_has_none():
    raw = {"model": "place", "unit": "persons", "alternatives": ["zone"], "alternatives_from": "zones"}
    raw |= {"utilities": ["dest.jobs"], "shadow_pricing": {"segment": "chooser.seg", "supply": "dest.jobs"}}
    model = compile_model(parse_spec(raw), {})
    persons = pl.DataFrame({"person_id": [1, 2, 3, 4], "seg": [1, 2, None, 1]})
    zones = pl.DataFrame({"zone_id": [1, 2], "jobs": [1.0, 2.0]})
    ctx = DataContext({"persons": persons, "zones": zones}, {"persons": "person_id", "zones": "zone_id"})
    chunks = [model.bind(ctx, persons[rows]).shadow_segments().tolist() for rows in (slice(0, 2), slice(2, 4))]
    assert chunks == [["1", "2"], ["nan", "1"]]


@pytest.mark.parametrize("text", [False, True])
def test_each_chooser_gets_the_prices_of_their_segment(ctx, text):
    seg = np.random.default_rng(3).integers(0, 12, 1500)
    tours = ctx.table("tours").with_columns(size=pl.Series(seg), seg=pl.Series(seg.astype(str) if text else seg))
    raw = {"model": "place", "unit": "tours", "od": {"orig": "chooser.home_zone", "period": "AM"}}
    raw |= {"alternatives_from": "zones", "alternatives": ["zone"], "utilities": ["-od.dist"]}
    raw |= {"shadow_pricing": {"segment": "chooser.seg", "supply": "dest.jobs * chooser.size"}}
    bound = compile_model(parse_spec(raw), {}).bind(ctx.with_table("tours", tours))
    zones, segments = ctx.table("zones"), tuple(str(s) for s in range(12, -1, -1))  # nobody is in segment 12
    prices = ShadowPrices(zones["zone_id"].to_numpy(), segments, np.random.default_rng(4).normal(0, 1, (13, bound.J)))
    assert bound.shadow_segments().tolist() == seg.astype(str).tolist()
    assert np.array_equal(bound.with_shadow(prices).utilities(), bound.utilities() + prices.values[12 - seg])
    supply = np.outer([0, *range(11, -1, -1)], zones["jobs"].to_numpy())
    assert np.array_equal(bound.shadow_supply_rows(segments), supply)
    with pytest.raises(ValueError, match="shadow prices have no segment"):
        bound.with_shadow(ShadowPrices.zeros(prices.zone_ids, segments[2:]))
