"""choicegraph compare activitysim: what a user can do wrong in a project, and that no such mistake passes for a fault of
ActivitySim's, for nothing, or for a model that could not be compared. Each test makes one in a small project."""

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.errors import DataError
from choicegraph.extensions.activitysim.compare.comparison import compare
from choicegraph.extensions.activitysim.compare.draws import uniforms
from compared_project import N, drawn, make, save, write_run
from projects import write_project

TRAVEL = "packages/travel/"
PEOPLE = np.arange(1, 2 * N + 1)
MEMBERS = "[(i + 1) // 2 for i in people]"  # in data.py: the household of each person


def _change(folder, *changes):
    """The project with each (file, old, new) done in it."""
    for file, old, new in changes:
        text = (folder / file).read_text()
        assert text.count(old) == 1, (file, old)
        (folder / file).write_text(text.replace(old, new))
    return folder


def _model(folder, name, text):
    """One more model at the end of the project's steps."""
    (folder / TRAVEL / f"models/{name}.yaml").write_text(text)
    package = folder / TRAVEL / "package.yaml"
    package.write_text(package.read_text() + f"  - {{model: models/{name}.yaml, as: {name}}}\n")
    return folder


def _differing(found) -> dict[str, int]:
    return {m.step: m.faults for m in found.models if m.differs}


# ---------------------------------------------------------------- the inputs
def test_a_wrong_home_and_a_wrong_household_show_in_their_links(tmp_path):
    """The tables take the links from ActivitySim before the first model, so that no choice would show them."""
    project = _change(
        make(tmp_path / "p"),
        ("data.py", "[zones[i % 4] for i in ids]", "[zones[(i + 1) % 4] for i in ids]"),
        ("data.py", MEMBERS, f"[{N} + 1 - (i + 1) // 2 for i in people]"),
    )
    found = compare(write_run(tmp_path / "run"), project)
    assert {(c.table, c.column): c.differ.height for c in found.columns} == {
        ("households", "home_zone_id"): N,
        ("persons", "household"): 2 * N,
    }
    assert found.unexplained and not _differing(found)


@pytest.mark.parametrize(
    "changes, said",
    [
        (
            [
                ("list(range(1, 2 * 120 + 1))", "list(range(1, 2 * 120 + 2))"),
                (MEMBERS, f"[min((i + 1) // 2, {N}) for i in people]"),
            ],
            "1 persons of its households in .* such as 241",
        ),
        (
            [("zones = [11, 12, 13, 14]", "zones = [11, 12, 13, 14, 15]"), ("[1, 2, 3, 4]", "[1, 2, 3, 4, 5]")],
            "1 zones in the project's inputs .* such as 15",
        ),
    ],
)
def test_persons_and_zones_that_the_run_does_not_have_are_refused(tmp_path, changes, said):
    """They would be gone without a word when the tables are set to ActivitySim's."""
    project = _change(make(tmp_path / "p"), *(("data.py", *change) for change in changes))
    with pytest.raises(DataError, match=said):
        compare(write_run(tmp_path / "run"), project)


# ---------------------------------------------------------------- the known faults of ActivitySim's
TOURS_DATA = f"""
import polars as pl

def build(world, **_):
    homes, people = list(range(1, {N} + 1)), list(range(1, 2 * {N} + 1))
    world.add("zones", pl.DataFrame({{"zone_id": [1]}}))
    world.add("households", pl.DataFrame({{"household_id": homes}}))
    world.add("persons", pl.DataFrame({{"person_id": people}}))
    world.link("persons.household", people, [(i + 1) // 2 for i in people])
"""
TOURS_ENTITIES = """
entities:
  zones: {key: zone_id}
  households:
    key: household_id
    derived: {shopping: "sum(members, shopping)", othmaint: "sum(members, othmaint)"}
  persons:
    key: person_id
    links: {household: {to: households, back: members}}
    derived: {shopping: "count(tours, tour_type == 'shopping')", othmaint: "count(tours, tour_type == 'othmaint')"}
  tours:
    key: tour_id
    attrs: [tour_type]
    links: {person: {to: persons, back: tours}}
"""
STOPS = """
model: stop_frequency
unit: tours
alternatives: [none, one]
prepare:
  derived:
    num_hh_shop_tours: person.household.shopping
    num_hh_maint_tours: person.household.othmaint
utilities: ["p.b[alt] * (chooser.num_hh_shop_tours + 2 * chooser.num_hh_maint_tours)"]
coefficients: b.csv
"""


@pytest.mark.parametrize(
    "mistake", [None, ("tour_type == 'shopping'", "tour_type != 'othmaint'"), ("sum(members, othmaint)", "0")]
)
def test_the_wrong_household_of_stop_frequency_explains_no_wrong_count_of_the_projects(tmp_path, mistake):
    """ActivitySim counts the tours of the household whose number is the person's. A project that counts other tours
    differs in the same model by a mistake of its own."""
    types = np.array(["shopping", "othmaint", "work"])[PEOPLE % 3]
    tours = pl.DataFrame({"tour_id": PEOPLE, "person_id": PEOPLE, "household_id": (PEOPLE + 1) // 2})
    tours = tours.with_columns(tour_type=types)
    of = {t: np.bincount((PEOPLE + 1) // 2, types == t, minlength=2 * N + 1)[PEOPLE] for t in ("shopping", "othmaint")}
    U = np.stack([0.0 * PEOPLE, 0.5 * (of["shopping"] + 2 * of["othmaint"])], axis=1)
    chosen = np.array(["none", "one"])[drawn(U, uniforms(0, "tours", "stop_frequency", PEOPLE, 1)[:, 0])]
    persons = tours.select("person_id", "household_id")
    homes = persons.select(household_id=pl.col("household_id").unique().sort())
    made = {
        "initialize_landuse": {"land_use": pl.DataFrame({"zone_id": [1]})},
        "initialize_households": {"households": homes, "persons": persons, "tours": tours},
        "stop_frequency": {"tours": tours.with_columns(stop_frequency=chosen)},
    }
    models, steps = (
        {"stop_frequency.yaml": STOPS, "b.csv": "name,none,one\nb,0,0.5\n"},
        "  - {model: models/stop_frequency.yaml, as: stop_frequency}\n",
    )
    project = write_project(tmp_path / "p", TOURS_DATA, TOURS_ENTITIES, steps, models, project="seed: 1\n")
    if mistake:
        _change(project, (TRAVEL + "entities.yaml", *mistake))
    found = compare(save(tmp_path / "run", made, ""), project)
    [model] = found.models
    unknown = model.differ["known_fault"].null_count()
    assert model.faults > 5 and (unknown > 5 if mistake else unknown == 0)
    assert found.unexplained == (mistake is not None)


RIDES_ENTITIES = """
entities:
  zones: {key: zone_id}
  households: {key: household_id}
  persons: {key: person_id, links: {household: {to: households}}}
  trips:
    key: trip_id
    attrs: [slow, trip_mode]
    links: {person: {to: persons}, driver: {to: trips}}
"""
RIDES = """
model: trip_mode_choice
unit: trips
alternatives: [CAR, WALK]
utilities: ["p.b[alt] * chooser.slow"]
coefficients: b.csv
"""
RIDES_CODE = """
import polars as pl

def school_escort_trip_modes(trips):
    modes = trips.select(pl.col("trip_id").alias("driver"), pl.col("trip_mode").alias("theirs"))
    rides = trips.filter(pl.col("driver").is_not_null()).join(modes, on="driver")
    return rides.select("trip_id", pl.col("theirs").alias("trip_mode"))
"""


@pytest.mark.parametrize("mistake", [None, "no step", "coefficient"])
def test_a_driver_with_the_childs_mode_is_a_known_fault_only_where_the_child_gets_the_drivers(tmp_path, mistake):
    """Each odd trip is a child's, whose driver makes the one after it. ActivitySim gives the driver the child's mode; the
    project's step gives the child the driver's. A project without that step does neither. The children's own draws are
    compared too: a wrong coefficient of theirs shows, though the step puts another mode in its place."""
    child = PEOPLE % 2 == 1
    slow = np.where(child, 1.0, 0.2)
    modes = drawn(np.stack([0 * slow, slow], axis=1), uniforms(0, "trips", "trip_mode_choice", PEOPLE, 4)[:, 3])
    given = np.where(child, modes, np.roll(modes, 1))
    trips = pl.DataFrame({"trip_id": PEOPLE, "person_id": PEOPLE, "slow": slow})
    trips = trips.with_columns(driver=pl.when(pl.Series(child)).then(pl.col("trip_id") + 1))
    persons = pl.DataFrame({"person_id": PEOPLE, "household_id": (PEOPLE + 1) // 2})
    homes = persons.select(household_id=pl.col("household_id").unique().sort())
    made = {
        "initialize_landuse": {"land_use": pl.DataFrame({"zone_id": [1]})},
        "initialize_households": {"households": homes, "persons": persons, "trips": trips},
        "trip_mode_choice": {"trips": trips.with_columns(trip_mode=np.array(["CAR", "WALK"])[given])},
    }
    steps = "  - {model: models/trip_mode_choice.yaml, as: trip_mode}\n"
    if mistake != "no step":
        steps += "  - {python: steps.school_escort_trip_modes, reads: [trips], writes: [trips.trip_mode]}\n"
    wrong = 1.4 if mistake == "coefficient" else 1.0
    models = {"trip_mode_choice.yaml": RIDES, "b.csv": f"name,CAR,WALK\nb,0,{wrong}\n"}
    project = write_project(
        tmp_path / "p", TOURS_DATA, RIDES_ENTITIES, steps, models, code=RIDES_CODE, project="seed: 1\n"
    )
    [model] = compare(save(tmp_path / "run", made, ""), project).models
    drivers = int((given != modes).sum())
    assert model.choices == 2 * N and drivers > 20
    if mistake == "coefficient":
        children = model.differ.filter(pl.col("id") % 2 == 1)
        assert children.height > 3 and children["known_fault"].null_count() == children.height
    else:
        assert model.faults == drivers
        assert model.differ["known_fault"].null_count() == (drivers if mistake else 0)


def test_a_column_that_reads_what_a_later_model_writes_is_no_known_difference(tmp_path):
    """ActivitySim works a column out once; one that changes when a model runs reads something it should not."""
    late = "'home_zone_id.area < 3 and where(cars > 1, False, True)'"
    project = _change(
        make(tmp_path / "p"),
        (
            "data.py",
            'for i in ids]}))\n    world.link("households',
            f'for i in ids], "cars": [None] * {N}}}))\n    world.link("households',
        ),
        (TRAVEL + "entities.yaml", "attrs: [size]", "attrs: [size, cars]"),
        (TRAVEL + "entities.yaml", "home_zone_id.area < 3", late),
    )
    found = compare(write_run(tmp_path / "run"), project)
    [column] = found.columns
    assert (column.step, column.column, column.known_fault) == ("auto_ownership_simulate", "urban", None)
    assert found.unexplained and not _differing(found)


# ---------------------------------------------------------------- the numbers ActivitySim drew before a choice
MODES = """
model: NAME
unit: persons
alternatives: [walk, car]
utilities: ["p.b_town[alt] * chooser.works_in_town"]
coefficients: modes.csv
"""


def _mode_choices(tmp_path, *few: tuple[str, int], b=-1.0):
    """The run and the project with a tour mode choice of all persons, and others of the first few; ActivitySim draws six
    waits before each choice."""
    run, project = write_run(tmp_path / "run"), make(tmp_path / "p")
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    town, steps = persons["works_in_town"].to_numpy(), {}
    (project / TRAVEL / "models/modes.csv").write_text(f"name,walk,car\nb_town,0,{b}\n")
    for asim, count in few:
        u = uniforms(0, "persons", asim, PEOPLE, 7)[:, 6]
        mode = np.array(["walk", "car"])[drawn(np.stack([0 * town, -1.0 * town], axis=1), u)]
        name = asim.removesuffix("_simulate")
        persons = persons.with_columns(pl.when(pl.col("person_id") <= count).then(pl.Series(name, mode)).alias(name))
        steps[asim] = {"persons": persons}
        _model(project, name, MODES.replace("NAME", name) + f"filter: chooser.person_id <= {count}\n")
    return write_run(tmp_path / "run", steps=steps), project


def test_the_waits_before_a_mode_choice_are_read_off_a_model_with_enough_choices(tmp_path):
    """And serve a later one that has too few to show them, whose mistakes then show."""
    many, few = ("tour_mode_choice_simulate", 2 * N), ("atwork_subtour_mode_choice", 4)
    found = compare(*_mode_choices(tmp_path, many, few))
    assert not found.differs and not found.left_out
    assert [m.choices for m in found.models] == [N, 2 * N, 2 * N, 4]


def test_too_few_mode_choices_to_tell_the_waits_are_said_and_not_guessed(tmp_path, capsys):
    run, project = _mode_choices(tmp_path, ("tour_mode_choice_simulate", 4))
    assert main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out")]) == 0
    said = capsys.readouterr().out
    assert "tour_mode_choice_simulate: tour_mode_choice has too few choices to tell how many random numbers" in said
    assert "All 2 models choose" in said


def test_a_wrong_sign_in_a_model_that_draws_no_waits_shows_with_few_choices(tmp_path):
    """Any other number of ActivitySim's would make a few wrong choices look right."""
    run, project = _mode_choices(tmp_path)
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    u = uniforms(0, "persons", "joint_tour_composition", PEOPLE, 1)[:, 0]
    kinds = np.array(["walk", "car"])[drawn(np.stack([0 * PEOPLE, -1.5 * persons["works_in_town"]], axis=1), u)]
    kinds = pl.when(pl.col("person_id") <= 8).then(pl.Series(kinds)).alias("joint_tour_composition")
    run = write_run(tmp_path / "run", steps={"joint_tour_composition": {"persons": persons.with_columns(kinds)}})
    text = MODES.replace("NAME", "joint_tour_composition") + "filter: chooser.person_id <= 8\n"
    (project / TRAVEL / "models/modes.csv").write_text("name,walk,car\nb_town,0,1.5\n")
    assert _differing(compare(run, _model(project, "joint_tour_composition", text)))["joint_tour_composition"] > 1
