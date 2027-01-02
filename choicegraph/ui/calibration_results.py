"""What the Results screen shows of a calibration: runs/NAME/calibration/, as `choicegraph calibrate` wrote it.

The numbers are those of its CSVs (core/calibration/calibrate.py writes them): each target row before and after, each shift
with its cells, and by how much a shift moves a row (sensitivity.csv). What is added is plain words for the names (plain_names.py)
and where the shifts stand now: a scenario, or the project's own numbers.
"""

from __future__ import annotations

import csv
import functools
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.packages.run_order import label_in
from ..errors import ChoicegraphError
from .compare_results import plain_value
from .one_run_results import read_csv
from .plain_names import Words, plain_name

if TYPE_CHECKING:
    from .project_view import _Loaded

_OF = re.compile(r"^(?P<name>.*) \{(?P<of>.*)\}$")  # a shift of an entry with group:, "active {WALK}"


def _rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _number(text: str | None) -> float | None:
    x = float(text) if text else math.nan
    return x if math.isfinite(x) else None


def folder_of(run: Path) -> Path | None:
    """The folder a calibration wrote in a saved run. None for a run that is no calibration, and for one that an earlier
    version calibrated, which has no about.json."""
    from ..core.saved import runs

    folder = run / runs.CALIBRATION
    return folder if (folder / "about.json").is_file() else None


def met(run: Path) -> dict | None:
    """{met, rows}: how many calibrated target rows ended inside their tolerance, for the list of runs."""
    folder = folder_of(run)
    if folder is None:
        return None
    path = folder / "targets.csv"
    return _met(path, path.stat().st_mtime_ns)


@functools.lru_cache(maxsize=64)
def _met(path: Path, stamp: int) -> dict:
    rows = [r for r in _rows(path) if r["objective"] == "true"]
    return {"met": sum(r["inside"] == "true" for r in rows), "rows": len(rows)}


def view(run: Path, loaded: "_Loaded | None") -> dict | None:
    """The calibration of a saved run. loaded: the project as it now reads, for its words and where the shifts stand."""
    folder = folder_of(run)
    if folder is None:
        return None
    about = json.loads((folder / "about.json").read_text(encoding="utf-8"))
    words = loaded.words if loaded else Words()
    shifts = _shifts(folder, words, loaded)
    targets = _targets(folder, about["targets"], [s["name"] for s in shifts], words, loaded)
    every = [r for t in targets if t["calibrated"] for r in t["rows"]]
    keep = ("name", "description", "method", "reason", "kept", "notes", "apart", "few")
    return {
        **{k: about[k] for k in keep},
        "loose": about.get("loose", []),  # a run saved before 0.3 has none
        "standing": _standing(about, run, loaded),
        "rows": len(every),
        "met": sum(r["met"] for r in every),
        "met_before": sum(r["met_before"] for r in every),
        "targets": targets,
        "shifts": shifts,
        "passes": [
            {
                "number": int(r["pass"]),
                "met": int(r["rows_inside"]),
                "furthest": _number(r["furthest_gap_in_tolerances"]),
            }
            for r in _rows(folder / "passes.csv")
        ],
        "watched": [{"name": p.stem, **read_csv(p)} for p in sorted(folder.glob("watch/*.csv"))],
    }


def _standing(about: dict, run: Path, loaded: "_Loaded | None") -> dict:
    """Where the shifts stand now (calibrate.standing); "nothing": the calibration moved no number."""
    if not about["scenario"]:
        return {"is": "nothing", "run": run.name}
    if loaded is None:
        return {"is": "unknown", "run": run.name}
    from ..core.calibration import calibrate

    try:
        now, by = calibrate.standing(loaded.decl, about["name"], run)
    except (ChoicegraphError, OSError):
        return {"is": "unknown", "run": run.name}
    return {"is": now, "run": by}


# --------------------------------------------------------------------------- the targets
def _targets(folder: Path, about: list[dict], shifts: list[str], words: Words, loaded: "_Loaded | None") -> list[dict]:
    """Each target with its rows, those that count before those only reported. A row of a calibrated target that no choice
    could give is in `left_out` by its name, and one that its CSV says not to use in `unused`. `error` is one standard error
    of the target, as a share of it, and `few` how many of the target's two levels of `warn:` that reaches. `asked` is the
    tolerance before its sample made it wider. `sample` is the observations of the row itself, and `whole` all those that its
    share is of."""
    rows = _rows(folder / "targets.csv")
    moves = _rows(folder / "sensitivity.csv")  # of the calibrated targets' rows, which come first
    out = []
    at = 0
    for t in about:
        mine = rows[at : at + len(t["keys"])]
        answers = moves[at : at + len(t["keys"])]
        at += len(t["keys"])
        calibrated = bool(mine[0]["loss"])  # objective: false has none
        made: list[dict] = []
        left_out: list[str] = []
        unused: list[str] = []
        for k, (key, r) in enumerate(zip(t["keys"], mine, strict=True)):
            said = _key_said(key, t, words, loaded)
            if calibrated and r["objective"] != "true":
                (unused if r["use"] == "no" else left_out).append(", ".join(said))
                continue
            before, after, target = _number(r["before"]), _number(r["after"]), float(r["target"])
            tolerance, error = float(r["tolerance"]), _number(r["error"])
            made.append(
                {
                    "said": said,
                    "name": r["row"],
                    "target": target,
                    "tolerance": tolerance,
                    "sample": _number(r["count"]),
                    "whole": _number(r["n"]),
                    "asked": float(r["asked"]),
                    "error": error,
                    "few": _few(error, t["warn"]),
                    "before": before,
                    "after": after,
                    "drawn": _number(r["saved_run"]) if calibrated else None,
                    "met": r["inside"] == "true",
                    "met_before": before is not None and abs(before - target) <= tolerance,
                    "moves": [_number(answers[k][s]) or 0.0 for s in shifts] if k < len(answers) else [],
                }
            )
        out.append(
            {
                "name": t["name"],
                "calibrated": calibrated,
                "share": t["value"] == "share",
                "value": t["value"],
                "source": t["source"],
                "of": _bins_of(t, words),
                "rows": made,
                "left_out": left_out,
                "unused": unused,
            }
        )
    return sorted(out, key=lambda t: not t["calibrated"])


def _few(error: float | None, warn: Sequence[float]) -> int:
    """How many of a target's two levels of `warn:` a row's sampling error reaches."""
    return 0 if error is None else (error >= warn[0]) + (error > warn[1])


def _key_said(key: list[str], target: dict, words: Words, loaded: "_Loaded | None") -> list[str]:
    """What a target row counts, a part for each of its group columns, in plain words."""
    said = []
    columns = target["by"]
    if target["bins"]:
        key, (lo, hi) = key[:-2], key[-2:]
        said.append(f"{hi} or less" if lo == "-inf" else f"{lo} or more" if hi == "inf" else f"{lo} to {hi}")
    parts = []
    for column, value in zip(columns, key):
        codes: dict = {}
        entity = loaded.declarations.entities.get(target["from"]) if loaded else None
        if entity is not None and column in entity.attrs:
            codes = {str(code): str(text) for code, text in entity.attrs[column].codes.items() if text}
        parts.append(codes.get(value) or plain_value(words, value, value, column))
    return [p for p in (*parts, *said) if p]


def _bins_of(target: dict, words: Words) -> str:
    """What the bins of a target are of, in words; "" for a target without bins."""
    value = target["bins"]
    return "" if not value else words.columns.get(f"{target['from']}.{value}") or plain_name(value)


# --------------------------------------------------------------------------- the shifts
def _shifts(folder: Path, words: Words, loaded: "_Loaded | None") -> list[dict]:
    steps = {label_in(sid): sid for sid in loaded.ids} if loaded else {}
    cells: dict[str, list[dict]] = {}
    for c in _rows(folder / "cells.csv"):
        cells.setdefault(c["shift"], []).append(
            {
                "step": steps.get(c["model"]),
                "model": c["model"],
                "said": _cell_said(c, words),
                "name": c["name"]
                + (f"[{', '.join(x for x in (c['index'], c['alt']) if x)}]" if c["index"] or c["alt"] else ""),
                "before": float(c["before"]),
                "after": float(c["after"]),
            }
        )
    return [
        {
            "name": s["shift"],
            "said": _shift_said(s["shift"], words),
            "value": float(s["value"]),
            "lowest": float(s["lowest"]),
            "highest": float(s["highest"]),
            "at_limit": s["at_limit"] == "true",
            "could_be_off": _number(s.get("could_be_off") or ""),
            "cells": cells.get(s["shift"], []),
        }
        for s in _rows(folder / "shifts.csv")
    ]


def _shift_said(name: str, words: Words) -> str:
    """A shift by the name its entry gives it, with what `group:` told it apart by in words."""
    found = _OF.match(name)
    if found is None:
        return name
    of = found["of"].split(", ")
    said = ", ".join(words.terms.get(k) or words.names.get(k) or plain_name(k) for k in of)
    return said if said.lower().startswith(found["name"].lower()) else f"{found['name']}: {said}"


def _cell_said(cell: dict[str, str], words: Words) -> str:
    """A coefficient in words: its term, then its keys and its alternative."""
    model, name = cell["model"], cell["name"]
    keys = [k.strip() for k in cell["index"].split(",") if k.strip() and k.strip() != "*"]
    term = words.terms.get(f"{model}.{name}") or words.terms.get(name) or words.parts.get(name) or plain_name(name)
    return " · ".join([term, *(words.name(k, model) for k in [*keys, *([cell["alt"]] if cell["alt"] else [])])])
