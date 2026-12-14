"""The fast bind path gives the same numbers as the straightforward one.

bind() groups time periods once per bind (PeriodGroups) and codes parameter
indexes as integers once per bind. The reference versions below are the
code these replaced: every result must match them bit for bit.
"""

import ast
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from choicegraph import compile_model, load_spec  # noqa: E402
from choicegraph.data import DataContext, PeriodGroups  # noqa: E402
from choicegraph.engine import BoundModel  # noqa: E402
from choicegraph.spec import Ref  # noqa: E402
from toy_data import build_context, build_fractional_context  # noqa: E402

EX = ROOT / "examples"


# ---------------------------------------------------------------- reference implementations
class _RawPeriods(np.ndarray):
    """Plain per-row period labels; broadcast() as the original engine did."""

    def broadcast(self, shape):
        return np.broadcast_to(np.asarray(self)[:, None], shape)


def _reference_od(self, key):
    value = self.spec.od.get(key)
    if isinstance(value, Ref):
        out = self._resolve(value, template=False)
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
                idx.append(self._resolve(Ref(e.value.id, e.attr), template=False).astype(str).astype(object))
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
        m.setattr(BoundModel, "_od", _reference_od)
        m.setattr(BoundModel, "_param", _reference_param)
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
        "specs/tour_mode_wtp.yaml",  # indexed parameters by alternative and income group
        "specs/tour_mode.yaml",  # parameters indexed by tour purpose
    ],
)
def test_mode_and_choice_models_match_the_reference(ctx, spec, monkeypatch):
    _check_same(compile_model(load_spec(EX / spec)), ctx, monkeypatch)


def test_destination_model_with_logsums_matches_the_reference(ctx, monkeypatch):
    dest = compile_model(
        load_spec(EX / "specs/work_destination.yaml"),
        submodels={"tour_mode": compile_model(load_spec(EX / "specs/tour_mode_wtp.yaml"))},
    )
    _check_same(dest, ctx, monkeypatch)


@pytest.mark.parametrize("spec", ["specs/car_ownership.yaml"])
def test_fractional_segments_match_the_reference(spec, monkeypatch):
    _check_same(compile_model(load_spec(EX / spec)), build_fractional_context(), monkeypatch)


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
def test_grouped_period_lookup_equals_row_by_row(ctx):
    skims = ctx.skims
    rng = np.random.default_rng(11)
    n = 5000
    orig, dest = rng.choice(skims.zone_ids, n), rng.choice(skims.zone_ids, n)
    period = rng.choice(skims.periods(), n)
    labels, codes = np.unique(period, return_inverse=True)
    groups = PeriodGroups(labels, codes)
    for name in sorted(skims.names()):
        direct = skims.lookup(name, orig, dest, period)
        assert np.array_equal(skims.lookup(name, orig, dest, groups), direct), name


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
    slow = skims.lookup("car_time", o, d, np.broadcast_to(period[:, None], shape))
    assert fast.shape == shape
    assert np.array_equal(fast, slow)
