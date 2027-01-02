"""Specifications of an estimation: other ways to write its models, fitted to the same survey, compared, and written to the
project (core.estimation: specifications, comparison, writing, overview)."""

import json
import math
import os
import shutil
from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.estimation import (
    compare_specifications,
    estimation_file,
    overview,
    save_to_project,
    specifications,
)
from choicegraph.core.reporting.colour import bare
from choicegraph.core.settings import coefficient_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError
from specifications_city import FILES, HOME, coefficients, copy, make, specify
from surveydata import BODY, CSV, SPEC, ask


@pytest.fixture(scope="module")
def fitted(tmp_path_factory):
    return make(tmp_path_factory.mktemp("specifications"))


@pytest.fixture
def city(fitted, tmp_path):
    return copy(fitted, tmp_path / "all")


def after(city: Path, name: str | None) -> dict:
    cells = pl.read_csv(estimation_file.results(city, "modes", name) / "cells.csv", infer_schema_length=None)
    return {(r["name"], r["index"] or "", r["alt"] or ""): r["after"] for r in cells.iter_rows(named=True)}


def same(have: dict, want: dict) -> bool:
    return set(want) <= set(have) and all(math.isclose(have[k], v, rel_tol=1e-8, abs_tol=1e-9) for k, v in want.items())


# ---------------------------------------------------------------- fitting one
def test_a_new_one_starts_as_the_model_that_the_project_uses(city, capsys):
    (city / "project.yaml").write_text(
        (city / "project.yaml").read_text() + "coefficients: {tour_mode: {b_pass: 0.55}}\n"
    )
    assert main(["estimate", "modes", str(city), "--new", "mine"]) == 0
    assert "--specification mine" in capsys.readouterr().out
    assert (city / HOME / "mine" / f"{FILES}.yaml").read_text() == (city / SPEC).read_text()
    found = specifications.read(estimation_file.read(ProjectDecl.load(city).chain, "modes"), "mine")
    # the value of `coefficients:` is in its CSV, and no row of the project goes over that
    now = coefficients(ProjectDecl.load(city))
    assert now["b_pass", "", ""] == 0.55 and coefficients(found.over(ProjectDecl.load(city))) == now
    assert main(["estimate", "modes", str(city), "--new", "mine"]) == 2
    assert "has a specification mine already" in capsys.readouterr().err
    assert main(["estimate", "modes", str(city), "--new", "also", "--specification", "rich"]) == 0
    assert "b_rich" in (city / HOME / "also" / f"{FILES}.yaml").read_text()
    assert main(["estimate", "modes", str(city), "--new", "x", "--model", "tour_mod"]) == 2
    assert "did you mean 'tour_mode'" in capsys.readouterr().err


def test_what_is_fitted_follows_the_coefficients_that_it_has(city):
    def notes(name):
        found = estimation_file.survey(city, "modes", name)
        return {r.written for g in found.plan.groups for r in g.cells}, " ".join(found.plan.notes)

    base, _ = notes(None)
    without, said = notes("no_nest")
    assert base - without == {"mu[auto]", "mu[pt]"} and "has no mu in this specification" in said
    rich, said = notes("rich")
    assert {c.partition("[")[0] for c in rich - base} == {"b_rich"} and "fitted, each by itself" in said
    # a name that no way of writing the model has is still a mistake
    ask(city, BODY.replace("b_pass", "b_pas"))
    assert any("b_pas" in p for p in estimation_file.survey(city, "modes", "rich").problems)


def test_the_likelihood_of_each_choice_adds_up_to_that_of_the_fit(city):
    for name in (None, "rich"):
        folder = estimation_file.results(city, "modes", name)
        each = pl.read_parquet(folder / "tour_mode/likelihood.parquet")
        fit = json.loads((folder / "fit.json").read_text())["fits"][0]
        assert each.height == fit["choosers"] and (each["log_likelihood"] < 0).all()
        assert each["log_likelihood"].sum() == pytest.approx(fit["log_likelihood"]["fitted"])


# ---------------------------------------------------------------- comparing two
def compared(city, first, second):
    (one,) = compare_specifications.beside(*(estimation_file.results(city, "modes", n) for n in (first, second)))
    return one


def test_one_that_holds_the_other_is_told_by_a_ratio_and_others_by_closeness(city):
    nests = compared(city, "no_nest", None)
    assert (nests.test, nests.extra, nests.better) == (compare_specifications.RATIO, 2, "second")
    assert nests.value == pytest.approx(2 * (nests.second.log_likelihood - nests.first.log_likelihood))
    other_way = compared(city, None, "no_nest")
    assert (other_way.value, other_way.better) == (pytest.approx(nests.value), "first")
    nothing = compared(city, None, "rich")  # people did not choose by it, so it shows nothing
    assert (nothing.test, nothing.better) == (
        compare_specifications.RATIO,
        "first",
    ) and nothing.chance > compare_specifications.LEVEL
    assert "is enough: the 3 more coefficients of rich add nothing" in nothing.said("the project's", "rich")
    assert "in 100% of surveys" in replace(nothing, chance=0.9999).said("the project's", "rich")
    apart = compared(city, None, "other")
    assert apart.test == compare_specifications.CLOSENESS and apart.better is None
    assert compared(city, "other", None).value == pytest.approx(-apart.value)


def test_one_who_asks_while_it_is_kept_finds_it_whole(city, monkeypatch):
    """The page asks for the list and for the pair at once. Each finds what the other keeps whole, or not yet."""
    one, two = (estimation_file.results(city, "modes", name) for name in ("no_nest", None))
    want, seen = compare_specifications.beside(one, two), []
    monkeypatch.setattr(compare_specifications, "beside", lambda *folders: want)
    fsync = os.fsync

    def halfway(file):  # its text is written, and it is not in its place yet
        monkeypatch.setattr(os, "fsync", fsync)
        seen.append(compare_specifications.saved(one, two, city / "kept"))
        fsync(file)

    monkeypatch.setattr(os, "fsync", halfway)
    seen += [compare_specifications.saved(one, two, city / "kept") for _ in range(2)]
    assert seen == [want] * 3
    assert [f.name for f in (city / "kept").iterdir()] == [f"{one.name}__{two.name}.json"]


def test_a_model_written_another_way_says_the_same(city):
    """Twice a coefficient over half of its column: no name or number tells, only the utilities."""
    specify(
        city,
        "doubled",
        [("p.b_pass * transit_pass", "p.b_twice * 2 * transit_pass")],
        [("b_pass,,0.8", "b_twice,,0.4")],
    )
    estimation_file.run(estimation_file.survey(city, "modes", "doubled"), city, say=str)
    one = compared(city, None, "doubled")
    assert one.test == compare_specifications.SAME and "the two say the same" in one.said("a", "b")
    assert compared(city, "doubled", "rich").test == compare_specifications.RATIO


def test_fits_to_other_choices_are_not_compared(city):
    file = city.parent / "survey/inputs/tours.parquet"
    pl.read_parquet(file).slice(20).write_parquet(file)
    estimation_file.run(estimation_file.survey(city, "modes", "rich"), city, say=str)
    one = compared(city, None, "rich")
    assert one.better is None and "different choices" in one.why
    listed = {x.name: x for x in overview.listing(city, "modes")}
    assert listed["project"].same_choices and not listed["rich"].same_choices


def test_the_chance_of_a_chi_squared_number():
    # of a table: 95% points of 1, 2, 3 and 10 degrees of freedom
    for x, freedom in ((3.841, 1), (5.991, 2), (7.815, 3), (18.307, 10)):
        assert compare_specifications.chi_squared_above(x, freedom) == pytest.approx(0.05, abs=2e-5)
    assert compare_specifications.chi_squared_above(0, 3) == 1


def test_what_the_terminal_shows(city, capsys):
    assert main(["estimate", "modes", str(city), "--compare", "rich"]) == 0
    out = bare(capsys.readouterr().out)
    assert "the project's model" in out and "fits better" not in out and "is enough" in out
    row = next(line for line in out.splitlines() if "b_rich[train]" in line)
    assert row.split()[1] == "-" and row.endswith(")")
    assert (city / "runs/modes/compared/estimation__rich.json").is_file()
    assert main(["estimate", "modes", str(city), "--compare", "nothing"]) == 2


# ---------------------------------------------------------------- writing one
def test_as_a_scenario_the_project_stays(city, capsys):
    before = (city / CSV).read_text()
    assert main(["estimate", "modes", str(city), "--specification", "rich", "--keep-as", "rich_ones"]) == 0
    assert "the same model" in capsys.readouterr().out
    assert (city / CSV).read_text() == before
    assert same(coefficients(ProjectDecl.load(city, scenario="rich_ones")), after(city, "rich"))
    # the one that the fit left beside its results says the same, for a run that writes nothing to the project
    beside = estimation_file.results(city, "modes", "rich") / "modes_rich.yaml"
    assert same(coefficients(ProjectDecl.load(city, scenario=str(beside))), after(city, "rich"))
    assert main(["estimate", "modes", str(city), "--specification", "rich", "--keep-as", "rich_ones"]) == 2
    assert "already" in capsys.readouterr().err


@pytest.mark.slow  # fits a model three times: about 3 s on a slow machine of GitHub's
def test_in_place_of_the_projects_model_and_back(city, capsys):
    before = coefficients(ProjectDecl.load(city))
    (city / "scenarios").mkdir(exist_ok=True)
    (city / "scenarios/passes.yaml").write_text("coefficients: {tour_mode: {b_rich: 0.1}}\n")
    (city / "scenarios/nests.yaml").write_text("coefficients: {tour_mode: {'mu[pt]': 0.5}}\n")
    assert main(["estimate", "modes", str(city), "--specification", "rich", "--accept"]) == 0
    out = capsys.readouterr().out
    assert "kept as before_rich" in out and "no longer fits" not in out
    assert same(coefficients(ProjectDecl.load(city)), after(city, "rich"))
    # the project's model has them now, so its own estimation fits them; the scenario of its old values is gone
    assert "b_rich" in (city / "estimations/modes/estimation.yaml").read_text()
    assert not list((city / "scenarios").glob("modes_estimated*"))
    listed = {x.name: x for x in overview.listing(city, "modes")}
    assert set(listed) == {"before_rich", "no_nest", "other", "rich"} and listed["rich"].in_project
    assert listed["before_rich"].state == save_to_project.FITTED and listed["before_rich"].side.fitted == 13
    est = specifications.read(estimation_file.read(ProjectDecl.load(city).chain, "modes"), "before_rich")
    assert coefficients(est.over(ProjectDecl.load(city))) == before

    assert main(["estimate", "modes", str(city), "--specification", "no_nest", "--accept"]) == 0
    out = capsys.readouterr().out
    assert "rich/ is the model that the project had" in out and "scenario nests no longer fits the model" in out
    assert not (city / HOME / "before_no_nest").exists()
    assert not estimation_file.survey(city, "modes").problems  # its entries for the nests, and for b_rich, are left out
    assert main(["estimate", "modes", str(city), "--specification", "rich", "--accept"]) == 0
    assert (city / "estimations/modes/estimation.yaml").read_text().count("b_rich[train]") == 1


def test_the_rows_of_the_project_that_were_for_its_old_model_go(city, capsys):
    text = (city / "project.yaml").read_text()
    (city / "project.yaml").write_text(text + "# ours\ncoefficients:\n  tour_mode:\n    b_pass: 0.55  # agreed\n")
    assert main(["estimate", "modes", str(city), "--specification", "rich", "--accept"]) == 0
    assert "no longer changes tour_mode" in capsys.readouterr().out
    assert (city / "project.yaml").read_text() == text + "# ours\n"
    assert same(coefficients(ProjectDecl.load(city)), after(city, "rich"))


def test_a_project_that_extends_gets_files_of_its_own(city, capsys):
    """The values of the project below go with a null, and its files stay."""
    base = city / "project.yaml"
    base.write_text(base.read_text() + "coefficients: {tour_mode: {b_pass: 0.8}}\n")
    child, survey = city.parent / "child", city.parent / "survey"
    (child / "estimations").mkdir(parents=True)
    (child / "project.yaml").write_text("name: child\nextends: ../city\n")
    shutil.copytree(city / "estimations/modes", child / "estimations/modes")
    (survey / "project.yaml").write_text((survey / "project.yaml").read_text().replace("../city", "../child"))
    before = (city / CSV).read_text()
    assert main(["estimate", "modes", str(child), "--specification", "rich"]) == 0
    assert main(["estimate", "modes", str(child), "--specification", "rich", "--accept"]) == 0
    assert "tour_mode: null" in (child / "project.yaml").read_text()
    assert (child / "packages/travel/models/tour_mode.yaml").is_file() and (city / CSV).read_text() == before
    assert same(coefficients(ProjectDecl.load(child)), after(child, "rich"))


def test_one_that_changed_since_its_fit_is_not_written(city, capsys):
    file = city / HOME / "rich" / f"{FILES}.csv"
    file.write_text(file.read_text().replace("wtp_auto_time,,0.30", "wtp_auto_time,,0.35"))
    before = {p: p.read_bytes() for p in city.rglob("*") if p.is_file()}
    for how in (["--accept"], ["--keep-as", "mine"]):
        assert main(["estimate", "modes", str(city), "--specification", "rich", *how]) == 2
        assert "has changed since it was fitted" in capsys.readouterr().err
    assert {p: p.read_bytes() for p in city.rglob("*") if p.is_file()} == before


def test_taking_models_out_of_coefficients():
    text = "a: 1\ncoefficients:\n  # of one\n  one: x.csv\n  two:\n    b: 1\n\n    c: 2\n\n  three: y.csv\n\nz: 2\n"
    go = coefficient_rows.let_go
    assert go(text, {"two"}) == text.replace("  two:\n    b: 1\n\n    c: 2\n", "")
    assert go(text, {"one", "two", "three"}, {"one"}).split() == "a: 1 coefficients: one: null # of one z: 2".split()
    assert "coefficients" not in go("a: 1\ncoefficients:\n  one: x.csv\n", {"one"})
    with pytest.raises(SpecError, match="yourself"):
        go("coefficients: {one: x.csv, two: y.csv}\n", {"one"})
