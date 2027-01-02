"""What a calibration has done so far, kept after each pass so that `choicegraph calibrate NAME --resume` carries on
from there: in runs/NAME/calibration/progress/, the shifts and the values of every pass, and what the passes taught the
solve. The models' probabilities are not kept: the last pass is run once more, and gives them again.

A calibration that carries on ends where one that never stopped does. When what it was asked has changed since (a
target, a limit, the method, the sample), what the passes taught holds no longer: it starts over then, but from the
shifts of the best pass (Progress.changed)."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ...errors import SpecError
from ...machine.files import discard
from ..reporting.text_format import and_
from ..saved import runs
from .solve import SpsaState, reason_text

if TYPE_CHECKING:
    from .calibrate import Plan, Row

FOLDER = "progress"  # in runs/<name>/calibration/
FILE = "progress.json"
DRAWN = "before"  # the summaries as the first pass drew them, a Parquet file each
GOES_ON = (None, "passes")  # why a calibration ended, when more passes may bring it nearer (None: it was stopped)


def name_in(run_folder: Path) -> str:
    """The calibration whose passes a run's folder holds; empty where there are none to read."""
    try:
        said = json.loads((run_folder / runs.CALIBRATION / FOLDER / FILE).read_text(encoding="utf-8"))
        return str(said.get("name") or "")
    except (OSError, ValueError):
        return ""


def asked(at: "Plan", options: dict[str, Any]) -> dict[str, Any]:
    """What the numbers of a calibration's passes follow from, as JSON holds it: its shifts with the values of their
    cells, its targets, its method and the options of the run."""
    text = lambda value: json.dumps(value, default=str, sort_keys=True)
    follows = [None if a is None else np.asarray(a).tolist() for a in (at.links, at.down, at.damping)]
    return {
        "shifts": {
            s.name: {"move": [s.lo, s.hi], "cells": [[c.model, c.name, c.index, c.alt, c.value] for c in s.cells]}
            for s in at.shifts
        },
        "targets": {m.name: text([m.rows.to_dicts(), m.weight, m.loss, m.rerun]) for m in at.matched},
        "method": text([at.cal.method.use, at.cal.method.options, follows]),
        "options": {name: json.loads(text(value)) for name, value in options.items()},
        # whose values before come from the first pass's full run
        "beside": {
            **{name: text(vars(s)) for name, s in at.watched.items()},
            **{r.name: text([vars(r.summary), r.target.value]) for r in at.reported},
        },
    }


@dataclass
class Progress:
    asked: dict[str, Any]
    rows: list[dict[str, Any]]  # each pass's line of passes.csv
    x: list[np.ndarray]  # each pass's shifts
    values: list[np.ndarray]  # and the calibrated values it gave
    best: int  # the number of the pass kept: nearest the targets, or with every row inside
    since_best: int
    left_out: np.ndarray
    learned: np.ndarray
    table: np.ndarray | None
    slope: np.ndarray | None  # of Replies
    spsa: dict[str, Any] | None
    when: str  # its last pass ended
    reason: str | None = None  # why it ended; None while it goes, and when it was stopped
    name: str = ""  # of the calibration, which the run may not have
    drawn_before: dict[str, pl.DataFrame] = field(default_factory=dict)
    # against the calibration as it is now (check): what is not as it was, and the shifts of the best pass
    changed: list[str] = field(default_factory=list)
    start: np.ndarray | None = None

    # ------------------------------------------------------------------ on disk
    def write(self, folder: Path, anew: bool = False) -> None:
        """Into runs/<name>/calibration/. The file is replaced whole, so one cut short leaves the pass before.
        anew: this is the first pass of a calibration, so the summaries of one before it go."""
        into = Path(folder) / FOLDER
        if anew:
            discard(into / DRAWN)
        if self.drawn_before and not (into / DRAWN).is_dir():
            made = into / f"{DRAWN}.new"
            shutil.rmtree(made, ignore_errors=True)
            made.mkdir(parents=True)
            for name, table in self.drawn_before.items():
                table.write_parquet(made / f"{name}.parquet")
            made.rename(into / DRAWN)
        into.mkdir(parents=True, exist_ok=True)
        plain = {k: v for k, v in vars(self).items() if k not in ("drawn_before", "changed", "start")}
        new = into / f"{FILE}.new"
        new.write_text(json.dumps(plain, default=lambda a: a.tolist()), encoding="utf-8")
        os.replace(new, into / FILE)

    @classmethod
    def read(cls, run_folder: Path) -> "Progress | None":
        """What the calibration in a run's folder has done, or the one a stopped run of its name set aside."""
        for run in (Path(run_folder), runs.beside(Path(run_folder))):
            kept = run / runs.CALIBRATION / FOLDER
            if (kept / FILE).is_file():
                break
        else:
            return None
        try:
            d = json.loads((kept / FILE).read_text(encoding="utf-8"))
            for name in ("x", "values"):
                d[name] = [np.array(a, float) for a in d[name]]
            for name in ("learned", "table", "slope"):
                d[name] = None if d[name] is None else np.array(d[name], float).reshape(-1, d["x"][0].size)
            d["left_out"] = np.array(d["left_out"], bool)
            drawn = {f.stem: pl.read_parquet(f) for f in sorted((kept / DRAWN).glob("*.parquet"))}
            return cls(**d, drawn_before=drawn)
        except (ValueError, KeyError, TypeError) as error:
            raise SpecError(f"{kept / FILE} cannot be read ({error}); calibrate without --resume") from None

    # ------------------------------------------------------------------ what a calibration that goes on needs
    @property
    def passes(self) -> int:
        return len(self.x)

    def lines(self, row: "type[Row]") -> "list[Row]":
        return [row(**r) for r in self.rows]

    def random(self) -> SpsaState | None:
        if self.spsa is None:
            return None
        state = SpsaState.start()
        state.rng.bit_generator.state = self.spsa["rng"]
        state.k, state.gain = self.spsa["k"], self.spsa["gain"]
        state.scale = None if self.spsa["scale"] is None else np.array(self.spsa["scale"], float)
        return state

    def check(self, at: "Plan", options: dict[str, Any], limit: int) -> "Progress":
        """Set beside the calibration as it is now: what changed, and the shifts to start from. Refused when there is
        nothing to carry on. limit: the passes allowed, the ones done included."""
        self.changed = []
        said, now = f"calibrate {at.cal.name} --resume", asked(at, options)
        was, best = self.asked["shifts"], self.x[self.best - 1]
        value = dict(zip(was, best))
        cells = {s: was[s]["cells"] == new["cells"] for s, new in now["shifts"].items() if s in was}
        self.start = np.array(
            [np.clip(value[s.name], s.lo, s.hi) if cells.get(s.name) else 0.0 for s in at.shifts], float
        )
        moved = [s for s, same in cells.items() if not same]
        if not any(cells.values()):
            why = (
                "the coefficients its shifts move are not the ones it started from (accepted since, or edited)"
                if moved
                else "it has none of the shifts it had"
            )
            raise SpecError(f"{said}: {why}, so there is nothing to carry on; calibrate without --resume")
        added = [s for s in now["shifts"] if s not in was]
        gone = [s for s in was if s not in now["shifts"]]
        limits = [s for s, same in cells.items() if same and was[s]["move"] != now["shifts"][s]["move"]]
        old, new = self.asked["targets"], now["targets"]
        targets = [t for t in dict.fromkeys([*old, *new]) if old.get(t) != new.get(t)]
        had, given = self.asked["options"], now["options"]
        for names, text in [
            (targets, "the targets of {}"),
            (added, "{}, new: from 0"),
            (moved, "the coefficients {} moves: from 0"),
            (gone, "{}, gone"),
            (limits, "the limits of {}"),
        ]:
            if names:
                shown = and_(names[:5]) + (f" ({len(names)} in all)" if len(names) > 5 else "")
                self.changed.append(text.format(shown))
        if self.asked["method"] != now["method"]:
            self.changed.append("the method")
        if had != given:
            self.changed.append(f"the options ({_shown(had)}; now {_shown(given)})")
        seen = self.asked["beside"]
        beside = [name for name, what in now["beside"].items() if seen.get(name) != what]
        if beside:
            self.changed.append(f"what is only reported ({and_(beside)})")
        if self.changed:
            return self
        if self.reason not in GOES_ON:
            raise SpecError(
                f"{said}: it is done, {reason_text(str(self.reason))}. Change its targets or its limits to carry on "
                f"from its shifts, or calibrate without --resume to start over"
            )
        if self.reason == "passes" and self.passes >= limit:
            raise SpecError(
                f"{said}: it has done {self.passes} passes and is allowed {limit}; --passes {self.passes + 5} gives it "
                f"five more"
            )
        return self


def _shown(options: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v}" for k, v in options.items()) or "none"


def spsa_kept(state: SpsaState | None) -> dict[str, Any] | None:
    if state is None:
        return None
    scale = None if state.scale is None else np.asarray(state.scale).tolist()
    return {"rng": state.rng.bit_generator.state, "k": state.k, "gain": state.gain, "scale": scale}


def carry_over(run_folder: Path, to: Path) -> bool:
    """What a stopped calibration did goes into the last result that is put back in its place (Previous.restore):
    --resume reads it there. Whether there was any."""
    kept, there = (Path(f) / runs.CALIBRATION / FOLDER for f in (run_folder, to))
    if not (kept / FILE).is_file():
        return False
    shutil.rmtree(there, ignore_errors=True)
    there.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(kept), str(there))
    return True
