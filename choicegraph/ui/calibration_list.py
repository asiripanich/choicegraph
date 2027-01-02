"""What the Run screen shows of the calibrations a project can run: the folders of calibrations/, and what each would do.

A calibration's plan is the one that `choicegraph check --calibration NAME` says (core.calibration.calibrate.plan): it loads
no data and writes nothing. Words are those of the project (plain_names.py).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from ..core.packages.run_order import label_in
from ..errors import SpecError
from .calibration_results import _bins_of, _few, _key_said, _shift_said

if TYPE_CHECKING:
    from .project_view import Workspace, _Loaded


def listed(loaded: "_Loaded") -> list[dict]:
    """Every calibration by name, with its description; `error` for a file that does not read, `stopped` for one that
    `calibrate --resume` can carry on, in the run of its name, and `others`: those in runs of other names, each with its run."""
    from ..core.settings import calibration

    out: list[dict] = []
    elsewhere = _elsewhere(loaded.decl.root)
    for name in calibration.names(loaded.decl.chain):
        try:
            cal = calibration.read(loaded.decl.chain, name)
            others = [(run, _stopped(loaded, name, cal.flow, run)) for run in elsewhere.get(name, ())]
            out.append(
                {
                    "name": name,
                    "description": cal.description,
                    "flow": cal.flow,
                    "error": None,
                    "stopped": _stopped(loaded, name, cal.flow, name),
                    "others": [{"run": run, **at} for run, at in others if at is not None],
                }
            )
        except (SpecError, OSError, ValueError) as exc:
            out.append({"name": name, "description": None, "flow": None, "error": str(exc), "stopped": None})
            out[-1]["others"] = []
    return out


def _elsewhere(root: Path) -> dict[str, list[str]]:
    """{a calibration: the names of the runs, other than its own, that hold what it did so far}."""
    from ..core.calibration.progress import name_in
    from ..core.saved import runs

    out: dict[str, list[str]] = {}
    for folder in sorted(p for p in runs.run_folder(root, None).parent.glob("*") if p.is_dir()):
        name = folder.name.removesuffix(runs.BEFORE)
        if (of := name_in(folder)) and of != name and name not in out.setdefault(of, []):
            out[of].append(name)
    return out


def _stopped(loaded: "_Loaded", name: str, flow: str | None, run: str) -> dict | None:
    """How far a calibration came, in a run of that name, that has more to do: its passes, the best of them, and whether it can
    be carried on."""
    from ..core.calibration import calibrate
    from ..core.saved import runs
    from ..core.settings.project_settings import ProjectDecl

    folder = runs.run_folder(loaded.decl.root, run)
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
    last, and are worked out here when it has given none that fit."""
    from ..core.calibration import calibrate, survey_targets
    from ..core.project import Project
    from ..core.reporting import failure
    from ..core.settings import calibration
    from ..core.settings.project_settings import ProjectDecl

    cal = calibration.read(loaded.decl.chain, name)
    out: dict = {
        "name": name,
        "file": ws._shown(cal.file),
        "flow": loaded.graph.flow,
        "passes": cal.passes,
        "problems": [],
    }
    if loaded.graph.problems:  # check says them, and the command would stop at them
        return {**out, "plan": None}
    try:
        cal = survey_targets.as_last(loaded.decl, cal) or survey_targets.worked_out(
            loaded.decl, cal, say=lambda _: None
        )
    except Exception as exc:  # the survey's own Python and its files may fail in any way
        why = failure.summary(exc)
        return {**out, "problems": [why if why.startswith(cal.label) else f"{cal.label}: survey: {why}"], "plan": None}
    # read afresh: the plan declares the calibration's own summaries in the project it is given
    light = Project(ProjectDecl.load(ws.root, flow=loaded.graph.flow), None, build=False)
    light.graph = loaded.graph
    at, problems = calibrate.problems(light, cal)
    if at is None:
        return {**out, "problems": problems, "plan": None}
    words = loaded.words
    ids = {place: sid for sid, place in loaded.ids.items()}
    order = [ids[place] for place in loaded.graph.plan.steps]
    models = {label_in(sid): sid for sid in order}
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
