"""Where a run differs from its base (core.compare_results.where_it_changed): the change of a decision zone by zone and by larger areas, counted
here again from the tables that the runs saved, and what says that a change is more than chance."""

import shutil
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

import dashboard_project
from choicegraph.core.compare_results import where_it_changed
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.compare_results.run_to_count import opened
from choicegraph.core.result_tables import by_zone, chance_margin
from choicegraph.core.saved import seeds
from choicegraph.errors import SpecError
from dashboard_city import edit_meta, seeds_of, study_of

HOME, WORK, TO = "households.home_zone", "persons.work_zone", "tours.destination"
COUNTY = {1: 0, 2: 0, 3: 1, 4: 1}  # a zone -> the place of its county, North and South
MODES = {"TRANSIT": ("BUS", "RAIL"), "DRIVE": ("DRIVE",), "BUS": ("BUS",)}


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """Two runs of the same people: base, and drive, where fewer walk or ride."""
    root = dashboard_project.make(tmp_path_factory.mktemp("where") / "project", weights=True)
    coefficients = next(root.rglob("how.csv"))
    dashboard_project.run(root)
    coefficients.write_text(coefficients.read_text().replace("drive,*,0.8,", "drive,*,2.2,"))
    dashboard_project.run(root, "drive")
    return root


@pytest.fixture
def copied(project, tmp_path):
    return shutil.copytree(project, tmp_path / "project")


def trips(root, run: str, keep: str = "true") -> pl.DataFrame:
    """The run's trips that choose how to go, each with its household and the zones that it can be told by."""
    entity = root / "runs" / run / "state" / "world" / "entity"
    out = pl.read_parquet(entity / "trips.parquet").filter(pl.col("number") < 3)
    out = out.join(pl.read_parquet(entity / "tours.parquet").drop("person"), left_on="tour", right_on="tour_id")
    out = out.join(pl.read_parquet(entity / "persons.parquet"), left_on="person", right_on="person_id")
    homes = pl.read_parquet(entity / "households.parquet").drop("weight")
    return out.join(homes, left_on="household", right_on="household_id").filter(pl.sql_expr(keep))


def added(df: pl.DataFrame, zone: str, modes: tuple[str, ...], numbers: dict) -> list[float]:
    """The weights of the trips by these modes, by the number of their zone."""
    out = [0.0] * len(set(numbers.values()))
    for at, how, weight in df.select(zone, "how", "weight").iter_rows():
        if at in numbers and how in modes:
            out[numbers[at]] += weight
    return out


# --------------------------------------------------------------------------- the numbers
@pytest.mark.parametrize("at", [HOME, WORK, TO])
@pytest.mark.parametrize(("key", "nest"), [("TRANSIT", True), ("DRIVE", False), ("BUS", False)])
def test_the_change_in_each_zone_is_what_polars_counts(project, at, key, nest):
    asks = {"panel": "how", "key": f'["{key}"]', "nest": nest, "at": at}
    filters = {"households": "income < 100000"}
    keep = "income < 100000"
    zones, counties = (
        Board(project).where("base", ["drive"], filters, run="drive", **asks, by=by) for by in ("", "county")
    )
    assert zones["ids"] == [1, 2, 3, 4] and zones["names"] is None and zones["zones"] == 4
    assert counties["names"] == ["North", "South"] and counties["of"] == {"zones": [1, 2, 3, 4], "area": [0, 0, 1, 1]}
    column = at.partition(".")[2]
    for answer, numbers in ((zones, {z: z - 1 for z in COUNTY}), (counties, COUNTY)):
        was, now = (added(trips(project, run, keep), column, MODES[key], numbers) for run in ("base", "drive"))
        assert (answer["was"], answer["now"]) == (pytest.approx(was), pytest.approx(now)) and was != now
        assert answer["change"] == pytest.approx(np.subtract(now, was))
        assert answer["total"]["was"] == pytest.approx(sum(was) + answer["nowhere"]["was"])
        assert (answer["nowhere"]["was"] > 0) == (at == WORK)  # those who have no work


def test_every_row_and_a_sum_of_values(project):
    all_, miles = (
        Board(project).where("base", ["drive"], run="drive", panel=p, key="all", by="") for p in ("how", "miles")
    )
    df = trips(project, "base")
    assert all_["key"] is None and all_["was"] == pytest.approx(
        added(df, "home_zone", ("BUS", "RAIL", "WALK", "DRIVE"), {z: z - 1 for z in COUNTY})
    )
    assert not any(all_["change"]) and not any(all_["clear"])  # how they go is not whether they go
    every = pl.read_parquet(project / "runs" / "base" / "state" / "world" / "entity" / "trips.parquet")
    assert miles["total"]["was"] == pytest.approx((every["miles"] * every["weight"]).sum())


def test_a_run_alone_has_its_own_numbers(project):
    alone = Board(project).where("base", [], panel="how", key='["DRIVE"]', by="county")
    beside = Board(project).where("base", ["drive"], run="drive", panel="how", key='["DRIVE"]', by="county")
    assert alone["was"] == beside["was"] and "change" not in alone and "change" not in alone["total"]
    assert (alone["base"], alone["run"], alone["ranged"]) == ("base", "", "")


def test_what_is_shown_when_nothing_is_asked(project, monkeypatch):
    """The decision and the option that moved most, by home; and by larger areas where there are many zones."""
    assert Board(project).where("base", ["drive"], run="drive")["by"] == ""
    board = Board(project)
    board.larger = "county"  # the shapes of the map are of these
    assert board.where("base", ["drive"], run="drive")["by"] == "county"
    assert board.where("base", ["drive"], run="drive", by="")["by"] == ""
    monkeypatch.setattr(by_zone, "FULL", 3)
    got = Board(project).where("base", ["drive"], run="drive")
    assert (got["panel"], got["at"], got["by"], got["why"]) == ("how", HOME, "county", "")
    assert [p["name"] for p in got["places"]] == [TO, WORK, HOME]
    assert (got["key"], got["nest"]) == (["DRIVE"], True)
    whys = got["panels"]
    assert whys["how"] == whys["cars"] == whys["miles"] == ""
    assert "Python" in whys["miles_each"] and "household" in whys["jobs"] and "added up" in whys["miles_by_how"]
    refused = Board(project).where("base", ["drive"], run="drive", panel="longest")
    assert refused["why"] == whys["longest"] and "ids" not in refused


# --------------------------------------------------------------------------- chance
def of(rows: dict[int, dict[int, float]]) -> pl.DataFrame:
    """What by_household gives, from household -> place -> number."""
    flat = [(h, place, float(n)) for h, its in rows.items() for place, n in its.items()]
    return pl.DataFrame(flat, schema={"household": pl.Int64, "place": pl.Int32, "n": pl.Float64}, orient="row")


def beside(was: dict[int, dict[int, float]], now: dict[int, dict[int, float]], n: int) -> where_it_changed.Change:
    """The change between two runs whose households are those of `was` and `now`."""
    homes = [
        np.bincount(chance_margin.lots_of(np.array(list(run))), minlength=chance_margin.LOTS) for run in (was, now)
    ]
    return where_it_changed.change([(of(was), of(now))], [homes], n)


@pytest.mark.parametrize(("changed", "clear"), [(1, False), (6, False), (7, True), (30, True)])
def test_a_change_is_clear_when_enough_households_changed_the_same_way(changed, clear):
    apart = {
        int(h) for h in np.unique(chance_margin.lots_of(np.arange(3000)), return_index=True)[1][:changed]
    }  # each in its own lot
    was, now = {h: {0: 1, 1: 2} for h in range(3000)}, {h: {0: 1 + (h in apart), 1: 2} for h in range(3000)}
    found = beside(was, now, 2)
    assert found.change.tolist() == [changed, 0, 0, changed] and found.ranged == "households"
    assert found.clear.tolist() == [clear, False, False, clear]


def test_households_that_change_both_ways_say_nothing():
    was = {h: {0: 1} for h in range(600)}
    found = beside(was, {h: {0: 2 if h % 2 else 0} for h in range(600)}, 1)
    assert found.change[0] == 0 and not found.clear[0] and found.high[0] > 25
    there = beside(
        was, {h: {1: 1} for h in range(600)}, 2
    )  # all go to the other place: none more, and none less, in all
    assert there.clear.tolist() == [True, True, False, False] and there.change.tolist() == [-600, 600, 0, 0]


def test_the_range_is_from_what_the_lots_of_households_changed(project):
    got = Board(project).where("base", ["drive"], run="drive", panel="how", key='["DRIVE"]', by="county")
    homes = pl.read_parquet(project / "runs" / "base" / "state" / "world" / "entity" / "households.parquet")
    share = (
        np.bincount(chance_margin.lots_of(homes["household_id"].to_numpy()), minlength=chance_margin.LOTS)
        / homes.height
    )
    moved = np.zeros((chance_margin.LOTS, 2))
    for run, sign in (("base", -1), ("drive", 1)):
        df = trips(project, run, "how = 'DRIVE'")
        county = df["home_zone"].replace_strict(COUNTY).to_numpy()
        np.add.at(moved, (chance_margin.lots_of(df["household"].to_numpy()), county), sign * df["weight"].to_numpy())
    low, high = seeds.from_lots(moved.sum(axis=0), moved - share[:, None] * moved.sum(axis=0))
    assert (got["low"], got["high"]) == (pytest.approx(low, abs=1e-3), pytest.approx(high, abs=1e-3))


def test_the_rounding_of_weights_is_no_change():
    was, now = {h: {0: 0.1} for h in range(50)}, {h: {0: 0.1 + 1e-12} for h in range(50)}
    assert not beside(was, now, 1).clear.any()


def test_three_seeds_say_it_themselves(copied):
    runs = copied / "runs"
    for name in ("base", "drive"):
        seeds_of(copied, f"{name}s", dict.fromkeys(range(3), runs / name))
    got = Board(copied).where("bases", ["drives"], run="drives", panel="how", key='["DRIVE"]', by="county")
    one = Board(copied).where("base", ["drive"], run="drive", panel="how", key='["DRIVE"]', by="county")
    assert (
        got["ranged"] == "seeds" and got["change"] == one["change"] == got["low"] == got["high"]
    )  # the seeds are copies


# --------------------------------------------------------------------------- what can't be shown, and what is asked wrongly
def test_what_has_no_map_says_why(copied):
    board = Board(copied)
    with pytest.raises(SpecError, match="nowhere"):
        board.where("base", ["nowhere"], run="nowhere")
    study_of(copied)
    with pytest.raises(SpecError, match="how_sure can't be shown on a map"):
        Board(copied).where("base", ["how_sure"], run="how_sure")
    for wrong, said in (
        ({"at": "trips.start"}, "does not say where"),
        ({"by": "jobs"}, "together"),
        ({"key": "DRIVE"}, "key is a list"),
    ):
        with pytest.raises(SpecError, match=said):
            board.where("base", ["drive"], run="drive", panel="how", **wrong)
    edit_meta(copied / "runs" / "drive", options={})
    shutil.rmtree(copied / "runs" / "drive" / "state")
    with pytest.raises(SpecError):
        Board(copied).where("base", ["drive"], run="drive")


def test_which_columns_put_the_zones_together():
    """A name, a code or a whole number, not a measure; not one that has a value of its own for most zones, or the same areas again."""
    columns = {
        "suburb": pl.Series(["B", "A", None, "B", "A", "A", "B", "A"]),
        "sector": pl.Series([2, 1, 0, 2, 1, 1, 2, 1]),  # as suburb, but for the zone that has none
        "again": pl.Series([20, 10, 0, 20, 10, 10, 20, 10]),
        "id": pl.Series(range(8)),
        "one": pl.Series([1] * 8),
        "area": pl.Series([1.0, 2.0] * 4),
        "homes": pl.Series([1, 2] * 4),
        "ring": pl.Series([1, 2] * 4),
        "flag": pl.Series([0, 1] * 4),
    }
    about = lambda **more: SimpleNamespace(**{"type": "", "unit": "", "codes": {}, "min": None, "max": None, **more})
    attrs = {name: about(**({"unit": "homes"} if name == "homes" else {})) for name in columns}
    decl = SimpleNamespace(entities={"zones": SimpleNamespace(attrs=attrs)})
    found = by_zone.areas(decl, "zones", columns.get)
    assert [(a.column, a.values) for a in found] == [("sector", [0, 1, 2]), ("suburb", ["A", "B"]), ("ring", [1, 2])]
    assert found[1].of == [1, 0, by_zone.NOWHERE, 1, 0, 0, 1, 0]


def test_the_places_of_a_table_are_its_own_links_and_those_above_it(project):
    index = opened(project / "runs" / "base")
    names = lambda table: [p.name for p in by_zone.places(index.decl, index.tree, index.zones, table)]
    assert (names("trips"), names("tours")) == ([TO, WORK, HOME], [TO, WORK, HOME])
    assert (names("persons"), names("vehicles"), names("households")) == ([WORK, HOME], [HOME], [HOME])
