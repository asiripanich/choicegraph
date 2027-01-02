"""The app's edits of a spec beside its terms: formulas, options and the groups of them, nests (ui/formula_edits.py)."""

import difflib

import pytest

from choicegraph.core.editing.spec_edits import EditError, with_column, without_column
from choicegraph.ui.formula_edits import set_list
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

MODE = "travel.tour_mode"
SPEC = "packages/travel/models/tour_mode.yaml"
CSV = "packages/travel/models/tour_mode.csv"


@pytest.fixture
def ws(tmp_path):
    return Workspace(copy_city(tmp_path / "city"))


def made(ws: Workspace, op: str, file: str = SPEC, **args) -> list[str]:
    """The lines of a file that one edit takes out and puts in."""
    was = (ws.root / file).read_text()
    ws.edit(MODE, None, op, args)
    now = (ws.root / file).read_text()
    return [s for s in difflib.unified_diff(was.splitlines(), now.splitlines(), n=0, lineterm="") if s[0] in "+-"][2:]


def formula(section: str, text: str, was: str | None = None, name: str = "", under: str = "") -> dict:
    return {"section": section, "under": under, "name": name, "text": text, "was": was}


def refused(ws: Workspace, why: str, op: str, **args) -> None:
    before = {p: p.read_bytes() for p in ws.root.rglob("*") if p.is_file()}
    with pytest.raises(EditError, match=why):
        ws.edit(MODE, None, op, args)
    assert {p: p.read_bytes() for p in ws.root.rglob("*") if p.is_file()} == before


def test_a_formula_is_changed_at_its_line_and_undone(ws):
    was = (ws.root / SPEC).read_bytes()
    near = formula("availability", "od.dist <= 2  # A mile and a bit", was="od.dist <= 3", under="walk")
    assert made(ws, "set_formula", **near) == ["-  walk: od.dist <= 3", "+  walk: od.dist <= 2  # A mile and a bit"]
    part = next(p for p in ws.step(MODE)["model"]["parts"] if p["under"] == "walk")
    assert (part["text"], part["comment"]) == ("od.dist <= 2", "A mile and a bit")
    # the comment stays when none is typed, and a text that YAML would read as something else goes in a block
    odd = formula("availability", "where(person.kind == 'a: b', 1, 0) > 0", was="od.dist <= 2", under="walk")
    assert made(ws, "set_formula", **odd)[1:] == [
        "+  walk: >-  # A mile and a bit", "+    where(person.kind == 'a: b', 1, 0) > 0"
    ]  # fmt: skip
    # what it is can change alone, and be taken out
    same = {**odd, "was": odd["text"]}
    assert made(ws, "set_formula", **same, says="Near enough")[-1] == "+  walk: >-  # Near enough"
    assert made(ws, "set_formula", **same, says="") == ["-  walk: >-  # Near enough", "+  walk: >-"]
    # one that is written over two lines has no place for a comment, so it goes in a block with it
    spec = ws.root / SPEC
    spec.write_bytes(spec.read_bytes().replace(b"  bike: od.dist <= 12\n", b"  bike: od.dist\n    <= 12\n"))
    bike = formula("availability", "od.dist <= 12", was="od.dist <= 12", under="bike")
    assert made(ws, "set_formula", **bike, says="Not too far") == [
        "-  bike: od.dist", "-    <= 12", "+  bike: >-  # Not too far", "+    od.dist <= 12"
    ]  # fmt: skip
    spec.write_bytes(
        spec.read_bytes().replace(b"  bike: >-  # Not too far\n    od.dist <= 12\n", b"  bike: od.dist <= 12\n")
    )
    (item,) = ws.changes()["groups"][0]["items"]
    assert item["name"] == "availability of walk"
    ws.undo({"items": [item["id"]]})
    assert (ws.root / SPEC).read_bytes() == was


def test_a_formula_is_added_where_its_kind_stands_and_taken_out(ws):
    was = (ws.root / SPEC).read_text()
    old = formula("attributes", "person.age > 65", name="old")
    assert made(ws, "set_formula", **old) == ["+  old: person.age > 65"]
    hilly = formula("attributes", "dest.parking_cost", name="hilly", under="walk")
    assert made(ws, "set_formula", **hilly) == ["+  walk:", "+    hilly: dest.parking_cost"]
    # a spec without prepare: gets one, above what the step chooses by
    k = formula("prepare", "person.age", name="k")
    assert made(ws, "set_formula", **k) == ["+prepare:", "+  derived:", "+    k: person.age"]
    assert made(ws, "set_formula", **formula("settings", "chooser.k > 0", name="filter")) == ["+filter: chooser.k > 0"]
    assert ws.project()["problems"] == []
    for one in (old, hilly, formula("settings", "chooser.k > 0", name="filter"), k):
        made(ws, "delete_formula", **{**one, "was": one["text"]})
    assert (ws.root / SPEC).read_text() == was


def test_what_the_loader_does_not_read_is_refused_in_its_words(ws):
    refused(
        ws, "nothing was written: .*unknown name 'foo'", "set_formula", **formula("attributes", "foo + 1", name="x")
    )
    refused(ws, "data only", "set_formula", **formula("attributes", "p.b_cost", name="x"))
    refused(ws, "do not close", "set_formula", **formula("attributes", "min(1, 2", name="x"))
    refused(ws, "is not a name", "set_formula", **formula("attributes", "1", name="2x"))
    refused(ws, "cannot be empty", "set_formula", **formula("attributes", " # why", name="x"))
    refused(ws, "income_scale already", "set_formula", **formula("attributes", "1", name="income_scale"))
    scale = formula("attributes", "", was="clip(hh.income_k / 100, 0.3, 3.0)", name="income_scale")
    refused(ws, "unknown name 'income_scale'", "delete_formula", **scale)
    refused(ws, "changed since", "set_formula", **formula("availability", "True", was="od.dist < 9", under="walk"))
    refused(ws, "not a formula", "set_formula", **formula("settings", "x", name="with.k"))


def test_an_option_like_another_gets_all_that_one_has(ws):
    was = {f: (ws.root / f).read_text() for f in (SPEC, CSV)}
    lines = made(ws, "add_option", name="tram", like="train")
    assert lines == [
        "-alternatives: [drive_alone, shared_ride, train, bus, ferry, walk, bike]",
        "+alternatives: [drive_alone, shared_ride, train, tram, bus, ferry, walk, bike]",
        "-  pt: [train, bus, ferry]",
        "+  pt: [train, tram, bus, ferry]",
    ]
    model = ws.step(MODE)["model"]
    numbers = {r["key"]: (r["values"]["train"], r["values"]["tram"]) for r in model["rows"]}
    assert numbers["asc/low"] == ("0.1", "0.1") and numbers["b_cost"] == ("", "")
    assert [c["name"] for n in model["tree"]["children"] for c in n["children"] if n["code"] == "pt"][1] == "Tram"
    ws.edit(MODE, None, "delete_option", {"name": "tram"})
    assert {f: (ws.root / f).read_text() for f in was} == was
    ws.edit(MODE, None, "add_option", {"name": "e_bike", "like": "bike"})
    assert "  e_bike: od.dist <= 12\n" in (ws.root / SPEC).read_text()


def test_an_option_goes_from_all_that_names_it(ws):
    lines = made(ws, "delete_option", name="ferry")
    assert lines[-2:] == ["-  pt: [train, bus, ferry]", "+  pt: [train, bus]"]
    assert "ferry" not in (ws.root / CSV).read_text().partition("\n")[0]
    assert ws.project()["problems"] == []
    refused(ws, "changed since", "delete_option", name="ferry")
    refused(ws, "an alternative bus already", "add_option", name="bus")


def test_a_group_is_made_changed_and_taken_out(ws):
    was = (ws.root / SPEC).read_text()
    assert made(ws, "set_group", name="active", members=["bike", "walk"], was=None) == ["+  active: [walk, bike]"]
    assert made(ws, "set_group", name="active", members=["walk"], was=["walk", "bike"])[1] == "+  active: [walk]"
    refused(ws, "changed since", "set_group", name="active", members=["bike"], was=["bike"])
    refused(ws, "one alternative at least", "set_group", name="none", members=[], was=None)
    refused(ws, "nothing was written: .*'pt'", "delete_group", name="pt")  # the attributes hold for it
    made(ws, "delete_group", name="active")
    assert (ws.root / SPEC).read_text() == was


def test_options_and_nests_move_between_nests(ws):
    assert made(ws, "move_members", members=["walk", "bike"], to="pt") == [
        "-  pt: pt", "+  pt: [train, bus, ferry, walk, bike]"
    ]  # fmt: skip
    assert made(ws, "move_members", members=["auto"], to="pt")[1] == "+  pt: [train, bus, ferry, walk, bike, auto]"
    refused(ws, "it cannot go there", "move_members", members=["pt"], to="auto")
    refused(ws, "hold nothing", "move_members", members=["drive_alone", "shared_ride"], to="")
    names = [i["name"] for i in ws.changes()["groups"][0]["items"]]
    assert names == ["nest pt"]


def test_a_new_nest_starts_at_the_scale_around_it_which_changes_no_choice(ws):
    was = {f: (ws.root / f).read_text() for f in (SPEC, CSV)}
    assert made(ws, "add_nest", name="active", members=["walk", "bike"]) == ["+  active: [walk, bike]"]
    assert (ws.root / CSV).read_text().endswith("mu,active,1,,,,,,,,\n")
    assert made(ws, "add_nest", CSV, name="rail", members=["train", "ferry"]) == ["+mu,rail,0.6,,,,,,,,"]
    assert "  pt: [bus, rail]\n" in (ws.root / SPEC).read_text()
    assert ws.project()["problems"] == []
    refused(ws, "in different nests", "add_nest", name="odd", members=["walk", "bus"])
    refused(ws, "the name of an alternative", "add_nest", name="bus", members=["walk"])
    ws.edit(MODE, None, "delete_nest", {"name": "active"})
    ws.edit(MODE, None, "delete_nest", {"name": "rail"})
    assert (ws.root / CSV).read_text() == was[CSV]
    assert "  pt: [bus, train, ferry]\n" in (ws.root / SPEC).read_text()


def test_the_last_nest_that_goes_and_the_first_that_comes_change_the_kind_of_model(ws):
    for name in ("auto", "pt"):
        ws.edit(MODE, None, "delete_nest", {"name": name})
    text = (ws.root / SPEC).read_text()
    assert "nests:" not in text and "type: mnl\n" in text
    ws.edit(MODE, None, "add_nest", {"name": "car", "members": ["drive_alone", "shared_ride"]})
    text = (ws.root / SPEC).read_text()
    assert "nests:\n  car: [drive_alone, shared_ride]\n" in text and "type: nested_logit\n" in text


def test_the_top_of_the_nests_follows_when_it_is_written_out(ws):
    spec = ws.root / SPEC
    spec.write_text(spec.read_text().replace("nests:\n", "nests:\n  root: [auto, pt, walk, bike]\n"))
    ws.edit(MODE, None, "add_nest", {"name": "active", "members": ["walk", "bike"]})
    assert "  root: [auto, pt, active]\n" in spec.read_text()
    ws.edit(MODE, None, "add_option", {"name": "horse"})
    assert "  root: [auto, pt, active, horse]\n" in spec.read_text()


def test_an_edit_of_a_starters_model_is_of_a_copy(tmp_path):
    copy_city(tmp_path / "city")
    (tmp_path / "child").mkdir()
    (tmp_path / "child" / "project.yaml").write_text("name: child\nextends: ../city\n")
    ws = Workspace(tmp_path / "child")
    ws.edit(MODE, None, "set_formula", formula("availability", "od.dist <= 2", was="od.dist <= 3", under="walk"))
    assert (ws.root / SPEC).exists() and not (ws.root / CSV).exists()
    ws.undo({"all": True})
    assert not (ws.root / SPEC).exists()


def test_a_list_written_an_item_to_a_line_keeps_the_comments_of_the_others():
    text = "a: 1\nnames:\n- one  # the first\n- two\n# of three\n- three  # why\nb: 2\n"
    assert set_list(text, ("names",), ["one", "new", "three"]) == text.replace("- two\n", "- new\n")
    assert set_list(text, ("names",), ["zero", "one", "two", "three"]) == text.replace("- one", "- zero\n- one")
    assert set_list("x: [1, 2]  # why\n", ("x",), [1, 2, 3]) == "x: [1, 2, 3]  # why\n"


def test_a_column_of_an_option_comes_and_goes_and_leaves_the_other_cells_as_they_are_written():
    text = '# head\nname,index,value,a,b,note\nasc,,,1.0,-0.50,"x, y"\n\nk,,2,,,\n'
    more = with_column(text, "c", "b")
    assert more == '# head\nname,index,value,a,b,c,note\nasc,,,1.0,-0.50,-0.50,"x, y"\n\nk,,2,,,,\n'
    assert without_column(more, "c") == text
    assert with_column("name,value\nk,2\n", "c", None) == "name,value\nk,2\n"  # no alternative has a column


def test_the_options_and_the_groups_of_them_are_sent(ws):
    model = ws.step(MODE)["model"]
    assert model["options"][0] == {"code": "drive_alone", "name": "Drive alone"}
    assert model["sets"]["auto"] == ["drive_alone", "shared_ride"]
