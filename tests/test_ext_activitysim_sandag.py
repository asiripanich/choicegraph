"""The activitysim extension's SANDAG ABM3 project."""

import csv
import re
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.tables import table_formulas as cexpr

SANDAG = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "sandag"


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
    step = yaml.safe_load((packages / "activitysim" / "models" / "write_trip_matrices.yaml").read_text())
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


@pytest.mark.parametrize("cost", [pl.Float32, pl.Float64])
def test_scale_operating_cost_gives_the_mean_asked_for(cost):
    from types import SimpleNamespace

    from choicegraph.core.steps.block_processes import Team
    from choicegraph.extensions.activitysim.vehicles import scale_operating_cost

    stored = {}
    ctx = SimpleNamespace(
        options={"mean": 30.0},
        package=SimpleNamespace(name="activitysim"),
        key={"vehicles": "vehicle_id"}.get,
        table=lambda name: pl.DataFrame({"vehicle_id": [1, 2], "auto_operating_cost": pl.Series([10, 30], dtype=cost)}),
        world=SimpleNamespace(update=lambda name, df: stored.update({name: df})),
        team=Team(),
    )
    scale_operating_cost(ctx)
    got = stored["vehicles"]["auto_operating_cost"]
    assert got.to_list() == [15.0, 45.0] and got.dtype == cost


def test_trips_that_carry_school_children_cannot_be_drive_alone():
    """ABM3's own run never gives a child drive alone (its code gives the chauffeur the child's mode); here the
    child takes the chauffeur's mode, so the chauffeur's trip must not be drive alone when children ride along."""
    import yaml

    spec = yaml.safe_load((SANDAG / "packages" / "activitysim" / "models" / "trip_mode_choice.yaml").read_text())
    assert "chooser.num_escortees == 0" in spec["availability"]["DRIVEALONE"]


@pytest.mark.parametrize("starter", ["sandag", "mtc"])
def test_trip_destination_and_its_mode_logsums_read_the_same_period(starter):
    """A trip has no `depart` when it chooses where to go. A period made from it is empty then, and where() takes an
    empty value for the last one, the evening: the logsums must read the period that trip_destination itself makes."""
    import yaml

    models = SANDAG.parent / starter / "packages" / "activitysim" / "models"
    destination = yaml.safe_load((models / "trip_destination.yaml").read_text(encoding="utf-8"))
    period = destination["od"]["period"]
    assert period.removeprefix("chooser.") in destination["prepare"]["derived"]
    for name, spec in destination["logsums"].items():
        od = yaml.safe_load((models / spec).read_text(encoding="utf-8"))["od"]
        assert (od["period"], od["back_period"]) == (period, period), name


def test_people_who_work_outside_the_region_do_not_work_downtown():
    """Their workplace is a station at the region's edge, which has the area type 0, below downtown's 1."""
    package = SANDAG / "packages" / "activitysim"
    downtown = re.search(r"workplace_in_cbd: (.*)", (package / "entities.yaml").read_text(encoding="utf-8")).group(1)
    spec = (package / "models" / "atwork_subtour_frequency.yaml").read_text(encoding="utf-8")
    urban = re.search(r"p.urban_workplace\[alt\] \* \((.*)\)", spec).group(1)
    for area_type, want in ((0, (False, False)), (1, (True, True)), (2, (False, True)), (4, (False, False))):
        zone = type("Zone", (), {"pseudomsa": area_type})
        names = {"workplace_zone_id": zone, "where": lambda condition, yes, no: yes if condition else no}
        chooser = type("Chooser", (), {"work_zone_area_type": area_type})
        assert (eval(downtown, names), eval(urban, {"chooser": chooser})) == want, area_type


def test_the_hours_of_the_half_hours_are_those_of_the_skims_periods():
    """`clock` says at what hour a half hour begins, for the Explain screen; `depart_period` says whose skims it reads."""
    trips = ProjectDecl.load(SANDAG).declarations().entities["trips"].derived
    half_hours = pl.DataFrame({"depart": range(1, 49)})
    said = {name: cexpr.to_polars(cexpr.parse(trips[name])).alias(name) for name in ("clock", "depart_period")}
    first = half_hours.select(**said).group_by("depart_period", maintain_order=True).agg(pl.col("clock").first())
    assert dict(first.iter_rows()) == {"EA": 3, "AM": 6, "MD": 9, "PM": 15.5, "EV": 19}


def test_the_starter_has_the_summaries_of_mtc_and_the_modes_that_they_count():
    ours, theirs = (ProjectDecl.load(root).declarations() for root in (SANDAG, SANDAG.parent / "mtc"))
    names = {name for p in theirs.packages.values() for name in p.summaries}
    assert names - {name for p in ours.packages.values() for name in p.summaries} == {
        "taz_population_density_quintiles"
    }
    trips = ours.entities["trips"].derived
    modes = ["DRIVEALONE", "SHARED3", "WALK", "EBIKE", "TNC_SHARED", "SCH_BUS", "WALK_LOC", "TNC_PRM"]
    how = cexpr.to_polars(cexpr.parse(trips["major_trip_mode"])).alias("how")
    said = pl.DataFrame({"trip_mode": modes}).select(how)["how"].to_list()
    assert said == ["SOV", "HOV", *["Non-Motorized"] * 2, "Ride Hail", "School Bus", *["Transit"] * 2]
