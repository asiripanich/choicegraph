"""ActivitySim's models on choicegraph.

The extension defines each ActivitySim model by name in models.yaml (who chooses,
where the choice goes, its kind), with the kinds whose shape plain choices can't
express and the prepare functions ActivitySim's preprocessors need (windows.py).
A project lists the models it runs, in order, and owns every spec, coefficients
file and constant:

    steps:                                     # packages/activitysim/package.yaml
      long_term: [school_location, workplace_location, auto_ownership]   # each with models/<step>.yaml

ActivitySim's code between its models (vehicles, school escorting, the trip matrices, ...) ships as whole
steps that need no spec, `initialize_vehicles` and the others in steps.py.
"""

from .accessibility import KIND as accessibility
from .allocation import KIND as allocation
from .cdap import KIND as cdap
from .departures import KIND as departures
from .generation import KIND as generation
from .joint import JointModel
from .leg_departures import KIND as leg_departures
from .location import KIND as location
from .mode import KIND as mode
from .od import KIND as od
from .participation import KIND as participation
from .start_end import KIND as start_end
from .steps import STEPS
from .stops import KIND as stops

__all__ = ["KINDS", "SPEC_TYPES", "STEPS"]

SPEC_TYPES = {"joint": JointModel}

KINDS = {
    "accessibility": accessibility,
    "allocation": allocation,
    "cdap": cdap,
    "departures": departures,
    "generation": generation,
    "leg_departures": leg_departures,
    "location": location,
    "mode": mode,
    "od": od,
    "participation": participation,
    "start_end": start_end,
    "stops": stops,
}
