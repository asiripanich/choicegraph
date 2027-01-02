"""Skims larger than the memory: a step reads each matrix once and keeps the values of its trips, for one zone level and two."""

import numpy as np
import polars as pl
import pytest

from choicegraph import SkimStore, large_skims, skimstore
from choicegraph.core.choices.choice import trip_ends
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.skimstore import SkimStack, SkimStoreWriter
from choicegraph.spec import parse_spec
from choicegraph.two_zone_skims import SmallZones, SmallZonesWriter, TwoZoneSkims

PINNED = "od.TIME__PM"
LARGE = np.array([70, 10, 40, 20])
SMALL = np.array([301, 105, 222, 110, 190, 404, 250, 333, 127, 180, 290, 111])
LARGE_OF = np.array([10, 20, 10, 40, 70, 20, 10, 40, 70, 70, 10, 20])


def store(folder, scale=1.0):
    rng = np.random.default_rng(3)
    with SkimStoreWriter(folder, LARGE) as w:
        for name in ("DISTWALK", "DIST"):
            w.add(name, None, rng.uniform(1, 30, (4, 4)))
        for period in ("AM", "PM"):
            w.add("TIME", period, scale * rng.uniform(2, 60, (4, 4)))
    return SkimStore(folder)


@pytest.fixture(params=["one level", "two levels", "a store over another"])
def skims(request, tmp_path):
    large = store(tmp_path / "large")
    if request.param == "one level":
        return large
    if request.param == "a store over another":
        large = SkimStack(large, store(tmp_path / "over", scale=2.0))
    rng = np.random.default_rng(4)
    with SmallZonesWriter(tmp_path / "small", SMALL, LARGE_OF) as w:
        for names in (["DISTWALK"], ["BIKE"]):  # large zones have the first too
            o, d = np.nonzero(rng.random((12, 12)) < 0.3)
            w.add_pairs(SMALL[o], SMALL[d], {name: rng.uniform(0.1, 20, len(o)) for name in names})
    return TwoZoneSkims(large, SmallZones.open(tmp_path / "small"))


def tours_model(skims):
    """A model with every kind of leg, 60 tours, and the data it reads."""
    two = isinstance(skims, TwoZoneSkims)
    legs = ["od.TIME", "do.TIME", "od.DISTWALK", "do.DISTWALK", PINNED, *(["od.BIKE", "do.BIKE"] if two else [])]
    raw = {
        "model": "mode",
        "unit": "tours",
        "od": {
            "orig": "chooser.home_zone",
            "dest": "chooser.dest_zone",
            "period": "chooser.period",
            "back_period": "chooser.back_period",
        },
        "alternatives": ["car", "bus"],
        "attributes": {"car": {"is_car": 1}, "bus": {"is_bus": 1}},
        "utilities": [*(f"is_car * p.b * {leg}" for leg in legs), "is_bus * p.b * dest.jobs", "is_bus * p.b * do.DIST"],
    }
    model = compile_model(parse_spec(raw), {"b": -0.1})
    rng, n = np.random.default_rng(8), 60
    zones, periods = skims.zone_ids, np.array(["AM", "PM"])
    tours = pl.DataFrame(
        {
            "tour_id": np.arange(n),
            "home_zone": rng.choice(zones, n),
            "dest_zone": rng.choice(zones, n),
            "period": rng.choice(periods, n),
            "back_period": rng.choice(periods, n),
        }
    )
    jobs = pl.DataFrame({"zone_id": zones, "jobs": rng.uniform(1, 90, len(zones))})
    ctx = DataContext({"tours": tours, "zones": jobs}, {"tours": "tour_id", "zones": "zone_id"}, skims=skims)
    return model, tours, ctx


@pytest.mark.parametrize("kernel", [True, False], ids=["Numba", "NumPy"])
@pytest.mark.parametrize("few", [0, 10**9], ids=["the pages wanted", "the whole matrix"])
@pytest.mark.parametrize("own", [True, False], ids=["the model itself", "for every period"])
def test_a_step_reads_each_matrix_once_and_computes_the_same(skims, own, few, kernel, plain_logsums, monkeypatch):
    model, tours, ctx = tours_model(skims)
    given = pl.DataFrame({"period": ["AM", "AM", "PM"], "back_period": ["AM", "PM", "PM"]})

    raw = {"model": "time", "unit": "tours", "alternatives": ["a", "b"], "utilities": ["chooser.home_zone"]}
    chooses = compile_model(parse_spec(raw), {})  # a model that reads the logsum
    if not kernel:
        monkeypatch.setattr("choicegraph.engine.KERNEL_MIN_PAIRS", 10**9)

    def logsums() -> np.ndarray:
        if own:
            return np.concatenate(
                [model.row_logsums(ctx, 20, lambda s, k=k: tours[k : k + 20][s]) for k in (0, 20, 40)]
            )
        base = tours.drop(given.columns)
        return np.concatenate([model.repeated_logsums(ctx, base[k : k + 20], given) for k in (0, 20, 40)])

    want = logsums()
    monkeypatch.setattr(skimstore, "FEW", few)
    read = []
    each = SkimStore.cells_of
    monkeypatch.setattr(SkimStore, "stay", lambda self, names: False)
    monkeypatch.setattr(
        SkimStore, "cells_of", lambda self, wanted: each(self, [read.append((id(self), *w[0])) or w for w in wanted])
    )
    slices = [tours[k : k + 20] for k in (0, 20, 40)]
    with large_skims.gathering(trip_ends(model if own else chooses, lambda: slices, lambda part: (part, ctx))):
        got = logsums()
    assert np.array_equal(got, want)
    assert read and len(read) == len(set(read))  # by the first chunk, for the ones after it
    assert np.array_equal(logsums(), want) and large_skims.GATHERING.get() is None


@pytest.mark.parametrize("limit", [None, 300], ids=["at once", "a few pairs at a time"])
@pytest.mark.parametrize("varies", ["dest", "orig"])
def test_a_sample_of_zones_is_computed_from_the_values_between_its_pairs(
    skims, varies, limit, plain_logsums, monkeypatch
):
    model, tours, ctx = tours_model(skims)
    rng = np.random.default_rng(6)
    row, zone = np.repeat(np.arange(60), 5), rng.integers(0, len(skims.zone_ids), 300)

    def logsums() -> np.ndarray:
        return model.kernel_logsums(ctx, tours, row, skims.zone_ids, zone, varies=varies)

    want = logsums()
    monkeypatch.setattr(SkimStore, "stay", lambda self, names: False)
    monkeypatch.setattr(SkimStore, "expect", None)  # no matrix is read by the kernel itself
    with large_skims.gathering(lambda *of: [], limit):
        assert np.array_equal(logsums(), want)
