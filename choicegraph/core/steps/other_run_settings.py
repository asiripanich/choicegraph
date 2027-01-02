"""One run's people under the settings of another run: `cg.model(name, under=other)`.

    base, tolls = choicegraph.load("runs/base"), choicegraph.load("runs/tolls")
    base.model("trip_mode_choice").logsums()               # what the base's trips had to choose from
    base.model("trip_mode_choice", under=tolls).logsums()  # and what the same trips would have with the tolls

The rows are the first run's: its households and all that belongs to them, with what they chose. The rest is the other's: its skims,
constants, coefficients and zones, and the formulas of its columns. So the two calls differ by the scenario alone, and not by who
travels where, which is what a benefit is worked out from (core.compare_results.benefits).
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING

from ...errors import SpecError
from ..world.links import partitioned_entities
from .call_model import ModelCall, open_call

if TYPE_CHECKING:
    from ..project import Project


def call_under(people: Project, settings: Project, name: str, sample: int | str | None, shadow: object) -> ModelCall:
    """The call of a model on the rows of `people`, a run, with the settings of `settings`, another run of the same project."""
    call = open_call(_crossed(people, settings), name, sample, shadow)
    call.crossed = True
    for table, column in (label.split(".") for label in call.counted_over_all()):
        # worked out from the households of the run that has the settings, as that run had it
        held = settings.view(table, derived={column}, columns=frozenset({column}), wide=False)
        call.project.world._hold(table, held.select(settings.declarations.entities[table].key, column))
    return call


def _crossed(people: Project, settings: Project) -> Project:
    mine = partitioned_entities(settings.declarations)
    if mine != partitioned_entities(people.declarations):
        raise SpecError("under= takes a run of the same project: the two do not have the same tables")
    links = settings.declarations.links
    out = copy.copy(settings)
    out.world = world = settings.world._copy()
    world._rows = {t: df for t, df in settings.world._rows.items() if t not in mine}
    world._rows |= {t: df for t, df in people.world._rows.items() if t in mine}
    world._links = {n: df for n, df in settings.world._links.items() if links[n].source not in mine}
    world._links |= {n: df for n, df in people.world._links.items() if links[n].source in mine}
    world._snapshot, world._derived = None, {}
    out._held = settings._held.beside(people._held, mine)
    out.run_id = people.run_id
    out.log = log = copy.copy(people.log)  # who chose, and which skims the other run read
    log._skims = {
        (people.run_id, model): read for (run, model), read in settings.log._skims.items() if run == settings.run_id
    }
    return out
