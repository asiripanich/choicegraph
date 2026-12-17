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
    ("file", "column"),
    [
        ("activitysim/models/tour_mode_choice", "tour_purpose"),
        ("activitysim/entities", "primary_purpose"),  # the trips' value of time, which trip mode choice reads
    ],
)
def test_value_of_time_uses_the_coefficients_own_ratio(file, column):
    """The specs write coef_ivt / coef_income of each purpose as numbers: they must agree with the file."""
    models = SANDAG / "packages" / "activitysim" / "models"
    model = "trip_mode_choice" if file.endswith("entities") else "tour_mode_choice"
    rows = list(csv.DictReader((models / f"{model}.csv").open()))
    coefs = {
        (r["name"], purpose): float(r["value"])
        for r in rows
        if r["name"] in ("coef_ivt", "coef_income")
        for purpose in r["index"].split("|")
    }
    line = re.search(r"_ivt_per_cost: (.*)", (SANDAG / "packages" / f"{file}.yaml").read_text()).group(1)

    def where(condition, yes, no):
        return yes if condition else no

    for purpose in {p for _, p in coefs}:
        names = {column: purpose, "where": where}
        if "models" in file:  # a model attribute reads the chooser's columns
            names = {"chooser": type("Chooser", (), {column: purpose}), "where": where}
        ratio = eval(line, names)
        want = coefs["coef_ivt", purpose] / coefs.get(("coef_income", purpose), coefs.get(("coef_income", "*"), 0))
        assert ratio == pytest.approx(want, rel=1e-6), purpose


def test_trip_matrices_name_ABM3s_files_and_tables():
    """write_trip_matrices.yaml's layout: 15 auto files (a period and a value-of-time bin), then 5 transit and 5
    walk and bike files, with 6, 21 and 2 tables each; every class is written and has the columns it reads."""
    import yaml

    packages = SANDAG / "packages"
    classes = yaml.safe_load((packages / "activitysim" / "models" / "trip_matrices.yaml").read_text())["classes"]
    step = next(
        s
        for s in yaml.safe_load((packages / "activitysim" / "package.yaml").read_text())["steps"]
        if s.get("python") == "matrices.write_trip_matrices"
    )
    tables = step["with"]["tables"]
    assert step["with"]["periods"] == ["EA", "AM", "MD", "PM", "EV"]
    assert {len(t) for f, t in tables.items() if f.startswith("autotrips")} == {6}
    assert sorted(tables) == sorted(
        [f"autotrips_{{period}}_{b}.omx" for b in ("low", "med", "high")]
        + ["trantrips_{period}.omx", "nmottrips_{period}.omx"]
    )
    assert [len(tables[f]) for f in ("trantrips_{period}.omx", "nmottrips_{period}.omx")] == [21, 2]
    written = [c for t in tables.values() for c in t.values()]
    assert sorted(written) == sorted(classes)  # each class once

    trips = yaml.safe_load((packages / "activitysim" / "entities.yaml").read_text())["entities"]["trips"]["derived"]
    trips = {**trips, "outbound": None}  # stored by the activitysim extension, not derived
    for name, c in classes.items():
        assert "where" not in c or c["where"] in trips, name
    for shared, occupancy in (("SHARED2", 2.0), ("SHARED3", 3.33)):  # ABM3's OCC_SHARED2 and OCC_SHARED3
        assert {c["occupancy"][shared] for c in classes.values() if shared in c.get("occupancy", {})} == {occupancy}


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
        world=SimpleNamespace(update=lambda name, df: stored.update({name: df})),
    )
    scale_operating_cost(ctx)
    assert stored["vehicles"]["auto_operating_cost"].to_list() == [15.0, 45.0]


def test_trips_that_carry_school_children_cannot_be_drive_alone():
    """ABM3's own run never gives a child drive alone (its code gives the chauffeur the child's mode); here the
    child takes the chauffeur's mode, so the chauffeur's trip must not be drive alone when children ride along."""
    import yaml

    spec = yaml.safe_load((SANDAG / "packages" / "activitysim" / "models" / "trip_mode_choice.yaml").read_text())
    assert "chooser.num_escortees == 0" in spec["availability"]["DRIVEALONE"]
