"""The settings files changed in the app: one key at a time (ui/settings.py), what differs in them and its Undo
(ui/settings_changed.py), and the pages that show them (ui/settings_pages.py)."""

import json
import random
from pathlib import Path

import pytest

from choicegraph.core.choices.skip_households import parse_skip_limit
from choicegraph.core.editing.spec_edits import Change, EditError
from choicegraph.core.reporting.progress import HEARTBEAT
from choicegraph.core.settings.local import Local
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.save import parse as parse_save
from choicegraph.core.world.run_tables import parse_sample
from choicegraph.errors import SpecError
from choicegraph.ui import settings, settings_pages
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.settings import GONE
from citydata import copy_city

DEMO = """# my project
name: demo          # shown in the bar

seed: 3   # for the paper
save:
  reasons: 5%  # whose
  # the margins take room
  margin: true
# what to run
sample: 1000
"""
MOVES = "parameters:\n  - move: a\n    link: x\n  - {move: b, link: y}   # two\n"


def replaced(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1
    return text.replace(old, new)


# ---------------------------------------------------------------------- the text
SET = {  # the text, the key, its value -> the text after it
    "the comment beside a value stays": (DEMO, "seed", 7, replaced(DEMO, "seed: 3 ", "seed: 7 ")),
    "a new key goes last": (DEMO, "method", "eet", DEMO + "method: eet\n"),
    "and last in its block": (DEMO, "save state", False, replaced(DEMO, "true\n", "true\n  state: false\n")),
    "a new block": (DEMO, "options walk fast", 3, DEMO + "options:\n  walk:\n    fast: 3\n"),
    "the first key of a file": ("", "memory", 16, "memory: 16\n"),
    "and of one with comments": ("# this machine\n", "memory", 16, "# this machine\n\nmemory: 16\n"),
    "of an empty block": ("a: 1\nsave: {}  # keep\nb: 2\n", "save margin", 1, "a: 1\nsave:  # keep\n  margin: 1\nb: 2\n"),
    "of a key with nothing after it": ("a: 1\nsave:   # keep", "save margin", 1, "a: 1\nsave:   # keep\n  margin: 1\n"),
    "one line stays one": ("a: {x: 1, y: 2}  # two\n", "a z", 5, "a: {x: 1, y: 2, z: 5}  # two\n"),
    "codes stay whole numbers": ("a:\n  1: 2.5\n  2: 3\n", "a 3", 4, "a:\n  1: 2.5\n  2: 3\n  3: 4\n"),
    "a name that YAML would read otherwise": ("a: 1\n", "*_FAR", 4, "a: 1\n'*_FAR': 4\n"),
    "an item of a list": (MOVES, "parameters 0 link", "z", replaced(MOVES, "link: x", "link: z")),
    "a new key of an item": (MOVES, "parameters 0 most", 2, replaced(MOVES, "link: x\n", "link: x\n    most: 2\n")),
    "an item on one line": (MOVES, "parameters 1 link", "z", replaced(MOVES, "link: y", "link: z")),
    "no newline at the end": ("a: 1", "b", 2, "a: 1\nb: 2\n"),
}  # fmt: skip
TAKEN = {
    "a key": (DEMO, "seed", replaced(DEMO, "seed: 3   # for the paper\n", "")),
    "the last key of a block takes the block": ("a: 1\nb:\n  c:\n    d: 1  # one\n", "b c d", "a: 1\n"),
    "but not from a comment in it": (
        "save:\n  # they take room\n  margin: true\na: 1\n", "save margin", "save: {}\n  # they take room\na: 1\n",
    ),
    "the last one on a line": ("a: 1\nb: {x: 1}  # two\n", "b x", "a: 1\n"),
    "one that is not there": (DEMO, "save state", DEMO),
}  # fmt: skip


def at(path: str) -> tuple:
    return tuple(int(k) if k.isdigit() and path.startswith("parameters") else k for k in path.split())


@pytest.mark.parametrize("case", SET)
def test_a_key_is_set_on_lines_of_its_own_and_every_other_line_stays(case):
    text, path, value, after = SET[case]
    assert settings.with_key(text, at(path), value) == after


@pytest.mark.parametrize("case", TAKEN)
def test_a_key_is_taken_out_with_the_blocks_that_it_leaves_empty(case):
    text, path, after = TAKEN[case]
    assert settings.without_key(text, at(path)) == after


@pytest.mark.parametrize(
    ("text", "path", "why"),
    [
        ("save: all\n", ("save", "margin"), "save is all, not a mapping of keys to values; give it whole"),
        (MOVES, ("parameters", 2, "link"), "parameters has no item 3"),
        ("a: [1\nb: 2\n", ("b",), "does not read as YAML: line 2"),
        ("- a\n", ("b",), "not a mapping of keys"),
        ("a: 1\n", (), "say which key"),
    ],
)
def test_what_cannot_be_set_is_refused_with_a_reason(text, path, why):
    with pytest.raises(EditError, match=why):
        settings.with_key(text, path, 1)


def test_many_edits_after_each_other_give_the_mapping_that_was_meant_and_lose_no_comment():
    rng = random.Random(5)
    text = DEMO.replace("margin: true\n", "margin: true\n  # and the last one of these\n")
    said = [line for line in text.splitlines() if line.strip().startswith("#")]
    meant = settings.held(text)
    keys = [("seed",), ("sample",), ("method",), ("save", "margin"), ("save", "state"), ("save", "reasons")]
    keys += [("options", a, b) for a in "xy" for b in "pqr"] + [("options", "z")]
    for _ in range(150):
        path, value = rng.choice(keys), rng.choice([GONE, 1, 2.5, "all", "5%", True, [1, 2], "a: b # c"])
        text = settings.with_key(text, path, value) if value is not GONE else settings.without_key(text, path)
        inner = meant
        for key in path[:-1]:
            inner = inner.setdefault(key, {})
        inner.pop(path[-1], None)
        if value is not GONE:
            inner[path[-1]] = value
        assert without_empty(settings.held(text)) == without_empty(meant)
        assert [line for line in text.splitlines() if line.strip().startswith("#")] == said


def without_empty(raw: dict) -> dict:
    found = {k: without_empty(v) if isinstance(v, dict) else v for k, v in raw.items()}
    return {k: v for k, v in found.items() if v != {}}


def test_the_comment_beside_a_value_is_read_and_changed_alone():
    assert settings.note_at(DEMO, ("seed",)) == "for the paper" and settings.note_at(DEMO, ("sample",)) == ""
    out = settings.with_note(DEMO, ("seed",), " as in the   report ")
    assert out == replaced(DEMO, "# for the paper", "# as in the report")
    assert settings.with_note(out, ("seed",), "") == replaced(DEMO, "seed: 3   # for the paper", "seed: 3")
    assert settings.with_note(DEMO, ("save", "margin"), "eet only") == replaced(DEMO, "true\n", "true  # eet only\n")


@pytest.mark.parametrize(
    ("typed", "kind", "path", "value"),
    [
        ("25", "constants", "fuel", 25), (" 0.10 ", "constants", "fuel", 0.1), ("1e-3", "constants", "fuel", 0.001),
        ("012", "constants", "fuel", 12), ("0x10", "constants", "fuel", "0x10"), ("1:30", "constants", "fuel", "1:30"),
        ("", "constants", "fuel", GONE), ("{1: 5.5, 2: 6}", "constants", "wait", {1: 5.5, 2: 6}),
        ("1000", "project", "sample", 1000), ("10%", "project", "sample", "10%"), ("[3, 5]", "project", "sample", [3, 5]),
        ("2024", "project", "name", "2024"), ("yes", "project", "save state", True), ("4.0", "local", "cores", 4),
        ("80%", "local", "memory", "80%"), ("null", "local", "memory", None), ("012", "project", "options walk", 12),
    ],
)  # fmt: skip
def test_what_is_typed_is_read_as_the_key_takes_it(typed, kind, path, value):
    got = settings.typed(typed, settings.schema_at(kind, at(path)))
    assert got == value and type(got) is type(value)


# ---------------------------------------------------------------------- a project
CONSTANTS = """# Prices of today
fuel: 18.29    # cents a kilometre
wait_by_area: {1: 5.5, 2: 9.5}   # minutes, by area type
walk_limit: 3
"""
PROJECT = "name: child\nextends: ../city   # the starter\n"
DEARER = "# Fuel at 25 cents.\ndescription: dearer fuel\nconstants:\n  fuel: 25   # as in 2008\n"


@pytest.fixture
def child(tmp_path):
    """A project that extends a copy of the city, whose mode choice reads two of its three constants."""
    city = copy_city(tmp_path / "city")
    (city / "constants.yaml").write_text(CONSTANTS, encoding="utf-8")
    spec = city / "packages/travel/models/tour_mode.yaml"
    text = replaced(spec.read_text(encoding="utf-8"), "walk: od.dist <= 3", "walk: od.dist <= c.walk_limit")
    spec.write_text(replaced(text, "p.b_pass * transit_pass", "p.b_pass * transit_pass * c.fuel"), encoding="utf-8")
    root = tmp_path / "child"
    (root / "scenarios").mkdir(parents=True)
    (root / "project.yaml").write_text(PROJECT, encoding="utf-8")
    (root / "scenarios/dearer.yaml").write_text(DEARER, encoding="utf-8")
    return root


def files_in(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.suffix in (".yaml", ".csv")}


def put(ws: Workspace, file: str, path: str, value: object, **more) -> dict:
    return ws.edit("", file, "set_key", {"path": path.split(), "value": value, **more})


def listed(ws: Workspace) -> dict[str, list[tuple]]:
    groups = ws.changes()["groups"]
    return {
        g["name"]: [(key_of(c), c["was"] or c["nothing"], c["now"] or c["nothing"]) for c in g["items"]] for g in groups
    }


def items(ws: Workspace) -> dict[str, dict]:
    return {key_of(c): c for g in ws.changes()["groups"] for c in g["items"]}


def key_of(change: dict) -> str:
    return ".".join(change["key"] or [change["name"]])


def rows(ws: Workspace, page: str = "constants") -> dict[str, dict]:
    return {r["name"]: r for g in settings_pages.page(ws, page)["groups"] for r in g["rows"]}


def test_a_constant_of_the_starter_is_changed_in_the_projects_own_file_which_goes_with_its_last_one(child):
    ws, before = Workspace(child), files_in(child)
    fuel = rows(ws)["fuel"]
    assert (fuel["value"], fuel["text"], fuel["written"], fuel["from"]) == (18.29, "18.29", False, "../city")
    assert fuel["about"] == "cents a kilometre" and fuel["control"] == {"kind": "number"}
    assert fuel["used"] == ["travel.tour_mode"] == rows(ws)["walk_limit"]["used"] and not fuel["own"]

    out = put(ws, "constants.yaml", "fuel", "25", was=None, page="constants")
    assert (child / "constants.yaml").read_text(encoding="utf-8") == "fuel: 25\n"
    (fuel,) = (r for r in out["page"]["groups"][0]["rows"] if r["name"] == "fuel")
    assert (fuel["value"], fuel["written"], fuel["below"], fuel["from"]) == (25, True, 18.29, "this project")
    assert ProjectDecl.load(child).constants.values["fuel"] == 25
    assert listed(ws) == {"Constants and options": [("fuel", "18.29", "25")]} and out["changes"]["counts"] == {
        "page:constants": 1
    }

    put(ws, "constants.yaml", "wait_by_area 2", "8")  # of a table, only the number that differs
    put(ws, "constants.yaml", "share", "0.4", note="of the cost")
    assert (child / "constants.yaml").read_text(encoding="utf-8").splitlines() == [
        "fuel: 25", "wait_by_area:", "  2: 8", "share: 0.4  # of the cost",
    ]  # fmt: skip
    assert listed(ws)["Constants and options"][1:] == [("wait_by_area.2", "9.5", "8"), ("share", "not there", "0.4")]
    assert rows(ws)["wait_by_area[1]"]["value"] == 5.5 and rows(ws)["share"]["own"]

    out = put(ws, "constants.yaml", "fuel", "18.290", was=25)  # as the starter has it
    assert out["value"] is None and "fuel" not in (child / "constants.yaml").read_text(encoding="utf-8")
    ws.undo({"items": [items(ws)["share"]["id"]]})
    ws.undo({"step": "page:constants"})
    assert files_in(child) == before and listed(ws) == {}
    ws.undo({"bring_back": True})
    assert (child / "constants.yaml").read_text(encoding="utf-8") == "wait_by_area:\n  2: 8\n"


def test_a_constant_that_differed_before_the_app_goes_back_to_what_it_was_then_or_to_the_starters(child):
    text = "# ours\nfuel: 20   # dear\nown: 1\n"
    (child / "constants.yaml").write_text(text, encoding="utf-8")
    ws = Workspace(child)
    assert listed(ws) == {
        "Constants and options": [("fuel", "18.29", "20")]
    }  # one that no parent has is no change by itself
    assert items(ws)["fuel"]["older"] and not items(ws)["fuel"]["here"]
    put(ws, "constants.yaml", "fuel", "22")
    put(ws, "constants.yaml", "own", "2")
    fuel = items(ws)["fuel"]
    assert (fuel["was"], fuel["held"], fuel["now"], fuel["here"], fuel["older"]) == ("18.29", "20", "22", True, True)
    assert listed(ws)["Constants and options"][1] == ("own", "1", "2")
    ws.undo({"items": [fuel["id"]], "made_here": True})
    assert (child / "constants.yaml").read_text(encoding="utf-8") == text.replace("own: 1", "own: 2")
    ws.undo({"items": [items(ws)["fuel"]["id"]]})
    assert (child / "constants.yaml").read_text(encoding="utf-8") == "# ours\nown: 2\n"


def test_an_edit_of_a_value_that_changed_meanwhile_is_refused(child):
    ws = Workspace(child)
    put(ws, "constants.yaml", "fuel", "25", was=None)
    before = files_in(child)
    with pytest.raises(EditError, match="fuel was changed in the file while you typed: it is 25 now, not 24"):
        put(ws, "constants.yaml", "fuel", "30", was=24)
    with pytest.raises(EditError, match="walk_limit is not in constants.yaml"):
        ws.edit("", "constants.yaml", "set_key", {"path": ["walk_limit"], "note": "kilometres"})
    assert files_in(child) == before


@pytest.mark.parametrize(
    ("file", "path", "value", "why"),
    [
        (
            "constants.yaml",
            "fuel",
            "a lot",
            "fuel: a number, a table of numbers by code, or a list of numbers or words, got a string",
        ),
        ("project.yaml", "method", "dice", "method: 'dice' is not one of"),
        ("project.yaml", "sed", "3", "unknown key 'sed'"),
        ("project.yaml", "extends", "../nowhere", "nowhere"),
        ("project.yaml", "sample", "150%", "150%"),
        ("local.yaml", "cores", "0", "cores: must be 1 or more"),
        ("local.yaml", "memory", "plenty", "memory: .*plenty"),
        ("local.yaml", "options hosueholds", "3", "did you mean 'households'"),
        ("scenarios/dearer.yaml", "constants feul", "25", "no constant 'feul'; did you mean c.fuel"),
        ("scenarios/dearer.yaml", "coefficients tour_mood", {"b_cost": 1}, "tour_mood"),
        ("scenarios/.hidden.yaml", "description", "x", "is no settings file of the project"),
        ("../city/constants.yaml", "fuel", "25", "is no settings file of the project"),
        ("runs/base/run.yaml", "a", "1", "is no settings file of the project"),
    ],
)
def test_what_the_project_would_not_load_with_is_refused_and_nothing_is_written(child, file, path, value, why):
    ws, before = Workspace(child), files_in(child.parent)
    with pytest.raises(EditError, match=why):
        put(ws, file, path, value)
    assert files_in(child.parent) == before and ws.state().error is None and listed(ws) == {}


def test_a_scenario_that_does_not_read_is_mended_bit_by_bit(child):
    broken = child / "scenarios/dearer.yaml"
    broken.write_text("constants: {feul: 25, wlak_limit: 2}\n", encoding="utf-8")
    ws = Workspace(child)
    put(ws, "scenarios/dearer.yaml", "constants feul", "")
    assert broken.read_text(encoding="utf-8") == "constants: {wlak_limit: 2}\n"
    put(ws, "scenarios/dearer.yaml", "constants wlak_limit", "")
    assert broken.read_text(encoding="utf-8") == "constants: {}\n"  # one that changes nothing, and still a scenario
    with pytest.raises(EditError, match="no constant 'feul'"):
        put(ws, "scenarios/dearer.yaml", "constants feul", "25")


def test_the_settings_of_this_machine_are_a_file_that_comes_with_the_first_and_goes_with_the_last(child):
    ws, before = Workspace(child), files_in(child)
    put(ws, "local.yaml", "memory", "8", was=None)
    put(ws, "local.yaml", "cores", "2")
    assert (child / "local.yaml").read_text(encoding="utf-8") == "memory: 8\ncores: 2\n"
    assert listed(ws) == {
        "Run size and speed": [("memory", "the standard value", "8"), ("cores", "the standard value", "2")]
    }
    put(ws, "local.yaml", "memory", None, was=8)
    ws.undo({"items": [items(ws)["cores"]["id"]]})
    assert files_in(child) == before


def test_every_file_goes_back_byte_for_byte_whether_one_change_a_page_or_all_are_undone(child):
    marked = b"\xef\xbb\xbf" + (PROJECT + "seed: 3 # ours\n").replace("\n", "\r\n").encode()  # as Windows writes it
    (child / "project.yaml").write_bytes(marked)
    ws, before = Workspace(child), files_in(child)
    put(ws, "project.yaml", "seed", "7")
    put(ws, "project.yaml", "save margin", True)
    put(ws, "project.yaml", "method", "monte_carlo")
    assert (child / "project.yaml").read_bytes() == marked.replace(b"seed: 3", b"seed: 7") + (
        b"save:\r\n  reasons: all\r\n  margin: true\r\nmethod: monte_carlo\r\n"
    )
    put(ws, "scenarios/dearer.yaml", "constants fuel", "30")
    put(ws, "scenarios/dearer.yaml", "constants walk_limit", "2")
    assert listed(ws) == {
        "Choice simulation": [("seed", "3", "7"), ("method", "eet", "monte_carlo")],
        "Saved outputs": [("save.margin", "false", "true")],
        "Scenario dearer": [
            ("constants.fuel", "25", "30"), ("constants.walk_limit", "as the project has it", "2"),
        ],
    }  # fmt: skip
    assert [(g["step"], g["kind"]) for g in ws.changes()["groups"]] == [
        ("page:simulation", "page"), ("page:keep", "page"), ("page:scenarios/dearer", "scenario"),
    ]  # fmt: skip
    ws.undo({"items": [items(ws)["constants.fuel"]["id"]]})
    assert (child / "scenarios/dearer.yaml").read_text(encoding="utf-8") == DEARER + "  walk_limit: 2\n"
    ws.undo({"step": "page:simulation"})
    assert (child / "project.yaml").read_bytes() == marked + b"save:\r\n  reasons: all\r\n  margin: true\r\n"
    ws.undo({"all": True})
    assert files_in(child) == before and listed(ws) == {}
    ws.undo({"bring_back": True})
    assert listed(ws).keys() == {"Saved outputs", "Scenario dearer"}


def test_a_comment_changed_by_itself_is_a_change_and_goes_back(child):
    ws, before = Workspace(child), files_in(child)
    ws.edit("", "scenarios/dearer.yaml", "set_key", {"path": ["constants", "fuel"], "note": "as in 2022"})
    assert listed(ws) == {"Scenario dearer": [("constants.fuel", "as in 2008", "as in 2022")]}
    assert items(ws)["constants.fuel"]["kind"] == "note"
    put(ws, "scenarios/dearer.yaml", "constants fuel", "28")  # with the value it is one change of both
    assert listed(ws) == {"Scenario dearer": [("constants.fuel", "25", "28")]}
    ws.undo({"items": [items(ws)["constants.fuel"]["id"]]})
    assert files_in(child) == before


def test_a_scenario_made_or_taken_away_in_the_app_is_one_change(child):
    ws, before = Workspace(child), files_in(child)
    text = "description: free fares\nconstants: {fuel: 0}"
    ws.edit("", "scenarios/free.yaml", "set_text", {"text": text, "was": None})
    assert (child / "scenarios/free.yaml").read_text(encoding="utf-8") == text + "\n"
    put(ws, "scenarios/free.yaml", "constants fuel", "1")
    with pytest.raises(EditError, match="the project has scenarios/free.yaml already"):
        ws.edit("", "scenarios/free.yaml", "set_text", {"text": text, "was": None})
    with pytest.raises(EditError, match="dearer.yaml was changed while you wrote"):
        ws.edit("", "scenarios/dearer.yaml", "set_text", {"text": None, "was": "description: mine\n"})
    ws.edit("", "scenarios/dearer.yaml", "set_text", {"text": None, "was": DEARER})
    assert listed(ws) == {
        "Scenario dearer": [("scenarios/dearer.yaml", "there", "not there")],
        "Scenario free": [("scenarios/free.yaml", "not there", "new")],
    }
    assert ws.runs()["scenarios"] == ["free"]
    ws.undo({"items": [items(ws)["scenarios/dearer.yaml"]["id"]]})
    ws.undo({"step": "page:scenarios/free"})
    assert files_in(child) == before
    ws.undo({"bring_back": True})
    assert sorted(files_in(child)) == ["project.yaml", "scenarios/dearer.yaml", "scenarios/free.yaml"]


def test_a_change_made_by_hand_stays_when_the_apps_goes(child):
    ws, path = Workspace(child), child / "scenarios/dearer.yaml"
    put(ws, "scenarios/dearer.yaml", "constants fuel", "30")
    path.write_text("options: {fast: 1}\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    assert [(c["name"], c["here"], c["older"]) for c in items(ws).values()] == [("constants.fuel", True, False)]
    path.write_text(path.read_text(encoding="utf-8") + "  walk_limit: 2\n", encoding="utf-8")  # right beside the app's
    assert [(c["name"], c["here"], c["older"]) for c in items(ws).values()] == [
        ("constants.fuel", True, False), ("constants.walk_limit", False, True),
    ]  # fmt: skip
    ws.undo({"all": True, "made_here": True})
    assert path.read_text(encoding="utf-8") == "options: {fast: 1}\n" + DEARER + "  walk_limit: 2\n"


# ---------------------------------------------------------------------- Choice simulation, Run size and speed, Saved outputs
def by_key(ws: Workspace, page: str) -> dict[str, dict]:
    """The rows of a page by their key: "here.KEY" for those of this computer only."""
    return {
        "here." * r["here"] + ".".join(r["path"]): r for g in settings_pages.page(ws, page)["groups"] for r in g["rows"]
    }


def test_the_standard_values_are_those_of_a_project_and_a_machine_that_say_nothing(tmp_path):
    copy_city(tmp_path / "city")
    text = "extends: ../city\nsave: {}\n"
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "project.yaml").write_text(text, encoding="utf-8")
    decl, said = ProjectDecl.load(bare), settings_pages.STANDARD["project"]
    assert (decl.method, decl.save) == (said["method"], parse_save(said["save"], ""))
    assert decl.options.get("sample") is None is parse_sample(said["sample"], "")
    assert decl.skip_failed_households == parse_skip_limit(said["skip_failed_households"], "")
    root = copy_city(tmp_path / "root")
    (root / "project.yaml").write_text(replaced((root / "project.yaml").read_text(encoding="utf-8"), "seed: 42\n", ""))
    assert ProjectDecl.load(root).seed == said["seed"]
    assert (Local().chunk_mb, HEARTBEAT) == (
        settings_pages.STANDARD["local"]["chunk_mb"],
        settings_pages.STANDARD["local"]["heartbeat"],
    )


def test_a_setting_says_its_value_and_whether_the_project_the_starter_or_nobody_gave_it(child):
    (child / "project.yaml").write_text(PROJECT + "sample: 1000   # to try\n", encoding="utf-8")
    (child / "local.yaml").write_text("sample: 50\noptions: {firms: 10}\n", encoding="utf-8")
    ws = Workspace(child)
    run = {
        k: r
        for page in ("simulation", "size", "constants", "keep")
        for k, r in by_key(ws, page).items()
        if r["file"] != "constants.yaml"
    }
    machine = {k.removeprefix("here."): run.pop(k) for k in list(run) if k.startswith("here.")}
    got = {k: (r["value"], r["from"], r["written"]) for k, r in run.items()}
    assert got == {
        "method": ("eet", "standard value", False), "seed": (42, "../city", False),
        "sample": (1000, "this project", True), "skip_failed_households": ("none", "standard value", False),
        "options.households": (3000, "../city", False), "options.firms": (2000, "../city", False),
        "save.reasons": ("all", "../city", False), "save.state": (True, "standard value", False),
        "save.margin": (False, "standard value", False), "save.checkpoints": ("auto", "standard value", False),
        "save.passes": ("none", "standard value", False),
    }  # fmt: skip
    assert run["sample"]["note"] == "to try" and run["sample"]["below"] == "all"
    assert run["sample"]["warn"] == "This computer takes 50 instead, as set below."
    assert run["options.firms"]["warn"] and not run["options.households"]["warn"]
    assert run["options.households"]["about"].startswith("micro population size")
    assert {k: (r["value"], r["from"]) for k, r in machine.items() if r["value"] is not None} == {
        "chunk_mb": (512, "standard value"), "heartbeat": (120, "standard value"), "sample": (50, "this computer"),
        "options.households": (3000, "as the project says"), "options.firms": (10, "this computer"),
    }  # fmt: skip
    assert machine["sample"]["below"] == 1000 and machine["sample"]["control"]["choices"][0][1].endswith("(1000)")


@pytest.mark.parametrize(
    ("page", "key", "written", "way", "text"),
    [
        ("size", "sample", "all", "all", ""), ("size", "sample", 500, "number", "500"),
        ("size", "sample", "2.5%", "share", "2.5"), ("size", "sample", [3, 5], "ids", "3, 5"),
        ("size", "sample", "mine.csv", "ids", "mine.csv"), ("simulation", "skip_failed_households", 10, "number", "10"),
        ("simulation", "skip_failed_households", "0.01%", "share", "0.01"), ("keep", "save.reasons", "none", "none", ""),
        ("keep", "save.reasons", "1%", "share", "1"), ("keep", "save.reasons", {"households": [1, 2]}, "ids", "1, 2"),
        ("keep", "save.reasons", {"persons": [7]}, "ids", "{persons: [7]}"),
        ("keep", "save.checkpoints", "all", "all", ""),
        ("keep", "save.checkpoints", {"steps": "all", "keep": "latest"}, "latest", ""),
        ("keep", "save.checkpoints", ["travel.tour_mode"], "steps", ["travel.tour_mode"]),
        ("keep", "save.checkpoints", {"steps": ["tour_mode"], "keep": "latest"}, "", "{steps: [tour_mode], keep: latest}"),
        ("keep", "save.passes", "all", "all", ""), ("keep", "save.passes", {"last": 3}, "last", "3"),
        ("keep", "save.passes", [1, 2], "these", "1, 2"),
        ("size", "here.chunk_mb", 64, "mb", "64"), ("size", "here.sample", 20, "number", "20"),
    ],
)  # fmt: skip
def test_a_setting_with_several_forms_shows_the_one_that_it_has(child, page, key, written, way, text):
    ws = Workspace(child)
    file, at = ("local.yaml", key[5:]) if key.startswith("here.") else ("project.yaml", key.replace(".", " "))
    out = put(ws, file, at, written, page=page)
    assert out["value"] == written and out["changes"]["total"] <= 1  # one setting, also when it is a mapping
    control = by_key(ws, page)[key]["control"]
    assert (control["way"], control["text"]) == (way, text)
    box, first = control["box"], {c[0]: c[2] for c in control["choices"]}
    if isinstance(text, str) and text and box["kind"] != "yaml":  # what the box says is typed, and it is the same again
        typed = "".join([box["wrap"][0], text, box["wrap"][1]]) if "wrap" in box and "csv" not in text else text
        assert put(ws, file, at, typed, page=page)["value"] == written
    for value in first.values():  # each form can be picked, as the page does it
        if value is not None:
            assert put(ws, file, at, value, page=page)["changes"]["total"] <= 1


def test_save_over_a_parents_holds_all_of_it_and_goes_once_it_says_the_same(child):
    ws, before = Workspace(child), files_in(child)
    put(ws, "project.yaml", "save margin", True, page="keep")
    assert (child / "project.yaml").read_text(encoding="utf-8") == PROJECT + "save:\n  reasons: all\n  margin: true\n"
    assert by_key(ws, "keep")["save.reasons"]["from"] == "this project"
    assert listed(ws) == {"Saved outputs": [("save.margin", "false", "true")]}
    put(ws, "project.yaml", "save margin", None)
    assert files_in(child) == before
    put(ws, "project.yaml", "save reasons", "1%")
    assert listed(ws) == {"Saved outputs": [("save.reasons", "all", "1%")]}
    put(ws, "project.yaml", "save reasons", None)  # nobody's, as any project that says nothing
    assert ProjectDecl.load(child).save.reasons.mode == "none"
    ws.undo({"all": True})
    assert files_in(child) == before
    put(ws, "project.yaml", "save reasons", "1%")
    put(ws, "project.yaml", "save margin", True)
    ws.undo({"items": [items(ws)["save.reasons"]["id"]]})
    assert ProjectDecl.load(child).save.reasons.mode == "all" and ProjectDecl.load(child).save.margin
    ws.undo({"items": [items(ws)["save.margin"]["id"]]})
    assert files_in(child) == before


def test_an_option_keeps_the_kind_of_its_value_and_one_of_the_projects_own_can_go(child):
    text = PROJECT + "options:\n  code: '05'   # of the survey\n  fast: true\n"
    (child / "project.yaml").write_text(text, encoding="utf-8")
    ws = Workspace(child)
    code, fast, firms = (by_key(ws, "constants")[f"options.{k}"] for k in ("code", "fast", "firms"))
    assert [r["control"]["kind"] for r in (code, fast, firms)] == ["text", "switch", "number"]
    assert (code["own"], firms["own"], code["note"]) == (True, False, "of the survey")
    put(ws, "project.yaml", "options code", "06")
    put(ws, "project.yaml", "options firms", "50")
    put(ws, "project.yaml", "options fast", None)
    assert ProjectDecl.load(child).options == {"households": 3000, "firms": 50, "code": "06"}
    assert ("options.fast", "true", "not there") in listed(ws)["Constants and options"]
    put(ws, "local.yaml", "options code", "07")
    assert ProjectDecl.load(child).options["code"] == "07"
    with pytest.raises(EditError, match="'fats' is not one of project.yaml's options"):
        put(ws, "local.yaml", "options fats", "1")


def test_a_folder_that_is_not_there_is_said_beside_it(child):
    ws = Workspace(child)
    put(ws, "local.yaml", "inputs_dir", "elsewhere")
    assert by_key(ws, "data")["here.inputs_dir"]["warn"] == "There is no such folder on this computer."
    (child / "elsewhere").mkdir()
    assert not by_key(ws, "data")["here.inputs_dir"]["warn"]


def test_the_page_asks_for_its_settings_and_writes_them_over_the_server(child):
    answers = Answers(Workspace(child))

    def told(answer: tuple[int, str]) -> tuple[int, dict]:
        return answer[0], json.loads(answer[1])

    status, page = told(answers.to_question("settings", {"page": "constants"}))
    assert (status, page["page"], page["title"], len(page["groups"][0]["rows"])) == (
        200,
        "constants",
        "Constants and options",
        4,
    )
    body = {"op": "set_key", "file": "constants.yaml", "path": ["fuel"], "value": "9", "was": None, "page": "constants"}
    status, out = told(answers.to_order("edit", body))
    assert status == 200 and out["changes"]["total"] == 1 and out["page"]["groups"][0]["rows"][0]["value"] == 9
    status, out = told(answers.to_question("settings", {"page": "nowhere"}))
    assert status == 409 and "no page of settings 'nowhere'" in out["error"]
    with pytest.raises(SpecError):
        settings_pages.page(answers.workspace, "")


def test_the_csv_of_a_scenario_goes_and_comes_back_with_it_and_is_a_change_of_its_own_when_it_stays(tmp_path):
    city = copy_city(tmp_path / "city")
    (city / "scenarios").mkdir()
    file, csv = city / "scenarios/cheap.yaml", city / "scenarios/cheap_mode.csv"
    file.write_text("coefficients: {tour_mode: cheap_mode.csv}\n")
    csv.write_text("name,index,value\nb_cost,,-0.7\n")
    ws = Workspace(city)
    settings.write(ws, [settings.change_of(ws, "scenarios/cheap_mode.csv", lambda t: t.replace("-0.7", "-0.5"))])
    [group] = ws.changes()["groups"]
    [item] = group["items"]
    assert (group["name"], item["kind"], item["was"], item["now"]) == ("Scenario cheap", "file", "as it was", "changed")
    ws.undo({"items": [item["id"]]})
    assert "-0.7" in csv.read_text() and ws.changes()["total"] == 0

    settings.write(ws, [Change(p, p.read_text(), None) for p in (file, csv)])
    assert ws.changes()["total"] == 1 and not csv.exists()  # the CSV is part of the scenario
    ws.undo({"all": True})
    assert "-0.7" in csv.read_text() and file.exists()


def test_a_list_is_added_and_changed_with_or_without_its_brackets(child):
    ws = Workspace(child)

    def held() -> dict:
        return dict(ProjectDecl.load(child).constants.values)

    put(ws, "constants.yaml", "active", "WALK, BIKE", was=None)
    put(ws, "constants.yaml", "codes", "[1, 2]", was=None)
    put(ws, "constants.yaml", "places", "'NO', ON,", was=None)
    assert (held()["active"], held()["codes"], held()["places"]) == (["WALK", "BIKE"], [1, 2], ["NO", "ON"])
    for typed, means in (("WALK, BIKE, TAXI", ["WALK", "BIKE", "TAXI"]), ("WALK", ["WALK"]), ("[BIKE]", ["BIKE"])):
        put(ws, "constants.yaml", "active", typed)
        assert held()["active"] == means
    put(ws, "constants.yaml", "codes", "3")
    assert held()["codes"] == [3]
    with pytest.raises(EditError, match="write 1000 without the comma"):
        put(ws, "constants.yaml", "codes", "1,000")
    with pytest.raises(EditError, match="does not read as YAML|fuel"):  # a number stays one
        put(ws, "constants.yaml", "fuel", "1,5")
