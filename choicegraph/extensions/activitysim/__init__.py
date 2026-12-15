"""ActivitySim's models on choicegraph.

The extension defines each ActivitySim model by name in models.yaml (who chooses,
where the choice goes, its kind), with the kinds whose shape plain choices can't
express and the prepare functions ActivitySim's preprocessors need (windows.py).
A project lists the models it runs, in order, and owns every spec, coefficients
file and constant:

    - use: activitysim.mandatory_tour_frequency
      spec: models/mandatory_tour_frequency.yaml
      with: {counts: mtf_alts}   # an alternatives table (inputs.read_alternatives)
"""

from .accessibility import accessibility
from .allocation import allocation
from .cdap import cdap
from .departures import departures
from .generation import generation
from .leg_departures import leg_departures
from .location import location
from .od import od
from .participation import participation
from .pnr import mode
from .start_end import start_end
from .joint import JointModel
from .stops import stops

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
