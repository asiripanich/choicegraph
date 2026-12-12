"""Links sit under the entity that holds them, so two entities can share a link name."""
from pathlib import Path

import polars as pl
import pytest

from choicegraph.core.decl import Declarations, load_package
from choicegraph.core.store import World
from choicegraph.data import DataError
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  households:
    key: household_id
    attrs: [income]
    derived:
      n_people: count(members)
      n_vans: count(vehicles, body == 'Van')
  persons:
    key: person_id
    attrs: []
    links: {household: {to: households, back: members}}
    derived: {income: household.income}
  vehicles:
    key: vehicle_id
    attrs: [body]
    links: {household: {to: households, back: vehicles}}
    derived: {income: household.income}
"""


def _decl(tmp_path, text: str, name="p") -> Declarations:
    root = tmp_path / name
    root.mkdir()
    (root / "package.yaml").write_text(f"package: {name}\n" + text)
    decl = Declarations()
    decl.add(load_package(root))
    return decl


def test_two_entities_each_have_a_household_link(tmp_path):
    decl = _decl(tmp_path, ENTITIES)
    assert not decl.check()
    assert set(decl.links) == {"persons.household", "vehicles.household"}
    assert decl.link("vehicles", "household").target == "households"
    assert decl.link("households", "household") is None
    w = World(decl)
    w.add("households", pl.DataFrame({"household_id": [1, 2], "income": [10.0, 20.0]}), 2025)
    w.add("persons", pl.DataFrame({"person_id": [11, 12, 21]}), 2025)
    w.add("vehicles", pl.DataFrame({"vehicle_id": [5, 6, 7], "body": ["Van", "Car", "Van"]}), 2025)
    w.link("persons.household", [11, 12, 21], [1, 1, 2], 2025)
    w.link("vehicles.household", [5, 6, 7], [2, 2, 1], 2025)
    snap = w.snapshot(2025)
    assert snap.table("persons")["income"].to_list() == [10.0, 10.0, 20.0]
    assert snap.table("vehicles")["income"].to_list() == [20.0, 20.0, 10.0]
    hh = snap.table("households").sort("household_id")
    assert hh["n_people"].to_list() == [2, 1]
    assert hh["n_vans"].to_list() == [1, 1]


def test_a_bare_link_name_is_not_enough_for_the_world(tmp_path):
    w = World(_decl(tmp_path, ENTITIES))
    with pytest.raises(DataError, match="persons.household"):
        w.link("household", [11], [1], 2025)


def test_the_old_links_list_is_refused(tmp_path):
    with pytest.raises(SpecError, match="under the entity"):
        _decl(tmp_path, "entities:\n  zones: {key: zone_id}\n  firms: {key: firm_id}\n"
                        "links:\n  zone: {from: firms, to: zones}\n")


def test_two_links_into_one_table_need_their_own_back_names(tmp_path):
    decl = _decl(tmp_path, ENTITIES.replace("back: vehicles", "back: members"))
    assert any("both name their rows 'members'" in p for p in decl.check())


def test_a_link_to_an_undeclared_entity_is_a_problem(tmp_path):
    decl = _decl(tmp_path, "entities:\n  firms: {key: firm_id, links: {building: {to: buildings}}}\n")
    assert any("firms.building" in p and "buildings" in p for p in decl.check())


def test_counting_a_table_that_has_no_rows_yet(tmp_path):
    """Vehicles come later in the year; until then households count none, whatever the column's type."""
    w = World(_decl(tmp_path, ENTITIES))
    w.add("households", pl.DataFrame({"household_id": [1, 2], "income": [10.0, 20.0]}), 2025)
    assert w.snapshot(2025).table("households")["n_vans"].to_list() == [0, 0]
