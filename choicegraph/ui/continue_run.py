"""Carrying on from a saved run in the app: which of its steps run again after an edit, and which are taken from it.

A run that kept places to carry on from (its checkpoints, core.saved.checkpoints) need not be made again from the beginning:
`choicegraph run --from` starts at the last place before the first step that is out of date (core.status). The Run form asks here
what that would be before anything starts, and draws it on the graph. A run that failed or was stopped is carried on in the same
way: what it did not get to is out of date.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.packages.run_order import label_in
from ..core.saved import runs
from ..core.saved.checkpoints import checkpoints_of
from ..core.world.run_folder_layout import Layout
from ..errors import SpecError

if TYPE_CHECKING:
    from .project_view import Workspace

NOT_RUN = "did not run"  # core.status, of a step that a run which stopped did not get to


def kept_places(folder: Path) -> bool:
    """Whether a run's folder has places to carry on from, asked of every run in the list."""
    try:
        return any(Layout(folder).checkpoints.iterdir())
    except OSError:
        return False


def places(folder: Path, meta: dict) -> bool:
    """Whether a run can be carried on: it is over, and kept places. A calibration has a way of its own (calibrate.js)."""
    return runs.status(meta) != "running" and not (folder / "calibration").is_dir() and kept_places(folder)


def ahead(ws: Workspace, name: str) -> dict:
    """What `choicegraph run --from` would do with a saved run as the project is now: {run, status, flow, scenario; ok, and why
    not; after: the step of the place that it carries on from; keeps, again: the steps that are taken from the run, and those that
    run again, in run order; changed: the steps with an edit of their own, {step, reason}; stopped: the first step that the run
    did not get to; unseen: what the run kept no record of}."""
    from ..core.status import checkpoint_before_stale, status
    from .one_run_results import saved_folder

    folder = saved_folder(ws.root, name)
    if not runs.is_run(folder):
        raise SpecError(f"{name} is a run of several seeds, which can't be carried on")
    meta = runs.read(folder)
    out: dict[str, Any] = {
        "run": name,
        "status": runs.status(meta),
        "flow": meta.get("flow"),
        "scenario": meta.get("scenario"),
        "ok": False,
        "why": "",
        "after": None,
        "keeps": [],
        "again": [],
        "changed": [],
        "stopped": None,
        "unseen": "",
    }
    if not places(folder, meta):
        return {**out, "why": f"{name} kept no checkpoints."}
    state = ws.state()
    graph = state.loaded.graph if state.loaded is not None and state.checked else None
    try:
        now = status(folder, ws.root, graph=graph)
        found = checkpoint_before_stale(folder, now) if now.stale else None
    except (SpecError, OSError, KeyError, ValueError) as exc:
        return {**out, "why": str(exc)}
    order = [f"{package}.{step}" for package, step in now.order]
    stale = [s.to_json() for s in now.stale]
    out |= {
        "changed": [{"step": s["step"], "reason": s["reason"]} for s in stale if s["own"] and s["reason"] != NOT_RUN],
        "stopped": next((s["step"] for s in stale if s["reason"] == NOT_RUN), None),
        "unseen": now.unseen,
    }
    if not stale:
        return {**out, "why": f"Nothing to run again: every step is as it was when {name} ran."}
    if found is None:
        first, label = stale[0]["step"], label_in(stale[0]["step"])
        why = (
            f"{label} changed, and it is the first step"
            if order[0] == first
            else f"{name} kept no place before {label}"
        )
        return {**out, "why": f"{why}, so all of the model runs again."}
    at = next(at for made, at in checkpoints_of(folder) if made == found)
    after = f"{at['package']}.{at['step']}"
    cut = order.index(after) + 1
    return {**out, "ok": True, "after": after, "keeps": order[:cut], "again": order[cut:]}
