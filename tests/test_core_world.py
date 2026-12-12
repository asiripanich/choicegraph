"""The world: declared entities, dated links, time as a column."""

from pathlib import Path

import polars as pl
import pytest

from choicegraph.core.decl import Declarations, load_package
from choicegraph.core.store import World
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
