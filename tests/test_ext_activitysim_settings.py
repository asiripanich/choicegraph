"""The settings under a kind's with: lint reports a wrong one, naming the model and the kind, before any run."""

import re

import pytest

import allocation_project as allocation
import choicegraph
import departures_project as departures
import generation_project as generation
import leg_departures_project as leg_departures
import od_project as od
import participation_project as participation
import pnr_capacity_project as pnr
import shadow_project as location
import stops_project as stops
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError

GEN = generation.WITH[:-1]  # the closing brace left off, for one setting more
SLOTS = "slots: {tour_type: {columns: %s, values: {1: work}}}"
GOING = "{participate: participate, max_iterations: 5"
LOTS = "{pnr: {modes: [PNR], spaces: pnr_spaces, full: pnr_lot_full"


def _gen(old: str, new: str) -> str:
    """The generation settings with one part written another way."""
    assert old in generation.WITH
    return generation.WITH.replace(old, new)


@pytest.mark.parametrize(
    "tests, with_, says",
    [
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
        (location, "{other: 1}", "keep: and logsum_as: only; unknown: other"),
        (location, "{keep: {reach: mode}}", "not one of the spec's logsums"),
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
        (generation, GEN + ", last: {weight: {work: worker}}}", "last: 'weight' is not a column of tours"),
        (generation, _gen("makes: tours", "makes: tour"), "makes 'tour', which is not a declared"),
        (generation, _gen("link: person", "link: nobody"), "link must name a link from tours"),
        (generation, _gen("counts: mtf_alts", "counts: alts"), "counts table alts is not declared"),
    ],
    ids=lambda v: None if isinstance(v, str) else f"test_ext_activitysim_{v.__name__.removesuffix('_project')}",
)
def test_lint_reports_a_wrong_setting(tmp_path, tests, with_, says):
    _reports(tests.make(tmp_path, with_=with_), says)


@pytest.mark.parametrize(
    "with_, says",
    [
        ("{other: 1}", "with: takes pnr: .*; unknown: other"),
        ("{pnr: {modes: [PNR]}}", "pnr: needs modes, spaces and full"),
        (LOTS.replace("[PNR]", "[PRN]") + "}}", "pnr: modes: 'PRN' is not one of .*; did you mean 'PNR'"),
        (LOTS.replace("[PNR]", "PNR") + "}}", "pnr: modes: lists the park and ride modes"),
        (LOTS + ", resample: soon}}", "pnr.resample is latest or random"),
        (LOTS + ", tolerance: high}}", "pnr.tolerance is a number"),
    ],
)
def test_lint_reports_a_wrong_park_and_ride_setting(tmp_path, with_, says):
    _reports(pnr.make(tmp_path, with_), says)


@pytest.mark.parametrize(
    "solve, says",
    [
        ("method: fancy", "shadow_pricing.method is one of"),
        ("method: ctramp, tolerance: 1", "shadow_pricing: takes .*; unknown: .'tolerance'"),
        ("method: ctramp, damping: 2", "shadow_pricing.damping must be above 0 and at most 1"),
        ("method: ctramp, balance: ceiling", "balance: ceiling needs method: expected"),
        ("method: expected, tolerance: 0", "shadow_pricing: damping and tolerance must be > 0"),
    ],
)
def test_lint_reports_a_wrong_way_to_find_shadow_prices(tmp_path, solve, says):
    _reports(location.make(tmp_path, solve), says)


def test_lint_reports_settings_of_a_kind_that_takes_none(tmp_path):
    root = leg_departures.make(tmp_path)
    package = root / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("    as: depart\n", "    as: depart\n    with: {hours: 1}\n"))
    _reports(root, "takes no with:; unknown: hours")


@pytest.mark.parametrize(
    "types, wrong", [("types: [work, scool]", "scool"), (SLOTS % "[wrk]", "wrk")], ids=["types", "slots"]
)
def test_a_counts_column_that_nothing_makes_is_named_by_lint_and_by_the_run(tmp_path, types, wrong):
    root = generation.make(tmp_path, _gen("types: [work, school]", types))
    (problem,) = describe(root).problems
    assert f"with: names mtf_alts.{wrong}, which mtf_alts does not declare and no step makes" in problem
    with pytest.raises(SpecError, match=f"mandatory_tour_frequency: the mtf_alts table lacks columns .'{wrong}'"):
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
    [("{description: mine}", False), ("{chunk_mb: 64}", False), ("{with: {set: {tour_category: x}}}", True)],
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
    assert len(problems) == 1, problems
    assert problems[0].count("(kind activitysim.") == 1, problems
    assert re.search(says, problems[0]), problems
