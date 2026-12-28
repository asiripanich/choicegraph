"""What a choice was made from (core.diary.space): every option again, with its chance, the parts of its utility and its random
draw, worked out from the rows of one household; and what would have changed the choice."""

import math
import shutil
import sys
from pathlib import Path

import polars as pl
import pytest

import allocation_project
import cdap_project
import choicegraph
import day_project
import departures_project
import fleet_project
import od_project
from choicegraph.core.diary import space
from choicegraph.core.diary.choices import WHEN
from choicegraph.core.diary.opened import OpenRun
from choicegraph.core.diary.options import Options
from choicegraph.core.project import Project
from choicegraph.core.saved.asked import Asked
from choicegraph.errors import DataError, SpecError
from day_project import AT_HOME, FAMILY, MADE_UP, ONE_HOUR, TWO_TOURS, another, chosen_by, unlike, untrue
from projects import rewrite


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    return day_project.run(day_project.make(tmp_path_factory.mktemp("space") / "project"))


@pytest.fixture(scope="module")
def run(folder) -> OpenRun:
    return OpenRun(folder)


def lent(run: OpenRun, household: int) -> Project:
    """The rows of a household, with the skims that its models read."""
    part = run.household(household)
    run.lend_skims(part)
    return part


def minutes(a: int, b: int) -> float:
    """From one zone to another, by the skims of the project."""
    x, y = [0, 2, 2, 4, -3, 9], [3, 0, -4, 0.5, 0, 9]
    far = math.hypot(x[a - 11] - x[b - 11], y[a - 11] - y[b - 11])
    return 10 + 2 * far if far else 4.0


# --------------------------------------------------------------------------- the options of a choice
@pytest.mark.parametrize("household", [FAMILY, ONE_HOUR, TWO_TOURS, MADE_UP, MADE_UP + 26])
def test_every_choice_is_worked_out_again_as_the_run_made_it(run, household):
    """The chance of the choice log, for tours that choose in rounds too; the highest utility and draw together won."""
    part = lent(run, household)
    _, chosen = chosen_by(run, household)
    assert chosen and [why for c in chosen for why in unlike(part, c)] == []
    assert all(space.read(part, c.model, c.key).draw is not None for c in chosen)


def test_the_chances_and_the_parts_of_a_mode(run):
    its = space.read(lent(run, MADE_UP + 3), "trip_mode_choice", 103101)  # from zone 12 to zone 16
    way = minutes(12, 16)
    utility = {0: -0.06 * way, 1: -0.5, 2: -0.4 - 0.02 * way}  # on foot, by car, by bus
    total = sum(math.exp(u) for u in utility.values())
    assert dict(zip(its.options, its.utility)) == pytest.approx(utility)
    assert dict(zip(its.options, its.chance)) == pytest.approx({k: math.exp(u) / total for k, u in utility.items()})
    parts = {label: dict(zip(its.options, adds)) for label, adds in its.parts.items()}
    assert parts["the way"] == pytest.approx({0: -0.06 * way, 1: 0, 2: -0.02 * way})
    assert parts["car"] == pytest.approx({0: 0, 1: -0.5, 2: 0}) and parts["bus"] == pytest.approx({0: 0, 1: 0, 2: -0.4})


def test_the_chances_of_modes_in_a_nest(run):
    its = space.read(lent(run, FAMILY), "tour_mode_choice", 710)
    motor = [math.exp(u / 0.6) for u in (1.0, 0.2)]  # by car and by bus are alike, 0.6
    inside = math.exp(0.6 * math.log(sum(motor)))
    expected = {0: 1 / (1 + inside), 1: inside / (1 + inside) * motor[0] / sum(motor)}
    expected[2] = 1 - sum(expected.values())
    assert dict(zip(its.options, its.chance)) == pytest.approx(expected, abs=1e-6)


def test_every_zone_beside_the_few_that_the_run_drew(run):
    """A workplace is chosen among a sample of the zones; `every_zone` has all six, each by its jobs and the way there."""
    part = lent(run, MADE_UP + 3)
    drawn, every = (space.read(part, "workplace_location", 1031, all_) for all_ in (False, True))
    jobs = dict(zip(range(11, 17), [100, 2000, 300, 800, 50, 10]))
    pull = {zone: n * math.exp(-0.05 * minutes(12, zone)) for zone, n in jobs.items()}
    total = sum(pull.values())
    assert dict(zip(every.options, every.chance)) == pytest.approx(
        {zone: p / total for zone, p in pull.items()}, abs=1e-6
    )
    assert every.chance == sorted(every.chance, reverse=True) and every.draw is None and every.notes == []
    assert set(drawn.options) < set(every.options) and len(drawn.options) <= 3
    assert every.options[every.took] == drawn.options[drawn.took]
    assert "sample correction" in {label.lower() for label in drawn.parts} - {label.lower() for label in every.parts}


def test_the_second_tour_of_a_day_chooses_among_the_hours_that_the_first_left(run):
    part, options = lent(run, MADE_UP + 15), Options(run)
    first = next(c.took for c in chosen_by(run, MADE_UP + 15)[1] if c.key == 11510 and c.kind == WHEN)
    assert first.hours is not None
    its, (leaves, back) = space.read(part, "tour_scheduling", 11511), first.hours
    left = {(a, b) for a in range(5, 24) for b in range(a, 24) if b <= leaves or a >= back}
    assert {options.of("tour_scheduling", option).hours for option in its.options} == left and 0 < len(left) < 190


def test_an_option_of_a_nested_logit_knows_its_nest(run):
    assert Options(run).nests == {"CAR": ["MOTOR"], "BUS": ["MOTOR"]}


def test_which_models_draw_a_sample_of_the_zones(run):
    options = Options(run)
    draws = {model for model in run.project.log.models if space.draws_zones(run, options, model)}
    assert draws == {"workplace_location"}


# --------------------------------------------------------------------------- what would have changed it
@pytest.mark.parametrize("household", [FAMILY, TWO_TOURS, AT_HOME, MADE_UP + 13])
@pytest.mark.slow
def test_a_turn_changes_the_choice_and_nothing_nearer_does(run, household):
    part = lent(run, household)
    for c in chosen_by(run, household)[1]:
        assert untrue(part, c) == []
        moved, still = space.turns(part, c.model, c.key)
        named = {turn.part for turn in moved} | set(still)
        # a constant and a yes or no are no amounts, which could be more or less
        assert set(space.read(part, c.model, c.key).parts) - named <= {"car", "bus", "early", "sample correction"}


def test_a_turn_is_of_the_whole_part_that_is_shown(folder):
    """Also where its label takes in a constant, beside the minutes."""
    run = OpenRun(another(folder, "mixed", **{"models/trip_mode_choice": ("[walk, wait]", "[walk, wait, bus]")}))
    for household in (MADE_UP, MADE_UP + 9):
        part = lent(run, household)
        for c in chosen_by(run, household)[1]:
            assert c.model != "trip_mode_choice" or untrue(part, c) == []


def test_parts_with_the_same_words_turn_together(run):
    """The page has one bar for them: here a constant is in it too, beside the minutes."""
    words = {"the way": "getting there", "bus": "getting there", "income": "money", "what is in reach": "money"}
    apart, says = 0, lambda label: words.get(label, label)
    part = lent(run, MADE_UP + 13)
    for c in chosen_by(run, MADE_UP + 13)[1]:
        if c.model in ("trip_mode_choice", "auto_ownership"):
            assert untrue(part, c, says) == []
            (moved, still), (alone, _) = (space.turns(part, c.model, c.key, says=how) for how in (says, str))
            assert not ({turn.part for turn in moved} | set(still)) & words.keys()
            apart += [turn.times for turn in moved] != [turn.times for turn in alone]
    assert apart  # it is not the same as turning each by itself


def test_a_run_without_draws_can_not_tell_what_would_have_changed_a_choice(tmp_path):
    root = day_project.make(tmp_path / "project", project="method: monte_carlo\n")
    run = OpenRun(day_project.run(root))
    part = lent(run, FAMILY)
    _, chosen = chosen_by(run, FAMILY)
    assert [why for c in chosen for why in unlike(part, c)] == []
    assert space.read(part, "tour_mode_choice", 710).draw is None
    with pytest.raises(SpecError, match="the run kept no random draws to choose again with"):
        space.turns(part, "tour_mode_choice", 710)


# --------------------------------------------------------------------------- what a model knows of a zone
def test_what_a_model_knows_of_the_zone_one_lives_in(run, folder):
    options, part = Options(run), run.household(MADE_UP + 3)
    known = space.zones_read(run, part, options, "auto_ownership", MADE_UP + 3)
    expected = [space.Known("access", 12, 1, [1.0, 3.0, 1.5, 2.0, 0.5, 0.0])]
    assert known == expected
    for model, key in (("workplace_location", 1031), ("tour_mode_choice", 10310), ("trip_mode_choice", 103101)):
        assert space.zones_read(run, part, options, model, key) == [], (
            model
        )  # the zones are its options, or not read at all
    # the same column, by a formula of the model's own
    edits = (
        "od: {orig: chooser.home_zone}\n",
        "prepare: {derived: {reach: home_zone.access}}\n",
        "orig.access",
        "chooser.reach",
    )
    other = OpenRun(another(folder, "prepared", **{"models/auto_ownership": edits}))
    known = space.zones_read(other, other.household(MADE_UP + 3), Options(other), "auto_ownership", MADE_UP + 3)
    assert known == expected


# --------------------------------------------------------------------------- models of other kinds
@pytest.mark.parametrize("small, models", [(cdap_project, 1), (allocation_project, 3), (fleet_project, 4)])
def test_people_who_choose_together_and_cars_that_are_shared_out(tmp_path, small, models):
    """A day's pattern of a whole household, which vehicle a tour takes at each number of people in it, and vehicles that are
    chosen one after the other."""
    run = OpenRun(day_project.run(small.make(tmp_path / "project")))
    seen, homes = set[str](), run.columns.stored("households", "household_id")
    assert homes is not None
    for household in homes.to_list()[:6]:
        part = lent(run, household)
        for c in chosen_by(run, household)[1]:
            assert unlike(part, c) == []
            seen.add(c.model)
    assert seen == set(run.project.log.models) and len(seen) == models


def test_a_model_that_can_not_be_called_again_says_so(tmp_path):
    run = OpenRun(day_project.run(od_project.make(tmp_path / "project")))
    part = run.household(1)
    with pytest.raises(space.CANNOT, match="cannot be called on its own yet"):
        space.read(part, "tour_od_choice", 1)


def test_a_number_that_is_counted_over_all_households_can_not_be_had_from_one(folder):
    """How many live in a zone, say: the rows of one household give another number, and other chances."""
    counted = (
        "access: {description: how much there is in reach}",
        "access: {}\n    derived: {living_here: count(all)}",
    )
    lives = ("{home_zone: {to: zones, missing: ok}}", "{home_zone: {to: zones, missing: ok, back: all}}")
    reads = {"models/auto_ownership": ("orig.access", "orig.living_here")}
    part = lent(OpenRun(another(folder, "counted", entities=(*counted, *lives), **reads)), MADE_UP + 3)
    with pytest.raises(DataError, match="it reads zones.living_here, which counts rows of every household"):
        space.read(part, "auto_ownership", MADE_UP + 3)


def test_a_tour_whose_round_is_blank_says_so(folder):
    """The hours of the day are chosen in rounds, for the first tour of a person and then for the second."""
    run = another(folder, "blank")
    rewrite(
        run / "state" / "world" / "entity" / "tours.parquet",
        lambda rows: rows.with_columns(tour_num=pl.lit(None, rows["tour_num"].dtype)),
    )
    with pytest.raises(DataError, match="tour_scheduling: the tour_num of this row is blank"):
        space.read(lent(OpenRun(run), FAMILY), "tour_scheduling", 710)


def test_options_that_do_not_add_up_to_all_say_why(tmp_path):
    """The rest is the chance that a trip finds no hour that suits it, and is drawn again."""
    project = choicegraph.load(day_project.run(departures_project.make(tmp_path / "project")))
    name, short = "trip_scheduling", []
    choices = project.log.choices(name).select("key", "option", "prob", "weight", "margin")
    for one in choices.iter_slices(1):
        found, notes = Asked(project, name, project.log._names(name), one, None, sample="run").weigh(one, rivals=None)
        short.append(1 - found.places["prob"].sum() > 0.001)
        assert len(notes) == short[-1] and all("again" in note for note in notes)
    assert 0 < sum(short) < len(short)


def test_a_choice_that_the_run_did_not_make(run):
    part = lent(run, FAMILY)
    with pytest.raises(DataError, match="trip_mode_choice: the run has no choice of 103101"):
        space.read(part, "trip_mode_choice", 103101)  # of another household
    with pytest.raises(DataError, match="no_model: the run has no choice of 7"):
        space.read(part, "no_model", 7)


# --------------------------------------------------------------------------- a run whose inputs are others by now
def moved(folder: Path, name: str) -> OpenRun:
    """A copy of the run in which person 1031 works in a zone that was not among those drawn for them. Shadow prices that are
    found by simulation do so: they move some people again, on draws of their own, which the run does not keep."""
    drawn = space.read(lent(OpenRun(folder), MADE_UP + 3), "workplace_location", 1031).options
    other = next(zone for zone in range(11, 17) if zone not in drawn)
    run, option = another(folder, name), pl.when(pl.col("key") == 1031).then(other).otherwise(pl.col("option"))
    log = run / "state" / "log" / "choices" / "iteration=0" / "model=workplace_location" / "part.parquet"
    rewrite(log, lambda rows: rows.with_columns(option.cast(rows["option"].dtype).alias("option")))
    return OpenRun(run)


def test_a_zone_that_is_not_among_those_drawn_again(folder):
    run = moved(folder, "moved")
    part = lent(run, MADE_UP + 3)
    with pytest.raises(DataError, match="workplace_location: this choice cannot be made again from what the run saved"):
        space.read(part, "workplace_location", 1031)
    with pytest.raises(space.CANNOT):
        space.turns(part, "workplace_location", 1031)
    assert len(space.read(part, "workplace_location", 1031, every_zone=True).options) == 6


def test_shadow_prices_that_the_run_did_not_keep_are_the_reason(folder):
    run = moved(folder, "priced")
    prices = run.folder / "state" / "shadow_prices"
    prices.mkdir(exist_ok=True)
    pl.DataFrame({"method": ["simulation"]}).write_parquet(prices / "workplace_location.parquet")
    with pytest.raises(DataError, match="shadow prices"):
        space.read(lent(run, MADE_UP + 3), "workplace_location", 1031)


def test_other_coefficients_give_another_chance_and_a_note(folder):
    path = another(folder, "slower") / "config" / "packages" / "travel" / "models" / "trip_mode_choice.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("walk,*,-0.06", "walk,*,-0.09"), encoding="utf-8")
    run = OpenRun(path.parents[4])
    part = lent(run, MADE_UP + 3)
    its = space.read(part, "trip_mode_choice", 103101)
    logged = next(c.chance for c in chosen_by(run, MADE_UP + 3)[1] if c.key == 103101)
    assert abs(its.chance[its.took] - logged) > 0.01 and its.draw is None
    assert len(its.notes) == 1 and "not the chance here" in its.notes[0]
    with pytest.raises(space.CANNOT, match="the random draws of this choice cannot be made again"):
        space.turns(part, "trip_mode_choice", 103101)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not let go of the skims while they are open")
def test_skims_that_are_gone_or_others_and_back(tmp_path):
    root = day_project.make(tmp_path / "project")
    here, away = root / "inputs" / "skims", root / "inputs" / "away"
    run, notes = OpenRun(day_project.run(root)), list[str]()
    here.rename(away)
    part = run.household(FAMILY)
    with pytest.raises(DataError, match="the skims that this run read are not there"):
        run.lend_skims(part)
    assert "minutes" not in run.rows(part, "trips", ("minutes",), notes).columns
    assert len(notes) == 1 and notes[0].startswith("trips: no minutes: the skims that this run read are not there")
    day, chosen = chosen_by(run, FAMILY)
    assert day_project.wrong_with(day) == [] and len(chosen) > 10
    assert {trip.minutes for trip in day.trips.values()} == {None} and len(day.notes) == 1
    assert day.trips[7101].uses_car is True  # only what reads the skims is not known
    day_project.skims(root, faster=2.0)
    with pytest.raises(DataError, match="the skims changed after this run"):
        run.lend_skims(part)
    shutil.rmtree(here)
    away.rename(here)
    run.lend_skims(part)
    assert [why for c in chosen for why in unlike(part, c)] == []
    assert chosen_by(run, FAMILY)[0].trips[7101].minutes == pytest.approx(minutes(11, 12))
