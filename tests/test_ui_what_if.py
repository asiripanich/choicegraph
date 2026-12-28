"""The What if list of the Scenarios screen (ui/what_if.py): what it offers, a draft that is checked, and the scenario it makes."""

import json
from collections.abc import Iterable
from pathlib import Path

import pytest

from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.world.catalog import store_folders
from choicegraph.errors import ChoicegraphError
from choicegraph.ui import what_if
from choicegraph.ui.workspace import Workspace
from citydata import copy_city

NAMES = ("car_time", "train_fare", "train_ivt", "bus_fare", "bus_ivt")
WORDS = """
skims:
  "*_fare|*_FAR": Transit fares
  bus_fare: Bus fares
  car_time: Driving times
  boat_time: Time in boats
what_if:
  free_transit: {says: Transit is free, skims: {"*_fare|*_FAR": 0}}
  dearer: {says: Driving costs 50% more, constants: {fuel: +50%}}
  boats: {says: Boats are quick, skims: {boat_time: -20%}}
  tolls: {says: Tolls are high, constants: {toll: +100%}}
"""


def store_with(root: Path, names: Iterable[str]) -> None:
    """The project's skim store, with nothing in it but the list of its skims."""
    decl = ProjectDecl.load(root)
    for folder in store_folders(decl.skims, decl.root, decl.options):
        folder.mkdir(parents=True)
        entries = [{"name": n, "period": p} for n in names for p in ("AM", "MD")]
        (folder / "manifest.json").write_text(json.dumps({"matrices": entries}), encoding="utf-8")


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The test city with two constants, skims that only their manifest says are there, and words for both."""
    root = copy_city(tmp_path_factory.mktemp("what_if") / "city")
    project = root / "project.yaml"
    told = project.read_text(encoding="utf-8").replace(
        "data: data.py:build", "inputs: {zones: zones.csv}\nskims: skims"
    )
    project.write_text(told, encoding="utf-8")
    (root / "constants.yaml").write_text(
        "fuel: 20    # cents a kilometre\nwait_by_area: {1: 5.5, 2: 9.5}\nnothing: 0\n", encoding="utf-8"
    )
    store_with(root, NAMES)
    words = root / "packages" / "travel" / "words.yaml"
    words.write_text((words.read_text(encoding="utf-8") if words.is_file() else "") + WORDS, encoding="utf-8")
    (root / "scenarios").mkdir()
    (root / "scenarios" / "free_buses.yaml").write_text("skims: {times: {bus_fare: 0}}\n", encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def ws(made):
    return Workspace(made)


def draft(*changes: tuple[str, object], **more) -> dict:
    return {"changes": [{"of": of, "by": by} for of, by in changes], **more}


def wrong(ws, *changes: tuple[str, object]) -> str:
    return " / ".join(what_if.checked(ws, draft(*changes))["problems"])


def test_it_offers_what_fits_the_project_and_each_thing_in_words(ws):
    offered = what_if.offered(ws)
    assert [(r["says"], r["changes"]) for r in offered["ready"]] == [
        ("Transit is free", [{"of": "skims/*_fare", "by": "0"}]),
        ("Driving costs 50% more", [{"of": "constants/fuel", "by": "+50%"}]),
    ]  # no boats and no toll here
    things = {t["id"]: t for t in offered["things"]}
    assert things["constants/fuel"]["note"] == "cents a kilometre" and things["constants/fuel"]["base"] == "20"
    assert (things["skims/*_fare"]["says"], things["skims/*_fare"]["skims"]) == ("Transit fares", 2)
    assert "skims/boat_time" not in things and offered["skims"] == sorted(NAMES) and not offered["no_skims"]


def test_a_draft_says_what_each_change_does_and_the_file_it_would_write(ws):
    given = draft(("constants/fuel", "+50%"), ("skims/*_fare", "-20%"), question="What if\n  fares fell?")
    out = what_if.checked(ws, given, lint=True)
    assert out["problems"] == [] and out["same"] is None
    assert [(c["was"], c["now"], c["said"]) for c in out["changes"]] == [("20", "30", "50% more"), ("", "", "20% less")]
    assert out["description"] == "Fuel: 50% more, Transit fares: 20% less"
    assert out["file"] == f"scenarios/{out['name']}.yaml"
    assert out["text"].splitlines()[0] == "# Asked: What if fares fell?"
    assert what_if.question_of(out["text"]) == "What if fares fell?"


def test_skims_of_several_names_are_said_by_all_of_them(ws):
    of = {pattern: what_if.Things(ws, ws._loaded()).of(f"skims/{pattern}").says for pattern in NAMED}
    assert of == NAMED


NAMED = {
    "bus_fare|car_time": "Bus fares and driving times",
    "train_fare": "Transit fares (train_fare)",
    "train_ivt": "train_ivt",
}


def test_a_table_changes_whole_or_by_one_of_its_numbers(ws):
    whole = what_if.checked(ws, draft(("constants/wait_by_area", "-50%")))["text"]
    one = what_if.checked(ws, draft(("constants/wait_by_area[2]", 4)))["text"]
    assert "2.75" in whole and "4.75" in whole
    assert "4" in one and "5.5" not in one


@pytest.mark.parametrize(
    "of, by, says",
    [
        ("constants/feul", "+50%", "no constant feul; closest: fuel"),
        ("skims/*_fares", 0, "no skim is named *_fares"),
        ("skims/", 0, "no skim is named"),
        ("options/method", 1, "is no constant and no skim"),
        ("../../secret.yaml", 1, "is no constant and no skim"),
        ("constants/fuel", "", "say how much"),
        ("constants/fuel", "c.fuel * 2", "a change is a number, or a share"),
        ("constants/fuel", "nan", "a change is a number, or a share"),
        ("constants/fuel", True, "a change is a number, or a share"),
        ("constants/fuel", "-120%", "less than nothing"),
        ("constants/fuel", 20, "fuel is that already"),
        ("constants/nothing", "+50%", "is 0 in the project"),
        ("skims/car_time", -1, "not less than nothing"),
    ],
)
def test_what_a_change_can_not_be(ws, of, by, says):
    assert says in wrong(ws, (of, by))


def test_two_changes_of_one_thing_are_refused(ws):
    assert "fuel is changed twice" in wrong(ws, ("constants/fuel", 25), ("constants/fuel", "+50%"))
    assert "bus_fare" in wrong(ws, ("skims/*_fare", 0), ("skims/bus_fare", 0.5))


def test_a_scenario_that_says_the_same_is_named(ws, made):
    free = made / "scenarios" / "free_buses.yaml"
    was = free.read_text(encoding="utf-8")
    assert what_if.checked(ws, draft(("skims/bus_fare", 0)))["same"] == "free_buses"
    (made / "scenarios" / "later.yaml").write_text("constants: {fuel: 30}\n", encoding="utf-8")
    free.write_text(f"extends: later\n{was}", encoding="utf-8")  # now it changes the fuel too
    assert what_if.checked(Workspace(made), draft(("skims/bus_fare", 0)))["same"] is None
    free.write_text(was, encoding="utf-8")
    (made / "scenarios" / "later.yaml").unlink()


def test_a_time_of_nothing_is_refused_where_a_formula_takes_it_for_no_service(made, tmp_path):
    ws = Workspace(made)
    spec = next(p for p in ws._loaded().files(ws) if p.name == "tour_mode.yaml")
    was = spec.read_text(encoding="utf-8")
    try:
        spec.write_text(was + "# od.bus_fare > 0\navailable: {bus: od.bus_ivt > 0}\n", encoding="utf-8")
        ws = Workspace(made)
        things = what_if.Things(ws, ws._loaded())
        assert "bus_ivt of 0 means that there is no service (tour_mode.yaml:" in things.no_service(
            things.of("skims/bus_ivt")
        )
        assert things.no_service(things.of("skims/bus_fare")) == ""  # it stands in a comment alone
    finally:
        spec.write_text(was, encoding="utf-8")


def test_a_draft_is_written_only_when_it_is_asked_for_and_undone_like_any_edit(made):
    ws = Workspace(made)
    folder = made / "scenarios"
    given = draft(("constants/fuel", "+50%"), name="dear", question="What if fuel cost more?")
    out = ws.edit("", "", "draft_scenario", {**given, "dry": True})
    assert out["name"] == "dear" and not (folder / "dear.yaml").exists()
    ws.edit("", "", "draft_scenario", given)
    try:
        assert ProjectDecl.load(made, scenario="dear").constants.values["fuel"] == 30
        with pytest.raises(ChoicegraphError, match="dear"):  # the name is taken by now
            ws.edit("", "", "draft_scenario", given)
        with pytest.raises(ChoicegraphError, match="nothing yet"):
            ws.edit("", "", "draft_scenario", draft(name="empty"))
        with pytest.raises(ChoicegraphError, match="no constant"):
            ws.edit("", "", "draft_scenario", draft(("constants/x", 1), name="bad"))
        assert sorted(p.name for p in folder.iterdir()) == ["dear.yaml", "free_buses.yaml"]
    finally:
        (folder / "dear.yaml").unlink()


STARTERS = {
    "mtc": "WLK_LOC_WLK_FAR WLK_LOC_WLK_TOTIVT WLK_LOC_WLK_IWAIT WLK_LOC_WLK_WAIT SOV_TIME HOV2_TIME SOVTOLL_VTOLL DIST",
    "sandag": "WALK_LOC_FARE WALK_LOC_TOTALIVTT WALK_LOC_FIRSTWAIT WALK_LOC_XFERWAIT SOV_NT_L_TIME HOV2_L_TIME "
    "SOV_TR_L_TOLLCOST DIST",
}


@pytest.mark.slow
@pytest.mark.parametrize("starter", STARTERS)
def test_every_ready_change_of_a_starter_passes_its_own_check(starter, tmp_path):
    (tmp_path / "project.yaml").write_text(f"extends: activitysim/{starter}\n", encoding="utf-8")
    store_with(tmp_path, STARTERS[starter].split())
    ws = Workspace(tmp_path)
    ready = what_if.offered(ws)["ready"]
    assert {"Transit is free", "Every road is 20% slower"} <= {r["says"] for r in ready}
    assert {r["says"]: what_if.checked(ws, r)["problems"] for r in ready} == {r["says"]: [] for r in ready}
