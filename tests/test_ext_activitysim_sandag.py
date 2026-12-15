"""The activitysim extension's SANDAG ABM3 project: it lints clean without its data."""

import csv
import re
from pathlib import Path

import pytest

import choicegraph
from choicegraph.core.graph import describe

SANDAG = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "sandag"


@pytest.mark.slow  # lints every SANDAG model, about 3 s
def test_project_lints_clean():
    d = describe(SANDAG)
    assert not d.problems, d.problems


@pytest.mark.parametrize(
    ("model", "column"), [("tour_mode_choice", "tour_purpose"), ("trip_mode_choice", "primary_purpose")]
)
def test_value_of_time_uses_the_coefficients_own_ratio(model, column):
    """The specs write coef_ivt / coef_income of each purpose as numbers: they must agree with the file."""
    models = SANDAG / "packages" / "activitysim" / "models"
    rows = list(csv.DictReader((models / f"{model}.csv").open()))
    coefs = {
        (r["name"], purpose): float(r["value"])
        for r in rows
        if r["name"] in ("coef_ivt", "coef_income")
        for purpose in r["index"].split("|")
    }
    line = re.search(r"_ivt_per_cost: (.*)", (models / f"{model}.yaml").read_text()).group(1)

    def where(condition, yes, no):
        return yes if condition else no

    for purpose in {p for _, p in coefs}:
        chooser = type("Chooser", (), {column: purpose})
        ratio = eval(line, {"chooser": chooser, "where": where})
        want = coefs["coef_ivt", purpose] / coefs.get(("coef_income", purpose), coefs.get(("coef_income", "*"), 0))
        assert ratio == pytest.approx(want, rel=1e-6), purpose


def test_scale_operating_cost_gives_the_mean_asked_for():
    from types import SimpleNamespace

    import polars as pl

    from choicegraph.extensions.activitysim.vehicles import scale_operating_cost

    stored = {}
    ctx = SimpleNamespace(
        step=SimpleNamespace(options={"with": {"mean": 30.0}}),
        package=SimpleNamespace(name="activitysim"),
        project=SimpleNamespace(declarations=SimpleNamespace(entities={"vehicles": SimpleNamespace(key="vehicle_id")})),
        table=lambda name: pl.DataFrame({"vehicle_id": [1, 2], "auto_operating_cost": [10.0, 30.0]}),
        world=SimpleNamespace(update=lambda name, df, year: stored.update({name: df})),
        year=2022,
    )
    scale_operating_cost(ctx)
    assert stored["vehicles"]["auto_operating_cost"].to_list() == [15.0, 45.0]
