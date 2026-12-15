"""Household dynamics on choicegraph: partners, separations, leaving home.

The extension supplies the tables (entities.yaml), the models (models.yaml) and
the kinds that run them; a project owns every spec, coefficients file and the
order of its steps. See projects/toy for a starter, and
docs/extensions/demography.md for how each of dymium's household events maps.

    - use: demography.partner_match
      spec: models/partner_match.yaml
      with: {household: new, children_under: 18}
"""

from .kinds import COUPLE, MOVE_OUT, SEPARATE

KINDS = {"couple": COUPLE, "separate": SEPARATE, "move_out": MOVE_OUT}
