"""inputs: in project.yaml: which file fills which table, renames, links and adapters; draws and the sample."""

import contextlib
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.project import Project
from choicegraph.core.settings.extends import config_rows
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.steps.team import Team
from choicegraph.core.world.checks import check_needed
from choicegraph.core.world.inputs import keep_share, load_inputs
from choicegraph.core.world.store import World
from choicegraph.errors import DataError, SpecError
from choicegraph.rng import RandomStreams
from projects import rewrite

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [area]}
  households:
    key: household_id
    attrs: {income: , noise: {type: float, draw: {normal: noise}}, choice: }
    links: {home_zone: {to: zones}}
  persons:
    key: person_id
    attrs: [age]
    links: {household: {to: households, back: members}, work_zone: {to: zones, missing: ok}}
  alts: {key: alt_id, attrs: [name]}
"""
INPUTS = """
inputs:
  zones: {file: zones, rename: {TAZ: zone_id}}
  households:
    file: households
    rename: {HHID: household_id, TAZ: home_zone, INC: income}
  persons:
    file: persons
    rename: {PERID: person_id}
  alts: {file: alts.csv, comment: "#", number_rows: true}
"""
N = 200


STEPS = """package: base
steps:
  - python: steps.use
    reads: [persons.age, households.income, zones.area, persons.work_zone]
    writes: [households.choice]
  - python: steps.after
    reads: [households.choice]
    writes: [households.noise]
"""
STEPS_PY = "def use(step):\n    pass\n\n\ndef after(step):\n    pass\n"


def project(tmp_path, inputs=INPUTS, more="", steps=STEPS):
    (tmp_path / "packages" / "base").mkdir(parents=True, exist_ok=True)
    (tmp_path / "packages" / "base" / "entities.yaml").write_text(ENTITIES)
    (tmp_path / "packages" / "base" / "package.yaml").write_text(steps)
    (tmp_path / "packages" / "base" / "steps.py").write_text(STEPS_PY)
    (tmp_path / "project.yaml").write_text(f"run: [base]\nseed: 3\n{inputs}{more}")
    folder = tmp_path / "inputs"
    folder.mkdir(exist_ok=True)
    pl.DataFrame({"TAZ": [1, 2, 3], "area": [1.0, 2.0, 3.0], "extra": [0, 0, 0]}).write_csv(folder / "zones.csv")
    hh = pl.DataFrame({"HHID": np.arange(1, N + 1), "TAZ": 1 + np.arange(N) % 3, "INC": np.arange(N) * 10.0})
    hh.write_parquet(folder / "households.parquet")
    n = 2 * N
    per = pl.DataFrame({"PERID": np.arange(1, n + 1), "household_id": 1 + np.arange(n) % N, "age": np.arange(n) % 90})
    per = per.with_columns(work_zone=pl.when(pl.col("age") > 20).then(1 + pl.col("PERID") % 3))
    per.write_csv(folder / "persons.csv")
    (folder / "alts.csv").write_text("# alternatives\nname\nstay\ngo\n")
    return tmp_path


def rows(cg, name):
    return cg.world._rows[name]


def test_tables_links_renames_draws_and_numbered_rows(tmp_path):
    cg = choicegraph.open(project(tmp_path))
    hh, per = rows(cg, "households"), rows(cg, "persons")
    assert hh.height == N and hh["household_id"].to_list()[:2] == [1, 2]
    assert hh["income"].to_list()[:3] == [0.0, 10.0, 20.0] and hh["home_zone"].to_list()[:4] == [1, 2, 3, 1]
    assert hh["choice"].null_count() == N  # a column the input lacks starts empty
    assert abs(hh["noise"].mean()) < 0.3 and 0.7 < hh["noise"].std() < 1.3
    assert per["household"].to_list()[:3] == [1, 2, 3]
    assert per["work_zone"].null_count() == (per["age"] <= 20).sum()  # a null leaves the link unset
    assert rows(cg, "zones").columns == ["zone_id", "area"]  # `extra` is not declared, so it is left out
    assert rows(cg, "alts")["alt_id"].to_list() == [0, 1] and rows(cg, "alts")["name"].to_list() == ["stay", "go"]
    (tmp_path / "inputs" / "alts.csv").write_text("alt_id,name\n3,stay\n5,go\n")  # a file with its own key keeps it
    assert rows(choicegraph.open(tmp_path), "alts")["alt_id"].to_list() == [3, 5]


def test_a_sample_of_households_takes_its_persons_along(tmp_path):
    cg = choicegraph.open(project(tmp_path), sample=20)
    hh, per = rows(cg, "households"), rows(cg, "persons")
    assert hh.height == 20 and per.height == 40
    assert set(per["household"].to_list()) == set(hh["household_id"].to_list())
    assert cg.sample_rate("persons") == 0.1
    again = choicegraph.open(tmp_path, sample=20)
    assert rows(again, "households")["household_id"].to_list() == hh["household_id"].to_list()


def test_a_sample_follows_links_all_the_way_down(tmp_path):
    """Bikes belong to a person, and tyres to a bike: neither says its household."""
    project(tmp_path, INPUTS + "  bikes: {file: bikes.csv}\n  tyres: {file: tyres.csv}\n")
    more = """  bikes: {key: bike_id, attrs: [age], links: {person: {to: persons}}}
  tyres: {key: tyre_id, attrs: [age], links: {bike: {to: bikes}}}
"""
    (tmp_path / "packages" / "base" / "entities.yaml").write_text(ENTITIES + more)
    ids = np.arange(1, 2 * N + 1)
    pl.DataFrame({"bike_id": ids, "person": ids[::-1]}).write_csv(tmp_path / "inputs" / "bikes.csv")
    pl.DataFrame({"tyre_id": ids, "bike": ids[::-1]}).write_csv(tmp_path / "inputs" / "tyres.csv")
    cg = choicegraph.open(tmp_path, sample=20)
    persons = set(rows(cg, "persons")["person_id"].to_list())
    assert len(persons) == 40 and set(rows(cg, "bikes")["person"].to_list()) == persons
    assert set(rows(cg, "tyres")["tyre_id"].to_list()) == persons  # twice the other way round
    assert rows(choicegraph.open(tmp_path), "tyres").height == 2 * N
    with (tmp_path / "inputs" / "tyres.csv").open("a") as f:
        f.write("9999,7777\n")  # a bike that was never there
    with pytest.raises(DataError, match=r"tyres.bike: 1 row points to bikes that don't exist \(7777\)"):
        choicegraph.open(tmp_path, sample=20)


def blank(root, ids):
    """The project with persons whose household the file leaves empty: its entities.yaml."""
    file = project(root) / "inputs" / "persons.csv"
    pl.read_csv(file).with_columns(
        pl.when(~pl.col("PERID").is_in(ids)).then("household_id").alias("household_id")
    ).write_csv(file)
    return root / "packages" / "base" / "entities.yaml"


@pytest.mark.parametrize("ids", [[5, 7], range(1, 2 * N + 1)], ids=["two", "all"])
def test_a_person_with_no_household_stops_the_run_unless_the_link_may_be_empty(tmp_path, ids):
    entities = blank(tmp_path, ids)
    said = rf"persons.household: {len(ids)} rows with no value, e.g. person_id {ids[0]}, .*missing: ok at the link in entities.yaml"
    with pytest.raises(DataError, match=said):
        choicegraph.open(tmp_path)
    with pytest.raises(DataError, match=r"persons.household: .* with no value"):
        each_process(tmp_path)
    entities.write_text(ENTITIES.replace("back: members}", "back: members, missing: ok}"))
    assert rows(choicegraph.open(tmp_path), "persons")["household"].null_count() == len(ids)


@pytest.mark.parametrize("stops", [True, False], ids=["one", "all"])
def test_a_link_that_no_row_has_is_left_for_a_step_to_fill(tmp_path, stops):
    persons = project(tmp_path, steps=STEPS.replace(", persons.work_zone", "")) / "inputs" / "persons.csv"
    entities = tmp_path / "packages" / "base" / "entities.yaml"
    zone = pl.when(pl.col("PERID") != 5).then(1) if stops else pl.lit(None, pl.Int64)
    pl.read_csv(persons).with_columns(work_zone=zone).write_csv(persons)
    entities.write_text(ENTITIES.replace("work_zone: {to: zones, missing: ok}", "work_zone: {to: zones}"))
    if stops:
        with pytest.raises(DataError, match=r"persons.work_zone: 1 row with no value, e.g. person_id 5; fill it in"):
            choicegraph.open(tmp_path)
    else:
        assert rows(choicegraph.open(tmp_path), "persons")["work_zone"].null_count() == 2 * N


@pytest.mark.parametrize("link", ["{to: zones, missing: no}", "{to: zones, many: true, missing: ok}"])
def test_missing_takes_ok_and_goes_with_a_link_to_one_row(tmp_path, link):
    project(tmp_path)
    entities = tmp_path / "packages" / "base" / "entities.yaml"
    entities.write_text(ENTITIES.replace("{to: zones, missing: ok}", link))
    with pytest.raises(SpecError, match="missing: "):
        choicegraph.open(tmp_path)


def with_two_links(root, riders):
    """The project with a table of lifts, driven by persons 1, 2, ..., and one of visits between the households of both."""
    project(root, INPUTS + "  lifts: {file: lifts.csv}\n  visits: {file: visits.csv}\n")
    more = """  lifts: {key: lift_id, links: {driver: {to: persons, missing: ok}, rider: {to: persons, missing: ok}}}
  visits: {key: visit_id, links: {host: {to: households}, guest: {to: households, missing: ok}}}
"""
    (root / "packages" / "base" / "entities.yaml").write_text(ENTITIES + more)
    lifts = pl.DataFrame({"lift_id": range(1, len(riders) + 1), "driver": range(1, len(riders) + 1), "rider": riders})
    lifts.write_csv(root / "inputs" / "lifts.csv")
    visits = lifts.rename({"lift_id": "visit_id", "driver": "host", "rider": "guest"})
    visits.with_columns(guest=(pl.col("guest") - 1) % N + 1).write_csv(root / "inputs" / "visits.csv")


def shares(root, sample=None):
    """What each of three processes that share the households loads."""
    decl = ProjectDecl.load(root)
    for rank in range(3):
        world = World(decl.declarations(None), streams=RandomStreams(decl.seed))
        world._slice = rank, 3
        keep_share(world, load_inputs(world, decl.inputs, decl.root, {**decl.options, "sample": sample}))
        yield world


@pytest.mark.parametrize("sample", [None, 40, [4, 9, 15]])
def test_the_shares_of_the_households_are_the_tables_of_one_piece(tmp_path, sample):
    """Also a table that links to two persons, when those are of one household or one of them is not in the sample."""
    riders = [None, *(driver + N for driver in range(2, N + 1))]  # none, and another person of the household
    if sample == [4, 9, 15]:
        riders[3], riders[4] = 5, 4
    with_two_links(tmp_path, riders)
    one, parts = choicegraph.open(tmp_path, sample=sample), list(shares(tmp_path, sample))
    for table in ("households", "persons", "lifts", "visits"):
        found = [row for world in parts for row in world._rows[table].rows()]
        assert len(found) > 0 and sorted(found) == sorted(rows(one, table).rows()), table
    assert all(world._rows["zones"].height == 3 for world in parts)


@pytest.mark.parametrize("persons", ["file", "data"])
def test_a_sample_holds_every_member_of_its_households(tmp_path, persons):
    """Also one whose other link leads to a household or a person that the sample leaves out: that link is unset."""
    inputs = project(tmp_path) / "inputs"
    more = "{household: {to: households, back: members}, parents: {to: households, missing: ok}, friend: {to: persons, missing: ok}, "
    entities = tmp_path / "packages" / "base" / "entities.yaml"
    entities.write_text(ENTITIES.replace("{household: {to: households, back: members}, ", more))
    table = pl.read_csv(inputs / "persons.csv")  # persons i and N + i live in household i
    parents = table["PERID"].replace_strict({4: 50, N + 4: 9}, default=None)
    friend = table["PERID"].replace_strict({9: 4, N + 9: 77}, default=None)
    table.with_columns(parents=parents, friend=friend).write_csv(inputs / "persons.csv")
    if persons == "data":
        entry = "  persons:\n    file: persons\n    rename: {PERID: person_id}\n"
        project_yaml = tmp_path / "project.yaml"
        project_yaml.write_text(project_yaml.read_text().replace(entry, "") + "data: data.py:build\n")
        (tmp_path / "data.py").write_text(
            f"import polars as pl\n\n\ndef build(world, **_):\n    df = pl.read_csv({str(inputs / 'persons.csv')!r})\n"
            "    links = {k: df[c] for k, c in {'household': 'household_id', 'parents': 'parents', 'friend': 'friend'}.items()}\n"
            "    world.add_rows('persons', df.select('age', person_id='PERID'), links)\n"
        )
    held = rows(choicegraph.open(tmp_path, sample=[4, 9]), "persons").sort("person_id")
    assert held.select("person_id", "household", "parents", "friend").rows() == [
        *[(4, 4, None, None), (9, 9, None, 4), (N + 4, 4, 9, None), (N + 9, 9, None, None)]
    ]


@pytest.mark.parametrize("driver", ["", ", driver: {to: persons}"])
@pytest.mark.parametrize("sample", [None, [4, 9]])
def test_a_person_whose_car_an_adapter_leaves_out_goes_with_it(tmp_path, sample, driver):
    """A car that only the sample leaves out is unset. Also when the cars link to persons, who are loaded after them."""
    cars = "  cars: {file: cars.csv, python: 'adapters.py:new'}\n"
    inputs = project(tmp_path, INPUTS.replace("  persons:\n", f"{cars}  persons:\n")) / "inputs"
    (tmp_path / "adapters.py").write_text("def new(world, table):\n    return table.filter(table['year'] > 2000)\n")
    link = "{household: {to: households, back: members}, car: {to: cars, missing: ok}, "
    more = f"  cars: {{key: car_id, attrs: [year], links: {{owner: {{to: households}}{driver}}}}}\n"
    entities = tmp_path / "packages" / "base" / "entities.yaml"
    entities.write_text(ENTITIES.replace("{household: {to: households, back: members}, ", link) + more)
    persons = pl.read_csv(inputs / "persons.csv")  # persons i and N + i live in household i, which owns car i
    car = persons["PERID"].replace_strict({4: 4, N + 4: 50, 9: 9}, default=None)
    persons.with_columns(car=car).write_csv(inputs / "persons.csv")
    ids = pl.Series("car_id", range(1, N + 1))
    columns = {"owner": ids, "driver": ids, "year": 2000 + ids % 9}  # car 9 is too old
    pl.DataFrame({"car_id": ids, **columns}).write_csv(inputs / "cars.csv")
    held = rows(choicegraph.open(tmp_path, sample=sample), "persons").drop("age").sort("person_id")
    found = held.filter(pl.col("household").is_in([4, 9])).select("person_id", "car").rows()
    assert found == [(4, 4), (N + 4, None if sample else 50), (N + 9, None)]
    if not sample:  # the car of a household that another process holds
        assert_shares_hold_what_links_lead_to(each_process(tmp_path, joined=True), "persons", "car", "cars")
    parts = pl.concat([rows(part, "persons").drop("age") for part in each_process(tmp_path, not sample, sample=sample)])
    assert parts.sort("person_id").equals(held)


@pytest.mark.parametrize("by", ["data:", "a file"])
@pytest.mark.parametrize("sample", [None, [4, 9]])
def test_a_link_to_a_row_that_an_adapter_leaves_out_is_reported_where_the_person_stays(tmp_path, sample, by):
    """The cars go after the persons are there: a data: function makes them, or their file is listed first."""
    cars, persons = "  cars: {file: cars.csv, python: 'adapters.py:new'}\n", "  persons:\n    file: persons\n"
    people = INPUTS[INPUTS.index(persons) :].partition("  alts:")[0]
    data = "\ndata: adapters.py:people\n" if by == "data:" else ""
    inputs = (
        project(tmp_path, INPUTS.replace(people, "" if data else people + cars) + (cars if data else ""), data)
        / "inputs"
    )
    (tmp_path / "adapters.py").write_text(
        "import polars as pl\n\n\n"
        "def new(world, table):\n    return table.filter(table['car_id'] != 9)\n\n\n"
        "def people(world, **_):\n"
        "    world.add_rows('persons', pl.DataFrame({'person_id': [1, 2, 3]}), {'household': [4, 9, 9], 'car': [50, 9, 4]})\n"
    )
    link = "{household: {to: households, back: members}, car: {to: cars, missing: ok}, "
    more = "  cars: {key: car_id, links: {owner: {to: households}}}\n"
    entities = tmp_path / "packages" / "base" / "entities.yaml"
    entities.write_text(ENTITIES.replace("{household: {to: households, back: members}, ", link) + more)
    ids = pl.Series("car_id", range(1, N + 1))
    pl.DataFrame({"car_id": ids, "owner": ids}).write_csv(inputs / "cars.csv")
    persons = pl.DataFrame({"PERID": [1, 2, 3], "household": [4, 9, 9], "car": [50, 9, 4], "age": [1, 2, 3]})
    persons.write_csv(inputs / "persons.csv")
    with pytest.raises(
        DataError, match=r"persons\.car: 1 row points to cars that don't exist \(9\), e\.g\. person_id 2"
    ):
        choicegraph.open(tmp_path, sample=sample)


def test_a_row_without_its_first_link_is_in_the_share_that_its_other_link_leads_to(tmp_path):
    """A lift with no driver is in the process that holds its rider, once."""
    with_two_links(tmp_path, range(2 * N, N, -1))
    lifts = tmp_path / "inputs" / "lifts.csv"
    pl.read_csv(lifts).with_columns(driver=pl.lit(None, pl.Int64)).write_csv(lifts)
    visits = tmp_path / "inputs" / "visits.csv"
    pl.read_csv(visits).with_columns(host="guest").write_csv(visits)
    parts = list(shares(tmp_path))
    assert sorted(x for world in parts for x in world._rows["lifts"]["lift_id"]) == list(range(1, N + 1))
    for world in parts:
        assert set(world._rows["lifts"]["rider"]) <= set(world._rows["persons"]["person_id"])


class OneOf(Team):
    """One of the processes that share the households, which hears nothing of the others, but whether a row of any of them
    leads to one of another (joined)."""

    def __init__(self, rank, size, joined=False):
        self.rank, self.size, self.joined = rank, size, joined

    def gather(self, what, value):
        return [self.joined if what == "links between households" else value]


def each_process(root, joined=False, **options):
    """The project as each of three processes that share the households opens it."""
    return [Project(ProjectDecl.load(root), None, options, team=OneOf(rank, 3, joined)) for rank in range(3)]


def assert_shares_hold_what_links_lead_to(parts, table, link, target):
    """Every row is in one process, with its links, and so is the row that each of its links leads to."""
    key = parts[0].declarations.entities[target].key
    for part in parts:
        held = rows(part, table)
        assert set(held[link].drop_nulls()) <= set(rows(part, target)[key])
    one = choicegraph.open(parts[0].decl.root)
    for name in {table, target, "households", "persons"}:
        every = [row for part in parts for row in rows(part, name).rows()]
        assert sorted(every, key=str) == sorted(rows(one, name).rows(), key=str), name


def test_a_key_that_a_file_has_twice_stops_every_process_as_the_tables_load(tmp_path):
    """Also one that holds the household of neither row."""
    root = project(tmp_path)
    file = root / "inputs" / "persons.csv"
    pl.read_csv(file).with_columns(pl.col("PERID").replace(400, 2)).write_csv(file)  # of households 200 and 2
    for team in (Team(), *(OneOf(rank, 3) for rank in range(3))):
        with pytest.raises(DataError, match="^persons: key 'person_id' has duplicates"):
            Project(ProjectDecl.load(root), team=team)


@pytest.mark.parametrize("table, link", [("lifts", "rider"), ("visits", "guest")])
def test_two_households_that_a_row_joins_are_in_one_process(tmp_path, table, link):
    """Their keyed draws would put them in two, and what the row's other link leads to would be missing."""
    with_two_links(tmp_path, [2, 3, 4, 5, 6])
    other = "visits" if table == "lifts" else "lifts"
    settings = tmp_path / "project.yaml"
    settings.write_text(settings.read_text().replace(f"  {other}: {{file: {other}.csv}}\n", ""))
    one = rows(choicegraph.open(tmp_path), table)
    assert one.height == 5 and one[link].null_count() == 0
    target = "persons" if table == "lifts" else "households"
    parts = each_process(tmp_path, joined=True)
    assert_shares_hold_what_links_lead_to(parts, table, link, target)
    assert sorted(rows(part, table).height for part in parts) == [0, 0, 5]  # each joins the next to the one before


@pytest.mark.parametrize("own", [False, True])
def test_two_households_that_a_row_of_a_data_function_joins_are_in_one_process(tmp_path, own):
    """Also by a link from a table to itself."""
    project(tmp_path, more="data: data.py:build\n")
    link = "bikes.same_as" if own else "bikes.lender"
    more = "  bikes: {key: bike_id, links: {person: {to: persons}, lender: {to: persons}, same_as: {to: bikes}}}\n"
    (tmp_path / "packages" / "base" / "entities.yaml").write_text(ENTITIES + more)
    (tmp_path / "data.py").write_text(
        "import polars as pl\n\n\ndef build(world, **_):\n"
        f"    ids = pl.Series('bike_id', range(1, {N}))\n"  # of households 1, 2, ...: each odd one with the one after it
        f"    links = {{'person': ids, '{link[6:]}': ids + ids % 2 - ids // {N - 1}}}\n"
        "    world.add_rows('bikes', pl.DataFrame([ids]), links)\n"
    )
    assert rows(choicegraph.open(tmp_path), "bikes").height == N - 1
    parts = each_process(tmp_path, joined=True)
    assert_shares_hold_what_links_lead_to(parts, "bikes", link[6:], "bikes" if own else "persons")


BIKES = """import polars as pl


def build(world, last={last}, **_):
    ids = pl.Series(range(1, {n} + 1))
    if "persons" not in world._rows:
        world.add_rows("persons", pl.DataFrame({{"person_id": ids, "age": 30}}), {{"household": (ids - 1) % {N} + 1}})
    world.add_rows("bikes", pl.DataFrame({{"bike_id": ids}}), {{"person": ids.replace({n}, last)}})
"""


@pytest.mark.parametrize("sample", [None, 20, "[4, 9]"])
@pytest.mark.parametrize("persons", ["file", "data"])
def test_what_a_data_function_adds_to_the_households_of_a_file_is_of_those_the_run_holds(tmp_path, persons, sample):
    """It makes a bike for everyone, and in one of the two the persons too, and knows of no sample and no process."""
    entries = (
        INPUTS
        if persons == "file"
        else INPUTS.replace("  persons:\n    file: persons\n    rename: {PERID: person_id}\n", "")
    )
    project(tmp_path, entries, "data: data.py:build\n")
    more = "  bikes: {key: bike_id, attrs: [], links: {person: {to: persons}}}\n"
    (tmp_path / "packages" / "base" / "entities.yaml").write_text(ENTITIES + more)
    (tmp_path / "data.py").write_text(BIKES.format(N=N, n=2 * N, last=2 * N))
    one = choicegraph.open(tmp_path, sample=sample)
    held = rows(one, "households")["household_id"].to_list()
    assert sorted(rows(one, "persons")["household"].to_list()) == sorted(2 * held)
    assert set(rows(one, "bikes")["person"]) == set(rows(one, "persons")["person_id"])
    parts = each_process(tmp_path, sample=sample)
    for table in ("households", "persons", "bikes"):
        found = [row for part in parts for row in rows(part, table).rows()]
        assert found and sorted(found, key=str) == sorted(rows(one, table).rows(), key=str), table
    (tmp_path / "data.py").write_text(BIKES.format(N=N, n=2 * N, last=7777))  # a person that was never there
    for opened in (choicegraph.open, each_process):
        with pytest.raises(DataError, match=r"bikes.person: 1 row points to persons that don't exist \(7777\)"):
            opened(tmp_path, sample=sample)


FROM_FILES = """import polars as pl


def build(world, **_):
    for table in {tables}:
        df = pl.read_csv({folder!r} + "/" + table + ".csv").rename({{"PERID": "person_id"}}, strict=False)
        if {own} and world._slice is not None and "driver" in df.columns:
            df = df.filter(pl.col("driver").is_in(world._rows["persons"]["person_id"].implode()))
        if table == "persons":
            df = df.rename({{"household_id": "household"}})
        entity = world.decl.entities[table]
        links = {{link.name: df[link.name] for link in world.decl.one_links(table) if link.name in df.columns}}
        world.add_rows(table, df.select(c for c in df.columns if c in entity.columns), links)
"""


@pytest.mark.parametrize("made", ["nothing", "lifts", "its own lifts", "everything"])
def test_a_row_goes_when_a_link_of_it_leads_out_of_the_sample(tmp_path, made):
    """A lift needs its driver and its rider, whether a file or a data: function makes it, for everyone or for the persons
    that the process holds. A lift with no rider takes no other with it, and leaves none with an empty rider."""
    with_two_links(tmp_path, [{9: 50}.get(driver, N + driver) for driver in range(1, N + 1)])
    inputs = tmp_path / "inputs"
    pl.read_parquet(inputs / "households.parquet").select(household_id="HHID").write_csv(inputs / "households.csv")
    if made != "nothing":
        tables = ["households", "persons", "lifts", "visits"][0 if made == "everything" else 2 :]
        entries = INPUTS.split("  households:")[0] if made == "everything" else INPUTS
        (tmp_path / "project.yaml").write_text(f"run: [base]\nseed: 3\n{entries}data: data.py:build\n")
        own = made == "its own lifts"
        (tmp_path / "data.py").write_text(FROM_FILES.format(tables=tables, folder=str(inputs), own=own))

    def held(table):
        one = sorted(rows(choicegraph.open(tmp_path, sample=[4, 9, 15]), table).rows())
        found = [rows(part, table).rows() for part in each_process(tmp_path, sample=[4, 9, 15])]
        assert sum(map(bool, found)) > 1 and sorted(sum(found, [])) == one
        return one

    assert held("lifts") == [(4, 4, N + 4), (15, 15, N + 15)] and held("visits") == [(4, 4, 4), (15, 15, 15)]
    for table, key, link in [("lifts", "lift_id", "rider"), ("visits", "visit_id", "guest")]:
        file = inputs / f"{table}.csv"
        pl.read_csv(file).with_columns(pl.when(pl.col(key) != 15).then(link).alias(link)).write_csv(file)
        assert held(table) == [(4, 4, N + 4 if table == "lifts" else 4), (15, 15, None)]


LODGERS = """import polars as pl


def build(world, **_):
    homes = {homes}
    keys = world.new_keys("persons", len(homes))
    world.add_rows("persons", pl.DataFrame({{"person_id": keys, "age": 30}}), {{"household": homes}})
"""


@pytest.mark.parametrize("sample", [None, 20])
def test_new_persons_that_a_data_function_numbers_have_the_keys_of_a_run_in_one_piece(tmp_path, sample):
    """They count on from the last person of the file, not from the last one that the process holds."""
    project(tmp_path, more="data: data.py:build\n")
    (tmp_path / "data.py").write_text(LODGERS.format(homes=f"range(10, {N} + 1, 10)"))
    one = rows(choicegraph.open(tmp_path, sample=sample), "persons")
    parts = [rows(part, "persons") for part in each_process(tmp_path, sample=sample)]
    assert one["person_id"].n_unique() == one.height > (0 if sample else 2 * N)
    assert pl.concat(parts).sort("person_id").equals(one.sort("person_id"))


def test_new_persons_that_each_process_numbers_for_its_own_households_are_an_error(tmp_path):
    """The first lodger of each has one key; the rows of no process hold two of them, so nothing else would say so."""
    project(tmp_path, more="data: data.py:build\n")
    (tmp_path / "data.py").write_text(LODGERS.format(homes="world.snapshot().raw('households')['household_id'][::10]"))
    assert rows(choicegraph.open(tmp_path), "persons").height == 2 * N + N // 10
    said: dict[str, list] = {}

    class Heard(OneOf):
        def gather(self, what, value):
            said.setdefault(what, []).append(value)
            return said[what]

    says = (
        rf"^data: data.py:build gives new persons of two processes one person_id, in \d+ rows, e\.g\. {2 * N + 1}, .*"
    )
    with pytest.raises(DataError, match=says + r"10\*\*9 \+ household_id.* --blocks 1$"):
        for rank in range(2):
            Project(ProjectDecl.load(tmp_path), None, {}, team=Heard(rank, 2))


@pytest.mark.parametrize("sample", [None, 20])
def test_a_person_whose_household_is_not_in_the_file_is_an_error(tmp_path, sample):
    households = project(tmp_path) / "inputs" / "households.parquet"
    rewrite(households, lambda df: df.head(N // 2))  # a file cut short
    says = rf"persons.household: {N} rows point to households that don't exist \(101, 102"
    with pytest.raises(DataError, match=says):
        choicegraph.open(tmp_path, sample=sample)


def test_rows_an_adapter_drops_take_the_rows_that_link_to_them(tmp_path):
    adapters = "def few(world, df):\n    return df.head(50)\n"
    inputs = INPUTS.replace("INC: income}\n", "INC: income}\n    python: adapters.py:few\n")
    (tmp_path / "adapters.py").write_text(adapters)
    cg = choicegraph.open(project(tmp_path, inputs))
    assert rows(cg, "households").height == 50 and rows(cg, "persons").height == 100
    persons = tmp_path / "inputs" / "persons.csv"
    persons.write_text(persons.read_text() + "9999,7777,30,1\n")  # a household that was never there
    with pytest.raises(DataError, match=r"1 row points to households that don't exist \(7777\)"):
        choicegraph.open(tmp_path)


@pytest.mark.parametrize("sample", [None, 20, [4, 9]])
def test_ids_held_as_floats_are_the_whole_numbers_they_are(tmp_path, sample):
    """pandas writes a column of ids with one missing as 1.0, 2.0: in one file, the other or both."""
    inputs = project(tmp_path) / "inputs"
    households, persons = inputs / "households.parquet", inputs / "persons.parquet"
    pl.read_csv(inputs / "persons.csv").with_columns(
        household_id=pl.col("household_id").replace(7, None)
    ).write_parquet(persons)
    (inputs / "persons.csv").unlink()
    entities = tmp_path / "packages" / "base" / "entities.yaml"
    entities.write_text(
        ENTITIES.replace("{to: households, back: members}", "{to: households, back: members, missing: ok}")
    )
    cg = choicegraph.open(tmp_path, sample=sample)
    was = {name: rows(cg, name) for name in ("households", "persons")}
    as_floats = {
        persons: lambda df: df.with_columns(pl.col("PERID", "household_id").cast(pl.Float64).fill_null(float("nan"))),
        households: lambda df: df.with_columns(pl.col("HHID", "TAZ").cast(pl.Float64)),
    }
    for file, change in as_floats.items():
        rewrite(file, change)
        now = choicegraph.open(tmp_path, sample=sample)
        assert all(rows(now, name).equals(table) for name, table in was.items())
    rewrite(persons, lambda df: df.with_columns(pl.col("household_id").replace(9.0, 9.5)))
    with pytest.raises(DataError, match=r"inputs.persons: household_id has 9.5 \(2 of its rows\); an id is"):
        choicegraph.open(tmp_path, sample=sample)
    frame = pl.DataFrame({"household_id": [4.0, 5.0, 9.0]})  # as an adapter of data: hands them in
    assert cg.world.sample("households", frame, [4, 9])["household_id"].to_list() == [4.0, 9.0]


@pytest.mark.parametrize("sample, households", [(None, 200), (20, 20), ([4, 9], 2)])
def test_a_sample_of_households_whose_ids_an_adapter_makes_of_texts(tmp_path, sample, households):
    entries = INPUTS
    for file in ("    file: households\n", "    file: persons\n"):
        entries = entries.replace(file, file + '    python: "adapters.py:ids"\n')
    inputs = project(tmp_path, entries) / "inputs"
    (tmp_path / "adapters.py").write_text(
        "import polars as pl\n\n\ndef ids(world, table):\n"
        '    return table.with_columns(pl.col("household_id").str.strip_prefix("H").cast(pl.Int64))\n'
    )
    as_text = lambda column: pl.format("H{}", pl.col(column)).alias(column)
    rewrite(inputs / "households.parquet", lambda df: df.with_columns(as_text("HHID")))
    pl.read_csv(inputs / "persons.csv").with_columns(as_text("household_id")).write_csv(inputs / "persons.csv")
    cg = choicegraph.open(tmp_path, sample=sample)
    assert (rows(cg, "households").height, rows(cg, "persons").height) == (households, 2 * households)


def test_a_sample_is_a_key_of_project_yaml_and_may_be_a_file_of_ids(tmp_path):
    project(tmp_path, more="sample: 10%\n")
    drawn = rows(choicegraph.open(tmp_path), "households")["household_id"].to_list()
    assert 0 < len(drawn) < N / 4
    assert rows(choicegraph.open(tmp_path, sample="all"), "households").height == N  # the run's own word wins
    pl.DataFrame({"household_id": [4, 9]}).write_csv(tmp_path / "inputs" / "mine.csv")
    project(tmp_path, more="sample: mine.csv\n")
    cg = choicegraph.open(tmp_path)
    assert rows(cg, "households")["household_id"].to_list() == [4, 9] and rows(cg, "persons").height == 4
    pl.DataFrame({"id": [4]}).write_csv(tmp_path / "inputs" / "mine.csv")
    with pytest.raises(DataError, match="mine.csv has no column 'household_id'; it has id"):
        choicegraph.open(tmp_path)


def with_data(root, takes, sample):
    """The project with its households and persons from a data: function."""
    project(root, INPUTS.split("  households:")[0], "data: data.py:build\nsample: mine.csv\n")
    (root / "data.py").write_text(
        f"import polars as pl\n\n\ndef build(world, {takes}**_):\n"
        '    table = pl.DataFrame({"household_id": range(1, 11), "income": 1.0})\n'
        f'    world.add_rows("households", world.sample("households", table, {sample}))\n'
    )


@pytest.mark.parametrize("data", [False, True])
def test_a_file_of_ids_may_hold_them_as_floats_with_a_gap(tmp_path, data):
    """As pandas writes a list with a blank in it."""
    if data:
        with_data(tmp_path, "", "None")
    else:
        project(tmp_path, more="sample: mine.csv\n")
    pl.DataFrame({"household_id": [9.0, None, 4.0]}).write_csv(tmp_path / "inputs" / "mine.csv")
    assert rows(choicegraph.open(tmp_path), "households")["household_id"].to_list() == [4, 9]
    pl.DataFrame({"household_id": [9.0, 4.5]}).write_csv(tmp_path / "inputs" / "mine.csv")
    with pytest.raises(DataError, match=r"sample: .*mine.csv: household_id has 4.5 .*; an id is a whole number"):
        choicegraph.open(tmp_path)


def test_a_data_function_that_draws_by_itself_gets_the_ids_that_the_file_lists(tmp_path):
    with_data(tmp_path, "sample=None, ", "sample")
    pl.DataFrame({"household_id": [9, 4]}).write_csv(tmp_path / "inputs" / "mine.csv")
    assert rows(choicegraph.open(tmp_path), "households")["household_id"].to_list() == [4, 9]
    assert rows(choicegraph.open(tmp_path, sample=3), "households").height == 3
    assert rows(choicegraph.open(tmp_path, sample="all"), "households").height == 10


def test_the_files_may_be_in_another_folder(tmp_path):
    project(tmp_path)
    (tmp_path / "inputs").rename(tmp_path / "elsewhere")
    assert rows(choicegraph.open(tmp_path, inputs_dir=str(tmp_path / "elsewhere")), "households").height == N


@pytest.mark.parametrize(
    "key, says",
    [("sample: 5", "set once, at the top of project.yaml"), ("draw: {noise: {normal: n}}", "in entities.yaml")],
)
def test_keys_that_moved_say_where(tmp_path, key, says):
    bad = INPUTS.replace("    file: households\n", f"    file: households\n    {key}\n")
    with pytest.raises(SpecError, match=says):
        choicegraph.open(project(tmp_path, bad))


def test_a_draw_does_not_depend_on_the_sample(tmp_path):
    whole = rows(choicegraph.open(project(tmp_path)), "households")
    some = rows(choicegraph.open(tmp_path, sample=20), "households")
    both = some.join(whole, on="household_id", suffix="_all")
    assert both["noise"].to_list() == both["noise_all"].to_list()


def test_an_adapter_makes_the_table(tmp_path):
    adapted = INPUTS.replace(
        "    rename: {PERID: person_id}\n",
        '    rename: {PERID: person_id}\n    python: adapters.py:adults\n    args: {above: "{limit}"}\n',
    )
    project(tmp_path, adapted, "options: {limit: 30}\n")
    (tmp_path / "adapters.py").write_text(
        "def adults(world, table, above, project):\n"
        "    assert (project / 'project.yaml').exists()\n"
        "    return table.filter(table['age'] > above)\n"
    )
    cg = choicegraph.open(tmp_path)
    assert rows(cg, "persons")["age"].min() == 31
    assert set(rows(cg, "persons")["household"].to_list()) <= set(rows(cg, "households")["household_id"].to_list())


ADAPTED = INPUTS.replace(
    "    rename: {PERID: person_id}\n",
    "    rename: {PERID: person_id}\n    python: adapters.py:adults\n    args: {above: 30, below: 80}\n",
)


@pytest.fixture
def child(tmp_path):
    """A project that extends one whose persons go through an adapter, and reads that one's files."""
    parent = project(tmp_path / "parent", ADAPTED)
    (parent / "adapters.py").write_text(
        "def adults(world, table, above, below):\n    return table.filter(table['age'].is_between(above + 1, below))\n"
    )
    out = tmp_path / "child"
    (out / "scenarios").mkdir(parents=True)
    (out / "local.yaml").write_text("inputs_dir: ../parent/inputs\n")

    def write(inputs: str = "", scenario: str = "") -> Path:
        (out / "project.yaml").write_text(f"extends: ../parent\n{inputs}")
        (out / "scenarios" / "later.yaml").write_text(scenario or "description: nothing changes\n")
        return out

    return write


def test_a_project_and_a_scenario_change_only_the_keys_they_name(child):
    """A file alone keeps the parent's renames and adapter, a mapping in an entry merges too, and null takes a key or a
    table out."""
    root = child(
        "inputs: {zones: zones_2030, persons: {args: {above: 50}}, alts: {number_rows: null}}\n",
        "inputs: {persons: {file: persons_2030, args: {below: null, above: 60}}, alts: null}\n",
    )
    files = root.parent / "parent" / "inputs"
    pl.read_csv(files / "zones.csv").with_columns(pl.lit(9.0).alias("area")).write_csv(files / "zones_2030.csv")
    pl.read_csv(files / "persons.csv").with_columns(pl.col("age") + 1).write_csv(files / "persons_2030.csv")
    base, later = (ProjectDecl.load(root, scenario=s) for s in (None, "later"))
    assert base.inputs["zones"].file == "zones_2030" and base.inputs["zones"].rename == {"TAZ": "zone_id"}
    persons = base.inputs["persons"]
    assert (persons.file, persons.python, persons.args) == ("persons", "adapters.py:adults", {"above": 50, "below": 80})
    assert not base.inputs["alts"].number_rows and base.inputs["alts"].comment == "#"
    assert list(base.inputs) == ["zones", "households", "persons", "alts"]
    assert list(later.inputs) == ["zones", "households", "persons"] and later.inputs["persons"].args == {"above": 60}
    (files / "alts.csv").write_text("alt_id,name\n3,stay\n")
    cg = choicegraph.open(root)
    assert rows(cg, "zones")["area"].to_list() == [9.0] * 3 and rows(cg, "alts")["alt_id"].to_list() == [3]
    assert (rows(cg, "persons")["age"].min(), rows(cg, "persons")["age"].max()) == (51, 80)

    source = {key: where for key, _, where in config_rows(later)}
    assert source["inputs.zones"] == "project.yaml; rename: ../parent" and source["inputs.households"] == "../parent"
    assert (
        source["inputs.persons"] == "scenarios/later.yaml; rename:, python: ../parent" and "inputs.alts" not in source
    )


def said_of_renames(root: Path) -> list[str]:
    """What the run refuses, line by line without the folder, once lint has said the same."""
    with pytest.raises(DataError) as refused:
        choicegraph.open(root)
    lines = [line.partition("people.csv ")[2] for line in str(refused.value).splitlines()]
    assert [p.partition("inputs.persons.rename: people.csv ")[2] for p in describe(root).problems] == lines
    return lines


def test_a_file_with_other_names_than_the_parents(child):
    """The parent's rename is for a column that this file does not have: it is left out when the file fills the table's
    column otherwise. Lint and the run take the same files."""
    root = child("inputs: {persons: {file: people, rename: {id: person_id}}}\n")
    files = root.parent / "parent" / "inputs"
    people = pl.read_csv(files / "persons.csv")
    for name in ("id", "person_id"):  # renamed by this project, and as the table has it
        people.rename({"PERID": name}).write_csv(files / "people.csv")
        assert describe(root).problems == [] and rows(choicegraph.open(root), "persons")["person_id"].min() == 32
    people.rename({"PERID": "nr"}).write_csv(files / "people.csv")
    parents, own = said_of_renames(root)
    assert parents.startswith("has no 'PERID'; it has nr, ") and "Name the column that is person_id under" in parents
    assert own.startswith("has no 'id'; ")
    people.with_columns(id=pl.col("PERID")).write_csv(files / "people.csv")
    (twice,) = said_of_renames(root)
    assert twice.startswith("has two columns for person_id, PERID and id; take one rename out (PERID: null, ")
    pl.read_parquet(files / "households.parquet").rename({"TAZ": "home_zone_id"}).write_csv(files / "homes.csv")
    child("inputs: {households: homes}\n")  # a link is filled by the column of its name with _id, too
    assert describe(root).problems == []
    assert rows(choicegraph.open(root), "households")["home_zone"].to_list()[:4] == [1, 2, 3, 1]


def test_a_mistake_in_a_scenarios_entry_names_its_file(child):
    root = child("", "inputs: {persons: {links: {housewhold: hh}}}\n")
    problems = describe(root, decl=ProjectDecl.load(root, scenario="later")).problems
    assert any(p.startswith("scenarios/later.yaml: inputs.persons.links: ") for p in problems), problems
    child("", "inputs: {person: {rename: {a: b}}}\n")
    with pytest.raises(SpecError, match="later.yaml: inputs.person: needs a file: .*did you mean 'persons'"):
        ProjectDecl.load(root, scenario="later")


def test_lint_reports_names_that_cannot_be_right(tmp_path):
    bad = INPUTS.replace("rename: {PERID: person_id}", "links: {housewhold: household_id}").replace(
        "households:\n", "housholds:\n", 1
    )
    problems = describe(project(tmp_path, bad), None, None).problems
    assert any("housholds is not a table" in p for p in problems), problems
    assert any("no one-target link 'housewhold'" in p and "household" in p for p in problems), problems


def test_a_mistyped_key_is_named(tmp_path):
    with pytest.raises(SpecError, match="did you mean 'rename'"):
        choicegraph.open(project(tmp_path, INPUTS.replace("rename: {TAZ", "renmae: {TAZ")))


def test_a_missing_option_or_file_or_column_says_so(tmp_path):
    with pytest.raises(SpecError, match="options \\['data'\\]"):
        choicegraph.open(project(tmp_path, INPUTS.replace("file: zones", "file: '{data}/zones'")))
    with pytest.raises(DataError, match="zones.csv has no 'NOPE'; it has TAZ, .* the column that is zone_id under"):
        choicegraph.open(project(tmp_path, INPUTS.replace("TAZ: zone_id", "NOPE: zone_id")))
    (tmp_path / "inputs" / "zones.csv").unlink()
    with pytest.raises(DataError, match="zones.csv: the input file is not there"):
        choicegraph.open(tmp_path)


def test_what_steps_read_before_writing_is_what_inputs_must_fill(tmp_path):
    g = describe(project(tmp_path))
    wanted = {"persons.age", "persons.work_zone", "households.income", "zones.area"}
    assert {n.name for n in g.needs} == wanted  # households.choice is written before it is read
    assert next(n for n in g.needs if n.name == "persons.work_zone").link
    assert not g.problems, g.problems


def test_lint_says_which_column_a_file_lacks(tmp_path):
    lacking = INPUTS.replace(", INC: income", "")
    problems = describe(project(tmp_path, lacking)).problems
    assert any("households.parquet has no 'income', which use reads" in p for p in problems), problems
    problems = describe(
        project(tmp_path / "x", INPUTS.replace("  alts:", "  other:").replace("alts.csv", "x.csv"))
    ).problems
    assert not any("households" in p for p in problems)
    without = "\n".join(line for line in INPUTS.splitlines() if "zones" not in line) + "\n"
    assert any("no entry fills zones" in p for p in describe(project(tmp_path / "y", without)).problems)


@pytest.mark.parametrize(
    "step",
    [
        "use: activitysim.write_tables\n    with: {tables: {persons: {columns: [person_id, {of: boss.household}]}}}",
        "use: activitysim.write_tables\n    with: {tables: {trips: {columns: [trip_id, {of: person.household}]}}}",
        "python: steps.last\n    reads: [persons]\n    writes: []\n    with: {title: persons by boss.age}",
    ],
)
def test_nothing_has_to_fill_what_a_path_in_the_settings_of_a_step_leads_to(tmp_path, step):
    """A final table has an empty column then, and a text may only look like a path."""
    root = project(tmp_path, steps=f"{STEPS}  - {step}\n")
    with open(root / "packages" / "base" / "steps.py", "a") as f:
        f.write("\n\ndef last(step):\n    pass\n")
    entities = root / "packages" / "base" / "entities.yaml"
    trips = "  trips: {key: trip_id, links: {person: {to: persons}}}\n"
    entities.write_text(
        ENTITIES.replace(
            "work_zone: {to: zones, missing: ok}}",
            "work_zone: {to: zones, missing: ok}, boss: {to: persons, missing: ok}}",
        )
        + trips
    )
    assert describe(root).problems == []


def test_a_run_stops_before_the_first_step_when_an_input_holds_nothing_a_step_reads(tmp_path):
    root = project(tmp_path)
    rewrite(root / "inputs" / "households.parquet", lambda df: df.with_columns(INC=pl.lit(None, pl.Float64)))
    with pytest.raises(DataError, match=r"households.income: no row has a value; use reads it"):
        choicegraph.open(root)
    persons = pl.read_csv(root / "inputs" / "persons.csv").drop("work_zone")
    persons.write_csv(root / "inputs" / "persons.csv")
    with pytest.raises(DataError, match=r"(?s)households.income.*link persons.work_zone: no row has one"):
        choicegraph.open(root)


def test_a_column_is_empty_when_no_process_that_shares_the_households_has_a_value_of_it(tmp_path):
    """One household has an income and one person a workplace: every process but theirs holds blanks alone."""
    root = project(tmp_path)
    of_the_first = lambda key, column: pl.when(pl.col(key) == 1).then(column).alias(column)
    rewrite(root / "inputs" / "households.parquet", lambda df: df.with_columns(of_the_first("HHID", "INC")))
    persons = pl.read_csv(root / "inputs" / "persons.csv").with_columns(work_zone=1)
    persons.with_columns(of_the_first("PERID", "work_zone")).write_csv(root / "inputs" / "persons.csv")

    def says():
        """What the check of three processes says, each told what they all found."""
        graph, found, worlds = describe(root), [], list(shares(root))
        for world in worlds:
            with contextlib.suppress(DataError):
                check_needed(world, graph, lambda _, value: (found.append(value), [value])[1])
        for world in worlds:
            check_needed(world, graph, lambda _, value: found)

    says()
    rewrite(root / "inputs" / "households.parquet", lambda df: df.with_columns(INC=pl.lit(None, pl.Float64)))
    with pytest.raises(DataError, match=r"found 1 problem:\n  households.income: no row has a value; use reads it$"):
        says()


def test_tables_marks_what_an_input_must_fill(tmp_path):
    from choicegraph.core.packages.columns import to_markdown
    from choicegraph.core.settings.project_decl import ProjectDecl

    root = project(tmp_path)
    g = describe(root)
    text = to_markdown(ProjectDecl.load(root).declarations(), g.needs)
    assert "| `income` |" in text and "yes, first read by use" in text
    assert "`work_zone` links to `zones`, may be empty (input must fill it, first read by use)" in text
    assert "input must fill" not in to_markdown(ProjectDecl.load(root).declarations())


@pytest.mark.slow  # reading 47 specs
def test_a_column_a_location_step_keeps_is_not_asked_of_inputs():
    from pathlib import Path

    sandag = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/sandag"
    names = {n.name for n in describe(sandag).needs}
    assert "persons.ptype" in names and "persons.workplace_modechoice_logsum" not in names


def test_the_run_command_describes_the_project_once(tmp_path, monkeypatch, capsys):
    """`choicegraph run` lints, then checks the inputs against what the steps read: one describe serves both."""
    from choicegraph.cli import main
    from choicegraph.core.lint import graph

    root = project(tmp_path)
    calls = []
    inner = graph._describe
    monkeypatch.setattr(graph, "_describe", lambda *a, **k: (calls.append(a), inner(*a, **k))[1])
    assert main(["run", str(root), "-q", "--no-compile"]) == 0
    assert len(calls) == 1
    rewrite(root / "inputs" / "households.parquet", lambda df: df.with_columns(INC=pl.lit(None, pl.Float64)))
    capsys.readouterr()
    assert main(["run", str(root), "-q", "--no-compile", "--name", "blank"]) != 0  # the check still reads that graph
    assert "households.income: no row has a value; use reads it" in capsys.readouterr().err


def test_lint_names_a_renamed_column_that_the_file_does_not_have(tmp_path):
    root = project(tmp_path, INPUTS.replace("INC: income", "INCO: income"))
    (problem,) = describe(root).problems  # and not that the file has no income, too
    assert "inputs.households.rename: households.parquet has no 'INCO'; did you mean 'INC'?" in problem
