"""Why choosers chose what they chose, worked out from a saved run (core.saved.explain_choices, core.choices.rival_options)."""

import polars as pl
import pytest

import choicegraph
import day_project
import sequence_project
import shadow_project
from choicegraph import DataError, SpecError
from choicegraph.cli import main
from choicegraph.core.reporting.colour import bare, mark
from choicegraph.core.saved import explain_choices
from citydata import CITY, copy_city

OPT = ["--option", "households=60", "-q", "--no-compile"]
LABELS = """
labels:
  parking: [parking_cost]
  travel time: [wtp_ivt, wtp_auto_time]
  waiting: [wait, transfers]
"""


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """The test city run twice alike: one keeps its reasons and margins, the other keeps none."""
    proj = copy_city(tmp_path_factory.mktemp("why") / "city")
    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + LABELS)
    assert (
        main(["run", str(proj), "--name", "kept", "--option", "save.reasons=all", "--option", "save.margin=true", *OPT])
        == 0
    )
    assert main(["run", str(proj), "--name", "plain", "--option", "save.reasons=none", *OPT]) == 0
    return proj / "runs"


@pytest.fixture
def plain(runs):
    return choicegraph.load(runs / "plain")


def test_the_answer_does_not_depend_on_the_reasons_and_margins_a_run_kept(runs, plain):
    kept = choicegraph.load(runs / "kept")
    assert kept.log.reasons.height and not plain.log.reasons.height
    margins = [cg.log.choices("tour_mode")["margin"] for cg in (kept, plain)]
    assert not margins[0].null_count() and margins[1].is_null().all()
    key = {"key": plain.log.choices("tour_mode")["key"][0]}
    for ask in ({}, {"option": "walk"}, key, {**key, "detail": True}, {"what_if": True}, {**key, "what_if": True}):
        assert kept.explain("tour_mode", **ask).text == plain.explain("tour_mode", **ask).text
    assert "Note:" not in plain.explain("tour_mode").text  # nothing after the model changed what it reads


def test_one_choice_beside_its_best_rival(plain):
    choices = plain.log.choices("tour_mode")
    key, prob = choices.select("key", "prob").row(0)
    told = plain.explain("tour_mode", key=key)
    took, rival = (told.terms.filter(place=i)["option"][0] for i in (0, 1))
    first, second, blank, title = told.text.splitlines()[:4]
    assert first.startswith(f"Tour {key} took {took}")
    assert f"The model gave it {prob:.0%}." in second and rival in second
    assert not blank and title == f"Compared with {rival}:"
    # the parts add up to the utilities, whose difference is the log of the odds in a logit with no nest between them
    utilities = plain.model("tour_mode").utilities(keys=[key])
    here = dict(utilities.select("alternative", "utility").iter_rows())
    for option in (took, rival):
        assert told.terms.filter(option=option)["value"].sum() == pytest.approx(here[option])


def test_detail_is_a_table_of_every_term(plain):
    key = plain.log.choices("tour_mode").filter(pl.col("prob") < 1)["key"][0]
    text = plain.explain("tour_mode", key=key, detail=True).text
    rows = {line.split("  ")[0]: line.split()[-3:] for line in text.splitlines()}
    assert {"travel time", "utility", "random draw", "total, the highest wins", "probability"} <= set(rows)
    totals = [float(v) for v in rows["total, the highest wins"]]
    assert totals[0] == max(totals)
    table = plain.explain("tour_mode", option="walk", detail=True).text
    assert "walk less each one's best other option, averaged:" in table and "its probability" in table


def test_a_few_choices_are_a_line_each(plain):
    few = plain.log.choices("tour_mode").group_by("key").len().height
    assert few > explain_choices.EACH  # so the whole model is not one of a few
    person = plain.view("tours")["person"][0]
    text = plain.explain("tour_mode", person=person).text
    assert text.startswith("Tour ")  # one tour a person, so the full answer
    household = plain.view("persons").join(plain.view("tours"), left_on="person_id", right_on="person")
    two = household.group_by("household").len().filter(pl.col("len") > 1)["household"][0]
    lines = plain.explain("tour_mode", household=two).text.splitlines()
    assert lines[0].endswith(" tours") and all(line.startswith("  tour ") and "%);" in line for line in lines[1:])


def test_those_that_took_an_option_beside_those_that_did_not(plain):
    choices = plain.log.choices("tour_mode")
    n = plain.log.where(model="tour_mode", option="train").frame.height
    told = plain.explain("tour_mode", option="train")
    assert told.count == n
    assert told.text.startswith(f"{n} tours took train. The model expected ")
    assert "could have taken it and did not." in told.text and "The difference" in told.text
    gaps = told.terms.drop_nulls()
    assert (gaps["took"] - gaps["others"]).to_list() == pytest.approx(gaps["difference"].to_list())
    call = plain.model("tour_mode")
    p = call.probabilities().filter(pl.col("alternative") == "train")
    assert f"The model expected {p['prob'].sum():.0f}." in told.text
    assert choices.height > n


def test_every_option_with_what_the_model_expected(plain):
    told = plain.explain("tour_mode")
    assert told.text.startswith(f"{plain.log.choices('tour_mode').height} tours chose. ")
    assert told.terms["taken"].sum() == pytest.approx(told.terms["expected"].sum(), abs=0.5)
    assert "ask about one option (option=" in told.text


def test_the_command_prints_the_same(runs, plain, capsys):
    key = plain.log.choices("tour_mode")["key"][0]
    capsys.readouterr()
    assert main(["explain", str(runs / "plain"), "tour_mode", "--where", f"key={key}", "--detail"]) == 0
    assert capsys.readouterr().out == plain.explain("tour_mode", key=key, detail=True).text + "\n"


def test_a_question_with_no_choices_is_an_error(plain):
    key, option = plain.log.choices("tour_mode").select("key", "option").row(0)
    took = plain.log.models["tour_mode"].labels[option]
    other = "walk" if took != "walk" else "bike"
    with pytest.raises(DataError, match="tour_mode: the run has no choice of key -1"):
        plain.explain("tour_mode", key=-1)
    with pytest.raises(DataError, match=f"tour {key} took {took}; leave out option {other} to see why"):
        plain.explain("tour_mode", key=key, option=other)


def test_many_choices_are_sampled(plain, monkeypatch):
    n = plain.log.choices("tour_mode").height
    monkeypatch.setattr(explain_choices, "MOST", 10)
    told = plain.explain("tour_mode")
    assert f"Note: worked out from an even sample of 10 of the {n:,} choices." in told.text
    assert told.terms["taken"].sum() == n and told.terms["expected"].sum() == pytest.approx(n, abs=0.5)
    assert "The model expected about " in plain.explain("tour_mode", option="train").text


def test_a_changed_column_is_told(plain):
    homes = plain.world.snapshot().table("households")
    plain.world.update("households", homes.select("hh_id", cars=1 - pl.col("cars").clip(0, 1)))
    text = plain.explain("tour_mode").text
    assert "chances are not what the run had, because steps after the model changed what it reads" in text


def test_one_choice_with_another_chance_now_is_told_with_the_runs_alone(plain):
    homes = plain.world.snapshot().table("households")
    plain.world.update("households", homes.select("hh_id", cars=1 - pl.col("cars").clip(0, 1)))
    keys = plain.log.choices("tour_mode")["key"]
    answers = (plain.explain("tour_mode", key=key) for key in keys)
    said = next(a for a in answers if "only the run's chance" in a.text)
    text = said.text
    assert said.terms.is_empty() and "only option" not in text
    assert "only the run's chance is given for this choice, without the other options and the reasons, because" in text
    assert "The model gave it " in text
    assert "Next was" not in text and "favourite was" not in text and "Compared with" not in text


def test_a_model_that_cannot_be_called_says_so(runs, plain, monkeypatch):
    def refuse(*args, **kw):
        raise SpecError("travel.tour_mode: a step of x cannot be called on its own yet")

    monkeypatch.setattr(choicegraph.core.project.Project, "model", refuse)
    text = plain.explain("tour_mode").text
    assert "why is not known. The saved run cannot work out tour_mode again (travel.tour_mode: a step of x" in text
    assert "so run it with --option save.reasons=all" in text
    kept = choicegraph.load(runs / "kept").explain("tour_mode").text  # the reasons it kept are there still
    assert "Compared with the average option:" in kept and "why is not known" not in kept


def test_shadow_prices_are_a_term_and_prices_that_closed_zones_are_left_out(tmp_path):
    expected = choicegraph.open(shadow_project.make(tmp_path / "expected", "method: expected"))
    expected.simulate()
    told = expected.explain("workplace_location", key=1, detail=True)
    assert {"shadow price", "sample correction", "pull"} <= set(told.terms["label"]) and "Note:" not in told.text

    simulated = choicegraph.open(shadow_project.make(tmp_path / "simulated", "method: simulation"))
    simulated.simulate()
    told = simulated.explain("workplace_location")
    assert "the run keeps only its last shadow prices, which close zones that were available earlier" in told.text
    assert "cannot be made again from what the run saved" in told.text  # chosen from the sample of a later round


def test_a_time_window_goes_by_its_start_and_end(tmp_path):
    cg = choicegraph.open(sequence_project.make(tmp_path))
    cg.simulate()
    lines = cg.explain("work_schedule").text.splitlines()
    assert lines[0] == "4 tours" and all(", end " in line and "(start " in line for line in lines[1:])


def test_a_fractional_run_has_the_reasons_of_every_option():
    cg = choicegraph.open(CITY, options={"households": 60})
    cg.run_package("travel", mode="fractional")
    text = cg.explain("tour_mode", key=1001).text
    assert text.startswith("1 tour chose.") and "Compared with the average option:" in text


# ---------------------------------------------------------------- what would have changed it
def test_what_if_is_what_another_run_chooses(runs, plain):
    """`waiting` counts double when its two coefficients do, so that run, with the same seed, is the answer."""
    proj = copy_city(runs.parent.parent / "other")
    table = proj / "packages" / "travel" / "models" / "tour_mode.csv"
    text = table.read_text().replace("wtp_wait,,0.45", "wtp_wait,,0.90").replace("wtp_xfer,,3.0", "wtp_xfer,,6.0")
    assert text != table.read_text()
    table.write_text(text)
    assert main(["run", str(proj), "--name", "double", *OPT]) == 0
    before, after = (
        dict(cg.log.where(model="tour_mode").frame.select("key", "option").iter_rows())
        for cg in (plain, choicegraph.load(proj / "runs" / "double"))
    )
    moved = {key for key in before if before[key] != after[key]}
    assert moved
    told = plain.explain("tour_mode", what_if={"waiting": 2})
    assert told.text.startswith(f"If waiting counted double, {len(moved)} of the {len(before)} tours would have taken")
    assert told.terms["would"].sum() == len(before)
    for key in list(moved)[:2]:
        name = plain.log.models["tour_mode"].labels[after[key]]
        told = plain.explain("tour_mode", key=key, what_if={"waiting": 2})
        assert f"If waiting counted double, it would have taken {name}, with the same random draw." in told.text


def test_what_if_says_where_a_choice_changes(plain):
    """Just before the change it is the same choice, and just past it the other."""
    for key in plain.log.choices("tour_mode")["key"][:40]:
        turns = plain.explain("tour_mode", key=key, what_if=True).terms
        if turns.height:
            break
    label, times, option = turns.select("label", "times", "option").row(0)
    ahead = 1e-6 if times > 1 else -1e-6
    past = plain.explain("tour_mode", key=key, what_if={label: times + ahead}).terms
    assert past["option"].to_list() == [option]
    assert not plain.explain("tour_mode", key=key, what_if={label: times - ahead}).terms.height


def test_what_if_counts_those_that_come_and_go(plain):
    n = plain.log.where(model="tour_mode", option="train").frame.height
    every = plain.explain("tour_mode", option="train", what_if=True)
    assert every.text.startswith(f"{n} tours took train.") and every.count == n
    assert set(every.terms["label"]) >= {"waiting", "travel time", "parking"}
    assert "b_one_car" not in every.terms["label"]  # a yes or no
    double = every.terms.filter(label="waiting", times=2.0)["count"][0]
    assert plain.explain("tour_mode", option="train", what_if={"waiting": 2}).terms["would"].to_list() == [double]
    assert plain.explain("tour_mode", option="train", what_if={"waiting": 1}).terms["would"].to_list() == [n]


def test_what_if_on_the_command_line(runs, plain, capsys):
    ask = ["explain", str(runs / "plain"), "tour_mode"]
    capsys.readouterr()
    assert main([*ask, "--what-if"]) == 0
    assert capsys.readouterr().out == plain.explain("tour_mode", what_if=True).text + "\n"
    assert main([*ask, "--what-if", "waiting=2", "--what-if", "parking=0"]) == 0
    assert "If waiting counted double and parking counted for nothing, " in capsys.readouterr().out
    for wrong, said in (
        (["--what-if", "waitin=2"], "no amount 'waitin'; did you mean 'waiting'?"),
        (["--what-if", "waiting=-1"], "give how many times as much it counts, 0 or more"),
        (["--what-if", "--detail"], "without --detail"),
    ):
        assert main([*ask, *wrong]) != 0
        assert said in capsys.readouterr().err


def test_what_if_leaves_choices_it_cannot_make_again(plain):
    homes = plain.world.snapshot().table("households")
    plain.world.update("households", homes.select("hh_id", cars=1 - pl.col("cars").clip(0, 1)))
    assert "cannot be made again from what the run saved, so they are taken as they were" in (
        plain.explain("tour_mode", what_if=True).text
    )


def test_what_if_needs_the_draws_of_a_run(tmp_path):
    proj = copy_city(tmp_path / "city")
    with open(proj / "project.yaml", "a") as settings:
        settings.write("\nmethod: monte_carlo\n")
    cg = choicegraph.open(proj, options={"households": 60})
    cg.run_package("travel")
    with pytest.raises(SpecError, match="needs one with method: eet"):
        cg.explain("tour_mode", what_if=True)
    key = cg.log.choices("tour_mode").filter(pl.col("prob") < 1)["key"][0]
    assert "random draw" not in cg.explain("tour_mode", key=key, detail=True).text  # it drew another way
    cg = choicegraph.open(CITY, options={"households": 60})
    cg.run_package("travel", mode="fractional")
    with pytest.raises(SpecError, match="a fractional run draws no choices"):
        cg.explain("tour_mode", what_if=True)


def test_an_answer_is_marked_for_colour_and_reads_the_same_without(plain):
    key = plain.log.choices("tour_mode")["key"][0]
    for ask in ({"key": key}, {"key": key, "detail": True}, {"option": "train"}, {}, {"what_if": True}):
        told = plain.explain("tour_mode", **ask)
        assert told.marked != told.text == bare(told.marked)
    took = plain.log.models["tour_mode"].labels[plain.log.choices("tour_mode")["option"][0]]
    assert mark("taken", took) in plain.explain("tour_mode", key=key).marked


@pytest.fixture(scope="module")
def changed(tmp_path_factory):
    """A run whose later steps changed what its models chose (day_project.AFTER)."""
    return day_project.run(day_project.make_changed(tmp_path_factory.mktemp("changed") / "project"))


def test_a_choice_that_a_later_step_changed_begins_with_what_it_became(changed):
    project = choicegraph.load(changed)
    said = {
        ("trip_mode_choice", 7101): "Trip 7101 ended with BUS: a later step, by_ferry, changed the choice.",
        ("workplace_location", 71): "Person 71 ended with zone 15: a later step, moves_job, changed the choice.",
        (
            "tour_scheduling",
            710,
        ): "Tour 710 ended with 47: a later step, looks or earlier, changed the choice.",
    }
    for (model, key), first in said.items():
        for how in ({}, {"detail": True}, {"what_if": True}):
            lines = project.explain(model, key=key, **how).text.splitlines()
            assert lines[0] == first and lines[1].startswith("It first took ")
            assert not any("Note: a later step" in line for line in lines)
    assert "ended with" not in project.explain("trip_mode_choice", key=7102).text  # one that nothing changed


def test_several_choices_say_how_many_a_later_step_changed(changed, capsys):
    project = choicegraph.load(changed)
    chose = project.log.choices("trip_mode_choice")
    after = chose.join(project.view("trips"), left_on="key", right_on="trip_id")
    took = project.log._names("trip_mode_choice").option
    other = [
        key for key, option, mode in after.select("key", "option", "trip_mode").iter_rows() if took(option) != mode
    ]
    assert sorted(other) == [7101, 7103]
    note = f"Note: a later step (by_ferry) changed 2 of these {chose.height} choices afterwards; the answer is about what the model chose."
    for how in ({}, {"what_if": True}):
        assert note in project.explain("trip_mode_choice", **how).text
    assert main(["explain", str(changed), "trip_mode_choice", "--shares"]) == 0
    assert note in capsys.readouterr().out
    lines = project.explain("trip_mode_choice", tour=710).text.splitlines()
    assert ["ended with BUS" in line for line in lines if line.startswith("  trip")] == [True, False, True]
    assert "changed 2 of these 3 choices" in lines[-1]


def test_a_model_that_cannot_be_called_says_that_its_choice_was_changed(changed, monkeypatch):
    def refuse(*args, **kw):
        raise SpecError("it has no spec of its own")

    project = choicegraph.load(changed)
    monkeypatch.setattr(type(project), "model", refuse)
    text = project.explain("trip_mode_choice", key=7101).text
    assert "Note: a later step (by_ferry) changed this choice to BUS afterwards;" in text
