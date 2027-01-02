"""The shadow pricing of several runs side by side (core.compare_results.shadow_pricing), beside what the runs saved."""

from dataclasses import replace

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.compare_results.shadow_pricing import Priced, side_by_side
from choicegraph.core.saved.results import Results
from shadow_project import TARGETS, core, make

MODEL = "workplace_location"
METHODS = ("expected", "ctramp", "daysim", "simulation")


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """One run by each method, and one with no shadow prices."""
    out = {}
    for method in (*METHODS, "none"):
        folder = tmp_path_factory.mktemp(method) / "p"
        if method in ("expected", "none"):
            project = core(folder, solve="") if method == "none" else core(folder)
        else:
            project = make(folder, f"method: {method}")
        assert main(["run", str(project), "-q", "--no-compile"]) == 0
        out[method] = Results.of(project / "runs" / "base", "a test")
    return out


def saved(run: Results) -> pl.DataFrame:
    return pl.read_parquet(run.folder / "state" / "shadow_prices" / f"{MODEL}.parquet")


def table(segments: dict, method="simulation", balance="match") -> Priced:
    """A saved table. segments: each -> its targets, how many chose, and the prices, zone by zone."""
    frames = [
        pl.DataFrame({"segment": s, "zone": range(1, len(t) + 1), "target": t, "modelled": m, "value": v}, strict=False)
        for s, (t, m, v) in segments.items()
    ]
    of = {"method": method, "balance": balance, "iterations": 3, "converged": False}
    whole = pl.concat(frames).with_columns(
        pl.col("target", "modelled", "value").cast(float), **{k: pl.lit(x) for k, x in of.items()}
    )
    return Priced(Results(None, {}), whole, pl.DataFrame(schema={"zones_off": pl.Int64}))


def test_each_run_has_how_many_chose_each_zone_beside_its_target(runs):
    got = side_by_side(MODEL, runs, {"draws": "a study"})
    assert got["without"] == {"draws": "a study", "none": "it has no shadow prices of this model"}
    assert got["segments"] == [["1"], ["2"]]  # each has jobs of its own
    assert list(zip(got["of"], got["at"], strict=True)) == [(s, z) for s in (0, 1) for z in range(1, 6)]
    fair = (TARGETS / TARGETS.sum(axis=1, keepdims=True) * [[600], [400]]).ravel()
    for method in METHODS:
        its, own = got["runs"][method], saved(runs[method]).sort("segment", "zone")
        assert its["chose"] == own["modelled"].to_list()
        np.testing.assert_allclose(its["target"], fair, atol=0.01)
        assert (its["method"], its["rounds"]) == (method, own["iterations"][0]) and its["settled"] == own["converged"][
            0
        ]
        assert len(its["off"]) == its["rounds"] and max(its["off"]) <= its["off_of"]
        assert its["off_of"] == (5 if method == "simulation" else 10)
        closed = [x in (-999.0, -np.inf) for x in own["value"]]
        assert [x is None for x in its["low"]] == closed
    gap = np.max([np.abs(np.subtract(got["runs"][m]["chose"], fair)) for m in METHODS], axis=0)
    assert got["furthest"][0] == int(np.argmax(gap))


def test_a_run_that_kept_no_log_has_its_prices_and_no_rounds(runs, tmp_path):
    run = replace(runs["simulation"], folder=tmp_path)
    prices = tmp_path / "state" / "shadow_prices"
    prices.mkdir(parents=True)
    saved(runs["simulation"]).write_parquet(prices / f"{MODEL}.parquet")
    its = side_by_side(MODEL, {"base": run}, {})["runs"]["base"]
    assert its["off"] == [] and its["rounds"] and sum(its["chose"]) == 1000


def test_segments_that_compete_for_the_same_places_count_together():
    """Two income groups share every job; the simulation method keeps the jobs as they are, here ten for each worker."""
    priced = table({"low": ([300, 100], [20, 4], [0, -999]), "high": ([300, 100], [4, 12], [0, -999])})
    about, rows = priced.said([["low", "high"]])
    assert rows["chose"].to_list() == [24, 16] and rows["target"].to_list() == [30, 10]
    assert rows["low"].to_list()[0] == 0 and np.isnan(rows["low"][1])
    assert about["off_of"] == 2
    priced = table({"low": ([15, 5], [14, 6], [0.1, 0]), "high": ([9, 3], [8, 4], [0.3, 0])}, "ctramp")
    _, rows = priced.said([["low", "high"]])
    assert rows["target"].to_list() == [24, 8]  # each was scaled to those of its segment
    assert (rows["low"][0], rows["high"][0]) == (0.1, 0.3)


def test_a_ceiling_is_what_all_segments_together_may_take():
    priced = table({"a": ([10, 50], [6, 2], [-1, 0]), "b": ([10, 50], [4, 3], [-1, 0])}, "expected", "ceiling")
    _, rows = priced.said([["a", "b"]])
    assert rows["target"].to_list() == [10, 50] and rows["chose"].to_list() == [10, 5]
    twice = table({"a": ([10, 50], [6, 2], [-1, 0]), "b": ([20, 100], [4, 3], [-1, 0])}, "expected", "ceiling")
    assert len(set(twice.alike().values())) == 2  # twice the room is other places
