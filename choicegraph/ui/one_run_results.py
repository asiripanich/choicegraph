"""What the Results screen shows of a saved run, read from its folder.

It is its run.json, its steps.csv (one row per step; a step that ran in several blocks is one row, with its
rows summed and its longest time), the summaries it wrote (outputs/<package>/summaries/*.csv), and which of its
steps an edit since made stale (`choicegraph status`, core/status.py).
"""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path
from typing import TYPE_CHECKING

from ..errors import SpecError
from .run_queue import summarise

if TYPE_CHECKING:
    from ..core.check.graph import SystemGraph

ROWS = 300  # rows of a table sent to the page


def _cell(x: object) -> object:
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return x


def frame(df, limit: int = ROWS) -> dict:
    """A polars table as {columns, rows, height}, its first `limit` rows."""
    return {
        "columns": list(df.columns),
        "rows": [[_cell(v) for v in row] for row in df.head(limit).iter_rows()],
        "height": df.height,
    }


def _number(text: str) -> object:
    try:
        x = float(text)
    except ValueError:
        return text
    if not math.isfinite(x):
        return text  # inf, the open end of a histogram's last bin
    return int(x) if x.is_integer() and "." not in text and "e" not in text.lower() else x


def read_csv(path: Path, limit: int = ROWS) -> dict:
    """A small CSV as {columns, rows, height}, numbers as numbers (without loading polars for a summary). A column where one
    starts with a zero that no number has, such as 06075, holds codes: they stay as they are written."""
    rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))
    head, body = (rows[0], rows[1:]) if rows else ([], [])
    codes = {i for r in body for i, c in enumerate(r) if c[:1] == "0" and c.isdecimal() and c != "0"}
    shown = [[c if i in codes else _number(c) for i, c in enumerate(r)] for r in body[:limit]]
    return {"columns": head, "rows": shown, "height": len(body)}


def saved_folder(root: Path, name: str) -> Path:
    """A saved run's folder, by its name: base, or base/seed_0 for one run of several seeds, or fares/base_000 for a study's
    own run of the project as it is."""
    from ..core.saved import runs, seeds, study_runs

    of, _, part = name.partition("/")
    folder = runs.run_folder(root, of)
    if part == study_runs.FIRST and study_runs.is_study(folder):
        folder = study_runs.run_folder(folder, part)
    elif part:
        folder /= part if part in {f"{seeds.PREFIX}{k}" for k in seeds.run_metas(folder)} else "nothing"
    if not (runs.is_run(folder) or seeds.is_seeds(folder)):
        raise SpecError(f"there is no saved run {name!r}")
    return folder


def _steps(folder: Path) -> list[dict]:
    path = folder / "steps.csv"
    if not path.exists():  # it stopped before the end, where steps.csv is written: the steps it had begun
        begun = summarise(folder / "progress.jsonl", going=False)["steps"]
        return [{**s, "parts": s["ended"]} for s in begun]
    out: dict[tuple, dict] = {}
    for r in csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))):
        key = (r.get("package"), r.get("name"), r.get("loop"), r.get("iteration"))
        s = out.setdefault(
            key,
            {"package": r.get("package"), "name": r.get("name"), "loop": r.get("loop") or None,
             "iteration": r.get("iteration") or None, "seconds": 0.0, "rows": 0, "peak_gb": None, "parts": 0},
        )  # fmt: skip
        s["parts"] += 1
        s["seconds"] = max(s["seconds"], float(r.get("seconds") or 0))
        s["rows"] += int(float(r.get("rows") or 0))
        if r.get("peak_gb"):
            s["peak_gb"] = max(s["peak_gb"] or 0.0, float(r["peak_gb"]))
    return list(out.values())


def _seeds_view(root: Path, name: str, folder: Path, graph: "SystemGraph | None") -> dict:
    """A run of several seeds as one: how it went as a whole, and of each step the average of its seeds and the highest
    peak. An edit makes the same steps stale for every seed, so the first says which. Each seed has its own summaries."""
    from ..core.saved import seeds

    meta = seeds.summary(folder)
    done = [f"{name}/{seeds.PREFIX}{k}" for k in seeds.finished(folder)]
    first = run_view(root, done[0], graph) if done else {"steps": [], "stale": [], "gone": [], "error": None}
    each: dict[tuple, list[dict]] = {}
    for seed in done:
        for s in _steps(saved_folder(root, seed)):
            each.setdefault((s["package"], s["name"], s["loop"], s["iteration"]), []).append(s)
    steps = [
        {
            **same[0],
            "seconds": sum(s["seconds"] for s in same) / len(same),
            "rows": round(sum(s["rows"] for s in same) / len(same)),
            "peak_gb": max((s["peak_gb"] for s in same if s["peak_gb"] is not None), default=None),
        }
        for same in each.values()
    ]
    keep = ("status", "outcome", "started", "ended", "seconds", "peak_gb", "seed")
    return {
        "name": name,
        "meta": {k: meta.get(k) for k in keep if meta.get(k) is not None},
        "scenario": meta.get("scenario"),
        "seeds": len(done),
        "steps": steps,
        "summaries": [],
        "found": _found(folder, steps),
        **{k: first[k] for k in ("stale", "gone", "error")},
    }


def run_view(root: Path, name: str, graph: "SystemGraph | None" = None) -> dict:
    """One saved run: what run.json says, its steps, its summaries, and what an edit made stale. graph: the project's
    (core.status)."""
    from ..core.saved import runs, seeds
    from ..core.world.run_folder_layout import Layout

    folder = saved_folder(root, name)
    if seeds.is_seeds(folder):
        return _seeds_view(root, name, folder, graph)
    meta = runs.read(folder)
    meta["status"] = runs.status(meta)  # stopped, when its process is gone and wrote no end
    summaries = []
    outputs = Layout(folder).outputs
    for path in sorted(outputs.glob("*/summaries/*.csv")):
        summaries.append({"name": path.stem, "package": path.parent.parent.name, **read_csv(path)})
    stale: dict = {"stale": [], "gone": [], "error": None}
    if meta.get("status") == "finished":
        try:
            from ..core.status import status

            s = status(folder, root, graph=graph)
            stale = {"stale": [x.to_json() for x in s.stale], "gone": list(s.gone), "error": None}
            if s.unseen and not (s.stale or s.gone):
                stale["error"] = f"No edit found, but not checked: {s.unseen}."
        except (SpecError, OSError, KeyError, ValueError) as exc:
            stale["error"] = str(exc)
    keep = ("status", "started", "ended", "seconds", "peak_gb", "message", "seed", "flow", "choicegraph")
    steps = _steps(folder)
    return {
        "name": name,
        "meta": {k: meta.get(k) for k in keep if meta.get(k) is not None},
        "scenario": (meta.get("scenario") or {}).get("name")
        if isinstance(meta.get("scenario"), dict)
        else meta.get("scenario"),
        "steps": steps,
        "summaries": summaries,
        "found": _found(folder, steps),
        **stale,
    }


def _found(folder: Path, steps: list[dict]) -> list[dict]:
    """What looks wrong in a run (core.saved.odd_results), a line of the Results screen each. open: the step of the model that it
    is about, which the line opens; steps: those of the run."""
    from ..core.saved import odd_results

    ids = {s["name"]: f"{s['package']}.{s['name']}" for s in steps}
    return [
        {"says": f.says, "do": f.do, "open": ids.get(f.step) if f.code == odd_results.CROWDED else None}
        for f in odd_results.findings(folder)
    ]
