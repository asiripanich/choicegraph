"""`choicegraph estimate`: a survey of the test city whose people chose by its own coefficients, asked for them back
(core.estimation.estimate; the numbers behind it are tests/test_fit.py's)."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

import choicegraph as cg
from choicegraph.cli import main
from choicegraph.core.estimation import estimate, estimation
from choicegraph.core.estimation.fit import Fitted, ScaleOrder
from choicegraph.core.reporting.colour import bare
from choicegraph.core.settings import coefficient_rows, parameters
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.engine import _normalise_coefs
from choicegraph.errors import SpecError
from projects import rewrite
from surveydata import ask, make_city, make_survey

SPEC = "packages/travel/models/tour_mode.yaml"
HOUSEHOLDS = 1200
CSV = "packages/travel/models/tour_mode.csv"
HEAD = "survey: ../../../survey\nmodels:\n  tour_mode: {observed: tours.said}\n"
BODY = (
    HEAD
    + """parameters:
  - {rows: {tour_mode: asc}, group: each, name: asc}
  - {rows: {tour_mode: b_cost}, keep_sign: true}
  - {rows: {tour_mode: ["wtp_ivt", "wtp_wait"]}, name: wtp_time}
  - {rows: {tour_mode: [wtp_xfer, b_pass, lambda_walk, mu]}, group: each}
fixed: {tour_mode: "asc[*/ferry]"}
"""
)


@pytest.fixture(scope="module")
def tours(tmp_path_factory) -> tuple[cg.Project, pl.DataFrame]:
    """What the people of a city of 1,200 households chose."""
    project = cg.Project(ProjectDecl.load(make_city(tmp_path_factory.mktemp("estimate") / "city", HOUSEHOLDS)))
    project.run_package("travel")
    made = project.view("tours").select("tour_id", "person", "purpose", "period", pl.col("tour_mode").alias("said"))
    return project, made.with_columns(size=1.0 + pl.col("tour_id") % 3)


@pytest.fixture
def city(tours, tmp_path) -> Path:
    """The city, and its survey beside it; its cost coefficient is not the one people chose by."""
    out = make_city(tmp_path / "city", HOUSEHOLDS)
    text = (out / CSV).read_text()
    assert "b_cost,,-0.35" in text
    (out / CSV).write_text(text.replace("b_cost,,-0.35", "b_cost,,-0.15"))
    make_survey(tmp_path / "survey", tours[0], tours[1], ", said, size")
    return out


def table(city: Path, name: str = "estimates.csv") -> pl.DataFrame:
    return pl.read_csv(city / "runs/modes/estimation" / name)


def test_an_estimation_from_the_file_to_the_project(city, capsys):
    ask(city, BODY)
    assert main(["lint", str(city), "--estimation", "modes"]) == 0
    assert "fits 16 coefficients of tour_mode" in capsys.readouterr().out
    before = (city / "project.yaml").read_text(), (city / CSV).read_text()
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert "log-likelihood" in out and "--accept" in out

    got = {r["coefficient"]: r for r in table(city).iter_rows(named=True)}
    cost = got["b_cost"]
    assert cost["before"] == -0.15 and abs(cost["value"] + 0.35) < 3 * cost["standard_error"] < 0.3
    assert got["asc[*/bus]"]["status"] == "fitted" and "asc[*/ferry]" not in got
    assert got["wtp_time"]["cells"] == 4  # one number for the rides and the wait
    assert got["wtp_time"]["before"] == pytest.approx(np.mean([0.20, 0.16, 0.12, 0.45]))
    assert got["lambda_walk"]["why"] == estimate.INSIDE
    for nest, true in {"mu[auto]": 0.7, "mu[pt]": 0.6}.items():
        assert (
            got[nest]["status"] == "fitted" and abs(got[nest]["value"] - true) < 3 * got[nest]["standard_error"] < 0.6
        )
    assert got["asc[low/bus]"]["why"] == estimate.TOO_FEW and got["asc[low/bus]"]["value"] == 0.3
    report = (city / "runs/modes/estimation/report.md").read_text()
    assert "The t of a nest's scale" in report and "estimations/modes/estimation.yaml" in report
    assert "# Bundles of modes" in report

    cells = table(city, "cells.csv")
    new = {(r["name"], r["index"] or "", r["alt"] or ""): r["after"] for r in cells.iter_rows(named=True)}

    def holds(decl: ProjectDecl) -> bool:
        project = cg.Project(decl, build=False)
        said = project._compiled(project._step("tour_mode")[1])[1].coefficients.select("name", "index", "alt", "value")
        there = {(n, i, a): v for n, i, a, v in said.iter_rows()}
        return all(there[at] == pytest.approx(v, abs=1e-9) for at, v in new.items())

    assert not holds(ProjectDecl.load(city)) and holds(ProjectDecl.load(city, scenario="modes_estimated"))
    assert ((city / "project.yaml").read_text(), (city / CSV).read_text()) == before
    capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 0
    assert f"{CSV}: 16 cells written" in capsys.readouterr().out
    # the numbers beside the model are the ones it uses, and only the fitted ones are other than they were
    assert (city / "project.yaml").read_text() == before[0] and not (city / "coefficients").exists()
    was, now = before[1].splitlines(), (city / CSV).read_text().splitlines()
    changed = [(a.split(",")[0], b.split(",")[0]) for a, b in zip(was, now, strict=True) if a != b]
    assert {a for a, _ in changed} == {name for name, *_ in new} and all(a == b for a, b in changed)
    assert not list((city / "scenarios").iterdir()) and holds(ProjectDecl.load(city))
    # once more, from the values it has now: nothing is left to gain
    assert main(["estimate", "modes", str(city)]) == 0
    fits = json.loads((city / "runs/modes/estimation/fit.json").read_text())["fits"][0]["log_likelihood"]
    assert fits["fitted"] - fits["now"] < 1e-4
    assert main(["estimate", "modes", str(city), "--accept"]) == 0
    capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 2
    assert "accepted already" in capsys.readouterr().err


def test_accept_changes_each_value_where_it_stands(city, capsys):
    """In the CSV of changed rows that gives it, whatever model names it (here the second of two that read
    tour_mode.csv), and in the model's own otherwise. No other line of either changes."""
    again = (city / SPEC).read_text().replace("model: tour_mode\n", "model: tour_mode_again\n")
    (city / "packages/travel/models/tour_mode_again.yaml").write_text(again)
    package = city / "packages/travel/package.yaml"
    more = "    as: tour_mode\n  - model: models/tour_mode_again.yaml\n    as: again\n"
    package.write_text(package.read_text().replace("    as: tour_mode\n", more))
    mine = (
        "# ours\nname,index,value\n# cost, from the 2019 study\nb_cost,,-0.2\n# agreed with the client\nwtp_xfer,,4.0\n"
        'b_pass,,0.70\n"asc",* / walk ,0.90\n'
    )
    (city / "mine.csv").write_text(mine)
    (city / "project.yaml").write_text(
        (city / "project.yaml").read_text() + "coefficients:\n  tour_mode_again: mine.csv\n"
    )
    was, own = (city / "project.yaml").read_text(), (city / CSV).read_text()
    ask(city, HEAD + "parameters: [{rows: {tour_mode: [b_cost, 'asc[*/walk]', 'mu[pt]']}, group: each}]\n")
    assert main(["estimate", "modes", str(city)]) == 0
    assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert "mine.csv: 2 rows changed" in out and f"{CSV}: 1 cells written" in out
    assert (city / "project.yaml").read_text() == was and not (city / "coefficients").exists()
    cost, walk, scale = (f"{v:.10g}" for v in table(city).sort("coefficient")["value"].gather([1, 0, 2]))
    new = mine.replace("-0.2\n", f"{cost}\n").replace('"asc",* / walk ,0.90', f"asc,* / walk ,{walk}")
    assert (city / "mine.csv").read_text() == new
    assert (city / CSV).read_text() == own.replace("\nmu,pt,0.6,", f"\nmu,pt,{scale},")


def test_accept_changes_a_value_that_project_yaml_gives_itself_there(city, capsys):
    """Its number and nothing else of the file; the other values go into the model's CSV as ever."""
    project = city / "project.yaml"
    project.write_text(
        project.read_text() + "coefficients:\n  tour_mode:\n    b_cost: -0.2   # from the 2019 study\n"
        "    'asc[*/walk]' : +0.90\n    b_pass: 0.7\n"
    )
    was, own = project.read_text(), (city / CSV).read_text()
    ask(city, HEAD + "parameters: [{rows: {tour_mode: [b_cost, 'asc[*/walk]', 'mu[pt]']}, group: each}]\n")
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert "project.yaml: coefficients: b_cost, asc[*/walk] changed" in out and f"{CSV}: 1 cells written" in out
    cost, walk, scale = (f"{v:.10g}" for v in table(city).sort("coefficient")["value"].gather([1, 0, 2]))
    assert project.read_text() == was.replace(": -0.2 ", f": {cost} ").replace(": +0.90", f": {walk}")
    assert (city / CSV).read_text() == own.replace("\nmu,pt,0.6,", f"\nmu,pt,{scale},")


def test_accept_refuses_a_value_for_several_numbers_that_the_fit_tells_apart(city, capsys):
    project = city / "project.yaml"
    project.write_text(project.read_text() + "coefficients:\n  tour_mode:\n    mu[*]: 0.65\n")
    was = project.read_text()
    ask(city, HEAD + "parameters: [{rows: {tour_mode: mu}, group: each}]\n")
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 2
    assert "coefficients.tour_mode.mu[*]: stands for 2 numbers, which are no longer the same" in capsys.readouterr().err
    assert project.read_text() == was and list((city / "scenarios").iterdir())
    ask(city, HEAD + "parameters: [{rows: {tour_mode: mu}}]\n")  # one number for both, so it stays one line
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()
    (value,) = table(city)["value"].unique()
    assert project.read_text() == was.replace("0.65", f"{value:.10g}")


def test_accept_of_a_row_that_a_changed_row_splits(city, capsys):
    """The model's CSV gives both nests one scale and the project changes one of them: the other's new value goes beside
    it, as its line in the model's CSV is of both."""
    own = (city / CSV).read_text()
    own = own.replace("mu,auto,0.7", "mu,auto | pt,0.6").replace("mu,pt,0.6,,,,,,,,nest scale\n", "")
    (city / CSV).write_text(own)
    (city / "mine.csv").write_text("name,index,value\nmu,pt,0.5\n")
    with (city / "project.yaml").open("a") as f:
        f.write("coefficients: {tour_mode: mine.csv}\n")
    ask(city, HEAD + "parameters: [{rows: {tour_mode: 'mu[auto]'}}]\n")
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()
    assert (city / CSV).read_text() == own
    assert (city / "mine.csv").read_text().startswith("name,index,value\nmu,pt,0.5\nmu,auto,0.")


def test_accept_tells_of_a_model_whose_changed_rows_are_in_the_same_csv(city, capsys):
    second_model(city, csv=(city / CSV).read_text())
    project = city / "project.yaml"
    project.write_text(project.read_text() + "coefficients: {tour_mode: rows.csv, tour_mode_again: rows.csv}\n")
    (city / "rows.csv").write_text("name,index,value\nb_cost,,-0.2\n")
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()
    assert "1 rows changed; they are rows of tour_mode_again too, which gets" in capsys.readouterr().out


def test_accept_changes_no_file_of_the_project_it_extends(city, tmp_path, monkeypatch):
    """The new rows go to a CSV that its project.yaml names, and an accept that fails leaves no trace of it."""
    child, theirs = tmp_path / "child", (city / CSV).read_text()
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city\n")
    survey = tmp_path / "survey/project.yaml"
    survey.write_text(survey.read_text().replace("extends: ../city", "extends: ../child"))
    ask(child, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    assert main(["estimate", "modes", str(child)]) == 0

    def check(*asked) -> None:
        if asked[3] == "after":
            assert (child / "coefficients/tour_mode.csv").exists()
            raise SpecError("no")

    with monkeypatch.context() as patched:
        patched.setattr(estimate, "check", check)
        assert main(["estimate", "modes", str(child), "--accept"]) == 2
    assert (child / "project.yaml").read_text() == "extends: ../city\n" and not (child / "coefficients").exists()

    assert main(["estimate", "modes", str(child), "--accept"]) == 0
    assert (child / "project.yaml").read_text().endswith("coefficients:\n  tour_mode: coefficients/tour_mode.csv\n")
    assert (city / CSV).read_text() == theirs
    assert [p.name for p in (child / "coefficients").iterdir()] == ["tour_mode.csv"]


def test_accept_names_a_csv_beside_the_values_that_a_project_gives(city, tmp_path, capsys):
    """The value of a parent's that project.yaml does not give goes to a CSV of changed rows, and file: names it."""
    child = tmp_path / "child"
    child.mkdir()
    top = "extends: ../city\ncoefficients:\n  tour_mode:\n    b_pass: 0.7  # ours\n"
    (child / "project.yaml").write_text(top)
    survey = tmp_path / "survey/project.yaml"
    survey.write_text(survey.read_text().replace("extends: ../city", "extends: ../child"))
    ask(child, HEAD + "parameters: [{rows: {tour_mode: [b_cost, b_pass]}, group: each}]\n")
    assert main(["estimate", "modes", str(child)]) == 0, capsys.readouterr()
    assert main(["estimate", "modes", str(child), "--accept"]) == 0, capsys.readouterr()
    cost, own = (f"{v:.10g}" for v in table(child).sort("coefficient")["value"])
    said = top.replace("    b_pass: 0.7", f"    file: coefficients/tour_mode.csv\n    b_pass: {own}")
    assert (child / "project.yaml").read_text() == said
    assert (child / "coefficients/tour_mode.csv").read_text() == f"name,index,value\nb_cost,,{cost}\n"


def test_accept_takes_the_values_the_scenario_holds_now(city, capsys):
    """What `run --scenario` runs is what is accepted: a value changed in the scenario by hand is the one written."""
    ask(city, HEAD + "parameters: [{rows: {tour_mode: [b_cost, b_pass]}, group: name}]\n")
    assert main(["estimate", "modes", str(city)]) == 0
    rows = city / "scenarios/modes_estimated_tour_mode.csv"
    lines = rows.read_text().splitlines()
    assert [x.split(",")[0] for x in lines] == ["name", "b_cost", "b_pass"]
    rows.write_text("\n".join([lines[0], "b_cost,,-0.4", lines[2]]) + "\n")
    capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 0
    assert "tour_mode: b_cost[]: the scenario holds -0.4, not the estimation's -0.3" in capsys.readouterr().out
    assert "\nb_cost,,-0.4" in (city / CSV).read_text()


def test_accept_reads_the_csv_that_the_estimation_wrote_and_no_value_in_its_scenario(city, capsys):
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    held = city / "scenarios/modes_estimated.yaml"
    held.write_text(held.read_text().replace("modes_estimated_tour_mode.csv", "{b_cost: -0.4}"))
    was = (city / CSV).read_text()
    assert main(["estimate", "modes", str(city), "--accept"]) == 2
    assert "scenarios/modes_estimated.yaml gives values of tour_mode itself" in capsys.readouterr().err
    assert (city / CSV).read_text() == was and held.exists()


def test_a_row_of_several_keys_or_of_a_lone_star_stays_one_coefficient(city, capsys):
    """Through the scenario, the accept and the next fit."""
    text = (city / CSV).read_text()
    for old, new in {
        "mu,auto,0.7": "mu,auto | pt,0.6",
        "mu,pt,0.6,,,,,,,,nest scale\n": "",
        "b_pass,,": "b_pass,*,",
    }.items():
        assert old in text
        text = text.replace(old, new)
    (city / CSV).write_text(text)
    spec = (city / SPEC).read_text()
    (city / SPEC).write_text(spec.replace("p.b_pass *", "p.b_pass[income_group, chooser.period] *"))
    ask(city, HEAD + "parameters: [{rows: {tour_mode: [mu, 'b_pass[*/*]']}, group: each}]\n")
    assert main(["estimate", "modes", str(city)]) == 0
    first = table(city)
    assert first["coefficient"].to_list() == ["mu[auto | pt]", "b_pass[*]"] and set(first["status"]) == {"fitted"}
    assert main(["lint", str(city), "--scenario", "modes_estimated"]) == 0, capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()
    assert main(["estimate", "modes", str(city)]) == 0
    again = table(city)
    assert again["coefficient"].to_list() == first["coefficient"].to_list()
    np.testing.assert_allclose(again["value"], first["value"], rtol=1e-4)


WTP = "  - {rows: {tour_mode: [wtp_ivt, wtp_wait, wtp_xfer]}, group: name}\n"


def fitted(city: Path, parameters: str, say=lambda line: None) -> estimate.Lot:
    ask(city, HEAD + "parameters:\n" + parameters)
    (lot,) = estimation.run(estimation.survey(city, "modes"), city, say).lots
    return lot


def test_a_cost_that_starts_at_0(city):
    """There the values of time change no one's choice; where the fit takes the cost they do."""
    parameters = "  - {rows: {tour_mode: b_cost}}\n" + WTP
    usual = fitted(city, parameters)
    text = (city / CSV).read_text()
    (city / CSV).write_text(text.replace("b_cost,,-0.15", "b_cost,,0"))
    lot = fitted(city, parameters)
    assert lot.converged and [r.why for r in lot.rows] == [None] * 4 and all(r.support[0] > 9 for r in lot.rows)
    assert lot.final == pytest.approx(usual.final, abs=1e-4)
    # nothing takes this one away from 0, so nothing else can be told
    lot = fitted(city, WTP + "fixed: {tour_mode: b_cost}\n")
    assert [r.why for r in lot.rows] == [estimate.NOTHING] * 3


@pytest.mark.parametrize("size", ["nearly the same", "tells the choice"])
def test_coefficients_that_run_away_together_are_not_both_fitted(city, size):
    """The column is 10 for all but a few who never take the bike, so the constant falls as fast as its coefficient grows.
    Or all below 5 take the bike and no one else, so the two grow together, for ever."""
    spec, tours = city / SPEC, city.parent / "survey/inputs/tours.parquet"
    text = spec.read_text()
    assert "  - p.b_bike_dist[alt] * od.dist\n" in text
    spec.write_text(text.replace("p.b_bike_dist[alt] * od.dist", "p.b_bike_dist[alt] * chooser.size"))
    few = (pl.col("said") != "bike") & ((pl.col("said") != "bike").cum_sum() <= 40)
    nearly = pl.when(few).then(1.0).otherwise(10.0)
    below = pl.int_range(pl.len()) % 50 / 10 + pl.when(pl.col("said") == "bike").then(0.0).otherwise(5.0)
    rewrite(tours, lambda df: df.with_columns(size=nearly if size == "nearly the same" else below))
    lot = fitted(
        city, "  - {rows: {tour_mode: 'asc[*/bike]'}, name: asc}\n  - {rows: {tour_mode: b_bike_dist}, name: size}\n"
    )
    held, told = sorted(lot.rows, key=lambda r: r.estimate is not None)
    assert lot.converged and held.estimate is None and held.why == f"{estimate.TOGETHER}: {told.name}"
    assert abs(told.estimate) < 10 and told.se is not None and not lot.warnings


def test_a_coefficient_that_is_held_names_those_it_runs_away_with(city):
    """In each period all below 5 take the bike and no one else: its two coefficients grow without those of the other."""
    tours, periods = city.parent / "survey/inputs/tours.parquet", ["AM", "IP"]
    below = pl.int_range(pl.len()) % 50 / 10 + pl.when(pl.col("said") == "bike").then(0.0).otherwise(5.0)
    rewrite(tours, lambda df: df.with_columns(size=below))
    assert sorted(pl.read_parquet(tours)["period"].unique()) == periods
    dist, terms = (
        "  - p.b_bike_dist[alt] * od.dist\n",
        ["a[chooser.period, alt]", "b[chooser.period, alt] * chooser.size"],
    )
    (city / SPEC).write_text((city / SPEC).read_text().replace(dist, "".join(f"  - p.{t}\n" for t in terms)))
    rows = "".join(f"{name},{period},,,,,,,,0,\n" for name in "ab" for period in periods)
    (city / CSV).write_text((city / CSV).read_text().replace("b_bike_dist,,,,,,,,,-0.35,per km\n", rows))
    lot = fitted(city, "".join(f"  - {{rows: {{tour_mode: '{name}[*/bike]'}}, group: each}}\n" for name in "ab"))
    held = {r.name: r.why for r in lot.rows if r.estimate is None}
    assert held == {f"b[{p}/bike]": f"{estimate.TOGETHER}: a[{p}/bike]" for p in periods}


def test_a_cost_that_stops_at_0_is_told(city):
    (city / CSV).write_text((city / CSV).read_text().replace("b_cost,,-0.15", "b_cost,,0.1"))
    lot = fitted(city, "  - {rows: {tour_mode: b_cost}, keep_sign: true}\n")
    assert lot.converged and lot.rows[0].estimate == 0 and lot.warnings == [f"b_cost: {estimate.BEYOND}"]


def test_a_tie_of_cells_that_differ(city):
    """The report says what they were, and that one value fits worse than theirs."""
    (city / CSV).write_text((city / CSV).read_text().replace("b_cost,,-0.15", "b_cost,,-0.35"))
    lines: list[str] = []
    lot = fitted(city, "  - {rows: {tour_mode: 'asc[*/*]'}, name: asc}\n", lines.append)
    assert lot.final < lot.now and any("is below the" in line and "cells of asc" in line for line in lines)
    report = (city / "runs/modes/estimation/report.md").read_text()
    assert "| `asc` | -3 to 0.9 | " in report
    got = table(city).row(0, named=True)
    assert (got["before_lowest"], got["before_highest"]) == (-3.0, 0.9) and got["value"] is not None
    # held, its cells keep their own values, and no one number is theirs
    (city / CSV).write_text((city / CSV).read_text().replace("b_cost,,-0.35", "b_cost,,0"))
    fitted(city, WTP + "fixed: {tour_mode: b_cost}\n")
    got = {r["cells"]: r for r in table(city).iter_rows(named=True)}
    assert got[3]["status"] == got[1]["status"] == "held"
    assert got[3]["value"] is None and got[1]["value"] == got[1]["before"]
    report = (city / "runs/modes/estimation/report.md").read_text()
    assert "{wtp_ivt}` | 0.12 to 0.2 | 0 | 0 |" in report


def test_the_shares_of_the_modes(city, tours):
    lot = fitted(city, "  - {rows: {tour_mode: 'asc[*/*]'}, group: each, name: asc}\n")
    shares = {r["alternative"]: r for r in lot.shares["tour_mode"].iter_rows(named=True)}
    said = dict(tours[1]["said"].value_counts().iter_rows())
    assert {a: r["chosen"] for a, r in shares.items()} == {a: said.get(a, 0) for a in shares}
    assert sum(r["fitted"] for r in shares.values()) == pytest.approx(1)
    row = shares["walk"]
    assert abs(row["fitted"] - row["observed"]) < 0.002 < abs(row["now"] - row["observed"])
    report = (city / "runs/modes/estimation/report.md").read_text()
    percent = " | ".join(f"{100 * row[k]:.1f}" for k in ("observed", "now", "fitted"))
    assert "### Shares of tour_mode" in report and f"| walk | {row['chosen']} | {percent} |" in report


def test_a_long_fit_says_how_far_it_is(city, monkeypatch):
    now_and_then = estimation.now_and_then
    monkeypatch.setattr(estimation, "now_and_then", lambda say: now_and_then(say, every=0))
    lines: list[str] = []
    fitted(city, "  - {rows: {tour_mode: b_cost}}\n", lambda line: lines.append(bare(line)))
    steps = [line for line in lines if line.startswith("  fit: step ")]
    assert "tour_mode: writing the bundle" in lines and steps and "log-likelihood" in steps[0]
    quick: list[str] = []
    now_and_then(quick.append)("step 1")
    assert not quick


def test_accept_refuses_what_is_no_longer_true(city, capsys):
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    assert main(["estimate", "modes", str(city)]) == 0
    was = (city / "project.yaml").read_text()
    text = (city / CSV).read_text()
    (city / CSV).write_text(text.replace("b_cost,,-0.15", "b_cost,,-0.2"))
    assert main(["estimate", "modes", str(city), "--accept"]) == 2
    assert "tour_mode: b_cost is -0.2 now, not the -0.15 the fit started from" in capsys.readouterr().err
    (city / CSV).write_text(text)
    fit = city / "runs/modes/estimation/fit.json"
    fit.write_text(fit.read_text().replace('"settled": true', '"settled": false', 1))
    assert main(["estimate", "modes", str(city), "--accept"]) == 2
    assert "did not settle" in capsys.readouterr().err
    assert (city / "project.yaml").read_text() == was and not (city / "coefficients").exists()


def test_a_fit_that_did_not_settle_keeps_nothing(city, monkeypatch, capsys):
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    real = estimate.fit
    monkeypatch.setattr(estimate, "fit", lambda *a, **kw: real(*a, **{**kw, "max_steps": 1}))
    assert main(["estimate", "modes", str(city)]) == 1
    assert "DID NOT SETTLE" in capsys.readouterr().out
    assert "did not settle" in (city / "runs/modes/estimation/report.md").read_text()
    assert not (city / "scenarios").exists()


def test_a_scenario_of_the_user_is_not_replaced(city, capsys):
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    (city / "scenarios").mkdir()
    (city / "scenarios/modes_estimated.yaml").write_text("description: mine\n")
    assert main(["estimate", "modes", str(city)]) == 2
    assert "was not written by an estimation" in capsys.readouterr().err


def test_weights_count(city, tours):
    """The likelihood with the values as they are, by hand."""
    body = HEAD.replace("tours.said}", "tours.said, weight: tours.size}")
    ask(city, body + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    assert main(["estimate", "modes", str(city)]) == 0
    says = json.loads((city / "runs/modes/estimation/fit.json").read_text())["fits"][0]
    project = cg.Project(ProjectDecl.load(city))
    project.run_package("travel")
    p = project.model("tour_mode").probabilities().rename({"key": "tour_id"})
    p = tours[1].join(p, left_on=["tour_id", "said"], right_on=["tour_id", "alternative"], how="left")
    assert says["weighted"] and says["choosers"] == tours[1].height
    assert says["log_likelihood"]["now"] == pytest.approx(float((p["size"] * p["prob"].log()).sum()), rel=1e-9)
    w = tours[1]["size"].to_numpy()
    said = f"they say as much as {w.sum() ** 2 / (w**2).sum():,.0f} of equal weight"
    assert said in (city / "runs/modes/estimation/report.md").read_text()


def test_scales_that_start_in_the_wrong_order(city, monkeypatch, capsys):
    """Those of the project are in order, the mean of one number for several need not be."""

    def wrong(*a, **kw):
        raise ScaleOrder(0)

    monkeypatch.setattr(estimate, "fit", wrong)
    ask(city, HEAD + "parameters: [{rows: {tour_mode: mu}, group: each}]\n")
    assert main(["estimate", "modes", str(city)]) == 1
    assert "not fitted: mu[auto] starts at 0.7, and a nest's scale lies between 0 and" in capsys.readouterr().out


def test_the_parameters_beside_a_spec_are_the_default(city, capsys):
    ask(city, HEAD)
    assert main(["estimate", "modes", str(city)]) == 2
    said = capsys.readouterr().err
    assert "nothing says which coefficients of tour_mode to fit" in said and "tour_mode: b_cost" in said
    assert main(["lint", str(city), "--estimation", "modes"]) == 0  # the bundles can be written
    beside = (city / SPEC).with_name("tour_mode.parameters.yaml")
    beside.write_text(
        "parameters:\n- {name: cost, rows: {tour_mode: [b_cost]}, group: one}\n"
        "- {name: ride, rows: {tour_mode: [wtp_ivt]}, group: one}\nfixed: {tour_mode: ['wtp_ivt[ferry]']}\n"
    )
    assert main(["lint", str(city), "--estimation", "modes"]) == 0
    found = estimation.survey(city, "modes")
    assert [(g.name, len(g.cells)) for g in found.plan.groups] == [("cost", 1), ("ride", 2)]
    assert found.plan.source["tour_mode"].endswith("tour_mode.parameters.yaml")
    # an entry of the estimation takes the file's place whole; its fixed: holds in any case
    ask(city, HEAD + "fixed: {tour_mode: b_cost}\n")
    assert [g.name for g in estimation.survey(city, "modes").plan.groups] == ["ride"]
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_pass}, name: pass}]\n")
    found = estimation.survey(city, "modes")
    assert [g.name for g in found.plan.groups] == ["pass"] and found.plan.source["tour_mode"].startswith("estimations/")


def test_models_of_one_coefficients_file_are_fitted_together(city, tours, capsys):
    """A second step reads the file of the first: half the tours were asked of each."""
    again = (city / SPEC).read_text().replace("model: tour_mode\n", "model: tour_mode_again\n")
    (city / "packages/travel/models/tour_mode_again.yaml").write_text(again)
    package = city / "packages/travel/package.yaml"
    more = "    as: tour_mode\n  - model: models/tour_mode_again.yaml\n    as: again\n"
    package.write_text(package.read_text().replace("    as: tour_mode\n", more))
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    assert main(["lint", str(city), "--estimation", "modes"]) == 0
    assert (
        "tour_mode_again (not in this estimation) shares the coefficients file of tour_mode" in capsys.readouterr().out
    )

    half = pl.col("person") % 2 == 0
    split = tours[1].with_columns(said=pl.when(half).then("said"), size=pl.when(~half).then("said"))
    split.write_parquet(city.parent / "survey/inputs/tours.parquet")
    ask(
        city,
        HEAD + "  tour_mode_again: {observed: tours.size}\nparameters: [{rows: {tour_mode_again: b_cost}}]\n",
    )
    assert main(["estimate", "modes", str(city)]) == 0
    fit = json.loads((city / "runs/modes/estimation/fit.json").read_text())["fits"]
    assert [f["models"] for f in fit] == [["tour_mode", "tour_mode_again"]]
    assert fit[0]["choosers"] == tours[1].height
    assert [p.name for p in sorted((city / "scenarios").iterdir())] == [
        "modes_estimated.yaml",
        "modes_estimated_tour_mode.csv",
    ]
    assert table(city)["value"].item() == pytest.approx(-0.35, abs=0.1)


@pytest.mark.parametrize(
    "more, says",
    [
        ("parameters: [{rows: {tour_mod: b_cost}}]\n", "did you mean 'tour_mode'"),
        (
            "parameters: [{rows: {tour_mode: b_cots}}]\n",
            "is no cell of its coefficients file; coefficients like it: b_cost",
        ),
        ("parameters: [{rows: {tour_mode: b_cost}, link: {}}]\n", "unknown key 'link'"),
        ("fixed: b_cost\n", "gives a model its row patterns"),
        ("min_choosers: 0\n", "is a whole number from 1"),
        ("parameters: [{rows: {tour_mode: b_cost}, bounds: [0, 1]}]\n", "outside bounds"),
    ],
)
def test_mistakes_are_named(city, capsys, more, says):
    ask(city, HEAD + more)
    code = main(["lint", str(city), "--estimation", "modes"])
    said = capsys.readouterr()
    assert code in (1, 2) and says in said.out + said.err


def second_model(city: Path, spec: str = "tour_mode_again", csv: str | None = None) -> None:
    """Another step of the city, which reads the same coefficients file unless it has its own (csv: its text)."""
    models = city / "packages/travel/models"
    text = (city / SPEC).read_text().replace("model: tour_mode\n", f"model: {spec}\n")
    if csv is not None:
        text = text.replace("coefficients: tour_mode.csv", f"coefficients: {spec}.csv")
        (models / f"{spec}.csv").write_text(csv)
    (models / f"{spec}.yaml").write_text(text)
    file = city / "packages/travel/package.yaml"
    more = f"    as: tour_mode\n  - model: models/{spec}.yaml\n    as: again\n"
    file.write_text(file.read_text().replace("    as: tour_mode\n", more))


def lint(city: Path, capsys) -> tuple[str, int]:
    code = main(["lint", str(city), "--estimation", "modes"])
    said = capsys.readouterr()
    return said.out + said.err, code


def test_a_tie_of_values_that_differ_is_told(city, capsys):
    ask(city, HEAD + "parameters: [{rows: {tour_mode: asc}}]\n")
    said, code = lint(city, capsys)
    assert code == 0
    assert "parameters[0]: tour_mode: asc gives one value to 10 cells that differ now (-3 to 0.9); group: each" in said
    ask(city, HEAD + "parameters: [{rows: {tour_mode: asc}, group: each}, {rows: {tour_mode: b_cost}}]\n")
    assert "gives one value" not in lint(city, capsys)[0]
    ask(city, HEAD + "parameters: [{rows: {tour_mode: asc}, keep_sign: true}]\n")
    said, code = lint(city, capsys)
    assert code == 1 and "tour_mode: asc is one value for cells of both signs (-3 to 0.9)" in said
    more = "fixed: {tour_mode: ['asc[*/train|bus|shared_ride|walk|bike]', 'asc[high/bike]']}\n"  # leaves 0.2, ferry's
    ask(city, HEAD + "parameters: [{rows: {tour_mode: asc}, keep_sign: true}]\n" + more)
    assert lint(city, capsys)[1] == 0


def test_a_cells_own_name_that_picks_more_is_told(city, capsys):
    each = "parameters: [{rows: {tour_mode: asc}, group: each}]\n"
    ask(city, HEAD + each + "fixed: {tour_mode: 'asc[*/bus]'}\n")
    said, _ = lint(city, capsys)
    assert "fits 8 coefficients" in said
    assert "'asc[*/bus]' also picks asc[low/bus]; write asc[[*]/bus] for the * row alone" in said
    ask(city, HEAD + each + "fixed: {tour_mode: 'asc[[*]/bus]'}\n")
    said, _ = lint(city, capsys)
    assert "fits 9 coefficients" in said and "also picks" not in said
    ask(city, HEAD + "parameters: [{rows: {tour_mode: 'asc[*/bus]'}, group: index}]\n")  # asks for each index
    assert "also picks" not in lint(city, capsys)[0]


def test_bounds_do_not_count_the_cells_that_fixed_holds(city, capsys):
    ask(
        city,
        HEAD
        + "parameters: [{rows: {tour_mode: asc}, group: each, bounds: [-2, 2]}]\nfixed: {tour_mode: 'asc[*/bike]'}\n",
    )
    said, code = lint(city, capsys)
    assert code == 0, said
    assert "bike" not in {c.alt for g in estimation.survey(city, "modes").plan.groups for c in g.cells}


def test_nothing_left_to_fit_says_why(city, capsys):
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\nfixed: {tour_mode: b_cost}\n")
    said, code = lint(city, capsys)
    held = "tour_mode: nothing to fit: fixed: holds every cell that parameters: in estimation.yaml names"
    assert code == 1 and held in said
    assert main(["estimate", "modes", str(city)]) == 2 and held in capsys.readouterr().err
    beside = (city / SPEC).with_name("tour_mode.parameters.yaml")
    beside.write_text("fixed: {tour_mode: [asc, b_cost]}\n")
    ask(city, HEAD)
    said, code = lint(city, capsys)
    only = "tour_mode: nothing to fit: tour_mode.parameters.yaml has no parameters:; name what to fit under"
    assert code == 1 and only in said
    second_model(city, csv=(city / CSV).read_text())  # beside a model that is fitted it is a note
    again = "  tour_mode_again: {observed: tours.said}\nparameters: [{rows: {tour_mode_again: b_cost}}]\n"
    ask(city, HEAD + again)
    said, code = lint(city, capsys)
    assert code == 0 and "fits 1 coefficient of tour_mode_again" in said and f"note: {only}" in said


def test_a_model_without_coefficients(city, capsys):
    (city / "packages/travel/models/purp.yaml").write_text(
        "model: purp\nunit: tours\nalternatives: [a, b]\nprobabilities: {table: purp.csv, match: [purpose]}\n"
    )
    (city / "packages/travel/models/purp.csv").write_text("purpose,a,b\nwork,0.5,0.5\n")
    file = city / "packages/travel/package.yaml"
    file.write_text(file.read_text().replace("    as: tour_mode\n", "    as: tour_mode\n  - model: models/purp.yaml\n"))
    purp = "  purp: {observed: tours.said}\n"
    ask(city, HEAD + purp + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    said, code = lint(city, capsys)
    assert code == 0 and "purp has no coefficients to fit; only its bundle is written" in said, said
    ask(city, "survey: ../../../survey\nmodels:\n" + purp)
    assert main(["estimate", "modes", str(city)]) == 2
    assert "purp: no coefficients to fit. --bundle-only" in capsys.readouterr().err
    ask(city, HEAD + purp + "parameters: [{rows: {tour_mode: b_cost}}]\nfixed: {purp: x}\n")
    said, code = lint(city, capsys)
    assert code == 1 and "fixed.purp: the model has no coefficients file" in said


def test_the_parameters_beside_any_spec_of_a_coefficients_file_are_found(city, capsys):
    second_model(city)
    models = city / "packages/travel/models"
    (models / "tour_mode.parameters.yaml").write_text("parameters: [{rows: {tour_mode: b_cost}}]\n")
    both = ["  tour_mode: {observed: tours.said}\n", "  tour_mode_again: {observed: tours.said}\n"]
    for order in (both, both[::-1]):
        ask(city, "survey: ../../../survey\nmodels:\n" + "".join(order))
        said, code = lint(city, capsys)
        assert code == 0 and "fits 1 coefficient of tour_mode" in said, said
    (models / "tour_mode_again.parameters.yaml").write_text("parameters: [{rows: {tour_mode_again: b_pass}}]\n")
    said, code = lint(city, capsys)
    assert code == 1 and "are both of the coefficients file that tour_mode_again and tour_mode read" in said


def test_two_packages_with_a_step_of_one_name(city, capsys):
    other = city / "packages/other"
    (other / "models").mkdir(parents=True)
    (other / "package.yaml").write_text("package: other\nsteps:\n  - model: models/tour_mode.yaml\n    as: again\n")
    for file in ("entities.yaml", "models/tour_mode.yaml", "models/tour_mode.csv"):
        (other / file).write_bytes((city / "packages/travel" / file).read_bytes())
    project = city / "project.yaml"
    project.write_text(project.read_text().replace("run: [travel]", "run: [travel, other]"))
    one = HEAD.replace("  tour_mode:", "  travel.tour_mode:")
    fits = "parameters: [{rows: {tour_mode: b_cost}}]\n"
    ask(city, one + fits)
    said, code = lint(city, capsys)
    assert code == 0 and "other.tour_mode goes by the name of travel.tour_mode" in said, said
    assert main(["estimate", "modes", str(city)]) == 0
    text = (city / SPEC).read_text()
    (city / SPEC).write_text(text.replace("p.b_pass *", "0.5 * p.b_pass *"))
    capsys.readouterr()
    assert main(["estimate", "modes", str(city), "--accept"]) == 2
    assert "tour_mode has changed since the fit: its spec; fit again" in capsys.readouterr().err
    (city / SPEC).write_text(text + "\nlabels:\n  money: [b_cost]\n")  # only explain reads these
    assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()
    ask(city, one + "  other.tour_mode: {observed: tours.said}\n" + fits)
    said, code = lint(city, capsys)
    assert code == 2 and "travel.tour_mode and other.tour_mode have one step name" in said


def test_the_last_lines_of_the_command(city, capsys, monkeypatch):
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\n")
    assert main(["estimate", "modes", str(city)]) == 0
    assert f"`choicegraph estimate modes {city} --accept`" in capsys.readouterr().out
    monkeypatch.chdir(city)
    assert main(["estimate", "modes"]) == 0
    assert "`choicegraph estimate modes --accept`" in capsys.readouterr().out
    ask(city, HEAD + "parameters: [{rows: {tour_mode: b_cost}}]\nmin_choosers: 100000\n")
    assert main(["estimate", "modes"]) == 0
    assert "no coefficient could be fitted, so there are no new values" in capsys.readouterr().out


# ---------------------------------------------------------------- the pieces
COEFFICIENTS = _normalise_coefs(
    pl.DataFrame({"name": ["a", "a", "b", "c"], "index": ["x", "y", "", ""], "value": [1.0, 3.0, -2.0, 0.0]})
)


def groups(*entries: dict) -> list[parameters.Group]:
    parsed = parameters.parse(list(entries), "here", move=estimate.NO_LIMIT)
    return parameters.groups(parsed, {"m": COEFFICIENTS, "n": COEFFICIENTS})[0]


def test_limits():
    found = groups(
        {"rows": {"m": "a"}},
        {"rows": {"m": "b"}, "keep_sign": True},
        {"rows": {"m": "c"}, "move": [-1, 2], "bounds": [-0.5, None], "keep_sign": True},
    )
    x, lo, hi = estimate._limits(found)
    assert x.tolist() == [2.0, -2.0, 0.0]  # cells that differ start at their mean
    assert lo.tolist() == [-np.inf, -np.inf, -0.5] and hi.tolist() == [np.inf, 0.0, 2.0]


def test_models_that_share_a_number_are_a_lot():
    home = {"m": "m", "n": "n", "k": "k"}
    apart = groups({"rows": {"m": "a"}, "name": "one"}, {"rows": {"n": "a"}, "name": "two"})
    assert [m for m, _ in estimate.Plan(apart, home, {}).together()] == [["m"], ["n"]]
    shared = [*apart, *groups({"rows": {"m": "b", "n": "b"}})]
    assert [(m, len(g)) for m, g in estimate.Plan(shared, home, {}).together()] == [(["m", "n"], 3)]


def test_the_t_of_a_scale_is_against_the_nest_around_its_own():
    """b in a, a in the root, c in a held scale of 0.9, d at the limit a sets it; the values are 0 to 3."""
    found = groups(*[{"rows": {"m": name}} for name in "abc"]) + groups({"rows": {"m": "b"}})
    x, se = np.array([0.8, 0.5, 0.7, 0.8]), np.array([0.05, 0.1, 0.1, 0.05])
    rows = [estimate.Row(g, 1.0, v, e, kind=estimate.NEST) for g, v, e in zip(found, x, se)]
    cov = np.diag(se**2)
    cov[0, 1] = cov[1, 0] = 0.003
    scales = [(0, 0.8, -1, 1.0), (1, 0.5, 0, 0.8), (2, 0.7, -1, 0.9), (3, 0.8, 0, 0.8)]
    data = [SimpleNamespace(scales=lambda: scales)]
    estimate._against_parents(data, Fitted(x, 0.0, 0.0, True, 1, se, se < 0, cov=cov), rows)
    assert [r.t for r in rows[:3]] == pytest.approx([0.2 / 0.05, 0.3 / np.sqrt(0.0125 - 0.006), 0.2 / 0.1])
    assert rows[3].t is None and rows[3].se is None and "the nest changes nothing" in rows[3].why


def test_what_the_fit_warns_of():
    found = groups({"rows": {"m": "a"}, "group": "index"}, {"rows": {"m": "b"}}, {"rows": {"m": "c"}})
    rows = [estimate.Row(g, 0.0, 1.0) for g in found]
    nan = np.full(4, np.nan)
    done = Fitted(np.zeros(4), 0.0, 0.0, True, 1, nan, nan > 0, flat={2: [0]}, weak=[0, 1], loose=[3])
    said = estimate._warnings(rows, done)
    assert said[0] == "b has no standard error: only moves together with others where the fit ended: a[x]"
    assert "a[x], a[y] nearly only move together" in said[1] and said[2].startswith("c: it went on growing")
    done = Fitted(np.zeros(4), 0.0, 0.0, False, 1, nan, nan > 0, beyond=[2])
    assert estimate._warnings(rows, done) == [f"b: {estimate.BEYOND}"]


@pytest.mark.parametrize(
    "text",
    [
        "name: x\n",
        "name: x\ncoefficients:\n",
        "name: x\ncoefficients: {n: n.csv}\n",
        "coefficients:\n    n: n.csv\nname: x\n",
        "coefficients:\n  n: n.csv\n  k: {b: 1}\nname: x\n",
    ],
)
def test_a_file_named_in_project_yaml_leaves_the_rest(text):
    out = coefficient_rows.named("# why\n" + text, "m", "coefficients/m.csv")
    assert out.startswith("# why\n") and "m: coefficients/m.csv" in out and "name: x" in out
    assert ("n: n.csv" in out) == ("n.csv" in text)


def test_a_project_yaml_that_cannot_be_edited_is_left_alone():
    with pytest.raises(SpecError, match="name the changed rows yourself"):
        coefficient_rows.named("coefficients: {\n  n: n.csv}\n", "m", "m.csv")
    with pytest.raises(SpecError, match="name the changed rows yourself"):
        coefficient_rows.named("coefficients:\n  m: {file: n.csv, b: 1}\n", "m", "m.csv")
    with pytest.raises(SpecError, match=r"write the new values yourself, under coefficients: \(m: b 2\)"):
        coefficient_rows.with_values("coefficients:\n  m:\n    b:\n      1\n", {("m", "b"): 2.0})


@pytest.mark.parametrize(
    "text, want",
    [
        ("coefficients:\n  m:\n    b: 1  # why\n", "coefficients:\n  m:\n    file: m.csv\n    b: 2.5  # why\n"),
        ("coefficients: {n: {b: 1}, m: {b: 1}}\n", "coefficients: {n: {b: 1}, m: {file: m.csv, b: 2.5}}\n"),
        ("coefficients:\n  m: {bb: 1, 'b': -1.0e-3}\n", "coefficients:\n  m: {file: m.csv, bb: 1, 'b': 2.5}\n"),
    ],
)
def test_the_values_of_a_model_in_project_yaml_change_and_get_a_file(text, want):
    out = coefficient_rows.with_values(text, {("m", "b"): 2.5})
    assert coefficient_rows.named(out, "m", "m.csv") == want
