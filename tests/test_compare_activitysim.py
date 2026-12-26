"""choicegraph compare activitysim: a project's models held against the tables of a finished ActivitySim run.

The quick tests hold a project of two models against a run written here, with the numbers ActivitySim's own code draws.
The slow ones hold the import of prototype_mtc's configs against ActivitySim 1.6.0's run on the test slice, as checked
in (tests/data/mtc/README.md)."""

import re
import shutil

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.errors import DataError
from choicegraph.extensions.activitysim.compare.columns import _made
from choicegraph.extensions.activitysim.compare.comparison import compare
from choicegraph.extensions.activitysim.compare.draws import Draws, normals, uniforms
from choicegraph.extensions.activitysim.compare.known import COLUMNS
from choicegraph.extensions.activitysim.compare.run import AsimRun
from compared_project import CARS, COEFFICIENTS, PARKING, N, drawn, make, save, write_run
from mtcdata import ASIM_RUN, asim_configs, copy_slice
from projects import rewrite, write_project


def test_the_draws_are_the_numbers_activitysim_gives():
    """As activitysim.core.random.Random gave them for persons 7 and 8 with base seed 5."""
    at = (5, "persons", "mandatory_tour_frequency", np.array([7, 8]))
    draws = Draws(5, "mandatory_tour_frequency", lambda stream: "persons")
    first = draws.step("model").uniform([7, 8], 2)
    np.testing.assert_allclose(first, [[0.70012708, 0.33643422], [0.93641208, 0.78340092]], atol=1e-8)
    np.testing.assert_allclose(draws.step("another").uniform([7]), [[0.55155058]], atol=1e-8)
    np.testing.assert_array_equal(draws.step("model").uniform([8, 7], 2), first[::-1])  # asked again: the same
    np.testing.assert_allclose(normals(*at, 3)[0], -0.52557126, atol=1e-8)


def test_a_project_that_chooses_the_same_ends_with_0(tmp_path, capsys):
    project, run = make(tmp_path / "p"), write_run(tmp_path / "run")
    assert main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out")]) == 0
    said = capsys.readouterr().out
    assert said.startswith(
        f"All 2 models choose what ActivitySim chose, for {N} households.\n"
        "All 10 columns that both sides have hold the same values.\n"
    )
    assert "All differences" not in said
    assert pl.read_csv(tmp_path / "out/differences.csv").height == 0
    found = compare(run, project)
    assert [(m.step, m.choices, m.differ.height) for m in found.models] == [
        ("auto_ownership_simulate", N, 0),
        ("free_parking", 2 * N, 0),
    ]


def test_each_difference_is_a_line_with_both_choices_and_the_draw(tmp_path, capsys):
    project = make(tmp_path / "p", COEFFICIENTS.replace("0.3,0.5", "0.3,0.7"))
    run, out = write_run(tmp_path / "run"), tmp_path / "out"
    assert main(["compare", "activitysim", str(run), str(project), "-o", str(out)]) == 1
    said = capsys.readouterr().out
    assert said.startswith(f"1 of 2 models choose what ActivitySim chose, for {N} households.")
    rows = pl.read_csv(out / "differences.csv")
    assert set(rows["model"]) == {"auto_ownership_simulate"} and rows.height > 2
    assert f"Differ: auto_ownership_simulate ({rows.height} of {N})" in said
    r = rows.row(0, named=True)
    assert f"first: household {r['id']}, {r['activitysim']} in ActivitySim" in said
    assert r["household"] == r["id"] and 0 < r["distance"] < 0.2 and not r["rounding"]
    assert r["draw"] == uniforms(0, "households", "auto_ownership_simulate", np.array([r["id"]]), 1)[0, 0]


def test_a_models_own_report_has_the_utilities_of_its_first_differing_choices(tmp_path, capsys):
    project = make(tmp_path / "p", COEFFICIENTS.replace("0.3,0.5", "0.3,0.7"))
    run, out = write_run(tmp_path / "run"), tmp_path / "out"
    assert main(["compare", "activitysim", str(run), str(project), "--model", "auto_ownership", "-o", str(out)]) == 1
    said = capsys.readouterr().out
    assert said.startswith("auto_ownership_simulate does not choose what ActivitySim chose")
    assert "free_parking" not in said
    assert re.search(r"\n  b_size\[alt\] \* chooser.size  +0.7  +4   2.8000\n", said)
    assert main(["compare", "activitysim", str(run), str(project), "--model", "free_parking", "-o", str(out)]) == 0
    assert main(["compare", "activitysim", str(run), str(project), "--model", "free_prking", "-o", str(out)]) == 2
    assert "did you mean 'free_parking'" in capsys.readouterr().err


def test_a_chooser_with_nothing_open_to_it_makes_no_choice_on_either_side(tmp_path, capsys):
    """As a trip with no parking zone in reach: ActivitySim's -1 is no choice too, and any other is a difference."""
    project = make(tmp_path / "p")
    rule = "chooser.size < 4"
    never = f"allow_zero_probs: true\navailability: {{0: {rule}, 1: {rule}, 2: {rule}}}\n"
    (project / "packages/travel/models/auto_ownership.yaml").write_text(CARS + never)
    step = "auto_ownership_simulate"
    write_run(tmp_path / "run")
    cars = pl.read_parquet(tmp_path / f"run/pipeline.parquetpipeline/households/{step}.parquet")
    for none, ends in ((-1, 0), (1, 1)):
        table = cars.with_columns(cars=pl.when(pl.col("size") == 4).then(none).otherwise("cars"))
        run = write_run(tmp_path / f"run_{ends}", steps={step: {"households": table}})
        assert (
            main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out"), "--model", step])
            == ends
        )
        said = capsys.readouterr().out
        assert ("chooses what ActivitySim chose" in said) == (not ends), said
        assert ("had this choice" in said) == bool(ends), said


def test_a_wrong_column_is_named_and_the_models_after_it_read_activitysims(tmp_path):
    project = make(tmp_path / "p")
    entities = project / "packages/travel/entities.yaml"
    entities.write_text(entities.read_text().replace("urban: home_zone_id.area < 3", "urban: home_zone_id.area < 2"))
    found = compare(write_run(tmp_path / "run"), project)
    assert [(c.table, c.column, c.differ.height) for c in found.columns] == [("households", "urban", N // 4)]
    assert not found.failed and not [m.step for m in found.models if m.differs]


def _work_from_home(tmp_path):
    """A run in which half of the persons work from home, and have no workplace from then on, and its project, whose model
    leaves them their workplace."""
    project, people = make(tmp_path / "p"), np.arange(1, 2 * N + 1)
    home = drawn(np.zeros((2 * N, 2)), uniforms(0, "persons", "work_from_home", people, 1)[:, 0]) == 0
    package = project / "packages/travel"
    (package / "models/work_from_home.yaml").write_text(
        "model: work_from_home\nunit: persons\nalternatives: [home, not]\nutilities: [0 * chooser.age]\n"
    )
    steps = (package / "package.yaml").read_text()
    parking = "  - {model: models/free_parking.yaml"
    mine = "  - {model: models/work_from_home.yaml, as: {work_from_home: home}}\n"
    (package / "package.yaml").write_text(steps.replace(parking, mine + parking))
    run = write_run(tmp_path / "run")
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    zones = pl.when(pl.Series(home)).then(-1).otherwise("workplace_zone_id").alias("workplace_zone_id")
    before = persons.drop("pass").with_columns(zones, work_from_home=home)
    after = {"work_from_home": {"persons": before}, "free_parking": {"persons": before.with_columns(persons["pass"])}}
    return write_run(tmp_path / "run", steps=after), project, home


def test_the_workplace_that_activitysim_empties_stays(tmp_path):
    """ActivitySim takes the workplace from those who work from home, and the columns that it worked out from it stay.
    The project's step leaves them the workplace, so its columns are the same."""
    run, project, home = _work_from_home(tmp_path)
    found = compare(run, project)
    assert [(m.step, m.choices, m.differs) for m in found.models] == [
        ("auto_ownership_simulate", N, False),
        ("work_from_home", 2 * N, False),
        ("free_parking", 2 * N, False),
    ]
    assert not found.differs
    [(why, columns)] = found.left_out.items()
    assert columns == [f"persons.workplace_zone_id of {home.sum()} persons"]
    assert "ActivitySim's work_from_home empties it" in why and "its value from before was compared" in why


def test_rows_that_a_step_adds_without_a_columns_values_are_not_compared_in_it():
    """ActivitySim adds the at-work subtours with no selected_vehicle: their mode choice works it out."""
    before = pl.DataFrame({"tour_id": [1, 2], "vehicle": ["car", None]})
    added = pl.DataFrame({"tour_id": [1, 2, 3], "vehicle": ["car", None, None]})
    assert not _made(added, before, "vehicle").height
    filled = added.with_columns(vehicle=pl.Series(["car", None, "van"]))
    assert _made(filled, added, "vehicle").rows() == [(3, "van")]
    cleared = added.with_columns(vehicle=pl.Series([None, None, "van"], dtype=pl.String))
    assert _made(cleared, before, "vehicle").sort("tour_id").rows() == [(1, None), (3, "van")]


def test_numbers_of_another_base_seed_are_recognised(tmp_path, capsys):
    project, run = make(tmp_path / "p"), write_run(tmp_path / "run")
    main(["compare", "activitysim", str(run), str(project), "--base-seed", "3", "-o", str(tmp_path / "out")])
    assert "look for rng_base_seed in the settings.yaml of its run and give it with --base-seed" in (
        capsys.readouterr().out
    )


@pytest.mark.parametrize(
    "log, why",
    [
        ("SETTING multiprocess: True\n", "Run it with multiprocess: False"),
        ("SETTING use_explicit_error_terms: True\n", "use_explicit_error_terms: False"),
        ("#run_model running step free_parking\n#run_model running step cdap_simulate\n", "none after cdap_simulate"),
    ],
)
def test_a_run_that_cannot_be_compared_is_refused_with_the_setting_to_change(tmp_path, log, why):
    with pytest.raises(DataError, match=why):
        AsimRun(write_run(tmp_path, log=log))


def test_a_folder_that_is_no_run_is_refused_with_the_settings_that_keep_the_tables(tmp_path, capsys):
    assert main(["compare", "activitysim", str(tmp_path), str(make(tmp_path / "p"))]) == 2
    said = capsys.readouterr().err
    assert "checkpoints: True, checkpoint_format: parquet, multiprocess: False" in said


def test_a_run_of_other_households_is_refused(tmp_path):
    run = write_run(tmp_path / "run")
    for file in (run / "pipeline.parquetpipeline/households").glob("*.parquet"):
        rewrite(file, lambda df: df.with_columns(pl.col("household_id") + 1000))
    with pytest.raises(DataError, match="the input has no household_id"):
        compare(run, make(tmp_path / "p"))


def test_what_one_side_lacks_and_shadow_prices_are_said(tmp_path):
    run = write_run(tmp_path / "run")
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    persons = persons.with_columns(telecommute=0)
    steps = {
        "compute_disaggregate_accessibility": {"proto_persons": persons},
        "telecommute_frequency": {"persons": persons},
        "workplace_location": {"persons": persons},
    }
    run = write_run(tmp_path / "run", steps=steps)
    with (run / "activitysim.log").open("a", encoding="utf-8") as log:
        log.write("\nshadow_pricing - check_fit\n")
    project = make(tmp_path / "p")
    package = project / "packages/travel/package.yaml"
    for name in ("parking_two", "workplace_location"):
        package.write_text(package.read_text() + f"  - {{model: models/{name}.yaml, as: {{pass: free}}}}\n")
        (package.parent / f"models/{name}.yaml").write_text(PARKING.replace("free_parking", name))
    found = compare(run, project)
    assert found.left_out == {
        "the ActivitySim run used shadow prices; run it with use_shadow_pricing: False to compare them": [
            "workplace_location"
        ],
    }
    assert found.lost == {
        "the project has no step for it": ["compute_disaggregate_accessibility", "telecommute_frequency"],
        "the ActivitySim run has no step of this name, and it changes what ActivitySim's models left: persons.pass": [
            "parking_two"
        ],
    }
    assert found.unexplained


DAYS = f"""
import polars as pl

def build(world, **_):
    ids = list(range(1, {N} + 1))
    world.add("zones", pl.DataFrame({{"zone_id": [1]}}))
    world.add("households", pl.DataFrame({{"household_id": ids}}))
    world.add("persons", pl.DataFrame({{"person_id": ids, "num_escort_tours": [1 + 7 * (i % 2) for i in ids]}}))
    world.link("persons.household", ids, ids)
    world.add("hours", pl.DataFrame({{"hour": list(range(12, 20)), "start": list(range(12, 20))}}))
"""
DAY_ENTITIES = """
entities:
  zones: {key: zone_id}
  households: {key: household_id}
  persons:
    key: person_id
    attrs: [num_escort_tours]
    links: {household: {to: households}}
    derived: {busy: "sum(tours, end - start)"}
  tours:
    key: tour_id
    attrs: [start, end]
    links: {person: {to: persons, back: tours}}
    derived: {num_escort_tours: person.num_escort_tours}
  hours: {key: hour, attrs: [start]}
"""
DAY_MODELS = {
    "non_mandatory_tour_frequency.yaml": """
model: non_mandatory_tour_frequency
unit: persons
alternatives: [0, 1]
utilities: ["p.b_busy[alt] * chooser.busy"]
coefficients: busy.csv
""",
    "non_mandatory_tour_scheduling.yaml": """
model: non_mandatory_tour_scheduling
unit: tours
alternatives: [hour]
alternatives_from: hours
utilities: [p.b_escort * chooser.num_escort_tours * alt.start]
coefficients: day.csv
""",
    "busy.csv": "name,0,1\nb_busy,0,-0.3\n",
    "day.csv": "name,value\nb_escort,0.01\n",
}
DAY_STEPS = """
  - {model: models/non_mandatory_tour_frequency.yaml, as: tour_frequency}
  - {model: models/non_mandatory_tour_scheduling.yaml, as: chosen}
"""


def test_old_hours_and_products_in_8_bits_are_known_faults(tmp_path):
    """School escorting starts half of the tours three hours later, and ActivitySim takes the three hours for busy still;
    and it works out 8 tours * 16 hours as -128."""
    ids, hours = np.arange(1, N + 1), np.arange(12, 20)
    escorts = (1 + 7 * (ids % 2)).astype(np.int8)
    persons = pl.DataFrame({"person_id": ids, "household_id": ids, "num_escort_tours": escorts})
    before = pl.DataFrame({"tour_id": ids, "person_id": ids, "start": 9, "end": 15})
    after = before.with_columns(start=pl.when(pl.col("tour_id") % 4 < 2).then(12).otherwise(9))
    busy = np.stack([0.0 * ids, -0.3 * 6 * np.ones(N)], axis=1)
    frequency = drawn(busy, uniforms(0, "persons", "non_mandatory_tour_frequency", ids, 1)[:, 0])
    product = (escorts[:, None] * hours.astype(np.int8)).astype(float)
    chosen = hours[drawn(0.01 * product, uniforms(0, "tours", "non_mandatory_tour_scheduling", ids, 1)[:, 0])]
    made = {
        "initialize_landuse": {"land_use": pl.DataFrame({"zone_id": [1]})},
        "initialize_households": {"households": persons.select("household_id"), "persons": persons, "tours": before},
        "school_escorting": {"tours": after},
        "non_mandatory_tour_frequency": {"persons": persons.with_columns(tour_frequency=frequency)},
        "non_mandatory_tour_scheduling": {"tours": after.with_columns(chosen=chosen)},
    }
    project = write_project(tmp_path / "p", DAYS, DAY_ENTITIES, DAY_STEPS, DAY_MODELS, project="seed: 1\n")
    found = compare(save(tmp_path / "run", made), project)
    assert not found.failed
    faults = {m.step: m.differ["known_fault"].to_list() for m in found.models}
    assert all(len(f) > 3 and None not in f for f in faults.values())
    assert "before school escorting" in faults["non_mandatory_tour_frequency"][0]
    assert "in 8 bits" in faults["non_mandatory_tour_scheduling"][0]


def test_the_wrong_origins_of_escorted_trips_home_are_told_apart():
    """A child picked up at school 20 starts its way home at home, zone 10; its driver, who takes that child up first and
    another at school 30, starts at 30. Neither is told where the project's origin is not the right one."""
    trips = pl.DataFrame(
        {
            "trip_num": [1, 1, 1, 1, 1, 2],
            "primary_purpose": ["school", "escort", "school", "escort", "school", "escort"],
            "school_escort_direction": [*["inbound"] * 4, None, "inbound"],
            "home": 10,
            "school": 20,
            "first_school": 20,
            "last_school": 30,
            "activitysim": [10, 30, 10, 30, 10, 30],
            "choicegraph": [20, 20, 30, 10, 20, 20],
        }
    )
    child, driver = (trips.select(shows)[:, 0].arg_true().to_list() for shows in COLUMNS["trips", "origin"].values())
    assert (child, driver) == ([0], [1])


# ---------------------------------------------------------------- ActivitySim's own run
@pytest.fixture(scope="module")
def imported(tmp_path_factory):
    """The import of prototype_mtc's configs, beside the slice."""
    from choicegraph.extensions.activitysim.importer.project import import_project

    folder = tmp_path_factory.mktemp("compare")
    import_project([asim_configs("prototype_mtc")], folder / "mtc")
    copy_slice(folder / "data")
    return folder


def _compared(folder, project="mtc", *more) -> int:
    data = str(folder / "data")
    out = ["-o", str(folder / "out")]
    return main(
        ["compare", "activitysim", str(ASIM_RUN), str(folder / project), "--inputs-dir", data, "--skims-dir", data]
        + [*out, *more]
    )


def _table(said: str) -> dict[str, list[str]]:
    """The report's table: model -> its choices, how many differ and how far the logsums are off."""
    lines = said.split("\nmodel ", 1)[1].split("\n\n")[0].splitlines()[1:]
    return {line.split()[0]: line.split()[1:4] for line in lines if not line.startswith(" ")}


@pytest.mark.slow
def test_the_imported_project_chooses_what_activitysim_chose(imported, capsys):
    """Every model but one makes every choice, and every column and logsum is the same. Four tours stop elsewhere, by a
    fault of ActivitySim's that the report names."""
    assert _compared(imported) == 0
    said = capsys.readouterr().out
    assert said.startswith(
        "24 of 25 models choose what ActivitySim chose, for 200 households.\n"
        "1 of ActivitySim's 27 models was not compared, for the reasons below.\nAll 161 columns"
    )
    assert "nothing to correct in what was compared" in said
    assert "trip_purpose_and_destination: nobody had this choice to make in the run" in said
    assert re.search(
        r"Few choices to go by, compare more households to be sure of: .*joint_tour_composition \(6\)", said
    )
    table = _table(said)
    assert len(table) == 26 and {m: row[1] for m, row in table.items() if row[1] not in ("0", "columns")} == {
        "stop_frequency": "4"
    }
    assert "4 of these: ActivitySim counts the shopping and maintenance tours of the household whose number" in said
    choices = {m: int(table[m][0].replace(",", "")) for m in ("cdap_simulate", "tour_mode_choice_simulate")}
    assert choices == {"cdap_simulate": 322, "tour_mode_choice_simulate": 359}
    rows = pl.read_csv(imported / "out/differences.csv")
    assert rows.height == 4 and rows["known_fault"].null_count() == 0


CHANGES = {  # file -> what is changed in it; each of another kind, and each to be found in one place alone
    "models/auto_ownership.csv": ('coef_retail_auto_no_workers,"",,0.0626', 'coef_retail_auto_no_workers,"",,0.1626'),
    "models/mandatory_tour_frequency.yaml": (
        "school1: not (not chooser.school_zone_id > -1)",
        "school1: not (not chooser.school_zone_id > -1) and chooser.ptype != 7",
    ),
    "models/workplace_location.yaml": ("in_period: '''PM'''", "in_period: '''MD'''"),
    "entities.yaml": (
        "num_young_adults: count(members, 25 <= age and age <= 34)",
        "num_young_adults: count(members, 25 <= age and age <= 30)",
    ),
}


@pytest.mark.slow
def test_each_change_to_a_project_is_found_in_its_own_model_and_in_no_other(imported, capsys):
    """A coefficient, a rule of availability, the hour of a logsum and an annotated column, all at once: each model is
    compared from ActivitySim's tables, so that a change in one is no difference in the models after it."""
    shutil.copytree(imported / "mtc", imported / "changed")
    for name, (old, new) in CHANGES.items():
        file = imported / "changed/packages/activitysim" / name
        assert file.read_text().count(old) == 1, name
        file.write_text(file.read_text().replace(old, new))
    assert _compared(imported, "changed") == 1
    said = capsys.readouterr().out
    [differ] = [line for line in said.splitlines() if line.startswith("Differ")]
    assert set(re.findall(r"(\w+) \(", differ)) == {
        "auto_ownership_simulate",
        "mandatory_tour_frequency",
        "workplace_location",
        "stop_frequency",  # as without the changes
    }
    assert re.search(r"workplace_location \((\d+ of \d+, )?its logsums\)", differ)
    columns = said.split("Columns that differ:\n")[1].split("\n\n")[0].splitlines()
    assert [line.split()[0] for line in columns] == ["households.num_young_adults"]


@pytest.mark.slow
def test_one_model_that_chooses_the_same_ends_with_0(imported, capsys):
    assert _compared(imported, "mtc", "--model", "tour_mode_choice") == 0
    assert list(_table(capsys.readouterr().out)) == ["tour_mode_choice_simulate"]
