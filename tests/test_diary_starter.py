"""Days and choices (core.diary, ui.households) of a whole model: the MTC starter, on the slice of its region that is checked in
(tests/data/mtc). It has what the small project of day_project.py has not: skims by period of the day, stops on the way, children
who are brought to school, and more than thirty models of every kind."""

import json
from collections import Counter, defaultdict
from pathlib import Path

import pytest

import choicegraph
from choicegraph.cli import main as cli
from choicegraph.core.diary import space
from choicegraph.core.diary.day import read
from choicegraph.core.diary.finding import Finder
from choicegraph.core.diary.opened import OpenRun
from choicegraph.ui.dashboard import Dashboard
from choicegraph.ui.households import Households, ask
from choicegraph.ui.words import plain_name
from choicegraph.ui.workspace import Workspace
from day_project import chosen_by, unlike, untrue, wrong_with
from mtcdata import copy_slice, copy_starter

pytestmark = [pytest.mark.slow, pytest.mark.xdist_group("diary starter")]  # they share a run of the starter

# people whom the last shadow prices moved choose on draws of their own, and an hour that was left over was not drawn at all
PRICED, NO_DRAWS = {"workplace_location", "school_location"}, {"trip_scheduling"}


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    """A run of the starter whose random draws can be made again (`method: eet`), to tell what would have changed a choice."""
    here = tmp_path_factory.mktemp("starter")
    project, data = copy_starter(here / "mtc"), copy_slice(here / "data")
    settings = (project / "project.yaml").read_text(encoding="utf-8")
    assert "method: monte_carlo" in settings
    (project / "project.yaml").write_text(settings.replace("method: monte_carlo", "method: eet"), encoding="utf-8")
    assert cli(["run", str(project), "--inputs-dir", str(data), "--no-compile"]) in (0, None)
    return project / "runs" / "base"


@pytest.fixture(scope="module")
def run(folder) -> OpenRun:
    return OpenRun(folder)


def made(run: OpenRun) -> dict[int, Counter]:
    """household -> how many choices it made of each model."""
    out, finder = defaultdict[int, Counter](Counter), Finder(run)
    for model, info in run.project.log.models.items():
        keys = run.project.log.choices(model, columns=["key"]).unique("key")["key"]
        for household in finder._roots(info.chooser, keys)["household"]:
            out[household][model] += 1
    return out


def test_the_days_of_a_whole_model_hold_together(run, folder):
    """And a household that is read alone is the one of the run that is loaded whole, by the minutes of its trips too."""
    whole = choicegraph.load(folder).view("trips", {"minutes", "uses_car"})
    trips = {row["trip_id"]: row for row in whole.iter_rows(named=True)}
    homes = run.columns.stored("households", "household_id")
    assert homes is not None and homes.len() == 200
    rides = defaultdict[tuple, set](set)
    for household in homes.sort()[::5]:
        day = read(run, run.household(household))
        assert wrong_with(day) == [] and day.notes == [] and len(day.stays) == len(day.people) >= 1
        assert day.out is not None or not day.trips
        for trip in day.trips.values():
            same = trips[trip.id]
            assert trip.minutes == pytest.approx(same["minutes"]) and trip.uses_car == same["uses_car"]
            assert trip.mode == same["trip_mode"] and trip.clock == same["depart"] and trip.who
            if same["escort_participants"]:  # the driver and the children are at one place at one minute
                rides[same["bundle"], same["escort_participants"], same["destination"]].add(trip.at)
    assert rides and all(len(minutes) == 1 for minutes in rides.values())


def test_every_model_is_worked_out_again_from_the_rows_of_one_household(run):
    """Household after household, until each model has given the chance again that the run logged, with the draws that the run
    made and the truth of what would have changed it. Whatever is not as the run had it says so."""
    households, left, turned = made(run), set(run.project.log.models), set[str]()
    assert len(left) > 30
    said: list[str] = []
    while left:  # the household that has the most models to add for the choices that it takes
        household = max(households, key=lambda h: len(households[h].keys() & left) / households[h].total())
        del households[household]
        part = run.household(household)
        run.lend_skims(part)
        for c in chosen_by(run, household)[1]:
            try:
                wrong = unlike(part, c)
            except space.CANNOT as exc:
                said.append(f"{c.model}: {exc}")
                continue
            if c.model in PRICED and wrong and "shadow prices" in wrong[0] or c.model in NO_DRAWS and not c.chance:
                said += wrong
                continue
            assert wrong == []
            left.discard(c.model)
            if c.model not in turned | NO_DRAWS:
                turned.add(c.model)
                assert untrue(part, c) == []
    assert len(said) < 15, said


def test_a_child_who_is_taken_to_school_says_that_an_adult_took_them(run, folder):
    """Of each choice that a later step changed, one step of the starter can have done it, and the panel says why."""
    screen, by = Households(Dashboard(Workspace(folder.parents[1]))), defaultdict[str, set[str]](set)
    bundles = run.columns.stored("escort_bundles", "household")
    assert bundles is not None and bundles.len()
    for household in bundles.unique().sort():
        for c in chosen_by(run, household)[1]:
            if c.now:
                by[c.model] |= {*c.by} if len(c.by) == 1 else {"several"}
        for c in plain(screen, "household", id=household)["choices"]:
            if c["now"] and c["model"] in ("tour_mode_choice", "trip_mode_choice"):
                assert c["now"]["why"] == "An adult of the home took the child, who goes the way the adult does."
    assert by["tour_mode_choice"] == {"school_escort_tour_modes"} and by["stop_frequency"] == {"school_escort_trips"}
    assert by["trip_mode_choice"] <= {"school_escort_trip_modes"} and "several" not in set().union(*by.values())


def plain(screen: Households, route: str, **query: object) -> dict:
    said = ask(screen, route, {"run": "base", **{name: str(value) for name, value in query.items()}})
    return json.loads(json.dumps(said, allow_nan=False))


def test_the_screen_shows_every_choice_of_a_family(run, folder):
    """Of the household with the most models: each has a question in words, a stage and a kind, and opens."""
    screen, households = Households(Dashboard(Workspace(folder.parents[1]))), made(run)
    listed = plain(screen, "households")
    assert listed["of"] > 100 and all(row["rare"] for row in listed["rows"])
    family = max(households, key=lambda h: len(households[h]))
    said = plain(screen, "household", id=family)
    assert said["timed"] and said["notes"] == [] and len(said["people"]) > 1
    models = {c["model"]: c for c in said["choices"]}
    assert len(models) > 25 and {c["kind"] for c in models.values()} == {"where", "when", "how", "what"}
    for c in models.values():
        assert c["title"] != plain_name(c["model"]) and c["sentence"] and c["stage"] and c["took"], c["model"]
        its = plain(screen, "choice", id=family, choice=c["id"])
        assert its["why"] or its["options"]["says"][its["options"]["took"]] == c["took"]
        known = its["options"]["parts"] + its["reach"] if its["options"] else []
        assert not [part["says"] for part in known if "_" in part["says"].split()[0]]  # a coefficient's own name
    facts = {fact["name"]: fact["says"] for fact in said["facts"] + said["people"][0]["facts"]}
    assert facts["hhsize"] == "People in the household" and facts["age"] == "Age"
    assert not {"auto_ownership", "cdap_activity"} & facts.keys()  # those stand among the choices
