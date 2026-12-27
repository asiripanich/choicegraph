"""The Households screen of `choicegraph ui` on runs of every kind: none, fractional ones, seeds and studies, one that is replaced
while it is open, one whose skims are gone, and projects and tables that say less than the screen would like, or something odd."""

import math
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl
import pytest

import cdap_project
import choicegraph
import day_project
import od_project
from dashboard_city import edit_meta, seeds_of, study_of
from day_project import AT_HOME, FAMILY, MADE_UP, NOT_YET, another, answer, screen
from projects import rewrite

HERS = MADE_UP + 3  # a household whose choices were all free
LATER = "2999-01-01T00:00:00"


@pytest.fixture(scope="module")
def root(tmp_path_factory) -> Path:
    root = day_project.make(tmp_path_factory.mktemp("runs") / "project")
    day_project.run(root)
    return root


@pytest.fixture
def runs(root, tmp_path) -> Path:
    """The project with its run, to change it or to add others to."""
    return shutil.copytree(root, tmp_path / "project")


def table(root: Path, name: str) -> Path:
    """The file of a table of the project's run."""
    return root / "runs" / "base" / "state" / "world" / "entity" / f"{name}.parquet"


# --------------------------------------------------------------------------- which runs there are
def test_a_project_without_a_run(tmp_path):
    its = screen(day_project.make(tmp_path / "project"))
    said = answer(its, "households")
    assert said["run"] is None and said["runs"] == said["rows"] == [] and said["of"] == 0
    with pytest.raises(choicegraph.SpecError, match="there is no saved run 'base'"):
        answer(its, "household", run="base", id=7)


def test_a_run_that_kept_no_tables_is_not_on_the_list(tmp_path):
    root = day_project.make(tmp_path / "project", project="save: {state: false}\n")
    day_project.run(root)
    its = screen(root)
    assert answer(its, "households")["runs"] == []
    with pytest.raises(choicegraph.DataError, match="was run with save: {state: false}, so it kept its results only"):
        answer(its, "household", run="base", id=FAMILY)


def fractional(root: Path) -> Path:
    """A project with the one model of its trips' modes, which can run in fractions."""
    file = "trip_mode_choice"
    models = {f"{file}.yaml": day_project.TRIP_MODE, f"{file}.csv": day_project.MODELS[f"{file}.csv"]}
    return day_project.make(root, f"  - {file}\n", models)


def test_a_fractional_run_says_that_nobody_in_it_has_a_day(tmp_path):
    root = fractional(tmp_path / "project")
    day_project.run(root, "shares", mode="fractional")
    its = screen(root)
    for route in ("households", "household", "choice", "map"):
        with pytest.raises(
            choicegraph.SpecError, match="shares is a fractional run.* Run it without --mode fractional"
        ):
            answer(its, route, run="shares", id=7)


@NOT_YET
def test_a_fractional_run_does_not_hide_the_one_before_it(tmp_path):
    root = fractional(tmp_path / "project")
    day_project.run(root)
    edit_meta(day_project.run(root, "shares", mode="fractional"), ended=LATER)
    said = answer(screen(root), "households")
    assert said["run"] == "base" and said["of"] > 0


@NOT_YET
def test_a_question_that_names_no_run_is_about_the_newest(runs):
    edit_meta(another(runs / "runs" / "base", "latest"), ended=LATER)
    its = screen(runs)
    assert answer(its, "households")["run"] == answer(its, "household", id=FAMILY)["run"] == "latest"
    assert answer(its, "choice", id=FAMILY, choice="auto_ownership:7")["run"] == "latest"


def test_the_seeds_of_a_run_and_the_run_of_a_study(runs):
    base = runs / "runs" / "base"
    lots, study = seeds_of(runs, "lots", {0: base, 1: base}), study_of(runs)
    for folder in (lots / "seed_0", lots / "seed_1"):
        edit_meta(folder, project="../../..")
    edit_meta(study / "runs" / "base_000", project="../../../..")
    its = screen(runs)
    names = ["lots/seed_0", "lots/seed_1", "how_sure/base_000"]
    listed = {run["name"] for run in answer(its, "households", run="base")["runs"]}
    assert {"base", *names} == listed
    alone = answer(its, "household", run="base", id=FAMILY)
    for name in names:
        assert answer(its, "households", run=name)["run"] == name
        assert answer(its, "household", run=name, id=FAMILY) == {**alone, "run": name}
        assert answer(its, "choice", run=name, id=FAMILY, choice="trip_mode_choice:7101")["options"] is not None


def older(rows: pl.DataFrame) -> pl.DataFrame:
    return rows.with_columns(pl.col("age") + 1)


def test_a_run_that_is_replaced_while_it_is_open(runs):
    its, base = screen(runs), runs / "runs" / "base"
    assert answer(its, "household", run="base", id=FAMILY)["people"][0]["name"] == "Man, 40"
    rewrite(table(runs, "persons"), older)
    edit_meta(base, key="another run in the same folder")
    assert answer(its, "household", run="base", id=FAMILY)["people"][0]["name"] == "Man, 41"
    assert answer(its, "choice", run="base", id=FAMILY, choice="auto_ownership:7")["why"] == ""
    shutil.rmtree(base)
    for route in ("household", "choice", "map"):
        with pytest.raises(choicegraph.SpecError, match="there is no saved run 'base'"):
            answer(its, route, run="base", id=FAMILY, choice="auto_ownership:7")
    assert answer(its, "households", run="base")["run"] is None  # there is none left


def test_many_questions_at_once_of_more_runs_than_stay_open(runs, monkeypatch):
    monkeypatch.setattr("choicegraph.ui.households.OPEN", 2)
    names = ["base", *(another(runs / "runs" / "base", f"copy_{k}").name for k in range(2))]
    its, query = screen(runs), {"id": FAMILY, "choice": "trip_mode_choice:7101"}
    asked = [(route, name) for name in names for route in ("household", "choice", "map")] * 2
    with ThreadPoolExecutor(6) as pool:
        found = list(pool.map(lambda it: answer(its, it[0], run=it[1], **query), asked))
    alone = {route: answer(its, route, run="base", **query) for route in ("household", "choice", "map")}
    for (route, name), said in zip(asked, found):
        assert said == {**alone[route], **({"run": name} if "run" in said else {})}, (route, name)
    assert len(its._open) == 2


# --------------------------------------------------------------------------- choices that can't be worked out again
def test_a_model_of_a_kind_that_can_not_be_worked_out_again(tmp_path):
    root = od_project.make(tmp_path / "project")
    day_project.run(root)
    said = answer(screen(root), "choice", run="base", id=1, choice="tour_od_choice:1")
    assert "a step of activitysim.od cannot be called on its own yet" in said["why"] and "\n" not in said["why"]
    assert said["options"] is said["every"] is said["turns"] is None and said["notes"] == []


def test_a_run_whose_skims_are_gone(runs):
    shutil.rmtree(runs / "inputs" / "skims")
    its = screen(runs)
    said = answer(its, "household", run="base", id=FAMILY)
    assert said["timed"] and {trip["minutes"] for trip in said["trips"]} == {None}
    assert len(said["notes"]) == 1 and "skims that this run read are not there" in said["notes"][0]
    for c in ("trip_mode_choice:7101", "workplace_location:71"):
        choice = answer(its, "choice", run="base", id=FAMILY, choice=c)
        assert "skims that this run read are not there" in choice["why"] and choice["options"] is None
        assert (choice["neighbours"] is not None) == (choice["kind"] == "where")  # the log is still there


@NOT_YET
def test_what_is_said_of_skims_names_them_from_the_projects_folder(runs):
    shutil.rmtree(runs / "inputs" / "skims")
    its = screen(runs)
    said = answer(its, "household", run="base", id=FAMILY)["notes"][0]
    why = answer(its, "choice", run="base", id=FAMILY, choice="trip_mode_choice:7101")["why"]
    assert "inputs/skims" in said and "inputs/skims" in why and str(runs) not in said + why


@NOT_YET
def test_skims_that_are_back_are_read_again(runs):
    here, away, its = runs / "inputs" / "skims", runs / "inputs" / "away", screen(runs)
    here.rename(away)
    assert answer(its, "household", run="base", id=FAMILY)["notes"] != []
    away.rename(here)
    said = answer(its, "household", run="base", id=FAMILY)
    assert said["notes"] == [] and said["trips"][0]["minutes"] is not None


@NOT_YET
def test_why_a_model_can_not_be_worked_out_again_is_said_in_full(runs):
    """The reason may stand on the second line of an error, and the first one only says that there is one."""
    another(runs / "runs" / "base", "asks", **{"models/auto_ownership": ("orig.access", "orig.nothing")})
    said = answer(screen(runs), "choice", run="asks", id=HERS, choice="auto_ownership:103")
    assert "nothing" in said["why"] and "\n" not in said["why"] and said["options"] is None


@NOT_YET
def test_a_value_that_went_blank_after_the_model_ran(runs):
    """A later step may have changed what a model read: a run would stop at it and name the rows, the screen says it plainly."""
    rewrite(table(runs, "households"), lambda rows: rows.with_columns(income=pl.lit(None, pl.Int64)))
    said = answer(screen(runs), "choice", run="base", id=HERS, choice="auto_ownership:103")
    assert said["options"] is None and said["why"] and "ids" not in said["why"]


# --------------------------------------------------------------------------- projects and tables that say less, or something odd
@NOT_YET
def test_a_project_without_trips(tmp_path):
    root = cdap_project.make(tmp_path / "project")
    day_project.run(root)
    its = screen(root)
    row = answer(its, "households")["rows"][0]
    said = answer(its, "household", id=row["id"], run="base")
    assert not said["timed"] and said["trips"] == [] and len(said["people"]) == row["people"]
    assert (
        said["choices"] and answer(its, "choice", id=row["id"], run="base", choice=said["choices"][0]["id"])["options"]
    )


@NOT_YET
def test_a_page_before_the_first_is_the_first(root):
    its = screen(root)
    first, before = (answer(its, "households", run="base", sort="id", page=page) for page in (0, -1))
    assert before == first and first["page"] == 0


@NOT_YET
def test_a_zone_whose_number_is_no_number(runs):
    """The logarithm of no jobs, say: the page reads JSON, which has no word for it."""
    odd = {15: -math.inf, 16: math.nan}
    rewrite(
        table(runs, "zones"),
        lambda rows: rows.with_columns(
            access=pl.col("zone_id").replace_strict(odd, default=pl.col("access"), return_dtype=pl.Float64)
        ),
    )
    said = answer(screen(runs), "choice", run="base", id=HERS, choice="auto_ownership:103")
    [known] = said["reach"]
    assert known["values"] == [1.0, 3.0, 1.5, 2.0, None, None] and known["higher"] == 0.75


@NOT_YET
def test_ages_in_bands(runs):
    rewrite(table(runs, "persons"), lambda rows: rows.with_columns(age=pl.lit("25 to 64")))
    said = answer(screen(runs), "household", run="base", id=FAMILY)
    assert [person["name"] for person in said["people"]] == ["Man, 25 to 64", "Woman, 25 to 64", "Woman, 25 to 64"]
    assert said["title"] == "3 people in North"


@NOT_YET
def test_a_household_without_people(runs):
    rewrite(table(runs, "persons"), lambda rows: rows.filter(pl.col("household") != AT_HOME))
    said = answer(screen(runs), "household", run="base", id=AT_HOME)
    assert said["people"] == [] and said["title"] == "Nobody in South"
