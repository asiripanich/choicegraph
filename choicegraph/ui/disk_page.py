"""The Disk space page of the Project tab: what the runs take, and what of it can go (core.prune, as `choicegraph prune`).

    shown(ws)          what there is: the space, what can be ticked, the runs
    would(ws, body)    what the ticked ones would free: {picks: [[kind, name], ...], dry: true}
    free(ws, body)     delete them: {picks: [[kind, name], ...]}

Nothing goes unless it is ticked and the button pressed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..core import prune
from ..core.saved import runs
from ..errors import SpecError

if TYPE_CHECKING:
    from .project_view import Workspace

_TAKES = {
    prune.RUN: "Whole runs",
    prune.FAILED: "Failed or stopped runs",
    prune.CHECKPOINTS: "Checkpoints",
    prune.DETAIL: "Tables and choices",
}


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."


def shown(ws: "Workspace") -> dict:
    survey = prune.Survey(ws.root)
    rows = []
    for row in runs.list_runs(ws.root):
        name, meta = row["name"], row["meta"]
        rows.append(
            {
                "name": name,
                "status": meta.get("status") or "?",
                "started": (meta.get("started") or "")[:16].replace("T", " "),
                "size": runs.size_of(prune.used(survey.folder / name)),
                "busy": survey.busy.get(name, ""),
                "starts": list(survey.scenarios_of(survey.runs[name])) if name in survey.runs else [],
                "pick": None if name in survey.unreadable else [prune.RUN, name],
            }
        )
    offers = [
        {
            "pick": list(offer.pick),
            "what": _sentence(offer.what)[:-1],
            "lost": _sentence(offer.lost),
            "size": runs.size_of(offer.freed),
        }
        for offer in prune.offers(survey)
    ]
    return {
        "total": runs.size_of(prune.used(survey.folder)),
        "folder": str(survey.folder),
        "offers": offers,
        "runs": rows,
    }


def _picks(body: dict) -> list[prune.Pick]:
    out = []
    for given in body.get("picks") or []:
        kind, name = (list(given) + [None, None])[:2]
        if kind not in (*prune.KINDS, prune.RUN) or not (name is None or isinstance(name, str)):
            raise SpecError(f"disk space: no such thing to delete: {given}")
        out.append((kind, name))
    return out


def would(ws: "Workspace", body: dict) -> dict:
    items = prune.Survey(ws.root).items(_picks(body))
    size = runs.size_of(prune.freed(prune.paths_of(items)))
    return {
        "size": f"about {size}" if prune.about(items) else size,
        "takes": [  # by kind, each with what is lost with it
            {
                "what": _TAKES[kind],
                "runs": [item.run.name for item in items if item.kind == kind],
                "lost": _sentence(prune.LOST[kind]),
            }
            for kind in dict.fromkeys(item.kind for item in items)
        ],
        "scenarios": sorted({name for item in items for name in item.scenarios}),
    }


def free(ws: "Workspace", body: dict) -> dict:
    done = prune.prune(ws.root, _picks(body))
    return {"freed": runs.size_of(done.freed), "notes": list(done.notes), **shown(ws)}
