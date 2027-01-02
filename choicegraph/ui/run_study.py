"""A study on the Run screen: what starting it would do, and how it goes. The runner starts and stops it, as it does a run
(run_queue.py); what is said here comes from the study's file and from study.json, which the study keeps up to date."""

from __future__ import annotations

import statistics
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.saved import study_runs
from ..errors import ChoicegraphError
from .without_commands import in_app

if TYPE_CHECKING:
    from .project_view import Workspace

FAILED = 5  # runs that failed whose reason shows


def ahead(ws: "Workspace", name: str) -> dict:
    """What `choicegraph study NAME` would draw: {error} alone for one that can't run. varies: {what: its range, in words}; runs:
    all that it takes. How many of them are there already is said with the commands (commands.plan)."""
    from ..core.study_plan import Plan

    try:
        plan = Plan.of(str(ws.root), name, ws.flow, {}, None, make_skims=False)
        return {
            "name": name,
            "error": None,
            "says": plan.study.description,
            "varies": [
                {"name": i, "own": plan.changes["base"].said(i), "range": how} for i, how in plan.varies.items()
            ],
            "draws": plan.study.runs,
            "scenarios": list(plan.study.scenarios),
            "runs": len(plan.runs),
            "notes": plan.notes(),
        }
    except (ChoicegraphError, OSError) as exc:
        return {"name": name, "error": in_app(str(exc))}


def goes(folder: Path, going: bool) -> dict:
    """How far a study is, by its folder: {done, of, now, failed, left}, with the run whose steps the page shows (`shown`).
    now: the runs that go; left: about how many seconds the others take, None before one has ended."""
    meta = study_runs.read(folder)
    each: dict[str, dict] = {n: r for n, r in meta["runs"].items() if n in (meta.get("wanted") or [])}
    now = [n for n, r in each.items() if going and r["status"] == "running"]
    done = [r for r in each.values() if r["status"] == "finished"]
    failed = [{"name": n, "message": r.get("message")} for n, r in each.items() if r["status"] == "failed"]
    left = len(meta.get("wanted") or []) - len(done) - len(failed)
    took = [r["seconds"] for r in done if r.get("seconds")]
    return {
        "done": len(done),
        "of": len(meta.get("wanted") or []),
        "now": now,
        "failed": failed[:FAILED],
        "failures": len(failed),
        "left": round(statistics.median(took) * left / len(now)) if took and now else None,
        "shown": now[-1] if now else study_runs.FIRST,
        "peak_gb": max((r.get("peak_gb") or 0 for r in each.values()), default=0) or None,
    }
