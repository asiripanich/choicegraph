"""examples/brisbane: its models read as they should, who counts as having travelled together, people and jobs that add up to what
the census knows, and a build that says so when a publisher has replaced a file. The data are downloads, so the build itself is not
run here (docs/brisbane-reproduce.md)."""

import importlib
import io
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numba
import numpy as np
import polars as pl
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core.estimation import estimation
from choicegraph.core.settings import studies
from choicegraph.core.settings.drawn import Changes
from choicegraph.core.settings.project_decl import ProjectDecl

CITY = Path(__file__).resolve().parents[1] / "examples" / "brisbane"
ESTIMATIONS, TOGETHER = (
    sorted(p.name for p in (CITY / name / "estimations").iterdir()) for name in ("project", "tasha")
)


@pytest.fixture
def scripts(monkeypatch):
    """The example's scripts can be imported. Another example has a network.py too, so each name is set aside and put back."""
    names = [p.stem for p in CITY.glob("*.py")]
    others = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    monkeypatch.syspath_prepend(str(CITY))
    yield
    for name in names:
        sys.modules.pop(name, None)
    sys.modules.update(others)


def _copy(folder: Path, *leave: str) -> Path:
    """The example without its data. The build makes four tables of shares that the specs name: here they are one row each."""
    for name in ("project", "survey", "calibrated", "tasha"):
        shutil.copytree(CITY / name, folder / name, ignore=shutil.ignore_patterns("inputs", "runs", *leave))
    for name in ("project", "calibrated"):
        (folder / name / "inputs").mkdir()
    waits = ",".join(str(k) for k in range(40))
    for name, head, row in (
        ("stop_purposes", "primary_purpose,outbound,early,child,escort,shopping", "work,true,true,false,0.5,0.5"),
        ("stop_hours", f"tour_kind,outbound,window,{waits}", "work,true,0,1" + ",0" * 39),
        ("siblings", "elder,school_segment,share", "1,0,0.5"),
        ("bell", "way,school_segment,half_hour,minutes,half_hours,share", "there,1,16,30,1,0.9"),
    ):
        (folder / "project/inputs" / f"{name}.csv").write_text(f"{head}\n{row}\n", encoding="utf-8")
    return folder / "project"


@pytest.fixture(scope="module")
def unfitted(tmp_path_factory):
    """The example at its starting values: without the fitted ones, which take longer to check."""
    project = _copy(tmp_path_factory.mktemp("brisbane"), "coefficients")
    for name in ("project", "calibrated"):
        settings = project.parent / name / "project.yaml"
        settings.write_text(settings.read_text(encoding="utf-8").split("\ncoefficients:")[0] + "\n", encoding="utf-8")
    return project


@pytest.mark.parametrize("name", ESTIMATIONS)
def test_an_estimation_has_no_problems(name, unfitted, capsys):
    assert main(["check", str(unfitted), "--estimation", name]) == 0
    assert f"{name}: no problems" in capsys.readouterr().out


def test_the_home_that_plans_together_has_no_problems(unfitted, capsys):
    """tasha/: its own models, and the steps in Python that call them."""
    assert main(["check", str(unfitted.parent / "tasha")]) == 0
    assert "tasha: no problems" in capsys.readouterr().out


@pytest.mark.parametrize("name", TOGETHER)
def test_an_estimation_of_the_home_that_plans_together_has_no_problems(name, unfitted, capsys):
    assert main(["check", str(unfitted.parent / "tasha"), "--estimation", name]) == 0
    assert f"{name}: no problems" in capsys.readouterr().out


@pytest.mark.slow
def test_the_small_one_of_the_browser_tab_has_no_problems(tmp_path, monkeypatch, capsys):
    """scripts/ui_tab/build.py makes it of calibrated/, so a change of the models here is one there."""
    monkeypatch.syspath_prepend(str(CITY.parents[1] / "scripts" / "ui_tab"))
    import build as page

    monkeypatch.setattr(page.subprocess, "run", lambda words, **_: main(words[3:]))
    small = _copy(tmp_path / "whole") / "inputs"
    (small / "README.md").write_text("whose data these are", encoding="utf-8")
    with tarfile.open(tmp_path / "data.tar.gz", "w:gz") as tar:
        tar.add(small / "README.md", "README.md")
        for name in ("siblings", "bell", "stop_purposes", "stop_hours"):
            tar.add(small / f"{name}.csv", f"inputs/{name}.csv")
        tar.add(small / "bell.csv", "survey/trips.csv")
    made = tmp_path / "brisbane"
    page.make_brisbane(made, tmp_path / "data.tar.gz")
    assert (made / "inputs/README.md").is_file() and (made / "survey/inputs/trips.csv").is_file()
    assert main(["check", str(made)]) == 0
    assert "brisbane: no problems" in capsys.readouterr().out
    for name, says in page.ESTIMATIONS.items():
        its = estimation.read(ProjectDecl.load(made).chain, name)
        assert its.description == says and its.survey == made / "survey"


def test_what_is_available_never_asks_where_someone_works_or_studies():
    """The survey knows a workplace or school only of those who went there that day. A model that asks for it learns that
    everyone who studies goes to class."""
    specs = {p: yaml.safe_load(p.read_text(encoding="utf-8")) for p in CITY.glob("*/packages/*/models/*.yaml")}
    asked = {p.name: str(spec["availability"]) for p, spec in specs.items() if "availability" in spec}
    assert len(asked) > 5 and not [name for name, said in asked.items() if "_zone_id >= 0" in said]


@pytest.fixture
def planner(monkeypatch):
    """day.py of tasha/ as plain Python, which is quicker for a few people than to compile it."""
    monkeypatch.setattr(numba.config, "DISABLE_JIT", True)
    monkeypatch.syspath_prepend(str(CITY / "tasha/packages/tasha"))
    monkeypatch.delitem(sys.modules, "day", raising=False)
    yield importlib.import_module("day")
    sys.modules.pop("day", None)


def test_an_activity_goes_where_the_day_has_room_or_is_left_out(planner):
    """Somebody works from 8 to 17, with half an hour to get there. An outing moves to the nearest gap, or loses up to half of its
    time; on the way home there is room until the day ends."""
    days = planner.Days(1)
    days.add([0], leave=[450], back=[1050], begin=[480], end=[1020], first=[7], last=[7])
    leave, back, lasts = (np.array(x, float) for x in ([600, 400, 600], [700, 500, 1700], [60, 60, 1080]))
    move, less = days.room([0, 1, 2, 3], [0, 0, 0], leave, back, lasts, 180.0)
    assert np.isnan(move[0]) and np.isnan(move[2])  # in the middle of work, and too long for any gap
    assert (move[1], less[1]) == (-65, 0)  # home a quarter of an hour before work
    left = days.stretch([0, 1], [0], [0], np.array([False]), np.array([90.0]), np.array([20.0]), np.array([10.0]), [9])
    assert left[0] == 90 and days.back[0, 0] == 1020 + 10 + 90 + 20 and days.last[0, 0] == 9


@pytest.mark.slow
def test_the_fitted_and_the_calibrated_values_belong_to_the_models_of_a_run(tmp_path, capsys):
    """Of project/ and of calibrated/, which extends it: check checks the rows of both."""
    assert main(["check", str(_copy(tmp_path).parent / "calibrated")]) == 0
    assert "no problems" in capsys.readouterr().out


@pytest.mark.parametrize("scenario", [None, "faster_transit"])
def test_the_study_draws_every_number_that_the_estimations_fitted(tmp_path, scenario):
    """Those in the covariance.csv of each are numbers of the calibrated models, also with the study's scenario."""
    decl = ProjectDecl.load(_copy(tmp_path).parent / "calibrated", scenario=scenario)
    study = studies.read(decl.chain, "how_sure")
    drawn = Changes.of(study, decl, None).fitted
    assert sorted(of.name for of, _ in drawn) == ESTIMATIONS
    assert all(len(mine) >= len(of.rows) for of, mine in drawn)


@pytest.mark.parametrize(
    ("policy", "constant", "value"),
    [("walk_to_school", "walk_to_school_km", 2), ("high_schools_later", "high_schools_later", 30)],
)
def test_a_policy_for_schools_sets_a_number_that_is_0_without_it(tmp_path, policy, constant, value):
    calibrated = _copy(tmp_path).parent / "calibrated"
    assert ProjectDecl.load(calibrated).constants.values[constant] == 0
    assert ProjectDecl.load(calibrated, scenario=policy).constants.values[constant] == value


def test_the_zones_of_a_suburb_become_one(scripts):
    """small.py, for the browser tab: nobody and no job is lost, a walk is mostly that of the near pairs, and a station keeps its place."""
    small = importlib.import_module("small")
    zone = pl.DataFrame({"zone_id": [1, 2, 3], "sa2": [30, 20, 30], "suburb": ["B", "A", "B"], "council": ["C"] * 3})
    counts = {name: [1.0, 2.0, 4.0] for name in small.COUNTED}
    joined = small.Joined(
        zone.with_columns(
            **{k: pl.Series(v) for k, v in counts.items()}, x=pl.Series([0.0, 9.0, 1.0]), y=pl.Series([0.0, 9.0, 1.0])
        )
    )
    assert joined.of.tolist() == [2, 1, 2]
    assert joined.zones().select("zone_id", "sa2", "suburb", "jobs").rows() == [(1, 20, "A", 2.0), (2, 30, "B", 5.0)]
    apart = np.array([[1.0, 5, 9], [5, 1, 5], [9, 5, 1]])
    mean, walk = joined.times("CAR_TIME__AM", apart), joined.times("WALK_DIST", apart)
    assert mean[0].tolist() == pytest.approx([1, 5]) and 4 < mean[1, 1] < 6
    assert walk[0].tolist() == pytest.approx([1, 5]) and 1 < walk[1, 1] < 2.5
    assert joined.times("STATION", np.array([[0, 3, 0], [2, 0, 2], [0, 3, 0]])).tolist() == [[0, 1], [2, 0]]
    seen = small.in_suburbs(pl.DataFrame({"origin": [3, 2, -1, None], "km": [1, 2, 3, 4]}), joined)
    assert seen["origin"].to_list() == [2, 1, -1, None]


def test_the_people_add_up_to_the_census_of_each_zone(scripts):
    import population

    at = {"zone_id": [1, 2], "x": [0.0, 5000.0], "y": [0.0, 0.0]}
    # who lives in the seven households that the survey asked, by age; the third has no first person, the seventh one parent
    ages = {1: [77], 2: [40, 38], 3: [37, 32, 7, 2], 4: [32], 5: [52, 47, 22, 17], 6: [72, 77], 7: [42, 12]}
    homes = pl.DataFrame(
        {
            "household_id": list(ages),
            "home_sa1": [11, 11, 21, 21, 11, 21, 11],
            "hhsize": [len(a) for a in ages.values()],
        }
    )
    homes = homes.with_columns(num_workers=pl.lit(1), bikes=pl.lit(0), weight=pl.lit(10.0))
    rows = [(h, n + (h == 3), age, 1 if n == 1 else 3) for h, who in ages.items() for n, age in enumerate(who, 1)]
    same = [pl.lit(1).alias(c) for c in ("sex", "licence", "ptype", "school_segment", "industry")]
    people = pl.DataFrame(rows, schema=["household_id", "PNUM", "age", "pemploy"], orient="row").with_columns(same)
    # a region that these households can make: so many of each in the first zone and in the second
    each = population.members(homes, people).sort("household_id").select(population.KNOWN).to_numpy()
    many = [[300, 100, 50, 60, 40, 80, 120], [20, 90, 150, 100, 60, 10, 5]]
    known = pl.DataFrame(many @ each, schema=population.KNOWN).select(
        pl.lit(pl.Series([1, 2])).alias("zone_id"), pl.all()
    )

    h, p = population.make(pl.DataFrame(at), pl.DataFrame(at | {"sa1": [11, 21]}), homes, people, known)
    made = population.members(h, p).group_by(zone_id="home_zone_id").agg(pl.col(population.KNOWN).sum()).sort("zone_id")
    off = made.select(population.KNOWN).to_numpy() - known.select(population.KNOWN).to_numpy()
    assert abs(off).max() <= 12  # of up to 700 people
    assert made["one_parent"].to_list() == pytest.approx([120, 5], abs=3)
    first = p.group_by("household_id").agg(pl.col("PNUM").min(), pl.col("PNUM").max().alias("last"), n=pl.len())
    assert first.filter((pl.col("PNUM") != 1) | (pl.col("last") != pl.col("n"))).is_empty()
    # the survey's rows in another order make the same people
    mixed = homes.sample(fraction=1, shuffle=True, seed=1)
    again = population.make(pl.DataFrame(at), pl.DataFrame(at | {"sa1": [11, 21]}), mixed, people, known)
    assert again[0].equals(h) and again[1].equals(p)


def test_each_zone_gets_the_census_dwellings_and_families_the_houses(scripts):
    import dwellings

    # the survey: half of those who live alone have a flat, one family of four in ten does
    asked = pl.DataFrame({"household_id": range(40), "hhsize": [1] * 20 + [4] * 20})
    asked = asked.with_columns(dwelling=pl.Series(["flat", "house"] * 10 + ["flat"] * 2 + ["house"] * 17 + ["unknown"]))
    lives = lambda homes: homes.select("household_id", age=pl.when(pl.col("hhsize") > 1).then(8).otherwise(40))
    answers = dwellings.odds(asked, lives(asked))
    assert answers.select(dwellings.KINDS).sum().row(0) == pytest.approx((27 + 27 / 39 * 2, 0, 12 + 12 / 39 * 2))
    # a zone of houses, one where 6 in 10 dwellings are flats, and one with too few to tell, which takes its suburb's share
    zone = pl.DataFrame({"zone_id": [1, 2, 3], "sa2": [7, 8, 8]})
    counted = pl.DataFrame({"zone_id": [1, 2, 3], "house": [100, 400, 2], "townhouse": [0, 0, 0], "flat": [0, 600, 0]})
    share = dwellings.shares(zone, counted)
    assert share[:, 2].tolist() == pytest.approx([0, 0.6, 600 / 1002])
    homes = pl.DataFrame(
        {"household_id": range(6000), "home_zone_id": [1, 2, 3] * 2000, "hhsize": [1] * 3000 + [4] * 3000}
    )
    got = dwellings.draw(homes, lives(homes), answers, share, np.random.default_rng(0))
    assert got.drop("dwelling").equals(homes)
    flats = got.group_by("home_zone_id").agg(n=(pl.col("dwelling") == "flat").mean()).sort("home_zone_id")["n"]
    assert flats.to_list() == pytest.approx([0, 0.6, 0.6], abs=0.03)
    alone, family = (got.filter(pl.col("hhsize") == n, pl.col("home_zone_id") == 2)["dwelling"] for n in (1, 4))
    assert (alone == "flat").mean() > (family == "flat").mean() + 0.2


def _counted(zone_id: int, ages: list[int], **more: int) -> dict[str, int]:
    """What the census counts of a zone, as census.counts gives it: 100 homes of two people if nothing else is said."""
    import census

    sizes = dict.fromkeys(census.HOMES, 0) | {"size_2": 100}
    rest = {"one_parent": 0, "workers": 100, "told": 200, "students": 10, "elsewhere": 0}
    return {"zone_id": zone_id} | dict(zip(census.PEOPLE, ages, strict=True)) | sizes | rest | more


def test_the_census_is_brought_to_the_people_of_today(scripts):
    """Four zones of a suburb: a plain one, one with a prison, one where nobody lived in 2021, and one without anybody."""
    import census

    plain = [0, 0, 0, 0, 50, 50, 50, 50, 0, 0]
    prison = [0, 0, 0, 0, 350, 350, 50, 50, 0, 0]
    counted = pl.DataFrame(
        [
            _counted(1, plain),
            _counted(2, prison, elsewhere=620),
            _counted(3, [0] * 10, size_2=0, workers=0, told=0, students=0),
            _counted(4, [0] * 10, size_2=0, workers=0, told=0, students=0),
        ]
    )
    zones = pl.DataFrame({"zone_id": [1, 2, 3, 4], "sa2": [10] * 4, "residents": [220, 880, 500, 0]})
    share = pl.DataFrame({"sa2": [10], "children": [0.0], "working_age": [1.0], "older": [0.0]})
    known = census.now(zones, counted, share, students=0.05)
    people = known.select(pl.sum_horizontal(census.PEOPLE)).to_series().to_list()
    assert people[0] == pytest.approx(220) and people[3] == 0
    assert (
        220 <= people[1] < 600
    )  # most of the 600 more than its homes have members are left out: at least those in the middle
    assert known["age_25"][1] < 0.6 * people[1]  # and they are of the ages that the zone has too many of
    assert people[2] > 0 and known["workers"][2] > 0  # like the rest of the suburb
    assert known["students"].sum() == pytest.approx(0.05 * sum(people))
    homes = known.select(pl.sum_horizontal(census.HOMES)).to_series()
    assert homes[0] == pytest.approx(110)


def test_the_cars_of_homes_are_those_of_the_census_where_the_homes_are_now(scripts):
    """Two suburbs of 100 homes in the census: nobody owns a car in one, and everyone two in the other, which has grown."""
    import census

    zones = pl.DataFrame({"zone_id": [1, 2, 3], "sa2": [10, 20, 20]})
    counted = pl.DataFrame({"zone_id": [1, 2, 3]} | {c: [0, 0, 0] for c in census.CARS})
    counted = counted.with_columns(cars_0=pl.Series([100, 0, 0]), cars_2=pl.Series([0, 100, 0]))
    homes = pl.DataFrame({"home_zone_id": [1] * 100 + [2] * 100 + [3] * 200})  # nobody lived in zone 3 yet
    made = census.cars(zones, counted, homes)
    assert dict(made.iter_rows()) == pytest.approx({0: 0.25, 1: 0, 2: 0.75, 3: 0, 4: 0})


def test_people_leave_the_car_at_one_station_near_home(scripts):
    """Home, a station 10 minutes from it, and one in the city, 30 minutes by car and 5 more on board from where they are going. The
    car waits at the first, also late in the evening, when no train stops there."""
    pytest.importorskip("aequilibrae")
    import numpy as np
    import skims

    home, near, city, work = range(4)
    drive, ride = np.zeros((4, 4)), {k: np.zeros((4, 4)) for k in ("ride", "wait", "walk", "boards")}
    drive[home, [near, city]] = drive[[near, city], home] = 10, 30
    ride["ride"][[near, city], work] = ride["ride"][work, [near, city]] = 35, 5
    ride["boards"][[near, city], work] = ride["boards"][work, [near, city]] = 1
    at = skims.best_station({"AM": drive, "PM": drive}, {"AM": ride, "PM": ride}, np.array([near, city]))
    assert (at[home, work], at[work, home]) == (near, -1)
    out, back = (skims.through(drive, ride, at, back=way) for way in (False, True))
    assert (out["DRIVE"][home, work], out["RIDE"][home, work]) == (10, 35)
    assert (back["DRIVE"][work, home], back["RIDE"][work, home]) == (10, 35)
    ride["boards"][work, near] = 0
    assert skims.through(drive, ride, at, back=True)["BOARDS"][work, home] == 0


def _road(rows: list[tuple[int, int, str, float]], **more: object) -> pl.DataFrame:
    """Links that go both ways: from, to, class and kilometres, at a kilometre a minute."""
    rows = rows + [(b, a, kind, km) for a, b, kind, km in rows]
    links = pl.DataFrame(rows, schema=["from_node", "to_node", "class", "km"], orient="row")
    about = {
        "name": None,
        "ramp": False,
        "one_way": False,
        "toll": 0.0,
        "capacity": 100.0,
        "alpha": 0.15,
        "queue": 0.0,
    } | more
    kind = {"name": pl.String}
    return links.with_columns(
        link_id=pl.int_range(1, len(rows) + 1), free_flow_time=pl.col("km"),
        **{f"{what}_{p}": pl.col("km") * (what == "empty") for what in ("empty", "wait") for p in ("EA", "AM", "MD", "PM", "EV")},
        **{k: pl.lit(v, dtype=kind.get(k)) for k, v in about.items()},
    )  # fmt: skip


def test_the_pieces_of_a_road_between_two_junctions_become_one(scripts):
    """Zones 1 and 2 with three pieces of road between them, and a side street at the second joint."""
    pytest.importorskip("aequilibrae")
    import loads
    import numpy as np

    links = _road(
        [(1, 11, "zone", 1), (11, 12, "primary", 2), (12, 13, "primary", 3), (13, 2, "zone", 1), (13, 3, "zone", 4)]
    )
    made, part_of = loads.joined(links, np.array([1, 2, 3]))
    ways = {(a, b): km for a, b, km in made.select("from_node", "to_node", "km").iter_rows()}
    assert ways == {(a, b): km for x, y, km in ((1, 13, 6), (13, 2, 1), (13, 3, 4)) for a, b in ((x, y), (y, x))}
    ids = dict(part_of.iter_rows())
    assert ids[1] == ids[2] == ids[3] != ids[6]  # there, and the way back is another road


def test_a_road_keeps_its_joint_where_the_capacity_changes(scripts):
    pytest.importorskip("aequilibrae")
    import loads
    import numpy as np

    links = _road([(1, 11, "primary", 1), (11, 2, "primary", 1)])
    narrow = links.with_columns(
        capacity=pl.when(pl.col("from_node") + pl.col("to_node") == 13).then(50.0).otherwise(100.0)
    )
    assert len(loads.joined(links, np.array([1, 2]))[0]) == 2
    assert len(loads.joined(narrow, np.array([1, 2]))[0]) == 4


def test_a_street_that_no_way_goes_over_is_left_out(scripts):
    pytest.importorskip("aequilibrae")
    import loads
    import numpy as np

    links = _road([(1, 11, "primary", 1), (11, 2, "primary", 1), (11, 12, "residential", 9), (12, 2, "residential", 9)])
    kept = loads.taken(links, np.array([1, 2]))
    assert set(kept["class"]) == {"primary"} and len(kept) == 4


def test_a_toll_is_paid_once_each_way(scripts):
    """A tunnel of two pieces, and a motorway with a toll point in the middle one of its three."""
    pytest.importorskip("aequilibrae")
    import geopandas as gpd
    import loads

    road, point, dollars = next(t for t in loads.TOLLS if t[1])
    at = gpd.GeoSeries(gpd.points_from_xy([point[0]], [point[1]]), crs=4326).to_crs(loads.METRES).iloc[0]
    nodes = pl.DataFrame({"node": range(11, 15), "x": [at.x + 1000 * (k - 1.5) for k in range(4)], "y": [at.y] * 4})
    links = _road([(11, 12, "motorway", 1), (12, 13, "motorway", 1), (13, 14, "motorway", 1)], name=road).drop("toll")
    paid = loads.tolls(links, nodes).group_by(pl.col("from_node") < pl.col("to_node")).agg(pl.col("toll").sum())
    points = [t[2] for t in loads.TOLLS if t[0] == road]
    assert paid["toll"].to_list() == pytest.approx([sum(points) * loads.MINUTES] * 2)
    tunnel, _, dollars = next(t for t in loads.TOLLS if not t[1])
    links = _road([(11, 12, "motorway", 1), (12, 13, "motorway", 3)], name=tunnel).drop("toll")
    made = loads.tolls(links, nodes)
    assert made["toll"].sum() == pytest.approx(2 * dollars * loads.MINUTES)
    assert made["toll"][0] == pytest.approx(dollars * loads.MINUTES / 4)


def _crossing(of: str = "primary", other: str = "primary") -> tuple[pl.DataFrame, pl.DataFrame, list]:
    """Two roads that cross at 10: from 1 in the west to 2 in the east, and from 3 in the north to 4 in the south. With a light there."""
    links = _road([(1, 10, of, 0.5), (10, 2, of, 0.5), (3, 10, other, 0.5), (10, 4, other, 0.5)], speed=60.0)
    nodes = pl.DataFrame({"node": [10, 1, 2, 3, 4], "x": [0.0, -500, 500, 0, 0], "y": [0.0, 0, 0, 500, -500]})
    return links.drop(r"^wait_.*$"), nodes, [[0.0, 0.0], [5000.0, 0.0]]


def test_a_road_waits_at_the_lights_it_comes_to(scripts):
    pytest.importorskip("geopandas")
    import lights
    import numpy as np

    links, nodes, points = _crossing()
    made = lights.add(links, nodes, np.array(points))
    comes = pl.col("to_node") == 10
    assert set(made.filter(comes)["phases"]) == {4} and set(made.filter(~comes)["phases"]) == {0}
    assert made.filter(comes)["wait_MD"].to_numpy() * 60 == pytest.approx(0.5 * 120 * 0.55**2)
    assert made.filter(comes)["wait_EV"].to_numpy() * 60 == pytest.approx(0.5 * 60 * 0.55**2)
    assert set(made.filter(~comes)["wait_MD"]) == {0}
    links, nodes, points = _crossing(other="tertiary")
    made = lights.add(links, nodes, np.array(points)).filter(comes)
    assert set(made["phases"]) == {3}
    assert (
        made.filter(pl.col("class") == "tertiary")["wait_MD"][0]
        > made.filter(pl.col("class") == "primary")["wait_MD"][0]
    )
    alone = lights.add(links.filter(pl.col("class") == "primary"), nodes, np.array(points))
    assert set(alone["phases"]) == {0}  # a light for people on foot


def test_a_right_turn_at_lights_waits_for_its_arrow(scripts):
    pytest.importorskip("geopandas")
    import lights
    import numpy as np

    links, nodes, points = _crossing()
    lit = lights.add(links, nodes, np.array(points))
    made = lights.turns(lit, lit, lit.select("link_id", part_of="link_id"), nodes, np.array(points))
    assert set(made.select("from_node", "via_node", "to_node").iter_rows()) == {
        (1, 10, 4), (4, 10, 2), (2, 10, 3), (3, 10, 1)
    }  # fmt: skip
    assert made["wait_AM"].to_numpy() * 60 == pytest.approx(60 * ((1 - lights.ARROW) ** 2 - 0.55**2))
    assert set(made["wait_EV"]) == {0}


def test_a_full_road_at_lights_has_the_queue_of_the_handbook(scripts):
    """A cycle of 120 seconds and 900 vehicles an hour: 14.85 seconds for the red, and 30 for the rounds that leave cars behind."""
    pytest.importorskip("geopandas")
    import lights

    assert lights.queue(120, 0.45, 900) == pytest.approx(14.85 + 30)


def test_trucks_start_and_end_where_the_homes_and_the_jobs_are(scripts):
    pytest.importorskip("aequilibrae")
    import numpy as np
    import traffic

    zones = pl.DataFrame({"jobs": [100.0, 0.0, 1000.0]})
    minutes = np.array([[2.0, 10, 20], [10, 2, 15], [20, 15, 2]])
    made = traffic.commercial(
        zones, np.array([50.0, 500, 0]), pl.Series(["retail", "mining", "health", "health"]), minutes
    )
    a_job = (0.888 + 1.110 + 2 * 0.437) / 4
    ends = np.array([100 * a_job + 50 * 0.251, 500 * 0.251, 1000 * a_job])
    assert made["VANS"].sum(0) == pytest.approx(ends, rel=1e-4)
    assert made["VANS"].sum(1) == pytest.approx(ends, rel=1e-4)


def test_people_from_around_the_region_come_in_at_its_edge(scripts):
    """Three zones in a row, 10 km apart, and a town 5 km before the first: its cars all start there, however far they go."""
    pytest.importorskip("aequilibrae")
    import numpy as np
    import traffic

    zones = pl.DataFrame({"x": [0.0, 10_000, 20_000], "y": [0.0] * 3, "residents": [1000, 1000, 1000]})
    km = np.abs(np.subtract.outer(np.arange(3), np.arange(3))) * 10.0
    town = pl.DataFrame({"x": [-5000.0], "y": [0.0], "people": [500]})
    trips = traffic.outside(zones, town, lambda far: 1e-5 / far, km, km)
    assert trips[0] == pytest.approx([0, 5 / (6.25 + 10), 5 / (6.25 + 20)])
    assert (trips == trips.T).all() and trips[1, 2] == 0


def test_the_jobs_add_up_to_the_census_and_the_council(scripts):
    import jobs

    kinds = {kind: [0, 0, 0, 0] for kind in jobs.JOBS}
    zones = pl.DataFrame(
        {"zone_id": [1, 2, 3, 4], "sa2": [301000001, 301000001, 301000002, 309000001], "suburb": ["A", "A", "B", "C"]}
        | kinds
        | {"offices": [30, 10, 40, 5]}
    )
    to_work = pl.DataFrame({"home": [301, 309, 309], "work": [301, 301, 309], "workers": [600.0, 200.0, 100.0]})
    council = pl.DataFrame({"suburb": ["A", "B"], "known": [75.0, 25.0]})
    made = jobs.make(zones, to_work, council)["jobs"].to_list()
    assert made == [450, 150, 200, 100]  # of the 800 in area 301, three in four are in suburb A


def test_a_target_says_how_many_records_stand_behind_it(scripts):
    import targets

    shares = pl.DataFrame(
        {
            "kind": ["work"] * 2 + ["other", "from work"],
            "mode": ["car", "bus", "car", "car"],
            "count": [30.0, 10.0, 20.0, 2.0],
        }
    )
    shares = shares.with_columns(share=pl.Series([0.75, 0.25, 1.0, 1.0]))
    made = targets.target(shares, per_record=2.0)
    assert made.columns == ["kind", "mode", "target", "n"]
    assert made["n"].to_list() == [20, 20, 10]  # of the group, not of the row; and no target for the tours from work
    rates = targets.target(pl.DataFrame({"ptype": [1, 2], "count": [200.0, 50.0], "mean": [0.5, 0.5]}), per_record=2.0)
    assert rates["n"].to_list() == [100, 25]
    assert rates["tolerance"].to_list() == pytest.approx([2 * (0.5 / 100) ** 0.5, 2 * (0.5 / 25) ** 0.5], abs=1e-4)


def test_no_household_is_both_calibrated_to_and_tested_on(scripts):
    import targets

    ids = pl.DataFrame({"household_id": range(30)})
    parts = [set(ids.filter(which)["household_id"]) for which in targets.PARTS.values()]
    assert len(parts[0]) == 20 and parts[0].isdisjoint(parts[1]) and len(parts[0] | parts[1]) == 30


def test_everyone_on_a_joint_tour_boards(scripts, tmp_path, monkeypatch):
    """Two trips by one bus each, one of them of three people, and one that parks at zone 2 and takes two trains from there: the tickets
    would count six boardings."""
    omx = pytest.importorskip("openmatrix")
    import check
    import numpy as np

    inputs, tables = tmp_path / "project/inputs", tmp_path / "run/outputs/activitysim"
    inputs.mkdir(parents=True)
    tables.mkdir(parents=True)
    pl.DataFrame({"zone_id": [1, 2, 3]}).write_parquet(inputs / "zones.parquet")
    pl.DataFrame({"household_id": [1]}).write_parquet(inputs / "households.parquet")
    with omx.open_file(str(inputs / "skims.omx"), "w") as f:
        f["CAR_DIST"], f["TRANSIT_BOARDS__MD"] = np.ones((3, 3)), np.array([[1, 1, 1], [1, 1, 2], [1, 1, 1]])
    person = {"person_id": 1, "household_id": 1, "age": 40, "pemploy": 1, "licence": True, "cdap_activity": "N"}
    person |= {"workplace_zone_id": 2, "work_from_home": False, "telecommute_frequency": "none"}
    tour = {"tour_mode": "WALK_TRANSIT", "tour_type": "shopping", "person_id": 1, "destination": 2, "station": None}
    tour |= {"start": 24, "end": 26, "number_of_participants": 1}
    trip = {
        "trip_mode": "WALK_TRANSIT",
        "depart": 24,
        "outbound": True,
        "origin": 1,
        "destination": 2,
        "purpose": "shopping",
    }
    rows = {
        "households": [{"household_id": 1, "home_zone_id": 1, "auto_ownership": 1}],
        "persons": [person],
        "tours": [
            tour | {"tour_id": 1, "tour_category": "non_mandatory"},
            tour | {"tour_id": 2, "tour_category": "joint", "number_of_participants": 3},
            tour | {"tour_id": 3, "tour_category": "non_mandatory", "tour_mode": "PARK_RIDE", "station": 2},
        ],
        "trips": [trip | {"trip_id": n, "tour_id": n} for n in (1, 2)]
        + [trip | {"trip_id": 3, "tour_id": 3, "trip_mode": "PARK_RIDE", "destination": 3}],
    }
    for name, table in rows.items():
        pl.DataFrame(table).write_parquet(tables / f"synthetic_{name}.parquet")
        for folder in ("survey/test", "survey/inputs", "base_year"):
            (tmp_path / folder).mkdir(parents=True, exist_ok=True)
            pl.DataFrame(table).with_columns(weight=1.0).write_parquet(tmp_path / folder / f"{name}.parquet")
    monkeypatch.setattr(check, "HERE", tmp_path)
    monkeypatch.setattr(
        check, "tickets", lambda book: pl.DataFrame({"group": ["8:30 to 15:00"], "kind": ["bus"], "seen": [6.0]})
    )
    none = pl.DataFrame(schema={"measure": pl.String, "group": pl.String, "seen": pl.Float64, "model": pl.Float64})
    for name in ("commutes", "cars"):
        monkeypatch.setattr(check, name, lambda project, run, work: none)
    found = check.compare(tmp_path / "run", tmp_path).filter(pl.col("measure") == "boardings a weekday")
    assert found.filter(pl.col("group") == "8:30 to 15:00").select("seen", "model").row(0) == (6, 6)


def test_who_takes_the_car_and_the_homes_with_more_out_than_they_own(scripts):
    """Three homes with one car: two people take it at the same time, or one after the other, or once more from work. Only the first two have
    a second driver, who goes along or takes the train."""
    pytest.importorskip("aequilibrae")
    import check

    homes = pl.DataFrame({"household_id": [1, 2, 3], "auto_ownership": 1, "home_zone_id": 1, "weight": [2.0, 1.0, 1.0]})
    people = pl.DataFrame({"person_id": [11, 12, 21, 22, 31], "household_id": [1, 1, 2, 2, 3]})
    people = people.with_columns(licence=True, cdap_activity=pl.lit("M"), workplace_zone_id=1)
    rows = [
        (11, "mandatory", "DRIVEALONE", 8, 17),
        (12, "non_mandatory", "SHARED2", 10, 12),
        (21, "mandatory", "DRIVEALONE", 8, 12),
        (22, "non_mandatory", "PARK_RIDE", 12, 15),
        (31, "mandatory", "DRIVEALONE", 8, 17),
        (31, "atwork", "DRIVEALONE", 12, 13),
    ]
    tours = pl.DataFrame(rows, schema=["person_id", "tour_category", "tour_mode", "start", "end"], orient="row")
    tours = tours.with_columns(tour_id="start", tour_type=pl.lit("work"), destination=1, number_of_participants=1)
    tables = {"households": homes, "persons": people, "tours": tours, "trips": pl.DataFrame({"tour_id": [8]})}
    side = check.Side(tables, lambda a, b: pl.Series([1.0] * len(a)))
    assert side.too_many_cars()["n"].to_list() == [0.5]
    assert dict(side.takes_the_car().iter_rows()) == {"work": 1.0}
    side.tours = side.tours.with_columns(
        kind=pl.Series(["work", "escort"] * 3),
        tour_mode=pl.col("tour_mode").replace("PARK_RIDE", "WALK_TRANSIT"),
    )
    assert dict(side.takes_the_car().iter_rows()) == {"work": 1.0, "escort": 2 / 3}  # by the homes' weights


def test_the_rides_to_school_in_whose_half_hour_someone_of_the_home_drives(scripts):
    """Two children are driven to school at eight. In the first home a parent drives in that half hour, and nobody does when the child comes
    home. The home of the other has no driver on the road."""
    pytest.importorskip("aequilibrae")
    import check

    homes = pl.DataFrame({"household_id": [1, 2], "auto_ownership": 1, "home_zone_id": 1, "weight": [2.0, 1.0]})
    people = pl.DataFrame({"person_id": [11, 12, 22], "household_id": [1, 1, 2], "age": [40, 8, 8]})
    people = people.with_columns(licence=pl.col("age") > 16, cdap_activity=pl.lit("M"), workplace_zone_id=1)
    people = people.with_columns(ride_there=pl.Series([None, "P1_WAY", "NOBODY"]))
    tours = pl.DataFrame({"tour_id": [1, 2, 3], "person_id": [11, 12, 22], "tour_type": ["work", "school", "school"]})
    tours = tours.with_columns(
        tour_mode=pl.Series(["SHARED2", "RIDE", "RIDE"]), destination=1, number_of_participants=1
    )
    tours = tours.with_columns(tour_category=pl.lit("mandatory"), start=16, end=29)
    rows = [(1, "escort", 16), (1, "work", 16), (2, "school", 16), (2, "home", 29), (3, "school", 16)]
    trips = pl.DataFrame(rows, schema=["tour_id", "purpose", "depart"], orient="row")
    tables = {
        "households": homes,
        "persons": people,
        "tours": tours,
        "trips": trips.with_columns(trip_mode=pl.lit("SHARED2")),
    }
    side = check.Side(tables, lambda a, b: pl.Series([1.0] * len(a)))
    assert side.driver_on_the_road()["n"].to_list() == [2 / 5]
    assert dict(side.drives_a_child("ride_there").iter_rows()) == {
        "a parent on the way": 2 / 3,
        "nobody of the home": 1 / 3,
    }


def _tours(*rows: tuple[int, str, str, str]) -> pl.DataFrame:
    """Tours of one household from home: person, purpose, mode, and what `same` says of its trips' times and places."""
    columns = ["person_id", "tour_type", "tour_mode", "same"]
    tours = pl.DataFrame(rows, schema=columns, orient="row")
    return tours.with_columns(
        HHID=pl.lit("a"), tour=pl.int_range(1, pl.len() + 1), sub=pl.lit(0), tour_category=pl.lit("non_mandatory"),
        drove=pl.col("person_id") == 2, run=pl.lit(False),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("first", "second", "joint"),
    [
        (("shopping", "SHARED2", "17:36 A"), ("shopping", "SHARED2", "17:36 A"), True),
        (("escort", "SHARED2", "17:36 A"), ("social", "SHARED2", "17:36 A"), True),  # one drives the other there
        (("shopping", "SHARED2", "17:36 A"), ("shopping", "SHARED2", "17:40 A"), False),
        (("shopping", "BIKE", "17:36 A"), ("shopping", "WALK", "17:36 A"), False),
        (("shopping", "DRIVEALONE", "17:36 A"), ("shopping", "DRIVEALONE", "17:36 A"), False),
        (("work", "SHARED2", "7:36 A"), ("work", "SHARED2", "7:36 A"), False),
    ],
)
def test_who_made_a_tour_together(scripts, first, second, joint):
    import survey

    tours, who = survey.together(_tours((1, *first), (2, *second)))
    assert len(tours) == (1 if joint else 2)
    assert who["person_id"].to_list() == ([1, 2] if joint else [])
    if joint:
        assert tours.select("tour_category", "party", "drove").row(0) == ("joint", 2, True)
        assert tours["tour_type"][0] != "escort"


def test_who_is_driven_has_a_mode_of_their_own(scripts):
    """Of a home of three, one has a licence. A tour together has a driver when one of them drove, whoever that was."""
    import survey

    people = pl.DataFrame(
        {"person_id": [1, 2, 3], "household_id": 1, "licence": [True, False, True], "age": [40, 40, 7]}
    )
    own = [(1, "SHARED2", True), (1, "SHARED3", False), (2, "SHARED2", True), (3, "SHARED2", True), (2, "WALK", False)]
    joint = [(2, "SHARED2", True), (2, "SHARED2", False)]
    tours = pl.DataFrame(own + joint, schema=["person_id", "tour_mode", "drove"], orient="row")
    tours = tours.with_columns(tour_category=pl.Series(["non_mandatory"] * len(own) + ["joint"] * len(joint)))
    modes = survey.who_rides(tours, people)["tour_mode"].to_list()
    assert modes == ["SHARED2", "RIDE", "RIDE", "RIDE", "WALK", "SHARED2", "RIDE"]


def _diary(*rows: tuple[int, int, int, int, int, str, str]) -> pl.DataFrame:
    """Trips as survey.day_trips gives them: person, when they left and arrived, from and to where, what for, and whether they drove."""
    columns = ["person_id", "leave", "arrive", "ORIG_zone", "DEST_zone", "purpose", "seat"]
    trips = pl.DataFrame(rows, schema=columns, orient="row").sort("person_id", "leave").with_row_index("trip")
    place = {1: "My home", 5: "Primary or secondary school", 9: "My workplace"}
    return trips.with_columns(
        HHID=pl.lit("a"), trip_mode=pl.lit("SHARED2"), drove=pl.col("seat") == "drove", rode=pl.col("seat") == "rode",
        stay=pl.col("leave").shift(-1).over("person_id") - pl.col("arrive"), vague=pl.lit(False), CUMDIST=pl.lit(1.0),
        from_home=pl.col("ORIG_zone") == 1, to_home=pl.col("DEST_zone") == 1, ORIG_sa1="ORIG_zone", DEST_sa1="DEST_zone",
        ORIGPLACE=pl.col("ORIG_zone").replace_strict(place), DESTPLACE=pl.col("DEST_zone").replace_strict(place),
        age=pl.col("person_id").replace_strict({1: 40, 2: 41, 3: 8}), ptype=pl.col("person_id").replace_strict({1: 1, 2: 4, 3: 7}),
    )  # fmt: skip


def test_who_drove_a_child_to_school_and_home(scripts):
    """The mother takes the child along on her way to work. The father goes only to bring the child home, and leaves a minute later."""
    import survey

    trips = _diary(
        (1, 220, 230, 1, 5, "escort", "drove"),
        (1, 231, 260, 5, 9, "work", "drove"),
        (1, 780, 810, 9, 1, "home", "drove"),
        (2, 640, 650, 1, 5, "escort", "drove"),
        (2, 661, 671, 5, 1, "home", "drove"),
        (3, 220, 230, 1, 5, "school", "rode"),
        (3, 660, 671, 5, 1, "home", "rode"),
    )
    people = pl.DataFrame(
        {"person_id": [1, 2, 3], "household_id": 1, "age": [40, 41, 8], "licence": [True, True, False]}
    )
    people = people.with_columns(went_out=True, began=pl.lit("home"))
    lifted = survey.school_lifts(trips)
    assert lifted.select("driver", "there").rows() == [(1, True), (2, False)]
    _, from_home, from_work = survey.build_tours(trips, people, lifted)
    tours, legs = survey.assemble(from_home, from_work)
    assert dict(tours.select("person_id", "tour_type").iter_rows()) == {1: "work", 2: "escort", 3: "school"}
    tours, who = survey.together(tours)
    assert who.is_empty()  # a school run is no tour together
    tours = survey.number(tours)
    _, parents, rides = survey.school_rides(lifted, tours, legs, people)
    assert parents.select("chauf1", "chauf2").row(0) == (1, 2)
    assert dict(rides.select("there", "ride").iter_rows()) == {True: "P1_WAY", False: "P2_ONLY"}
    runs = survey.with_a_run(rides).join(tours.select("tour_id", "person_id"), on="tour_id").sort("person_id")
    assert runs.select("out_run", "back_run", "only", "kids").rows() == [
        (True, False, False, 1),
        (False, True, True, 1),
        (True, True, False, 0),
    ]


def test_who_may_drive_the_children_to_school(scripts):
    """Of the adults with a licence, the two nearest to a parent's age, and nobody who goes to class that day. A child who also works is
    left out."""
    from survey import school_runs

    ages = {11: 70, 12: 41, 13: 38, 14: 44, 15: 12, 16: 8, 17: 17, 21: 35, 22: 6}
    people = pl.DataFrame({"person_id": list(ages), "age": list(ages.values())})
    people = people.with_columns(home=pl.col("person_id") // 10, licence=~pl.col("person_id").is_in([13, 15, 16, 22]))
    study = [(15, 1, 5), (16, 1, 5), (17, 2, 6), (21, 1, 8), (22, 1, 7)]
    tours = pl.DataFrame(study, schema=["person_id", "tour_count", "destination"], orient="row")
    tours = tours.with_columns(tour_category=pl.lit("mandatory"), tour_type=pl.lit("school"))
    kids, parents = school_runs.may_drive(people, tours)
    assert kids.rows() == [(16, 1, 1, False, None), (15, 1, 2, True, 16), (22, 2, 1, False, None)]
    assert parents.rows() == [(1, 12, 14)]


def test_where_the_parents_of_a_child_work(scripts):
    """Of the adults of the home, the two nearest to 31 years older than the child. The grandmother is too old and the brother too young.
    One of the two teaches. In the second home one parent has a workplace, and in the third nobody has."""
    import survey  # noqa: F401  puts the example's own steps on the path

    parents = importlib.import_module("parents")
    rows = [
        (11, 40, "education", 7), (12, 43, "health", 8), (13, 70, "retail", 9), (14, 18, "food", 9), (15, 10, "none", None),
        (21, 35, "retail", 5), (22, 36, "education", None), (23, 4, "none", None), (31, 30, "none", None), (32, 3, "none", None),
    ]  # fmt: skip
    people = pl.DataFrame(rows, schema=["person_id", "age", "industry", "known_workplace"], orient="row")
    people = people.with_columns(household=pl.col("person_id") // 10, home_zone_id=pl.col("person_id") // 10)
    step = SimpleNamespace(table=lambda name: people)
    found = parents.work_zones(step, people.filter(pl.col("age") <= 18))
    assert found.rows() == [
        (14, False, 1, 1, -1, -1), (15, True, 7, 8, 7, -1), (23, True, 5, 5, -1, -1), (32, False, 3, 3, -1, -1)
    ]  # fmt: skip


def test_children_who_go_with_one_parent_share_the_car(scripts):
    """The youngest and the third go with the mother, who drops them on her way to work and brings the second home on the way
    back. The second goes with the father, who drives only for it."""
    from survey import school_runs

    kids = pl.DataFrame({"household": 1, "run_rank": [1, 2, 3], "start": [16, 17, 16], "end": [29, 30, 31]})
    kids = kids.with_columns(there=pl.Series([1, 4, 1]), back=pl.Series([0, 1, 0]))
    cars = school_runs.kids_in_cars(kids, "there").row(0, named=True)
    assert [cars[c] for c in school_runs.CARS] == [1, 4, 1, 1, 2, 1]
    homes = pl.DataFrame({"household_id": [1], "chauf1": [12], "chauf2": [14]})
    of = {row.pop("person_id"): row for row in school_runs.hours(kids, homes).iter_rows(named=True)}
    none = {"drop_off": None, "pick_up": None, "run_out": None, "run_in": None, "way_kids": 0}
    assert of == {12: none | {"drop_off": 16, "pick_up": 30, "way_kids": 2}, 14: none | {"run_out": 17}}


def test_a_car_leaves_once_and_nobody_goes_home_before_school(scripts):
    """Two children who go together leave with the younger one. In the second home the second is taken at 17:00, and the third too, who was
    home at 15:00 that day: now both ways are at 17:00. In the third a parent takes one child at 9:00, and so can't bring the other home,
    on the way from work too, at 8:30."""
    from survey import school_runs

    names = ["household", "run_rank", "there", "back", "start", "end"]
    kids = [(1, 1, 1, 2, 16, 30), (1, 2, 1, 2, 17, 29), (2, 1, 1, 1, 14, 36), (2, 2, 4, 1, 34, 36), (2, 3, 4, 4, 16, 30),
            (3, 1, 1, 0, 18, 30), (3, 2, 0, 1, 16, 17)]  # fmt: skip
    found = school_runs.hours_in_cars(pl.DataFrame(kids, schema=names, orient="row"))
    assert found.select("start", "end").rows() == [(16, 30), (16, 30), (14, 36), (34, 36), (34, 34), (18, 30), (16, 18)]


def test_who_leaves_later_when_school_starts_later(scripts):
    """Two pupils leave home between 7:30 and 8:00. One is at school at 8:10 and goes straight home at 14:50. The other is there at 7:40,
    before the bell of any school, and stops on the way home."""
    import survey

    people = pl.DataFrame({"person_id": [1, 2, 3], "school_segment": [1, 1, 0]})
    tours = pl.DataFrame({"tour_id": [1, 2, 3], "person_id": [1, 2, 3]})
    tours = tours.with_columns(tour_category=pl.lit("mandatory"), tour_type=pl.lit("school"), around=pl.lit(False))
    trips = [(1, True, 1, 1, 15, 10, 30), (1, False, 1, 1, 29, 20, 20), (2, True, 1, 1, 15, 0, 10), (2, False, 1, 2, 29, 20, 5),
             (2, False, 2, 2, 30, 10, 9), (3, True, 1, 1, 15, 10, 30)]  # fmt: skip
    names = ["tour_id", "outbound", "trip_num", "trip_count", "depart", "minute", "minutes"]
    shares = survey.bell(people, tours, pl.DataFrame(trips, schema=names, orient="row"))
    of = {row[:4]: row[4:] for row in shares.iter_rows()}
    there = {by: found for (way, _, _, by), found in of.items() if way == "there"}
    # 7:55 is still in the same half hour, and 30 minutes are always one of them
    steps = {-60: -2, -45: -2, -30: -1, -15: -1, 30: 1, 45: 1, 60: 2}
    assert there == {minutes: (half_hours, 0.5) for minutes, half_hours in steps.items()}
    assert of["back", 1, 29, 15] == (1, 1.0) and of["back", 1, 29, 45] == (2, 1.0) and ("back", 1, 30, 60) not in of


def test_a_school_day_moves_by_the_kind_of_school_and_by_zone(scripts):
    """High schools start 30 minutes later, and the primary schools of zone 5 an hour earlier. Nobody else moves, and pupil 1, whose first
    tour would run into the second, keeps the times of both. By 45 minutes a pupil moves by one half hour or by two, as it is drawn."""
    from survey import school_runs

    of = {"person_id": [1, 2, 3, 4, 5], "school_segment": [2, 1, 1, 0, 2], "school_zone_id": [4, 5, 4, 5, 4]}
    people = pl.DataFrame(of)
    tours = pl.DataFrame(
        {"tour_id": [10, 11, 20, 30, 40, 50], "person": [1, 1, 2, 3, 4, 5], "start": [15, 28, 16, 16, 16, 15]}
    )
    tours = tours.with_columns(
        end=pl.Series([28, 32, 30, 30, 30, 29]), tour_type=pl.lit("school"), tour_category=pl.lit("mandatory")
    )
    zones, none = pl.DataFrame({"zone_id": [4, 5], "primary": [0, -60], "high": [0, 0]}), pl.lit(0)
    moves = (-60, -2, 1.0), (30, 1, 1.0), (45, 1, 0.5), (45, 2, 0.4)
    shares = pl.DataFrame([(w, k, h, *m) for w, h in (("there", 15), ("there", 16), ("back", 28), ("back", 29), ("back", 30)) for k in (1, 2) for m in moves],
                          schema=["way", "school_segment", "half_hour", "minutes", "half_hours", "share"], orient="row")  # fmt: skip

    def moved(later: pl.Expr, zones: pl.DataFrame, tmp: list, draw: float = 0.0) -> list[tuple]:
        tables = {"persons": people.with_columns(school_later=later), "tours": tours, "school_times": zones}
        step = SimpleNamespace(table=tables.__getitem__, options={"moves": ""}, file=lambda _: io.StringIO(shares.write_csv()),
                               draw=lambda _, keys: np.full((len(keys), 1), draw), world=SimpleNamespace(update=lambda _, rows: tmp.append(rows)))  # fmt: skip
        school_runs.school_times(step)
        return tmp[0].sort("tour_id").select("tour_id", "start", "end").rows() if tmp else []

    assert moved(none, zones.with_columns(primary=none), []) == []
    high = lambda minutes: pl.when(pl.col("school_segment") == 2).then(minutes).otherwise(0)
    assert moved(high(30), zones, []) == [(20, 14, 28), (50, 16, 30)]
    of_five = lambda draw: moved(high(45), zones, [], draw)[-1]
    assert [of_five(draw) for draw in (0.3, 0.6, 0.95)] == [(50, 17, 31), (50, 16, 30), (50, 15, 29)]
    with pytest.raises(ValueError, match="can move by .* not by .20."):
        moved(high(20), zones, [])


def test_two_children_get_out_at_one_school_together(scripts):
    """A parent on the way to work with one child for each of two stops at the same school, which becomes one stop."""
    from survey import school_runs

    trips = pl.DataFrame(
        {"trip_id": [1, 2, 3, 4], "tour": 7, "outbound": [True, True, True, False], "trip_num": [1, 2, 3, 1]}
    )
    trips = trips.with_columns(
        purpose=pl.Series(["escort", "escort", "work", "home"]), origin=pl.Series([1, 5, 5, 9]), destination=pl.Series([5, 5, 9, 1]),
        school_escort=True, num_escortees=pl.Series([2, 1, 0, 0]), trip_count=pl.Series([3, 3, 3, 1]),
    )  # fmt: skip
    tables = {"trips": trips}

    def remove(name: str, ids: np.ndarray) -> None:
        tables[name] = tables[name].filter(~pl.col("trip_id").is_in(ids))

    def update(name: str, rows: pl.DataFrame) -> None:
        tables[name] = tables[name].update(rows, on="trip_id") if name in tables else rows

    step = SimpleNamespace(table=tables.__getitem__, world=SimpleNamespace(remove=remove, update=update))
    school_runs.one_stop_a_school(step)
    left = tables["trips"].select("trip_id", "purpose", "trip_num", "trip_count").rows()
    assert left == [(1, "escort", 1, 2), (3, "work", 2, 2), (4, "home", 1, 1)]
    assert tables["tours"].rows() == [(7, "1out_0in")]


def test_the_middle_of_a_suburb_is_no_address_in_any_spelling(scripts):
    """The file of 2020-21 writes a small c. Only where a trip ends counts, not where it changes to a bus."""
    import survey

    known = ["Suburb Centroid", "Suburb centroid", "Address", None, "Address"]
    stops = pl.DataFrame({"PERSID": 1, "STOPNO": [1, 2, 3, 4, 6], "TRIPID": [1, 2, 3, 4, 5], "DEST_GEOCODE": known})
    change = pl.DataFrame({"PERSID": 1, "STOPNO": [5], "TRIPID": [5], "DEST_GEOCODE": ["Suburb centroid"]})
    ends = survey.roughly_known(pl.concat([stops, change], how="vertical_relaxed"))
    assert dict(ends.iter_rows()) == {1: True, 2: True, 3: False, 4: False, 5: False}


def test_a_tour_ends_in_the_half_hour_that_its_last_trip_leaves(scripts):
    """As in a run. A pupil who leaves school at 14:45 and is home at 15:05 has a tour from 8:00 to 14:30."""
    import survey

    minutes = lambda hour, minute: (hour - 4) * 60 + minute  # the survey's day starts at four
    legs = pl.DataFrame(
        {"leave": [minutes(8, 20), minutes(14, 45)], "arrive": [minutes(8, 40), minutes(15, 5)], "n": [0, 1]}
    ).with_columns(outbound=pl.col("n") == 0, to_home=pl.col("n") == 1, trip="n", stay="n")
    legs = legs.with_columns(pl.lit(1).alias(c) for c in ("person_id", "tour", "DEST_zone", "ORIG_zone", "DEST_sa1"))
    legs = legs.with_columns(pl.lit(1).alias(c) for c in ("main_zone", "main_sa1", "CUMDIST"))
    legs = legs.with_columns(pl.lit("school").alias(c) for c in ("main_purpose", "purpose", "HHID", "DESTPLACE"))
    legs = legs.with_columns(pl.lit(False).alias(c) for c in ("main_vague", "vague", "loop", "drops", "picks"))
    legs = legs.with_columns(trip_mode=pl.lit("WALK"), drove=pl.lit(False), sub=pl.lit(0, pl.Int64))
    tours, trips = survey.assemble(legs, legs.head(0))
    assert tours.select("start", "end").rows() == [(16, 29)] and len(trips) == 2


def test_a_build_goes_on_with_a_newer_file_and_says_so(scripts, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow")
    import sources

    (tmp_path / "copies").mkdir()
    (tmp_path / "copies/timetable.zip").write_text("last month")
    pinned = sources.checksum(tmp_path / "copies/timetable.zip")
    (tmp_path / "today.zip").write_text("this month")
    listed = "what,file,address,licence,bytes,sha256\ntimetable,timetable.zip,{},,,{}\n"
    (tmp_path / "list.csv").write_text(listed.format(tmp_path / "today.zip", pinned))
    monkeypatch.setattr(sources, "LIST", tmp_path / "list.csv")
    files, others = sources.get(tmp_path / "data")
    assert files["timetable"][0].read_text() == "this month" and others == ["timetable.zip"]
    assert "timetable.zip" in sources.warning(others)
    kept, others = sources.get(tmp_path / "data", copies=str(tmp_path / "copies"))
    assert kept["timetable"][0].read_text() == "last month" and others == []

    (tmp_path / "list.csv").write_text(listed.format(tmp_path / "gone.zip", pinned))
    with pytest.raises(SystemExit, match=r"could not be fetched:\n  timetable.zip"):
        sources.get(tmp_path / "other")


def test_the_calibrations_read_the_times_that_the_loop_ends_on(scripts, tmp_path, monkeypatch):
    pytest.importorskip("geopandas")
    import build

    project = tmp_path / "calibrated"
    shutil.copytree(CITY / "calibrated", project, ignore=shutil.ignore_patterns("inputs", "runs"))
    pass_ = lambda *words: [(project / f"runs/roads/state/skims/iter_{k:02}").mkdir(parents=True) for k in (4, 5)]
    monkeypatch.setattr(build, "choicegraph", pass_)
    build.settle(project)
    skims = yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))["skims"]
    assert (project / "inputs" / skims[-1]).resolve() == (project / "runs/roads/state/skims/iter_05").resolve()
    assert [Path(s).name for s in skims[:-1]] == ["skims.omx", "other_traffic.omx"]
    for one in (project / "calibrations").iterdir():  # a model in a loop can't be calibrated
        assert yaml.safe_load((one / "calibration.yaml").read_text(encoding="utf-8"))["run"] == {"flow": "models"}


def test_a_build_fetches_a_cut_of_the_map_again_when_it_lacks_a_column(scripts, tmp_path, monkeypatch):
    """An earlier build did not keep the names of the streets, which say where the tolls are."""
    pytest.importorskip("pyarrow")
    import sources

    whole = pl.DataFrame({c: ["1"] for c in sources.COLUMNS["segment"]})
    old, new = tmp_path / "copies/roads.parquet", tmp_path / "new.parquet"
    old.parent.mkdir()
    whole.drop("names").write_parquet(old)
    whole.write_parquet(new)
    listed = f"what,file,address,licence,bytes,sha256\nroads,roads.parquet,{new},,,{sources.checksum(new)}\n"
    (tmp_path / "list.csv").write_text(listed)
    monkeypatch.setattr(sources, "LIST", tmp_path / "list.csv")
    files, others = sources.get(tmp_path / "data", copies=str(old.parent))
    assert "names" in pl.read_parquet_schema(files["roads"][0]) and others == []


@pytest.mark.parametrize(
    ("first", "last", "day"),
    [("20270101", "20270301", "20270203"), ("20270620", "20270820", "20270721"), ("20271205", "20280204", "20280202")],
)
def test_a_newer_timetable_is_read_for_a_day_of_school(scripts, tmp_path, first, last, day):
    pytest.importorskip("geopandas")
    import network

    with zipfile.ZipFile(tmp_path / "gtfs.zip", "w") as z:
        z.writestr("calendar.txt", f"service_id,start_date,end_date\nbus,{first},{last}\n")
    assert network.school_day(tmp_path / "gtfs.zip", "20270203") == day


def test_the_survey_keeps_days_of_work_and_school_only(scripts):
    import survey

    days = ["2023-04-18", "2023-04-22", "2023-04-25", "2021-10-29", "2021-10-29"]
    homes = pl.DataFrame({"day": days, "council": [4, 4, 4, 4, 8]}).with_row_index("household_id")
    homes = homes.with_columns(pl.col("day").str.to_date())
    homes = homes.with_columns(weekday=pl.col("day").dt.weekday())
    # not the Saturday, not ANZAC Day, and not Brisbane's show day, which is a day like any other on the Gold Coast
    assert survey.school_days(homes)["household_id"].to_list() == [0, 4]
