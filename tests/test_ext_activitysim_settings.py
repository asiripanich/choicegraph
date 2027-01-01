"""The settings under a kind's with: check reports a wrong one, naming the model and the kind, before any run."""

import re

import pytest

import allocation_project as allocation
import choicegraph
import departures_project as departures
import generation_project as generation
import household_cars_project as cars
import leg_departures_project as leg_departures
import od_project as od
import participation_project as participation
import pnr_capacity_project as pnr
import shadow_project as location
import stops_project as stops
from choicegraph.core.check.graph import describe
from choicegraph.errors import SpecError

GEN = generation.WITH[:-1]  # the closing brace left off, for one setting more
SLOTS = "slots: {tour_type: {columns: %s, values: {1: work}}}"
GOING = "{participate: participate, max_iterations: 5"
LOTS = "{pnr: {modes: [PNR], spaces: pnr_spaces, full: pnr_lot_full"


def _gen(old: str, new: str) -> str:
    """The generation settings with one part written another way."""
    assert old in generation.WITH
    return generation.WITH.replace(old, new)


def test_check_reports_a_wrong_setting(tmp_path):
    rows = [
        (allocation, "{prefix: x}", "with: takes levels .*; missing: levels"),
        (allocation, "{levels: [1], bogus: 1}", "unknown: bogus"),
        (allocation, "{levels: 1}", "with: levels: lists the occupancy levels"),
        (allocation, "{levels: [1], keep: age}", "with: keep: lists vehicles columns"),
        (allocation, "{levels: [1, 2], column: ocup}", "the block makes no 'ocup'; did you mean 'occup'"),
        (departures, "{first: 8}", "with: takes first_hour .*; unknown: first"),
        (departures, "{first_hour: soon}", "with: first_hour: is a whole number"),
        (departures, "{relative: 1}", "with: relative: is true or false"),
        (participation, "{participate: participate}", "missing: max_iterations"),
        (participation, "{participate: going, max_iterations: 5}", "'going' is not an alternative"),
        (participation, GOING + ", force: 1}", "with: force: is true or false"),
        (allocation, "{levels: [1, 0]}", "with: levels: lists the occupancy levels"),
        (allocation, "{levels: [1], prefix: [x]}", "with: prefix: is one name"),
        (od, "{origins: [poe], home: home_zone}", "with: origins: is one name"),
        (od, "{home: home_zone}", "with: takes origins .*; missing: origins"),
        (od, "{origins: poe, origin: person}", "origin: 'person' must name a tours link to zones"),
        (od, "{origins: poe, home: nope}", "home: 'nope' must name a households link to zones"),
        (stops, "{round: trip_num}", "with: takes round .*; missing: leg, next"),
        (stops, stops.STEP.replace("next: origin", "next: tour"), "'tour' is not a link of trips"),
        (stops, stops.STEP.replace("trip_num", "[trip_num]"), "with: round: is one name"),
        (stops, stops.STEP.replace("[tour, outbound]", "[]"), "with: leg: is a name or a list of names"),
        (location, "{logsum_as: [x]}", "with: logsum_as: is one name"),
        (generation, "{makes: tours}", "with: needs .'link', 'columns', 'types"),
        (generation, GEN + ", nope: 1}", "unknown with: keys .'nope'"),
        (generation, GEN + ", add: -1}", "add: is a whole number"),
        (generation, GEN + ", add: true}", "add: is a whole number"),
        (generation, _gen("makes: tours", "makes: [tours]"), "makes: is one name"),
        (generation, _gen("{tour_category: mandatory}", "{tour_category: [1]}"), "set: tour_category: is one value"),
        (generation, GEN + ", extend: {probs: x.csv}}", "extend: needs probs: .* and by:"),
        (generation, GEN + ", extend: {probs: x.csv, by: worker}}", "extend: needs probs: .* and by: .a list"),
        (generation, GEN + ", extend: {probs: x.csv, by: [worker]}}", "extend: probs file x.csv is not in the package"),
        (generation, GEN + ", links: {nope: {work: worker}}}", "links: 'nope' is not a link to one row from tours"),
        (generation, GEN + ", links: {person: {play: worker}}}", "links: person: play: worker needs a type"),
        (generation, GEN + ", last: {nope: {work: worker}}}", "last: 'nope' is not a column of tours"),
        (generation, _gen("num: tour_num", "num: tour_nmu"), "columns: num: 'tour_nmu' is not a column of tours"),
        (generation, _gen("num: tour_num", "num: 3"), "columns: num: is one name, not 3"),
        (generation, _gen("tour_category: ", "tour_categry: "), "set: 'tour_categry' is not a column of tours"),
        (generation, _gen("{tour_category: mandatory}", "3"), "set: maps columns of the new rows to their values"),
        (generation, _gen("types: [work, school]", "types: [work, work]"), "types: lists each count column once"),
        (generation, _gen("types: [work, school]", SLOTS % "work"), "slots: tour_type: needs columns: .one per slot"),
        (generation, GEN + ", type_values: {work: 1}}", "type_values:"),
        (generation, GEN + ", order: [work]}", "order: lists every one of types"),
        (generation, GEN + ", last: {weight: {work: worker}}}", "last: 'weight' is not a column of tours"),
        (generation, _gen("makes: tours", "makes: tour"), "makes 'tour', which is not a declared"),
        (generation, _gen("link: person", "link: nobody"), "link must name a link from tours"),
        (generation, _gen("counts: mtf_alts", "counts: alts"), "counts table alts is not declared"),
    ]
    for i, (tests, with_, says) in enumerate(rows):
        _reports(tests.make(tmp_path / str(i), with_=with_), says)


def test_check_reports_a_wrong_park_and_ride_setting(tmp_path):
    rows = [
        ("{other: 1}", "with: takes pnr: .* or cars: .*; unknown: other"),
        ("{pnr: {modes: [PNR]}}", "pnr: needs modes, spaces and full"),
        (LOTS.replace("[PNR]", "[PRN]") + "}}", "pnr: modes: 'PRN' is not one of .*; did you mean 'PNR'"),
        (LOTS.replace("[PNR]", "PNR") + "}}", "pnr: modes: lists the park and ride modes"),
        (LOTS + ", resample: soon}}", "pnr.resample is latest or random"),
        (LOTS + ", tolerance: high}}", "pnr.tolerance is a number"),
    ]
    for i, (with_, says) in enumerate(rows):
        _reports(pnr.make(tmp_path / str(i), with_), says)


def test_check_reports_a_wrong_setting_of_shared_cars(tmp_path):
    rows = [
        ("{cars: [DRIVE]}", "with: takes cars: {modes: .*}, not cars: .'DRIVE'"),
        ("{cars: {mode: [DRIVE]}}", "with: takes cars: {modes: .*; unknown: mode; missing: modes"),
        ("{cars: {modes: []}}", "with: cars: modes: is a name or a list of names"),
        ("{cars: {modes: [DRVE]}}", "with: cars: modes: 'DRVE' is not one of .*; did you mean 'DRIVE'"),
        ("{cars: {modes: [DRIVE], owned: [cars]}}", "with: cars: owned: is one name"),
        ("{cars: {modes: [DRIVE]}, pnr: {}}", "with: pnr: and cars: do not work together yet"),
    ]
    for i, (with_, says) in enumerate(rows):
        _reports(cars.make(tmp_path / str(i), with_), says)


def test_check_reports_a_model_that_can_not_share_the_cars(tmp_path):
    never = (
        "with: cars: the model never reads chooser.car_available; write it in the availability: of each of its modes"
    )
    rows = [
        ({"project": "seed: 1\nmethod: monte_carlo\n"}, "with: cars: .* needs method: eet in project.yaml"),
        ({"mode": cars.MODE.replace("chooser.car_available and ", "")}, never),
        ({"mode": cars.OF_ITS_OWN}, never),  # its own hides the one that says whether a car is left
    ]
    for i, (made, says) in enumerate(rows):
        _reports(cars.make(tmp_path / str(i), **made), says)


def test_check_reports_settings_of_a_kind_that_takes_none(tmp_path):
    root = leg_departures.make(tmp_path)
    package = root / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("    as: depart\n", "    as: depart\n    with: {hours: 1}\n"))
    _reports(root, "takes no with:; unknown: hours")


def test_a_column_that_nothing_makes_is_named_by_check_and_by_the_run(tmp_path):
    lacks = "mandatory_tour_frequency: the mtf_alts table lacks columns .'%s'"
    for i, (tests, with_, column, says) in enumerate(
        [
            (generation, _gen("[work, school]", "[work, scool]"), "mtf_alts.scool", lacks % "scool"),
            (generation, _gen("types: [work, school]", SLOTS % "[wrk]"), "mtf_alts.wrk", lacks % "wrk"),
            (generation, GEN + ", last: {label: {work: age}}}", "persons.age", "needs a type in types: and a column"),
            (
                pnr,
                LOTS.replace("pnr_spaces", "lots") + "}}",
                "zones.lots",
                "pnr: names 'lots', which is not a zones column",
            ),
            (
                cars,
                "{cars: {modes: DRIVE, owned: vans}}",
                "households.vans",
                "owned: 'vans' is not a households column",
            ),
        ]
    ):
        root = tests.make(tmp_path / str(i), with_)
        (problem,) = describe(root).problems
        table = column.partition(".")[0]
        assert f"with: names {column}, which {table} does not declare and no step makes" in problem
        with pytest.raises(SpecError, match=says):
            choicegraph.open(root).simulate()


def test_a_wrong_setting_under_steps_is_placed_there(tmp_path):
    root = generation.make(tmp_path)
    with (root / "project.yaml").open("a") as f:
        f.write("steps:\n  mtf: {with: {add: -1}}\n")
    line = (root / "project.yaml").read_text().count("\n")
    (problem,) = describe(root).problems
    assert "add: is a whole number" in problem
    assert (problem.file, problem.line) == (str(root / "project.yaml"), line)
    with pytest.raises(SpecError, match=f"project.yaml:{line}: mandatory_tour_frequency .*: add: is a whole number"):
        choicegraph.open(root).simulate()


@pytest.mark.parametrize(
    "above, both",
    [("{description: mine}", False), ("{with: {set: {tour_category: x}}}", True)],
)
def test_a_wrong_setting_of_a_parent_is_not_placed_in_a_child_that_is_right(tmp_path, above, both):
    base = generation.make(tmp_path / "base")
    with (base / "project.yaml").open("a") as f:
        f.write("steps:\n  mtf: {with: {add: -1}}\n")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text(f"extends: ../base\nsteps:\n  mtf: {above}\n")
    at, package = f"{base / 'project.yaml'}:5", f"{base / 'packages' / 'travel' / 'package.yaml'}:3"
    end = f"({package} gives it settings too)"  # the step has a with: there as well
    if both:
        at, end = f"{child / 'project.yaml'}:3", f"({at} and {package} give it settings too)"
    (problem,) = describe(child).problems
    with pytest.raises(SpecError) as error:
        choicegraph.open(child).simulate()
    for said in (problem, str(error.value)):
        assert said.startswith(f"{at}: ") and said.endswith(f"0 or more, not -1 {end}")
    assert f"{problem.file}:{problem.line}" == at


def _reports(root, says: str) -> None:
    problems = describe(root).problems
    assert len(problems) == 1, (says, problems)
    assert problems[0].count("(kind activitysim.") == 1, problems
    assert re.search(says, problems[0]), (says, problems)
