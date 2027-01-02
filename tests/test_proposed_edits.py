"""An edit of a utility that an AI assistant proposes: what is refused, what the person saves, tries in a scenario or discards, and
that nothing is written before they do."""

import pytest

import toll_city
from choicegraph.chat.answers import Chat
from choicegraph.core.check.graph import describe
from choicegraph.errors import SpecError
from choicegraph.ui import change_log_page, proposed_edits
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace

STEP, MODEL = "travel.tour_mode", toll_city.MODEL
ONE_CAR = "p.b_one_car[alt] * (hh.cars == 1)"
FROM_65 = {
    "do": "add",
    "formula": "p.b_from_65[alt] * (person.age >= 65)",
    "start": "walk=-0.5",
    "label": "Aged 65 or over",
}


@pytest.fixture
def asks(tmp_path) -> Answers:
    return Answers(Workspace(toll_city.make(tmp_path / "city")))


def propose(asks: Answers, **edit) -> dict:
    return asks.proposed.propose({"step": STEP, **edit})


def decide(asks: Answers, act: str, **more) -> dict:
    now = asks.proposed.shown()
    return asks.proposed.decide({"number": now["number"], "turn": now["turn"], "act": act, **more})


def files(asks: Answers) -> dict:
    root = asks.workspace.root
    its = (p for p in root.rglob("*") if p.is_file() and "history" not in p.parts and p.suffix in (".yaml", ".csv"))
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in its}


def terms(asks: Answers) -> list[str]:
    return [text for _, text, _, on in proposed_edits.terms_of(asks.workspace, STEP)[0] if on]


@pytest.mark.parametrize(
    ("edit", "why"),
    [
        ({"do": "change", "term": 3, "formula": "p.b_one_car[alt] * (hh.carz == 1)"}, "did you mean 'cars'"),
        ({"do": "change", "term": 3, "formula": "p.b_one_car[alt] * (hh.cars <= <= 1)"}, "cannot parse"),
        ({"do": "change", "term": 3, "formula": "p.b_one_karr[alt] * (hh.cars == 1)"}, "did you mean 'b_one_car'"),
        ({"do": "change", "term": 3, "formula": ONE_CAR}, "says that already"),
        ({"do": "change", "term": 3, "formula": "p.b_one_car[alt]", "start": "walk=1"}, "write_scenario"),
        ({"do": "change", "term": 9, "formula": "1"}, "one of the 6 terms"),
        ({"do": "switch_on", "term": 3}, "on already"),
        ({"do": "delete", "term": 3}, "do is change, add, switch_off, switch_on"),
        ({**FROM_65, "start": ""}, "give start"),
        ({**FROM_65, "start": "-0.5"}, "for each alternative"),
        ({**FROM_65, "start": "-0.7", "why": "less likely to walk"}, 'start="walk=-0.7"'),
        ({**FROM_65, "start": "wlak=-0.5"}, "did you mean 'walk'"),
        ({**FROM_65, "start": "walk=low"}, "not a number"),
    ],
)
def test_what_would_not_run_is_refused_with_what_to_do(asks, edit, why):
    before = files(asks)
    assert why in propose(asks, **edit)["refused"]
    assert asks.proposed.shown() == {"number": 0} and files(asks) == before


def test_several_changes_wait_as_one_and_are_saved_and_undone_whole(asks):
    before, was = files(asks), terms(asks)
    propose(asks, do="change", term=3, formula="p.b_one_car[alt] * (hh.cars <= 1)", why="One car or none")
    propose(asks, do="switch_off", term=4)
    propose(asks, **{**FROM_65, "start": "walk=-9"})
    now = propose(asks, **FROM_65, assistant="claude-ai")  # the AI mends what it proposed: no second term
    assert [e["do"] for e in now["edits"]] == ["change", "switch_off", "add"]
    assert files(asks) == before

    decide(asks, "save", starts={"2/0": "-0.7"})  # which the person typed
    assert terms(asks) == [*was[:2], "p.b_one_car[alt] * (hh.cars <= 1)", *was[4:], FROM_65["formula"]]
    csv = (asks.workspace.root / MODEL).with_suffix(".csv").read_text(encoding="utf-8")
    assert "b_from_65,,,0,0,0,0,0,-0.7,0," in csv
    assert "- p.b_from_65[alt] * (person.age >= 65)  # Aged 65 or over" in files(asks)[MODEL]
    assert asks.proposed.shown()["state"] == "saved" and not describe(asks.workspace.root).problems
    row = change_log_page.shown(asks.workspace, {})["rows"][0]
    assert row["how"] == "proposed by an AI chat (Claude), saved in the app" and row["note"] == "One car or none"

    asks.workspace.undo({"last": True, "again": False, "open": {"step": STEP, "file": None}})
    assert files(asks) == before


def test_a_scenario_has_the_edit_and_what_the_project_changes_besides(asks):
    root = asks.workspace.root
    with (root / "project.yaml").open("a", encoding="utf-8") as f:
        f.write("\ncoefficients: {tour_mode: {b_cost: -0.9}}\n")
    before = files(asks)
    assert propose(asks, **FROM_65)["name"] == "tour_mode_edit"
    with pytest.raises(SpecError, match="toll already"):
        decide(asks, "try", name="toll")
    decide(asks, "try", name="older_walk")
    after = files(asks)
    made = after.keys() - before.keys()
    assert made == {
        f"scenarios/older_walk{rest}" for rest in (".yaml", *(f"/travel/models/tour_mode.{x}" for x in ("csv", "yaml")))
    }
    assert {k: after[k] for k in before} == before
    assert "b_cost,,-0.9," in after["scenarios/older_walk/travel/models/tour_mode.csv"]
    assert not describe(root, scenario="older_walk").problems
    assert propose(asks, **FROM_65)["name"] == "tour_mode_edit"


def test_a_term_that_is_the_same_for_every_alternative_is_marked(asks):
    alike = {"do": "add", "formula": "p.b_from_65 * (person.age >= 65)", "start": "-0.5"}
    assert propose(asks, **alike)["edits"][0]["alike"]
    for formula in ("p.b_pass * transfers", "p.b_one_car[alt] * hh.cars", "p.b_pass * transit_pass"):  # these differ
        assert not propose(asks, do="add", formula=formula)["edits"][-1]["alike"], formula


def test_nothing_is_written_over_what_changed_since(asks):
    spec = asks.workspace.root / MODEL
    listed = terms(asks)
    propose(asks, do="change", term=3, formula="p.b_one_car[alt] * (hh.cars <= 1)", listed=listed)
    first = asks.proposed.shown()
    propose(asks, do="switch_off", term=4)
    with pytest.raises(SpecError, match="changed since the page read it"):  # the card that was read had one change
        asks.proposed.decide({"number": first["number"], "turn": first["turn"], "act": "save"})
    toll_city.edit(spec, (ONE_CAR, "p.b_one_car[alt] * (hh.cars == 2)"))
    assert "changed since the AI read them" in asks.proposed.shown()["stale"]
    with pytest.raises(SpecError, match="changed since"):
        decide(asks, "save")
    assert "hh.cars == 2" in spec.read_text(encoding="utf-8")
    decide(asks, "discard")
    assert "ask coefficients again" in propose(asks, do="switch_off", term=3, listed=listed)["refused"]


def test_one_proposal_waits_at_a_time(asks):
    propose(asks, **FROM_65)
    assert "waits in the app" in asks.proposed.propose({"step": "travel.work_destination", "do": "add"})["refused"]
    decide(asks, "discard")
    with pytest.raises(SpecError):
        decide(asks, "save")


def test_the_chat_is_told_the_terms_and_what_the_person_decided(asks, monkeypatch):
    chat = Chat(asks.workspace.root)
    said = chat.coefficients("tour_mode")
    assert f"3: B one car: {ONE_CAR}" in said and "The alternatives: drive_alone" in said
    monkeypatch.setattr(chat.app, "address", lambda: ("", False))
    monkeypatch.setattr(chat.app, "propose", asks.proposed.propose)
    monkeypatch.setattr(chat.app, "proposal", asks.proposed.shown)
    monkeypatch.setattr(chat.app, "front", lambda: None)
    monkeypatch.setattr(chat, "open_app", lambda **_: "")
    said = chat.propose_edit("tour_mode", **FROM_65, why="Walking is harder from 65")
    assert "NOTHING IS SAVED" in said and "walk starts at -0.5" in said
    with pytest.raises(SpecError, match="Nothing was proposed"):
        chat.propose_edit("tour_mode", do="switch_on", term=1)
    assert "NOTHING IS SAVED" in chat.current_page()
    decide(asks, "save")
    assert "The person saved 1 change of tour_mode to the project" in chat.current_page()


@pytest.mark.parametrize(
    ("formula", "start"),
    [
        ("p.b_from_65[walk] * (person.age >= 65)", "-0.5"),
        ("p.b_from_65['WALK'] * (person.age >= 65)", "-0.5"),
        ("p.b_from_65[alt] * (person.age >= 65) * (alt == 'walk')", "-0.5"),
        ("p.b_from_65[alt] * (person.age >= 65) and alt == 'walk'", "-0.5"),
        ("p.b_from_65[alt] * (person.age >= 65)", "[walk] = -0.5"),
    ],
)
def test_a_coefficient_of_one_alternative_is_read_as_small_models_write_it(asks, formula, start):
    shown = propose(asks, **{**FROM_65, "formula": formula, "start": start})
    edit = shown["edits"][0]
    assert edit["now"] == FROM_65["formula"]
    assert [(s["alternative"], s["value"]) for s in edit["starts"]] == [("walk", "-0.5")]


def test_a_formula_that_says_more_of_the_alternatives_is_not_rewritten(asks):
    of_two = "p.b_from_65[alt] * (person.age >= 65) * (alt == 'walk') + p.b_from_65[alt] * (person.age < 18)"
    assert "for each alternative" in propose(asks, **{**FROM_65, "formula": of_two, "start": "-0.5"})["refused"]
