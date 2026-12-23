"""Models see the run's view columns on linked tables, not only on the chooser."""

import choicegraph
from citydata import copy_city


STEP = '''

def no_cars(step):
    """Every household has given up its cars."""
    hh = step.table("households")
    step.attach("households", hh.select("hh_id").with_columns(cars=pl.lit(0)))
'''


def test_a_household_column_attached_reaches_a_tour_model(tmp_path):
    proj = tmp_path / "proj"
    copy_city(proj)
    pkg = proj / "packages" / "travel"
    (pkg / "steps.py").write_text((pkg / "steps.py").read_text() + STEP)
    y = (pkg / "package.yaml").read_text()
    (pkg / "package.yaml").write_text(
        y.replace(
            "  - model: models/tour_mode.yaml",
            "  - python: steps.no_cars\n    reads: [households]\n    writes: [households.cars]\n"
            "  - model: models/tour_mode.yaml",
        )
    )
    cg = choicegraph.open(proj, options={"households": 300})
    cg.run_package("travel")
    shares = cg.log.where(model="tour_mode").shares()
    assert "drive_alone" not in shares["label"].to_list()  # tours read hh.cars through person.household
