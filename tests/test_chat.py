"""`choicegraph mcp`: what an AI chat is told of a project, the scenarios that it writes, its runs and their results, and the tools as
the Model Context Protocol has them."""

import asyncio
import base64
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from urllib.parse import parse_qsl

import numpy as np
import polars as pl
import pytest

import dashboard_city
import dashboard_project
import network_runs
import toll_city
from choicegraph.chat import connect, maps, network, open_app, privacy_limits, project_summary, results, who_gains
from choicegraph.chat.answers import Chat, _without
from choicegraph.chat.map_page import _first, page
from choicegraph.cli import main
from choicegraph.core.compare_results import separate_process
from choicegraph.errors import ChoicegraphError
from choicegraph.ui import open_apps
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App
from citydata import copy_city, copy_loop

SECRET = "acme-region"  # the project's folder, which no answer names
CONSTANTS = "fuel: 18.29    # cents a kilometre\nwait_by_area: {1: 5.5, 2: 9.5}\nnone: 0\n"
SEGMENTS = "poor: {description: Income under 60000, households: income < 60000}\n"


def make(folder: Path, copy: Callable[[Path], Path] = copy_city) -> Path:
    root = copy(folder / SECRET)
    (root / "constants.yaml").write_text(CONSTANTS, encoding="utf-8")
    (root / "segments.yaml").write_text(SEGMENTS, encoding="utf-8")
    return root


@pytest.fixture
def chat(tmp_path) -> Chat:
    return Chat(make(tmp_path))


shares_the_runs = pytest.mark.xdist_group("chat")  # so that `ran` is made once


@pytest.fixture(scope="module")
def ran(tmp_path_factory) -> tuple[Chat, str]:
    """A chat that wrote a scenario and ran it, with what it was told of the run: the project's own run went first."""
    chat = Chat(make(tmp_path_factory.mktemp("chat"), copy_loop), wait=60)
    chat.write_scenario(
        "dearer", "Costs weigh twice as much", [{"id": "coefficients/tour_mode/b_cost", "value": "+100%"}]
    )
    return chat, chat.run_scenario("dearer", sample="300")


# --------------------------------------------------------------------------- the project
def test_the_project_is_told_by_the_ids_that_a_change_takes(chat):
    chat.write_scenario("dearer", "Dearer fuel.", [{"id": "constants/fuel", "value": "+50%"}])
    said = chat.about_project()
    assert "- constants/fuel = 18.29: cents a kilometre" in said and "constants/wait_by_area[2] = 9.5" in said
    assert "- dearer: Dearer fuel. Changes: constants/fuel was 18.29, now 27.435." in said
    assert "- poor: Income under 60000" in said and "none yet" in said  # no run
    assert "coefficients/tour_mode/" in chat.coefficients("tour_mode") and "b_cost = -0.35" in chat.coefficients(
        "tour_mode"
    )
    with pytest.raises(ChoicegraphError, match="about_project lists them"):
        chat.coefficients("tour_moed")


def test_the_project_is_told_what_the_specs_call_its_skims(chat):
    spec = chat.workspace.root / "packages" / "travel" / "models" / "tour_mode.yaml"
    with spec.open("a", encoding="utf-8") as file:
        file.write("\nlabels: {money: [cost], length: [dist, no_such_skim]}\n")
    said = project_summary._called(chat.workspace, ["car_cost", "car_time", "dist"])
    assert said == ["- money: skims/*_cost", "- length: skims/dist"]


def test_the_project_is_told_what_who_gains_needs(chat):
    assert "who_gains)" not in chat.about_project()
    settings = chat.workspace.root / "project.yaml"
    settings.write_text(settings.read_text(encoding="utf-8") + "\nmethod: monte_carlo\n", encoding="utf-8")
    assert "who_gains): it needs method: eet" in chat.about_project()


@pytest.mark.parametrize(
    "path", ["C:\\Users\\kim\\acme", "C:/Users/kim/acme", "C:\\\\Users\\\\kim\\\\acme", "c:\\users\\kim/acme"]
)
def test_a_path_of_windows_is_hidden_however_it_is_written(path):
    folder = PureWindowsPath("C:\\Users\\kim\\acme")
    assert _without(folder, "the project", f"no run '{path}/runs/x': base") == "no run 'the project/runs/x': base"


# --------------------------------------------------------------------------- a scenario
def test_a_scenario_is_written_with_its_numbers_worked_out(chat):
    said = chat.write_scenario(
        "mix",
        "Fuel up,\nshorter waits",
        [
            {"id": "constants/fuel", "value": "+50%"},
            {"id": "constants/wait_by_area", "value": "-20%"},
            {"id": "coefficients/tour_mode/b_cost", "value": "-0.5"},
        ],
    )
    assert "- constants/fuel goes from 18.29 to 27.435 (Fuel, cents a kilometre)" in said
    assert "wait_by_area[1] from 5.5 to 4.4, wait_by_area[2] from 9.5 to 7.6" in said
    assert (chat.workspace.root / "scenarios" / "mix.yaml").read_text(encoding="utf-8") == (
        "description: Fuel up, shorter waits\nconstants:\n  fuel: 27.435\n  wait_by_area:\n    1: 4.4\n    2: 7.6\n"
        "coefficients:\n  tour_mode:\n    b_cost: -0.5\n"
    )


FUEL = {"id": "constants/fuel", "value": "+50%"}


@pytest.mark.parametrize(
    ("name", "changes", "why"),
    [
        ("dearer", [FUEL], "has a scenario dearer already"),
        ("../up", [FUEL], "is made of letters"),
        ("new", [], "changes nothing"),
        ("new", [FUEL, {"id": "constants/feul", "value": "1"}], "no constant feul.*fuel"),
        ("new", [FUEL, FUEL], "changed twice"),
        ("new", [{"id": "constants/fuel", "value": "50%"}], "a share with its sign"),
        ("new", [{"id": "constants/fuel", "value": "nan"}], "a share with its sign"),
        ("new", [{"id": "constants/fuel", "value": "-120%"}], "less than nothing"),
        ("new", [{"id": "constants/fuel", "value": "18.29"}], "leaves constants/fuel as it is"),
        ("new", [{"id": "constants/none", "value": "+10%"}], "a share of 0 is 0"),
        ("new", [{"id": "coefficients/tour_mode/b_cots", "value": "1"}], "no coefficient b_cots"),
        ("new", [{"id": "options/seed", "value": "1"}], "is nothing to change"),
        ("new", [{"id": "skims/TIME", "value": "0.5"}], "the skims are not made yet|no skim is named"),
    ],
)
def test_a_scenario_that_is_refused_leaves_no_file(chat, name, changes, why):
    chat.write_scenario("dearer", "Dearer", [FUEL])
    before = sorted(chat.workspace.root.rglob("*"))
    with pytest.raises(ChoicegraphError, match=why):
        chat.write_scenario(name, "x", changes)
    assert sorted(chat.workspace.root.rglob("*")) == before


def test_a_change_is_for_a_group_that_the_chat_can_name(chat):
    assert "- poor: Income under 60000 (income < 60000)" in chat.about_project()
    known = next(line for line in chat.about_project().splitlines() if line.startswith("- persons: "))
    assert "worker" in known
    said = chat.name_group("workers", "People who work", persons="worker")
    assert "persons with worker" in said and "changes no result" in said
    said = chat.write_scenario(
        "fair",
        "Dearer fuel, not for workers, and cheap for the poor",
        [FUEL, {**FUEL, "value": "18.29", "group": "workers"}, {**FUEL, "value": "-50%", "group": "poor"}],
    )
    assert "- constants/fuel for poor alone goes from 18.29 to 9.145" in said
    assert (
        (chat.workspace.root / "scenarios" / "fair.yaml")
        .read_text(encoding="utf-8")
        .endswith(
            "constants:\n  fuel: 27.435\ngroups:\n  workers:\n    constants:\n      fuel: 18.29\n  poor:\n    constants:\n      fuel: 9.145\n"
        )
    )
    assert "constants/fuel for poor alone was 18.29, now 9.145" in chat.about_project()


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"group": "por"}, "no segment 'por'.*poor.*name_group"),
        ({"group": "trips"}, "part of the tours"),
        ({"id": "coefficients/tour_mode/b_cost", "group": "poor"}, "p.name"),
        ({"id": "constants/wait_by_area", "group": "poor"}, "is a table"),
        ({"value": "18.29", "group": "poor"}, "as it is"),
    ],
)
def test_what_can_not_change_for_a_group_says_why(chat, change, why):
    with (chat.workspace.root / "segments.yaml").open("a", encoding="utf-8") as file:
        file.write("trips: {tours: person > 0}\n")
    with pytest.raises(ChoicegraphError, match=why):
        chat.write_scenario("new", "x", [{**FUEL, **change}])


@pytest.mark.parametrize(
    ("name", "who", "why"),
    [
        ("poor", {"persons": "worker"}, "already"),
        ("some", {}, "who is in it"),
        ("some", {"persons": "agee > 3"}, "no column 'agee'"),
        ("some", {"persons": "worker +"}, "persons"),
    ],
)
def test_a_group_that_can_not_be_is_not_written(chat, name, who, why):
    with pytest.raises(ChoicegraphError, match=why):
        chat.name_group(name, "x", **who)
    assert (chat.workspace.root / "segments.yaml").read_text(encoding="utf-8") == SEGMENTS


# --------------------------------------------------------------------------- runs and results
@pytest.mark.slow
@shares_the_runs
def test_a_scenario_is_run_beside_the_project_and_read_against_it(ran):
    chat, said = ran
    assert said.startswith("dearer finished in ")
    told = chat.results("dearer")
    assert "dearer (" in told.text and ", beside base (" in told.text and "It holds 300 households." in told.text
    [mode] = chat.results("dearer", table="tour_mode").chart["parts"]
    car = next(r for r in mode["rows"] if r["x"] < 0 and r["clear"])
    assert (
        f"went from {car['was']} to {car['now']} ({car['by']} points, range {car['range'].removesuffix(' points')})"
        in (chat.results("dearer", table="tour_mode").text)
    )
    assert "of the segment poor" in chat.results("dearer", segment="poor").text
    assert chat.results("base").chart["parts"][0]["kind"] == "tiles"  # it stands alone
    for wrong, why in (
        ({"run": "none"}, "no finished run"),
        ({"run": "base", "table": "x"}, "no table"),
        ({"run": "base", "segment": "x"}, "no segment"),
    ):
        with pytest.raises(ChoicegraphError, match=why):
            chat.results(**wrong)


@pytest.mark.slow
@shares_the_runs
def test_the_run_that_all_are_read_against_is_not_made_again(ran):
    chat, _ = ran
    with pytest.raises(ChoicegraphError, match="has a finished run, base"):
        chat.run_scenario()
    with pytest.raises(ChoicegraphError, match="leave sample out"):
        chat.run_scenario("dearer", sample="100")
    with pytest.raises(ChoicegraphError, match="no run base that this chat started is going"):
        chat.stop_run("base")


@pytest.mark.slow
@shares_the_runs
def test_a_run_that_failed_says_where_and_keeps_the_reason_here(ran, tmp_path):
    root = shutil.copytree(ran[0].workspace.root, tmp_path / SECRET)
    failed = '{"status": "failed", "message": "household 123456 has no zone", "seconds": 2}'
    (root / "runs" / "dearer" / "run.json").write_text(failed, encoding="utf-8")
    said = Chat(root).run_status("dearer")
    assert "dearer failed" in said and "runs/dearer/run.log" in said and "123456" not in said


@pytest.mark.slow
@shares_the_runs
def test_no_answer_holds_a_place_a_handful_of_people_or_a_path(ran):
    chat, _ = ran
    names = [r["name"] for r in chat.dashboard.view("base", ["dearer"], {})["panels"]]
    said = [chat.about_project(), chat.results("dearer").text, chat.run_status("base")]
    assert SECRET not in "".join(said) and str(chat.workspace.root.parent) not in "".join(said)
    assert chat.clean(f"{chat.workspace.root}/scenarios/x.yaml: wrong") == "scenarios/x.yaml: wrong"
    private = {"by_zone": False, "by": ["home_zone"], "kind": "stat", "alternatives": []}
    assert results._private(private) and results._private({**private, "by": ["household_id"]})
    assert not results._private({**private, "by": ["tour_mode"]}) and names
    few = {"value": "count", "whole": True, "rows": 300}
    assert results._few(few, {"values": {"": 3, "dearer": 20}}, "dearer")  # beside 20, the change tells of the 3
    assert not results._few(few, {"values": {"": 0, "dearer": 20}}, "dearer")


def only_mode(chat: Chat, run: str) -> str:
    """The run that another is read beside, and the note of a pair that is not alike."""
    told = chat.results(run).text
    assert "not quite alike" not in told, told
    return told.splitlines()[0]


@pytest.mark.slow
@shares_the_runs
def test_several_seeds_are_run_in_folders_of_their_own_and_the_run_of_one_seed_stays(ran, tmp_path):
    chat = Chat(shutil.copytree(ran[0].workspace.root, tmp_path / SECRET), wait=120)
    root = chat.workspace.root
    one = (root / "runs" / "dearer" / "run.json").read_text(encoding="utf-8")
    for wrong, why in (({"seeds": 2}, "3 to 20"), ({"seeds": 3, "sample": "100"}, "leave sample out")):
        with pytest.raises(ChoicegraphError, match=why):
            chat.run_scenario("dearer", **wrong)
    said = chat.run_scenario("dearer", seeds=3)
    assert "Running base_seeds and dearer_seeds with 3 seeds each." in said and "dearer_seeds finished in " in (
        chat.run_status("dearer_seeds")
    )
    assert (root / "runs" / "dearer" / "run.json").read_text(encoding="utf-8") == one
    # each is read beside the one of as many seeds, though the newer run of the project as it is has several
    assert "beside base_seeds (10% of households, 3 seeds)" in only_mode(chat, "dearer_seeds")
    assert "beside base (" in only_mode(chat, "dearer")
    assert "means of runs with several seeds, each of 300 households" in chat.results("dearer_seeds").text
    assert "base_seeds: the project as it is, 3 seeds finished, a sample of 10%" in chat.about_project()
    with pytest.raises(ChoicegraphError, match="already holds dearer with 3 seeds"):
        chat.run_scenario("dearer", seeds=3)
    chat.write_scenario("cheaper", "x", [{"id": "coefficients/tour_mode/b_cost", "value": "-50%"}])
    assert "with 3 seeds beside base_seeds, which is there already" in chat.run_scenario("cheaper", seeds=3)
    with pytest.raises(ChoicegraphError, match="from a run with one seed"):
        chat.what_did_what("cheaper_seeds")


@pytest.mark.slow
def test_a_run_of_several_seeds_that_the_person_made_is_never_replaced(tmp_path):
    chat = Chat(make(tmp_path, copy_loop), wait=120)
    root = chat.workspace.root
    assert main(["run", str(root), "--seeds", "3", "--sample", "300", "-q", "--no-compile"]) == 0
    chat.write_scenario("dearer", "x", [{"id": "coefficients/tour_mode/b_cost", "value": "+100%"}])
    assert "Running dearer_seeds with 3 seeds beside base" in chat.run_scenario("dearer")  # as many as the base has
    assert sorted(p.name for p in (root / "runs" / "base").glob("seed*")) == [
        "seed_42",
        "seed_43",
        "seed_44",
        "seeds.json",
    ]
    assert not (root / "runs" / "base" / "run.json").exists()


# --------------------------------------------------------------------------- the app
@pytest.fixture
def pages(tmp_path, monkeypatch) -> list[str]:
    """The addresses that a browser was asked to open, in place of one; the apps of this computer are those of the test."""
    opened: list[str] = []
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(open_app, "in_browser", lambda url: opened.append(url) or True)
    return opened


@pytest.mark.slow
@shares_the_runs
def test_the_app_opens_on_the_results_of_a_run(ran, pages):
    chat, _ = ran
    said = [chat.open_app("dearer"), chat.open_app("base"), chat.open_app()]
    chat.app.close()
    assert "on the results of dearer beside base. It runs until this AI assistant is closed." in said[0]
    assert "on the results of base. " in said[1] and "browser. " in said[2]
    front = pages[2]
    assert pages[:2] == [f"{front}#results?base=base&runs=dearer", f"{front}#results?base=base"]  # one app
    assert not any(hidden in text for text in said for hidden in ("token", "http", "127.0.0.1", SECRET))
    with pytest.raises(ChoicegraphError, match="no run 'half': .*dearer"):
        chat.open_app("half")


@pytest.fixture(scope="module")
def mapped(tmp_path_factory) -> Chat:
    """Two runs that put their trips on roads and transit lines, of which cheap has twice as many."""
    root = dashboard_project.make(tmp_path_factory.mktemp("mapped") / SECRET)
    dashboard_project.run(root)
    network_runs.assigned(root / "runs" / "base")
    shutil.copytree(root / "runs" / "base", root / "runs" / "cheap")
    network_runs.assigned(root / "runs" / "cheap", scale=2)
    network_runs.places(root)
    chat = Chat(root)
    names = pl.DataFrame({"link_id": list(network_runs.NAMES), "name": list(network_runs.NAMES.values())})
    chat.roads._file = lambda table, key: (
        names if table == "links" else None
    )  # as if the project's file of links had names
    return chat


@pytest.mark.parametrize(
    ("asked", "address", "says"),
    [
        ({"show": "roads"}, {"show": "roads"}, "the map of what the roads carry"),
        (
            {"show": "roads", "named": "main street west", "time": "pm"},
            {"show": "roads", "time": "PM", "pick": "link:2"},
            "at Main Street west",
        ),
        ({"show": "roads", "named": "street main"}, {"show": "roads", "pick": "link:1"}, "also fit Main Street west"),
        ({"show": "roads", "named": "mainstreet WEST"}, {"show": "roads", "pick": "link:2"}, "at Main Street west"),
        ({"show": "roads", "named": "2"}, {"show": "roads", "pick": "link:2"}, "at Main Street west"),
        ({"show": "roads", "named": "Main Street east"}, {"show": "roads", "pick": "link:1"}, "at Main Street east"),
        (
            {"show": "transit", "named": "R", "time": "all"},
            {"show": "roads", "what": "transit", "time": "all", "pick": "line:r"},
            "over the whole day",
        ),
    ],
)
def test_the_app_opens_on_the_map_of_what_was_asked_about(mapped, pages, asked, address, says):
    assert says in mapped.open_app("base", **asked)
    mapped.app.close()
    assert dict(parse_qsl(pages[0].partition("#results?")[2])) == {"base": "base", **address}


@pytest.mark.parametrize(
    ("asked", "why"),
    [
        ({"show": "roads", "named": "Broadway"}, "no road 'Broadway'. "),
        ({"show": "transit", "named": "b9"}, "no transit line 'b9'. Did they mean b2; b1?"),
        ({"show": "how", "named": "a"}, "'a' could be "),
        ({"show": "roads", "time": "night"}, "no time 'night': AM, PM, or all"),
        ({"show": "roads", "change": True}, "beside no other run"),
        ({"show": "parks"}, "nothing to show called 'parks': roads, transit, or a table: "),
        ({"named": "b1"}, "say in page or show which one"),
    ],
)
def test_a_map_that_is_not_there_says_why_and_opens_nothing(mapped, pages, asked, why):
    with pytest.raises(ChoicegraphError, match=re.escape(why)):
        mapped.open_app("base", **asked)
    assert not pages


def test_the_app_opens_on_a_change_of_the_roads_and_on_a_table_by_area(mapped, pages, monkeypatch):
    monkeypatch.setattr(
        results, "base_of", lambda dashboard, run, against="": "base"
    )  # as of a scenario: these two are no scenarios
    assert "how the riders of the transit lines change in PM, at the line b1" in mapped.open_app(
        "cheap", "transit", "b1", "PM", change=True
    )
    mapped.open_app("cheap", "how", "drive")
    mapped.app.close()
    roads, table = (dict(parse_qsl(p.partition("#results?")[2])) for p in pages)
    beside = {"base": "base", "runs": "cheap", "of": "cheap"}
    assert roads == {**beside, "show": "roads", "what": "transit", "see": "change", "time": "PM", "pick": "line:b1"}
    assert table == {**beside, "show": "map", "open": "how", "pick": 'nest:["DRIVE"]'}


# --------------------------------------------------------------------------- the map in the chat
def unpacked(text: str) -> list[int]:
    """The numbers of network.pack, as the page reads them."""
    out, value, shift = [], 0, 0
    for byte in base64.b64decode(text):
        value |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            out.append((out[-1] if out else 0) + (-(value + 1) // 2 if value % 2 else value // 2))
            value = shift = 0
    return out


def test_whole_numbers_come_back_as_they_were_packed():
    numbers = [0, 63, -64, 64, 1_000_000, 1_000_000, -5]
    assert unpacked(network.pack(np.array(numbers))) == numbers
    assert network.pack(np.array([], dtype=np.int64)) == ""


def test_the_map_of_the_roads_has_what_each_carries(mapped):
    found = mapped.network("cheap", "base", maps.Asked("roads", "main street west", "PM", change=True))
    numbers = {key: unpacked(found.map[key]) for key in ("id", "now", "was", "full")}
    assert numbers["id"] == [1, 2, 3, 9]
    assert numbers["now"][1] == 1600 and numbers["was"][1] == 800 - 1600  # beside what it carries now
    assert numbers["full"][1] == 220 and found.map["pick"] == {"id": 2}
    assert [found.map["names"][k] for k in unpacked(found.map["name"])][:2] == ["Main Street east", "Main Street west"]
    assert "- Main Street west: 1,600, 800 in base (+100.0%), 220% full" in found.text


def test_a_road_that_a_handful_of_people_use_is_not_on_the_map(mapped, monkeypatch):
    monkeypatch.setattr(network, "FEW", 1000)
    found = mapped.network("base", "base", maps.Asked("roads", time="AM"))
    assert not unpacked(found.map["id"]) and "base" not in found.map["base"] and "- " not in found.text


def test_a_click_on_a_line_of_the_map_gets_the_lines_there(mapped):
    found = mapped.network("cheap", "base", maps.Asked("transit", "b1", "AM", change=True)).map
    assert (found["pick"]["now"], found["pick"]["was"], len(found["pick"]["pieces"])) == (80, 40, 2)
    lines = [mapped.lines_here("cheap", "base", "AM", k)["lines"] for k in unpacked(found["id"])]
    assert ["b1"] in [[line["id"] for line in each] for each in lines]
    with pytest.raises(ChoicegraphError, match="no piece 99"):
        mapped.lines_here("cheap", "base", "AM", 99)


def test_a_line_that_is_asked_for_has_no_gap_where_few_ride(mapped, monkeypatch):
    monkeypatch.setattr(network, "FEW", 35)  # b1 has 30 riders on one of its pieces, 25 on the other
    found = mapped.network("base", "base", maps.Asked("transit", "b1", "AM")).map
    carried = dict(zip(unpacked(found["id"]), unpacked(found["now"])))

    assert set(found["pick"]["pieces"]) <= set(carried) and 0 in carried.values()


def test_a_type_of_line_keeps_its_colour_all_day():
    """The colours go by the whole day in the base: how far each type carries how many."""
    its = {"from": [0, 1], "to": [1, 2], "type": ["bus", "rail"], "types": {"bus": "Bus", "rail": "Rail"}}
    its["runs"] = {
        "base": {"load": [[90, 10], [10, 40]]},
        "other": {"load": [[900, 0], [0, 0]]},
    }  # rail goes four times as far
    view = {"nodes": {"x": [0, 1, 5], "y": [0, 0, 0]}, "periods": [{"name": "AM"}, {"name": "PM"}]}
    assert network._types(view, its, "base") == ["rail", "bus"]


def test_a_page_of_the_chat_holds_the_parts_of_the_app_that_it_needs():
    text = page("map.html", ("zone-map.css",))
    assert ".zm-zoom" in text and "function ZoneMap" in text and "THE PARTS" not in text and "THE SHEETS" not in text
    assert not re.search(r"^(import|export)\b", text, re.MULTILINE)


def test_every_value_that_a_line_of_a_module_gives_is_found():
    line = 'NONE = "none", BOTH = "a, b = c", of = (x, y = 2) => ({ z: x }), last = [1, 2];'
    assert _first(line) == ["NONE", "BOTH", "of", "last"]


def test_a_run_without_results_opens_on_the_run_screen(chat, pages):
    folder = chat.workspace.root / "runs" / "broken"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text('{"name": "broken", "status": "failed"}', encoding="utf-8")
    assert "on the Run screen of broken, which has no results" in chat.open_app("broken")
    chat.app.close()
    assert pages[0].endswith("#run?of=broken")


def test_the_app_opens_on_the_page_that_was_asked_for(mapped, pages):
    """The page and what is picked on it, by the words of the person, and what the chat is told of it."""
    steps = mapped.workspace.steps()["steps"]
    model = next(step["id"] for step in steps if step["kind"] == "model")
    short = model.partition(".")[2]
    for asked, address, says in (
        ({"page": "scenarios"}, "scenarios", "on Scenarios"),
        ({"page": "constants", "run": "base"}, "project/constants", "on Project › Constants and options"),
        ({"page": "columns", "named": "Persons"}, "project/tables/persons", "at persons"),
        ({"page": "model", "named": short.replace("_", " ")}, model, f"on the page of {short}"),
        ({"page": "model", "named": model, "part": "nests"}, f"{model}?tab=nests", "at its tab Nests where it has one"),
        ({"page": "model", "named": f"the {short} model", "part": "table view"}, f"{model}?tab=table", "at its tab Utility"),
        ({"part": "table", "named": short}, f"{model}?tab=table", "at its tab Utility"),
        ({"page": "results", "part": "table", "run": "base"}, "results?base=base&view=table", "as Table"),
        ({"page": "run", "named": short}, f"run/{model}", f"at {short}"),
        ({"page": "results", "run": "base"}, "results?base=base", "on the results of base"),
        ({"page": "run_details", "run": "base"}, "results?base=base&show=how", "the run details"),
        ({"page": "explain_model", "named": short}, f"explain/-/model/{short}", "of the newest run"),
        ({"page": "explain_household", "run": "base"}, "explain/base", "One household of base, the first one"),
        ({"page": "explain_household", "run": "base", "named": "31"}, "explain/base/31", "tells them if the run has none"),
    ):  # fmt: skip
        said = mapped.open_app(**asked)
        assert (pages[-1].partition("#")[2], says in said) == (address, True), (asked, said)
        assert "31" not in said, "a number of a household goes to the browser and is not said again"
    mapped.app.close()


def test_a_page_that_is_not_there_says_why_and_opens_nothing(mapped, pages):
    for asked, why in (
        ({"page": "roads"}, "no page 'roads' in the app; there are model, "),
        ({"page": "model"}, "say in named which model"),
        ({"page": "model", "named": "zebra"}, "no model or step 'zebra'"),
        ({"page": "scenarios", "named": "cheap"}, "leave named out"),
        ({"page": "scenarios", "part": "nests"}, "part is for the pages model, results and set_up_estimation"),
        ({"part": "nests"}, "say in named which model"),
        ({"page": "results", "run": "base", "part": "nests"}, "no part 'nests' of the results"),
        ({"page": "validation", "run": "base"}, "not compared with observed data yet"),
        ({"page": "calibrate", "named": "modes"}, "the project has no calibration yet"),
        ({"page": "set_up_estimation", "part": "result"}, "say in named which estimation"),
        ({"page": "who_gains", "run": "base"}, "base stands beside no other run"),
        ({"page": "explain_household", "named": "31"}, "of which run"),
        ({"page": "explain_household", "run": "base", "named": "the Smiths"}, "goes by its number"),
        ({"page": "explain_model", "run": "none"}, "no finished run 'none'"),
        ({"page": "scenarios", "show": "roads"}, "give one of them"),
    ):
        with pytest.raises(ChoicegraphError, match=re.escape(why)):
            mapped.open_app(**asked)
    assert not pages


def test_an_app_that_already_runs_on_the_project_is_the_one_that_opens(chat, pages, tmp_path):
    root, folder = chat.workspace.root, tmp_path / "config/choicegraph/running"
    there = App(Workspace(root))
    with open_apps.noted(there):
        threading.Thread(target=there.serve_forever, daemon=True).start()
        [file] = folder.iterdir()
        assert sys.platform == "win32" or file.stat().st_mode & 0o077 == 0  # it holds the token
        assert "until this AI assistant" not in chat.open_app()
        assert open_apps.find(root, flow="other") is None and open_apps.find(root.parent) is None
        killed = folder / "1.json"
        killed.write_text(file.read_text(encoding="utf-8"), encoding="utf-8")
        assert open_apps.find(root).url == there.url and not killed.exists()
        there.shutdown()
    there.server_close()
    assert pages == [there.url] and not list(folder.iterdir())


def test_a_browser_gets_the_address_where_no_other_user_can_read_it(chat, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    asked = []
    monkeypatch.setattr(
        open_app.subprocess, "run", lambda argv, **how: asked.append((argv, how)) or SimpleNamespace(returncode=1)
    )
    with pytest.raises(ChoicegraphError, match="no browser could be opened"):
        chat.open_app()
    chat.app.close()
    [(argv, how)] = asked
    assert "token=" in how["input"] and not any("token=" in part for part in argv)
    assert how["stdout"] == how["stderr"] == subprocess.DEVNULL  # the protocol's own channel is standard output


def test_an_app_that_can_open_no_port_says_what_to_do(chat, pages, monkeypatch):
    def refused(project):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(open_app, "App", refused)
    with pytest.raises(ChoicegraphError, match="Operation not permitted.*choicegraph ui"):
        chat.open_app()
    chat.app.close()
    assert not pages


# --------------------------------------------------------------------------- the protocol
@pytest.mark.slow
@shares_the_runs
def test_the_server_answers_as_the_protocol_has_it(ran):
    """An app that draws charts gets the numbers of one beside the text; another gets how to draw them."""
    from mcp import Client
    from mcp.client import advertise

    from choicegraph.chat.server import build

    async def talk(*extensions):
        async with Client(build(ran[0]), extensions=extensions) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            page = (await client.read_resource(tools["results"].meta["ui"]["resourceUri"])).contents[0]
            ground = (await client.read_resource(tools["network_map"].meta["ui"]["resourceUri"])).contents[0]
            assert ground.meta["ui"]["csp"] == {
                "connectDomains": ["https://tiles.openfreemap.org"],
                "resourceDomains": ["https://tile.openstreetmap.org"],
            }
            assert tools["lines_here"].meta["ui"]["visibility"] == ["app"]
            wrong = await client.call_tool("results", {"run": f"{ran[0].workspace.root}/runs/x"})
            return tools, page, wrong, await client.call_tool("results", {"run": "dearer"})

    tools, page, wrong, plain = asyncio.run(talk())
    writes = [name for name, tool in tools.items() if not tool.annotations.read_only_hint]
    assert writes == [
        "what_did_what",
        "write_scenario",
        "propose_edit",
        "name_group",
        "run_scenario",
        "write_calibration",
        "write_estimation",
        "calibrate",
        "estimate",
        "stop_run",
        "open_app",
        "zoom_map",
        "switch_view",
        "household_in_app",
        "point_at",
        "note_in_app",
    ]
    assert page.mime_type == "text/html;profile=mcp-app" and "ui/initialize" in page.text
    assert wrong.is_error and SECRET not in wrong.content[0].text
    assert plain.structured_content is None and "draw each change as a dot" in plain.content[0].text
    draws = advertise("io.modelcontextprotocol/ui", {"mimeTypes": ["text/html;profile=mcp-app"]})
    *_, drawn = asyncio.run(talk(draws))
    assert drawn.structured_content == ran[0].results("dearer").chart
    assert "do not draw them again" in drawn.content[0].text


@pytest.mark.slow
@shares_the_runs
def test_each_of_several_projects_says_which_it_is(ran):
    """A chat may have the servers of several projects: every tool, answer, refusal and chart of one with a name has it."""
    from mcp import Client
    from mcp.client import advertise

    from choicegraph.chat.server import build

    async def talk(name):
        draws = advertise("io.modelcontextprotocol/ui", {"mimeTypes": ["text/html;profile=mcp-app"]})
        async with Client(build(ran[0], name), extensions=[draws]) as client:
            tools = (await client.list_tools()).tools
            asked = ("about_project", {}), ("results", {"run": "dearer"}), ("results", {"run": "x"}), ("run_status", {"run": "dearer"})  # fmt: skip
            number = {"name": "x", "description": "x", "changes": [{"id": "constants/fuel", "value": 18.29}]}
            assert "leaves constants/fuel" in (await client.call_tool("write_scenario", number)).content[0].text
            return client.server_info.name, tools, [await client.call_tool(tool, args) for tool, args in asked]

    server, tools, answers = asyncio.run(talk("brisbane"))
    assert server == "choicegraph-brisbane"
    assert all(
        t.description.startswith("Of the project brisbane. ") and t.title.startswith("brisbane: ") for t in tools
    )
    texts = [a.content[0].text for a in answers]
    assert all("Project brisbane\n" in text for text in texts) and answers[2].is_error
    assert "If there are several and they name none, ask which" in texts[0]
    assert answers[1].structured_content["title"] == "brisbane: dearer beside base"
    assert not any(SECRET in text for text in texts)
    server, tools, answers = asyncio.run(talk(""))
    assert server == "choicegraph" and "Of the project" not in tools[0].description
    assert answers[0].content[0].text == ran[0].about_project()


def test_several_projects_are_connected_side_by_side(tmp_path):
    said = connect.setup(tmp_path, name="bay-area")
    assert '"choicegraph-bay-area": {' in said and "claude mcp add choicegraph-bay-area -- " in said
    assert '"--name",\n        "bay-area"' in said and "--name bay-area" in said
    for wrong in ("bay area", "-x", "a" * 25, "กรุงเทพ"):
        with pytest.raises(ChoicegraphError, match="up to 24 letters"):
            connect.serve(tmp_path, name=wrong)


def test_a_person_who_starts_it_reads_how_to_connect_a_program(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    root = make(tmp_path)
    assert connect.serve(root) == 0
    said = capsys.readouterr().out
    assert (
        '"mcpServers"' in said and "claude mcp add choicegraph -- " in said and str(root) in said.replace("\\\\", "\\")
    )


# --------------------------------------------------------------------------- what is not told, and why
@pytest.mark.parametrize(
    ("who", "why"),
    [
        ({"households": "hh_id == 1"}, "goes by hh_id, which is an id"),
        ({"persons": "person_id == 1"}, "goes by person_id, which is an id"),
        ({"households": "home_zone == 401"}, "goes by home_zone, which holds a zone"),
    ],
)
def test_a_chat_names_no_group_by_an_id_or_a_zone(chat, who, why):
    with pytest.raises(ChoicegraphError, match=f"Not shown, to protect privacy: .*{why}.*Tell the person"):
        chat.name_group("one", "x", **who)
    assert (chat.workspace.root / "segments.yaml").read_text(encoding="utf-8") == SEGMENTS


def test_a_chat_hears_of_no_group_of_a_few_and_the_chart_says_why(tmp_path):
    from mcp import Client
    from mcp.client import advertise

    from choicegraph.chat.server import build

    root = toll_city.make(tmp_path / SECRET)
    toll_city.run(root, "base")
    (root / "segments.yaml").write_text(
        "rich: {households: income > 250000}\nmost: {households: income < 250000}\n", encoding="utf-8"
    )
    chat = Chat(root)
    assert "It holds 600 households." in chat.results("base").text
    for segment, why in (("rich", "holds fewer than 20 households"), ("most", "all but fewer than 20 households")):
        with pytest.raises(ChoicegraphError, match=why):
            chat.results("base", segment=segment)

    async def talk():
        draws = advertise("io.modelcontextprotocol/ui", {"mimeTypes": ["text/html;profile=mcp-app"]})
        async with Client(build(chat), extensions=[draws]) as client:
            return await client.call_tool("results", {"run": "base", "segment": "rich"})

    said = asyncio.run(talk())
    assert "Tell the person" in said.content[0].text and not said.is_error
    card = said.structured_content
    assert card["title"] == "Not shown" and card["parts"] == [] and "fewer than 20 households" in card["note"]


@pytest.mark.parametrize(
    ("message", "said"),
    [
        ("/tmp/Client Acme/base/constants.yaml:10: not valid", "constants.yaml:10: not valid"),
        (r"C:\Users\em\Acme\skims.omx is missing", "skims.omx is missing"),
        ("no folder '../../acme/inputs'", "no folder 'a folder of this computer'"),
        ("coefficients/tour_mode/b_cost costs $/km and/or 1/2", "coefficients/tour_mode/b_cost costs $/km and/or 1/2"),
    ],
)
def test_a_chat_is_told_no_folder_of_this_computer(message, said):
    assert privacy_limits.no_paths(message) == said


# --------------------------------------------------------------------------- who gains, and which change did what
def test_a_chat_hears_who_gains_from_a_scenario_and_of_no_handful(tmp_path, monkeypatch):
    monkeypatch.setattr(
        separate_process, "PROCESSES", False
    )  # worked out here, as a process of its own takes a second to start
    root = toll_city.make(tmp_path / SECRET)
    toll_city.run(root, "base")
    toll_city.run(root, "fares", "fares")
    chat = Chat(root)
    told = chat.who_gains("fares")
    assert not isinstance(told, str)
    assert "fares beside base: what a day is worth to people" in told.text and "households.income" in told.text
    tiles, groups = told.chart["parts"]
    assert tiles["kind"] == "tiles" and groups["rows"][-1]["label"] == "Everyone"
    assert groups["rows"][-1]["by"].startswith("\u2212$") or groups["rows"][-1]["by"].startswith("-$")
    assert "persons.age" in chat.who_gains("fares", by="persons.age").text
    assert SECRET not in told.text
    for wrong, why in (
        ({"run": "fares", "by": "households.home_zone"}, "would be of single places or ids"),
        ({"run": "base"}, "a benefit is of a change"),
        ({"run": "none"}, "no finished run"),
    ):
        with pytest.raises(ChoicegraphError, match=why):
            chat.who_gains(**wrong)


def test_an_answer_that_takes_long_says_to_ask_again(monkeypatch):
    done = threading.Event()

    def slow(*_):
        done.wait()
        return {"why": "nobody travels", "run": "fares"}

    view = SimpleNamespace(gains=slow)
    monkeypatch.setattr(privacy_limits, "answer", lambda *_: None)  # what is not told is not what this asks
    monkeypatch.setattr(results, "_finished", lambda *_: {"a": {"ended": 1}, "b": {"ended": 2}})
    monkeypatch.setattr(results, "base_of", lambda *_: "b")
    worker = who_gains.Gains(view, wait=0)
    assert "Ask who_gains again" in worker.of("a")
    done.set()
    worker.wait = 10
    with pytest.raises(ChoicegraphError, match="nobody travels"):
        worker.of("a")


@pytest.mark.slow
def test_a_chat_hears_which_change_did_what_once_the_runs_are_made(tmp_path, monkeypatch):
    monkeypatch.setattr(results, "FEW", 0)  # the city is too small for the limit on rows, which other tests ask
    root = dashboard_city.make(tmp_path / SECRET)
    (root / "scenarios" / "pricing.yaml").write_text(
        "constants: {walk_limit: 0.5}\ncoefficients:\n  tour_mode: {b_cost: -1}\nparts:\n  dearer: b_cost\n",
        encoding="utf-8",
    )
    assert main(["run", str(root), "--scenario", "pricing", "--option", "households=80", "-q", "--no-compile"]) == 0
    chat = Chat(root, wait=120)
    told = chat.what_did_what("pricing")  # makes the run that has one part alone
    assert not isinstance(told, str)
    assert "- the part dearer is b_cost: -1" in told.text and "of which walk_limit: " in told.text
    one = told.chart["parts"][0]
    assert [r["label"] for r in one["rows"]] == ["All together", "dearer", "walk_limit"]
    assert one["rows"][0]["x"] == pytest.approx(one["rows"][1]["x"] + one["rows"][2]["x"])
    assert "Tour mode, Bike" in chat.what_did_what("pricing", table="tour_mode").text
    assert SECRET not in told.text
    with pytest.raises(ChoicegraphError, match="stands beside no other run"):
        chat.what_did_what("base")
