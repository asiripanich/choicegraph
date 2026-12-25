"""What the Results screen shows: one saved run, or two side by side, read from the runs' folders.

One run is its run.json, its steps.csv (one row per step; a step that ran in several blocks is one row, with its
rows summed and its longest time), the summaries it wrote (outputs/<package>/summaries/*.csv), and which of its
steps an edit since made stale (`choicegraph status`, core/status.py).

Two runs are `choicegraph compare` (core/compare.py) worked out in memory: the summaries side by side, ranked by how
much they moved, the trips, roads and transit totals, and each run's time and memory. Nothing is written unless the
page asks to save the tables, which writes runs/<scenario>/compare/ as the command does.
"""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path

from ..errors import SpecError
from .runner import summarise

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
    """A small CSV as {columns, rows, height}, numbers as numbers (without loading polars for a summary)."""
    rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))
    head, body = (rows[0], rows[1:]) if rows else ([], [])
    return {"columns": head, "rows": [[_number(c) for c in r] for r in body[:limit]], "height": len(body)}


def _folder(root: Path, name: str) -> Path:
    """A saved run's folder, by its name: base, or base/seed_0 for one run of several seeds."""
    from ..core.saved import runs, seeds

    of, _, seed = name.partition("/")
    folder = runs.run_folder(root, of)
    if seed:
        folder /= seed if seed in {f"{seeds.PREFIX}{k}" for k in seeds.run_metas(folder)} else "nothing"
    if not (folder / "run.json").exists():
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


def run_view(root: Path, name: str) -> dict:
    """One saved run: what run.json says, its steps, its summaries, and what an edit made stale."""
    from ..core.saved import runs
    from ..core.world.layout import Layout

    folder = _folder(root, name)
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

            s = status(folder, root)
            stale = {"stale": [x.to_json() for x in s.stale], "gone": list(s.gone), "error": None}
        except (SpecError, OSError, KeyError, ValueError) as exc:
            stale["error"] = str(exc)
    keep = ("status", "started", "ended", "seconds", "peak_gb", "message", "seed", "flow", "choicegraph")
    return {
        "name": name,
        "meta": {k: meta.get(k) for k in keep if meta.get(k) is not None},
        "scenario": (meta.get("scenario") or {}).get("name")
        if isinstance(meta.get("scenario"), dict)
        else meta.get("scenario"),
        "steps": _steps(folder),
        "summaries": summaries,
        **stale,
    }


def compare_view(root: Path, base: str, scenario: str, save: bool = False, anyway: bool = False) -> dict:
    """Two saved runs side by side, as `choicegraph compare SCENARIO --base BASE` works them out. Runs of different
    households or seeds come back as {"refused": why} until the page asks for them `anyway`. edited: what was edited
    between the two, apart from what else they were told differently (told): a change that is most often the one
    to see."""
    from ..core.compare import EDITED, FOLDER, OtherPeople, _biggest, compare

    a, b = _folder(root, base), _folder(root, scenario)
    try:
        result = compare(b, a, anyway=anyway)
    except OtherPeople as exc:
        return {"base": base, "scenario": scenario, "refused": exc.why}
    saved = result.write(b / FOLDER).resolve() if save else None
    if saved is not None and saved.is_relative_to(root):  # runs_dir: of local.yaml may be anywhere
        saved = saved.relative_to(root)
    ranked = []
    for name, df in result.summaries.items():
        big = _biggest(name, df, result.values.get(name))
        ranked.append(
            {
                "name": name,
                "value": result.values.get(name),
                "moved": None
                if big is None
                else {"label": big[1], **{k: big[2][f"{big[3]}{k}"] for k in ("base", "scenario", "change")}},
                "size": 0.0 if big is None else (big[0] if math.isfinite(big[0]) else 1e9),
                **frame(df),
            }
        )
    ranked.sort(key=lambda r: -r["size"])
    tables = {}
    for key, table in (
        ("runs", result.costs),
        ("roads", result.roads),
        ("transit", result.transit),
        ("trips", result.trips),
    ):
        if table is not None and table.height:
            tables[key] = frame(table)
    return {
        "base": base,
        "anyway": anyway,
        "told": [line for line in result.told if not line.startswith(EDITED)],
        "edited": next((line.removeprefix(EDITED) for line in result.told if line.startswith(EDITED)), None),
        "scenario": scenario,
        "tables": tables,
        "summaries": ranked,
        "only_one": result.only_one,
        "left_out": result.left_out,
        "saved": None if saved is None else saved.as_posix(),
    }
