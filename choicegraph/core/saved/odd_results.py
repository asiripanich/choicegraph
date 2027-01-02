"""What looks wrong in a finished run, from its saved files alone: `findings`.

`choicegraph run` and `choicegraph compare` print them as warnings, the Results screen shows a line for each and an AI chat
is told them with the results. No model or skim is read. A rule is here only when a healthy run does not set it off: that
shadow pricing ends unsettled, for one, is usual.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import polars as pl

from ..world.run_folder_layout import Layout
from . import runs, seeds, study_runs

CROWDED, UNSETTLED, LEFT_OUT = "crowded", "unsettled", "left_out"
TIMES = 3  # a zone is crowded with more than this many times its fair share of the people
PEOPLE = 20  # ... and at least this many, as a handful is luck
SHARE = 0.01  # crowded people are told of from this share of a model's


@dataclass(frozen=True)
class Finding:
    code: str  # CROWDED, UNSETTLED or LEFT_OUT
    step: str  # the model or the loop; "" for the whole run
    says: str  # what is wrong, in a sentence or two
    do: str  # what to do about it
    numbers: dict[str, float] = field(default_factory=dict)  # those behind it

    @property
    def text(self) -> str:
        return f"{self.says} {self.do}"


def findings(folder: str | Path, few: int = 0) -> list[Finding]:
    """Those of the run in `folder`: none when it is not finished. Of a study, those of its run of the project as it is;
    of several seeds, each finding once, at its worst. few: a count of households under this is said as "a few"."""
    folder = Path(folder)
    if study_runs.is_study(folder):
        folder = study_runs.run_folder(folder, study_runs.FIRST)
    if seeds.is_seeds(folder):
        worst: dict[tuple[str, str], Finding] = {}
        for _, one in sorted(seeds.finished(folder).items()):
            for found in findings(one, few):
                had = worst.setdefault((found.code, found.step), found)
                if found.numbers.get("share", 0) > had.numbers.get("share", 0):
                    worst[found.code, found.step] = found
        return list(worst.values())
    if not runs.is_run(folder):
        return []
    meta = runs.read(folder)
    if meta.get("status") != "finished":
        return []
    return [*_left_out(meta, few), *_unsettled(folder), *_crowded(folder, meta)]


def _left_out(meta: dict, few: int) -> list[Finding]:
    """Households that the run left out, as one of their choices had no available alternative."""
    skipped = meta.get("skipped") or {}
    count, share = skipped.get("households") or 0, skipped.get("share") or 0.0
    if not count:
        return []
    if count < few:  # the percentage would give the count away, as the households of the run are told too
        who = "A few households were left out of the run"
    else:
        who = f"{count:,} household{' was' if count == 1 else 's were'} left out of the run ({100 * share:.2g}%)"
    says = f"{who}, as a choice of theirs had no available alternative."
    do = "outputs/skipped_households.parquet in the run's folder lists them."
    return [Finding(LEFT_OUT, "", says, do, {"households": count, "share": share})]


def _unsettled(folder: Path) -> list[Finding]:
    """Loops with an until: whose last pass did not meet it."""
    path = Layout(folder).outputs / "loop.parquet"
    if not path.exists():
        return []
    rows = pl.read_parquet(path)
    if "until" not in rows.columns:
        return []
    out = []
    for row in rows.sort("iteration").group_by("loop", maintain_order=True).last().sort("loop").iter_rows(named=True):
        change, until, passes = row["demand_change"], row["until"], row["iteration"]
        if row["converged"] or until is None or change is None:  # no test to meet, or one pass: nothing to measure
            continue
        says = (
            f"The loop {row['loop']} stopped after {passes} passes before the demand had settled: it still changed by "
            f"{100 * change:.2g}%, and until: asks for under {100 * until:g}%."
        )
        do = "Raise the loop's max_iterations:, or loosen its until:."
        out.append(Finding(UNSETTLED, row["loop"], says, do, {"change": change, "until": until, "passes": passes}))
    return out


def _crowded(folder: Path, meta: dict) -> list[Finding]:
    """Models whose shadow prices sent many people to a few zones: the share of its people in zones that hold PEOPLE or
    more and over TIMES their fair number, which is the zone's share of the targets times the people. Not for prices
    that were kept from another run, nor for targets that are ceilings."""
    if meta.get("kept_prices"):
        return []
    out = []
    for path in sorted(Layout(folder).shadow.glob("*.parquet")):
        table = pl.read_parquet(path)
        if table.is_empty() or ("balance" in table.columns and table["balance"][0] == "ceiling"):
            continue
        share = crowded_share(table)
        if share < SHARE:
            continue
        model, method = path.stem, table["method"][0]
        says = (
            f"{model.replace('_', ' ').capitalize()}: {100 * share:.2g}% of those who chose are crowded into zones with "
            f"over {TIMES} times their fair share, so trips, and totals such as vehicle miles, can be far too long."
        )
        other = "" if method == "expected" else "switch the method to Expected demand (method: expected), "
        households = f" than its {n:,}" if (n := meta.get("households")) else ""
        do = f"Run more households{households}, {other}or switch shadow pricing off."
        out.append(Finding(CROWDED, model, says, do, {"share": share}))
    return out


def crowded_share(table: pl.DataFrame) -> float:
    """The share of the people of a shadow price table (segment, zone, target, modelled) who are in crowded zones.
    Segments whose targets are the same, up to how they are scaled, compete for the same places: they count together."""
    zones = table["zone"].unique(maintain_order=True)
    target, modelled = (
        table.pivot("zone", index="segment", values=name, sort_columns=True).drop("segment").to_numpy().astype(float)
        for name in ("target", "modelled")
    )
    assert target.shape[1] == len(zones)
    alike: dict[bytes, list[int]] = {}
    for i, row in enumerate(target):
        if row.sum() > 0:
            alike.setdefault(np.round(row / row.sum(), 9).tobytes(), []).append(i)
    crowded = 0.0
    for rows in alike.values():
        held = modelled[rows].sum(axis=0)
        fair = target[rows[0]] / target[rows[0]].sum() * held.sum()
        crowded += held[(held >= PEOPLE) & (held > TIMES * fair)].sum()
    total = modelled.sum()
    return float(crowded / total) if total > 0 else 0.0
