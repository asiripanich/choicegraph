"""A study that draws the coefficients of an estimation together (core.settings.covariance, `estimations:` of a study)."""

import io
import shutil

import numpy as np
import polars as pl
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core.settings import covariance, studies
from choicegraph.core.settings.covariance import Estimate
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.studies import ESTIMATED
from choicegraph.core.settings.study_draws import Changes
from choicegraph.errors import SpecError
from projects import write_project
from surveydata import ask, survey_of

CHOSE = {"walk": 300, "bus": 200, "car": 500}
N = sum(CHOSE.values())
DATA = f"""
import numpy as np, polars as pl

def build(world, **_):
    at = np.arange(1, {N + 1})
    world.add("households", pl.DataFrame({{"household_id": at}}))
    world.add("persons", pl.DataFrame({{"person_id": at, "said": [""] * len(at)}}))
    world.link("persons.household", at, at)
"""
ENTITIES = "entities:\n  households: {key: household_id}\n  persons: {key: person_id, attrs: [said], links: {household: {to: households}}}\n"
MODEL = """model: way
unit: persons
alternatives: [walk, bus, car]
utilities: ["p.asc[alt]"]
coefficients: way.csv
"""


@pytest.fixture(scope="module")
def estimated(tmp_path_factory):
    """A project of one model with two constants, fitted to a survey of 1,000 people, and the values accepted."""
    root = write_project(tmp_path_factory.mktemp("known") / "p", DATA, ENTITIES, "  - model: models/way.yaml\n    as: way\n", {
        "way.yaml": MODEL, "way.csv": "name,index,walk,bus,car\nasc,,0,0,\n",
    })  # fmt: skip
    people = pl.DataFrame({"person_id": np.arange(1, N + 1), "said": np.repeat(list(CHOSE), list(CHOSE.values()))})
    homes = people.select(household_id="person_id")
    survey_of(root, {"households": homes, "persons": people.with_columns(household=pl.col("person_id"))})
    ask(
        root,
        "survey: ../../survey\nmodels:\n  way: {observed: persons.said}\nparameters:\n  - {rows: {way: asc}, group: each}\n",
    )
    assert main(["estimate", "modes", str(root)]) == 0 and main(["estimate", "modes", str(root), "--accept"]) == 0
    return root


@pytest.fixture
def project(estimated, tmp_path):
    shutil.copytree(estimated, tmp_path / "p")
    return tmp_path / "p"


def changes(project, vary, scenario=None, **top) -> Changes:
    (project / "studies").mkdir(exist_ok=True)
    (project / "studies" / "s.yaml").write_text(yaml.safe_dump({"runs": 4, "vary": vary, **top}, sort_keys=False))
    decl = ProjectDecl.load(project)
    return Changes.of(studies.read(decl.chain, "s"), ProjectDecl.load(project, scenario=scenario), None)


def drawn(of: Changes, k: int, model: str = "way", **draws) -> dict[str, float]:
    """name[index] -> its value in draw k."""
    files, _ = of.files({ESTIMATED: k, **draws}, "r", "")
    rows = pl.read_csv(io.StringIO(files[f"r.{model}.csv"]), schema_overrides={"index": pl.String})
    return {n if i is None else f"{n}[{i}]": v for n, i, v in rows.iter_rows()}


def test_the_shares_of_the_draws_spread_as_those_of_a_survey_do(project):
    """A model of constants alone gives the shares of its survey, and the share p of n people is known to within
    sqrt(p (1 - p) / n), whatever the model is called."""
    of = changes(project, {"estimations": ["modes"]})
    each = [drawn(of, k) for k in range(1, 801)]
    utility = np.array([[x["asc[walk]"], x["asc[bus]"], 0] for x in each])
    share = np.exp(utility) / np.exp(utility).sum(1, keepdims=True)
    p = np.array(list(CHOSE.values())) / N
    assert share.mean(0) == pytest.approx(p, abs=0.002)
    assert np.cov(share.T) * N == pytest.approx(np.diag(p) - np.outer(p, p), abs=0.02)


def test_a_draw_is_the_same_whatever_else_varies(project):
    alone = changes(project, {"estimations": ["modes"]})
    (project / "constants.yaml").write_text("fare: 2\n")
    both = changes(project, {"constants": {"fare": {"sd": "10%"}}, "estimations": ["modes"]}, runs=9)
    assert drawn(alone, 3) == drawn(both, 3, fare=0.1) != drawn(alone, 4)
    assert both.study.movers == ("fare", ESTIMATED) and both.said(ESTIMATED) == "2 numbers of modes"
    # a constant that was moved since keeps its move, and a scenario's own value is what the change is added to
    csv = project / "packages/travel/models/way.csv"
    walk, bus = pl.read_csv(csv).select("walk", "bus").row(0)
    was = drawn(alone, 3)
    csv.write_text(f"name,index,walk,bus,car\nasc,,{walk + 1},{bus},\n")
    (project / "scenarios").mkdir(exist_ok=True)
    (project / "scenarios" / "no_bus.yaml").write_text("coefficients: {way: no_bus.csv}\n")
    (project / "scenarios" / "no_bus.csv").write_text("name,index,value\nasc,walk,5\nasc,bus,-999\n")
    now = drawn(changes(project, {"estimations": ["modes"]}), 3)
    assert now == pytest.approx({**was, "asc[walk]": was["asc[walk]"] + 1})
    there = drawn(changes(project, {"estimations": ["modes"]}, "no_bus"), 3)
    assert there == pytest.approx({"asc[walk]": was["asc[walk]"] - walk + 5, "asc[bus]": -999})


def estimate(fit, name, value, error, **more) -> Estimate:
    given = {"size": False, "lowest": -np.inf, "highest": np.inf, "within": "", "cells": (f"m: {name}",), **more}
    return Estimate(fit, name, value, error, **given)


def test_the_file_and_its_draws(tmp_path):
    """Two fits: their numbers go together within each, and not between the two."""
    rows = [
        estimate(1, "a", 1.0, 0.5), estimate(1, "b", -2.0, 1.5, highest=0.0, cells=("m: b[x|y/bus]", "n: b")),
        estimate(2, "size_jobs", 0.1, 0.2, size=True),
    ]  # fmt: skip
    first = np.array([[0.25, -0.6], [-0.6, 2.25]])
    covariance.write(tmp_path / "covariance.csv", rows, [first, np.array([[0.04]])])
    of = covariance.read(tmp_path / "covariance.csv", "e")
    assert list(of.rows) == rows
    got = np.cov(np.array([of.changes(1, k) for k in range(4000)]).T)
    assert got[:2, :2] == pytest.approx(first, abs=0.1) and got[2, 2] == pytest.approx(0.04, abs=0.004)
    assert np.abs(got[2, :2]).max() < 0.02
    assert rows[1].moved(-2, 5) == 0 and rows[1].moved(-2, 1) == -1  # it stops at its limit
    assert rows[1].moved(0.5, 1) == 0.5  # a value that is past it already goes no further
    assert rows[2].moved(0.3, -0.9) == pytest.approx(0.3 * np.exp(-9))  # a weight of a size stays above 0
    (tmp_path / "covariance.csv").write_text("fit,coefficient\n1,a\n")
    with pytest.raises(SpecError, match="estimate e again"):
        covariance.read(tmp_path / "covariance.csv", "e")


def test_the_scale_of_a_nest_stays_within_the_one_around_it(project):
    """However the two are drawn, and in whatever order the file has them."""
    rows = [
        estimate(1, "walk", 0.5, 0.4, lowest=0.01, within="way: asc[bus]", cells=("way: asc[walk]",)),
        estimate(1, "bus", 0.6, 0.4, lowest=0.01, highest=1.0, cells=("way: asc[bus]",)),
    ]
    covariance.write(project / "estimations/modes/covariance.csv", rows, [np.diag([0.16, 0.16])])
    csv = project / "packages/travel/models/way.csv"
    csv.write_text("name,index,walk,bus,car\nasc,,0.5,0.6,\n")
    of = changes(project, {"estimations": ["modes"]})
    each = np.array([list(sorted(drawn(of, k).items())) for k in range(1, 60)])[:, :, 1].astype(float)
    bus, walk = each.T
    assert (walk <= bus).all() and (walk == bus).any() and walk.min() == 0.01 and bus.max() == 1


def test_estimations_that_cannot_vary(project):
    for vary, match in [
        ({"estimations": []}, "a list of the project's estimations"),
        ({"estimations": ["mode"]}, r"s.yaml:4: vary: estimations: no estimation 'mode'.*modes"),
        ({"estimations": ["modes", "modes"]}, "names modes twice"),
        (
            {"coefficients": {"way": {"asc[bus]": {"sd": 0.1}}}, "estimations": ["modes"]},
            r"way: asc\[bus\] varies already",
        ),
        ({"coefficients": {"way": {"asc[bus]": {"sd": 0.1, "name": ESTIMATED}}}}, "is what the results call"),
    ]:
        with pytest.raises(SpecError, match=match):
            changes(project, vary)
    csv = project / "packages/travel/models/way.csv"
    text = csv.read_text()
    csv.write_text(text.replace("asc", "constant"))
    with pytest.raises(
        SpecError, match=r"has asc\[walk\] of way, which the project has no longer: estimate modes again"
    ):
        changes(project, {"estimations": ["modes"]})
    csv.write_text(text)
    (project / "estimations/modes/covariance.csv").unlink()
    with pytest.raises(SpecError, match="there is no estimations/modes/covariance.csv.*estimate modes --accept"):
        changes(project, {"estimations": ["modes"]})


@pytest.mark.slow
def test_a_whole_study_of_the_estimated_coefficients(project, capsys):
    """Real runs: nothing but the coefficients varies, so they move everything that moves."""
    summaries = "summaries:\n  ways: {from: persons, share_of: way}\n"
    (project / "packages/travel/models/summaries.yaml").write_text(summaries)
    changes(project, {"estimations": ["modes"]}, runs=6)
    assert main(["study", "s", str(project), "--at-once", "3"]) == 0
    said = capsys.readouterr().out
    assert "2 numbers of modes" in said and "drawn together, by the errors of their fit" in said
    assert f"{ESTIMATED} 100%" in said
    out = project / "runs/s"
    assert pl.read_csv(out / "inputs.csv")[ESTIMATED].to_list() == list(range(7))
    ways = pl.read_csv(out / "ranges/ways.csv").filter(value="share")
    assert (ways["high"] > ways["low"]).all() and (ways["high"] - ways["low"] < 0.1).all()
    assert "The range says nothing of whether the form of the models is right" in (out / "report.html").read_text()
