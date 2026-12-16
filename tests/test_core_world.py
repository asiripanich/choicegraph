"""The world: declared entities, dated links, time as a column."""

from pathlib import Path

import polars as pl
import pytest

from choicegraph.core.decl import Declarations, load_package
from choicegraph.core.store import World, child_keys
from choicegraph.data import DataError
from choicegraph.spec import SpecError


# ===================================================================== world
def _pkg(tmp_path, entities: str, name="p") -> Path:
    root = tmp_path / name
    root.mkdir()
    (root / "package.yaml").write_text(f"package: {name}\n" + entities)
    return root


@pytest.fixture
def world(tmp_path):
    root = _pkg(
        tmp_path,
        """
entities:
  zones: {key: zone_id, attrs: [rent]}
  buildings: {key: bldg_id, attrs: [floorspace], derived: {zone_rent: "zone.rent", big: "floorspace > 100"}, links: {zone: {to: zones}}}
  firms: {key: firm_id, attrs: [employees], derived: {zone: "building.zone"}, links: {building: {to: buildings, dated: true}}}
""",
    )
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("zones", pl.DataFrame({"zone_id": [1, 2], "rent": [10.0, 20.0]}), 2025)
    w.add("buildings", pl.DataFrame({"bldg_id": [1, 2, 3], "floorspace": [50.0, 150.0, 300.0]}), 2025)
    w.link("buildings.zone", [1, 2, 3], [1, 1, 2], 2025)
    w.add("firms", pl.DataFrame({"firm_id": [1, 2], "employees": [5.0, 9.0]}), 2025)
    w.link("firms.building", [1, 2], [1, 3], 2025)
    return w


def test_snapshot_reads_links_and_derived_paths(world):
    f = world.snapshot(2025).table("firms").sort("firm_id")
    assert f["building"].to_list() == [1, 3]
    assert f["zone"].to_list() == [1, 2]  # two hops: building.zone
    b = world.snapshot(2025).table("buildings").sort("bldg_id")
    assert b["zone_rent"].to_list() == [10.0, 10.0, 20.0]
    assert b["big"].to_list() == [False, True, True]
    assert b["weight"].to_list() == [1.0, 1.0, 1.0]


def test_versions_are_dated_and_old_years_unchanged(world):
    world.link("firms.building", [1], [2], 2027)  # firm 1 moves in 2027
    world.update("zones", pl.DataFrame({"zone_id": [1], "rent": [12.0]}), 2028)
    world.remove("firms", [2], 2030)
    assert world.snapshot(2026).table("firms").sort("firm_id")["building"].to_list() == [1, 3]
    assert world.snapshot(2027).table("firms").sort("firm_id")["building"].to_list() == [2, 3]
    assert world.snapshot(2027).table("zones").sort("zone_id")["rent"].to_list() == [10.0, 20.0]
    assert world.snapshot(2028).table("buildings").sort("bldg_id")["zone_rent"].to_list() == [12.0, 12.0, 20.0]
    assert world.snapshot(2030).table("firms")["firm_id"].to_list() == [1]
    links = world.link_history("firms.building")
    assert links.filter(pl.col("source") == 2)["_to"].to_list() == [2030]  # removing a firm ends its links
    assert world.history("zones").height == 3  # one new version, not a copy per year


def test_save_and_load_world(world, tmp_path):
    world.link("firms.building", [1], [2], 2027)
    world.save(tmp_path / "w")
    again = World.load(tmp_path / "w", world.decl)
    for year in (2025, 2027):
        assert (
            again.snapshot(year)
            .table("firms")
            .sort("firm_id")
            .equals(world.snapshot(year).table("firms").sort("firm_id"))
        )
    assert again.new_keys("firms", 2).tolist() == [3, 4]


def test_unknown_columns_and_entities_are_refused(world):
    with pytest.raises(DataError):
        world.add("zones", pl.DataFrame({"zone_id": [3], "colour": ["red"]}), 2025)
    with pytest.raises(DataError):
        world.add("cars", pl.DataFrame({"car_id": [1]}), 2025)


def test_declarations_must_fit_together(tmp_path):
    a = _pkg(tmp_path, "entities:\n  zones: {key: zone_id}\n", "a")
    b = _pkg(tmp_path, "entities:\n  zones: {key: zone}\n", "b")
    decl = Declarations()
    decl.add(load_package(a))
    with pytest.raises(SpecError, match="key"):
        decl.add(load_package(b))
    c = _pkg(tmp_path, "entities:\n  firms: {key: firm_id, links: {building: {to: buildings}}}\n", "c")
    decl = Declarations()
    decl.add(load_package(c))
    assert any("buildings" in p for p in decl.check())

    d = _pkg(
        tmp_path,
        "entities:\n  zones: {key: zone_id}\n"
        "  firms: {key: firm_id, derived: {zone: 'firm_id % 2'}, links: {zone: {to: zones}}}\n",
        "d",
    )
    decl = Declarations()
    decl.add(load_package(d))
    assert any("link firms.zone: clashes" in p for p in decl.check())


# ===================================================================== keys of new rows
def test_keys_made_from_parents_depend_on_nothing_else():
    assert child_keys([7, 7, 9, 7]).tolist() == [7001, 7002, 9001, 7003]  # numbered as they come
    assert child_keys([9, 7], [2, 5], maker=3).tolist() == [9302, 7305]
    assert child_keys([], maker=1).tolist() == []
    # parent 7's rows keep their keys when parent 8 turns up between them
    assert child_keys([7, 8, 8, 7]).tolist()[::3] == child_keys([7, 7]).tolist()


@pytest.mark.parametrize(
    "parents, ordinals, maker, msg",
    [
        ([1], [0], 0, "numbered 1 to 99"),
        ([1], [100], 0, "numbered 1 to 99"),
        ([1] * 100, None, 0, "numbered 1 to 99"),
        ([1, 1], [2, 2], 0, "same parent and ordinal"),
        ([1, 2], [1], 0, "2 parents but 1 ordinals"),
        ([1], None, 10, "more than 10 steps"),
        ([2**62], None, 0, "leave no room"),
        ([-1], None, 0, "leave no room"),
    ],
)
def test_keys_made_from_parents_errors(parents, ordinals, maker, msg):
    with pytest.raises(DataError, match=msg):
        child_keys(parents, ordinals, maker)


def test_new_keys_counts_on_or_follows_parents(world):
    assert world.new_keys("firms", 2).tolist() == [3, 4]
    assert world.new_keys("firms", parents=[3, 3, 1], maker=2).tolist() == [3201, 3202, 1201]
    assert world.new_keys("firms", parents=[3], ordinals=[40]).tolist() == [3040]
    with pytest.raises(DataError, match="a count or parents"):
        world.new_keys("firms")
    with pytest.raises(DataError, match="asked for 2 keys and given 1 parents"):
        world.new_keys("firms", 2, parents=[3])


def test_rows_added_again_in_their_first_year_replace_the_earlier_ones(world):
    world.add("firms", pl.DataFrame({"firm_id": [1001, 1002], "employees": [1.0, 2.0]}), 2026)
    world.link("firms.building", [1001, 1002], [2, 2], 2026)
    world.add("firms", pl.DataFrame({"firm_id": [1002, 1003], "employees": [7.0, 8.0]}), 2026)  # the step ran again
    world.link("firms.building", [1003], [3], 2026)
    f = world.snapshot(2026).table("firms").sort("firm_id")
    assert f.select("firm_id", "employees", "building").rows() == [
        (1, 5.0, 1),
        (2, 9.0, 3),
        (1001, 1.0, 2),
        (1002, 7.0, None),  # the earlier row went with its link
        (1003, 8.0, 3),
    ]
    assert world.snapshot(2025).table("firms").height == 2
    with pytest.raises(DataError, match="firms: 1 keys already exist"):  # a row from an earlier year stays
        world.add("firms", pl.DataFrame({"firm_id": [1002], "employees": [0.0]}), 2027)


def _recomputed(world, year, name):
    """The entity's table with every derived column worked out afresh."""
    kept, world._derived = world._derived, {}
    world._snapshots.clear()
    out = world.snapshot(year).table(name)
    world._derived = kept
    world._snapshots.clear()
    return out


def test_kept_derived_columns_are_worked_out_again_when_what_they_read_changes(world):
    before = world.checkpoint()
    rent = lambda r: pl.DataFrame({"zone_id": [1], "rent": [r]})
    writes = [
        lambda: world.update("zones", rent(12.0), 2025),  # through a link
        lambda: world.link("buildings.zone", [1], [2], 2025),
        lambda: world.update("buildings", pl.DataFrame({"bldg_id": [1], "floorspace": [500.0]}), 2025),
        lambda: world.link("firms.building", [1], [2], 2025),
        lambda: world.add("firms", pl.DataFrame({"firm_id": [3], "employees": [1.0]}), 2025),
        lambda: world.remove("firms", [2], 2025),
        lambda: world.restore(before),
        lambda: world.update("zones", rent(99.0), 2025),
        lambda: world.restore(before),  # the same writes were counted before this restore
        lambda: world.update("zones", rent(7.0), 2026),
    ]
    for i, write in enumerate(writes):
        world.snapshot(2025).table("firms"), world.snapshot(2025).table("buildings")  # keep the columns
        write()
        for year in (2025, 2026):
            for name in ("buildings", "firms"):
                got = world.snapshot(year).table(name)
                assert got.equals(_recomputed(world, year, name)), (i, year, name)


def test_a_write_keeps_the_derived_columns_that_do_not_read_it(world):
    world.snapshot(2025).table("buildings")
    big, zone_rent = world._derived["buildings", "big"], world._derived["buildings", "zone_rent"]
    world.update("zones", pl.DataFrame({"zone_id": [1], "rent": [12.0]}), 2025)
    world.snapshot(2025).table("buildings")
    assert world._derived["buildings", "big"] is big
    assert world._derived["buildings", "zone_rent"] is not zone_rent


# ===================================================================== a copy-free view
def _buffer(s: pl.Series) -> int:
    return s.to_arrow(compat_level=pl.CompatLevel.newest()).buffers()[1].address


def test_a_row_and_a_link_made_and_ended_in_one_year_are_not_kept(world):
    world.add("firms", pl.DataFrame({"firm_id": [3], "employees": [1.0]}), 2026)
    world.link("firms.building", [3], [2], 2026)
    world.remove("firms", [3], 2026)  # also ends its link
    assert world.history("firms")["firm_id"].sort().to_list() == [1, 2]
    assert world.link_history("firms.building")["source"].sort().to_list() == [1, 2]
    world.link("firms.building", [1], [2], 2026)  # a move in the year it was made
    world.unlink("firms.building", [1], 2026)
    assert world.link_history("firms.building")["source"].sort().to_list() == [1, 2]  # the 2025 link of 1, closed
    assert (world.link_history("firms.building")["_from"] < world.link_history("firms.building")["_to"]).all()
    assert (world.history("firms")["_from"] < world.history("firms")["_to"]).all()


def test_a_snapshot_of_a_table_with_every_row_current_shares_the_stored_columns(world):
    stored = world.history("buildings")
    view = world.snapshot(2025).raw("buildings")
    assert view.columns == ["bldg_id", "floorspace", "weight"]
    assert _buffer(view["floorspace"]) == _buffer(stored["floorspace"])
    # a table with rows of other years goes through the filter and still reads the right rows
    world.update("buildings", pl.DataFrame({"bldg_id": [1], "floorspace": [60.0]}), 2027)
    assert world.snapshot(2025).raw("buildings").sort("bldg_id")["floorspace"].to_list() == [50.0, 150.0, 300.0]
    assert world.snapshot(2027).raw("buildings").sort("bldg_id")["floorspace"].to_list() == [60.0, 150.0, 300.0]


def test_stored_tables_stay_one_chunk_through_writes(world):
    world.add("firms", pl.DataFrame({"firm_id": [3], "employees": [1.0]}), 2026)
    world.update("firms", pl.DataFrame({"firm_id": [1], "employees": [6.0]}), 2026)
    world.link("firms.building", [3], [2], 2026)
    world.remove("firms", [2], 2026)
    assert world.history("firms").n_chunks() == 1
    assert world.link_history("firms.building").n_chunks() == 1


def test_a_table_view_has_one_column_order_whatever_the_cache_held(world):
    order = world.snapshot(2025).table("buildings").columns
    assert order == ["bldg_id", "floorspace", "weight", "zone", "zone_rent", "big"]
    world.keep_derived([("buildings", "big")])  # drops zone_rent from the cache
    world.update("buildings", pl.DataFrame({"bldg_id": [1], "floorspace": [70.0]}), 2025)
    assert world.snapshot(2025).table("buildings").columns == order
