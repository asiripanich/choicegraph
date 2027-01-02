"""ActivitySim's models on choicegraph.

The extension defines each ActivitySim model by name in models.yaml (who chooses,
where the choice goes, its kind), with the kinds whose shape plain choices can't
express and the prepare functions ActivitySim's preprocessors need (time_window_overlaps.py).
A project lists the models it runs, in order, and owns every spec, coefficients
file and constant:

    steps:                                     # packages/activitysim/package.yaml
      long_term: [school_location, workplace_location, auto_ownership]   # each with models/<step>.yaml

ActivitySim's code between its models (vehicles, school escorting, the trip matrices, ...) ships as whole
steps that need no spec, `initialize_vehicles` and the others in steps.py.
"""

from .accessibility import KIND as accessibility
from .cdap import KIND as cdap
from .joint_choice import JointModel
from .joint_tour_participation import KIND as participation
from .leg_departures import KIND as leg_departures
from .mode_choice import KIND as mode
from .school_and_work_location import KIND as location
from .steps import STEPS
from .stop_destination import KIND as stops
from .tour_and_stop_generation import KIND as generation
from .tour_origin_destination import KIND as od
from .tour_start_end import KIND as start_end
from .trip_departures import KIND as departures
from .vehicle_allocation import KIND as allocation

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
