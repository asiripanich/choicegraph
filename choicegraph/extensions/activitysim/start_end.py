"""The start_end kind: each tour's start and end, from a choice whose alternatives are
named `<start>_<end>` (ActivitySim's tour_scheduling_probabilistic, from SANDAG's
cross-border model).

ActivitySim draws them from a table of observed shares, one row per purpose and one
column per start and end; the project's spec is that table, as a probabilities: spec
(any spec with alternatives named that way works). The kind sets the tours' start, end
and duration (end minus start) and logs the choice by its name.
"""

from __future__ import annotations

import re

import numpy as np
import polars as pl

from choicegraph.core.extensions import Kind, never
from choicegraph.spec import SpecError

from . import settings

_NAME = re.compile(r"^(\d+)_(\d+)$")


def start_end(step, model, compiled):
    where = f"{model.name} (kind activitysim.start_end)"
    if step.mode != "micro":
        raise SpecError(f"{where}: each tour gets one start and end, so it runs in micro mode only")
    names = [str(a) for a in model.alternative_names]
    bad = [a for a in names if not _NAME.match(a)]
    if bad:
        raise SpecError(f"{where}: the alternatives must be named <start>_<end>, e.g. 5_17, not {bad[:3]}")
    prepared = step.prepare(model)
    if not prepared.rows.height:
        return None
    result = prepared.run(compiled)
    if not len(result.keys):
        return result
    labels = [str(a) for a in result.labels or names]
    ends = np.array([[int(x) for x in _NAME.match(a).groups()] for a in labels])
    start, end = ends[result.options, 0], ends[result.options, 1]
    if (end < start).any():
        raise SpecError(f"{where}: a tour drew an end before its start, e.g. {labels[result.options[end < start][0]]}")
    key = step.project.declarations.entities["tours"].key
    step.project.world.update(
        "tours", pl.DataFrame({key: result.keys, "start": start, "end": end, "duration": end - start})
    )
    return result


def writes(model, options) -> dict[str, list[str]]:
    """The tours' hours, for lint and the graph."""
    return {"tours": ["start", "end", "duration"]}


def check(model, options) -> None:
    """The kind has no settings."""
    settings.takes(options, (), "")


KIND = Kind(run=start_end, writes=writes, plain=True, meets=never, check=check)
