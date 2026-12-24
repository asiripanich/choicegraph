"""Models see the run's view columns on linked tables, not only on the chooser."""

import choicegraph
from citydata import add_step, copy_city


STEP = '''

def no_cars(step):
    """Every household has given up its cars."""
    hh = step.table("households")
    step.attach("households", hh.select("hh_id").with_columns(cars=pl.lit(0)))
'''


def test_a_household_column_attached_reaches_a_tour_model(tmp_path):
    step = "  - python: steps.no_cars\n    reads: [households]\n    writes: [households.cars]\n"
    proj = add_step(copy_city(tmp_path / "proj"), step, STEP)
    cg = choicegraph.open(proj, options={"households": 300})
    cg.run_package("travel")
    shares = cg.log.where(model="tour_mode").shares()
    assert "drive_alone" not in shares["label"].to_list()  # tours read hh.cars through person.household
