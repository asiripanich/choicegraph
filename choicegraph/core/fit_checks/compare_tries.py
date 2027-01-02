"""The tries of a calibration beside each other: how near each came to the targets, with how many shifts, and what to doubt.

`choicegraph calibrate NAME --compare` prints it. Every try answers the same question in another way, so the table says what each
cost: a try that meets one target more with five more shifts, two of them at their limits, is no better for it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

from ...errors import ChoicegraphError, SpecError
from ..calibration.calibrate import ABOUT, FOLDER
from ..saved import runs
from ..settings import calibration
from ..settings.project_settings import ProjectDecl
from . import doubtful_values

ITSELF = "as set up"  # what the calibration without a try is called beside its tries
DONE, NONE, CHANGED = "done", "not run yet", "changed since it ran"
STATES = (DONE, CHANGED, NONE)


@dataclass(frozen=True)
class Listed:
    """A calibration or a try of it, with what its last run found."""

    name: str  # as the command takes it: work_modes, or work_modes.apart
    attempt: str | None
    description: str | None
    state: str
    about: Mapping[str, Any] | None = None
    targets: pl.DataFrame | None = None  # those that it aims at
    shifts: pl.DataFrame | None = None
    warnings: int = 0
    error: str | None = None  # why it can't be read

    @property
    def called(self) -> str:
        return self.attempt or ITSELF

    def row(self) -> dict[str, Any]:
        out: dict[str, Any] = {"try": self.called, "state": self.state}
        if self.about is None or self.targets is None or self.shifts is None:
            return {**dict.fromkeys(SCHEMA), **out}
        t = self.targets
        return {
            **out,
            "shifts": self.shifts.height,
            "rows": t.height,
            "met": int(t["inside"].sum()),
            "met_in_the_run": int((t["off_saved"] <= 1 + 1e-9).sum()),
            "furthest": t["off"].max(),
            "furthest_row": t.sort("off", descending=True)["said"][0] if t.height else None,
            "at_limit": int(self.shifts["at_limit"].sum()),
            "barely_held": len(doubtful_values.held_loosely(self.shifts["shift"], self.about.get("loose", ()))),
            "largest_shift": self.shifts["value"].abs().max(),
            "warnings": self.warnings,
        }


SCHEMA: dict[str, Any] = {
    "try": pl.String,
    "state": pl.String,
    "shifts": pl.Int64,
    "rows": pl.Int64,
    "met": pl.Int64,
    "met_in_the_run": pl.Int64,
    "furthest": pl.Float64,
    "furthest_row": pl.String,
    "at_limit": pl.Int64,
    "barely_held": pl.Int64,
    "largest_shift": pl.Float64,
    "warnings": pl.Int64,
}


def listing(root: str | Path, name: str) -> list[Listed]:
    """The calibration as it is set up, and each of its tries."""
    decl = ProjectDecl.load(root)
    whole = calibration.read(decl.chain, name)
    if whole.attempt is not None:
        raise SpecError(f"{name} is a try of {whole.home}: compare {whole.home}, which lists its tries")
    out = [_one(decl, whole, name, None)]
    for attempt in calibration.tries(decl.chain, name):
        full = f"{name}.{attempt}"
        try:
            out.append(_one(decl, calibration.read(decl.chain, full), full, attempt))
        except ChoicegraphError as exc:
            out.append(Listed(full, attempt, None, NONE, error=str(exc)))
    return out


def _one(decl: ProjectDecl, cal: calibration.Calibration, name: str, attempt: str | None) -> Listed:
    folder = runs.run_folder(decl.root, name) / FOLDER
    if not (folder / ABOUT).is_file():
        return Listed(name, attempt, cal.description, NONE)
    about = json.loads((folder / ABOUT).read_text(encoding="utf-8"))
    text = dict.fromkeys(("summary", "row", "loss", "use", "count", "n"), pl.String)
    off = pl.col("target") - pl.col("after"), pl.col("target") - pl.col("saved_run")
    targets = (
        pl.read_csv(folder / "targets.csv", schema_overrides=text, infer_schema_length=None)
        .filter(pl.col("objective"))
        .with_columns(
            (off[0].abs() / pl.col("tolerance")).alias("off"),
            (off[1].abs() / pl.col("tolerance")).alias("off_saved"),
            pl.format("{}: {}", "summary", "row").alias("said"),
        )
    )
    shifts = pl.read_csv(folder / "shifts.csv", schema_overrides={"shift": pl.String}, infer_schema_length=None)
    made = (folder / ABOUT).stat().st_mtime
    files = [cal.file, *([cal.file.parent / calibration.TRIES / f"{attempt}.yaml"] if attempt else [])]
    state = CHANGED if any(f.stat().st_mtime > made for f in files) else DONE
    return Listed(name, attempt, cal.description, state, about, targets, shifts, doubtful_values.read(folder).height)


def table(listed: Sequence[Listed]) -> pl.DataFrame:
    """A row for each: how many `shifts` it had, how many target `rows` it aimed at and `met` (as the probabilities give them, and
    `met_in_the_run` as the saved run drew them), its `furthest` row in tolerances, how many shifts stand `at_limit` or are
    `barely_held` by the targets, and how many `warnings` it has."""
    return pl.DataFrame([x.row() for x in listed], schema=SCHEMA)


def of(listed: Sequence[Listed], called: str) -> Listed:
    """The one of this name: a try, or `as set up`."""
    found = next((x for x in listed if called in (x.called, x.name)), None)
    if found is None and called.replace("_", " ") == ITSELF:
        found = listed[0]
    if found is None:
        raise SpecError(f"there is no try {called}; there are {', '.join(x.called for x in listed)}")
    if found.targets is None:
        raise SpecError(f"{called} has not been run yet, so there is nothing to compare")
    return found


def beside(first: Listed, second: Listed) -> pl.DataFrame:
    """Each target row of two of them, the one that they differ in most first: how far each is from it, in tolerances."""
    assert first.targets is not None and second.targets is not None
    keys = ["summary", "row"]
    a, b = (
        x.select(
            *keys, pl.col("target").alias(f"{k}_target"), pl.col("after").alias(k), pl.col("off").alias(f"{k}_off")
        )
        for k, x in (("first", first.targets), ("second", second.targets))
    )
    both = a.join(b, on=keys, how="full", coalesce=True, maintain_order="left_right")
    apart = (pl.col("first_off").fill_null(0) - pl.col("second_off").fill_null(0)).abs()
    return (
        both.sort(apart, descending=True, maintain_order=True)
        .with_columns(pl.coalesce("first_target", "second_target").alias("target"))
        .select(*keys, "target", "first", "second", "first_off", "second_off")
    )


def lines(listed: Sequence[Listed]) -> list[str]:
    """The table for the console."""
    head: tuple[str, ...] = (
        "",
        "shifts",
        "rows met",
        "in the run",
        "furthest",
        "at limit",
        "barely held",
        "warnings",
        "",
    )
    rows = [head]
    for x in listed:
        r = x.row()
        note = x.error or ("" if x.state == DONE else x.state)
        if r["rows"] is None:
            rows.append((x.called, *[""] * 7, note))
            continue
        met = f"{r['met']} of {r['rows']}", f"{r['met_in_the_run']} of {r['rows']}"
        counts = [str(r[k] or "") for k in ("at_limit", "barely_held", "warnings")]
        rows.append((x.called, str(r["shifts"]), *met, f"{r['furthest']:.2f} tolerances", *counts, note))
    width = [max(len(r[k]) for r in rows) for k in range(len(head))]
    return ["  ".join(c.ljust(w) for c, w in zip(r, width)).rstrip() for r in rows]


def pair_lines(first: Listed, second: Listed, most: int = 15) -> list[str]:
    """Two of them, row by row."""
    both = beside(first, second)
    rows = [("target", "aimed at", first.called, second.called)]
    far = lambda value, off: "" if value is None else f"{value:,.4g} ({off:.1f})"
    for r in both.head(most).iter_rows(named=True):
        said = far(r["first"], r["first_off"]), far(r["second"], r["second_off"])
        rows.append((f"{r['summary']}: {r['row']}", f"{r['target']:,.4g}", *said))
    width = [max(len(r[k]) for r in rows) for k in range(4)]
    out = ["  ".join(c.ljust(w) for c, w in zip(r, width)).rstrip() for r in rows]
    out.append("in brackets: how many tolerances it is from the target")
    return out + ([f"and {both.height - most} rows more that differ less"] if both.height > most else [])
