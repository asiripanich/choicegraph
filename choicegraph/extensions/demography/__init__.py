"""Household dynamics on choicegraph: partners, separations, leaving home.

The extension supplies the tables (entities.yaml), the models (models.yaml) and
the kinds that run them; a project owns every spec, coefficients file and the
order of its steps. See projects/toy for a starter, and
docs/extensions/demography.md for how each of dymium's household events maps.

    - use: demography.partner_match
      spec: models/partner_match.yaml
      with: {household: new, children_under: 18}
"""

from .kinds import couple, move_out, separate

KINDS = {"couple": couple, "separate": separate, "move_out": move_out}
