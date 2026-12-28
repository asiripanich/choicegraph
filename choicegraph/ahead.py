"""Have the cells that a kernel is about to read brought in from the disk together, for skims larger than the memory.

A skim store is mapped, so the operating system reads a page of it when a kernel first touches a cell there, and the
kernel waits for each one in turn. It also reads the 128 KB around, in case they are wanted next. With skims that fit in
memory this costs something once. With skims that do not, a model of a few hundred matrices waits at every chunk of
choosers, and what was read around its cells pushes out what the next chunk needs. So a store then has only the cells
themselves read (`apart`), and a kernel names those of a chunk beforehand, so that the disk gets them all at once.
"""

from __future__ import annotations

import mmap
import sys
from collections.abc import Callable
from functools import cached_property

import numpy as np

from .machine import cores, memory

PAGE = mmap.PAGESIZE
LONGEST = max(128 * 1024 // PAGE, 1)  # pages asked for at once: Linux cuts a longer request short
GAP = 4  # pages between two runs of pages that are read too rather than asked for apart
ROOM = 0.7  # of the memory that is free, what the matrices of a model may take to be left to the operating system
SHARE = (
    0.35  # of the memory that is free, the most that the processes of a run ask for ahead: it stays until it is read
)
ALWAYS_FIT = 1 << 30  # bytes of matrices for which the free memory is not looked up


def fits(size: int) -> bool:
    """Whether `size` bytes of skims stay in memory once they are read, or it can't be told."""
    if size <= ALWAYS_FIT:
        return True
    free = memory.available_gb()
    return free is None or size <= free * 1e9 * ROOM


class Cells:
    """The cells that a kernel reads of a matrix, as positions: a row and a column for each, -1 for a zone that is not
    there, or whole rows when `find` gives None for the columns. They are worked out when they are asked for, and the
    legs of a model that go between the same zones share them."""

    def __init__(self, find: Callable[[], tuple[np.ndarray, np.ndarray | None]]):
        self._find = find
        self._pages: dict[tuple[int, int, int, int], np.ndarray] = {}

    @cached_property
    def at(self) -> tuple[np.ndarray, np.ndarray | None]:
        row, column = self._find()
        if column is None:
            return np.unique(row[row >= 0]), None
        row, column = np.broadcast_arrays(row, column)
        there = (row >= 0) & (column >= 0)
        return row[there], column[there]

    def pages(self, start: int, shape: tuple[int, int], itemsize: int) -> np.ndarray:
        """The pages, in order, that hold these cells of a matrix which begins `start` bytes into a page."""
        key = start, *shape, itemsize
        if key not in self._pages:
            row, column = self.at
            width = shape[1] * itemsize
            held = np.zeros((start + shape[0] * width) // PAGE + 2, dtype=np.int64)
            if column is None:  # +1 where a row's pages begin and -1 after them
                np.add.at(held, (start + row * width) // PAGE, 1)
                np.add.at(held, (start + (row + 1) * width - 1) // PAGE + 1, -1)
                held = np.cumsum(held)
            else:
                held[(start + row * width + column * itemsize) // PAGE] = 1
            self._pages[key] = np.flatnonzero(held)
        return self._pages[key]


def runs(pages: np.ndarray) -> np.ndarray:
    """Pages in order as runs, (first, after the last), with those between two runs that are near each other."""
    if not len(pages):
        return np.empty((0, 2), dtype=np.int64)
    ends = np.flatnonzero(np.diff(pages) > GAP)
    return np.stack([pages[np.append(0, ends + 1)], pages[np.append(ends, len(pages) - 1)] + 1], axis=1)


def apart(held: mmap.mmap, on: bool = True) -> None:
    """Whether a page of this mapped file is read alone when it is touched, and not with the 128 KB around it."""
    if sys.platform != "win32":
        held.madvise(mmap.MADV_RANDOM if on else mmap.MADV_NORMAL)


def read_ahead(parts: list[tuple[mmap.mmap, int, tuple[int, int], int, Cells]]) -> int:
    """Ask for the pages of these parts of mapped files: (map, the byte its matrix starts at, its shape, the bytes of a
    cell, the cells). A page that several parts read is asked for once. The matrices with the fewest pages to read come
    first, and those that the memory cannot hold until they are read are left out: a process may ask for its share of
    it, as of the cores. Returns the bytes asked for: 0 where the system takes no such request (Windows)."""
    if sys.platform == "win32":
        return 0
    of_matrix: dict[tuple, dict[int, Cells]] = {}  # legs that read the same matrix, for other periods or ends
    for held, start, shape, itemsize, cells in parts:
        of_matrix.setdefault((held, start, shape, itemsize), {})[id(cells)] = cells
    found: dict[tuple, np.ndarray] = {}  # most matrices are read by the same legs, so at the same cells
    asked = []
    for (held, start, shape, itemsize), read in of_matrix.items():
        at = start % PAGE, shape, itemsize
        key = *at, *sorted(read)
        if key not in found:
            pages = [cells.pages(*at) for cells in read.values()]
            found[key] = runs(pages[0] if len(pages) == 1 else np.unique(np.concatenate(pages)))
        asked.append((held, start // PAGE, found[key]))
    room = (memory.available_gb() or 0.0) * 1e9 * SHARE * cores.threads() / cores.available()
    size, sizes = 0, [int((r[:, 1] - r[:, 0]).sum()) * PAGE for _, _, r in asked]
    for k in sorted(range(len(asked)), key=sizes.__getitem__):
        if size + sizes[k] > room:
            break
        size += sizes[k]
        held, before, wanted = asked[k]
        for first, last in wanted.tolist():
            for page in range(first, last, LONGEST):
                held.madvise(mmap.MADV_WILLNEED, (before + page) * PAGE, min(LONGEST, last - page) * PAGE)
    return size
