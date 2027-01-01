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
    alternatives: [auPkRetail, auPkTotal]
    attributes:
      auPkRetail: {jobs: dest.RETEMPN}
      auPkTotal: {jobs: dest.TOTEMP}
    utilities:
    - jobs * exp((od.SOVTOLL_TIME + do.SOVTOLL_TIME) * p.dispersion_auto)

The columns go on the zones, for later steps to read. Nothing is
chosen, so the step logs nothing. Columns at other periods go in a second spec
and step.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import polars as pl

from choicegraph.extend import CompiledModel, Kind, SpecError, never


def accessibility(step, model, compiled):
    zones = model.choosers
    if model.alternatives_from:
        raise SpecError(
            f"{model.name}: an accessibility spec names its columns as options; "
            f"leave out alternatives_from, every {zones} row is a destination"
        )
    table = step.table(zones)
    key = step.key(zones)
    data = step.snapshot.context(zones, choosers=table, table=step.table)
    names = [alt.name for alt in model.alternatives]
    # one column at a time, each to every destination
    ones = [replace(model, alternatives=(alt,), alternatives_from=zones) for alt in model.alternatives]

    def columns(origins: slice) -> np.ndarray:
        """The columns of these zones, side by side."""
        out = np.empty((origins.stop - origins.start, len(ones)))
        for i, one in enumerate(ones):
            # in blocks of origin zones that fit the step's chunk_mb: zones x zones at once is the
            # peak of a small run
            each, zones_from = CompiledModel(one, compiled.coefficients, allow_stranded=True), table[origins]
            like = each.like_origins(data, zones_from)
            if like is not None:  # once for each large zone
                zones_from = zones_from[like[0]]
            found = [_summed(bound.utilities()) for bound in step.chunks(each, data, zones_from)]
            sums = np.concatenate([np.empty(0), *found])
            out[:, i] = sums if like is None else sums[like[1]]
        return np.log1p(out)

    found = step.team.divide(f"accessibility {model.name}", table.height, columns)
    step.attach(zones, pl.DataFrame({key: table[key], **dict(zip(names, found.T))}))


def _summed(utilities: np.ndarray) -> np.ndarray:
    """Each zone's sum over the destinations. One that `availability:` rules out has utility -inf and adds nothing; a zone
    with none left has 0."""
    return utilities.sum(axis=1, where=~np.isneginf(utilities))


def writes(model, options) -> list[str]:
    """The columns the step makes, for check and the graph."""
    return [f"{model.choosers}.{a.name}" for a in model.alternatives]


KIND = Kind(run=accessibility, writes=writes, chooses=False, meets=never)
