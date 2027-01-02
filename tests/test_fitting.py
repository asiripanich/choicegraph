"""The steps before and after a calibration or an estimation: look, agree, try, compare and check the sense."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

import choicegraph as cg
import specifications_city
from choicegraph.chat import before_fitting
from choicegraph.chat.answers import Chat
from choicegraph.cli import main
from choicegraph.core.estimation import fit
from choicegraph.core.fit_checks import doubtful_values
from choicegraph.core.fit_checks.coefficient_meaning import of_model
from choicegraph.core.project import Project
from choicegraph.core.settings import calibration
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.steps.steps import ModelStep
from citydata import copy_city

pytestmark = pytest.mark.xdist_group("fitting")  # so that the city is made once
SHARES = {"modes": {"summary": {"from": "tours", "share_of": "tour_mode"}, "file": None, "tolerance": 0.02}}
MOVES = [{"rows": {"tour_mode": "asc[*/train|bus|bike]"}, "group": "alt", "move": [-3, 3], "name": "asc"}]


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The city with its survey, four specifications that are fitted and a run of it as it is."""
    at = specifications_city.make(tmp_path_factory.mktemp("fitting") / "all")
    assert main(["run", str(at / "city")]) == 0
    return at


@pytest.fixture
def city(made, tmp_path):
    return specifications_city.copy(made, tmp_path / "all")


def said(city) -> pl.DataFrame:
    return pl.read_parquet(city.parent / "survey/inputs/tours.parquet")


def calibrated(city, name="modes_to_shares", **more) -> cg.Calibration:
    """A calibration to the shares of the survey, given as a table."""
    shares = said(city)["said"].value_counts(normalize=True, name="target").rename({"said": "tour_mode"})
    targets = {"modes": {**SHARES["modes"], "file": shares}}
    return cg.Calibration(city, name, **{"targets": targets, "parameters": MOVES, **more})


# ---------------------------------------------------------------------------- look
@pytest.mark.slow
def test_a_look_counts_the_survey_beside_the_run(made):
    its, tours = cg.Estimation(made / "city", "modes"), said(made / "city")
    table = its.look()
    kept = [pl.read_parquet(p) for p in (made / "city/runs/base").rglob("tours.parquet")]  # at the start and the end
    ran = next(tours_ for tours_ in kept if "tour_mode" in tours_.columns)
    for r in table.iter_rows(named=True):
        assert r["chose"] == (tours["said"] == r["choice"]).sum() and r["people"] == tours.height
        assert r["model"] == pytest.approx((ran["tour_mode"] == r["choice"]).mean())
    assert table["observed"].sum() == pytest.approx(1)
    bike = table.row(by_predicate=pl.col("choice") == "bike", named=True)
    assert bike["clear"] and bike["gap"] < 0  # the city has a smaller coefficient of cost than the people of the survey

    by = its.look("period", together={"transit": ["train", "bus", "ferry"]})
    am = by.filter(pl.col("group") == "AM")
    there = tours.filter(pl.col("period") == "AM")["said"]
    assert am.row(by_predicate=pl.col("choice") == "transit", named=True)["observed"] == pytest.approx(
        there.is_in(["train", "bus", "ferry"]).mean()
    )
    misses = its.misses()
    assert misses["misfit"].is_sorted(descending=True) and misses["by"][0] == "person.household.income"
    assert not misses["by"].str.contains("zone|_id").any()
    with pytest.raises(cg.SpecError, match="no finished run nowhere"):
        its.look(run="nowhere")


# ---------------------------------------------------------------------------- agree
@pytest.mark.slow
def test_a_run_from_before_an_edit_and_a_column_that_is_not_there_are_told(city, capsys):
    its = cg.Estimation(city, "modes")
    with pytest.raises(cg.SpecError, match="no column said_mod of tours"):
        its.look("said_mod")
    csv = next((city / "packages").rglob("tour_mode.csv"))
    csv.write_text(csv.read_text().replace("-", "-1", 1))
    with pytest.warns(UserWarning, match="the run base is from before the project changed"):
        its.look()
    assert main(["estimate", "modes", str(city), "--look"]) == 0
    told = capsys.readouterr().out
    assert "the run base is from before the project changed" in told and "beside the saved run base" in told
    assert "Tell the person first: the run base" in Chat(city).look("tour_mode", observed="tours.said")


def test_a_survey_is_found_from_the_project_and_beside_it(city, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    models, parameters = {"tour_mode": {"observed": "tours.said"}}, [{"rows": {"tour_mode": "asc[*/bus]"}}]
    for name, survey in (("beside", "survey"), ("whole", city.parent / "survey")):
        its = cg.Estimation(city, name, survey=survey, models=models, parameters=parameters)
        assert "survey: ../../../survey" in its.file.read_text()
    with pytest.raises(cg.SpecError, match="there is no project folder elsewhere"):
        cg.Estimation(city, "none", survey="elsewhere", models=models, parameters=parameters)


@pytest.mark.slow
def test_what_may_move_has_its_kind_and_its_range(city):
    its = calibrated(city)
    targets = its.targets()
    assert targets["model"].null_count() == 0 and targets["off"].max() > 1
    moves = its.moves()
    assert moves["kind"].to_list() == ["constant"] * 3 and set(moves["down"]) == {-3} and set(moves["up"]) == {3}
    kinds = dict(its.coefficients("tour_mode").select("coefficient", "kind").iter_rows())
    assert (kinds["asc"], kinds["b_cost"], kinds["wtp_ivt"], kinds["wtp_wait"]) == ("constant", "cost", "time", "wait")
    assert kinds["mu"] == "nest" and kinds["b_one_car"] == "constant of a group"


# ---------------------------------------------------------------------------- try and compare
@pytest.mark.slow
def test_a_calibration_is_tried_in_several_ways_and_compared(city, capsys):
    its = calibrated(city)
    one = [{**MOVES[0], "group": "one"}]
    its.write("tied", parameters=one, description="one shift for all")
    assert its.tries == ["tied"] and its.compare()["state"].to_list() == ["not run yet"] * 2
    with pytest.raises(cg.SpecError, match="has a try tied already"):
        its.write("tied", parameters=one)
    with pytest.raises(cg.SpecError, match="asc.*is no cell|no cell"):
        its.write("odd", parameters=[{"rows": {"tour_mode": "asc[*/tram]"}}])
    assert its.tries == ["tied"] and not (city / "calibrations/modes_to_shares/tries/odd.yaml").exists()
    with pytest.raises(cg.SpecError, match="give this one another name"):
        calibrated(city)

    apart, tied = its.calibrate(), its.calibrate("tied")
    table = its.compare()
    assert table["try"].to_list() == ["as set up", "tied"] and table["shifts"].to_list() == [3, 1]
    assert table["met"][0] > table["met"][1] and table["furthest"][0] < table["furthest"][1]
    assert apart.folder.name == "modes_to_shares" and tied.folder.name == "modes_to_shares.tied"
    assert its.result("tied").targets.equals(tied.targets)
    both = its.compare("as set up", "tied")
    gaps = (both["first_off"] - both["second_off"]).abs()
    assert gaps.is_sorted(descending=True) and both.height == apart.targets.height
    assert main(["calibrate", "modes_to_shares", str(city), "--compare", "tied"]) == 0
    out = capsys.readouterr().out
    assert "as set up" in out and "tied" in out and "how many tolerances" in out
    for flag in (["--look"], ["--moves"]):
        assert main(["calibrate", "modes_to_shares.tied", str(city), *flag]) == 0
    assert "one shift" not in (out := capsys.readouterr().out) and "may move" in out


@pytest.mark.slow
def test_a_specification_is_written_term_by_term_and_fitted(city, capsys):
    its = cg.Estimation(city, "modes")
    folder = its.write(
        "pm",
        add=["p.b_late[alt] * late"],
        attributes={"late": "chooser.period == 'AM'"},
        start={"b_late[train]": 0},
        drop=["b_pass"],
        nests={},
        parameters=[{"rows": {"tour_mode": "asc"}, "group": "each"}, {"rows": {"tour_mode": "b_late"}}],
    )
    spec = (folder / "travel/models/tour_mode.yaml").read_text()
    assert "late: chooser.period == 'AM'" in spec and "b_pass" not in spec and "type: mnl" in spec
    assert "# money in dollars, time valued" in spec  # the other lines stay as they were
    assert {n.partition("[")[0] for n in its.fitted("pm")["coefficient"]} != set()
    done = its.estimate("pm")
    late = done.coefficients.filter(pl.col("coefficient").str.contains("b_late"))
    assert late["status"].to_list() == ["fitted"] and abs(late["value"][0]) > 0
    assert set(done.coefficients.filter(pl.col("status") == "fitted")["model"]) == {"tour_mode"}
    row = its.compare().row(by_predicate=pl.col("specification") == "pm", named=True)
    assert row["warnings"] == done.warnings.height
    assert its.compare("project", "rich")["choices"].to_list() == [said(city).height]
    with pytest.raises(cg.SpecError, match="no term of the utilities reads b_none"):
        its.write("none", drop=["b_none"])
    assert "none" not in its.specifications
    for flag in (["--look"], ["--look", "period"], ["--coefficients"]):
        assert main(["estimate", "modes", str(city), *flag]) == 0
    assert "may be chance" in (out := capsys.readouterr().out) and "b_cost" in out


@pytest.mark.slow
def test_two_fits_are_compared_where_some_read_no_fitted_coefficient(city, monkeypatch):
    chunks, alone = fit.Data._chunks, []

    def apart(self, x, second=False):  # as those of many choosers are: who reads none of them is a chunk of their own
        for first, last, here, V, dV, more in chunks(self, x, second):
            reads = np.abs(dV).sum(axis=(1, 2)) > 0
            cuts = [0, *np.flatnonzero(np.diff(reads)) + 1, last - first]
            for a, b in zip(cuts, cuts[1:]):
                keep = slice(None) if reads[a] else slice(0)
                alone.append(len(here[keep]))
                yield first + a, first + b, here[keep], V[a:b], dV[a:b][:, :, keep], more

    its = cg.Estimation(city, "modes")
    low = {"rows": {"tour_mode": "asc[low/shared_ride|train]"}, "name": "low"}
    its.estimate("one", parameters=[{**low, "group": "one"}])
    its.estimate("each", parameters=[{**low, "group": "alt"}])
    assert "weak" not in its.result("each").warnings["rule"].to_list()  # a constant near 0 is no fault
    monkeypatch.setattr(fit.Data, "_chunks", apart)
    assert its.compare("one", "each")["models"].to_list() == ["tour_mode"] and 0 in alone


@pytest.mark.slow
def test_what_the_fit_warned_of_is_a_warning_too_and_is_said_once(city, capsys):
    its = cg.Estimation(city, "modes")
    capsys.readouterr()
    found = its.estimate("one", parameters=[{"rows": {"tour_mode": "asc[*/walk|train]"}, "group": "one"}])
    warned = found.warnings.filter(pl.col("rule") == "fit")["says"].to_list()
    assert any("is below the" in w and "fits worse than their own" in w for w in warned)
    assert capsys.readouterr().out.count("fits worse than their own") == 1
    assert Chat(city).estimate("modes", "one").count("fits worse than their own") == 1


@pytest.mark.slow
def test_an_estimation_is_set_up_from_python(city):
    how = {"survey": city.parent / "survey", "models": {"tour_mode": {"observed": "tours.said"}}}
    its = cg.Estimation(city, "cost", **how, parameters=[{"rows": {"tour_mode": "b_cost"}}])
    assert its.fitted()["coefficient"].len() == 1 and its.file.is_file()
    with pytest.raises(cg.ChoicegraphError, match="b_none"):
        cg.Estimation(city, "odd", **how, parameters=[{"rows": {"tour_mode": "b_none"}}])
    assert not (city / "estimations/odd").exists()


# ---------------------------------------------------------------------------- the sense of the numbers
@pytest.fixture(scope="module")
def mode_choice(tmp_path_factory):
    return of_model(
        Project(ProjectDecl.load(copy_city(tmp_path_factory.mktemp("sense") / "city")), build=False), "tour_mode"
    )


@pytest.mark.parametrize(
    "name, value, rule, says",
    [
        ("b_cost", 0.2, "sign", "More cost makes a choice more likely"),
        ("wtp_ivt", -0.2, "sign", "More time makes a choice more likely"),
        ("mu", 1.3, "nest", "between 0 and 1"),
        ("b_bike_dist", 0.3, "flip", "from -0.35 to 0.3"),
        ("asc", 14, "large", "all but decides the choice"),
    ],
)
def test_a_number_that_makes_no_sense_is_warned_of(mode_choice, name, value, rule, says):
    assert not doubtful_values.doubts(mode_choice)
    cells = [x for c in mode_choice if c.name == name for x in c.cells]
    before = {doubtful_values.key(x): x.value for x in cells}
    now = [
        replace(c, cells=tuple(replace(x, value=value) for x in c.cells)) if c.name == name else c for c in mode_choice
    ]
    found = {d.rule: d.says for d in doubtful_values.doubts(now, before)}
    assert says in found[rule]


# ---------------------------------------------------------------------------- the AI chat
def test_the_chat_is_told_the_weights_inside_a_time():
    ivt = {alt: f"od.{alt}_TIME + 2 * od.{alt}_WAIT" for alt in ("BUS", "TRAIN")} | {"WALK": "slow * od.WALK_TIME"}
    project = SimpleNamespace(
        _step=lambda model: (None, ModelStep.__new__(ModelStep)),
        _compiled=lambda step: (
            SimpleNamespace(attributes={"ivt": ivt, "rain": {"BUS": "c.rain"}, "slow": {"WALK": "2.5"}}),
            None,
        ),
    )
    its = pl.DataFrame({"kind": ["time", "other"], "of": ["ivt", "rain"]})
    assert before_fitting._inside(project, "tour_mode", its)[2:] == [
        "- ivt of BUS, TRAIN = od.*_TIME + 2 * od.*_WAIT",
        "- ivt of WALK = slow * od.*_TIME",
        "- slow = 2.5",
    ]


@pytest.mark.slow
def test_the_chat_looks_and_tells_no_handful(made):
    chat = Chat(made / "city", wait=60)
    assert "(look): survey" in chat.about_project()
    told = chat.look("tour_mode", observed="tours.said")
    assert "train 26.9%, model 38.2% (more than chance)" in told and "ferry" not in told and "walk" not in told
    assert "bike 19.8%;" not in told and "bike 19.8%, model" not in told  # a handful of the saved run took a bike
    assert "the model's share is not shown for" in told
    assert "- left out: 2 shares" in told and "Tell the person so" in told and "Nothing ran" in told
    drawn = {r["label"]: r for r in chat._chart["parts"][0]["rows"]}
    assert drawn["Train"]["by"] == "+11.2" and drawn["Train"]["clear"]
    assert "Ferry" not in drawn and "Bike" not in drawn, "the chart holds no more than the words"
    assert "to protect privacy" in chat._chart["note"]
    by = chat.look("tour_mode", by="period", observed="tours.said")
    assert [part["title"] for part in chat._chart["parts"]][:2] == ["Everyone", "AM"]
    assert "- AM, " in by and "ferry" not in by
    assert str(made) not in told + by


@pytest.mark.slow
@pytest.mark.parametrize(
    "how, why",
    [
        ({"by": "home_zone"}, "is no column to tell people apart by"),
        ({"where": "home_zone == 3"}, "home_zone names one place"),
        ({"where": "person == 7"}, "person names one place, one person"),
        ({"observed": "tours.home_zone"}, "home_zone names one place"),
        ({"survey": "others"}, "no survey 'others': survey"),
    ],
)
def test_the_chat_says_why_it_does_not_tell_of_one(made, how, why):
    with pytest.raises(cg.ChoicegraphError, match=why):
        Chat(made / "city").look("tour_mode", **{"observed": "tours.said", **how})


def test_what_is_left_out_can_not_be_worked_out():
    people = {"a": [300, 40, 7], "b": [200, 60, 50]}
    rows = [(g, c, n) for g, its in people.items() for c, n in zip("xyz", its)]
    told, left = before_fitting._safe(
        pl.DataFrame(rows, schema=["group", "choice", "chose"], orient="row"), "group", "choice", "chose"
    )
    # z of a is a handful, so y of a goes, and those of b, as everyone's share of y and of z is told too
    assert left == 4 and told.select("group", "choice").rows() == [("a", "x"), ("b", "x")]


def test_a_try_is_one_of_the_files_that_are_there(tmp_path):
    chain = [SimpleNamespace(folder=tmp_path)]
    for file in ("modes/calibration.yaml", "modes/tries/apart.yaml", "modes/tries/a b.yaml", "other/tries/lost.yaml"):
        (tmp_path / "calibrations" / file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "calibrations" / file).write_text("description: x\n")
    assert calibration.tries(chain, "modes") == ["apart"]
    assert not any(calibration.tries(chain, name) for name in ("..", "*", "modes/../modes", "other", ""))
    for name in ("modes.", "modes..", "modes.calibration", "modes.a b"):
        with pytest.raises(cg.ChoicegraphError, match="has no |name a folder"):
            calibration.read(chain, name)


@pytest.mark.slow
def test_the_chat_writes_tries_and_compares(city):
    chat = Chat(city, wait=60)
    goal = before_fitting.Target(
        "modes", "tours", "tour_mode", 0.02, shares={"train": 0.27, "bus": 0.08, "bike": 0.2}, source="a count"
    )
    move = before_fitting.Movable("tour_mode", ["asc[*/train|bus|bike]"], "alt", (-3, 3), "asc")
    wrote = chat.explore.write_calibration("shares", targets=[goal], parameters=[move])
    assert "may go -3 to +3" in wrote and "- modes, bike: 20.0%, give or take 2.0%; the run has 2.3%" in wrote
    chat.explore.write_calibration("shares", "tied", parameters=[replace(move, group="one")])
    assert "Its tries: tied" in chat.about_project()
    assert "target rows are met" in chat.calibrate("shares") and "target rows are met" in chat.calibrate("shares.tied")
    told = chat.explore.compare("shares", "as set up", "tied")
    assert "- as set up: 3 of 3 target rows met with 3 shifts" in told and "- tied: " in told
    assert "Where as set up and tied differ most" in told
    assert "asc" in chat.explore.changes(name="shares", attempt="tied")
    with pytest.raises(cg.ChoicegraphError, match="no calibration 'other'"):
        chat.explore.write_calibration("other", "tied", parameters=[move])


@pytest.mark.slow
def test_the_chat_writes_a_specification(city):
    chat = Chat(city, wait=60)
    cost = before_fitting.Movable("tour_mode", ["b_cost"])
    with pytest.raises(cg.ChoicegraphError, match="names one place"):
        chat.explore.write_estimation(
            "cost", models=["tour_mode"], observed={"tour_mode": "tours.home_zone"}, fitted=[cost]
        )
    wrote = chat.explore.write_estimation(
        "cost", models=["tour_mode"], observed={"tour_mode": "tours.said"}, fitted=[cost]
    )
    assert "It would fit 1 coefficients" in wrote
    late = {"attributes": {"late": "chooser.period == 'AM'"}, "start": {"b_late[train]": 0}}
    chat.explore.write_estimation("cost", "pm", add=["p.b_late[alt] * late"], fitted=[cost], **late)
    assert "finished" in chat.estimate("cost") and "finished" in chat.estimate("cost", "pm")
    told = chat.explore.compare("cost", "project", "pm")
    assert (
        "- project (the project's own model, its coefficients fitted): 1 fitted" in told
        and "- pm: " in told
        and "BIC" in told
    )
    changes = chat.explore.changes("tour_mode")
    assert "b_cost, a cost" in changes and "chooser.period" in changes and "home_zone" not in changes
    assert (
        "search the web" in changes.lower() and "http" not in changes
    )  # choicegraph itself names no value of elsewhere
