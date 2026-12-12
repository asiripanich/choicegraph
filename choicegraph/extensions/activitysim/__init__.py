"""ActivitySim's models on choicegraph.

The extension supplies model kinds, the steps whose shape plain choices can't
express. A project lists the models it runs, in order, names the kind for each,
and owns every spec, coefficients file and constant; nothing here has defaults
a project can't see in its own files.

    - model: models/mandatory_tour_frequency.yaml
      kind: activitysim.generation
      with: {makes: tours, link: person, counts: mandatory_tour_frequency_alternatives.csv, ...}
"""
from .accessibility import accessibility
from .cdap import cdap
from .generation import generation

KINDS = {"accessibility": accessibility, "cdap": cdap, "generation": generation}
