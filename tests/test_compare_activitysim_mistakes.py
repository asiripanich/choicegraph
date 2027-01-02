"""choicegraph compare activitysim: what a user can do wrong in a project, and that no such mistake passes for a fault of
ActivitySim's, for nothing, or for a model that could not be compared.

The quick tests make one mistake each in a small project. The slow one makes a list of them at once in the import of
prototype_mtc and holds it against ActivitySim 1.6.0's run on the test slice (tests/data/mtc/README.md): each model is
compared from ActivitySim's tables, so that each mistake shows in its own place."""

import re
import shutil
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.reporting.colour import bare
from choicegraph.errors import DataError
from choicegraph.extensions.activitysim.compare import comparison, known_faults, report
from choicegraph.extensions.activitysim.compare.activitysim_draws import Draws, uniforms
from choicegraph.extensions.activitysim.compare.activitysim_run import AsimRun
from choicegraph.extensions.activitysim.compare.comparison import compare
from choicegraph.extensions.activitysim.compare.comparison_results import (
    CHOICE_SCHEMA,
    ColumnFound,
    Comparison,
    ModelFound,
)
from choicegraph.extensions.activitysim.trip_departures import schedule
from compared_project import CHOOSERS, N, drawn, make, save, write_run
from mtcdata import ASIM_RUN, copy_slice
from projects import write_project


def printed(found: Comparison, folder: report.Path) -> list[str]:
    """What is printed, without its colours."""
    return [bare(line) for line in report.lines(found, folder)]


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
    has a mistake of its own in the same model, and some of its choices may be ActivitySim's by both mistakes."""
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
    found = compare(save(tmp_path / "run", made), project)
    [model] = found.models
    assert model.faults > 5 and model.differ["known_fault"].null_count() == (model.faults if mistake else 0)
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
  escort_bundles: {key: bundle_id}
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


MATCHED = "Changed 97 trip modes of school escortees to match their chauffeur"
BUNDLES = {"bundle_id": [1], "direction": "outbound", "escort_type": "ride_share", "num_escortees": 1}
BUNDLES = pl.DataFrame({**BUNDLES, "chauf_tour_id": 1, "school_destinations": "1"})


@pytest.mark.parametrize("wrong", [None, "no step", "coefficient", "not matched", "not in the log"])
def test_the_mode_that_an_escorted_child_keeps_is_a_known_fault_only_where_the_modes_were_matched(tmp_path, wrong):
    """A child and its driver in each household, the driver's trip after the child's in every other one. The project's step
    gives the child the driver's mode. ActivitySim gives a driver the child's, unless the driver's trip is the later one:
    then both keep their own. That excuses neither a project without the step, nor a wrong coefficient of the children's,
    nor a project with the step where ActivitySim's run matched nothing."""
    child, other = np.isin(PEOPLE % 4, (0, 1)), PEOPLE + np.where(PEOPLE % 2, 1, -1)
    slow = np.where(child, 1.0, 0.2)
    modes = drawn(np.stack([0 * slow, slow], axis=1), uniforms(0, "trips", "trip_mode_choice", PEOPLE, 4)[:, 3])
    first = ~child & (other > PEOPLE)
    given = np.where(first & (wrong != "not matched"), modes[other - 1], modes)
    trips = pl.DataFrame({"trip_id": PEOPLE, "person_id": PEOPLE, "household_id": (PEOPLE + 1) // 2, "slow": slow})
    trips = trips.with_columns(
        *(pl.lit(1).alias(c) for c in ("origin", "destination", "depart", "trip_num")),
        tour_id="person_id",
        outbound=True,
        driver=pl.when(pl.Series(child)).then(pl.Series(other)),
        escort_participants=pl.Series(np.where(child, PEOPLE, other)).cast(pl.String),
    )
    persons = trips.select("person_id", "household_id")
    made = {
        "initialize_landuse": {"land_use": pl.DataFrame({"zone_id": [1]})},
        "initialize_households": {
            "households": persons.select(pl.col("household_id").unique().sort()),
            "persons": persons,
            "trips": trips,
            "escort_bundles": BUNDLES.rename({"direction": "school_escort_direction"}),
        },
        "trip_mode_choice": {"trips": trips.with_columns(trip_mode=np.array(["CAR", "WALK"])[given])},
    }
    steps = "  - {model: models/trip_mode_choice.yaml, as: trip_mode}\n"
    if wrong != "no step":
        steps += "  - {python: steps.school_escort_trip_modes, reads: [trips], writes: [trips.trip_mode]}\n"
    models = {
        "trip_mode_choice.yaml": RIDES,
        "b.csv": f"name,CAR,WALK\nb,0,{1.4 if wrong == 'coefficient' else 1.0}\n",
    }
    project = write_project(
        tmp_path / "p", TOURS_DATA, RIDES_ENTITIES, steps, models, code=RIDES_CODE, project="seed: 1\n"
    )
    run = save(tmp_path / "run", made)
    if wrong != "not in the log":
        with (run / "activitysim.log").open("a", encoding="utf-8") as log:
            log.write(f"\n{MATCHED}\n")
    found = compare(run, project)
    [model] = found.models
    drivers, children = int((given != modes).sum()), int((child & (given[other - 1] != given)).sum())
    assert model.choices == 2 * N and found.unexplained == (wrong is not None)
    if wrong == "coefficient":
        theirs = model.differ.filter(pl.col("id").is_in(PEOPLE[child]))
        assert theirs.height > 3 and theirs["known_fault"].null_count() == theirs.height
        return
    assert model.faults == drivers and (drivers > 20) == (wrong != "not matched")
    assert model.differ["known_fault"].null_count() == (drivers if wrong else 0)
    if wrong != "no step":
        [column] = found.columns
        assert column.differ.height == children > 20
        assert column.differ["known_fault"].null_count() == (children if wrong else 0)


def test_only_a_university_students_school_trips_are_the_known_fault():
    """ActivitySim gives the trips of an escorted university student the purpose school. A project that gives the purpose
    univ to the trips of a younger child too is wrong in those."""
    trips = {"trip_id": [1, 2, 3], "tour_id": [1, 2, 3], "person_id": [1, 2, 1], "outbound": True, "origin": 1}
    trips |= {"destination": 2, "escort_participants": ["1", "2", None], "activitysim": "school", "choicegraph": "univ"}
    theirs = {
        "trips": pl.DataFrame(trips),
        "persons": pl.DataFrame({"person_id": [1, 2], "is_university": [True, False]}),
        "escort_bundles": BUNDLES,
    }
    tables = SimpleNamespace(theirs=lambda name, at: theirs[name], run=SimpleNamespace(matched_modes=False))
    [shows] = known_faults.COLUMNS["trips", "primary_purpose"].values()
    assert known_faults.rows_of(tables, "trips", 1).filter(shows)["trip_id"].to_list() == [1]


HOURS_DATA = (
    TOURS_DATA
    + """
    hours = {"tour_num": 1, "tour_count": 1, "start": 2, "end": 7}
    world.add("tours", pl.DataFrame({"tour_id": people, "tour_category": "mandatory", **hours}))
    world.link("tours.person", people, people)
    trips = [4 * i + k for i in people for k in range(4)]
    world.add("trips", pl.DataFrame({"trip_id": trips, "outbound": [i % 4 == 0 for i in trips],
        "trip_num": [max(i % 4, 1) for i in trips], "trip_count": [3 if i % 4 else 1 for i in trips]}))
    world.link("trips.tour", trips, [i // 4 for i in trips])
"""
)
HOURS_ENTITIES = """
entities:
  zones: {key: zone_id}
  households: {key: household_id}
  persons: {key: person_id, links: {household: {to: households}}}
  tours:
    key: tour_id
    attrs: [tour_category, tour_num, tour_count, start, end]
    links: {person: {to: persons}, parent_tour: {to: tours}}
  trips: {key: trip_id, attrs: [outbound, trip_num, trip_count], links: {tour: {to: tours}}}
"""
HOURS = """
model: trip_scheduling
unit: trips
filter: not chooser.outbound and chooser.trip_num < chooser.trip_count
prepare: {derived: {kind: "'any'"}}
probabilities: {table: shares.csv, match: [kind]}
"""


@pytest.mark.parametrize("wrong", [False, True])
def test_a_trip_back_that_draws_its_hour_again_is_a_known_fault_and_its_hour_is_said_as_the_table_has_it(
    tmp_path, wrong
):
    """Three trips back of each tour, whose one trip out leaves at 2 and is done at once: from then on nothing holds the
    trips back in ActivitySim, and here they wait for the last try. The columns of the shares have other names."""
    ids = np.arange(4, 8 * N + 4)
    tours = {"tour_category": "mandatory", "tour_num": 1, "tour_count": 1, "start": 2, "end": 7, "parent_tour_id": -1}
    tours = pl.DataFrame({"tour_id": PEOPLE, "person_id": PEOPLE, "household_id": (PEOPLE + 1) // 2, **tours})
    out, num, count = ids % 4 == 0, np.maximum(ids % 4, 1), np.where(ids % 4, 3, 1)
    trips = pl.DataFrame({"trip_id": ids, "tour_id": ids // 4, "outbound": out, "trip_num": num, "trip_count": count})
    trips = trips.join(tours.select("tour_id", "person_id", "household_id"), on="tour_id", maintain_order="left")
    legs = trips.select("trip_id", pl.col("tour_id").alias("tour"), "outbound", "trip_num", "trip_count").with_columns(
        tour_hour=np.where(out, 2, 7), earliest=2, latest=7, fixed=out | (num == 3)
    )
    draws, rows = Draws(0, "trip_scheduling", lambda stream: "trips"), np.where(legs["fixed"], -1, 0)
    with known_faults.CHOICES["trip_scheduling"].again(None):
        hours = schedule(legs, np.full((1, 6), 1 / 6), rows, np.arange(2, 8), 9, draws, "trip_scheduling").hour
    persons = tours.select("person_id", "household_id")
    made = {
        "initialize_landuse": {"land_use": pl.DataFrame({"zone_id": [1]})},
        "initialize_households": {"households": persons.select(pl.col("household_id").unique().sort())}
        | {"persons": persons, "tours": tours, "trips": trips},
        "trip_scheduling": {"trips": trips.with_columns(depart=hours)},
    }
    steps = "  - {model: models/trip_scheduling.yaml, kind: activitysim.departures, as: depart, with: {first_hour: 2, "
    steps += "max_iterations: 9}}\n"
    models = {
        "trip_scheduling.yaml": HOURS,
        "shares.csv": f"kind,HR1,HR2,HR3,HR4,HR5,HR6\nany,{2 if wrong else 1},1,1,1,1,1\n",
    }
    project = write_project(tmp_path / "p", HOURS_DATA, HOURS_ENTITIES, steps, models, project="seed: 1\n")
    found = compare(save(tmp_path / "run", made), project)
    [model] = found.models
    assert model.faults > 20 and set(model.differ["activitysim"]) <= set("234567")
    assert (model.differ["known_fault"].null_count() > 20) == found.unexplained == model.apart == wrong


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
    return write_run(tmp_path / "run", steps=steps, choosers={**CHOOSERS, **dict(few)}), project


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
    assert "\n1 of ActivitySim's 3 models was not compared, for the reasons below.\n" in said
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


# ---------------------------------------------------------------- the steps
@pytest.mark.parametrize("reads", [True, False])
def test_a_step_before_one_whose_columns_it_reads_is_a_difference(tmp_path, reads):
    """Each step runs from ActivitySim's tables, so that its choices do not show the order. Two steps that have nothing to
    do with each other may run in any order."""
    project = make(tmp_path / "p")
    package = project / TRAVEL / "package.yaml"
    head, cars, parking = package.read_text().rstrip("\n").rsplit("\n", 2)
    package.write_text("\n".join([head, parking, cars]) + "\n")
    if reads:
        _change(
            project,
            (
                TRAVEL + "models/free_parking.yaml",
                "chooser.works_in_town",
                "(household.cars >= 0) * chooser.works_in_town",
            ),
        )
    found = compare(write_run(tmp_path / "run"), project)
    assert not _differing(found) and found.unexplained == reads
    said = "free_parking runs before auto_ownership_simulate here and after it in ActivitySim, and reads what "
    assert found.order == ([said + "auto_ownership_simulate writes: households.cars"] if reads else [])


@pytest.mark.parametrize(
    "column, changes",
    [
        ("cars", "what ActivitySim's models left: households.cars"),
        ("rent", "what ActivitySim's models left: households.urban"),  # which is worked out from it
        ("fare", "what other steps read here: auto_ownership_simulate"),
        ("rich", None),
    ],
)
def test_an_own_step_is_named_and_is_a_mistake_where_it_changes_what_the_compared_models_read_or_left(
    tmp_path, capsys, column, changes
):
    code = f"import polars as pl\n\ndef own(households):\n    return households.select('household_id', {column}=pl.lit(0))\n"
    project = _change(
        make(tmp_path / "p"),
        ("data.py", 'for i in ids]}))\n    world.link("households', 'for i in ids], "rent": 1, "fare": 1}))\n    world.link("households'),
        (TRAVEL + "entities.yaml", "attrs: [size]", "attrs: [size, rent, fare]"),
        (TRAVEL + "entities.yaml", "home_zone_id.area < 3", "home_zone_id.area < 3 and rent > 0"),
        (TRAVEL + "models/auto_ownership.yaml", "* chooser.size", "* chooser.size * chooser.fare"),
    )  # fmt: skip
    (project / TRAVEL / "steps.py").write_text(code)
    package = project / TRAVEL / "package.yaml"
    package.write_text(
        package.read_text() + f"  - {{python: steps.own, reads: [households], writes: [households.{column}]}}\n"
    )
    run = write_run(tmp_path / "run")
    exit_code = main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out")])
    said = capsys.readouterr().out
    assert exit_code == (changes is not None)
    assert "All 2 models choose what ActivitySim chose" in said
    assert (
        f"  own: the ActivitySim run has no step of this name{f', and it changes {changes}' if changes else ''}\n"
        in said
    )
    assert ("There is something to look into" in said) == (changes is not None)


@pytest.mark.parametrize("chose, exit_code", [(True, 1), (False, 0)])
def test_a_model_that_the_project_lacks_is_a_mistake_where_activitysims_chose_something(
    tmp_path, capsys, chose, exit_code
):
    run = write_run(tmp_path / "run")
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    persons = persons.with_columns(cdap_activity=pl.lit("M")) if chose else persons
    write_run(tmp_path / "run", steps={"cdap_simulate": {"persons": persons}})
    out = ["-o", str(tmp_path / "out")]
    assert main(["compare", "activitysim", str(run), str(make(tmp_path / "p")), *out]) == exit_code
    said = capsys.readouterr().out.splitlines()
    assert said[1] == "1 of ActivitySim's 3 models was not compared, for the reasons below."
    assert [line for line in said if "cdap_simulate: the project has no step for it" in line]


def test_a_choice_in_a_column_of_another_name_is_told_and_not_passed_over(tmp_path):
    project = _change(make(tmp_path / "p"), (TRAVEL + "package.yaml", "as: cars", "as: vehicles"))
    found = compare(write_run(tmp_path / "run"), project)
    [(why, names)] = found.lost.items()
    assert names == ["auto_ownership_simulate"] and "households.vehicles" in why and found.unexplained


# ---------------------------------------------------------------- the choosers
def test_choosers_of_one_side_alone_are_counted(tmp_path, capsys):
    """The project's filter drops the households of four; ActivitySim's dropped those of one, whose cars are empty."""
    run = write_run(tmp_path / "run")
    cars = pl.read_parquet(run / "pipeline.parquetpipeline/households/auto_ownership_simulate.parquet")
    cars = cars.with_columns(pl.when(pl.col("size") > 1).then("cars"))
    write_run(tmp_path / "run", steps={"auto_ownership_simulate": {"households": cars}, "free_parking": {}})
    project = _change(
        make(tmp_path / "p"),
        (TRAVEL + "models/auto_ownership.yaml", "unit: households", "unit: households\nfilter: chooser.size < 4"),
    )
    assert main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out")]) == 1
    said = capsys.readouterr().out
    assert f"\nauto_ownership_simulate      {N}      60  " in said
    assert "30 of these had a choice in ActivitySim and none here" in said
    assert "30 of these had a choice here and none in ActivitySim" in said
    rows = pl.read_csv(tmp_path / "out/differences.csv")
    assert rows["choicegraph"].null_count() == rows["activitysim"].null_count() == 30


def test_a_chooser_that_the_project_drops_is_missed_though_activitysim_chose_what_the_table_holds_for_none(
    tmp_path, capsys
):
    """One who pays looks in ActivitySim's table like one who had no parking to choose. The log says how many had."""
    run = write_run(tmp_path / "run")
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    pays = persons.filter(~pl.col("pass"))["person_id"][0]
    filtered = ("unit: persons", f"unit: persons\nfilter: chooser.person_id != {pays}")
    project = _change(make(tmp_path / "p"), (TRAVEL + "models/free_parking.yaml", *filtered))
    assert main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out")]) == 1
    said = capsys.readouterr().out
    assert said.startswith("1 of 2 models choose what ActivitySim chose")
    assert (
        "240 persons had this choice to make in ActivitySim, as its log says, and 239 here: look at the model's "
        in said
    )
    assert "Differ: free_parking (the number of its choosers)\n" in said


def test_a_chooser_that_activitysim_did_not_ask_is_not_said_to_have_chosen_there(tmp_path):
    """The project asks everybody, ActivitySim asked the first 200 persons: the others pay nothing in its table."""
    run = write_run(tmp_path / "run")
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    persons = persons.with_columns(pl.col("pass") & (pl.col("person_id") <= 200))
    asked = {"auto_ownership_simulate": N, "free_parking": 200}
    run = write_run(tmp_path / "run", steps={"free_parking": {"persons": persons}}, choosers=asked)
    _, parking = compare(run, make(tmp_path / "p")).models
    assert [(u.table, u.there, u.here) for u in parking.uneven] == [("persons", 200, 2 * N)]
    assert parking.differ["id"].min() > 200 and set(parking.differ["activitysim"]) == {"pay or no choice"}


def test_who_chooses_is_compared_in_a_model_whose_choices_cannot_be(tmp_path, capsys):
    """Four choose here and two chose in ActivitySim: too few to tell the numbers behind the choices, and wrong."""
    run, project = _mode_choices(tmp_path, ("tour_mode_choice_simulate", 2))
    _change(project, (TRAVEL + "models/tour_mode_choice.yaml", "chooser.person_id <= 2", "chooser.person_id <= 4"))
    assert main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out")]) == 1
    said = capsys.readouterr().out
    assert said.startswith("All 2 models choose what ActivitySim chose")
    assert "\n1 of ActivitySim's 3 models was not compared, for the reasons below.\n" in said
    assert re.search(r"\ntour_mode_choice_simulate +2 +only who chooses is compared, not what they choose\n", said)
    assert "2 of these had a choice here and none in ActivitySim" in said
    assert "Differ: tour_mode_choice_simulate (2 of its choosers, the number of its choosers)\n" in said
    assert pl.read_csv(tmp_path / "out/differences.csv")["id"].to_list() == [3, 4]


# ---------------------------------------------------------------- the log of the run
def test_what_only_the_log_can_say_is_said_to_be_unknown_without_it(tmp_path, monkeypatch):
    monkeypatch.setattr(comparison, "_without_shadow_prices", lambda project: ["workplace_location"])
    project = make(tmp_path / "p")
    found = compare(write_run(tmp_path / "run"), project)
    assert found.left_out == {"the ActivitySim run used none": ["the shadow prices of workplace_location"]}
    run = write_run(tmp_path / "run", log="")
    found = compare(run, project)
    [(why, unknown)] = found.left_out.items()
    assert why == f"only the run's activitysim.log says it, and {run} has none that does"
    assert unknown == [
        "how many chose in each model",
        "whether several processes shared the run",
        "whether it chose with explicit error terms",
        "whether it used shadow prices",
    ]
    assert not found.unexplained


def test_the_log_is_found_in_its_own_folder_and_a_table_of_shadow_prices_says_what_it_would(tmp_path):
    run = write_run(
        tmp_path / "run", steps={"workplace_location": {"workplace_shadow_prices": pl.DataFrame({"zone_id": [1]})}}
    )
    assert not AsimRun(run).unsaid()
    (run / "log").mkdir()
    (run / "activitysim.log").rename(run / "log/activitysim.log")
    assert AsimRun(run).choosers("free_parking", "pass") == 2 * N
    (run / "log/activitysim.log").unlink()
    assert AsimRun(run).shadow_prices and "whether it used shadow prices" not in AsimRun(run).unsaid()


def test_the_number_of_choosers_is_read_from_the_line_of_the_choice():
    """Not from those of its sample, its logsums, a segment or the debug level; a location model has a line for each segment."""
    run = AsimRun.__new__(AsimRun)
    run._log = """
26/09/2026 10:00:00 - INFO - activitysim - #run_model running step school_location
26/09/2026 10:00:00 - INFO - activitysim - Running school_location.i1.sample.university with 265 persons
26/09/2026 10:00:00 - INFO - activitysim - Running school_location.i1.logsums.university with 741 rows
26/09/2026 10:00:00 - INFO - activitysim - Running school_location.i1.simulate.university with 265 persons
26/09/2026 10:00:00 - INFO - activitysim - Running school_location.i1.simulate.highschool with 69 persons
26/09/2026 10:00:00 - INFO - activitysim - #run_model running step non_mandatory_tour_frequency
26/09/2026 10:00:00 - DEBUG - activitysim - Running eval_interaction_utilities with 9 persons
26/09/2026 10:00:00 - INFO - activitysim - Running non_mandatory_tour_frequency with 2796 persons
26/09/2026 10:00:00 - INFO - activitysim - Running segment 'PTYPE_FULL' of size 1111
26/09/2026 10:00:00 - INFO - activitysim - #run_model running step trip_scheduling_choice
"""
    assert run.choosers("school_location", "school_zone_id") == 265 + 69
    assert run.choosers("non_mandatory_tour_frequency", "tour_frequency") == 2796
    assert run.choosers("trip_scheduling_choice", "schedule") is None is run.choosers("cdap_simulate", "cdap_activity")


# ---------------------------------------------------------------- the words
def test_a_column_that_differs_after_two_steps_is_counted_once():
    differ = pl.DataFrame({"person_id": [1], "activitysim": [1], "choicegraph": [2], "known_fault": [None]})
    twice = [ColumnFound(step, "persons", "area", 9, differ) for step in ("free_parking", "cdap_simulate")]
    said = printed(Comparison(10, 0, columns=twice, columns_compared=5), report.Path("out"))
    assert said[0] == "4 of the 5 columns that both sides have hold the same values."
    assert said[1] == "There is something to look into, named below."


def test_a_choice_whose_probability_no_model_shows_is_told_without_it():
    """Vehicle allocation draws in a way of its own: its choices are read off the tables."""
    row = {"table": "tours", "id": 7, "household": 3, "activitysim": "Car_5_Gas", "choicegraph": "Van_9_Gas"}
    differ = pl.DataFrame([{**dict.fromkeys(CHOICE_SCHEMA), **row, "rounding": False}], schema=CHOICE_SCHEMA)
    found = Comparison(
        10, 0, models=[ModelFound("vehicle_allocation", ["vehicle_allocation"], choices=9, differ=differ)]
    )
    said = printed(found, report.Path("out"))
    assert "first: tour 7, Car_5_Gas in ActivitySim, Van_9_Gas here" in "\n".join(said)


# ---------------------------------------------------------------- mistakes in an imported project
SLICE_HOUSEHOLDS = "../data/households.csv"
MISTAKES = {  # what is changed in the project -> (file of its package, old, new), and the text of the report that tells it
    "a filter that drops choosers": (
        ("models/auto_ownership.yaml", "unit: households\n", "unit: households\nfilter: chooser.hhsize < 5\n"),
        r"\nauto_ownership_simulate .*first: household \d+, . in ActivitySim, no choice here\n +3 of these had a choice in",
    ),
    "a filter that lets nobody choose": (
        ("models/atwork_subtour_frequency.yaml", "tour_type == 'work'", "tour_type == 'Work'"),
        r"\natwork_subtour_frequency +124 +124 .*\n +124 of these had .*none here\n +21 tours in ActivitySim alone, 0 here",
    ),
    "a wrong sign in a model of six choices": (
        ("models/joint_tour_composition.csv", ",,,,1.958", ",,,,-1.958"),
        r"\njoint_tour_composition +6 +1 ",
    ),
    "a wrong count where ActivitySim has a fault": (
        ("models/stop_frequency.yaml", "num_hh_shop_tours: ", "num_hh_shop_tours: 1 + "),
        r"\nstop_frequency +380 +(?!4 )\d+ ",
    ),
    "the time window of the wrong person": (
        ("models/joint_tour_scheduling.yaml", "timetable: participants", "timetable: person"),
        r"\n  persons.hours taken \(\d+ of 322, after joint_tour_scheduling\): ",
    ),
    "a column that is no longer kept": (
        ("models/non_mandatory_tour_scheduling.yaml", "  - duration\n", ""),
        r"\n  tours.duration \(\d+ of 359, after non_mandatory_tour_scheduling\): ",
    ),
    "a wrong share of purposes": (
        ("models/trip_purpose_probs.csv", "PTYPE_FULL,0.278,0.008,0,0.172", "PTYPE_FULL,0.172,0.008,0,0.278"),
        r"\ntrip_purpose +153 +\d+ ",
    ),
    "a column that reads a later choice": (
        (
            "entities.yaml",
            "zone_id.area_type < 2, True, False)\n",
            "zone_id.area_type < 2 and where(free_parking_at_work, False, True), True, False)\n",
        ),
        r"\n  persons.workplace_in_cbd \(\d+ of 322, after free_parking\): ",
    ),
    "a wrong home": ((SLICE_HOUSEHOLDS, "\n26300,8,", "\n26300,9,"), r"\n  households.home_zone_id \(1 of 200, "),
    "a model that is left out": (
        ("package.yaml", "  - trip_mode_choice\n", ""),
        r"\n  trip_mode_choice: the project has no step",
    ),
    "a step of the user's own": (
        ("package.yaml", "  - free_parking\n", "  - free_parking\n  - fewer_cars\n"),
        r"\n  fewer_cars: the ActivitySim run has no step of this name, .*: households.auto_ownership\n",
    ),
    "a step in another place": (
        ("package.yaml", "  - trip_purpose\n  - trip_destination\n", "  - trip_destination\n  - trip_purpose\n"),
        r"\n  trip_destination runs before trip_purpose here and after it in ActivitySim, and reads what trip_purpose writes",
    ),
}


shares_the_import = pytest.mark.xdist_group("mistakes")  # so that `told` is made once


@pytest.fixture(scope="module")
def told(tmp_path_factory, imported_example) -> tuple[int, str]:
    """The exit code and the report of the import of prototype_mtc's configs with all these mistakes in it."""
    folder = tmp_path_factory.mktemp("mistakes")
    shutil.copytree(imported_example("prototype_mtc")[0], folder / "mtc")
    data = str(copy_slice(folder / "data"))
    package = folder / "mtc/packages/activitysim"
    _change(package, *(change for change, _ in MISTAKES.values() if change[0] != SLICE_HOUSEHOLDS))
    _change(folder / "mtc", MISTAKES["a wrong home"][0])
    (package / "own.py").write_text(
        "import polars as pl\n\ndef fewer_cars(households):\n"
        "    return households.select('household_id', auto_ownership=pl.lit(0))\n"
    )
    (package / "models/fewer_cars.yaml").write_text(
        "python: own.fewer_cars\nreads: [households]\nwrites: [households.auto_ownership]\n"
    )
    found = compare(ASIM_RUN, folder / "mtc", options={"inputs_dir": data, "skims_dir": data})
    return int(found.unexplained), "\n".join(printed(found, folder))


@pytest.mark.slow
@shares_the_import
@pytest.mark.parametrize("mistake", MISTAKES)
def test_each_mistake_in_an_imported_project_is_told_where_it_was_made(told, mistake):
    exit_code, said = told
    assert exit_code == 1 and re.search(MISTAKES[mistake][1], said), said


@pytest.mark.slow
@shares_the_import
def test_mistakes_show_nowhere_else(told):
    """The other models choose the same, and so are the other columns."""
    _, said = told
    [differ] = [line for line in said.splitlines() if line.startswith("Differ")]
    assert set(re.findall(r"(\w+) \(", differ)) == {
        "auto_ownership_simulate",
        "atwork_subtour_frequency",
        "joint_tour_composition",
        "joint_tour_scheduling",
        "stop_frequency",
        "trip_purpose",
    }
    columns = said.split("Columns that differ:\n")[1].split("\n\n")[0]
    assert len(re.findall(r"^  \w", columns, re.M)) == 4
