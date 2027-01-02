"""Homes of a survey that estimate and calibrate don't see, and that validate reads alone: `keep_aside: 1/3` in the
survey's project.yaml.

Which homes they are depends on the household id alone, never on the seed or on the order of the file, so that every
command, on every machine, keeps the same ones aside.
"""

from __future__ import annotations

import re

import numpy as np
import polars as pl

from ...errors import SpecError

REST = "rest"  # the survey as estimate and calibrate read it: without the homes kept aside
ASIDE = "aside"  # as validate reads it: those homes alone

_FRACTION = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")
_PERCENT = re.compile(r"^\s*(\d*\.?\d+)\s*%\s*$")


def share(value: object, where: str = "keep_aside") -> float | None:
    """The share of the households that `value` of keep_aside: names, None for none."""
    if value is None:
        return None
    out = None
    if isinstance(value, str) and (found := _FRACTION.match(value)) and int(found.group(2)):
        out = int(found.group(1)) / int(found.group(2))
    elif isinstance(value, str) and (found := _PERCENT.match(value)):
        out = float(found.group(1)) / 100
    elif isinstance(value, float):
        out = value
    if out is None or not 0 < out < 1:
        raise SpecError(
            f"{where}: {value!r} is not a share of the households to keep aside: write one such as 1/3, 25% or 0.25"
        )
    return out


def kept_aside(ids: pl.Series, part: float) -> pl.Series:
    """Which of these household ids are kept aside."""
    x = ids.cast(pl.Int64).to_numpy().astype(np.uint64)
    # splitmix64: ids that follow one another, or share a remainder, spread evenly
    x = x + np.uint64(0x9E3779B97F4A7C15)
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    x = x ^ (x >> np.uint64(31))
    return pl.Series((x >> np.uint64(11)).astype(np.float64) / 2.0**53 < part)
