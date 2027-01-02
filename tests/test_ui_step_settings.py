"""The settings of a step in the app: a row for each, with its control and what it does (ui/step_settings.py)."""

import pytest

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.ui import step_settings
from choicegraph.ui.project_view import Workspace
from citydata import add_step, copy_city

pytestmark = pytest.mark.slow  # each reads the whole starter, which takes about 3 s of CPU time on GitHub

TOP = "name: kid\nextends: activitysim/mtc\n"
WORK = "activitysim.workplace_location"
MODEL = "packages/activitysim/models/workplace_location.yaml"


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "project.yaml").write_text(TOP, encoding="utf-8")
    return Workspace(tmp_path)


def rows(step: dict) -> dict[tuple, dict]:
    return {tuple(r["at"]): r for g in step["settings"]["groups"] for r in g["rows"]}


def put(ws, step: str, at: str, value) -> dict:
    """The rows of a step once one of them is set."""
    return rows(ws.edit(step, None, "set_row", {"at": at.split("."), "value": value})["step"])


def text(ws, file: str = "project.yaml") -> str:
    return (ws.root / file).read_text(encoding="utf-8")


def items(ws) -> list[dict]:
    return [i for g in ws.changes()["groups"] for i in g["items"]]


def test_every_setting_has_a_name_a_control_and_a_sentence(ws):
    step = ws.step(WORK)
    assert [g["title"] for g in step["settings"]["groups"]] == [
        "Which zones", "Shadow prices", "Its own settings", "The model", "The step"
    ]  # fmt: skip
    said = rows(step)
    for at, r in said.items():
        assert r["name"] and r["says"].endswith("."), at
        assert r["control"]["kind"] != "yaml" or r["rare"], at  # none of those that one sees first is a box of YAML
    size = said["spec", "sample", "size"]
    assert (size["name"], size["text"], size["from"]) == ("Zones sampled for each person", "30", "activitysim/mtc")
    assert said["shadow_pricing", "method"]["control"]["choices"][0] == ["expected", "Expected demand"]
    assert said["step", "blocks"]["control"]["kind"] == "said"  # everyone competes for the same jobs
    assert "compete for the same places" in said["step", "blocks"]["says"]


def test_a_change_goes_to_the_models_file_and_back(ws):
    said = put(ws, WORK, "spec.sample.size", "50")
    assert "sample: {size: 50, cap_at_available: true}" in text(ws, MODEL)
    size = said["spec", "sample", "size"]
    assert (size["value"], size["below"], size["written"], size["file"]) == (50, 30, True, MODEL)
    assert ("step", "spec") not in said  # the copy is of its own model, not of another
    assert [i["key"] for i in items(ws)] == [["sample"]]  # by which the page knows the row it is of
    said = put(ws, WORK, "spec.sample.size", None)  # everyone looks at every zone: nothing is left of the draw
    assert "sample:" not in text(ws, MODEL) and ("spec", "sample", "method") not in said
    said = put(ws, WORK, "spec.sample.size", 30)
    assert not (ws.root / MODEL).exists()  # as it came, what else the draw says too


def test_what_holds_without_a_key_is_not_written(ws):
    assert put(ws, WORK, "spec.sample.method", "poisson")["spec", "sample", "method"]["value"] == "poisson"
    put(ws, WORK, "spec.sample.method", "replacement")
    assert not (ws.root / MODEL).exists() and items(ws) == []


def test_a_way_to_find_shadow_prices_keeps_only_what_it_takes(ws):
    said = put(ws, WORK, "shadow_pricing.method", "ctramp")
    assert "shadow_pricing: {method: ctramp" in text(ws)
    assert ("shadow_pricing", "target_threshold") not in said and said["shadow_pricing", "damping"]["value"] == 1
    rounds = said["shadow_pricing", "max_iterations"]
    assert (rounds["text"], rounds["from"]) == ("5", "standard value")  # CTRAMP's own, not the 10 of Simulation
    said = put(ws, WORK, "shadow_pricing", False)
    assert text(ws) == TOP + "steps:\n  workplace_location:\n    shadow_pricing: null\n"
    assert ("shadow_pricing", "method") not in said and said["shadow_pricing",]["value"] is False
    put(ws, WORK, "shadow_pricing", True)
    assert text(ws) == TOP


def test_another_way_is_one_change_and_goes_back_as_one(ws):
    put(ws, WORK, "shadow_pricing.method", "daysim")
    assert "shadow_pricing: {method: daysim}" in text(ws)  # it starts from its own defaults
    assert ("shadow_pricing.method", "daysim") in [(i["name"], i["now"]) for i in items(ws)]
    put(ws, WORK, "shadow_pricing.max_iterations", 20)
    ws.undo({"items": [next(i["id"] for i in items(ws) if i["now"] == "20")]})
    assert "{method: daysim}" in text(ws)
    ws.undo({"items": [items(ws)[0]["id"]]})
    assert text(ws) == TOP and items(ws) == []


def test_another_way_keeps_what_you_set_and_takes_its_own_defaults(ws):
    said = put(ws, WORK, "shadow_pricing.method", "expected")
    assert "shadow_pricing: {method: expected}" in text(ws)  # not the 10 iterations that MTC gives Simulation
    assert said["shadow_pricing", "max_iterations"]["text"] == "200"
    put(ws, WORK, "shadow_pricing.max_iterations", 60)
    put(ws, WORK, "shadow_pricing.method", "simulation")
    assert "max_iterations: 60" in text(ws)  # yours stays
    put(ws, WORK, "shadow_pricing.max_iterations", 10)
    assert text(ws) == TOP


def test_blocks_and_memory_go_to_steps(ws):
    step = "activitysim.auto_ownership"
    put(ws, step, "step.blocks", 1)
    put(ws, step, "step.chunk_mb", "null")
    said = put(ws, step, "step.description", "Cars of a household.")
    entry = "blocks: 1\n    chunk_mb: null\n    description: Cars of a household.\n"
    assert text(ws) == TOP + f"steps:\n  auto_ownership:\n    {entry}"
    assert ws.step(step)["says"] == "Cars of a household."
    assert [said["step", k]["control"].get("way") for k in ("blocks", "chunk_mb")] == ["one", "all"]
    assert {i["name"]: i["now"] for i in items(ws)} == {
        "blocks": "1", "chunk_mb": "null", "description": "Cars of a household."
    }  # fmt: skip
    ws.undo({"items": [i["id"] for i in items(ws) if i["name"] == "chunk_mb"]})
    put(ws, step, "step.blocks", None)
    put(ws, step, "step.description", "")
    assert text(ws) == TOP


def test_what_a_step_does_not_take_is_refused_and_nothing_is_written(ws):
    for at, value, why in (
        ("spec.sample.size", "many", "Zones sampled for each person"),
        ("step.blocks", "0", "Blocks of its own"),
        ("spec.nothing", "1", "no setting nothing"),
    ):
        with pytest.raises(EditError, match=why):
            put(ws, WORK, at, value)
    assert text(ws) == TOP and items(ws) == []


def test_settings_of_a_kind_of_model_are_offered_before_anyone_gives_them(ws):
    step = "activitysim.cdap"
    workers = rows(ws.step(step))["with", "workers"]
    assert (workers["name"], workers["control"]["kind"], workers["value"]) == ("Workers", "names", ["1", "2"])
    put(ws, step, "with.workers", ["1", "2", "3"])
    assert "with: {workers: [1, 2, 3]}" in text(ws)  # numbers, as they were
    put(ws, step, "with.workers", ["1", "2"])
    assert text(ws) == TOP
    told = rows(ws.step(WORK))["with", "logsum_as"]
    assert told["written"] is False and told["from"] == "standard value"


@pytest.mark.parametrize("starter", ["mtc", "sandag"])
def test_every_step_of_a_starter_shows_its_settings(tmp_path, starter):
    (tmp_path / "project.yaml").write_text(f"name: kid\nextends: activitysim/{starter}\n", encoding="utf-8")
    ws = Workspace(tmp_path)
    assert len(ws.steps()["steps"]) > 40
    for step in ws.steps()["steps"]:
        held = ws.step(step["id"])["settings"]
        assert held["groups"][-1]["title"] == "The step", step["id"]
        for r in (r for g in held["groups"] for r in g["rows"]):
            assert r["name"] and r["control"]["kind"] and r["at"][0] in ("with", "spec", "step", step_settings.PRICES)
        spots = [tuple(r["at"]) for g in held["groups"] for r in g["rows"]]
        assert len(spots) == len(set(spots)), step["id"]


@pytest.mark.slow
def test_a_household_choice_shows_what_all_choose_at_once_and_what_each_can_do(tmp_path):
    (tmp_path / "project.yaml").write_text("name: kid\nextends: activitysim/sandag\n", encoding="utf-8")
    ws, cdap = Workspace(tmp_path), "activitysim.cdap"
    said, spec = rows(ws.step(cdap)), "packages/activitysim/models/cdap.yaml"
    assert [said["spec", "group_option", k]["name"] for k in ("label", "requires")] == ["Its name", "Where it is there"]
    assert said["spec", "member_alternatives"]["value"] == ["M", "N", "H"]
    put(ws, cdap, "spec.group_option.requires", "n('M') >= 2")
    assert "n('M') >= 2" in text(ws, spec) and "member_model: cdap_joint_tour.yaml" in text(ws, spec)
    whole = put(ws, cdap, "spec.group_option.requires", "")
    assert not (tmp_path / spec).exists() and whole["spec", "group_option", "requires"]["from"] == "activitysim/sandag"


def test_a_setting_inside_another_has_words_of_its_own_there(tmp_path):
    """Lots that fill up and cars that a home shares both ask for modes. What nobody gave is offered beside them."""
    asked = {"pnr": ["Modes that park", "Full from"], "cars": ["Modes that take a car", "Cars of the home"]}
    for key, names in asked.items():
        (tmp_path / "project.yaml").write_text(
            f"{TOP}steps:\n  tour_mode_choice: {{with: {{{key}: {{modes: [WALK]}}}}}}\n"
        )
        said = rows(Workspace(tmp_path).step("activitysim.tour_mode_choice"))
        found = {r["name"]: r["from"] for at, r in said.items() if at[:2] == ("with", key)}
        assert [found[name] for name in names] == ["this project", "standard value"]


def test_the_shares_of_a_table_hold_for_a_range_of_a_column(ws):
    between = rows(ws.step("activitysim.trip_purpose"))["spec", "probabilities", "between"]
    assert between["value"] == {"start": ["depart_range_start", "depart_range_end"]} and not between["rare"]


def test_your_own_function_of_a_step_is_named_there(tmp_path):
    code = "\n\ndef first(ctx):\n    return None\n"
    ws = Workspace(
        add_step(copy_city(tmp_path / "city"), "  - {python: steps.first, reads: [tours], writes: [tours]}\n", code)
    )
    assert rows(ws.step("travel.first"))["step", "python"]["text"] == "steps.first"
