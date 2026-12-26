"""Targets that a calibration works out from a survey project (core.calibration.observed)."""

from pathlib import Path

import polars as pl
import pytest

import choicegraph as cg
from choicegraph.cli import main
from choicegraph.core.calibration import observed
from choicegraph.core.settings import calibration
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import ChoicegraphError, SpecError
from choicegraph.ui.workspace import Workspace
from surveydata import make_city, make_survey

MODES = "  modes: {summary: {from: tours, share_of: tour_mode}, tolerance: 0.01}\n"
SHIFTS = 'parameters:\n  - {rows: {tour_mode: "asc[*/train|bike|walk]"}, group: alt, move: [-2, 2], name: asc}\n'
SURVEY = "survey: ../../../survey\n"
WEIGHTED = "survey: {project: ../../../survey, weights: {tours: expansion}}\n"
PYTHON = '''
import polars as pl

def riders(tours):
    """The share of people who take the train, by period, and the tours it is of."""
    rows = tours.group_by("period").agg(share=(pl.col("tour_mode") == "train").mean(), n=pl.len())
    return rows.sort("period")
'''


@pytest.fixture(scope="module")
def tours(tmp_path_factory) -> tuple[cg.Project, pl.DataFrame]:
    """The city's run, and the tours its people report: the first 200, of whom a few do not tell their mode."""
    project = cg.Project(ProjectDecl.load(make_city(tmp_path_factory.mktemp("survey") / "city")))
    project.run_package("travel")
    made = project.view("tours").sort("tour_id").head(200).with_row_index("i")
    told = pl.when(pl.col("i") >= 5).then("tour_mode")
    return project, made.select(
        "tour_id", "person", "purpose", "period", tour_mode=told, expansion=1.0 + (pl.col("i") % 4) * 3
    )


@pytest.fixture
def city(tours, tmp_path) -> Path:
    city = make_city(tmp_path / "city")
    models = city / "packages" / "travel" / "models"
    (city / "packages" / "travel" / "riders.py").write_text(PYTHON)
    with (models / "summaries.yaml").open("a") as f:
        f.write("  riders: {python: riders.riders, reads: [tours.period, tours.tour_mode]}\n")
    make_survey(tmp_path / "survey", *tours, ", tour_mode, expansion")
    return city


def ask(city: Path, targets: str, survey: str = SURVEY, name: str = "modes") -> calibration.Calibration:
    folder = city / "calibrations" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "calibration.yaml").write_text(survey + "targets:\n" + targets + SHIFTS)
    return calibration.read(ProjectDecl.load(city).chain, name)


def rows(city: Path, targets: str, survey: str = SURVEY) -> dict[str, pl.DataFrame]:
    """The CSV of each target."""
    cal = observed.worked_out(ProjectDecl.load(city), ask(city, targets, survey), say=str)
    return {g.name: pl.read_csv(g.file, comment_prefix="#") for g in cal.targets if g.file}


def test_a_share_is_of_those_who_told_and_has_the_observations_behind_it(city, tours):
    told = tours[1].drop_nulls("tour_mode")
    got = rows(city, MODES)["modes"]
    want = told.group_by("tour_mode").agg(target=pl.len() / told.height, count=pl.len()).sort("tour_mode")
    assert got["tour_mode"].to_list() == want["tour_mode"].to_list()
    assert got["target"].to_list() == pytest.approx(want["target"].to_list())
    assert (
        got["count"].to_list() == want["count"].to_list()
    )  # of the row itself, and n of all the rows it is a share of
    assert got["n"].to_list() == [195] * got.height


def test_weights_count_and_make_n_the_observations_that_say_as_much(city, tours):
    told = tours[1].drop_nulls("tour_mode")
    w = told["expansion"]
    got = rows(
        city,
        MODES + "  busy: {summary: {from: tours, stat: count, by: [period]}, tolerance: 5%}\n"
        "  incomes: {summary: {from: tours, value: person.household.income_k, stat: mean}, tolerance: 1}\n"
        "  cars: {summary: {from: tours, value: person.household.cars, bins: [0, 1, 2, .inf]}, tolerance: 0.05}\n",
        WEIGHTED,
    )
    train = told.filter(pl.col("tour_mode") == "train")["expansion"].sum() / w.sum()
    assert dict(got["modes"].select("tour_mode", "target").iter_rows())["train"] == pytest.approx(train)
    own = told.group_by("tour_mode").len().sort("tour_mode")
    assert got["modes"]["count"].to_list() == own["len"].to_list()  # each tour as one, whatever its weight
    assert got["modes"]["n"][0] == round(w.sum() ** 2 / (w**2).sum(), 1) < 195
    every = tours[1].group_by("period").agg(pl.col("expansion").sum(), k=pl.len()).sort("period")
    assert got["busy"]["target"].to_list() == every["expansion"].to_list()  # a count is of all, told or not
    assert all(n < k for n, k in zip(got["busy"]["n"], every["k"]))
    assert got["incomes"].columns == ["target", "n"] and got["incomes"].height == 1
    assert got["cars"].columns == ["lo", "hi", "target", "count", "n"]
    assert got["cars"]["target"].sum() == pytest.approx(1) and got["cars"]["count"].sum() == told.height + 5
    # one number for them all: a survey of one tour in 20
    twenty = WEIGHTED.replace("expansion", "20")
    counts = rows(city, "  tour_count: {tolerance: 5%}\n", twenty)["tour_count"]
    assert counts.to_dicts() == [{"target": 4000.0, "n": 200}]


def test_a_python_summary_is_worked_out_on_the_survey_too(city, tours):
    got = rows(city, "  riders: {value: share, tolerance: 0.05}\n")["riders"]
    assert got.columns == ["period", "target", "n"] and got["n"].sum() == 200


@pytest.mark.parametrize(
    "targets, survey, problem",
    [
        ("  tour_count: {tolerance: 5%}\n", SURVEY, "a count is of everyone, and the survey's tours have no weights"),
        (MODES, SURVEY.replace("survey\n", "none\n"), "there is no project.yaml in"),
        (MODES, WEIGHTED.replace("expansion", "wait"), "the survey's tours have no wait"),
        (MODES, WEIGHTED.replace("expansion", "0"), "a number above 0"),
        (MODES, "survey: [a]\n", "is the folder of the survey's project"),
        (MODES, "", "or survey: at the top of the file"),
        ("  modes: {file: modes.csv, tolerance: 0.01}\n", SURVEY, "no target is so"),
        ("  other: {tolerance: 0.01}\n", SURVEY, "no package has a summary of that name"),
        (MODES.replace("share_of: tour_mode", "share_of: colour"), SURVEY, "modes: the survey's tours have no colour"),
        (
            MODES.replace("tours,", "tours, where: purpose == 'fishing',"),
            SURVEY,
            "has no rows that this summary counts",
        ),
        (MODES.replace("tolerance: 0.01", "widen: false"), SURVEY, "needs tolerance:"),
    ],
)
def test_what_a_survey_cannot_give_is_said(city, targets, survey, problem):
    with pytest.raises(ChoicegraphError, match=problem):
        rows(city, targets, survey)


def test_a_survey_that_is_no_project_of_ours_or_lacks_a_file_is_refused(city):
    survey = city.parent / "survey"
    (survey / "inputs" / "tours.parquet").rename(survey / "inputs" / "trips.parquet")
    with pytest.raises(SpecError, match="the survey has no file of tours"):
        rows(city, MODES)
    text = (survey / "project.yaml").read_text()
    other = make_city(city.parent / "other")
    (survey / "project.yaml").write_text(text.replace("../city", "../other"))
    with pytest.raises(SpecError, match="does not extend this project"):
        rows(city, MODES)
    assert other.is_dir()


def own_steps(city: Path) -> None:
    """Give the survey a step that makes tours.early, and one that fails, which makes tours.late."""
    travel = city.parent / "survey" / "packages" / "travel"
    (travel / "steps.py").write_text(
        "import polars as pl\n\ndef early(step):\n    t = step.table('tours')\n"
        "    step.attach('tours', t.select('tour_id', early=pl.col('period') == 'AM'))\n\n"
        "def never(step):\n    raise AssertionError('no summary reads this')\n"
    )
    (travel / "package.yaml").write_text(
        "package: travel\nsteps:\n  - {python: steps.early, reads: [tours.period], writes: [tours.early]}\n"
        "  - {python: steps.never, reads: [tours.period], writes: [tours.late]}\n"
    )
    entities = (travel / "entities.yaml").read_text()
    (travel / "entities.yaml").write_text(entities.replace(", expansion]", ", expansion, early, late]"))


def test_a_step_of_the_survey_makes_what_its_files_lack(city):
    """Of the survey's own steps those run that make a column a summary reads."""
    own_steps(city)
    got = rows(city, MODES.replace("tour_mode}", "early}"))["modes"]
    assert got["early"].dtype == pl.Boolean and got["n"].to_list() == [200, 200]


def test_the_project_is_calibrated_to_the_survey(city, capsys):
    """Lint says what the targets are from and which rows few people are behind; the calibration then meets them, and
    a copy of the CSV takes the survey's place."""
    file = city.parent / "survey" / "inputs" / "tours.parquet"
    before = pl.read_parquet(file)
    others = pl.when((pl.col("tour_mode") == "shared_ride") & (pl.col("person") % 2 == 0)).then(pl.lit("bike"))
    before.with_columns(tour_mode=others.otherwise("tour_mode")).write_parquet(file)
    ask(city, MODES)
    assert main(["lint", str(city), "--calibration", "modes"]) == 0
    out = capsys.readouterr().out
    assert "modes: its target is from 195 tours of the survey project survey; left out 5 with no tour_mode" in out
    assert "target modes: " in out and "(n 195;" in out
    assert "few observations: an error of 25% to 50% of the target: bus (" in out
    assert "copy calibrations/modes/survey/modes.csv beside calibration.yaml" in out
    assert main(["calibrate", "modes", str(city), "--passes", "2"]) == 0
    assert "every calibrated target row is inside" in capsys.readouterr().out
    kept = pl.read_csv(city / "runs" / "modes" / "calibration" / "targets.csv")
    assert set(kept["n"]) == {195} and kept["count"].sum() == 195
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    made = city / "calibrations" / "modes" / "survey" / "modes.csv"
    assert made.read_text().startswith("# written by choicegraph from 195 tours of the survey project survey\n")
    assert "# count: the tours of the row; n: all the tours its share is of\n" in made.read_text()
    (made.parent.parent / "mine.csv").write_text(made.read_text())
    mine = MODES.replace("tolerance", "file: mine.csv, tolerance")
    assert main(["lint", str(city), "--calibration", "modes"]) == 0
    capsys.readouterr()
    ask(city, mine, "")
    assert main(["lint", str(city), "--calibration", "modes"]) == 0
    assert "its target is from" not in capsys.readouterr().out


def test_the_browser_app_shows_the_targets_of_a_survey_before_the_first_run(city, tours):
    ask(city, MODES)
    said = Workspace(city).calibration("modes")
    assert said["problems"] == []
    aim = said["plan"]["targets"][0]
    own = tours[1].drop_nulls("tour_mode").group_by("tour_mode").len().sort("tour_mode")
    assert [r["sample"] for r in aim["rows"]] == own["len"].to_list() and {r["whole"] for r in aim["rows"]} == {195}
    ask(city, MODES, SURVEY.replace("survey\n", "nowhere\n"), name="lost")
    assert "there is no project.yaml in" in Workspace(city).calibration("lost")["problems"][0]


def test_the_browser_app_takes_a_survey_target_whose_summary_was_edited_as_the_command_does(city):
    """The CSV of the last time has the columns of the summary as it was, and the modeller did not write it."""
    ask(city, MODES.replace("share_of: tour_mode", "share_of: tour_mode, within: [period]"))
    assert main(["calibrate", "modes", str(city), "--passes", "1"]) == 0
    [listed] = Workspace(city).calibrations()["calibrations"]
    assert listed["stopped"]["refused"] is None and listed["stopped"]["changed"] == []
    ask(city, MODES)
    app = Workspace(city)
    [listed] = app.calibrations()["calibrations"]  # no survey is read for the list
    assert "its survey has still to give the targets" in listed["stopped"]["refused"]
    assert app.calibration("modes")["problems"] == []
    [listed] = app.calibrations()["calibrations"]
    assert listed["stopped"]["refused"] is None and listed["stopped"]["changed"] == ["the targets of modes"]
    ask(city, MODES.replace("share_of: tour_mode", "share_of: tour_mode, within: [purpose]"))
    said = app.calibration("modes")
    assert said["problems"] == []
    rows = said["plan"]["targets"][0]["rows"]
    assert rows[0]["said"] == ["Work", "Bike"]
    made = city / "calibrations" / "modes" / "survey" / "modes.csv"
    when = made.stat().st_mtime_ns
    assert app.calibration("modes")["plan"]["targets"][0]["rows"] == rows
    assert made.stat().st_mtime_ns == when  # the survey is not read again


@pytest.mark.parametrize("fails", ["a step", "a file"])
def test_a_survey_that_fails_is_a_problem_of_its_own_calibration_alone(city, fails):
    """Whatever its Python or a file of it raises: the list has the others, and the picked one says what failed, where."""
    own_steps(city)
    within = "share_of: tour_mode, within: [{}]"
    ask(city, MODES.replace("share_of: tour_mode", within.format("period")))
    assert main(["calibrate", "modes", str(city), "--passes", "1"]) == 0
    ask(city, MODES.replace("share_of: tour_mode", within.format("late" if fails == "a step" else "purpose")))
    if fails == "a file":
        (city.parent / "survey" / "inputs" / "tours.parquet").write_bytes(b"cut short")
    ask(city, MODES, name="other")
    app = Workspace(city)
    modes, other = app.calibrations()["calibrations"]
    assert modes["stopped"]["passes"] == 1 and modes["stopped"]["refused"]
    assert other["name"] == "other" and other["error"] is None
    [said] = app.calibration("modes")["problems"]
    assert said.startswith("calibrations/modes/calibration.yaml: survey: ")
    what = "travel.never (step 2 of 2): AssertionError: no summary" if fails == "a step" else "parquet"
    assert what in said


def test_asking_for_targets_that_cannot_be_made_changes_no_file(city):
    """The browser app asks again when a file of the project changes: with the CSV of the first target written each time,
    it would ask without end why the second cannot be made."""
    both = (
        "  modes: {{summary: {{from: tours, share_of: {}}}, tolerance: 0.01}}\n"
        "  am: {{summary: {{from: tours, where: purpose != '{}', share_of: tour_mode}}, tolerance: 0.01}}\n"
    )
    good, bad = both.format("tour_mode", "fishing"), both.format("period", "fishing").replace("!=", "==")
    app, made = Workspace(city), city / "calibrations" / "modes" / "survey" / "modes.csv"

    def asked() -> str:
        for _ in range(2):
            assert "has no rows that this summary counts" in app.calibration("modes")["problems"][0]
        return app.signature()

    ask(city, bad)
    assert app.signature() == asked() and not made.exists()
    rows(city, good)
    when = made.stat().st_mtime_ns
    rows(city, good)
    assert made.stat().st_mtime_ns == when  # nor is one written that would say the same
    ask(city, bad)  # now with a CSV of the summary as it was
    assert app.signature() == asked()
