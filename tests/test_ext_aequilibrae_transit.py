"""The AequilibraE extension's transit assignment: riders split between lines by how often they run,
classes ride only their lines, and trips that no line joins are counted, on networks worked out by hand."""

import importlib.util
import sys

import numpy as np
import polars as pl
import pytest

from choicegraph.extensions.aequilibrae.transit import check, graph_edges, optimal_strategies, walks
from choicegraph.spec import SpecError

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


def assign(demand: dict, headway_b: float = 30.0):
    seg = segments(headway_b)
    near = walks(WALKS, ZONES, np.array([10, 20, 30]), speed=3, access=0.5, transfer=0.5)
    edges, dest = graph_edges(seg, "AM", near, ZONES, wait=0.5)
    types = edges.join(seg.select("segment_id", "type"), on="segment_id", how="left")["type"]
    usable = {
        name: (m, (edges["kind"].is_in(["access", "egress", "transfer"]) | types.is_in(lines)).to_numpy())
        for name, (m, lines) in demand.items()
    }
    done = optimal_strategies(edges, dest, ZONES, usable, cores=1)
    by_segment = {
        name: {
            (kind, int(s)): float(v)
            for kind, s, v in zip(edges["kind"], edges["segment_id"], riders, strict=True)
            if kind != "access" and kind != "egress" and kind != "transfer"
        }
        for name, riders in done.riders.items()
    }
    return by_segment, done.stranded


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


@pytest.mark.parametrize(
    "changes, error",
    [
        ({"cores": None}, r"needs \['cores'\]"),
        ({"speed": 3}, r"unknown keys \['speed'\]"),
        ({"periods": {"AM": 3}}, "periods: lists the periods"),
        ({"walk": {"speed": 3, "access": 0.5}}, "walk: is"),
        ({"walk": {"speed": 3, "access": 0.5, "transfer": 0}}, "walk: is"),
        ({"wait": 0}, "wait: is a number above 0"),
        ({"classes": {}}, "classes: is a mapping"),
        ({"classes": {"bus": {"lines": "local"}}}, "lines: lists line types"),
        ({"classes": {"bus": {"skims": {}}}}, r"unknown keys \['skims'\]"),
    ],
)
def test_bad_settings_are_refused(changes, error):
    good = {
        "matrices": "transit_trips",
        "periods": ["AM"],
        "classes": {"bus": {"modes": ["WALK_LOC"], "lines": ["local"]}},
        "walk": {"speed": 3, "access": 0.75, "transfer": 0.75},
        "cores": 1,
    }
    check("p.transit_assign", good)
    with pytest.raises(SpecError, match=error):
        check("p.transit_assign", {k: v for k, v in {**good, **changes}.items() if v is not None})
