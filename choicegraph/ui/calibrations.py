"""What the Run screen shows of the calibrations a project can run: the folders of calibrations/, and what each would do.

A calibration's plan is the one that `choicegraph lint --calibration NAME` says (core.calibration.calibrate.plan): it loads
no data and writes nothing. Words are those of the project (words.py).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from ..errors import DataError, SpecError
from .calibration import _bins_of, _few, _key_said, _shift_said

if TYPE_CHECKING:
    from .workspace import Workspace, _Loaded


def listed(loaded: "_Loaded") -> list[dict]:
    """Every calibration by name, with its description; `error` for a file that does not read, and `stopped` for one that
    `calibrate --resume` can carry on, in the run of its name."""
    from ..core.settings import calibration

    out = []
    for name in calibration.names(loaded.decl.chain):
        try:
            cal = calibration.read(loaded.decl.chain, name)
            stopped = _stopped(loaded, name, cal.flow)
            out.append(
                {"name": name, "description": cal.description, "flow": cal.flow, "error": None, "stopped": stopped}
            )
        except (SpecError, OSError, ValueError) as exc:
            out.append({"name": name, "description": None, "flow": None, "error": str(exc), "stopped": None})
    return out


def _stopped(loaded: "_Loaded", name: str, flow: str | None) -> dict | None:
    """How far a calibration came that has more to do: its passes, the best of them, and whether it can be carried on."""
    from ..core.calibration import calibrate
    from ..core.saved import runs
    from ..core.settings.project_decl import ProjectDecl

    folder = runs.run_folder(loaded.decl.root, name)
    try:
        if runs.going(runs.said(folder / "run.json")):
            return None
    except (OSError, ValueError):  # no run there: only what a stopped one set aside
        pass
    try:
        # read afresh: the plan declares the calibration's own summaries in the project it is given
        at = calibrate.stopped(ProjectDecl.load(loaded.decl.root, flow=flow), name, folder)
    except SpecError as exc:
        return {"passes": None, "refused": str(exc)}
    if at is None:
        return None
    return {
        "passes": at.passes,
        "limit": at.limit,
        "when": at.when,
        "used_up": at.reason is not None,  # it made all the passes it may, and more may bring it nearer
        "best": {"number": at.best.number, "met": at.best.inside, "rows": at.best.rows},
        "refused": at.refused,
        "changed": at.changed,
    }


def plan(ws: "Workspace", loaded: "_Loaded", name: str) -> dict:
    """What calibration `name` would do, on the project read with the flow it runs: the target rows it aims at, the numbers it
    may move, and the steps that a pass runs again. `problems`: why it cannot run. Targets from a survey are the ones it gave
    last, and are worked out here when it has given none."""
    from ..core.calibration import calibrate, observed
    from ..core.project import Project
    from ..core.settings import calibration
    from ..core.settings.project_decl import ProjectDecl

    asked = calibration.read(loaded.decl.chain, name)
    cal = observed.as_last(loaded.decl, asked)
    out: dict = {
        "name": name,
        "file": ws._shown(cal.file),
        "flow": loaded.graph.flow,
        "passes": cal.passes,
        "problems": [],
    }
    if loaded.graph.problems:  # lint says them, and the command would stop at them
        return {**out, "plan": None}
    if any(
        g.surveyed and not Path(last.file or "").is_file() for g, last in zip(asked.targets, cal.targets, strict=True)
    ):
        try:
            cal = observed.worked_out(loaded.decl, asked, say=lambda _: None)
        except (SpecError, DataError) as exc:
            return {**out, "problems": [str(exc)], "plan": None}
    # read afresh: the plan declares the calibration's own summaries in the project it is given
    light = Project(ProjectDecl.load(ws.root, flow=loaded.graph.flow), None, build=False)
    light.graph = loaded.graph
    at, problems = calibrate.problems(light, cal)
    if at is None:
        return {**out, "problems": problems, "plan": None}
    words = loaded.words
    ids = {place: sid for sid, place in loaded.ids.items()}
    order = [ids[place] for place in loaded.graph.plan.steps]
    models = {sid.partition(".")[2]: sid for sid in order}
    targets = []
    aims: list[calibrate.Matched | calibrate.Reported] = [*at.matched, *at.reported]
    for m in aims:
        said = calibrate.counts(m)
        targets.append(
            {
                "name": m.name,
                "calibrated": isinstance(m, calibrate.Matched),
                "share": said["value"] == "share",
                "value": said["value"],
                "source": said["source"],
                "of": _bins_of(said, words),
                "models": [models[d.name] for d in at.drivers.get(m.name, [])],
                "rows": [
                    {
                        "said": _key_said(key, said, words, loaded),
                        "target": r["target"],
                        "tolerance": r["tolerance"],
                        "sample": own,
                        "whole": r.get("n"),
                        "error": r.get("error"),
                        "few": _few(r.get("error"), said["warn"]),
                        "used": r.get("use") is not False,
                    }
                    for key, r, own in zip(said["keys"], m.rows.to_dicts(), calibrate.own_count(m), strict=True)
                ],
            }
        )
    return {
        **out,
        "plan": {
            "targets": targets,
            "shifts": [
                {
                    "said": _shift_said(s.name, words),
                    "steps": sorted({models[c.model] for c in s.cells}, key=order.index),
                    "cells": len(s.cells),
                    "lowest": s.lo,
                    "highest": s.hi,
                }
                for s in at.shifts
            ],
            "again": order[at.start : at.stop],
            "steps": len(order),
            "method": cal.method.shown,
            "warnings": at.warnings,
            "notes": at.notes,
        },
    }
