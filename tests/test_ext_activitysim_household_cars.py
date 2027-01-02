"""tour_mode_choice whose households share their cars (kind activitysim.mode with cars:): no car is in two places at once, and
the tours that have them are those that gain the most together."""

import re
import warnings

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from blockdata import assert_same_choices, check_same_run, in_blocks, whole_run
from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.estimation import estimation_file
from choicegraph.errors import DataError, SpecError
from choicegraph.extensions.activitysim.tour_cars import number_cars, share_cars
from choicegraph.testing import LOG_DIGITS
from household_cars_project import CARS, MODE, OF_ITS_OWN, SOME, STEP, fits, make, most, run, some_homes, tours_of
from surveydata import ask, bundle_of, survey_of, tables_of

TAKES = pl.col("tour_mode").is_in(["DRIVE", "PARK"])


@pytest.fixture(scope="module")
def ran(tmp_path_factory) -> choicegraph.Project:
    return run(make(tmp_path_factory.mktemp("cars")))


def with_cars(cg: choicegraph.Project) -> pl.DataFrame:
    """The tours, with how many cars their home owns."""
    return tours_of(cg).join(cg.view("households").select(home="household_id", owned="auto_ownership"), on="home")


# --------------------------------------------------------------------------- who gets a car
def test_the_tours_that_share_the_cars_gain_the_most_of_every_way():
    homes = some_homes(150, tours=7)
    rows = sorted((h, *tour, cars) for h, (cars, tours) in enumerate(homes) for tour in tours)
    home, leave, back, worth, cars = (np.array(column) for column in zip(*rows))
    got = share_cars(home, cars, leave, back, worth)
    which = np.zeros(home.size, int)
    which[got] = number_cars(home[got], cars[got], leave[got], back[got])
    assert ((which > 0) == got).all() and (which <= cars).all()  # there is a car for each of them
    all_of_them = number_cars(home, cars, leave, back)
    for h, (owned, tours) in enumerate(homes):
        its = home == h
        assert worth[its & got].sum() == pytest.approx(most((owned, tours)))
        for car in range(1, owned + 1):
            assert fits(1, [rows[i][1:3] for i in np.flatnonzero(its & (which == car))])
        assert (all_of_them[its] > 0).all() == fits(owned, tours)


def test_no_car_is_in_two_places_at_once(ran):
    tours = with_cars(ran)
    out = tours.filter(pl.col("car") > 0)
    for _, its in out.group_by("home", "car"):
        assert fits(1, its.select("start", "end").rows())
    assert out.equals(tours.filter(TAKES)) and out.filter(pl.col("car") > pl.col("owned")).is_empty()
    assert tours.filter(~pl.col("car_available"), pl.col("owned") > 0).height > 50  # that is not for want of a contest


def test_only_the_tours_that_lose_the_car_choose_anything_but_their_first_choice(ran, tmp_path):
    alone = run(make(tmp_path, "{}", mode=OF_ITS_OWN))
    tours = with_cars(ran).with_columns(first=tours_of(alone)["tour_mode"])
    lost = ~pl.col("car_available") & (pl.col("owned") > 0)
    assert tours.filter(~lost, pl.col("tour_mode") != pl.col("first")).is_empty()
    assert set(tours.filter(lost)["first"]) == {"DRIVE", "PARK"} and set(tours.filter(lost)["tour_mode"]) == {"BUS"}


def test_the_cars_are_worth_the_most_to_each_home(tmp_path):
    """Where what a car is worth is all that counts, against every way to share them."""
    tours = tours_of(run(make(tmp_path, sure=1000.0)))
    total = tours.filter(TAKES).group_by("home").agg(pl.col("worth").sum())
    total = dict(total.iter_rows())
    for home, (cars, its) in enumerate(SOME, 1):
        with_a_licence = [tour for k, tour in enumerate(its) if k % 3 < 2]
        assert total.get(home, 0) == pytest.approx(most((cars, with_a_licence)))


def test_a_tour_that_needs_a_car_goes_first_and_two_of_them_are_told(tmp_path):
    needs = 60.0  # no bus goes there
    home = (1, [(7, 12, 5.0), (8, 10, needs)])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        tours = tours_of(run(make(tmp_path / "one", homes=[home])))
    assert tours["car"].to_list() == [0, 1] and tours["tour_mode"][0] == "BUS"
    with pytest.warns(
        UserWarning, match="1 tours can't be made without a car, and find none at home; they keep their mode"
    ):
        tours = tours_of(run(make(tmp_path / "two", homes=[(1, [(7, 12, needs), (8, 10, needs)])])))
    assert sorted(tours["car"]) == [0, 1] and tours.filter(~TAKES).is_empty()


def test_a_tour_from_work_takes_no_part(tmp_path):
    tours = tours_of(run(make(tmp_path, homes=[(1, [(7, 17, 9.0), (12, 13, 9.0, "atwork")])], sure=1000.0)))
    assert tours["car"].to_list() == [1, None] and tours["car_available"].to_list() == [True, None]


@pytest.mark.slow
def test_blocks_share_the_cars_as_one_process_does(tmp_path):
    project = make(tmp_path / "project")
    one, (many, _) = whole_run(project, tmp_path / "one"), in_blocks(project, tmp_path / "many", 3, 2)
    check_same_run(one, many, [("tours", "tour_id")])
    assert_same_choices(one, many)


# --------------------------------------------------------------------------- what stops it
def test_a_mode_that_does_not_ask_whether_a_car_is_there_is_named(tmp_path):
    mode = MODE.replace("PARK: chooser.car_available and", "PARK:")
    with pytest.raises(
        SpecError, match="tours by PARK took a car after the others had them all; write car_available in"
    ):
        run(make(tmp_path, mode=mode))


def test_tours_without_hours_and_cars_that_are_no_number_are_refused(tmp_path):
    with pytest.raises(DataError, match="1 tours have no start or no end, so when they take a car is not known"):
        run(make(tmp_path / "hours", homes=[(1, [(7, 12, 1.0), (8, None, 1.0)])]))
    with pytest.raises(SpecError, match="'auto_ownership' is not a households column with how many cars a home has"):
        run(make(tmp_path / "cars", homes=[("two", [(7, 12, 1.0)])]))


WHEN = """
model: when
unit: tours
coefficients: modes.csv
logsums: {modes: modes.yaml}
prepare: {derived: {licence: person.licence}}
alternatives: [EARLY, LATE]
attributes: {EARLY: {early: 1}}
utilities: [early * p.sure * logsum.modes]
"""


def test_check_names_a_model_that_reads_the_logsum_before_the_cars_are_shared(tmp_path):
    """Whether a car was left is blank then, in tours that the run makes, and it says itself what holds."""
    root = make(tmp_path)
    package = root / "packages/travel"
    (package / "steps.py").write_text("def plan(world):\n    pass\n", encoding="utf-8")
    (package / "models/when.yaml").write_text(WHEN, encoding="utf-8")
    steps = (package / "package.yaml").read_text(encoding="utf-8")
    first = "steps:\n  - {python: steps.plan, reads: [persons], writes: [tours]}\n  - model: models/when.yaml\n"
    (package / "package.yaml").write_text(steps.replace("steps:\n", first), encoding="utf-8")
    assert describe(root).problems == []  # data: may have it
    (root / "project.yaml").write_text("run: [travel]\ninputs: {households: h.csv, persons: p.csv}\n", encoding="utf-8")
    (said,) = [p for p in describe(root).problems if "car_available" in p]
    assert "when: the logsum of modes reads tours.car_available, which tour_mode_choice fills" in said
    own = WHEN.replace("person.licence}", "person.licence, car_available: person.household.auto_ownership > 0}")
    (package / "models/when.yaml").write_text(own, encoding="utf-8")
    assert not any("car_available" in p for p in describe(root).problems)


# --------------------------------------------------------------------------- a call, and a survey
def test_a_call_computes_as_the_run_left_the_cars_and_before_the_run_as_if_one_were_there(ran, tmp_path):
    chances = ran.model("tour_mode_choice").probabilities()
    logged = ran.log.labelled(ran.log.choices("tour_mode_choice")).select("key", "prob", alternative="label")
    both = chances.join(logged, on=["key", "alternative"], suffix="_logged")
    assert both.height == logged.height and (both["prob"] - both["prob_logged"]).abs().max() < LOG_DIGITS
    before = choicegraph.open(make(tmp_path / "before"))
    alone = choicegraph.open(make(tmp_path / "alone", "{}", mode=OF_ITS_OWN))
    assert_frame_equal(*(cg.model("tour_mode_choice").probabilities() for cg in (before, alone)))
    assert before.view("tours")["car_available"].is_null().all()  # the call leaves nothing behind


def surveyed(cg, root, tours: pl.DataFrame, more: str = "", without: tuple[str, ...] = ()) -> estimation_file.Survey:
    """An estimation of the mode of these tours, which a survey saw. without: columns that it declares, and its file lacks."""
    at = survey_of(root, {**tables_of(cg, "households", "persons"), "tours": tours})
    columns = [*(c for c in tours.columns if c not in ("tour_id", "person")), *without]
    declares = f"entities:\n  tours: {{key: tour_id, attrs: [{', '.join(columns)}]}}\n"
    (at / "packages/travel/entities.yaml").write_text(declares, encoding="utf-8")
    ask(root, "survey: ../../survey\nmodels:\n  tour_mode_choice:\n" + more)
    return estimation_file.survey(root, "modes")


def cars_there(root, model: str = "tour_mode_choice") -> dict[int, bool]:
    """Whether a car was there for each tour that the estimation fits a model to."""
    bundle, _ = bundle_of(root, "modes", model)
    return dict(bundle.choosers.select("tour_id", "car_available").iter_rows())


def test_a_survey_need_not_say_whether_a_car_was_left(ran, tmp_path):
    """One was, for a tour that goes by bus, if its home has one beside those that are out meanwhile. This survey saw cars that a
    home does not own: they take none from its tours at other hours."""
    drives = (
        pl.when(pl.col("person") % 10 < 2, pl.col("tour_id") % 3 > 0).then(pl.lit("DRIVE")).otherwise(pl.lit("BUS"))
    )
    tours = with_cars(ran).drop("car", "car_available", "weight").with_columns(tour_mode=drives)
    for name, without in (("declared", ("car_available",)), ("not", ())):  # by the survey's entities.yaml
        surveyed(ran, make(tmp_path / name), tours.drop("home", "owned"), without=without)
    there, kinds = cars_there(tmp_path / "declared"), set()
    assert there == cars_there(tmp_path / "not")
    for its in tours.iter_rows(named=True):
        when = lambda tour: (tour["start"], tour["end"])
        others = tours.filter(pl.col("home") == its["home"], pl.col("tour_id") != its["tour_id"], TAKES).to_dicts()
        meanwhile = [when(tour) for tour in others if not fits(1, [when(its), when(tour)])]
        left = its["owned"] > 0 and (its["tour_mode"] == "DRIVE" or fits(its["owned"], [when(its), *meanwhile]))
        if its["tour_mode"] == "BUS" or left:  # nothing is fitted to one that drove where there is no car
            assert there.pop(its["tour_id"]) == left
        kinds.add((its["tour_mode"], left, len(meanwhile) < len(others)))
    assert there == {} and len(kinds) > 6


def test_what_a_survey_says_of_the_cars_stays(ran, tmp_path):
    tours = with_cars(ran).filter(tour_mode="BUS").drop("car", "weight")  # nobody is out with a car
    says = pl.when(pl.col("tour_id") % 3 > 0).then(pl.col("tour_id") % 3 == 1)  # and nothing of every third
    tours = tours.with_columns(car_available=says)
    surveyed(ran, make(tmp_path), tours.drop("home", "owned"))
    expected = tours.select("tour_id", there=pl.coalesce("car_available", pl.col("owned") > 0))
    assert cars_there(tmp_path) == dict(expected.iter_rows())


@pytest.mark.parametrize("declared", [True, False])
def test_a_later_model_of_an_estimation_reads_whether_a_car_was_left(ran, tmp_path, declared):
    """As that of the tours from work does, which shares the spec. One before the mode choice reads a blank in a run."""
    tours, both = ran.view("tours").drop("car", "car_available", "weight"), "  again: {observed: tours.tour_mode}\n"
    mine, again = STEP.format(with_=CARS), "  - model: models/again.yaml\n"
    for name, steps, problems in (("after", mine + again, 0), ("before", again + mine, 1)):
        root = make(tmp_path / name)
        package = root / "packages/travel"
        spec = MODE.replace("model: tour_mode_choice", "model: again")
        (package / "models/again.yaml").write_text(spec, encoding="utf-8")
        text = (package / "package.yaml").read_text(encoding="utf-8")
        (package / "package.yaml").write_text(text.replace(mine, steps), encoding="utf-8")
        said = surveyed(ran, root, tours, both, ("car_available",) if declared else ()).problems
        assert len(said) == problems, said
    assert re.search("car_available.*tour_mode_choice makes.* in a run,? and the survey must hold", said[0]), said
    there = cars_there(tmp_path / "after")
    assert there == cars_there(tmp_path / "after", "again") and set(there.values()) == {True, False}


# --------------------------------------------------------------------------- calibrating it
def test_a_calibration_goes_by_the_cars_that_the_tours_got(tmp_path, capsys):
    """Those that find none choose again, which the chances of what they wished for don't know."""
    likes = MODE.replace("  - drives * p.sure * chooser.worth", "  - drives * (p.sure * chooser.worth + p.car)")
    root = make(tmp_path, mode=likes, homes=some_homes(1500))
    models, asked = root / "packages/travel/models", root / "calibrations/modes"
    (models / "modes.csv").write_text("name,index,value\nsure,,1\ncar,,0\n", encoding="utf-8")
    summary = "summaries:\n  modes: {from: tours, share_of: tour_mode}\n"
    (models / "summaries.yaml").write_text(summary, encoding="utf-8")
    asked.mkdir(parents=True)
    (asked / "modes.csv").write_text("tour_mode,target\nBUS,0.65\n", encoding="utf-8")
    parameters = "[{rows: {tour_mode_choice: car}, move: [-3, 3]}]"
    text = f"targets: {{modes: {{file: modes.csv, tolerance: 0.002}}}}\nparameters: {parameters}\n"
    (asked / "calibration.yaml").write_text(text, encoding="utf-8")
    assert main(["calibrate", "modes", str(root)]) == 0
    said = "modes follows the run: tour_mode_choice has the tours that find no car at home choose again"
    assert said in " ".join(capsys.readouterr().out.split())
    row = pl.read_csv(root / "runs/modes/calibration/targets.csv").row(0, named=True)
    assert abs(row["saved_run"] - 0.65) <= 0.002 and row["after"] == pytest.approx(row["saved_run"])
