"""The world: declared entities, links as columns, one state."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

from choicegraph.core.packages.decl import Declarations
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.world.crossing import crossings_of_blocks
from choicegraph.core.world.links import end_households, end_others, household_links, households_of, linked_keys
from choicegraph.core.world.store import World, child_keys
from choicegraph.errors import DataError, SpecError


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
  firms: {key: firm_id, attrs: [employees], derived: {zone: "building.zone"}, links: {building: {to: buildings}, sites: {to: buildings, many: true}}}
""",
    )
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("zones", pl.DataFrame({"zone_id": [1, 2], "rent": [10.0, 20.0]}))
    w.add("buildings", pl.DataFrame({"bldg_id": [1, 2, 3], "floorspace": [50.0, 150.0, 300.0]}))
    w.link("buildings.zone", [1, 2, 3], [1, 1, 2])
    w.add("firms", pl.DataFrame({"firm_id": [1, 2], "employees": [5.0, 9.0]}))
    w.link("firms.building", [1, 2], [1, 3])
    return w


def test_snapshot_reads_links_and_derived_paths(world):
    f = world.snapshot().table("firms").sort("firm_id")
    assert f["building"].to_list() == [1, 3]
    assert f["zone"].to_list() == [1, 2]  # two hops: building.zone
    b = world.snapshot().table("buildings").sort("bldg_id")
    assert b["zone_rent"].to_list() == [10.0, 10.0, 20.0]
    assert b["big"].to_list() == [False, True, True]
    assert "weight" not in b.columns  # a weight of 1.0 on every row is not stored


def _derived_from(tmp_path, zones="{}", buildings="{}", firms="{}") -> World:
    """Two zones, three buildings (the second in no zone) and three firms (the last in no building), with these
    derived columns."""
    root = _pkg(
        tmp_path,
        f"""
entities:
  zones: {{key: zone_id, attrs: [rent], derived: {zones}}}
  buildings: {{key: bldg_id, attrs: [floorspace], derived: {buildings}, links: {{zone: {{to: zones, back: buildings}}}}}}
  firms: {{key: firm_id, attrs: [employees], derived: {firms}, links: {{building: {{to: buildings}}}}}}
""",
    )
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("zones", pl.DataFrame({"zone_id": [1, 2], "rent": [10.0, 20.0]}))
    w.add("buildings", pl.DataFrame({"bldg_id": [1, 2, 3], "floorspace": [50.0, 150.0, 300.0]}))
    w.link("buildings.zone", [1, 3], [1, 2])
    w.add("firms", pl.DataFrame({"firm_id": [1, 2, 3], "employees": [5.0, 9.0, 1.0]}))
    w.link("firms.building", [1, 2], [3, 2])
    return w


def test_a_link_path_may_end_at_the_key_of_its_table(tmp_path):
    world = _derived_from(
        tmp_path,
        buildings="{z: zone.zone_id}",
        firms="{b: building.bldg_id, z: building.zone.zone_id, both: building.zone.zone_id + building.zone.rent}",
    )
    assert world.snapshot().table("buildings")["z"].to_list() == [1, None, 2]
    firms = world.snapshot().table("firms")  # one link is missing for the last firm, the second one for the second
    assert firms["b"].to_list() == [3, 2, None]
    assert firms["z"].to_list() == [2, None, None]
    assert firms["both"].to_list() == [22.0, None, None]  # beside another column of that table
    world.link("buildings.zone", [1], [7])  # a zone that has no row
    assert world.snapshot().table("buildings")["z"].to_list() == [None, None, 2]


def test_a_formula_reads_the_weight_that_is_not_stored(tmp_path):
    world = _derived_from(
        tmp_path,
        zones="{n: 'sum(buildings, weight)', most: 'count(buildings, zone.weight > 1)'}",
        buildings="{twice: weight * 2, by_zone: zone.weight}",
    )
    for weight, twice in ((1.0, [2.0, 2.0, 2.0]), (4.0, [8.0, 2.0, 2.0])):
        buildings = world.snapshot().table("buildings")
        assert "weight" in buildings.columns if weight > 1 else "weight" not in buildings.columns
        assert buildings["twice"].to_list() == twice and buildings["by_zone"].to_list() == [1.0, None, 1.0]
        assert world.snapshot().table("zones")["n"].to_list() == [weight, 1.0]
        assert world.snapshot().formula("buildings", "weight + zone.weight").to_list() == [weight + 1, None, 2.0]
        world.update("buildings", pl.DataFrame({"bldg_id": [1], "weight": [4.0]}))


def test_a_one_target_link_is_a_column_of_its_table_from_the_first_add(world):
    stored = world.snapshot()._stored("firms")
    assert stored.columns == ["firm_id", "employees", "building"]  # the many-link has no column
    assert stored["building"].dtype == pl.Int64
    world.add("firms", pl.DataFrame({"firm_id": [3], "employees": [1.0]}))
    assert world.snapshot().links("firms.building").sort("source").rows() == [(1, 1), (2, 3)]  # 3 has no target
    assert world.snapshot().table("firms").sort("firm_id")["building"].to_list() == [1, 3, None]
    with pytest.raises(DataError, match="not declared"):  # a link is written with link(), not with the rows
        world.add("firms", pl.DataFrame({"firm_id": [4], "employees": [1.0], "building": [1]}))
    with pytest.raises(DataError, match="not declared"):
        world.update("firms", pl.DataFrame({"firm_id": [1], "building": [2]}))


def test_one_state_writes_change_the_world_at_once(world):
    world.link("firms.building", [1], [2])  # firm 1 moves: the column is overwritten, whatever it held
    world.update("zones", pl.DataFrame({"zone_id": [1], "rent": [12.0]}))
    world.remove("firms", [2])
    assert world.snapshot().table("firms").sort("firm_id")["building"].to_list() == [2]
    assert world.snapshot().table("zones").sort("zone_id")["rent"].to_list() == [12.0, 20.0]
    assert world.snapshot().table("buildings").sort("bldg_id")["zone_rent"].to_list() == [12.0, 12.0, 20.0]
    assert world.snapshot().links("firms.building").rows() == [(1, 2)]  # removing a firm took its link
    assert world.snapshot().raw("zones").height == 2  # no history: one row per key


def test_update_keeps_the_rows_where_they_are_and_shares_what_it_did_not_write(world):
    before = world.snapshot().raw("buildings")
    # keys in another order and only some of the rows: each lands on its own row
    world.update("buildings", pl.DataFrame({"bldg_id": [3, 1], "floorspace": [310.0, 60.0]}))
    after = world.snapshot().raw("buildings")
    assert after["bldg_id"].to_list() == [1, 2, 3]
    assert after["floorspace"].to_list() == [60.0, 150.0, 310.0]
    assert _buffer(after["bldg_id"]) == _buffer(before["bldg_id"])  # not written: shared
    assert "weight" not in world._rows["buildings"].columns
    assert _buffer(after["floorspace"]) != _buffer(before["floorspace"])
    stored = world.snapshot()._stored("buildings")
    assert _buffer(stored["zone"]) == _buffer(world._rows["buildings"]["zone"])
    with pytest.raises(DataError, match="1 keys to update have no row"):
        world.update("buildings", pl.DataFrame({"bldg_id": [1, 9], "floorspace": [1.0, 2.0]}))
    assert world.snapshot().raw("buildings")["floorspace"].to_list() == [60.0, 150.0, 310.0]


def test_a_written_null_lands_and_a_column_takes_the_type_that_holds_old_and_new(world):
    world.update(
        "buildings", pl.DataFrame({"bldg_id": [2], "floorspace": [None]}, schema_overrides={"floorspace": pl.Float64})
    )
    assert world.snapshot().raw("buildings")["floorspace"].to_list() == [50.0, None, 300.0]
    world.add("firms", pl.DataFrame({"firm_id": [3], "employees": [None]}))  # an all-null column has no type yet
    world.update("firms", pl.DataFrame({"firm_id": [3], "employees": [4]}))
    firms = world.snapshot().raw("firms").sort("firm_id")
    assert firms["employees"].to_list() == [5.0, 9.0, 4.0] and firms["employees"].dtype == pl.Float64


def test_a_column_holds_one_sort_of_values(world):
    """Text for some rows of a column of numbers would turn the numbers into text."""
    one = pl.DataFrame({"zone_id": [1], "rent": ["low"]})
    with pytest.raises(DataError, match="zones.rent holds numbers and these rows are text; give every row the same"):
        world.update("zones", one)
    with pytest.raises(DataError, match="zones.rent holds numbers and these rows are text"):
        world.add("zones", one.with_columns(zone_id=3))
    assert world.snapshot().raw("zones")["rent"].to_list() == [10.0, 20.0]
    world.update(
        "zones", pl.DataFrame({"zone_id": [2, 1], "rent": ["high", "low"]})
    )  # every row: the column is text now
    assert world.snapshot().raw("zones")["rent"].to_list() == ["low", "high"]
    world.update("zones", pl.DataFrame({"zone_id": [1, 2], "rent": pl.Series([None, None], dtype=pl.String)}))
    world.update("zones", pl.DataFrame({"zone_id": [1], "rent": [4]}))  # no value is left that would be mixed
    world.add("zones", pl.DataFrame({"zone_id": [2, 3], "rent": [5, 6]}))  # zone 2 again, and a new one
    assert world.snapshot().raw("zones").sort("zone_id")["rent"].to_list() == [4, 5, 6]


def test_removing_a_target_nulls_the_links_to_it_and_drops_the_pairs(world):
    world.link("firms.sites", [1, 1, 2], [1, 2, 3])
    world.remove("buildings", [3])
    firms = world.snapshot().table("firms").sort("firm_id")
    assert firms["building"].to_list() == [1, None]  # firm 2 pointed at building 3
    assert world.snapshot().links("firms.sites").sort("target").rows() == [(1, 1), (1, 2)]
    world.remove("firms", [1])  # a source: its pairs go too
    assert world.snapshot().links("firms.sites").height == 0
    world.remove("firms", [999])  # a key with no row is left alone
    assert world.snapshot().raw("firms")["firm_id"].to_list() == [2]


def test_ending_households_takes_everything_linked_to_them(tmp_path):
    root = _pkg(
        tmp_path,
        """
entities:
  trips: {key: trip_id, links: {tour: {to: tours}}}
  tours: {key: tour_id, links: {person: {to: persons}, vehicle: {to: vehicles}}}
  zones: {key: zone_id}
  vehicles: {key: vehicle_id, links: {household: {to: households}}}
  persons: {key: person_id, links: {household: {to: households}}}
  households: {key: household_id, links: {home: {to: zones}}}
""",
    )
    decl = Declarations()
    decl.add(load_package(root))
    assert list(household_links(decl)) == ["vehicles", "persons", "tours", "trips"]
    w = World(decl)
    for name, n in {"zones": 1, "households": 3, "persons": 3, "vehicles": 3, "tours": 4, "trips": 5}.items():
        w.add(name, pl.DataFrame({decl.entities[name].key: range(1, n + 1)}))
    w.link("households.home", [1, 2, 3], [1, 1, 1])
    w.link("persons.household", [1, 2, 3], [1, 2, 3])
    w.link("vehicles.household", [1, 2, 3], [1, 2, 3])
    w.link("tours.person", [1, 2, 3], [1, 2, 3])  # tour 4 is no one's
    w.link("tours.vehicle", [1, 2, 3], [2, 2, 3])  # tour 1 is made in the car of the household that ends
    w.link("trips.tour", [1, 2, 3, 4], [1, 2, 2, 4])

    def left():
        return {name: w._rows[name][decl.entities[name].key].to_list() for name in w._rows}

    end_households(w, {2})
    want = {"households": [1, 3], "persons": [1, 3], "vehicles": [1, 3], "tours": [1, 3, 4], "trips": [1, 4, 5]}
    assert left() == {"zones": [1], **want}
    assert w._rows["tours"]["vehicle"].to_list() == [None, 3, None]
    w.add("persons", pl.DataFrame({"person_id": [9]}))  # a step that makes rows for a household already gone
    w.link("persons.household", [9], [2])
    end_households(w, {2})
    assert left() == {"zones": [1], **want}


PEOPLE = """
entities:
  trips: {key: trip_id, links: {person: {to: persons}, tour: {to: tours}}}
  tours: {key: tour_id, links: {person: {to: persons}, parent: {to: tours}}}
  persons: {key: person_id, links: {household: {to: households}}}
  households: {key: household_id, links: {head: {to: persons}}}
"""


def _people(tmp_path) -> World:
    """20 households with a person each, and 10 persons of none; a tour a person, and 5 of no one; a trip a tour. Trips 1
    to 10 name their tour alone, 11 to 20 neither tour nor person."""
    decl = Declarations()
    decl.add(load_package(_pkg(tmp_path, PEOPLE)))
    w = World(decl)
    for name, n in {"households": 20, "persons": 30, "tours": 35, "trips": 35}.items():
        w.add(name, pl.DataFrame({decl.entities[name].key: range(1, n + 1)}))
    keys = np.arange(1, 36)
    w.link("persons.household", keys[:20], keys[:20])
    w.link("tours.person", keys[:30], keys[:30])
    w.link("trips.person", keys[20:30], keys[20:30])
    w.link("trips.tour", keys[:10], keys[:10])
    w.link("trips.tour", keys[20:], keys[20:])
    return w


def _in_shares(w: World, folder: Path) -> list[dict[str, set[int]]]:
    """The keys of each table that each of three shares of the saved world holds: every row is in one."""
    w.save(folder)
    shares = [World.load(folder, w.decl, slice=(i, 3)) for i in range(3)]
    key = {name: e.key for name, e in w.decl.entities.items()}
    held = [{name: set(rows[key[name]]) for name, rows in share._rows.items()} for share in shares]
    for name, rows in w._rows.items():
        assert sorted(k for share in held for k in share[name]) == rows[key[name]].to_list(), name
    return held


def test_rows_that_every_process_adds_to_known_rows_are_in_the_share_of_those(tmp_path):
    """Tours that a survey file lists by person: each process adds them all, and keeps those of the persons it holds, and
    the first those of no one. A trip of a tour is where its tour is."""
    w = _people(tmp_path)
    w.save(tmp_path / "all")
    of = [*range(1, 31), None]  # persons 21 to 30 have no household
    keys = [1000 + i for i in range(31)]
    held = {}
    for r in range(3):
        part = World.load(tmp_path / "all", w.decl, slice=(r, 3))
        before = {t: rows[w.decl.entities[t].key] for t, rows in part._rows.items()}
        part.add_rows("tours", pl.DataFrame({"tour_id": keys}), {"person": of})
        part.add_rows("trips", pl.DataFrame({"trip_id": keys}), {"tour": keys})
        end_others(part, before)
        persons = set(part._rows["persons"]["person_id"])
        held[r] = [t for t in part._rows["tours"]["tour_id"] if t >= 1000]
        assert held[r] == [k for k, p in zip(keys, of, strict=True) if p in persons or (p is None and r == 0)]
        assert [t for t in part._rows["trips"]["trip_id"] if t >= 1000] == held[r]
    assert sorted(sum(held.values(), [])) == keys


def test_a_row_of_a_saved_world_is_in_its_households_share_or_the_first(tmp_path):
    held = _in_shares(_people(tmp_path), tmp_path / "saved")
    for i, share in enumerate(held):
        homes, of_none = share["households"], set() if i else set(range(21, 36))
        assert homes and share["persons"] == homes | (of_none - set(range(31, 36)))
        assert share["tours"] == homes | of_none
        assert share["trips"] == {t for t in homes if t <= 10} | of_none | (set() if i else set(range(11, 21)))


@pytest.mark.parametrize("link", ["trips.tour", "tours.parent", "households.head"])
def test_a_share_knows_the_links_that_lead_out_of_it(tmp_path, link):
    """By a second link, by one to its own table and by one to a table further down: what it leads to is missing there. The
    link itself stays."""
    w, own = _people(tmp_path), np.arange(1, 21)
    w.link("trips.person", own, own)
    w.link(link, own, own)
    w.link(link, [5], [999])  # leads nowhere in one piece too
    _in_shares(w, tmp_path / "saved")
    w.link(link, own, np.roll(own, 1))
    w.save(tmp_path / "crossed")
    parts = [World.load(tmp_path / "crossed", w.decl, slice=(i, 3)) for i in range(3)]
    assert {name for part in parts for name in part._crossing} == {link}
    known = crossings_of_blocks(w, [link], 3)[link]
    assert sum(part._crossing[link].rows for part in parts if part._crossing) == known.rows > 0
    for part in parts:
        for name, rows in part._rows.items():  # each block's rows are those of the whole, with their links
            assert rows.equals(w._rows[name].join(rows.select(w.decl.entities[name].key), on=w.decl.entities[name].key))
    whole = World.load(tmp_path / "crossed", w.decl, slice=(0, 1))
    assert not whole._crossing and not crossings_of_blocks(w, [link], 1)
    assert all(whole._rows[name].equals(rows) for name, rows in w._rows.items())


@pytest.mark.parametrize("saves, blocks", [(2, 6), (3, 3)])
def test_what_a_process_made_is_in_one_block_of_those_that_go_on_from_its_save(tmp_path, saves, blocks):
    """A household that a person starts has a key that may fall in any share, and a new row may be of no household."""
    w = _people(tmp_path)
    w.save(tmp_path / "all")
    parts = [World.load(tmp_path / "all", w.decl, slice=(r, saves)) for r in range(saves)]
    for r, part in enumerate(parts):
        movers = part._rows["persons"].drop_nulls("household")["person_id"]
        part.add("households", pl.DataFrame({"household_id": 1000 + movers}))
        part.link("persons.household", movers, 1000 + movers)
        part.add("tours", pl.DataFrame({"tour_id": [1000 + r]}))
        hostels = np.arange(2000, 2012)  # a step that also reads persons makes these in every process, all alike
        part.add("households", pl.DataFrame({"household_id": hostels}))
        part.add("persons", pl.DataFrame({"person_id": hostels}))
        part.link("persons.household", hostels, hostels)
        part.add("tours", pl.DataFrame({"tour_id": [3000, 3001]}))
        part.save(tmp_path / str(r))
    each, folders = blocks // saves, [tmp_path / str(r) for r in range(saves)]
    shares = [World.load(folders[b // each], w.decl, slice=(b, blocks), saves=folders) for b in range(blocks)]
    for table in ("households", "persons", "tours", "trips"):
        made, held = ([k for one in worlds for k in one._rows[table][:, 0]] for worlds in (parts, shares))
        assert sorted(held) == sorted(set(made)), table
    for share in shares:
        assert set(share._rows["persons"]["household"].drop_nulls()) <= set(share._rows["households"]["household_id"])


def test_two_rows_that_processes_gave_one_key_are_both_kept(tmp_path):
    """They are no copies of one row, and the combine phase stops at the key; to drop one would lose it without a word."""
    w = _people(tmp_path)
    folders = [tmp_path / "0", tmp_path / "1"]
    for r, folder in enumerate(folders):
        one = w._copy()
        one.add("tours", pl.DataFrame({"tour_id": [3000, 3001]}))
        if r:
            one.link("tours.parent", [3001], [9999])  # which has no row
        one.save(folder)
    shares = [World.load(folders[r], w.decl, slice=(r, 2), saves=folders) for r in range(2)]
    assert [3000 in s._rows["tours"]["tour_id"] for s in shares] == [True, False]
    assert [3001 in s._rows["tours"]["tour_id"] for s in shares] == [True, True]


@pytest.mark.parametrize("table, link", [("persons", "household"), ("trips", "tour")])
def test_a_row_that_two_processes_made_and_linked_rows_of_their_own_to_is_an_error(tmp_path, table, link):
    """A care home that persons of both move to: one save would keep it, and the persons of the other would be in none."""
    w = _people(tmp_path)
    w.link("trips.person", np.arange(1, 21), np.arange(1, 21))
    w.save(tmp_path / "all")
    folders = [tmp_path / "0", tmp_path / "1"]
    for r, folder in enumerate(folders):
        part = World.load(tmp_path / "all", w.decl, slice=(r, 2))
        part.add(f"{link}s", pl.DataFrame({f"{link}_id": [3000, 3001]}))
        rows = part._rows[table].drop_nulls("household" if table == "persons" else "person")[f"{table[:-1]}_id"][:2]
        part.add(table, pl.DataFrame({f"{table[:-1]}_id": rows}))  # with none of the links they had
        part.link(f"{table}.{link}", rows, [3000, 3000])
        part.save(folder)
    says = rf"^{link}s 3000: two processes of the run made this row, and each linked {table} of its own to it, e\.g\. "
    with pytest.raises(DataError, match=says + rf"{table[:-1]}_id \d+, \d+\..* --blocks 1$"):
        for r in range(2):
            World.load(folders[r], w.decl, slice=(r, 2), saves=folders)


def test_a_copy_is_a_copy_whatever_each_save_stores_its_columns_as(tmp_path):
    """The other rows of a process give a column its type, and the table its weights; NumPy's blank is NaN."""
    decl = Declarations()
    trucks = PEOPLE.replace("tours: {key: tour_id,", "tours: {key: tour_id, attrs: [tonnes, stops, kind],")
    decl.add(load_package(_pkg(tmp_path, trucks)))
    folders = [tmp_path / "0", tmp_path / "1"]
    alike = {"tour_id": [3000, 3001, 3002], "tonnes": [3.5, np.nan, None], "stops": [1, 2, None], "kind": None}
    for r, folder in enumerate(folders):
        w = World(decl)
        w.add("households", pl.DataFrame({"household_id": range(1, 21)}))
        if r == 0:  # a tour of its own
            own = {"tour_id": [1], "tonnes": [1.0], "stops": [2.5], "kind": ["van"], "weight": [2.0]}
            w.add("tours", pl.DataFrame(own))
        w.add("tours", pl.DataFrame(alike))
        w.save(folder)
    shares = [World.load(folders[r], decl, slice=(r, 2), saves=folders) for r in range(2)]
    assert [sorted(s._rows["tours"]["tour_id"]) for s in shares] == [[1, 3000, 3001, 3002], []]


def test_the_rows_of_a_table_whose_owners_have_no_table_yet_are_in_the_first_share(tmp_path):
    w = _people(tmp_path)
    del w._rows["persons"]
    first, *others = _in_shares(w, tmp_path / "saved")
    assert len(first["tours"]) == len(first["trips"]) == 35 and not any(share["tours"] for share in others)


def test_a_trip_that_names_its_tour_alone_ends_with_the_tours_household(tmp_path):
    w = _people(tmp_path)
    end_households(w, {3, 4})
    left = [k for k in range(1, 36) if k not in (3, 4)]
    assert w._rows["trips"]["trip_id"].to_list() == w._rows["tours"]["tour_id"].to_list() == left


def test_the_household_of_a_trip_is_its_tours_where_it_names_no_person(tmp_path):
    w = _people(tmp_path)
    assert households_of(w, "trips", range(5, 36)) == {k: k for k in range(5, 11)}
    assert linked_keys(w, "trips", "households", [3, 4, 15]).tolist() == [3, 4]


def test_rows_added_again_replace_the_earlier_ones_and_their_links(world):
    world.add("firms", pl.DataFrame({"firm_id": [1001, 1002], "employees": [1.0, 2.0]}))
    world.link("firms.building", [1001, 1002], [2, 2])
    world.link("firms.sites", [1002], [1])
    world.add("firms", pl.DataFrame({"firm_id": [1002, 1003], "employees": [7.0, 8.0]}))  # the step ran again
    world.link("firms.building", [1003], [3])
    f = world.snapshot().table("firms")
    assert f.select("firm_id", "employees", "building").rows() == [
        (1, 5.0, 1),
        (2, 9.0, 3),
        (1001, 1.0, 2),
        (1002, 7.0, None),  # the earlier row went with its links; the new rows go last
        (1003, 8.0, 3),
    ]
    assert world.snapshot().links("firms.sites").height == 0


def test_a_row_added_again_may_have_a_label_or_a_weight_the_table_has_not_had(tmp_path):
    entities = """
entities:
  homes: {key: home_id, attrs: [kind]}
  rooms: {key: room_id, attrs: [kind], links: {home: {to: homes}}}
"""
    decl = Declarations()
    decl.add(load_package(_pkg(tmp_path, entities)))
    world = World(decl)
    world.add("homes", pl.DataFrame({"home_id": [1, 2], "kind": ["flat", "house"]}))
    world.add_rows("rooms", pl.DataFrame({"room_id": [1, 2], "kind": ["bath", "bed"]}), {"home": [1, 2]})
    for _ in range(2):  # and again, when every label and the weight are there
        world.add("homes", pl.DataFrame({"home_id": [2], "kind": ["boat"], "weight": [2.0]}))
        world.add_rows("rooms", pl.DataFrame({"room_id": [2, 3], "kind": ["hall", "bed"]}), {"home": [1, 2]})
        now = world.snapshot()
        assert now.table("homes").rows() == [(1, "flat", 1.0), (2, "boat", 2.0)]
        assert now.table("rooms").select("room_id", "kind", "home").rows() == [
            (1, "bath", 1),
            (2, "hall", 1),
            (3, "bed", 2),
        ]


def test_add_rows_takes_the_links_and_leaves_what_the_rows_lack_empty(world):
    links = {"building": pl.Series([3, None], dtype=pl.Int64)}
    world.add_rows("firms", pl.DataFrame({"firm_id": [7, 8]}), links)
    f = world.snapshot().table("firms").filter(pl.col("firm_id") > 2)
    assert f.select("firm_id", "employees", "building").rows() == [(7, None, 3), (8, None, None)]
    world.add_rows("firms", pl.DataFrame({"firm_id": [9], "employees": [4.0]}), {"building": np.array([1])})
    assert world.snapshot().table("firms").filter(pl.col("firm_id") == 9)["building"].to_list() == [1]
    with pytest.raises(DataError, match="columns .'staff'. are not declared"):
        world.add_rows("firms", pl.DataFrame({"firm_id": [10], "staff": [1]}))


def test_a_link_needs_a_row_for_its_source(world):
    with pytest.raises(DataError, match="1 keys to link in firms.building have no row"):
        world.link("firms.building", [1, 77], [1, 2])
    with pytest.raises(DataError, match="a source has no row in firms"):
        world.link("firms.sites", [77], [1])
    with pytest.raises(DataError, match="linked twice"):
        world.link("firms.building", [1, 1], [1, 2])
    assert world.snapshot().links("firms.building").sort("source").rows() == [(1, 1), (2, 3)]  # nothing was written
    world.unlink("firms.building", [1, 77])  # no row, or no link: left as it is
    world.unlink("firms.sites", [1])
    assert world.snapshot().table("firms").sort("firm_id")["building"].to_list() == [None, 3]


def test_restore_brings_back_rows_and_links(world):
    before = world._checkpoint()
    world.link("firms.building", [1], [3])
    world.link("firms.sites", [1], [2])
    world.update("zones", pl.DataFrame({"zone_id": [1], "rent": [99.0]}))
    world.remove("buildings", [2])
    world._restore(before)
    assert world.snapshot().table("firms").sort("firm_id")["building"].to_list() == [1, 3]
    assert world.snapshot().links("firms.sites").height == 0
    assert world.snapshot().raw("buildings")["bldg_id"].to_list() == [1, 2, 3]
    assert world.snapshot().raw("zones")["rent"].to_list() == [10.0, 20.0]


def test_save_and_load_world(world, tmp_path):
    world.link("firms.building", [1], [2])
    world.link("firms.sites", [1, 2], [1, 3])
    world.save(tmp_path / "w")
    again = World.load(tmp_path / "w", world.decl)
    assert again.snapshot().table("firms").sort("firm_id").equals(world.snapshot().table("firms").sort("firm_id"))
    assert again.snapshot().links("firms.sites").sort("source").rows() == [(1, 1), (2, 3)]
    assert again.new_keys("firms", 2).tolist() == [3, 4]
    assert not (tmp_path / "w" / "link" / "firms.building.parquet").exists()  # a one-target link is a column


def test_unknown_columns_and_entities_are_refused(world):
    with pytest.raises(DataError):
        world.add("zones", pl.DataFrame({"zone_id": [3], "colour": ["red"]}))
    with pytest.raises(DataError):
        world.add("cars", pl.DataFrame({"car_id": [1]}))


def test_a_key_given_twice_is_refused(world):
    with pytest.raises(DataError, match="firms: key 'firm_id' has duplicates"):
        world.add("firms", pl.DataFrame({"firm_id": [7, 8, 7], "employees": [1.0, 2.0, 3.0]}))
    with pytest.raises(DataError, match="firms: key 'firm_id' has duplicates"):
        world.update("firms", pl.DataFrame({"firm_id": [1, 1], "employees": [1.0, 2.0]}))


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


def _recomputed(world, name):
    """The entity's table with every derived column worked out afresh."""
    kept, world._derived = world._derived, {}
    world._snapshot = None
    out = world.snapshot().table(name)
    world._derived = kept
    world._snapshot = None
    return out


def test_kept_derived_columns_are_worked_out_again_when_what_they_read_changes(world):
    before = world._checkpoint()
    rent = lambda r: pl.DataFrame({"zone_id": [1], "rent": [r]})
    writes = [
        lambda: world.update("zones", rent(12.0)),  # through a link
        lambda: world.link("buildings.zone", [1], [2]),
        lambda: world.update("buildings", pl.DataFrame({"bldg_id": [1], "floorspace": [500.0]})),
        lambda: world.link("firms.building", [1], [2]),
        lambda: world.unlink("firms.building", [2]),
        lambda: world.add("firms", pl.DataFrame({"firm_id": [3], "employees": [1.0]})),
        lambda: world.remove("firms", [2]),
        lambda: world.remove("buildings", [3]),  # a target: the links to it go null
        lambda: world._restore(before),
        lambda: world.update("zones", rent(99.0)),
        lambda: world._restore(before),  # the same writes were counted before this restore
        lambda: world.update("zones", rent(7.0)),
    ]
    for i, write in enumerate(writes):
        world.snapshot().table("firms"), world.snapshot().table("buildings")  # keep the columns
        write()
        for name in ("buildings", "firms"):
            got = world.snapshot().table(name)
            assert got.equals(_recomputed(world, name)), (i, name)


def test_a_derived_column_that_reads_a_link_path_is_worked_out_again_after_link(world):
    assert world.snapshot().table("firms").sort("firm_id")["zone"].to_list() == [1, 2]
    world.link("firms.building", [1], [3])
    assert world.snapshot().table("firms").sort("firm_id")["zone"].to_list() == [2, 2]


def test_a_write_keeps_the_derived_columns_that_do_not_read_it(world):
    world.snapshot().table("buildings")
    big, zone_rent = world._derived["buildings", "big"], world._derived["buildings", "zone_rent"]
    world.update("zones", pl.DataFrame({"zone_id": [1], "rent": [12.0]}))
    world.snapshot().table("buildings")
    assert world._derived["buildings", "big"] is big
    assert world._derived["buildings", "zone_rent"] is not zone_rent
    # an update moves no row, so it does not touch what only reads other columns
    zone_rent = world._derived["buildings", "zone_rent"]
    world.update("buildings", pl.DataFrame({"bldg_id": [2], "floorspace": [10.0]}))
    world.snapshot().table("buildings")
    assert world._derived["buildings", "zone_rent"] is zone_rent
    assert world._derived["buildings", "big"] is not big


def test_derived_columns_hold_values_from_outside_until_what_they_read_is_written(world):
    """The buildings' rent of their zone is given in another order; what reads it is worked out from what was given."""
    given = pl.DataFrame({"bldg_id": [3, 1, 2], "zone_rent": [7.0, 5.0, 6.0]})
    world.snapshot().table("buildings")
    world._hold("buildings", given)
    assert world.snapshot().table("buildings").sort("bldg_id")["zone_rent"].to_list() == [5.0, 6.0, 7.0]
    world.update("buildings", pl.DataFrame({"bldg_id": [1], "floorspace": [500.0]}))  # the rent does not read it
    assert world.snapshot().table("buildings").sort("bldg_id")["zone_rent"].to_list() == [5.0, 6.0, 7.0]
    world.update("zones", pl.DataFrame({"zone_id": [1], "rent": [11.0]}))
    assert world.snapshot().table("buildings").sort("bldg_id")["zone_rent"].to_list() == [11.0, 11.0, 20.0]


def test_a_snapshot_from_before_a_write_keeps_nothing_for_those_after_it(world):
    old = world.snapshot()
    old.columns("buildings", set())
    world.update("buildings", pl.DataFrame({"bldg_id": [1], "floorspace": [500.0]}))
    old.columns("buildings", {"big"})  # worked out from the rows it holds, of before the write
    assert world.snapshot().table("buildings")["big"].to_list() == [True, True, True]


WRITES = {
    "update": lambda w: w.update("zones", pl.DataFrame({"zone_id": [1, 2], "rent": [90.0, 90.0]})),
    "link": lambda w: w.link("buildings.zone", [1], [2]),
    "unlink": lambda w: w.unlink("firms.building", [1]),
    "remove": lambda w: w.remove("buildings", [1]),  # the rows after it move up
    "add": lambda w: w.add("zones", pl.DataFrame({"zone_id": [3, 1], "rent": [30.0, 90.0]})),
}


@pytest.mark.parametrize("seen", ["", "zones", "firms buildings zones"])
@pytest.mark.parametrize("write", WRITES)
def test_a_snapshot_held_across_a_write_goes_on_giving_the_tables_of_before(tmp_path, write, seen):
    world = _derived_from(
        tmp_path,
        zones="{n: count(buildings), space: 'sum(buildings, floorspace)', dear: rent > 15}",
        buildings="{big: floorspace > 100, rent: zone.rent}",
        firms="{space: building.floorspace, rent: building.zone.rent}",
    )

    def read(snap) -> dict:
        return {
            "table": [snap.table(name).to_dict(as_series=False) for name in ("firms", "buildings", "zones")],
            "raw": snap.raw("buildings").to_dict(as_series=False),
            "links": snap.links("buildings.zone").rows(),
            "formula": snap.formula("firms", "building.zone.rent + 1").to_list(),
        }

    before = read(world.snapshot())
    world._snapshot, world._derived = None, {}
    held = world.snapshot()
    for name in seen.split():  # what it had read when the tables changed
        held.columns(name, set())
    WRITES[write](world)
    after = read(world.snapshot())
    assert after != before
    assert read(held) == before
    world._snapshot = None
    assert read(world.snapshot()) == after  # nothing the held one worked out is kept for the tables of now


def test_a_part_of_the_world_has_its_own_derived_columns(world):
    world.link("firms.sites", [1, 2, 2], [1, 2, 3])
    whole = world.snapshot().table("buildings")
    part = world._part({"buildings": np.array([False, True, True])}, {"firms.sites": np.array([True, False, True])})
    assert part.snapshot().table("buildings").equals(whole[1:])
    assert part.snapshot().links("firms.sites").rows() == [(1, 1), (2, 3)]
    assert part._rows["firms"] is world._rows["firms"]  # what is not named is shared
    assert not part._derived and world.snapshot().table("buildings").equals(whole)


# ===================================================================== a copy-free view
def _buffer(s: pl.Series) -> int:
    return s.to_numpy(allow_copy=False).ctypes.data


def test_a_view_of_a_table_shares_the_stored_columns(world):
    stored = world._rows["buildings"]
    view = world.snapshot().raw("buildings")
    assert view.columns == ["bldg_id", "floorspace", "weight"]  # without the link columns
    assert _buffer(view["floorspace"]) == _buffer(stored["floorspace"])
    columns = world.snapshot().columns("buildings", set())
    assert columns.columns == ["bldg_id", "floorspace", "zone"]
    assert _buffer(columns["zone"]) == _buffer(stored["zone"])  # the link columns are the stored ones too


def test_stored_tables_stay_one_chunk_through_every_kind_of_write(world):
    def chunks():
        return world._rows["firms"].n_chunks(), world._links["firms.sites"].n_chunks()

    world.add("firms", pl.DataFrame({"firm_id": [3], "employees": [1.0]}))
    world.link("firms.sites", [3], [2])
    world.link("firms.sites", [1], [2])
    assert chunks() == (1, 1)
    world.update("firms", pl.DataFrame({"firm_id": [1], "employees": [6.0]}))  # some rows
    world.update("firms", world.snapshot().raw("firms").with_columns(employees=pl.col("employees") + 1))  # every row
    world.link("firms.building", [3], [2])
    world.unlink("firms.building", [1])
    world.unlink("firms.sites", [1])
    world.remove("firms", [2])
    world.remove("buildings", [2])
    assert chunks() == (1, 1)
    assert world._rows["buildings"].n_chunks() == 1


def test_a_table_view_has_one_column_order_whatever_the_cache_held(world):
    order = world.snapshot().table("buildings").columns
    assert order == ["bldg_id", "floorspace", "zone", "zone_rent", "big"]
    world._keep_derived([("buildings", "big")])  # drops zone_rent from the cache
    world.update("buildings", pl.DataFrame({"bldg_id": [1], "floorspace": [70.0]}))
    assert world.snapshot().table("buildings").columns == order


def test_rows_added_to_a_linked_table_may_bring_a_weight_that_it_does_not_store(world):
    world.add("buildings", pl.DataFrame({"bldg_id": [4], "floorspace": [80.0], "weight": [2.0]}))
    got = world.snapshot().table("buildings").sort("bldg_id")
    assert got["weight"].to_list() == [1.0, 1.0, 1.0, 2.0] and got["zone"].to_list() == [1, 1, 2, None]
