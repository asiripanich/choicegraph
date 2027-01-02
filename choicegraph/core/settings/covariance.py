"""How the numbers of an estimation move together: `covariance.csv`, which `choicegraph estimate` writes and a study draws from.

An estimate is uncertain, and so is every other of the same fit, but not each on its own: where the time coefficient is a
little lower than estimated, the constants of the modes are a little higher, and the survey is matched as well as before.
Drawn one by one, they would give results that the survey rules out. So the file has a row for each number with a
standard error, and says how it goes with each number above it in its fit:

    fit            1, 2, ...: the numbers of one fit are drawn together, those of two fits apart
    coefficient    its name in estimates.csv
    value          the estimate
    standard_error
    drawn          `size` for a weight of a zone's size, which is multiplied by a factor and so stays above 0; blank for
                   every other, which a draw is added to
    lowest         what a draw does not go under, and
    highest        over: `bounds:` and `keep_sign:` of the estimation, and 0 to 1 for a nest's scale
    within         the first cell of the scale of the nest around it, which a nest's scale does not go over either
    cells          the numbers of the project that have the value, as a study names them, with `; ` between them
    correlations   with each number above it in the same fit

`write` is the estimation's, `read` the study's. A draw is a change from the estimate, added to the project's own value: a
constant that was calibrated since keeps what the calibration gave it.
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import SpecError
from .uncertain_numbers import short

FOLDER = "estimations"
FILE = "covariance.csv"
SIZE = "size"
BETWEEN = "; "
_SCHEMA = {
    "fit": pl.Int64, "coefficient": pl.String, "value": pl.Float64, "standard_error": pl.Float64, "drawn": pl.String,
    "lowest": pl.Float64, "highest": pl.Float64, "within": pl.String, "cells": pl.String, "correlations": pl.String,
}  # fmt: skip


@dataclass(frozen=True)
class Estimate:
    """One number of a fit that has a standard error."""

    fit: int
    name: str
    value: float
    error: float
    size: bool
    lowest: float
    highest: float
    within: str  # "" for none
    cells: tuple[str, ...]  # tour_mode: asc[*/bus]

    def moved(self, own: float, change: float, most: float = math.inf) -> float:
        """The value of a draw, where the project has `own`. most: the drawn scale of the nest around it."""
        if self.size:
            return short(own * math.exp(change / self.value))
        # a value that is past a limit already, as a calibration may have left it, may stay there
        inside = min(max(own + change, min(self.lowest, own)), max(self.highest, own))
        return short(min(inside, most))


@dataclass(frozen=True)
class Covariance:
    """The numbers of an estimation, and how they go together."""

    name: str  # of the estimation
    rows: tuple[Estimate, ...]
    correlations: tuple[np.ndarray, ...]  # of the numbers of each fit, in the order of the rows

    @property
    def label(self) -> str:
        return f"{FOLDER}/{self.name}/{FILE}"

    @cached_property
    def depth(self) -> list[int]:
        """How many scales of nests are around that of each row."""
        at = {row.cells[0]: row for row in self.rows}
        out = []
        for row in self.rows:
            out.append(0)
            while (row := at.get(row.within)) is not None and out[-1] < len(at):  # type: ignore[assignment]
                out[-1] += 1
        return out

    @cached_property
    def _roots(self) -> list[np.ndarray]:
        """What independent draws are multiplied by, fit by fit: the square root of its covariance. The symmetric one is the
        same on every machine, where the sign of an eigenvector is not."""
        out, first = [], 0
        for r in self.correlations:
            size, vectors = np.linalg.eigh(r)  # rounded in the file, so one near 0 can be a little under it
            root = (vectors * np.sqrt(size.clip(0))) @ vectors.T
            errors = np.array([row.error for row in self.rows[first : first + len(r)]])
            out.append(errors[:, None] * root)
            first += len(r)
        return out

    def changes(self, seed: int, draw: int) -> np.ndarray:
        """How far each number is from its estimate in a draw. A draw is the same however many there are, and whatever
        else a study varies."""
        own = zlib.crc32(self.name.encode())
        return np.concatenate(
            [
                root @ np.random.default_rng([seed % 2**32, own, draw, fit]).standard_normal(len(root))
                for fit, root in enumerate(self._roots)
            ]
        )


def write(path: Path, rows: Sequence[Estimate], covariances: Sequence[np.ndarray]) -> None:
    """covariances: of the numbers of each fit, in the order of the rows."""
    said = []
    for c in covariances:
        errors = np.sqrt(np.diag(c))
        r = c / np.outer(errors, errors)
        said += [" ".join(f"{x:.5f}".replace("0.", ".", 1) for x in r[i, :i]) for i in range(len(r))]
    pl.DataFrame(
        [
            (
                r.fit, r.name, r.value, r.error, SIZE if r.size else None, *(x if math.isfinite(x) else None for x in (r.lowest, r.highest)),
                r.within or None, BETWEEN.join(r.cells), text or None,
            )
            for r, text in zip(rows, said, strict=True)
        ],
        schema=_SCHEMA,
        orient="row",
    ).with_columns(pl.col("value", "standard_error", "lowest", "highest").round_sig_figs(8)).write_csv(path)  # fmt: skip


def read(path: Path, name: str) -> Covariance:
    """The covariance.csv of the estimation `name`."""
    label = f"{FOLDER}/{name}/{FILE}"
    broken = SpecError(f"{label} is not as `choicegraph estimate` wrote it: estimate {name} again, then --accept")
    try:
        table = pl.read_csv(path, schema=_SCHEMA)
        rows = tuple(
            Estimate(
                fit, called, value, error, drawn == SIZE, -math.inf if low is None else low, math.inf if high is None else high,
                within or "", tuple(cells.split(BETWEEN)),
            )
            for fit, called, value, error, drawn, low, high, within, cells, _ in table.iter_rows()
        )  # fmt: skip
        correlations = []
        for fit in table["fit"].unique(maintain_order=True):
            mine = table.filter(pl.col("fit") == fit)["correlations"].to_list()
            r = np.eye(len(mine))
            for i, text in enumerate(mine):
                r[i, :i] = r[:i, i] = [float(x) for x in (text or "").split()]
            correlations.append(r)
    except (pl.exceptions.PolarsError, ValueError, TypeError, AttributeError):
        raise broken from None
    if not rows or [r.fit for r in rows] != sorted(r.fit for r in rows):
        raise broken
    return Covariance(name, rows, tuple(correlations))
