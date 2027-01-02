"""The range that one pair of runs gives a change: core.result_tables.chance_margin, core.saved.seeds.from_lots and who shows it."""

import shutil

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.compare_results.results_screen import HOUSEHOLDS, Board
from choicegraph.core.compare_results.run_to_count import opened
from choicegraph.core.result_tables import chance_margin, counting
from choicegraph.core.result_tables.index import Index
from choicegraph.core.saved import seeds
from dashboard_city import make, tours

LOW = {"households": "income < 60000"}


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    return make(tmp_path_factory.mktemp("chance") / "city")


def by_lot(run) -> pl.DataFrame:
    """The tours of a run with their household's lot."""
    df = tours(run)
    return df.with_columns(lot=pl.Series(chance_margin.lots_of(df["household"].to_numpy())))


def _of(view: dict, name: str) -> dict:
    return next(p for p in view["panels"] if p["name"] == name)


# --------------------------------------------------------------------------- the range itself
def test_the_range_is_that_of_a_sum_over_people_who_choose_by_chance():
    """4,000 households change a yes or no with a known chance: the number of them that change has a known spread."""
    draws, p, n = np.random.default_rng(3), 0.3, 4000
    lot = chance_margin.lots_of(np.arange(1, n + 1))
    homes = np.bincount(lot, minlength=chance_margin.LOTS)
    halves, held = [], 0
    for _ in range(200):
        changed = draws.random(n) < p
        each = np.bincount(lot, weights=changed, minlength=chance_margin.LOTS)[:, None]
        low, high = seeds.from_lots(np.array([changed.sum()]), chance_margin.beyond(each, homes))
        halves.append(high[0] - low[0])
        held += low[0] <= n * p <= high[0]
    assert np.mean(halves) / 2 == pytest.approx(1.98 * np.sqrt(n * p * (1 - p)), rel=0.05)
    assert 183 <= held <= 198  # 95 in 100 of 200


@pytest.mark.parametrize(("n", "clear"), [(1, False), (3, False), (6, False), (7, True), (30, True)])
def test_a_few_households_that_changed_alike_may_be_chance(n, clear):
    each = np.zeros((chance_margin.LOTS, 1))
    each[:n] = 1.0
    low, high = seeds.from_lots(np.array([float(n)]), each)
    assert (low[0] > 0) == clear and high[0] > n


def test_a_number_that_no_household_moves_has_a_range_without_width():
    low, high = seeds.from_lots(np.array([5.0, np.nan]), np.zeros((chance_margin.LOTS, 2)))
    assert low[0] == high[0] == 5 and np.isnan(low[1])


def test_the_lots_are_of_one_size_and_hold_neighbours_apart():
    lot = chance_margin.lots_of(np.arange(100_000))
    sizes = np.bincount(lot, minlength=chance_margin.LOTS)
    assert lot.max() == chance_margin.LOTS - 1 and 850 < sizes.min() and sizes.max() < 1150
    assert np.mean(lot[1:] == lot[:-1]) < 0.015


# --------------------------------------------------------------------------- what is counted of a run
def test_each_lot_adds_what_polars_counts(two_runs):
    """Of a share: how far the lot's tours pull it. Beside each other for everyone and under a filter."""
    for filters in ({}, LOW):
        z = {}
        for name in ("base", "short_walks"):
            run = two_runs / "runs" / name
            index = opened(run)
            table = index.tables(index.masks(filters))["tour_mode"]
            df = by_lot(run)
            df = df.filter(pl.col("income") < 60000) if filters else df
            for k, (mode, share) in enumerate(table.frame.select("mode", "share").iter_rows()):
                own = np.bincount(df.filter(pl.col("mode") == mode)["lot"], minlength=chance_margin.LOTS)
                every = np.bincount(df["lot"], minlength=chance_margin.LOTS)
                assert table.lots[:, k] == pytest.approx((own - share * every) / df.height, abs=1e-7)
                z[name, mode] = share, table.lots[:, k].astype(float)
        row = _of(Board(two_runs).view("base", ["short_walks"], filters), "tour_mode")["alternatives"][0]
        (a, before), (b, after) = (z[name, row["key"][0]] for name in ("base", "short_walks"))
        low, high = seeds.from_lots(np.array([b - a]), (after - before)[:, None])
        said = row["changes"]["short_walks"]
        assert (said["low"], said["high"]) == pytest.approx((low[0], high[0]), abs=1e-7)
        assert row["spans"]["short_walks"][0] < b < row["spans"]["short_walks"][1]


def test_the_compiled_loops_count_the_lots_as_numpy_does(monkeypatch):
    draws = np.random.default_rng(0)
    n = 5000
    codes, lot = draws.integers(0, 4, n).astype(np.uint8), draws.integers(0, chance_margin.LOTS, n).astype(np.uint8)
    values, weight, keep = draws.random(n), draws.random(n), draws.random(n) < 0.4
    asked = [counting.Asked(codes, 3, values)]
    plain = counting.counted(asked, keep, weight, lot)[0]
    monkeypatch.setattr(counting, "FEW", 1)
    fast = counting.counted(asked, keep, weight, lot)[0]
    whole = counting.counted(asked, keep, weight)[0]
    assert fast.rows.tolist() == plain.rows.tolist() and fast.total == pytest.approx(plain.total)
    assert plain.rows.reshape(3, chance_margin.LOTS).sum(1).tolist() == whole.rows.tolist()
    assert plain.total.reshape(3, chance_margin.LOTS).sum(1) == pytest.approx(whole.total)


def test_what_was_read_from_files_has_no_chance_in_it(two_runs):
    """How many households there are is no outcome of the run; how many of them made a tour is."""
    index = opened(two_runs / "runs" / "base")
    for name, t in index.tables({}).items():
        if name.startswith("household"):
            assert not np.any(t.lots), name
    added = index.in_lots({})
    assert not added["households"].any() and added["tours"].any()


def test_the_index_of_a_run_in_memory_says_the_same(two_runs, tmp_path):
    from choicegraph.core.project import Project

    run = two_runs / "runs" / "base"
    saved = opened(run).tables({})
    held = Index(Project.load(run)).tables({})
    for name, t in saved.items():
        assert (t.lots is None) == (held[name].lots is None)
        assert t.lots is None or held[name].lots == pytest.approx(t.lots, abs=1e-6)


def test_the_column_says_what_its_ranges_are_worked_out_from(two_runs):
    (column,) = Board(two_runs).view("base", ["short_walks"])["columns"]
    assert column["n"] == 1 and column["range"] == HOUSEHOLDS


# --------------------------------------------------------------------------- a range without width
def test_a_row_that_no_household_changed_says_so(two_runs, capsys):
    """A run beside its own copy: nothing changed, so no range says how far chance could move it."""
    root = two_runs.parent / "still"
    shutil.copytree(two_runs, root)
    shutil.copytree(root / "runs" / "base", root / "runs" / "again")
    changes = [
        (r, r["changes"]["again"])
        for p in Board(root).view("base", ["again"])["panels"]
        if p.get("alternatives")
        for r in p["alternatives"]
    ]
    ranged = [c for _, c in changes if c["low"] is not None]
    assert ranged and all(c["nobody"] and not c["clear"] and c["low"] == c["high"] == 0 for c in ranged)
    some = [
        c
        for p in Board(root).view("base", ["short_walks"])["panels"]
        for r in p.get("alternatives", [])
        for c in r["changes"].values()
    ]
    assert any(c["low"] is not None and "nobody" not in c for c in some)
    assert all(abs(c["low"]) < 5e-5 and abs(c["high"]) < 5e-5 for c in some if "nobody" in c)
    assert main(["compare", "again", str(root)]) == 0
    printed = capsys.readouterr().out
    assert "none changed" in printed and "None did in these runs" in printed
