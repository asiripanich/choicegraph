"""benchmarks/aequilibrae: the traffic a household model leaves out (other_traffic.py), and a run beside the counts
(compare_counts.py). On a made-up region of 18 zones with the 21 gateways, two zones a county."""

import importlib.util
import sys
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import polars as pl
import pytest

FOLDER = Path(__file__).resolve().parents[1] / "benchmarks" / "aequilibrae"
INSIDE, GATEWAYS = 18, 21
ZONES = INSIDE + GATEWAYS


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"bench_{name}", FOLDER / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(FOLDER))  # they read network.py beside them
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(FOLDER))
    return module


@pytest.fixture
def traffic(monkeypatch):
    module = _load("other_traffic")
    monkeypatch.setattr(module, "INSIDE", INSIDE)
    monkeypatch.setattr(module, "ZONES", ZONES)
    monkeypatch.setattr(module, "CROSSING", (INSIDE + 7, INSIDE + 8))
    return module


def test_other_traffic_keeps_every_gateway_and_zone_total(traffic):
    rng = np.random.default_rng(3)
    jobs = {name: rng.uniform(10, 900, INSIDE) for name in traffic.JOBS}
    land_use = pl.DataFrame({**jobs, "TOTHH": rng.uniform(100, 900, INSIDE), "COUNTY": np.arange(INSIDE) // 2 + 1})
    land_use = land_use.with_columns(TOTEMP=pl.sum_horizontal(traffic.JOBS))
    totals = np.full(GATEWAYS, 30_000.0)
    totals[[6, 7]] = 80_000, 90_000  # the two that cars cross between: 170,000, of which 124,926 come into the region
    minutes = rng.uniform(5, 90, (ZONES, ZONES))
    made = dict(traffic.tables(land_use, minutes, totals))
    assert len(made) == 7 * 5 and all((m >= 0).all() and np.isfinite(m).all() for m in made.values())
    day = {name: sum(made[f"{name}__{p}"] for p in traffic.PERIODS).astype(float) for name in traffic.TRUCK_PERIODS}
    cars = {name: sum(made[f"{name}__{p}"] for p in traffic.PERIODS).astype(float) for name in traffic.OUTSIDE}
    # each gateway sees its vehicles once, half of them in and half out, trucks and cars in MTC's shares
    whole = sum(day.values()) + sum(cars.values())
    assert np.allclose(whole[INSIDE:].sum(1), totals / 2) and np.allclose(whole[:, INSIDE:].sum(0), totals / 2)
    crossing = (170_000 - traffic.I80_WEST_OF_113) / 2
    assert whole[INSIDE + 6, INSIDE + 7] + whole[INSIDE + 7, INSIDE + 6] == pytest.approx(crossing)
    assert sum(cars.values()).sum() == pytest.approx(0.8 * (totals.sum() - crossing))
    # so do the counties: each has its share of the census commuters, whichever way they go
    county = np.eye(9)[land_use["COUNTY"].to_numpy() - 1]
    commuters = np.concatenate([traffic.LIVE_OUTSIDE, traffic.WORK_OUTSIDE])
    trips = traffic.outside_trips(land_use, minutes, totals)
    found = np.concatenate([trips[INSIDE:, :INSIDE].sum(0) @ county, trips[:INSIDE, INSIDE:].sum(1) @ county])
    assert np.allclose(found / found.sum(), commuters / commuters.sum(), rtol=1e-4)
    # inside the region each zone's trucks are what MTC's rates say, and go out as often as they come back
    for name, (starts, ends) in traffic.truck_ends(land_use).items():
        inside = day[name][:INSIDE, :INSIDE]
        assert np.allclose(inside, inside.T) and np.allclose(inside.sum(1), (starts + ends) / 2, rtol=1e-4)
    # more people come in than go out in the morning, since more live outside and work inside
    morning = made["OUTSIDE_DA__AM"]
    assert morning[INSIDE:, :INSIDE].sum() > morning[:INSIDE, INSIDE:].sum()


def test_a_run_beside_the_counts_adds_the_lanes_side_by_side(tmp_path, capsys):
    compare = _load("compare_counts")
    points = [
        ([1, 9], 100.0, 2.0, "101", None),
        ([2], 300.0, 1.0, "80", "Bay Bridge"),
        ([3], 100.0, 1.0, "80", "A - B"),
    ]
    rows = [
        {"link_ids": ids, "period": p, "count": n, "miles": miles, "route": route, "road": "freeway", "county": "Alameda", "screenline": line, "direction": "E"}
        for ids, n, miles, route, line in points
        for p in compare.PERIODS
    ]  # fmt: skip
    pl.DataFrame(rows).write_parquet(tmp_path / "counts.parquet")
    out = tmp_path / "run" / "outputs" / "aequilibrae"
    out.mkdir(parents=True)
    volumes = {1: 60.0, 9: 20.0, 2: 330.0, 3: 0.0, 4: 7.0}
    links = [{"link_id": i, "period": p, "volume": v} for i, v in volumes.items() for p in compare.PERIODS]
    pl.DataFrame(links).write_parquet(out / "links.parquet")
    compare.main(tmp_path / "counts.parquet", [tmp_path / "run"])
    said = capsys.readouterr().out
    # vehicle miles over 5 periods: 80 x 2 + 330 + 0 over 100 x 2 + 300 + 100
    assert "| **All** | 3 | 4 | 0.0 | 0.82 | 37% |" in said
    assert "| Bay Bridge, E only | 1 | 2 | 1.10 | 1.10 | 1.10 |" in said and "| A - B, E only | 1 | 0 | 0.00 |" in said
    with pytest.raises(SystemExit, match="5 counted links and periods are not there"):
        pl.DataFrame(links).filter(pl.col("link_id") != 9).write_parquet(out / "links.parquet")
        compare.main(tmp_path / "counts.parquet", [tmp_path / "run"])


def test_counts_leave_out_a_station_with_the_peaks_of_the_other_direction():
    pytest.importorskip("shapely"), pytest.importorskip("pyproj")
    counts = _load("counts")
    # an eastbound road with an evening peak and a westbound one with a morning peak; station 3 is labelled east, wrongly
    at = [(1, "E", 0.3), (2, "E", 0.32), (3, "E", 0.6), (4, "W", 0.61), (5, "W", 0.62), (6, "W", 0.6)]
    stations = pl.DataFrame(
        [{"station": n, "route": 80, "direction": d, "abs_pm": n / 5, "AM": 1e4 * s, "PM": 1e4 * (1 - s), "periods": 5} for n, d, s in at]
    )  # fmt: skip
    assert stations.filter(counts.other_way(stations))["station"].to_list() == [3]


def test_counts_go_to_the_link_with_the_stations_lanes():
    pytest.importorskip("shapely"), pytest.importorskip("pyproj")
    counts = _load("counts")
    x, y = counts.Transformer.from_crs(4326, 26910, always_xy=True).transform(-122.2, 37.8)
    # three links in a row, 300 m each, of 4, 3 and 3 lanes; the last has an HOV lane beside it
    links = {
        "link_id": [1, 2, 3],
        "lanes": [4, 3, 3],
        "hov_lanes": [0, 0, 1],
        "ft": 2,
        "route": 80,
        "direction": "E",
        "piece": 1,
    }
    ends = [[x + 300 * i, y, x + 300 * (i + 1), y] for i in range(3)]
    roads = pl.DataFrame(links).with_columns(
        start=pl.col("link_id") * 0.2, miles=0.2, ends=pl.Series(ends).list.to_array(4)
    )

    def link_of(lanes, metres, screenline=None):
        lon, lat = counts.Transformer.from_crs(26910, 4326, always_xy=True).transform(x + metres, y + 30)
        station = {
            "station": 9,
            "route": 80,
            "direction": "E",
            "lanes": lanes,
            "longitude": lon,
            "latitude": lat,
            "screenline": screenline,
        }
        return counts.match(pl.DataFrame([station]), roads).select("link_id", "dropped").row(0)

    assert link_of(3, 290) == (2, None)  # 10 m from the end of link 1, whose lanes differ: the next one
    assert link_of(4, 750) == (3, None)  # the station counts the HOV lane too
    assert link_of(5, 450) == (2, "lanes differ from the network's")
    assert link_of(2, 450)[1] and link_of(2, 450, "a bridge")[1] is None  # one that MTC picked may be a lane off


def test_a_runs_trips_and_riders_beside_the_observed_ones():
    compare = _load("compare_shares")
    modes = [m for theirs, _ in compare.MODES.values() for m in theirs]
    targets = dict.fromkeys(modes, 0.0) | {"Drive Alone": 60.0, "Walk": 40.0}
    sheet = [
        ("Work",),
        ("Trip Mode", "All Tour Modes"),
        ("Walk", 9),
        ("All Purposes", None),
        ("Trip Mode", "All Tour Modes"),
    ]
    assert compare.trip_targets([*sheet, *targets.items(), ("All Trip Modes", 100)]) == targets
    trips = pl.DataFrame({"trip_mode": ["DRIVEALONEFREE", "WALK", "BIKE"], "number_of_participants": [1, 2, 1]})
    said = compare.shares(targets, {"run": trips})
    assert (said["Drive alone"], said["Walk"], said["Bike"]) == ([0.6, 0.25], [0.4, 0.5], [0, 0.25])

    counted = compare.boardings_by_operator(
        [(None, "Total", 9), (None, "Operator", "Target"), (None, "BART", 100), (None, "SF Muni [LRT]", 50)]
        + [(None, "Total", 150), (None, "UnSurveyed", 5), (None, None), (None, "Type", "CR")]
    )
    operators = pl.DataFrame(
        {"mode_code": [120, 110, 12], "operator_in_consolidated_database": ["BART", "SF Muni [LRT]", None],
         "operator_group": ["BART", "SF Muni", "Smaller Operators"]}
    )  # fmt: skip
    lines = pl.DataFrame({"line": ["120_RED", "120_BLUE", "110_J"], "boardings": [60.0, 20.0, 75.0]})
    said = compare.riders(counted, operators, {"run": lines})
    assert said == {"BART": [100, 80], "SF Muni": [50, 75], compare.SMALL: [5, 0], "**All**": [155, 155]}

    head = [(None,) * 11, (None, "Line Haul Mode", "Boardings", "Linked Trips", "Percent", *["x"] * 6)]
    of = lambda code, boardings, walk, parked, dropped: (None, code, boardings, walk, 1, parked, 1, dropped, 1, None, 1)
    kinds = [
        row
        for code in ("LB", "EB", "FR", "LR", "HR", "CR")
        for row in (of(code, 1, 6, 1, 0), of(None, 2, 2, 0, 1), of(None, "Total", 8, 1, 1))
    ]
    surveyed, each = compare.surveyed_riders([*head, *kinds, of("Total", 1, 36, 6, 0)])
    assert (
        surveyed == dict.fromkeys(compare.WALK_TO, 8) | {"Light rail and ferry": 16, compare.DRIVE_TO: 12}
        and each == 1.25
    )
    trips = pl.DataFrame(
        {"trip_mode": ["WALK_HVY", "DRIVE_HVY", "DRIVE_LOC", "DRIVEALONEFREE"], "number_of_participants": [1, 2, 1, 1]}
    )
    said = compare.transit_trips(trips, 10.0)
    assert said == dict.fromkeys(compare.WALK_TO, 0) | {"BART": 10, compare.DRIVE_TO: 30}

    sheet = [("ACS 2009-2013",), (None, "Residence"), ("ACS 2011-2015 B08301",)]
    sheet += [(None, "Residence", *(f"{c:02d} A county" for c in range(1, 10)))]
    sheet += [
        (None, f"{h:02d}", *(10.0 if (h, w) in {(1, 1), (4, 1), (1, 2), (9, 8)} else 0.0 for w in range(1, 10)))
        for h in range(1, 10)
    ]
    observed = compare.workers_by_county(sheet)
    assert sum(observed.values()) == 40 and observed[4, 1] == 10
    said = compare.commutes(observed, {"run": {(1, 5): 3, (5, 5): 1}})
    assert said["Home and work in one county"] == [0.25, 0.25]
    assert said["East Bay and San Francisco"] == [0.25, 0.75]
    assert said["Between North Bay counties"] == [0.25, 0]
    drawn = compare.bars("Share", ["run"], said, "{:.0%}".format)
    assert ElementTree.fromstring(drawn) is not None and ">75%</text>" in drawn and "Model<" in drawn
    twice = compare.bars("Share", ["shipped", "calibrated"], {k: [*v, 0.99] for k, v in said.items()}, "{:.0%}".format)
    assert ElementTree.fromstring(twice) is not None
    assert twice.count(">99%</text>") == len(said) and "Model, shipped<" in twice and "Model, calibrated<" in twice


def test_the_targets_are_drawn_by_the_run_that_first_met_them(tmp_path):
    chart = _load("calibration_chart")
    runs = {"before": [True, False, False, True], "after": [True, True, False, False]}
    for name, inside in runs.items():
        folder = tmp_path / name / "outputs" / "activitysim" / "targets"
        folder.mkdir(parents=True)
        for kind in chart.KINDS:
            pl.DataFrame({"target": 0.25, "model": 0.5, "inside": inside}).write_csv(folder / f"{kind}.csv")
    met = chart.met(tmp_path / "before", tmp_path / "after")
    assert set(met) == set(chart.KINDS)
    assert set(map(tuple, met.values())) == {
        (1, 1, 2)
    }  # one by both, one more after the calibration, and two not after it
    drawing = ElementTree.fromstring(chart.squares(met))
    squares = [r for r in drawing.iter("{http://www.w3.org/2000/svg}rect") if r.get("rx") == "3"]
    assert len(squares) == 3 + 4 * len(chart.KINDS)  # the legend's, and one a target
    assert sum(r.get("fill") == "none" for r in squares) == 1 + 2 * len(chart.KINDS)
