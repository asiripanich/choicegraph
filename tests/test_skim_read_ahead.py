"""Skims larger than the memory: a kernel names the pages it is about to read, and the disk brings them in together."""

import sys

import numpy as np
import pytest

from choicegraph import skim_read_ahead, skimstore
from choicegraph.skim_read_ahead import PAGE, Cells
from choicegraph.skimstore import SkimStack, SkimStore, SkimStoreWriter

ZONES = 400
RNG = np.random.default_rng(3)
ROW, COLUMN = RNG.integers(-1, ZONES, 60), RNG.integers(-1, ZONES, 60)


@pytest.fixture
def store(tmp_path):
    with SkimStoreWriter(tmp_path / "skims", np.arange(ZONES)) as w:
        w.add("TIME", "AM", RNG.random((ZONES, ZONES)))
        w.add("TOLL", None, RNG.random((ZONES, ZONES)))
    return SkimStore(tmp_path / "skims")


@pytest.mark.parametrize("start", [0, 128])
@pytest.mark.parametrize("whole_rows", [False, True])
def test_the_runs_of_pages_hold_every_cell_and_little_else(start, whole_rows):
    cells = Cells(lambda: (ROW, None if whole_rows else COLUMN))
    runs = skim_read_ahead.runs(cells.pages(start, (ZONES, ZONES), 4))
    page = lambda row, column: (start + (row * ZONES + column) * 4) // PAGE
    pairs = [(r, c) for r, c in zip(ROW.tolist(), COLUMN.tolist()) if r >= 0 and (whole_rows or c >= 0)]
    needed = {page(r, c) for r, own in pairs for c in ((0, ZONES - 1) if whole_rows else (own,))}
    asked = {p for first, last in runs.tolist() for p in range(first, last)}
    assert needed <= asked and {min(needed), max(needed)} == {min(asked), max(asked)}
    assert (runs[1:, 0] - runs[:-1, 1] >= skim_read_ahead.GAP).all()  # what lies nearer is one run


def test_no_cell_is_no_page():
    assert len(skim_read_ahead.runs(Cells(lambda: (np.array([-1]), np.array([2]))).pages(0, (ZONES, ZONES), 4))) == 0


def test_a_store_that_fits_in_memory_is_left_to_the_system(store, monkeypatch):
    monkeypatch.setattr(skimstore, "read_ahead", lambda parts: pytest.fail("asked for pages"))
    store.expect([("TIME", "AM", False, Cells(lambda: pytest.fail("worked out the cells")))])
    assert store.warm({"TIME"}, ["AM"]) > 0 and store._warm == {("TIME", "AM")}


def test_a_store_that_does_not_fit_is_read_by_the_cells(store, tmp_path, monkeypatch):
    monkeypatch.setattr(skim_read_ahead, "ALWAYS_FIT", 0)
    monkeypatch.setattr(skim_read_ahead.memory, "available_gb", lambda: 1e-6)
    assert store.warm({"TIME", "TOLL"}, ["AM"]) == 0 and not store._warm  # not whole
    parts, alone = [], []
    monkeypatch.setattr(skimstore, "read_ahead", parts.extend)
    monkeypatch.setattr(skimstore, "apart", lambda held, on=True: alone.append((held, on)))
    turned, cells = store.transposed("TOLL", "AM"), Cells(lambda: (ROW, COLUMN))
    reads = [("TIME", "AM", False, cells), ("TOLL", "AM", True, cells)]
    SkimStack(None, store).expect(reads)
    for (held, start, shape, itemsize, _), matrix in zip(parts, (store.matrix("TIME", "AM"), turned), strict=True):
        there = np.frombuffer(held, matrix.dtype, count=ZONES * ZONES, offset=start).reshape(shape)
        assert itemsize == matrix.dtype.itemsize and np.array_equal(there, matrix)
    maps = {(held, True) for held, *_ in parts}
    store.expect(reads)
    assert set(alone) == maps and len(alone) == 2  # what isn't named is read without its neighbours: said once
    monkeypatch.setattr(skim_read_ahead.memory, "available_gb", lambda: 100.0)
    store.expect(reads)
    assert set(alone[2:]) == {(held, False) for held, _ in maps}  # with them again, once the matrices fit


@pytest.mark.skipif(sys.platform == "win32", reason="Windows takes no such request")
def test_what_the_memory_cannot_hold_is_left_out(store, monkeypatch):
    held, width = store._data(), ZONES * 4
    toll = store._entries["TOLL", skimstore.ALL]["offset"]
    part = lambda rows, start=0: (held, start, (ZONES, ZONES), 4, Cells(lambda: (np.arange(rows), None)))
    few, many = 10 * width // PAGE + 1, 300 * width // PAGE + 1
    monkeypatch.setattr(skim_read_ahead.memory, "available_gb", lambda: 1.0)
    monkeypatch.setattr(skim_read_ahead.cores, "threads", skim_read_ahead.cores.available)
    assert skim_read_ahead.read_ahead([part(300), part(10, toll)]) == (few + many) * PAGE
    assert skim_read_ahead.read_ahead([part(300), part(10)]) == many * PAGE  # a page that two legs read counts once
    # room for either, not for both
    monkeypatch.setattr(skim_read_ahead.memory, "available_gb", lambda: many * PAGE / skim_read_ahead.SHARE / 1e9)
    assert (
        skim_read_ahead.read_ahead([part(300), part(10, toll)]) == few * PAGE
    )  # the matrix with the fewest pages comes first
    monkeypatch.setattr(
        skim_read_ahead.cores, "threads", lambda: skim_read_ahead.cores.available() / 100
    )  # beside 99 others
    assert skim_read_ahead.read_ahead([part(10)]) == 0
