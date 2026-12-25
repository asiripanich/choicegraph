"""What a study of many runs (`choicegraph study`) shows on the dashboard: its project as it is, and each of its scenarios, with
the range of every table over the drawn runs and the input that moves each row most.

    sides(folder, {})                                   for everyone
    sides(folder, {"households": "income < 50000"})     for a segment that its runs worked out as they ended (dashboard.kept)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from ...errors import SpecError
from .index import Table

GROUPS = "groups"  # tour_mode_choice/groups: the shares of a model's nests


class NeedsSaving(SpecError):
    """The runs of the study have no tables for these filters."""


@dataclass(frozen=True)
class Side:
    """One column of the dashboard: the project of a study as it is, or one of its scenarios."""

    name: str  # "fares_and_fuel" (the project as it is), or "fares_and_fuel: free_transit" for a scenario of it
    scenario: str | None
    draws: int  # how many drawn runs are behind the ranges
    # panel -> its table in the run without draws. A panel with nests also has `<panel>/groups`: group, count, share
    tables: dict[str, Table]
    # panel (also `<panel>/groups`) -> its key columns, then `low`, `high` (the 5th and 95th percentile) and `moved_by` (the
    # input that moves the row most, null for none), of the panel's shown value (results.value_shown). For the project
    # they are those of the value; for a scenario those of its change from the project, taken draw by draw
    ranges: dict[str, pl.DataFrame] = field(default_factory=dict)
    note: str = ""  # what a reader should know: panels that are missing, draws that lack the segment


def sides(folder: str | Path, filters: dict[str, str]) -> list[Side]:
    """The study in `folder` under these filters: the project as it is first, then each scenario."""
    raise NotImplementedError
