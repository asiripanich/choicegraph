"""Rows that link to a row of another household, such as a friend, in a run in blocks: the households that a link joins are in
one block, so the run is the run of one process, or it is stopped with the link named."""

import numpy as np
import polars as pl
import pytest

from blockdata import plan_of, shadow_with_tours, whole_run
from choicegraph.core.launch import RunRequest
from choicegraph.core.packages.decl import Declarations, EntityDecl, LinkDecl
from choicegraph.core.parallel import blocks
from choicegraph.core.project import Project, load
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.steps.outputs import write_tables
from choicegraph.core.world import groups
from choicegraph.core.world.store import World
from choicegraph.errors import DataError

# Persons 2h - 1 and 2h are of household h. Two in three have a friend in the household beside theirs (1 and 2, 3 and 4, ...),
# whose tour is the companion of their own.
FRIENDS = """
    ids = persons["person_id"].filter(persons["person_id"] % 3 > 0)
    world.link("persons.friend", ids, ((ids - 1) ^ 2) + 1)
"""
MAKE_COMPANIONS = """

def make_companions(step):
    friend = dict(step.table("persons").select("person_id", "friend").drop_nulls().rows())
    tour_of = dict(step.table("tours").select("person", "tour_id").rows())
    found = {t: tour_of.get(friend.get(p)) for p, t in tour_of.items()}
    found = {t: other for t, other in found.items() if other is not None}
    step.world.link("tours.companion", list(found), list(found.values()))
"""
AGAIN = """model: mode_again
unit: tours
filter: 1 - isnull(chooser.companion)
coefficients: commute_mode.csv
alternatives: [car, bus, walk]
utilities:
  - p.asc[alt]
  - p.b_seg[alt] * (chooser.friend_seg + chooser.friend_zone / 5)
  - p.b_seg[alt] * where(companion.commute_mode == 'walk', 3, 1)
  - p.b_seg[alt] * chooser.admirers_zones / 5
"""


def edit(path, *pairs):
    text = path.read_text(encoding="utf-8")
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


def friends_project(path, friends=FRIENDS):
    """shadow_with_tours, whose tours choose by the friend of their person: what the inputs say of the friend, the workplace
    that the friend chose in the shared phase, and in a second choice the mode that the friend's tour chose in the blocks."""
    project = shadow_with_tours(path, "ctramp")
    package = project / "packages" / "work"
    edit(
        package / "entities.yaml",
        (
            "household: {to: households}",
            "household: {to: households}\n      friend: {to: persons, missing: ok, back: admirers}",
        ),
        (
            "  tours:",
            "    derived:\n      friend_seg: friend.seg\n      friend_zone: friend.workplace_zone_id\n"
            "      admirers_zones: sum(admirers, workplace_zone_id)\n  tours:",
        ),
        ("{person: {to: persons}}", "{person: {to: persons}, companion: {to: tours, missing: ok}}"),
        (
            "{seg: person.seg}",
            "\n      seg: person.seg\n      friend_seg: person.friend_seg\n"
            "      friend_zone: person.friend.workplace_zone_id\n      admirers_zones: person.admirers_zones",
        ),
    )
    with (project / "data.py").open("a", encoding="utf-8") as f:
        f.write(friends)
    with (package / "steps.py").open("a", encoding="utf-8") as f:
        f.write(MAKE_COMPANIONS)
    (package / "models" / "mode_again.yaml").write_text(AGAIN, encoding="utf-8")
    with (package / "package.yaml").open("a", encoding="utf-8") as f:
        f.write(
            "  - python: steps.make_companions\n    reads: [persons, tours]\n    writes: [tours.companion]\n"
            "  - model: models/mode_again.yaml\n    as: mode_again\n"
        )
    return project


def in_blocks(project, out, n, at_once):
    plan = plan_of(project)
    assert not plan.problems, plan.problems
    blocks.run(RunRequest(project, quiet=True), plan, n, at_once, out=out)
    return load(out)


def assert_same_run(one, many):
    for table, key in (("persons", "person_id"), ("tours", "tour_id"), ("households", "household_id")):
        a, b = (run.view(table).sort(key) for run in (one, many))
        assert a.height and a.equals(b.select(a.columns)), table
    a, b = (run.log.choices().sort("model", "key").drop("run") for run in (one, many))
    assert a.height and a.equals(b)


@pytest.mark.slow
@pytest.mark.parametrize("at_once", [1, 2])  # the shared phase on one process, and on two that hold a share each
def test_what_is_read_of_a_friend_in_another_household_is_there_in_blocks(tmp_path, at_once):
    project = friends_project(tmp_path / "project")
    one = whole_run(project, tmp_path / "one")
    many = in_blocks(project, tmp_path / "many", 4, at_once)
    assert one.view("tours")["companion"].null_count() < 500
    assert_same_run(one, many)


MAKE_FRIENDS = """

def make_friends(step):
    persons = pl.Series(range(1, 1001, 7))
    held = step.table("persons")["person_id"]
    persons = persons.filter(persons.is_in(held.implode()))
    step.world.link("persons.friend", persons, 1001 - persons)
"""


def friends_by_a_step(path, late):
    """friends_project, where a step makes the friends: before the shared phase's prices, or in the blocks."""
    project = friends_project(path, friends="")
    package = project / "packages" / "work"
    with (package / "steps.py").open("a", encoding="utf-8") as f:
        f.write(MAKE_FRIENDS)
    step = "  - python: steps.make_friends\n    reads: [persons]\n    writes: [persons.friend]\n"
    before = "  - python: steps.make_tours\n" if late else "steps:\n"
    edit(package / "package.yaml", (before, step + before if late else before + step))
    return project


@pytest.mark.slow
def test_households_that_a_step_joins_before_the_blocks_go_to_one(tmp_path):
    project = friends_by_a_step(tmp_path / "project", late=False)
    assert_same_run(whole_run(project, tmp_path / "one"), in_blocks(project, tmp_path / "many", 4, 1))


@pytest.mark.slow
@pytest.mark.parametrize("late, at_once", [(True, 1), (False, 2)], ids=["in a block", "in one of two processes"])
def test_a_step_that_links_to_a_person_of_another_process_stops_the_run(tmp_path, late, at_once):
    """The households are dealt out by then, so what is read through the link would be empty."""
    project = friends_by_a_step(tmp_path / "project", late)
    says = (
        r"work\.make_friends sets persons\.friend of \d+ rows to persons that this process does not have, .*--blocks 1"
    )
    with pytest.raises(DataError, match=says):
        in_blocks(project, tmp_path / "many", 4, at_once)


@pytest.mark.slow
@pytest.mark.parametrize("at_once", [1, 2])
def test_links_that_join_nearly_every_household_stop_the_run_before_its_first_model(tmp_path, at_once):
    ring = "\n    world.link('persons.friend', persons['person_id'], persons['person_id'] % 1000 + 1)\n"
    # many times the households, as a small block may be as large as it likes
    project = friends_project(tmp_path / "project", friends=ring.replace("1000", "6000"))
    edit(project / "data.py", ("n = 1000", "n = 6000"), ("[1] * 600 + [2] * 400", "[1] * 3600 + [2] * 2400"))
    says = r"persons\.friend: these links join so many households .* one of the 4 blocks would hold 3,000 of the 3,000, .*--blocks 1"
    with pytest.raises(DataError, match=says):
        in_blocks(project, tmp_path / "many", 4, at_once)
    assert "workplace_location" not in "".join(
        f.read_text(encoding="utf-8") for f in (tmp_path / "many").rglob("run.log")
    )


def linked_world(friends, homes) -> World:
    """Persons 1, 2, ... of these households (None: of none), each with this friend (None: none)."""
    link = lambda name, to, **more: LinkDecl(name, "persons", to, **more)
    links = {
        k.id: k
        for k in (link("household", "households"), link("friend", "persons"), link("knows", "persons", many=True))
    }
    entities = {"households": EntityDecl("households", "hh"), "persons": EntityDecl("persons", "id")}
    world = World(Declarations(entities=entities, links=links))
    world.add("households", pl.DataFrame({"hh": sorted({h for h in homes if h is not None})}))
    ids = pl.Series(range(1, len(homes) + 1))
    world.add_rows("persons", pl.DataFrame({"id": ids}), {"household": homes, "friend": friends})
    return world


def test_households_are_in_the_group_of_every_one_they_are_joined_to():
    """10 to 20 to 30 by a person and by a link to many rows; 40 to a person of none; 50 to one that is not there."""
    world = linked_world([2, None, None, 5, None, 99, None], [10, 20, 30, 40, None, 50, 60])
    world.link("persons.knows", [3, 7], [2, 7])
    assert set(groups.joins(world)) == {"persons.friend", "persons.knows"}
    found = groups.find(world).leaders(np.array([10, 20, 30, 40, 50, 60, 70]))
    assert found.tolist() == [10, 10, 10, groups.NOBODY, 50, 60, 70]


@pytest.mark.parametrize("processes", [1, 2])
def test_the_shares_of_a_save_hold_what_their_links_lead_to(tmp_path, processes):
    """Also where the friend is of no household, and so in the first block of the save."""
    n = 240  # a person to a household, every tenth of none; each has the next for a friend, in groups of six
    whole = linked_world(
        [None if i % 6 == 0 else i + 1 for i in range(1, n + 1)], [None if i % 10 == 0 else i for i in range(1, n + 1)]
    )
    whole._groups = groups.find(whole)
    saves = [tmp_path / str(k) for k in range(processes)]
    whole.save(tmp_path / "whole")
    for k, save in enumerate(saves):
        part = World.load(tmp_path / "whole", whole.decl, slice=(k, processes))
        assert not groups.leading_out(part)
        part.save(save)
    each = 4 // processes
    parts = [World.load(saves[k // each], whole.decl, slice=(k, 4), saves=saves) for k in range(4)]
    assert not any(groups.leading_out(part) for part in parts)
    assert sum(part._rows["persons"].height > 0 for part in parts) > 1
    for table in ("households", "persons"):
        assert sorted(row for part in parts for row in map(str, part._rows[table].rows())) == sorted(
            map(str, whole._rows[table].rows())
        )


@pytest.mark.slow
def test_a_table_is_written_with_what_it_reads_of_a_friend_whatever_the_chunk(tmp_path):
    """The households are dealt out in chunks, and those that a link joins are in one."""
    far = "\n    world.link('persons.friend', persons['person_id'], 1001 - persons['person_id'])\n"
    cg = Project(ProjectDecl.load(friends_project(tmp_path / "project", friends=far)))
    columns = [("", "friend_seg"), ("", "admirers_zones"), ("friend_household", "friend.household")]
    found = []
    for chunk_mb in (100, 0.01):
        spec = {"table": "persons", "file": "persons", "columns": columns, "only": True}
        write_tables(cg, {"persons": spec}, tmp_path / str(chunk_mb), chunk_mb=chunk_mb)
        found.append(pl.read_parquet(tmp_path / str(chunk_mb) / "persons.parquet"))
    assert found[0]["friend_seg"].null_count() == 0
    assert found[0].sort(pl.all()).equals(found[1].sort(pl.all()))
