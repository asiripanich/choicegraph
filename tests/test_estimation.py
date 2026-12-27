"""Estimation bundles (core.estimation): what a survey's people chose beside what each model computes."""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph as cg
from choicegraph.cli import main
from choicegraph.core.estimation import bundle, estimation
from choicegraph.core.estimation.bundle import Bundle, positions
from choicegraph.core.reporting.colour import bare
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from choicegraph.testing import LOG_DIGITS
from citydata import copy_city, copy_loop
from mtcdata import copy_slice, copy_starter
from projects import rewrite
from surveydata import ask, make_city, make_survey


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """(the folder, the city's project after its run): the survey is what its people did."""
    at = tmp_path_factory.mktemp("estimation")
    city = make_city(at / "city")
    project = cg.Project(ProjectDecl.load(city))
    project.run_package("travel")
    return at, project


@pytest.fixture(scope="module")
def tours(ran) -> pl.DataFrame:
    made = ran[1].view("tours").select("tour_id", "person", "purpose", "period", "tour_mode")
    assert made["tour_mode"].null_count() == 0
    return made


@pytest.fixture(scope="module")
def written(ran, tours):
    """The city's bundle, written once, and what it says it holds."""
    at, project = ran
    make_survey(at / "survey", project, tours.rename({"tour_mode": "said"}), ", said")
    ask(project.decl.root, "survey: ../../../survey\nmodels:\n  tour_mode: {observed: tours.said}\n")
    out, done = estimation.write_bundles(estimation.survey(project.decl.root, "modes"), project.decl.root, say=str)
    return Bundle(out / "tour_mode"), done[0]


@pytest.fixture
def lint(ran, tours, tmp_path, capsys):
    """Lint an estimation on a survey of its own: (what it printed, its exit code)."""

    def run(body: str, attrs: str = "", more: pl.DataFrame | None = None, change=None) -> tuple[str, int]:
        copy = tmp_path / "city"
        if not copy.exists():
            make_city(copy)
            make_survey(tmp_path / "survey", ran[1], tours if more is None else more, attrs)
            if change:
                change(tmp_path / "survey")
        ask(copy, body)
        code = main(["lint", str(copy), "--estimation", "modes"])
        said = capsys.readouterr()
        return (said.out + said.err).replace("\\", "/"), code

    return run


BODY = "survey: ../../../survey\nmodels:\n"


# ---------------------------------------------------------------- the bundle
def engine(project: cg.Project) -> pl.DataFrame:
    u = project.model("tour_mode").utilities()
    return u.filter(pl.col("utility").is_finite())


def together(b: Bundle, theirs: pl.DataFrame, values=None) -> tuple[np.ndarray, np.ndarray]:
    """The bundle's utilities and the engine's, row for row; both must have the same rows."""
    mine = b.utilities(values).rename({b.key: "key"})
    both = mine.join(theirs, on=["key", "alternative"], how="inner", suffix="_engine", validate="1:1")
    assert both.height == mine.height == theirs.height
    return both["utility"].to_numpy(), both["utility_engine"].to_numpy()


def test_a_bundle_gives_the_utilities_of_the_run(ran, tours, written):
    b, says = written
    assert says.written == says.choosers == tours.height
    mine, theirs = together(b, engine(ran[1]))
    np.testing.assert_allclose(mine, theirs, rtol=0, atol=1e-12)
    chosen = b.utilities().filter("chosen").join(tours, on="tour_id")
    assert chosen.height == tours.height
    assert (chosen["alternative"] == chosen["tour_mode"].cast(pl.String)).all()


def test_other_values_give_what_the_engine_gives_with_them(ran, written):
    b, _ = written
    value = b.coefficients["value"].to_numpy().copy()
    names = b.coefficients["name"].to_list()
    index = b.coefficients["index"].to_list()
    value[names.index("b_cost")] = -0.2  # it multiplies the values of time too
    value[names.index("wtp_wait")] = 0.9
    row = next(i for i, (n, x) in enumerate(zip(names, index)) if n == "asc" and x == "low")
    value[row] = 1.25  # one group's constant, whose other groups read other rows
    changed = {"b_cost": -0.2, "wtp_wait": 0.9, f"asc[low/{b.coefficients['alt'][row]}]": 1.25}
    call = ran[1].model("tour_mode").with_coefficients(changed)
    mine, theirs = together(b, call.utilities().filter(pl.col("utility").is_finite()), value)
    np.testing.assert_allclose(mine, theirs, rtol=0, atol=1e-12)
    assert not np.allclose(mine, together(b, engine(ran[1]))[0])


def test_a_bundle_says_what_it_is(written):
    b, _ = written
    assert b.about["alternatives"][0] == "drive_alone"
    assert b.about["held"] == ["p.lambda_walk"]  # inside a term: no column can stand for it
    assert {n["name"]: n["members"] for n in b.about["nests"]}["auto"] == ["drive_alone", "shared_ride"]
    assert b.about["coefficients"]["b_cost*wtp_wait"] == "p.b_cost * p.wtp_wait"
    assert set(b.effective()) == set(b.about["coefficients"])
    assert b.choosers["household"].null_count() == 0
    assert {"home_zone", "dest_zone", "period"} <= set(b.choosers.columns)
    assert json.loads((b.folder / bundle.FILE).read_text())["written"] == b.choosers.height


def test_small_chunks_write_the_same_bundle(ran, written, tmp_path):
    at, project = ran
    b, _ = written
    found = estimation.survey(project.decl.root, "modes")
    found.decl.__dict__["chunk_mb"] = 0.05
    out, _ = estimation.write_bundles(found, tmp_path, say=str)
    small = Bundle(out / "tour_mode")
    assert len(list(small.parts())) > 1
    assert small.utilities().equals(b.utilities())
    assert small.choosers.equals(b.choosers) and small.parameters.equals(b.parameters)


def test_who_is_left_out_and_why(ran, tours, tmp_path, capsys):
    at, project = ran
    city = make_city(tmp_path / "city")
    open_ = engine(project).select(pl.col("key").alias("tour_id"), "alternative")
    everyone = tours["tour_id"]
    no_ferry = everyone.filter(~everyone.is_in(open_.filter(alternative="ferry")["tour_id"].implode()))
    odd = {
        everyone[0]: (None, 1.0),
        everyone[1]: ("taxi", 1.0),
        everyone[2]: ("bus", 0.0),
        everyone[3]: ("bus", None),
        no_ferry.filter(~no_ferry.is_in(everyone[:4].implode()))[0]: ("ferry", 1.0),
    }
    rows = tours.with_columns(pl.col("tour_mode").cast(pl.String).alias("said")).with_row_index()
    said = [odd.get(k, (m, 2.0))[0] for k, m in rows.select("tour_id", "said").iter_rows()]
    weight = [odd.get(k, (None, 2.0))[1] for k in rows["tour_id"]]
    more = tours.drop("tour_mode").with_columns(said=pl.Series(said), expansion=pl.Series(weight))
    make_survey(tmp_path / "survey", project, more, ", said, expansion")
    ask(city, BODY + "  tour_mode: {observed: tours.said, weight: tours.expansion}\n")
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    out = capsys.readouterr().out
    b = Bundle(city / "runs/modes/estimation/tour_mode")
    left = dict(pl.read_parquet(b.folder / "left_out.parquet").select("tour_id", "reason").iter_rows())
    keys = list(odd)
    assert left == {
        keys[0]: bundle.NOT_OBSERVED,
        keys[1]: bundle.NOT_AN_ALTERNATIVE,
        keys[2]: bundle.NO_WEIGHT,
        keys[3]: bundle.NO_WEIGHT,
        keys[4]: bundle.NOT_AVAILABLE,
    }
    assert b.choosers.height == tours.height - 5 and set(b.choosers["weight"]) == {2.0}
    assert f"left out 1: {bundle.NOT_AN_ALTERNATIVE}: taxi 1" in out
    assert "left out 1" in (b.folder.parent / "report.md").read_text()
    assert not (city / "runs/modes/estimation.partial").exists()


def test_switched_off_and_blank(ran):
    """A -999 term switches an alternative off, against the chooser's best and not against 0."""

    class Bound:
        n = 4
        drawn = None
        avail = np.ones((4, 3), bool)
        blank = np.zeros(4, bool)

        @staticmethod
        def utilities():
            nan, inf = np.nan, np.inf
            return np.array([[0.0, -999.0, -inf], [-2000.0, -2001.0, -inf], [0.0, nan, 1.0], [-inf, -inf, -inf]])

    r, c, found = bundle._alternatives(Bound, np.array([1, 1, 0, 0]))
    assert found[bundle.SWITCHED_OFF].tolist() == [True, False, False, True]
    assert found[bundle.BLANK].tolist() == [False, False, True, False]
    assert found[bundle.NONE_AVAILABLE].tolist() == [False, False, False, True]
    assert list(zip(r.tolist(), c.tolist())) == [(1, 0), (1, 1)]


def test_a_blank_value_that_decides_an_availability_leaves_the_chooser_out(ran, tours, tmp_path, capsys):
    """The other alternatives alone would be a choice set nobody had."""
    city = make_city(tmp_path / "city")
    spec = city / "packages/travel/models/tour_mode.yaml"
    assert "  walk: od.dist <= 3\n" in spec.read_text()
    spec.write_text(spec.read_text().replace("walk: od.dist <= 3", "walk: chooser.x >= 0"))
    x = [None if i % 50 == 0 else 1.0 for i in range(tours.height)]
    make_survey(tmp_path / "survey", ran[1], tours.with_columns(said="tour_mode", x=pl.Series(x)), ", said, x")
    ask(city, BODY + "  tour_mode: {observed: tours.said}\n")
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    b = Bundle(city / "runs/modes/estimation/tour_mode")
    left = pl.read_parquet(b.folder / "left_out.parquet")
    assert left["tour_id"].to_list() == tours["tour_id"].gather_every(50).to_list()
    assert left["reason"].unique().to_list() == [bundle.BLANK]
    assert "choosers have an availability that a blank value decides" in capsys.readouterr().out


def test_choosers_without_a_link_or_a_period_are_left_out(ran, tours, tmp_path, capsys):
    """A run stops at them, and so did the estimation."""
    city = make_city(tmp_path / "city")
    entities = city / "packages/travel/entities.yaml"
    entities.write_text(entities.read_text().replace("person: {to: persons}", "person: {to: persons, missing: ok}"))
    keys = tours["tour_id"]
    gone = {"person": keys[1], "period": keys[3]}
    more = tours.with_columns(pl.when(pl.col("tour_id") != k).then(pl.col(c)).alias(c) for c, k in gone.items())
    make_survey(tmp_path / "survey", ran[1], more.rename({"tour_mode": "said"}), ", said")
    ask(city, BODY + "  tour_mode: {observed: tours.said}\n")
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0, capsys.readouterr()
    left = pl.read_parquet(city / "runs/modes/estimation/tour_mode/left_out.parquet")
    assert dict(left.select("tour_id", "reason").iter_rows()) == dict.fromkeys(gone.values(), bundle.BLANK)
    out = capsys.readouterr().out
    assert "tours.person is empty for 1\n" in out and "tours.period is empty for 1\n" in out
    b = bundle.Written("m", 9, 9, 4, {bundle.BLANK: 2, bundle.NOT_AVAILABLE: 3}, blank=["tours.x is empty for 2"])
    assert [bare(line).split(":")[0].strip() for line in b.lines()[1:]] == [
        "left out 2", "tours.x is empty for 2", "left out 3"
    ]  # fmt: skip


@pytest.mark.parametrize("weights, said", [(["NA"], "in 1 rows, such as 'NA'"), (["low"] * 291, "in 291 rows")])
def test_a_weight_that_is_no_number_is_named(ran, tours, tmp_path, capsys, weights, said):
    city = make_city(tmp_path / "city")
    w = pl.Series([*weights, *["2.5"] * (tours.height - len(weights) - 1), None][: tours.height])
    make_survey(tmp_path / "survey", ran[1], tours.with_columns(said="tour_mode", w=w), ", said, w")
    ask(city, BODY + "  tour_mode: {observed: tours.said, weight: tours.w}\n")
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 1
    assert f"tour_mode: weight: tours.w is not a number {said}" in capsys.readouterr().err


def test_observed_choices_are_matched_by_label_number_and_yes_or_no():
    assert positions(pl.Series(["b", "c", None]), ["a", "b"]).tolist() == [1, -1, -1]
    assert positions(pl.Series([2.0, 1.5, None]), [1, 2]).tolist() == [1, -1, -1]
    assert positions(pl.Series([True, False]), ["pays", "free"], "free").tolist() == [1, 0]
    assert positions(pl.Series([True, False]), ["a", "b", "free"], "free").tolist() == [2, -1]


# ---------------------------------------------------------------- lint --estimation
def test_what_was_observed_must_be_declared_and_in_the_file(lint):
    said, code = lint(BODY + "  tour_mode: {observed: tours.said}\n", ", said")
    assert code == 1 and "tours.parquet has no 'said'" in said
    said, code = lint(BODY + "  travel.tour_mode:\n")
    assert code == 1 and "tours has no column 'tour_mode'" in said and "declare it" in said


def test_lint_passes_a_survey_that_holds_what_was_observed(lint, tours):
    more = tours.with_columns(said="tour_mode", w=1.0)
    said, code = lint(BODY + "  tour_mode: {observed: tours.said, weight: tours.w}\n", ", said, w", more)
    assert code == 0, said
    assert "observed: tours.said, weighted by tours.w" in said and "no problems" in said


def test_the_column_the_model_writes_is_the_default(lint):
    said, code = lint(BODY + "  tour_mode:\n", ", tour_mode")
    assert code == 0, said
    assert "observed: tours.tour_mode" in said


@pytest.mark.parametrize(
    "body, says",
    [
        ("  tour_mod: {observed: tours.purpose}\n", "did you mean 'tour_mode'"),
        ("  tour_mode: {observed: persons.age}\n", "is a choice of tours"),
        ("  tour_mode: {observed: tours.nothing}\n", "has no column 'nothing'"),
        ("  tour_mode: {observed: tours.purpose, wieght: tours.w}\n", "did you mean 'weight'"),
        ("  accessibility:\n", "accessibility is no model"),
        ("  tour_mode: {observed: said}\n", "<table>.<column>"),
        ("  tour_mode: {observed: tours.purpose, sample: 0}\n", "how many zones each chooser draws"),
        ("  tour_mode: {observed: tours.purpose, sample: 30}\n", "sample= is for a destination model"),
        ("", "models: lists the models"),
    ],
)
def test_lint_names_what_is_wrong(lint, body, says):
    said, code = lint(BODY + body)
    assert code in (1, 2) and says in said


def test_a_step_that_makes_the_surveys_rows_is_refused(lint):
    def steps(survey: Path) -> None:
        (survey / "packages/travel/package.yaml").write_text(
            "package: travel\ndescription: x\nsteps:\n  - python: steps.make_tours\n    description: tours\n"
            "    reads: [persons]\n    writes: [tours]\n"
        )

    said, code = lint(BODY + "  tour_mode: {observed: tours.purpose}\n", change=steps)
    assert code == 1 and "runs make_tours, which makes rows of tours" in said, said


def test_steps_that_overwrite_the_survey_are_one_problem_for_each_package(lint):
    def steps(survey: Path) -> None:
        (survey / "packages/travel/package.yaml").write_text(
            "package: travel\ndescription: x\nsteps:\n  - python: steps.make_tours\n    reads: [persons]\n"
            "    writes: [tours]\n  - python: steps.purposes\n    reads: [zones]\n    writes: [tours.purpose]\n"
        )
        code = (survey.parent / "city/packages/travel/steps.py").read_text()
        (survey / "packages/travel/steps.py").write_text(f"{code}\n\ndef purposes(step):\n    step.table('zones')\n")

    said, code = lint(BODY + "  tour_mode: {observed: tours.purpose}\n", change=steps)
    assert code == 1 and "modes: 1 problem\n" in said, said
    assert "make_tours, which makes rows of tours" in said and "and purposes, which writes tours.purpose" in said
    assert "take them out of this file" in said and "survey/packages/travel/package.yaml: " in said


def test_a_survey_that_runs_a_package_it_has_no_package_yaml_of(lint):
    def own_run(survey: Path) -> None:
        (survey / "packages/travel/package.yaml").unlink()
        (survey / "project.yaml").write_text((survey / "project.yaml").read_text() + "run: [travel]\n")

    said, code = lint(BODY + "  tour_mode: {observed: tours.purpose}\n", change=own_run)
    assert code == 1 and "modes: 1 problem\n" in said, said
    assert "has no such file and names travel under run:" in said and "by make_tours. Write the file" in said


def test_a_survey_with_the_projects_own_package_yaml(lint):
    """Said before what the steps that should not run lack themselves."""

    def copied(survey: Path) -> None:
        ours = survey.parent / "city/packages/travel"
        more = "  - python: steps.vigour\n    reads: [persons.vigour]\n    writes: [zones.vigour]\n"
        (survey / "packages/travel/package.yaml").write_text((ours / "package.yaml").read_text() + more)
        (survey / "packages/travel/steps.py").write_text(
            (ours / "steps.py").read_text() + "\n\ndef vigour(step): ...\n"
        )

    said, code = lint(BODY + "  tour_mode: {observed: tours.purpose}\n", change=copied)
    assert code == 1 and "modes: 1 problem\n" in said, said
    assert "the survey project runs make_tours, which makes rows of tours" in said


def test_a_column_that_a_model_chooses_is_the_surveys_to_hold(ran, tours, tmp_path, capsys):
    """Running that model would fit the others to what it draws."""
    city = make_city(tmp_path / "city")
    models = city / "packages/travel/models"
    (models / "days.yaml").write_text("model: days\nunit: tours\nalternatives: [one, two]\nutilities: ['0.5']\n")
    package = city / "packages/travel/package.yaml"
    text = package.read_text()
    mode = "  - model: models/tour_mode.yaml\n"
    package.write_text(text.replace(mode, "  - model: models/days.yaml\n    as: days\n" + mode))
    spec = models / "tour_mode.yaml"
    spec.write_text(spec.read_text().replace("* transit_pass", "* transit_pass * (chooser.days == 'two')"))
    hold_every_table(make_survey(tmp_path / "survey", ran[1], tours, ", tour_mode, days"), ran[1])
    ask(city, BODY + "  tour_mode:\n")
    assert main(["lint", str(city), "--estimation", "modes"]) == 1
    said = capsys.readouterr().out.replace("\\", "/")
    assert "survey/project.yaml: inputs.tours: tours.parquet has no 'days'" in said, said
    assert "days chooses it in a run, and the survey must hold it" in said and "under steps:" not in said


def test_a_survey_needs_no_package_yaml_whatever_our_run_says(ran, tours, tmp_path, capsys):
    """The stages and loops of our run: are not the survey's."""
    city = copy_loop(tmp_path / "city")
    project = city / "project.yaml"
    project.write_text(project.read_text().replace("households: 3000", "households: 300"))
    survey = make_survey(tmp_path / "survey", ran[1], tours, ", tour_mode")
    (survey / "packages/travel/package.yaml").unlink()
    ask(city, BODY + "  tour_mode:\n")
    assert main(["lint", str(city), "--estimation", "modes"]) == 0, capsys.readouterr().out
    assert "runs first: nothing" in capsys.readouterr().out
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    assert f"tour_mode: {tours.height} of {tours.height} choosers written" in capsys.readouterr().out


def hold_every_table(survey: Path, project: cg.Project) -> None:
    """In files of the survey, but for the incomes of the households."""
    inputs = "data: null\ninputs:\n"
    for table, links in {"zones": "", "households": "home_zone: home_zone", "persons": "household: household"}.items():
        df = project.view(table, derived=set())
        df.drop("income", strict=False).write_parquet(survey / f"inputs/{table}.parquet")
        inputs += f"  {table}: {{file: {table}.parquet, links: {{{links}}}}}\n"
    path = survey / "project.yaml"
    path.write_text(path.read_text().replace("inputs:\n", inputs))


def test_what_the_survey_lacks_is_told_with_the_step_that_makes_it(ran, tours, tmp_path, capsys):
    city = make_city(tmp_path / "city")
    package = city / "packages/travel/package.yaml"
    more = "  - python: steps.accessibility\n"
    assert package.read_text().count(more) == 1
    rich = "  - python: steps.incomes\n    reads: [persons]\n    writes: [households.income, households.wealth]\n"
    package.write_text(package.read_text().replace(more, rich + more))
    with (city / "packages/travel/steps.py").open("a") as f:
        f.write("\n\ndef incomes(step):\n    step.table('persons')\n")
    spec = city / "packages/travel/models/tour_mode.yaml"
    spec.write_text(spec.read_text().replace("(hh.cars == 1)", "(hh.cars == 1) * (hh.wealth > 0)"))
    survey = make_survey(tmp_path / "survey", ran[1], tours, ", tour_mode")
    (survey / "packages/travel/package.yaml").unlink()
    hold_every_table(survey, ran[1])
    ask(city, BODY + "  tour_mode:\n")
    assert main(["lint", str(city), "--estimation", "modes"]) == 1
    said = capsys.readouterr().out.replace("\\", "/")
    assert "survey/packages/travel/package.yaml: the models read what the survey lacks: incomes makes " in said, said
    assert "households.income" in said and "households.wealth" in said and "write this file, with that step" in said
    assert "households.parquet has no 'income'" not in said  # said once


def test_a_wrong_rename_in_the_survey_is_said_once(lint):
    """However many columns the models read from that file."""

    def misspell(survey: Path) -> None:
        rewrite(survey / "inputs/tours.parquet", lambda df: df.rename({"purpose": "why"}))
        file = survey / "project.yaml"
        file.write_text(file.read_text().replace("tours.parquet,", "tours.parquet, rename: {wy: purpose},"))

    said, code = lint(BODY + "  tour_mode:\n", ", tour_mode", change=misspell)
    assert code == 1 and said.count("rename: ") == 1 and "modes: 1 problem\n" in said, said
    assert "inputs.tours.rename: tours.parquet has no 'wy'; did you mean 'why'?" in said


def test_a_survey_package_that_does_not_load_is_the_only_problem(ran, tours, tmp_path, capsys):
    """The column its step makes is not called missing: the file already lists that step."""
    city = make_city(tmp_path / "city")
    spec = city / "packages/travel/models/tour_mode.yaml"
    spec.write_text(spec.read_text().replace("+ dest.parking_cost", "+ dest.parking_cost + 0 * dest.shops"))
    extra = city / "packages/extra"
    (extra / "models").mkdir(parents=True)
    (extra / "entities.yaml").write_text("entities:\n  zones: {key: zone_id, attrs: [shops]}\n")
    (extra / "package.yaml").write_text("package: extra\nsteps: [make_shops]\n")
    (extra / "steps.py").write_text("def make_shops(step): ...\n")
    (extra / "models/make_shops.yaml").write_text("python: steps.make_shops\nreads: [zones]\nwrites: [zones.shops]\n")
    project = city / "project.yaml"
    assert "run: [travel]" in project.read_text()
    project.write_text(project.read_text().replace("run: [travel]", "run: [extra, travel]"))
    survey = make_survey(tmp_path / "survey", ran[1], tours, ", tour_mode")
    (survey / "packages/extra").mkdir()
    (survey / "packages/extra/package.yaml").write_text("package: extra\nsteps: [make_shops, nope]\n")
    ask(city, BODY + "  tour_mode:\n")
    assert main(["lint", str(city), "--estimation", "modes"]) == 1
    said = capsys.readouterr().out
    assert "there is no models/nope.yaml" in said and "what the survey lacks" not in said, said


def test_an_input_that_only_our_runs_need_may_be_missing(lint):
    def roads(survey: Path) -> None:
        project = survey.parent / "city/project.yaml"
        project.write_text(project.read_text() + "inputs:\n  roads: {file: roads.parquet}\n")
        entities = survey.parent / "city/packages/travel/entities.yaml"
        entities.write_text(entities.read_text() + "  roads: {key: road_id, attrs: [minutes]}\n")

    said, code = lint(BODY + "  tour_mode: {observed: tours.purpose}\n", change=roads)
    assert code == 0 and "roads" not in said, said


def test_the_sample_of_our_runs_is_not_the_surveys(lint, tmp_path):
    def sample(survey: Path) -> None:
        project = survey.parent / "city/project.yaml"
        project.write_text(project.read_text() + "sample: 50\n")

    body = BODY + "  tour_mode: {observed: tours.purpose}\n"
    said, code = lint(body, change=sample)
    assert code == 0 and "sample:" not in said, said
    assert "sample" not in estimation.survey(tmp_path / "city", "modes").decl.options
    project = tmp_path / "survey/project.yaml"
    project.write_text(project.read_text() + "sample: 20\n")
    said, code = lint(body)
    assert code == 0 and "sample: 20 in its project.yaml" in said


def test_a_package_that_does_not_load_is_a_problem(lint):
    def clash(survey: Path) -> None:
        file = survey / "packages/travel/entities.yaml"
        assert "key: tour_id" in file.read_text()
        file.write_text(file.read_text().replace("key: tour_id", "key: id_of_tour"))

    said, code = lint(BODY + "  tour_mode: {observed: tours.purpose}\n", change=clash)
    assert code == 1 and "id_of_tour" in said, said


def test_values_of_the_surveys_own_are_told(lint, tmp_path):
    def own(survey: Path) -> None:
        city = survey.parent / "city"
        spec = city / "packages/travel/models/tour_mode.yaml"
        spec.write_text(spec.read_text().replace("p.b_pass * transit_pass", "p.b_pass * transit_pass * c.k"))
        (city / "constants.yaml").write_text("k: 2\nunread: 1\n")
        (survey / "constants.yaml").write_text("k: 1\nunread: 3\n")
        (survey / "packages/travel/models").mkdir()
        csv = "packages/travel/models/tour_mode.csv"
        (survey / csv).write_bytes((city / csv).read_bytes())

    body = BODY + "  tour_mode: {observed: tours.purpose}\n"
    said, code = lint(body, change=own)
    assert code == 0 and "has its own c.k (1, not 2), which tour_mode read" in said and "c.unread" not in said, said
    assert "tour_mode is fitted with the survey project's own tour_mode.csv, not your project's" in said
    (tmp_path / "survey/rows.csv").write_text("name,index,value\nb_cost,,-0.9\n")
    project = tmp_path / "survey/project.yaml"
    project.write_text(project.read_text() + "coefficients: {tour_mode: rows.csv}\n")
    said, code = lint(body)
    assert (
        code == 1 and "coefficients.tour_mode: the fit of tour_mode would start from the survey project's own" in said
    )
    project.write_text(project.read_text().replace("coefficients:", "seed: 1\n#"))
    ours = tmp_path / "city/project.yaml"  # those of our own project are what the fit starts from
    (tmp_path / "city/rows.csv").write_text("name,index,value\nb_cost,,-0.9\n")
    ours.write_text(ours.read_text() + "coefficients: {tour_mode: rows.csv}\n")
    assert lint(body)[1] == 0


def test_a_yes_or_no_in_another_column(lint, tmp_path, capsys):
    def free(survey: Path) -> None:
        travel = survey.parent / "city/packages/travel"
        (travel / "models/tour_mode.yaml").write_text(
            "model: tour_mode\nunit: tours\ncoefficients: tour_mode.csv\nalternatives: [pays, free]\n"
            "utilities:\n  - p.asc[alt]\n"
        )
        (travel / "models/tour_mode.csv").write_text("name,index,value,pays,free\nasc,,,,0.5\n")
        package = travel / "package.yaml"
        package.write_text(package.read_text().replace("as: tour_mode", "as: {is_free: free}"))
        rewrite(survey / "inputs/tours.parquet", lambda df: df.with_columns(said=pl.col("tour_mode") == "bus"))

    said, code = lint(BODY + "  tour_mode: {observed: tours.said}\n", ", said", change=free)
    assert code == 0 and "observed: tours.said (true: free)" in said, said
    assert main(["estimate", "modes", str(tmp_path / "city"), "--bundle-only"]) == 0
    b = Bundle(tmp_path / "city/runs/modes/estimation/tour_mode")
    raw = pl.read_parquet(tmp_path / "survey/inputs/tours.parquet")
    both = b.utilities().filter("chosen").join(raw, on="tour_id")
    assert both.height == raw.height and (both["said"] == (both["alternative"] == "free")).all()


def test_the_rows_of_a_grid_are_numbers(lint, tours):
    def grid(survey: Path) -> None:
        travel = survey.parent / "city/packages/travel"
        (travel / "models/tour_mode.yaml").write_text(
            "model: tour_mode\nunit: tours\ncoefficients: tour_mode.csv\n"
            "alternatives: [hours]\nalternatives_from: {grid: {start: 5..8, end: start..8}, columns: {long: end - start}}\n"
            "utilities:\n  - p.b_long * alt.long\n"
        )
        (travel / "models/tour_mode.csv").write_text("name,index,value\nb_long,,-0.1\n")

    said, code = lint(
        BODY + "  tour_mode: {observed: tours.hours}\n", ", hours", tours.with_columns(hours=3), change=grid
    )
    assert "rows of its grid, so tours.hours is a row's number, 0 to 9, and not its start" in said, said


def test_shadow_prices_left_out_of_a_choice_among_entities(tmp_path, capsys):
    city, survey = copy_city(tmp_path / "city", "travel", "housing"), tmp_path / "survey/packages/housing"
    survey.mkdir(parents=True)
    (tmp_path / "survey/project.yaml").write_text("name: survey\nextends: ../city\n")
    ask(city, BODY + "  residential_location: {observed: households.went}\n")
    assert main(["lint", str(city), "--estimation", "modes"]) == 1
    said = capsys.readouterr().out
    assert "modes: 3 problems\n" in said and "lacks: vacant_dwellings makes zones.vacant_dwellings; write this" in said
    # who moves is a choice too, which the survey observed
    assert (
        "entities.yaml: the models read households.moving, which this file must declare; household_move chooses" in said
    )
    assert "no step of travel publishes it; list the one that does in the survey project's packages/travel" in said
    (survey / "entities.yaml").write_text(
        "entities:\n  households: {key: hh_id, attrs: [moving, went]}\n  zones: {key: zone_id, attrs: [vacant_dwellings]}\n"
    )
    spec = city / "packages/housing/models/residential_location.yaml"
    spec.write_text(spec.read_text().replace("  - p.access * travel.logsum(zone, purpose=work)\n", ""))
    assert main(["lint", str(city), "--estimation", "modes"]) == 0, capsys.readouterr().out
    assert "residential_location: its shadow prices are left out" in capsys.readouterr().out


def test_the_survey_must_extend_the_project(lint):
    def alone(survey: Path) -> None:
        copy_city(survey.parent / "other")
        text = (survey / "project.yaml").read_text()
        (survey / "project.yaml").write_text(text.replace("../city", "../other"))

    said, code = lint(BODY + "  tour_mode: {observed: tours.purpose}\n", change=alone)
    assert code == 1 and "does not extend this project" in said


def test_reading_an_estimation(tmp_path):
    city = copy_city(tmp_path / "city")
    chain = ProjectDecl.load(city).chain
    with pytest.raises(SpecError, match="has no estimations"):
        estimation.read(chain, "modes")
    ask(city, "survey: ../..\nmodels: {tour_mode: }\n")
    est = estimation.read(chain, "modes")
    assert est.survey == city.resolve() and est.models == (estimation.Wanted("tour_mode"),)
    with pytest.raises(SpecError, match="did you mean 'modes'"):
        estimation.read(chain, "mode")
    ask(city, "survey: ../nowhere\nmodels: {tour_mode: }\n")
    with pytest.raises(SpecError, match="is no project folder"):
        estimation.read(chain, "modes")
    with pytest.raises(SpecError, match="name a folder"):
        estimation.read(chain, "../modes")


def test_a_saved_run_is_not_written_over(ran, written, tmp_path):
    found = estimation.survey(ran[1].decl.root, "modes")
    (tmp_path / "runs/modes").mkdir(parents=True)
    (tmp_path / "runs/modes/run.json").write_text("{}")
    with pytest.raises(SpecError, match="is a saved run"):
        estimation.write_bundles(found, tmp_path, say=str)


# ---------------------------------------------------------------- the MTC models
MTC_SURVEY = """name: survey
extends: ../mtc
skims: ../../data/skims.omx
inputs:
  zones: {file: land_use, rename: {TAZ: zone_id, COUNTY: county_id}}
  households: {file: households}
  persons: {file: persons, links: {household: household}}
  tours: {file: tours, links: {person: person, parent_tour: parent_tour}}
  trips: {file: trips, links: {tour: tour, person: person}}
  vehicles: {file: vehicles, links: {household: household}}
"""
MTC_ENTITIES = """entities:
  tours: {key: tour_id, attrs: [vehicle_occup_1, vehicle_occup_2, vehicle_occup_3_5]}
"""
MTC_PACKAGE = """package: activitysim
description: a survey with its tours and trips; only the zones' accessibility is worked out
steps:
  accessibility: [accessibility_peak, accessibility_offpeak]
"""
MTC_MODELS = {  # kind of model -> rows of the slice's survey whose choice a later step of the run took out
    "workplace_location": 0,  # every zone, a size term, a logsum of tour mode, shadow prices left out
    "auto_ownership": 0,
    "vehicle_type_choice": 0,  # a vehicle at a time, each seeing the ones before it
    "vehicle_allocation": 21,  # a choice for each number of people; escorting made 21 tours after it
    "free_parking": 0,  # a yes or no
    "non_mandatory_tour_destination": 0,
    "tour_mode_choice": 0,  # nests, a value of time per household
    "stop_frequency": 5,  # escorting adds its own stops to 5 tours
    "trip_mode_choice": 0,
}


@pytest.mark.slow
def test_mtc_models_on_a_survey_of_what_a_run_chose(tmp_path, capsys):
    """The MTC starter's people, asked what they did: every model has the utilities it had in the run."""
    data = copy_slice(tmp_path / "data")
    mtc = copy_starter(tmp_path / "mtc")
    run = cg.Project(ProjectDecl.load(mtc), run_dir=tmp_path / "scratch", options={"inputs_dir": str(data)})
    survey = tmp_path / "survey"
    (survey / "packages/activitysim").mkdir(parents=True)
    (survey / "inputs").mkdir()
    (survey / "project.yaml").write_text(MTC_SURVEY)
    (survey / "packages/activitysim/package.yaml").write_text(MTC_PACKAGE)
    (survey / "packages/activitysim/entities.yaml").write_text(MTC_ENTITIES)
    (survey / "inputs/land_use.csv").write_bytes((data / "land_use.csv").read_bytes())

    saw, order = {}, [run.declarations.packages[p].steps[i].label for p, i in run.plan.steps]
    for name in sorted(MTC_MODELS, key=order.index):
        # a model in rounds is computed on what its rounds chose, once they have
        run.run_until(name if name != "vehicle_type_choice" else order[order.index(name) + 1])
        if name == "vehicle_allocation":  # no call of its own: the run's log says how likely each choice was
            continue
        call = run.model(name, **({"shadow": None} if name == "workplace_location" else {}))
        saw[name] = call.utilities().filter(pl.col("utility").is_finite())
    run.run_until("write_trip_matrices")
    allocated = [run.log.choices(f"vehicle_allocation_{level}") for level in ("1", "2", "3_5")]
    for table in ("households", "persons", "vehicles", "tours", "trips"):
        df = run.view(table, derived=set())
        gone = [c for c in df.columns if c.startswith("school_escorting") or c in ("bundle", "weight")]
        if table == "vehicles":  # they follow from its body, age and fuel
            gone += ["Range", "MPG", "auto_operating_cost"]
        df.drop(gone).write_parquet(survey / "inputs" / f"{table}.parquet")

    ask(mtc, "survey: ../../../survey\nmodels:\n" + "".join(f"  {m}:\n" for m in MTC_MODELS))
    assert main(["lint", str(mtc), "--estimation", "modes"]) == 0, capsys.readouterr().out
    said = capsys.readouterr().out
    assert "runs first: accessibility_peak, accessibility_offpeak" in said and "(true: free)" in said
    assert main(["estimate", "modes", str(mtc), "--bundle-only"]) == 0, capsys.readouterr().out
    for name, out in MTC_MODELS.items():
        b = Bundle(mtc / "runs/modes/estimation" / name)
        left = pl.read_parquet(b.folder / "left_out.parquet")
        assert left.height == out, (name, left)
        if name == "vehicle_allocation":
            check_allocation(b, allocated)
            continue
        theirs = saw[name].filter(~pl.col("key").is_in(left[b.key].implode()))
        if name.endswith(("location", "destination", "vehicle_type_choice")):
            theirs = theirs.with_columns(pl.col("alternative").cast(pl.Int64))
        mine, engines = together(b, theirs)
        np.testing.assert_allclose(mine, engines, rtol=0, atol=1e-12, err_msg=name)


def check_allocation(b: Bundle, allocated: list[pl.DataFrame]) -> None:
    """The chance of the vehicle each tour took at each level is the one the run logged."""
    of = b.utilities().with_columns(p=pl.col("utility").exp() / pl.col("utility").exp().sum().over(b.key))
    took = of.filter("chosen").join(b.choosers.select(b.key, "tour_id", "occup"), on=b.key)
    for level, logged in zip((1.0, 2.0, 3.5), allocated):
        both = took.filter(occup=level).join(logged, left_on="tour_id", right_on="key", validate="1:1")
        assert both.height == logged.height
        # a run logs which of two vehicles of one type it was, and the tours hold the type: they are as likely
        np.testing.assert_allclose(both["p"], both["prob"], rtol=0, atol=LOG_DIGITS)


@pytest.mark.slow
def test_lint_says_which_models_need_more(tmp_path, capsys):
    mtc = copy_starter(tmp_path / "mtc")
    ask(
        mtc,
        "survey: ../..\nmodels:\n  mandatory_tour_scheduling_work: {observed: tours.start}\n  vehicle_allocation:\n",
    )
    assert main(["lint", str(mtc), "--estimation", "modes"]) == 1
    said = capsys.readouterr().out
    assert "2 problems" in said
    assert "chooses start, end, duration together, so start alone does not say which" in said
    assert "vehicle_allocation makes a choice for each of vehicle_occup_1, vehicle_occup_2, vehicle_occup_3_5" in said
