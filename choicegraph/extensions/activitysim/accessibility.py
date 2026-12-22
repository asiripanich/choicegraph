"""The accessibility kind: zone columns summed over every destination zone.

ActivitySim's compute_accessibility writes, for each zone, log(1 + sum over
destinations of an expression) for each of its columns. Here the project's spec
says the same in the usual grammar: each option is one zone column and its
utility is the expression for one origin and destination, read with every zone
as the destination (od.X out at `period`, do.X back at `back_period`, dest.X the
destination's columns, p.X the constants in the coefficients file):

    model: accessibility_peak
    unit: zones
    od: {orig: chooser.zone_id, period: AM, back_period: PM}
    coefficients: accessibility.csv
    alternatives: [auPkRetail]
    utilities:
      auPkRetail:
        - dest.RETEMPN * exp((od.SOVTOLL_TIME + do.SOVTOLL_TIME) * p.dispersion_auto)

The columns go on the zones, for later steps to read. Nothing is
chosen, so the step logs nothing. Columns at other periods go in a second spec
and step.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import polars as pl

from ...core.extensions import Kind, never
from ...engine import CompiledModel
from ...spec import SpecError
from . import settings


def accessibility(step, model, compiled):
    zones = model.choosers
    if model.alternatives_from:
        raise SpecError(
            f"{model.name}: an accessibility spec names its columns as options; "
            f"leave out alternatives_from, every {zones} row is a destination"
        )
    table = step.table(zones)
    key = step.project.declarations.entities[zones].key
    data = step.snapshot.context(zones, choosers=table, table=step.table)
    out = {key: table[key]}
    for alt in model.alternatives:
        one = replace(model, alternatives=(alt,), alternatives_from=zones)
        # in blocks of origin zones that fit the step's chunk_mb: zones x zones at once is the
        # peak of a small run
        each = CompiledModel(one, compiled.coefficients)
        out[alt.name] = np.concatenate([np.log1p(b.utilities().sum(axis=1)) for b in step.chunks(each, data, table)])
    step.attach(zones, pl.DataFrame(out))
    return None


def writes(model, options) -> dict[str, list[str]]:
    """The columns the step makes, for lint and the graph."""
    return {model.choosers: [a.name for a in model.alternatives]}


def check(model, options) -> None:
    """The kind has no settings."""
    settings.takes(options, (), "")


KIND = Kind(run=accessibility, writes=writes, chooses=False, meets=never, check=check)
