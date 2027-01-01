"""The AequilibraE extension's transit assignment: riders split between lines by how often they run,
classes ride only their lines, and trips that no line joins are counted, on networks worked out by hand."""

import importlib.util
import shutil
import sys
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from choicegraph.errors import SpecError
from choicegraph.extensions.aequilibrae import transit
from choicegraph.extensions.aequilibrae.transit import (
    Graph,
    Riding,
    Skimmed,
    Walks,
    assign_class,
    check,
    check_skims,
    in_period,
    skim_transit,
    transit_graph,
    transit_skims,
    walks,
    with_perceived,
    with_road_times,
)

needs_aequilibrae = pytest.mark.skipif(
    sys.platform == "darwin" and importlib.util.find_spec("aequilibrae") is None,
    reason="AequilibraE has no macOS wheels",
)

# Zone 1 walks a quarter mile to stop 10, zone 2 to stop 20, zone 3 to stop 30. Lines A (every 10 minutes) and
# B (every 30) both run 10 -> 20 in 15 minutes; C runs 20 -> 30. Zone 4 is a mile from anything.
WALKS = pl.DataFrame(
    {
        "from_node": [1, 10, 2, 20, 3, 30, 4, 1],
        "to_node": [10, 1, 20, 2, 30, 3, 1, 4],
        "distance": [0.25, 0.25, 0.25, 0.25, 0.25, 0.25, 1.0, 1.0],
    }
)
ZONES = np.array([1, 2, 3, 4])


def segments(headway_b: float = 30.0) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "segment_id": [1, 2, 3],
            "line": ["A", "B", "C"],
            "type": ["local", "heavy_rail", "local"],
            "seq": [0, 0, 0],
            "from_node": [10, 10, 20],
            "to_node": [20, 20, 30],
            "board": [True, True, True],
            "alight": [True, True, True],
            "minutes": [15.0, 15.0, 5.0],
            "headway_AM": [10.0, headway_b, 20.0],
        }
    )


def trips(**cells) -> np.ndarray:
    m = np.zeros((4, 4))
    for key, n in cells.items():
        m[int(key[1]) - 1, int(key[2]) - 1] = n
    return m


def graph(headway_b: float = 30.0, paths: pl.DataFrame = WALKS) -> Graph:
    near = walks(paths, ZONES, np.array([10, 20, 30]), speed=3, access=0.5, transfer=0.5)
    return transit_graph(segments(headway_b), "AM", near, ZONES, wait=0.5)


def assign(demand: dict, **network):
    g = graph(**network)
    done = {name: assign_class(g, m, g.usable(lines), {}, cores=1) for name, (m, lines) in demand.items()}
    by_segment: dict = {}
    for name, (riders, _) in done.items():
        mine = by_segment.setdefault(name, {})
        for kind, s, v in zip(g.edges["kind"], g.edges["segment_id"], riders, strict=True):
            if kind not in ("access", "egress", "transfer"):
                key = ("board" if kind == "board again" else kind, int(s))  # from a zone or after changing
                mine[key] = mine.get(key, 0.0) + float(v)
    return by_segment, {name: lost for name, (_, lost) in done.items()}


def test_walks_reach_stops_within_the_distance_and_a_stop_reaches_itself():
    near = walks(WALKS, ZONES, np.array([10, 20, 30]), speed=3, access=0.5, transfer=0.5)
    assert sorted(zip(near.access[0].tolist(), near.access[1].tolist(), strict=True)) == [(1, 10), (2, 20), (3, 30)]
    assert near.access[2] == pytest.approx([5.0, 5.0, 5.0])  # a quarter mile at 3 miles an hour
    assert sorted(zip(near.egress[0].tolist(), near.egress[1].tolist(), strict=True)) == [(10, 1), (20, 2), (30, 3)]
    assert sorted(zip(near.transfer[0].tolist(), near.transfer[1].tolist(), strict=True)) == [
        (10, 10),
        (20, 20),
        (30, 30),
    ]  # the stops are more than half a mile apart


def test_of_two_paths_between_the_same_nodes_riders_walk_the_shorter():
    longer = WALKS.with_columns(pl.col("distance") + 0.1)  # beside each street, a path
    alone, both = (
        walks(paths, ZONES, np.array([10, 20, 30]), speed=3, access=0.5, transfer=0.5)
        for paths in (WALKS, pl.concat([longer, WALKS, longer]))
    )
    for one, other in ((alone.access, both.access), (alone.egress, both.egress), (alone.transfer, both.transfer)):
        assert [x.tolist() for x in one] == [x.tolist() for x in other]


def test_a_graphs_edges_are_the_walks_and_then_each_pieces_in_the_lines_order():
    """A runs 10 -> 20 -> 30, misses a piece and runs 10 -> 30, B runs 20 -> 10 and C does not run."""
    seg = pl.DataFrame(
        [
            (4, "B", "rail", 0, 20, 10, True, True, 7.0, 20.0),
            (3, "A", "bus", 3, 10, 30, True, False, 6.0, 10.0),
            (1, "A", "bus", 0, 10, 20, True, True, 4.0, 10.0),
            (2, "A", "bus", 1, 20, 30, False, True, 5.0, 10.0),
            (5, "C", "bus", 0, 10, 40, True, True, 9.0, 0.0),
        ],
        schema="segment_id line type seq from_node to_node board alight minutes headway_AM".split(),
        orient="row",
    )
    walk = [([1, 2], [10, 20], [5.0, 6.0]), ([20, 30], [2, 1], [5.0, 7.0]), ([20], [20], [0.0])]
    got = transit_graph(seg, "AM", Walks(*(tuple(map(np.array, w)) for w in walk)), np.array([1, 2]), wait=0.5)
    # stops 10, 20 and 30: riders from a zone wait at nodes 3 to 5, those who changed at 6 to 8, and get off at 9 to 11;
    # trips end at 12 and 13; the pieces start at 14 to 17, and those at a line's (or a gap's) end go on to 19 to 21
    inf = np.inf
    assert got.dest_node == 12
    assert got.edges.columns == ["tail", "head", "minutes", "freq", "kind", "segment_id", "type", "link_id"]
    assert got.edges.rows() == [
        (1, 3, 5.0, inf, "access", 0, None, 1),
        (2, 4, 6.0, inf, "access", 0, None, 2),
        (10, 13, 5.0, inf, "egress", 0, None, 3),
        (11, 12, 7.0, inf, "egress", 0, None, 4),
        (10, 7, 0.0, inf, "transfer", 0, None, 5),
        (3, 14, 0.0, 0.2, "board", 1, "bus", 6),
        (6, 14, 0.0, 0.2, "board again", 1, "bus", 7),
        (14, 15, 4.0, inf, "ride", 1, "bus", 8),
        (15, 10, 0.0, inf, "alight", 1, "bus", 9),
        (15, 19, 5.0, inf, "ride", 2, "bus", 10),
        (19, 11, 0.0, inf, "alight", 2, "bus", 11),
        (3, 16, 0.0, 0.2, "board", 3, "bus", 12),
        (6, 16, 0.0, 0.2, "board again", 3, "bus", 13),
        (16, 20, 6.0, inf, "ride", 3, "bus", 14),
        (4, 17, 0.0, 0.1, "board", 4, "rail", 15),
        (7, 17, 0.0, 0.1, "board again", 4, "rail", 16),
        (17, 21, 7.0, inf, "ride", 4, "rail", 17),
        (21, 9, 0.0, inf, "alight", 4, "rail", 18),
    ]


@needs_aequilibrae
@pytest.mark.slow
def test_riders_split_between_lines_by_how_often_they_run():
    riders, stranded = assign({"all": (trips(t12=100), ["local", "heavy_rail"])})
    assert riders["all"][("board", 1)] == pytest.approx(75)  # three times as often as B
    assert riders["all"][("board", 2)] == pytest.approx(25)
    assert riders["all"][("ride", 1)] == pytest.approx(75) and riders["all"][("alight", 2)] == pytest.approx(25)
    assert riders["all"][("board", 3)] == 0 and stranded == {"all": 0.0}
    riders, _ = assign({"all": (trips(t12=100), ["local", "heavy_rail"])}, headway_b=10.0)
    assert riders["all"][("board", 2)] == pytest.approx(50)  # as often: half each


@needs_aequilibrae
@pytest.mark.slow
def test_a_class_rides_only_its_lines_and_transfers_on_the_way():
    riders, _ = assign({"bus": (trips(t13=40), ["local"]), "rail": (trips(t12=10), ["heavy_rail"])})
    assert riders["bus"][("board", 1)] == pytest.approx(40) and riders["bus"][("board", 2)] == 0
    assert riders["bus"][("board", 3)] == pytest.approx(40)  # changes to C at stop 20
    assert riders["rail"][("board", 2)] == pytest.approx(10) and riders["rail"][("board", 1)] == 0


@needs_aequilibrae
@pytest.mark.slow
def test_trips_no_line_joins_are_counted_and_none_walks_the_whole_way():
    riders, stranded = assign({"all": (trips(t14=7, t41=3, t12=5), ["local", "heavy_rail"])})
    assert stranded == {"all": pytest.approx(10)}  # zone 4 has no stop in reach
    assert sum(v for (kind, _), v in riders["all"].items() if kind == "board") == pytest.approx(5)


def test_bad_settings_are_refused():
    rows = [
        ({"cores": None}, r"needs \['cores'\]"),
        ({"speed": 3}, r"unknown keys \['speed'\]"),
        ({"periods": {"AM": 3}}, "periods: lists the periods"),
        ({"walk": {"speed": 3, "access": 0.5}}, "walk: is"),
        ({"walk": {"speed": 3, "access": 0.5, "transfer": 0}}, "walk: is"),
        ({"wait": 0}, "wait: is a number above 0"),
        ({"classes": {}}, "classes: is a mapping"),
        ({"classes": {"bus": {"lines": "local"}}}, "lines: lists line types"),
        ({"classes": {"bus": {"stops": []}}}, r"unknown keys \['stops'\]"),
        ({"buses": "free"}, "buses: is `assigned`"),
    ]
    good = {
        "matrices": "transit_trips",
        "periods": ["AM"],
        "classes": {"bus": {"modes": ["WALK_LOC"], "lines": ["local"]}},
        "walk": {"speed": 3, "access": 0.75, "transfer": 0.75},
        "cores": 1,
    }
    left_out = {"wait": 0.5, "ride_share": 0, "key_within": 0, "scale": 1}
    assert check("p.transit_assign", good) == good | left_out
    assert check("p.transit_assign", good | {"wait": 0.3})["wait"] == 0.3
    for changes, error in rows:
        with pytest.raises(SpecError, match=error):
            check("p.transit_assign", {k: v for k, v in {**good, **changes}.items() if v is not None})
            pytest.fail(f"{changes} was taken")


MEASURES = ["total", "in_vehicle", "in_vehicle on heavy_rail", "first_wait", "transfer_wait", "wait"]
MEASURES += ["access", "egress", "transfer_walk", "boardings"]


def skims(classes: dict, paths: pl.DataFrame = WALKS, **more) -> dict:
    """classes: the lines of each, or more of its settings."""
    walk = {"speed": 3, "access": 0.5, "transfer": 0.5}
    near = walks(paths, ZONES, np.array([10, 20, 30]), **walk)
    given = {k: v if isinstance(v, dict) else {"lines": v} for k, v in classes.items()}
    given = {k: {**c, "skims": {m: f"{k} {m}" for m in MEASURES}} for k, c in given.items()}
    settings = check_skims("p.assign", {"classes": given, "walk": walk, **more})
    return dict(skim_transit(segments(), "AM", near, ZONES, settings, cores=2))


@needs_aequilibrae
@pytest.mark.slow
def test_skims_add_up_the_walks_waits_and_rides_a_rider_expects():
    got = skims({"all": ["local", "heavy_rail"], "bus": ["local"]})["all"]
    one_two = {m: got[m][0, 1] for m in MEASURES}
    # A every 10 and B every 30 minutes, waits of half: boarding the first to come is a 3.75-minute wait,
    # and B (a quarter of riders) is heavy rail
    assert one_two == pytest.approx(
        {
            "total": 28.75,
            "in_vehicle": 15,
            "in_vehicle on heavy_rail": 3.75,
            "first_wait": 3.75,
            "transfer_wait": 0,
            "wait": 3.75,
            "access": 5,
            "egress": 5,
            "transfer_walk": 0,
            "boardings": 1,
        }
    )
    one_three = {m: got[m][0, 2] for m in ("total", "in_vehicle", "first_wait", "transfer_wait", "boardings")}
    assert one_three == pytest.approx(  # then C, every 20 minutes, from stop 20
        {"total": 43.75, "in_vehicle": 20, "first_wait": 3.75, "transfer_wait": 10, "boardings": 2}
    )
    assert got["total"][0, 0] == 0 and got["total"][0, 3] == 0 and got["total"][3, 0] == 0  # within, and no stop


@needs_aequilibrae
@pytest.mark.slow
def test_riders_ride_a_line_between_getting_on_and_off():
    """A runs 10 -> 20 -> 30 and zones 1 and 2 both walk to stop 20, 4 to stop 10 and 3 to stop 30: no line joins 1 and 2."""
    links = {(1, 20): 0.25, (2, 20): 0.3, (3, 30): 0.2, (4, 10): 0.2}
    links |= {(b, a): miles for (a, b), miles in links.items()}
    paths = pl.DataFrame([(*k, v) for k, v in links.items()], ["from_node", "to_node", "distance"], orient="row")
    line = segments().filter(pl.col("segment_id") < 3)
    line = line.with_columns(line=pl.lit("A"), seq=pl.Series([0, 1]), from_node=pl.Series([10, 20]))
    line = line.with_columns(to_node=pl.Series([20, 30]), headway_AM=pl.lit(10.0))
    near = walks(paths, ZONES, np.array([10, 20, 30]), speed=3, access=0.75, transfer=0.1)
    g = transit_graph(line, "AM", near, ZONES, wait=0.5)
    got, _ = transit_skims(g, Riding(), ["total", "in_vehicle", "boardings"])
    assert got["total"][0, 1] == got["boardings"][0, 1] == got["total"][1, 0] == 0
    assert got["in_vehicle"][0, 2] == pytest.approx(15) and got["total"][0, 2] == pytest.approx(5 + 5 + 15 + 4)
    assert got["in_vehicle"][3, 2] == pytest.approx(30) and got["boardings"][3, 2] == pytest.approx(1)  # stays on
    riders, stranded = assign_class(g, trips(t12=100, t43=10), g.usable(None), {}, cores=1)
    boarded = dict(g.edges.with_columns(n=pl.Series(riders)).group_by("kind").agg(pl.col("n").sum()).iter_rows())
    assert stranded == 100 and boarded["board"] == boarded["alight"] == pytest.approx(10)


@needs_aequilibrae
@pytest.mark.slow
def test_the_zones_may_be_in_any_order():
    def found(order: list[int]) -> tuple[np.ndarray, list, float]:
        zones, at = ZONES[order], np.ix_(order, order)
        near = walks(WALKS, zones, np.array([10, 20, 30]), speed=3, access=0.5, transfer=0.5)
        g = transit_graph(segments(), "AM", near, zones, wait=0.5)
        riders, stranded = assign_class(g, trips(t12=5, t13=100, t41=3)[at], g.usable(None), {}, cores=1)
        rides = g.edges.with_columns(n=pl.Series(riders).round(6)).filter(pl.col("kind") == "ride")
        total = transit_skims(g, Riding(), ["total"])[0]["total"]
        back = np.argsort(order)
        return total[np.ix_(back, back)], rides["n"].to_list(), stranded

    by_number, others = found([0, 1, 2, 3]), found([2, 0, 3, 1])
    assert np.array_equal(by_number[0], others[0]) and by_number[0][0, 2] == pytest.approx(43.75)
    assert by_number[1:] == others[1:] and by_number[2] == 3


@needs_aequilibrae
@pytest.mark.slow
@pytest.mark.parametrize("one_way", [(2, 20), (10, 1)])
def test_a_walk_in_one_direction_only_loses_the_trips_that_need_the_other(one_way):
    """Riders from zone 1 to 2 walk 1 -> 10 and 20 -> 2: without the walks back they ride as before."""
    paths = WALKS.filter((pl.col("from_node") != one_way[0]) | (pl.col("to_node") != one_way[1]))
    assert skims({"all": ["local"]}, paths)["all"]["total"][0, 1] == pytest.approx(30)
    assert assign({"all": (trips(t12=100, t21=5), ["local"])}, paths=paths)[1] == {"all": 5}


@needs_aequilibrae
@pytest.mark.slow
def test_a_class_whose_lines_do_not_run_strands_its_trips():
    riders, stranded = assign({"all": (trips(t14=7, t12=2), ["ferry"])})
    assert stranded == {"all": 9} and not any(riders["all"].values())
    nowhere = tuple(np.array([], dtype=np.int64) for _ in range(3))
    g = transit_graph(segments(), "AM", Walks(nowhere, nowhere, nowhere), ZONES, wait=0.5)
    assert assign_class(g, trips(t12=2), g.usable(["ferry"]), {}, cores=1)[1] == 2  # no edge at all


@needs_aequilibrae
@pytest.mark.slow
def test_a_search_does_not_wait_for_aequilibraes_progress_thread_and_finds_the_same(monkeypatch):
    from aequilibrae.utils.cython import bridge

    started = []

    class Counted(threading.Thread):
        def start(self):
            started.append(self)
            super().start()

    counting = SimpleNamespace(Thread=Counted)
    monkeypatch.setattr(bridge, "threading", counting)
    at_once = skims({"bus": ["local"]})["bus"]
    assert not started and bridge.threading is counting  # AequilibraE has its own thread back
    monkeypatch.setattr(transit, "_at_once", nullcontext)
    waited = skims({"bus": ["local"]})["bus"]
    assert started  # AequilibraE still starts one, so the stand-in is still needed
    assert at_once.keys() == waited.keys() and all(np.array_equal(at_once[k], m) for k, m in waited.items())


@needs_aequilibrae
@pytest.mark.slow
def test_time_on_a_line_type_counts_where_enough_riders_take_it():
    got = skims({"all": ["local", "heavy_rail"]}, ride_share=0.5)["all"]  # a quarter of riders take B
    assert got["in_vehicle on heavy_rail"][0, 1] == 0 and got["in_vehicle"][0, 1] == pytest.approx(15)
    got = skims({"all": ["local", "heavy_rail"]}, ride_share=0.25)["all"]
    assert got["in_vehicle on heavy_rail"][0, 1] == pytest.approx(3.75)


@needs_aequilibrae
@pytest.mark.slow
def test_a_class_skims_only_its_lines():
    got = skims({"bus": ["local"]})["bus"]
    assert got["first_wait"][0, 1] == pytest.approx(5)  # A alone: half of 10 minutes
    assert got["in_vehicle on heavy_rail"][0, 1] == 0 and got["total"][0, 1] == pytest.approx(30)


@needs_aequilibrae
@pytest.mark.slow
def test_riders_pick_routes_by_perceived_minutes_and_skims_keep_the_real_ones():
    # a minute on a local bus feels like 3: B alone (15 wait + 15 ride) beats taking the first to come
    got = skims({"all": ["local", "heavy_rail"]}, perceived={"ride": {"local": 3}})["all"]
    assert got["first_wait"][0, 1] == pytest.approx(15) and got["in_vehicle on heavy_rail"][0, 1] == pytest.approx(15)
    assert got["total"][0, 1] == pytest.approx(40)  # real minutes: 5 walk + 15 wait + 15 ride + 5 walk
    # one way to zone 3: the factors and the transfer penalty change how it feels, not its minutes
    got = skims({"bus": ["local"]}, perceived={"walk": 2, "wait": 2, "transfer": 20})["bus"]
    assert got["total"][0, 2] == pytest.approx(45) and got["transfer_wait"][0, 2] == pytest.approx(10)


def test_perceived_minutes_weigh_walks_waits_rides_and_later_boardings():
    edges = pl.DataFrame(
        {
            "kind": ["access", "board", "board again", "ride", "ride", "transfer"],
            "type": [None, "local", "local", "local", "heavy_rail", None],
            "minutes": [5.0, 0.0, 0.0, 10.0, 10.0, 2.0],
            "freq": [0.0, 0.1, 0.1, 0.0, 0.0, 0.0],
        }
    )
    got = with_perceived(edges, {"walk": 2, "wait": 2, "transfer": 20, "ride": {"local": 1.5}})
    assert got["cost"].to_list() == [10.0, 0.0, 20.0, 15.0, 10.0, 4.0]
    assert got["pfreq"].to_list() == pytest.approx([0.0, 0.05, 0.05, 0.0, 0.0, 0.0])  # waits feel twice as long
    assert with_perceived(edges, {})["cost"].to_list() == edges["minutes"].to_list()


@needs_aequilibrae
@pytest.mark.slow
def test_a_class_takes_its_key_lines_alone_where_they_come_close():
    # a quarter of riders take B (heavy rail): under ride_share 0.5 the best strategy has no rail time; B
    # alone (a 15-minute wait for it) feels 11.25 minutes longer than taking the first to come
    def rail(within: float) -> dict:
        c = {"lines": ["local", "heavy_rail"], "key": ["heavy_rail"]}
        return skims({"rail": c}, ride_share=0.5, key_within=within)["rail"]

    close = rail(12.0)
    assert close["in_vehicle on heavy_rail"][0, 1] == pytest.approx(15) and close["first_wait"][0, 1] == pytest.approx(
        15
    )
    assert close["total"][0, 1] == pytest.approx(40)
    assert close["total"][0, 2] == pytest.approx(43.75)  # no rail to zone 3: the best strategy's skims
    far = rail(10.0)
    assert far["in_vehicle on heavy_rail"][0, 1] == 0 and far["total"][0, 1] == pytest.approx(28.75)
    how = Riding(["local", "heavy_rail"], key=["heavy_rail"], ride_share=0.5, key_within=12.0)
    use = transit_skims(graph(), how, [])[1]
    assert use[0, 1] and use.sum() == 1  # only 1 -> 2 (the lines run one way): the riders transit_assign puts on B


def test_buses_on_roads_take_the_roads_times_plus_their_delay():
    seg = segments().with_columns(pl.Series("road_link", [7, None, 9], pl.Int64), pl.Series("delay", [1.0, 0.0, 0.5]))
    timed = with_road_times(seg, np.array([9, 7]), np.array([4.0, 20.0]), "p")
    assert timed["minutes"].to_list() == [21.0, 15.0, 4.5]
    assert timed["segment_id"].to_list() == [1, 2, 3]
    with pytest.raises(Exception, match="road_link names links the road network does not have"):
        with_road_times(seg, np.array([9]), np.array([4.0]), "p")


def test_a_line_takes_the_minutes_of_the_period_where_the_project_has_them():
    seg = segments().with_columns(minutes_AM=pl.Series([18.0, 17.0, 6.0]))
    assert in_period(seg, "AM")["minutes"].to_list() == [18.0, 17.0, 6.0]
    assert in_period(seg, "MD")["minutes"].to_list() == [15.0, 15.0, 5.0]


def test_bad_transit_skim_settings_are_refused():
    rows = [
        ({"walk": None}, r"needs \['walk'\]"),
        ({"per_minute": 0}, "per_minute: is a number above 0"),
        ({"ride_share": 2}, "ride_share: is a number from 0 to 1"),
        ({"classes": {"bus": {"lines": ["local"]}}}, "class bus needs skims:"),
        ({"classes": {"bus": {"skims": {"fare": "F"}}}}, "has no measure 'fare'"),
        ({"classes": {"bus": {"skims": {"total": "T", "wait": ["W", "T"]}}}}, r"two measures write the skims \['T'\]"),
        ({"perceived": {"walk": 0}}, "perceived: walk: is a number above 0"),
        ({"key_within": -1}, "key_within: is minutes, 0 or more"),
        ({"skim_again": -1}, "transit: skim_again: is minutes, 0 or more"),
        ({"classes": {"bus": {"skims": {"total": "T"}, "key": "heavy_rail"}}}, "key: lists line types"),
        ({"perceived": {"stairs": 2}}, "perceived: is a mapping such as"),
        (
            {"classes": {"bus": {"skims": {"total": "T"}, "perceived": {"ride": {"local": -1}}}}},
            "perceived: ride: maps",
        ),
    ]
    good = {
        "classes": {"bus": {"lines": ["local"], "skims": {"total": "T", "in_vehicle on local, ferry": ["I", "J"]}}},
        "walk": {"speed": 3, "access": 0.75, "transfer": 0.75},
        "per_minute": 100,
    }
    assert check_skims("p.assign", good) == good | {"wait": 0.5, "ride_share": 0, "key_within": 0, "skim_again": 0}
    for changes, error in rows:
        with pytest.raises(SpecError, match=error):
            check_skims("p.assign", {k: v for k, v in {**good, **changes}.items() if v is not None})
            pytest.fail(f"{changes} was taken")


def test_a_period_keeps_its_skims_until_a_line_takes_other_minutes(tmp_path):
    near = walks(WALKS, ZONES, np.array([10, 20, 30]), speed=3, access=0.5, transfer=0.5)
    pieces = segments().with_columns(
        line=pl.Series(["A", "B", "A"]), headway_AM=pl.lit(10.0), headway_PM=pl.Series([10.0, 10.0, 0.0])
    )
    versions: list = []
    step = SimpleNamespace(world=SimpleNamespace(skim_catalog=SimpleNamespace(versions=lambda: versions)))

    def a_pass(a: float, b: float, a_too: float, wait=0.5, lines=pieces) -> list[bool]:
        """Skim when the pieces take these minutes; whether AM and PM keep the last pass's skims."""
        done = Skimmed(step, {"skim_again": 2, "wait": wait}, (lines, near))
        kept = [done.keeps(lines.with_columns(minutes=pl.Series([a, b, a_too])), period) for period in ("AM", "PM")]
        folder = tmp_path / str(len(versions))
        folder.mkdir()
        versions.append(SimpleNamespace(folder=folder, store=None, digest=folder.name))
        done.save()
        return kept

    assert a_pass(15, 15, 5) == [False, False]  # there are none to keep
    assert a_pass(16, 13, 6) == [True, True]  # each line changed by 2 minutes at most
    assert a_pass(16.5, 13, 4) == [
        False,
        True,
    ]  # A by 2.5, a piece of it slower and the other faster; no such piece in PM
    assert a_pass(17.5, 13, 4) == [
        True,
        False,
    ]  # AM's skims are those of the last pass now, and PM's still of the first
    assert a_pass(17.5, 13, 4, wait=0.4) == [False, False]
    assert a_pass(17.5, 13, 4, wait=0.4, lines=pieces.with_columns(headway_AM=pl.lit(9.0))) == [False, False]
    # a checkpoint takes the minutes along with the skims, and they are not those of other skims
    copy = shutil.copytree(tmp_path / "5", tmp_path / "checkpoint")
    for digest, kept in (("5", True), ("other", False)):
        versions.append(SimpleNamespace(folder=copy, store=None, digest=digest))
        assert a_pass(17.5, 13, 4, wait=0.4, lines=pieces.with_columns(headway_AM=pl.lit(9.0))) == [kept, kept]
    versions.append(SimpleNamespace(folder=tmp_path, store=None, digest="5"))  # skims of another step
    assert a_pass(17.5, 13, 4) == [False, False]
