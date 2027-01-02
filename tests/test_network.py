"""The part Network of the Results screen: where the nodes are on the map (core.explain.network_nodes), what the links and lines of two
runs carry side by side (core.compare_results.network), and what the app answers of them (ui.network)."""

import json
import shutil

import numpy as np
import polars as pl
import pytest

import dashboard_project
import network_runs
from choicegraph.core.compare_results import network
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.explain.network_nodes import onto
from choicegraph.core.explain.zone_names import Globe, Places, Way
from choicegraph.core.saved.results import Results
from choicegraph.core.settings.zone_map import ZoneMap
from choicegraph.errors import DataError
from choicegraph.ui.answers import Answers
from choicegraph.ui.network import _named, _rounded
from choicegraph.ui.project_view import Workspace
from dashboard_city import edit_meta, seeds_of

# --------------------------------------------------------------------------- where the nodes are
NOWHERE = Places()


def nodes(tmp_path, places: Places = NOWHERE, **columns: list):
    file = tmp_path / "nodes.csv"
    pl.DataFrame(columns).write_csv(file)
    return onto(places, ZoneMap((), node_places=(file,)))


def test_nodes_in_degrees_are_on_the_map_of_the_zones(tmp_path):
    zones = Places(ids=[1, 2], x=[-1000.0, 1000.0], y=[-1000.0, 1000.0], globe=Globe(10.0, 50.0, 70_000.0, 111_000.0))
    got = nodes(tmp_path, zones, N=[7, 5], LON=[10.01, 10.0], LAT=[50.0, 50.01])
    assert got.places is zones and got.ids.tolist() == [5, 7]
    assert got.x == pytest.approx([0, 700]) and got.y == pytest.approx([1110, 0])
    assert got.find(np.array([7, 6, 5, 99])).tolist() == [1, -1, 0, -1]


def test_nodes_in_the_coordinates_of_the_zones_file_move_as_the_zones_did(tmp_path):
    zones = Places(ids=[1, 2], x=[-50.0, 50.0], y=[-50.0, 50.0], way=Way(x=5000.0, y=7000.0))
    got = nodes(tmp_path, zones, node=[1, 2, 3], x=[5010.0, 4990.0, None], y=[7000.0, 7020.0, 7000.0])
    assert got.ids.tolist() == [1, 2] and got.x.tolist() == [10, -10] and got.y.tolist() == [0, 20]


@pytest.mark.parametrize("names", [("lon", "lat"), ("x", "y")])
def test_where_no_zone_has_a_place_the_map_is_the_networks_own(tmp_path, names):
    got = nodes(tmp_path, **{"node": [1, 2], names[0]: [10.0, 10.02], names[1]: [60.0, 60.0]})
    assert got.x[0] == -got.x[1] and got.y.tolist() == [0, 0]
    in_degrees = names[0] == "lon"
    assert got.places.unit == ("metres" if in_degrees else "") and isinstance(got.places.globe, Globe) == in_degrees
    assert got.x[1] == pytest.approx(0.01 * 111_320 / 2 if in_degrees else 0.01)


ZONES = Places(ids=[1, 2], x=[-50.0, 50.0], y=[-50.0, 50.0], globe="the file does not say it", way=Way())


@pytest.mark.parametrize(
    ("columns", "says"),
    [
        ({"stop": [1], "x": [1.0], "y": [1.0]}, "no column 'node' with the number"),
        ({"node": [1], "x": [1.0]}, "does not say where the nodes are"),
        ({"node": [1], "lon": [1.0], "lat": [1.0]}, "not found there: the file does not say it"),
        ({"node": [1, 2, 3], "x": [900.0, 901.0, 902.0], "y": [1.0, 1.0, 1.0]}, "are not where the zones are"),
    ],
)
def test_a_file_of_nodes_that_does_not_fit_says_why(tmp_path, columns, says):
    with pytest.raises(DataError, match=says):
        nodes(tmp_path, ZONES, **columns)


def test_the_roads_of_a_region_are_on_the_map_of_a_few_zones_of_it(tmp_path):
    """examples/mtc/loop: 25 zones of downtown San Francisco, some 3 km across, and the nodes of the whole Bay Area."""
    centre = Globe(-122.40, 37.79, 88_000.0, 111_000.0)
    side = [-1500.0, -750.0, 0.0, 750.0, 1500.0]
    zones = Places(ids=[*range(25)], x=side * 5, y=[y for y in side for _ in side], globe=centre)
    east, north = (a.ravel() for a in np.meshgrid(np.linspace(-0.5, 0.5, 141), np.linspace(-0.5, 0.5, 141)))
    lon, lat = -122.40 + east, 37.79 + north
    got = nodes(tmp_path, zones, node=[*range(len(lon))], lon=lon.tolist(), lat=lat.tolist())
    assert got.places is zones and len(got.ids) == 141**2
    with pytest.raises(DataError, match="are not where the zones are"):  # as many, and none of them near
        nodes(tmp_path, zones, node=[*range(len(lon))], lon=(lon + 3).tolist(), lat=lat.tolist())


# --------------------------------------------------------------------------- the numbers
@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """Two runs, of which cheap has twice the traffic, and the places of the nodes."""
    root = dashboard_project.make(tmp_path_factory.mktemp("network") / "project")
    dashboard_project.run(root)
    network_runs.assigned(root / "runs" / "base")
    shutil.copytree(root / "runs" / "base", root / "runs" / "cheap")
    network_runs.assigned(root / "runs" / "cheap", scale=2)
    network_runs.places(root)
    return root


def ask(root, route: str, **query: str) -> tuple[int, dict]:
    status, text = Answers(Workspace(root)).to_question(route, query)
    return status, json.loads(text)


def test_links_pieces_and_lines_by_period(project):
    got = network.side_by_side(Board(project).on_network("base", "cheap"))
    assert got.periods == ["AM", "PM"] and got.roads.rows["link_id"].to_list() == [1, 2, 3, 4, 9]
    assert got.roads.values["base"]["volume"].tolist() == [[900, 200, 500, 50, 70], [300, 800, 400, 50, 70]]
    assert got.roads.values["cheap"]["full"][1].tolist() == [0.6, 2.2, 1.2, 0.2, 0]
    assert got.transit.rows.rows() == [(11, 12, "bus"), (12, 13, "bus"), (12, 13, "rail")]
    assert got.transit.values["base"]["load"].tolist() == [
        [38, 25, 100],
        [19, 12.5, 50],
    ]  # both lines of the first place
    assert got.lines.rows["line"].to_list() == ["b1", "b2", "r"]
    assert got.lines.values["cheap"]["boardings"].tolist() == [[80, 16, 200], [40, 8, 100]]
    assert got.totals["base"]["boardings"] == {"AM": 148.0, "PM": 74.0, "all": 222.0}


def test_a_link_that_one_run_does_not_have_says_nothing_there(project, tmp_path):
    folder = shutil.copytree(project / "runs" / "cheap", tmp_path / "cheap")
    links = folder / "outputs" / "roads" / "links.parquet"
    pl.read_parquet(links).filter(pl.col("link_id") != 2).write_parquet(links)
    base, other = (Results.of(f, "test") for f in (project / "runs" / "base", folder))
    got = network.side_by_side({"base": [base], "other": [other]})
    assert got.roads.values["base"]["volume"][0].tolist() == [900, 200, 500, 50, 70]
    assert np.isnan(got.roads.values["other"]["volume"][:, 1]).all()


def test_seeds_have_their_mean(project, tmp_path):
    root = shutil.copytree(project, tmp_path / "project")
    seeds_of(root, "many", {1: root / "runs" / "base", 2: root / "runs" / "cheap"})
    runs = Board(root).on_network("many")
    assert network.side_by_side(runs).roads.values["many"]["volume"][0].tolist() == [1350, 300, 750, 75, 105]
    assert network.road(runs, 1)["many"]["volume"] == {"AM": 1350, "PM": 450}
    assert network.line(runs, "b1").boardings["many"] == {"AM": 60, "PM": 30}


# --------------------------------------------------------------------------- what the app answers
def test_the_network_on_a_map(project):
    status, got = ask(project, "network", base="base", run="cheap")
    assert status == 200 and got["why"] == got["refused"] == "" and got["run"] == "cheap"
    assert got["own"]["unit"] == "metres" and got["own"]["globe"]["lat"] == pytest.approx(
        0.01
    )  # the zones have no points
    roads, at = got["roads"], got["nodes"]
    assert roads["id"] == [1, 2, 3, 9] and got["lost"] == 1  # an end of link 4 is not in the file
    assert roads["runs"]["base"]["full"] == [[95, 20, 75, 0], [30, 110, 60, 0]]  # in percent
    assert at["x"][roads["to"][0]] - at["x"][roads["from"][0]] == pytest.approx(1113, abs=2)
    transit = got["transit"]
    assert transit["id"] == ["11-12-bus", "12-13-bus", "12-13-rail"] and set(transit["types"]) == {"bus", "rail"}
    assert transit["lines"]["id"] == transit["lines"]["name"] == ["b1", "b2", "r"]
    assert [r["network"] for r in ask(project, "dashboard/runs")[1]["runs"]] == [["roads", "transit"]] * 2


def test_a_run_without_transit_and_one_that_assigned_nothing(project, tmp_path):
    root = shutil.copytree(project, tmp_path / "project")
    (root / "runs" / "base" / "outputs" / "roads" / "transit.parquet").unlink()
    assert ask(root, "network", base="base")[1]["transit"] is None
    shutil.rmtree(root / "runs" / "base" / "outputs")
    assert ask(root, "network", base="base")[1]["why"] == "base put no trips on roads or lines"
    carried = {r["name"]: r["network"] for r in ask(root, "dashboard/runs")[1]["runs"]}
    assert carried == {"base": [], "cheap": ["roads", "transit"]}


def test_without_the_places_of_the_nodes_it_says_what_to_name(project, tmp_path):
    root = shutil.copytree(project, tmp_path / "project")
    text = (root / "project.yaml").read_text().replace("map: {nodes: inputs/nodes.csv}\n", "")
    (root / "project.yaml").write_text(text)
    got = ask(root, "network", base="base")[1]
    assert "under map: in project.yaml, as nodes:" in got["why"] and got["periods"] and "roads" not in got


def test_a_run_of_other_people_waits_to_be_asked_for(project, tmp_path):
    root = shutil.copytree(project, tmp_path / "project")
    edit_meta(root / "runs" / "cheap", seed=99)
    got = ask(root, "network", base="base", run="cheap")[1]
    assert "seed 99" in got["refused"] and got["run"] == "" and set(got["roads"]["runs"]) == {"base"}
    got = ask(root, "network", base="base", run="cheap", anyway="1")[1]
    assert got["refused"] == "" and set(got["roads"]["runs"]) == {"base", "cheap"}


def test_one_road_the_lines_at_a_place_and_one_line(project):
    pair = {"base": "base", "run": "cheap"}
    road = ask(project, "network/at", **pair, what="link", of="2")[1]["runs"]
    assert road["base"]["volume"] == {"AM": 200, "PM": 800} and road["cheap"]["volume_to_capacity"]["PM"] == 2.2
    assert road["base"]["time"] == {"AM": 2, "PM": 3}
    here = ask(project, "network/at", **pair, what="piece", of="11-12-bus")[1]["lines"]
    assert {line["line"]: line["riders"]["cheap"]["AM"] for line in here} == {"b1": 60, "b2": 16}
    line = ask(project, "network/at", **pair, what="line", of="b1")[1]
    assert line["pieces"] == ["11-12-bus", "12-13-bus"] and line["load"]["base"] == {"AM": [30, 25], "PM": [15, 12.5]}
    assert line["boardings"]["cheap"] == {"AM": 80, "PM": 40}


@pytest.mark.parametrize(("what", "of"), [("line", "zz"), ("link", "1; drop"), ("piece", "11-bus"), ("street", "1")])
def test_a_question_about_nothing_is_refused(project, what, of):
    assert ask(project, "network/at", base="base", what=what, of=of)[0] == 409


# --------------------------------------------------------------------------- who uses them
@pytest.fixture(scope="module")
def split(project, tmp_path_factory):
    """The same project, whose runs say who makes the trips."""
    root = shutil.copytree(project, tmp_path_factory.mktemp("who") / "project")
    network_runs.used(root / "runs" / "base")
    network_runs.used(root / "runs" / "cheap", scale=2)
    return root


def test_each_groups_share_of_the_whole_network(split, project):
    assert ask(project, "network", base="base")[1]["splits"] == {}  # its runs don't say
    got = ask(split, "network", base="base", run="cheap")[1]["splits"]
    income, purpose = got["roads"]
    assert [v["value"] for v in income["values"]] == ["1", "2"]  # by their numbers
    assert [v["value"] for v in purpose["values"]] == ["work", "shopping"]  # the largest first
    assert purpose["values"][0]["said"] == "Work"
    low = (0.5 * 900 + 0.1 * 200 + 0.3 * 500 + 0.2 * 70) / (900 + 200 + 500 + 50 + 70)
    assert income["values"][0]["share"]["cheap"]["AM"] == pytest.approx(low)
    riders = got["transit"][0]["values"][0]["share"]["base"]
    assert riders["all"] == pytest.approx((0.6 * 40 + 0.5 * 8 + 0.1 * 100) / 148)


def test_one_group_on_every_road_and_line(split):
    got = ask(split, "network/who", base="base", run="cheap", what="roads", by="income", value="1")[1]["links"]
    assert got["cheap"]["AM"]["id"] == ["1", "2", "3", "4", "9"]
    assert got["base"]["AM"]["part"] == [450, 20, 150, 0, 14] and got["cheap"]["AM"]["all"] == [
        1800,
        400,
        1000,
        100,
        140,
    ]
    assert got["cheap"]["PM"]["sampled"] == [30, 80, 40, 5, 7]
    got = ask(split, "network/who", base="base", what="transit", by="income", value="1")[1]
    pieces, lines = got["pieces"]["base"]["AM"], got["lines"]["base"]["AM"]
    assert dict(zip(pieces["id"], pieces["part"], strict=True)) == {"11-12-bus": 22, "12-13-bus": 15, "12-13-rail": 10}
    assert dict(zip(lines["id"], lines["all"], strict=True)) == {"b1": 40, "b2": 8, "r": 100}
    assert ask(split, "network/who", base="base", what="ships", by="income", value="1")[0] == 409


@pytest.mark.parametrize(
    ("what", "of", "low", "sampled"),
    [("link", "1", 450, 45), ("piece", "11-12-bus", 22, 22), ("line", "b1", 24, 24)],
)
def test_who_uses_one_road_and_one_line(split, what, of, low, sampled):
    who = ask(split, "network/at", base="base", what=what, of=of)[1]["who"]
    assert who["amount"]["base"]["income"]["1"]["AM"] == pytest.approx(low)
    assert who["sampled"]["base"]["income"]["1"]["AM"] == pytest.approx(sampled)
    assert who["seeds"] == {"base": 1}
    assert sum(who["amount"]["base"]["purpose"][v]["AM"] for v in ("work", "shopping")) == pytest.approx(
        sum(who["amount"]["base"]["income"][v]["AM"] for v in "12")
    )


# --------------------------------------------------------------------------- where they live
def test_the_homes_of_those_who_use_a_road(split, monkeypatch):
    assert ask(split, "network", base="base")[1]["homes"] == {
        "base": {"roads": False, "transit": False}
    }  # made up here
    network_runs.followed(monkeypatch)
    assert ask(split, "network", base="base")[1]["homes"] == {"base": {"roads": True, "transit": True}}
    asked = {"run": "base", "what": "link", "of": "1"}
    got = ask(split, "network/homes", **asked, time="AM")[1]
    assert (got["by"], got["ids"], got["zones"], got["nowhere"]) == (
        "",
        [1, 2, 3],
        4,
        0,
    )  # so few zones are shown as they are
    assert [(g["by"], g["value"], g["amount"]) for g in got["groups"]] == [
        ("", "", [200, 100, 150]),
        ("income", "1", [200, 0, 150]),
        ("income", "2", [0, 100, 0]),
    ]
    got = ask(split, "network/homes", **asked, time="all", by="county")[1]
    assert (got["by"], got["ids"], got["names"]) == ("county", [1, 2], ["North", "South"])
    assert got["of"] == {"zones": [1, 2, 3, 4], "area": [0, 0, 1, 1]}
    assert got["groups"][0] == {"by": "", "value": "", "amount": [360, 150], "sampled": [36, 15]}
    assert ask(split, "network/homes", **asked, time="XX")[0] == 409


def test_a_run_that_cannot_follow_its_trips_says_why(split):
    status, got = ask(split, "network/homes", run="base", what="link", of="1", time="AM")
    assert status == 409 and "no step says which trips use its roads" in got["error"]


def test_a_road_just_below_a_threshold_does_not_reach_it():
    assert _rounded(np.array([[0.8996, 0.9, 1.1363, np.nan]]), "full") == [[89.9, 90, 113.6, None]]


def test_roads_have_the_names_of_their_file():
    rows = pl.DataFrame({"link_id": list(network_runs.NAMES), "name": list(network_runs.NAMES.values())})
    assert _named(rows, [3, 8, 2, 1]) == {"names": ["Main Street east", "Main Street west"], "name": [0, -1, 1, 0]}
    assert _named(None, [1]) == _named(rows.drop("name"), [1]) == {"names": [], "name": []}
