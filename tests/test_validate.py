"""`choicegraph validate`: the limits of a measure, the data that count as used, what is refused, and the command on the
test city."""

import json
import math
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

import choicegraph as cg
from choicegraph.cli import main
from choicegraph.core import validate
from choicegraph.core.estimation import estimation_file
from choicegraph.core.saved import runs
from choicegraph.core.saved.results import Results
from choicegraph.core.settings import validation
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.steps.steps import MatricesStep
from choicegraph.core.validation import data_used_before
from choicegraph.core.validation.measure import Saved, compare
from choicegraph.core.world import homes_kept_aside
from choicegraph.errors import DataError, SpecError
from citydata import copy_city
from roads_city import needs_aequilibrae, project
from surveydata import make_city, make_survey


def measure(**body) -> validation.Measure:
    return validation.parse({"measures": {"m": {"source": "counted", **body}}}, Path("validation.yaml")).measures[0]


# counts of three places, and what a run puts there: off by 10, by -50 and not at all
COUNTS = "link_id,period,count\n1,AM,100\n2,AM,200\n3,PM,400\n"
VOLUMES = pl.DataFrame({"link_id": [1, 2, 3], "period": ["AM", "AM", "PM"], "volume": [110.0, 150.0, 400.0]})


def test_how_far_a_measure_is_from_its_limits(tmp_path):
    (tmp_path / "counts.csv").write_text(COUNTS)
    run = Saved("base", tmp_path, Results(tmp_path, {}))
    run.__dict__["volumes"] = VOLUMES  # what its assignment wrote, and its periods of 2 hours and 1
    run.__dict__["assignment"] = ("p", SimpleNamespace(options={"with": {"periods": {"AM": 2, "PM": 1}}}))
    each = ["link_id", "period"]
    rmse = math.sqrt((10**2 + 50**2) / 3) / (700 / 3)
    table = [  # limits, by, ratio, inside, rows inside
        ({"tolerance": "10%"}, each, 2.5, False, 2),  # the worst row: 50 of the 20 it may be
        ({"tolerance": "10%", "at_least": "60%"}, each, 1.0, True, 2),  # 2 of 3 rows, the second exactly at its limit
        ({"tolerance": "10%", "at_least": "70%"}, each, 2.5, False, 2),
        ({"rmse": "20%"}, each, rmse / 0.2, True, None),
        ({"tolerance": 60, "rmse": 0.1}, each, rmse / 0.1, False, 3),  # the larger of the two
        # hourly vehicles: the second row is 75 beside 100 an hour
        ({"tolerance": "geh 5"}, each, math.sqrt(2 * 25**2 / 175) / 5, True, 3),
        # the two counts of the morning are one row, of the 2 hours once
        ({"tolerance": "geh 5"}, ["period"], math.sqrt(2 * 20**2 / 280) / 5, True, 2),
    ]
    for limits, by, ratio, inside, rows in table:
        m = measure(counts="counts.csv", by=by, **limits)
        got = compare(m, tmp_path / "counts.csv", None, None, [run], m.goal.source)
        assert (got.ratio, got.inside, got.rows_inside) == (pytest.approx(ratio), inside, rows), limits
    (tmp_path / "day.csv").write_text("link_id,count\n1,100\n")
    with pytest.raises(SpecError, match="every count needs a period"):
        compare(measure(counts="day.csv", tolerance="geh 5"), tmp_path / "day.csv", None, None, [run], "")


@pytest.mark.parametrize(
    "body, problem",
    [
        ({"counts": "a.csv", "tolerance": 1, "weight": 2}, "weight: is how a calibration moves a model"),
        ({"counts": "a.csv", "tolerance": 1, "objective": False}, "objective: is how a calibration moves a model"),
        ({"counts": "a.csv", "tolerence": 1}, "did you mean 'tolerance'"),
        ({"counts": "a.csv"}, "needs a limit, which you set"),
        ({"file": "a.csv", "tolerance": 1, "rmse": "40%"}, "rmse: is a limit of traffic counts"),
        ({"file": "a.csv", "tolerance": "geh 5"}, "geh is a limit of traffic counts"),
        ({"counts": "a.csv", "rmse": "40%", "at_least": "85%"}, "at_least: goes with tolerance:"),
        ({"counts": "a.csv", "tolerance": 1, "at_least": 85}, "at_least: is a share of the rows"),
        ({"file": "a.csv", "counts": "b.csv", "tolerance": 1}, "file: does not go with counts:"),
        ({"summary": {"from": "tours", "stat": "count"}, "tolerance": 1}, "with one of file:"),
        ({"file": "a.csv", "tolerance": 1, "source": " "}, "needs source:"),
        ({"file": "a.csv", "tolerance": 1, "used": "yes please"}, "used: is true"),
    ],
)
def test_a_measure_that_cannot_be_read_says_why(body, problem):
    with pytest.raises(SpecError, match=problem):
        measure(**body)


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def test_data_that_a_calibration_or_an_estimation_used_are_marked(tmp_path):
    base = copy_city(tmp_path / "base")
    shifts = "parameters:\n  - {rows: {tour_mode: asc}, name: asc}\n"
    write(
        base,
        {
            "calibrations/modes/calibration.yaml": "survey: ../../../asked\n"
            "targets:\n"
            "  shares: {summary: {from: tours, share_of: period}, file: shares.csv, tolerance: 0.1}\n"
            "  traffic: {counts: traffic.csv, tolerance: 5%}\n"
            "  watched: {summary: {from: tours, stat: count}, file: watched.csv, tolerance: 1, objective: false}\n"
            "  worked_out: {summary: {from: tours, stat: count}, tolerance: 1}\n" + shifts,
            "calibrations/modes/shares.csv": "period,target\nAM,0.4\nIP,0.6\n",
            "calibrations/modes/watched.csv": "target\n10\n",
            "calibrations/modes/traffic.csv": "link_id,period,count,use\n1,AM,10,\n2,,20,\n3,AM,30,no\n",
            "estimations/mode/estimation.yaml": "survey: ../../../fitted\nmodels:\n  tour_mode:\n",
        },
    )
    child = tmp_path / "child"
    write(
        child,
        {
            "project.yaml": "extends: ../base\n",
            # the same rows in another order and with a comment; the reported one; one of its own
            "validation/same.csv": "# saved again\nperiod,target\nIP,0.6\nAM,0.4\n",
            "validation/watched.csv": "target\n10\n",
            "validation/own.csv": "target\n7\n",
        },
    )
    uses = data_used_before.find(ProjectDecl.load(child))
    assert not uses.unread

    def why(file=None, survey=None, counts=None, forced=False) -> str:
        if counts is not None:
            counts = pl.DataFrame(counts, schema={"link_id": pl.Int64, "period": pl.String}, orient="row")
        return "; ".join(data_used_before.why(uses, file, survey, counts, forced))

    v = child / "validation"
    table = [  # what is asked, what it says
        (why(base / "calibrations/modes/shares.csv"), "its file is a target file of calibrations/modes"),
        (why(v / "same.csv"), "holds the same rows as a target file of calibrations/modes"),
        (why(v / "watched.csv"), ""),
        (why(v / "own.csv"), ""),
        (why(v / "own.csv", forced=True), "used: true"),
        (why(survey=tmp_path / "asked"), "calibrations/modes used the survey project asked"),
        (why(survey=tmp_path / "fitted"), "estimations/mode used the survey project fitted"),
        (why(survey=tmp_path / "another"), ""),
        # a count of a whole day is on every period of its link, and a count that a calibration leaves out is on none
        (why(counts=[(1, "AM"), (1, "PM"), (2, "PM"), (9, "AM")]), "2 of its 4 counts are on a link and period"),
        (why(counts=[(1, "day"), (3, "AM")]), "1 of its 2 counts is on a link and period"),
        (why(counts=[(1, "PM"), (3, "AM"), (9, "AM")]), ""),
    ]
    for said, expected in table:
        assert expected in said and bool(expected) == bool(said), (expected, said)


def test_the_same_data_saved_another_way_is_still_the_same(tmp_path):
    base = copy_city(tmp_path / "base")
    shifts = "parameters:\n  - {rows: {tour_mode: asc}, name: asc}\n"
    write(
        base,
        {
            "calibrations/modes/calibration.yaml": "targets:\n"
            "  gone: {summary: {from: tours, stat: count}, file: gone.csv, tolerance: 1}\n"
            "  broken: {counts: broken.csv, tolerance: 1}\n"
            "  shares: {summary: {from: tours, share_of: period}, file: shares.csv, tolerance: 0.1}\n" + shifts,
            "calibrations/modes/broken.csv": "link_id,count\n1,many\n",
            "calibrations/modes/shares.csv": "period,target,use,note\nAM,0.40,no,few\nIP,0.6,,\n",
            "estimations/mode/estimation.yaml": "survey: ~/surveyed\nmodels:\n  tour_mode:\n",
            "validation/copy.csv": 'target, period\n0.4,"AM"\n0.6,IP\n',
        },
    )
    (base / "calibrations/latin").mkdir()
    (base / "calibrations/latin/calibration.yaml").write_bytes(b"description: caf\xe9\n")
    uses = data_used_before.find(ProjectDecl.load(base))
    said = "; ".join(data_used_before.why(uses, base / "validation/copy.csv", None, None, False))
    assert "holds the same rows as a target file of calibrations/modes" in said
    assert data_used_before.why(uses, None, Path("~/surveyed").expanduser(), None, False)
    unread = " | ".join(uses.unread)
    for says in ("calibrations/latin could not be read", "gone.csv is not there", "broken could not be read"):
        assert says in unread


def test_only_a_base_run_is_validated(tmp_path):
    decl = ProjectDecl.load(copy_city(tmp_path / "city"))
    write(
        decl.root,
        {"scenarios/found.yaml": "# written by choicegraph calibrate found\n", "scenarios/toll.yaml": "options: {}\n"},
    )
    base = validation.Validation(Path("v"), None, "base", ())
    today = validation.Validation(Path("v"), None, "today", ())  # as `promote` leaves it
    for val, meta in [(base, {"scenario": None}), (today, {"scenario": "today"})]:
        validate._of_the_base(decl, val, meta)
    for val, scenario, says in [
        (base, "toll", "only the base model is validated"),
        (today, "toll", "only the base model is validated"),
        (base, "found", "accept it .*calibrate found --accept.*, run the base, then validate"),
    ]:
        with pytest.raises(SpecError, match=says):
            validate._of_the_base(decl, val, {"scenario": scenario})


VALIDATION = """description: the city beside a survey and invented numbers
measures:
  periods:
    summary: {from: tours, share_of: period}
    file: periods.csv
    tolerance: 0.5
    source: invented
  purposes:
    summary: {from: tours, share_of: purpose}
    file: purposes.csv
    tolerance: 0.01
    source: invented
  modes:
    summary: {from: tours, share_of: tour_mode}
    survey: ../../survey
    tolerance: 0.2
  gone:
    summary: {from: tours, share_of: nothing}
    file: periods.csv
    tolerance: 0.1
    source: invented
"""


@pytest.fixture
def city(tmp_path) -> Path:
    city = make_city(tmp_path / "city")
    project = cg.Project(ProjectDecl.load(city))
    project.run_package("travel")
    tours = project.view("tours").sort("tour_id").head(100)
    make_survey(
        tmp_path / "survey", project, tours.select("tour_id", "person", "purpose", "period", "tour_mode"), ", tour_mode"
    )
    write(
        city,
        {
            "validation/validation.yaml": VALIDATION,
            "validation/periods.csv": "period,target\nAM,0.5\nIP,0.5\n",
            # a purpose that no tour has, and a row that is not used
            "validation/purposes.csv": "purpose,target,use\nwork,0.05,no\nschool,0.9,\n",
        },
    )
    return city


@pytest.mark.slow
def test_the_command_writes_what_it_found_and_moves_nothing(city, capsys):
    assert main(["validate", str(city)]) == 2
    assert "there is no saved run base" in capsys.readouterr().err
    assert main(["run", str(city)]) == 0
    before = (city / "packages/travel/models/tour_mode.csv").read_bytes()
    capsys.readouterr()

    assert main(["validate", str(city)]) == 1  # one measure cannot be compared: the others are
    said = capsys.readouterr().out
    assert "could not compare gone" in said and "tours has no column 'nothing'" in said
    out = city / "runs/base/validation"
    about = json.loads((out / "about.json").read_text())
    assert about["headline"] == "2 of 3 independent measures inside their limits"
    assert [c["measure"] for c in about["could_not_compare"]] == ["gone"] and about["warnings"] == []
    measures = pl.read_csv(out / "measures.csv")
    assert measures.select("measure", "group", "inside", "rows").rows() == [
        ("periods", "independent", True, 2),
        ("purposes", "independent", False, 1),
        ("modes", "independent", True, measures["rows"][2]),
    ]
    said = {m["name"]: m for m in about["measures"]}
    assert said["periods"]["kind"] == "share_of" and said["periods"]["keys"] == ["period"]
    of = pl.read_csv(out / "rows.csv").filter(pl.col("measure") == "periods")["key"]
    assert [json.loads(k) for k in of] == [["AM"], ["IP"]]
    assert (city / "validation/survey/modes.csv").is_file()  # what the survey gave
    assert "work" in (out / "rows.csv").read_text() and "<svg" in (out / "report.html").read_text()
    assert (city / "packages/travel/models/tour_mode.csv").read_bytes() == before

    # a survey that the estimation fits to is used, and an edit makes the run out of date
    write(city, {"estimations/mode/estimation.yaml": "survey: ../../../survey\nmodels:\n  tour_mode:\n"})
    (city / "packages/travel/models/tour_mode.csv").write_bytes(before.replace(b"-0.", b"-1."))
    main(["validate", str(city)])
    said = capsys.readouterr().out
    assert "1 of 2 independent measures inside" in said
    assert "warning: the run is out of date" in said and "used in calibration or estimation" in said


@pytest.mark.slow
def test_homes_that_a_survey_keeps_aside_are_read_by_validate_alone(city, capsys):
    # a survey has its homes in files, not made by the project's data: function
    survey = city.parent / "survey"
    project = cg.Project(ProjectDecl.load(city))
    project.run_package("travel")
    for name in ("zones", "households", "persons"):
        project.view(name, derived=set()).write_parquet(survey / "inputs" / f"{name}.parquet")
    (survey / "project.yaml").write_text(
        "name: survey\nextends: ../city\ndata: null\nkeep_aside: 1/3\ninputs:\n"
        "  zones: {file: zones.parquet}\n"
        "  households: {file: households.parquet}\n"
        "  persons: {file: persons.parquet, links: {household: household}}\n"
        "  tours: {file: tours.parquet, links: {person: person}}\n"
    )
    write(city, {"estimations/mode/estimation.yaml": "survey: ../../../survey\nmodels:\n  tour_mode:\n"})
    assert main(["run", str(city)]) == 0
    capsys.readouterr()

    main(["validate", str(city)])
    said = capsys.readouterr().out
    assert "homes of the survey kept aside" in said and "the two parts of the survey" in said
    assert "homes kept aside (1/3) in the survey project survey" in said
    out = city / "runs/base/validation"
    measures = pl.read_csv(out / "measures.csv")
    modes = measures.filter(pl.col("measure") == "modes").row(0, named=True)
    assert modes["group"] == "kept aside" and modes["apart_in_limits"] >= 0
    rows = pl.read_csv(out / "rows.csv").filter(pl.col("measure") == "modes")
    assert rows["rest"].null_count() == 0 and rows["rest"].sum() == pytest.approx(1)
    assert "Homes kept aside" in (out / "report.html").read_text()
    aside_n = pl.read_csv(city / "validation/survey/modes.csv", comment_prefix="#")["n"].max()
    rest_n = pl.read_csv(city / "validation/survey/rest/modes.csv", comment_prefix="#")["n"].max()
    assert aside_n < rest_n and aside_n + rest_n == 100  # every tour of the survey is in one of the two

    # estimate reads the rest alone
    found = estimation_file.survey(city, "mode")
    assert "keep_aside: 33% of its households are left out" in "\n".join(found.lines())
    read = cg.Project(found.decl, build=True).view("households", derived=set())
    everyone = pl.read_parquet(survey / "inputs/households.parquet")
    assert not homes_kept_aside.kept_aside(read[read.columns[0]], 1 / 3).any()
    assert 0.6 < read.height / everyone.height < 0.73

    # a result of the estimation from when it saw every home: these are no longer unseen
    write(city, {"runs/mode/estimation/fit.json": '{"estimation": "mode", "settled": true}'})
    main(["validate", str(city)])
    assert "last ran before these homes of survey were kept aside" in (out / "report.html").read_text()
    write(city, {"runs/mode/estimation/fit.json": f'{{"estimation": "mode", "kept_aside": {1 / 3}}}'})
    main(["validate", str(city)])
    assert pl.read_csv(out / "measures.csv").filter(pl.col("measure") == "modes")["group"].item() == "kept aside"


def test_which_homes_are_kept_aside_depends_on_their_ids_alone():
    ids = pl.Series("household_id", range(1, 30_001))
    one = homes_kept_aside.kept_aside(ids, 1 / 3)
    assert abs(one.mean() - 1 / 3) < 0.01
    assert homes_kept_aside.kept_aside(ids.reverse(), 1 / 3).reverse().equals(one)
    assert homes_kept_aside.kept_aside(ids[:10], 1 / 3).equals(one[:10])
    assert (one & ~homes_kept_aside.kept_aside(ids, 0.5)).sum() == 0  # a bigger share keeps the smaller one's homes
    # ids with one remainder, as a survey that numbers its homes by three, spread as any do
    assert abs(homes_kept_aside.kept_aside(pl.Series(range(3, 90_000, 3)), 1 / 3).mean() - 1 / 3) < 0.01
    assert [homes_kept_aside.share(v) for v in (None, "1/3", "25%", 0.2)] == [None, 1 / 3, 0.25, 0.2]
    for wrong in ("a third", "1/0", "3/3", 2, 1.5, -0.1, True):
        with pytest.raises(SpecError, match="not a share of the households"):
            homes_kept_aside.share(wrong)


def test_check_reads_the_file_alone(city, capsys):
    assert main(["check", "--validation", str(city)]) == 1
    assert "tours.nothing" in capsys.readouterr().out
    file = city / "validation/validation.yaml"
    file.write_text(file.read_text().split("  gone:")[0])
    assert main(["check", "--validation", str(city)]) == 0
    said = capsys.readouterr().out
    assert "modes: worked out from the survey project survey" in said and "no problems" in said


def test_promote_has_the_base_year_read_from_where_it_went(city):
    write(city, {"scenarios/future.yaml": "options: {households: 200}\n"})
    file = city / "validation/validation.yaml"
    assert main(["promote", "future", "--project", str(city), "--keep-as", "today"]) == 0
    assert validation.read(ProjectDecl.load(city).chain).run == "today"
    assert main(["promote", "today", "--project", str(city), "--keep-as", "future"]) == 0
    assert validation.read(ProjectDecl.load(city).chain).run == runs.DEFAULT_NAME
    assert "run:" not in file.read_text()


@needs_aequilibrae
@pytest.mark.slow
def test_traffic_counts_stand_beside_the_assignment(tmp_path, capsys):
    city = project(tmp_path, capacity=10.0)
    assert main(["run", str(city), "--option", "households=300"]) == 0
    volumes = pl.read_parquet(city / "runs/base/outputs/aequilibrae/links.parquet").filter(pl.col("volume") > 0)
    counted = volumes.select(
        "link_id", "period", count="volume", road_kind=pl.when(pl.col("link_id") % 2 == 0).then(pl.lit("arterial"))
    )
    write(
        city,
        {
            "validation/sites.csv": counted.write_csv(),
            "validation/validation.yaml": "measures:\n"
            "  sites: {counts: sites.csv, by: [period], tolerance: geh 5, rmse: 10%, source: invented}\n",
        },
    )
    assert main(["validate", str(city)]) == 0
    assert "1 of 1 independent measure inside" in capsys.readouterr().out
    report = (city / "runs/base/validation/report.html").read_text()
    assert "By period" in report and "By road kind" in report and "arterial" in report
    pairs = pl.read_csv(city / "runs/base/validation/pairs.csv")
    assert pairs.columns == ["measure", "link_id", "period", "road_kind", "observed", "model"] and pairs.height
    # a link of two screenlines is in both sums, and one count among the others
    both = pl.concat([counted.with_columns(screen=pl.lit(s)) for s in ("river", "cordon")])
    write(
        city,
        {
            "validation/screens.csv": both.write_csv(),
            "validation/validation.yaml": "measures:\n"
            "  screens: {counts: screens.csv, by: [screen], tolerance: 10%, source: invented}\n",
        },
    )
    assert main(["validate", str(city)]) == 0
    assert "1 of 1 independent measure inside" in capsys.readouterr().out


def test_a_sample_whose_assignment_was_not_expanded_is_not_compared_with_counts(tmp_path):
    od = object.__new__(MatricesStep)
    od.target, od.options = "demand", {"expand": False}
    run = Saved("base", tmp_path, Results(tmp_path, {"sample_rates": {"households": 0.1}}))
    run.__dict__["assignment"] = ("p", SimpleNamespace(options={"with": {"matrices": "demand"}}))
    run.results.__dict__["declarations"] = SimpleNamespace(packages={"p": SimpleNamespace(steps=[od])})
    with pytest.raises(DataError, match="was not expanded"):
        _ = run.volumes
