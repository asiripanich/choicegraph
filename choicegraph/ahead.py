"""Have the cells that a kernel is about to read brought in from the disk together, for skims larger than the memory.

A skim store is mapped, so the operating system reads a page of it when a kernel first touches a cell there, and the
kernel waits for each one in turn. It also reads the 128 KB around, in case they are wanted next. With skims that fit in
memory this costs something once. With skims that do not, a model of a few hundred matrices waits at every chunk of
choosers, and what was read around its cells pushes out what the next chunk needs. A chunk reads few rows of each matrix,
since the households of a chunk live near each other: named beforehand, the disk gets them all at once.
"""

from __future__ import annotations

import mmap
from collections.abc import Callable
from functools import cached_property

import numpy as np

from .machine import memory

PAGE = mmap.PAGESIZE
LONGEST = max(128 * 1024 // PAGE, 1)  # pages asked for at once: Linux cuts a longer request short
GAP = 4  # pages between two runs of pages that are read too rather than asked for apart
ROOM = 0.7  # of the memory that is free, what the matrices of a model may take to be left to the operating system
SHARE = 0.35  # of the memory that is free, the most that is asked for ahead: it has to stay there until it is read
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
        self._runs: dict[tuple[int, int, int, int], np.ndarray] = {}

    @cached_property
    def at(self) -> tuple[np.ndarray, np.ndarray | None]:
        row, column = self._find()
        if column is None:
            return np.unique(row[row >= 0]), None
        row, column = np.broadcast_arrays(row, column)
        there = (row >= 0) & (column >= 0)
        return row[there], column[there]

    def runs(self, start: int, shape: tuple[int, int], itemsize: int) -> np.ndarray:
        """The runs of pages, (first, after the last), that hold these cells of a matrix which begins `start` bytes
        into a page."""
        key = start, *shape, itemsize
        if key not in self._runs:
            row, column = self.at
            width = shape[1] * itemsize
            held = np.zeros((start + shape[0] * width) // PAGE + 2, dtype=np.int64)
            if column is None:  # +1 where a row's pages begin and -1 after them
                np.add.at(held, (start + row * width) // PAGE, 1)
                np.add.at(held, (start + (row + 1) * width - 1) // PAGE + 1, -1)
                page = np.flatnonzero(np.cumsum(held))
            else:
                held[(start + row * width + column * itemsize) // PAGE] = 1
                page = np.flatnonzero(held)
            apart = np.flatnonzero(np.diff(page) > GAP) + 1
            first = page[np.concatenate([[0], apart])] if len(page) else page
            last = page[np.concatenate([apart - 1, [len(page) - 1]])] if len(page) else page
            self._runs[key] = np.stack([first, last + 1], axis=1)
        return self._runs[key]


def read_ahead(parts: list[tuple[mmap.mmap, int, tuple[int, int], int, Cells]]) -> int:
    """Ask for the pages of these parts of mapped files: (map, the byte its matrix starts at, its shape, the bytes of a
    cell, the cells). The matrices with the fewest pages to read come first, and those that the memory cannot hold until
    they are read are left out. Returns the bytes asked for: 0 where the system takes no such request (Windows)."""
    if not hasattr(mmap, "MADV_WILLNEED"):
        return 0
    asked = [
        (held, start // PAGE, cells.runs(start % PAGE, shape, itemsize))
        for held, start, shape, itemsize, cells in parts
    ]
    room, size = (memory.available_gb() or 0.0) * 1e9 * SHARE, 0
    pages = [int((runs[:, 1] - runs[:, 0]).sum()) for _, _, runs in asked]
    for k in sorted(range(len(asked)), key=pages.__getitem__):
        size += pages[k] * PAGE
        if size > room:
            return size - pages[k] * PAGE
        held, before, runs = asked[k]
        for first, last in runs.tolist():
            for page in range(first, last, LONGEST):
                held.madvise(mmap.MADV_WILLNEED, (before + page) * PAGE, min(LONGEST, last - page) * PAGE)
    return size
