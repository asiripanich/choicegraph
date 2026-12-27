"""A python step names what it reads and writes (reads:, writes:); lint checks the
names and the code, and the step can touch nothing else while it runs."""

import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages.contract import Contract
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.steps.steps import PythonStep
from choicegraph.errors import DataError, SpecError
from citydata import CITY, add_step, copy_city
from projects import write_project

STEPS = '''

def sneaky_read(step):
    step.table("households")


def renumber(step):
    t = step.table("tours")
    step.world.update("tours", t.select("tour_id", period=pl.lit("AM")))


def more_tours(step):
    step.world.add("tours", step.table("tours").head(0))


def more_rows(step):
    step.world.add_rows("tours", step.table("tours").head(0))


def second_tours(step):
    t = step.table("tours").unique("person", keep="first", maintain_order=True)
    keys = step.new_keys("tours", t["person"])
    step.world.add_rows("tours", t.select(pl.Series("tour_id", keys), "purpose", "period", "weight"), {"person": t["person"]})


def number_a_tour(step):
    assert len(step.world.new_keys("zones", 1)) == 1
    step.world.new_keys("tours", 1)


def relink(step):
    t = step.table("tours")
    step.world.link("tours.person", t["tour_id"].to_numpy(), t["person"].to_numpy())


def peek(step):
    step.log.frame


def record(step):
    from choicegraph.extend import ChoiceResult

    step.record(ChoiceResult("extra", "tours", [1], [0], [1.0], [0.0], [1.0], "micro", labels=["a"]))


def record_on_the_log(step):
    step.log.record(None, "again")


def try_out(step):
    sandbox = step.sandbox()
    made = sandbox.world
    made.add("persons", step.table("persons").select("person_id", "age", "has_licence", "worker").head(2))
    sandbox.world.remove("persons", step.table("persons")["person_id"].head(1))
    assert sandbox.view("persons").height == 1 and sandbox.view("tours").height == 0 and not sandbox.log.models


def try_out_typed(step):
    sandbox: object = step.sandbox()
    sandbox.world.remove("persons", [])


def try_out_in_a_test(step):
    if (sandbox := step.sandbox()) is not None:
        sandbox.world.remove("persons", [])


def try_out_under_an_if(step):
    if step.mode:
        sandbox = step.sandbox()
    world = sandbox.world
    world.remove("persons", [])


def try_out_and_write(step):
    step.sandbox().world.remove("persons", [])
    step.world.add("tours", step.table("tours").head(0))


def flag_tours(tours, households):
    """A table step: period is declared, so it is stored; long only lasts the run."""
    return tours.with_columns(period=pl.lit("IP"), long=pl.lit(True))


def bare_tours(tours):
    return tours.select("tour_id")


def bare_persons(persons):
    return persons.select("person_id")


def raise_incomes(step):
    hh = step.table("households")
    step.attach("households", hh.select("hh_id", income=pl.lit(500_000), rich=pl.lit(True)))


def attach_a_group(step):
    step.attach("households", step.table("households").select("hh_id", income_group=pl.lit("low")))


def attach_a_link(step):
    step.attach("households", step.table("households").select("hh_id", home_zone=pl.lit(1)))


def logarithms(step):
    import math

    import numpy as np

    age = pl.col("age")
    ln = step.table("persons").select(a=age.log(), b=age.map_batches(np.log), c=age * math.log(2))
    assert np.log(ln.height) > 0


def forgets(step):
    return step.table("tours").select("tour_id", period=pl.lit("AM"))


def forgets_several(step):
    return {"tours": step.table("tours").select("tour_id", period=pl.lit("AM"))}


def move(persons):
    """Everyone works in zone 401, but for the first person, who has no workplace any more."""
    first = pl.col("person_id") == pl.col("person_id").min()
    return persons.with_columns(work_zone=pl.when(~first).then(401))
'''


def project(tmp_path, target: str, reads: str, writes: str):
    """The city's travel package with one more python step before tour mode."""
    step = f"  - python: steps.{target}\n    reads: {reads}\n    writes: {writes}\n"
    return add_step(copy_city(tmp_path / "proj"), step, STEPS)


def run(proj):
    cg = choicegraph.open(proj, options={"households": 60})
    cg.run_package("travel")
    return cg


# ---------------------------------------------------------------- package.yaml
def test_python_steps_and_then_hooks_must_name_reads_and_writes(tmp_path):
    (tmp_path / "package.yaml").write_text("package: p\nsteps:\n  - python: m.f\n    reads: [persons]\n")
    with pytest.raises(SpecError, match="writes: is missing"):
        load_package(tmp_path)
    (tmp_path / "m.yaml").write_text("model: m\n")
    (tmp_path / "package.yaml").write_text("package: p\nsteps:\n  - model: m.yaml\n    then: m.f\n    writes: []\n")
    with pytest.raises(SpecError, match="then: hook.*reads: is missing"):
        load_package(tmp_path)
    (tmp_path / "package.yaml").write_text("package: p\nsteps:\n  - model: m.yaml\n    reads: [persons]\n")
    with pytest.raises(SpecError, match="python steps and then: hooks"):
        load_package(tmp_path)


def test_names_must_fit_the_declarations(tmp_path):
    writes = "[tours.tour_id, tours.no.such, other.logsum, travel.logsum]"
    proj = project(tmp_path, "renumber", "[tours, trucks, log]", writes)
    problems = describe(proj).problems
    assert any("reads 'trucks'" in p for p in problems)
    assert any("tours.tour_id, the key of tours" in p for p in problems)
    assert any("writes 'tours.no.such'" in p for p in problems)
    assert any("writes 'other.logsum'" in p for p in problems)
    with pytest.raises(SpecError, match="reads 'trucks'"):
        run(proj)


def test_a_measure_of_another_package_is_not_written(tmp_path):
    decl = choicegraph.open(
        project(tmp_path, "renumber", "[tours]", "[tours.period]"), options={"households": 10}
    ).declarations
    step = PythonStep("landuse", "steps.f", {"reads": [], "writes": ["travel.logsum"]})
    _, problems = step.contract(decl, "x")
    assert any("publishes only its own" in p for p in problems)


def test_the_tables_a_step_writes_are_named_in_the_same_order_in_every_run():
    links = frozenset({"gold.mine", "lead.pipe"})
    says = Contract("s", rows=frozenset({"zinc", "tin"}), columns={"iron": frozenset({"ore"})}, links=links)
    assert says.written() == ["gold", "iron", "lead", "tin", "zinc"]


# ---------------------------------------------------------------- while it runs
@pytest.mark.parametrize(
    "target, reads, writes, match",
    [
        ("sneaky_read", "[tours]", "[]", "reads 'households', which is not under reads:"),
        ("renumber", "[tours]", "[tours.purpose]", r"updates tours.period, not under writes:"),
        ("more_tours", "[tours]", "[tours.period]", "adds rows of 'tours'"),
        ("more_rows", "[tours]", "[tours.period]", "adds rows of 'tours'"),
        ("second_tours", "[tours]", "[tours.period]", "makes keys for rows of 'tours'"),
        ("relink", "[tours]", "[tours.period]", "sets link tours.person"),
        ("peek", "[]", "[]", "reads the choice log"),
        ("record", "[]", "[]", "records choices"),
        ("record_on_the_log", "[]", "[log]", r"step.log only reads the choice log; step.record\(result, name\) logs"),
        (
            "record_on_the_log",
            "[log]",
            "[log]",
            r"step.log only reads the choice log; step.record\(result, name\) logs",
        ),
    ],
)
def test_a_step_touches_only_what_it_names(tmp_path, target, reads, writes, match):
    proj = project(tmp_path, target, reads, writes)
    with pytest.raises(SpecError, match=match):
        run(proj)


def test_lint_compares_the_code_with_the_names(tmp_path):
    problems = describe(project(tmp_path, "renumber", "[persons]", "[persons.worker]")).problems
    assert any("its code reads tours, which is not under reads:" in p for p in problems)
    assert any("its code writes columns of tours, which is not under writes:" in p for p in problems)
    for step in ("more_tours", "more_rows"):
        problems = describe(project(tmp_path / step, step, "[tours]", "[tours.period]")).problems
        assert any("its code adds rows of tours" in p for p in problems)
    problems = describe(project(tmp_path / "c", "relink", "[tours]", "[]")).problems
    assert any("its code sets link tours.person" in p for p in problems)
    problems = describe(project(tmp_path / "d", "peek", "[]", "[]")).problems
    assert any("reads the choice log (log)" in p for p in problems)
    problems = describe(project(tmp_path / "f", "record", "[]", "[]")).problems
    assert any("its code records choices (log), which is not under writes:" in p for p in problems)
    problems = describe(project(tmp_path / "g", "record", "[]", "[log]")).problems
    assert not any("choices" in p or "log" in p for p in problems)
    for k, reads in enumerate(("[]", "[log]")):
        problems = describe(project(tmp_path / f"h{k}", "record_on_the_log", reads, "[log]")).problems
        assert len(problems) == 1 and problems[0].endswith("; step.record(result, name) logs choices")


def test_a_logarithm_is_not_the_choice_log(tmp_path):
    proj = project(tmp_path, "logarithms", "[persons]", "[]")
    assert not describe(proj).problems
    run(proj)


@pytest.mark.parametrize("bound", ["typed", "in_a_test", "under_an_if"])
def test_a_sandbox_is_known_however_its_name_is_given(tmp_path, bound):
    assert not describe(project(tmp_path, f"try_out_{bound}", "[persons]", "[]")).problems


def test_what_a_step_does_in_its_sandbox_needs_no_name(tmp_path):
    proj = project(tmp_path, "try_out", "[persons]", "[]")
    assert not describe(proj).problems
    assert run(proj).view("persons").height > 2
    # what the function does to the run is still held to the names
    problems = describe(project(tmp_path / "b", "try_out_and_write", "[persons, tours]", "[]")).problems
    assert len(problems) == 1 and "its code adds rows of tours, which is not under writes:" in problems[0]


def test_a_step_that_names_what_it_touches_runs_and_draws(tmp_path):
    proj = project(tmp_path, "renumber", "[tours]", "[tours.period]")
    cg = run(proj)
    assert set(cg.view("tours")["period"]) == {"AM"}
    g = describe(proj)
    assert not g.problems
    step = next(n.id for n in g.nodes.values() if n.label == "renumber")
    assert any(e.kind == "uses" and e.src == "e:tours" and e.dst == step for e in g.edges)
    assert any(e.kind == "writes" and e.src == step and e.label == "period" for e in g.edges)
    make = next(n.id for n in g.nodes.values() if n.label == "make_tours")
    assert any(e.kind == "writes" and e.src == make and e.label == "rows" for e in g.edges)


def test_a_block_does_not_number_new_rows_of_its_households_from_the_last_key(tmp_path):
    """Its last key is not the run's. A run in one piece may, and a block a table that every block holds whole."""
    proj = project(tmp_path, "number_a_tour", "[]", "[tours, zones]")
    run(proj)
    cg = choicegraph.open(proj, options={"households": 60})
    cg.world._slice = 1, 3
    with pytest.raises(SpecError, match=r"number_a_tour.* numbers new rows of tours from the last key .*step.new_keys"):
        cg.run_package("travel")


HOSTELS = '''
import polars as pl


def hostels(step, result=None):
    """A hostel in every zone, its guest, the guest's trip and the trip of a truck, which is of no household."""
    z = step.table("zones")["zone_id"]
    guests, trucks = z + 1000, z + 2000
    step.world.add_rows("households", pl.DataFrame({"household_id": guests}))
    step.world.add_rows("persons", pl.DataFrame({"person_id": guests}))
    step.world.link("persons.household", guests, guests)
    trips = pl.DataFrame({"trip_id": pl.concat([guests, trucks])})
    step.world.add_rows("trips", trips)
    step.world.link("trips.person", guests, guests)
    step.attach("trips", trips.with_columns(truck=pl.col("trip_id") > 2000))


def nothing(step):
    """Adds no row, so none may go."""


nothing_either = nothing
'''
HOSTEL_TABLES = """entities:
  zones: {key: zone_id}
  households: {key: household_id}
  persons: {key: person_id, links: {household: {to: households, missing: ok}}}
  trips: {key: trip_id, links: {person: {to: persons, missing: ok}}}
"""


@pytest.mark.parametrize("runs", ["python: steps.hostels", "{model: models/kind.yaml, then: steps.hostels"])
def test_rows_made_from_a_table_that_every_block_holds_whole_are_in_the_run_once(tmp_path, runs):
    """Every block makes them all and keeps its share, as of the rows of a file; what was there stays."""
    build = 'import polars as pl\n\n\ndef build(world, **_):\n    for table, n in {"zones": 12, "households": 30, "persons": 3}.items():\n'
    build += '        world.add(table, pl.DataFrame({f"{table[:-1]}_id": range(1, n + 1)}))\n'
    says = "    reads: [zones]\n    writes: [households, persons, trips]\n"
    others = "  - python: steps.nothing\n    reads: [zones]\n    writes: [trips]\n"
    others += "  - python: steps.nothing_either\n    reads: [persons]\n    writes: [trips]\n"
    step = (
        f"  - {runs}\n{says}"
        if runs.startswith("python")
        else (f"  - {runs}, reads: [zones], writes: [households, persons, trips]}}\n")
    )
    kind = "model: kind\nunit: zones\ncoefficients: kind.csv\nalternatives: [a, b]\nutilities:\n  - p.asc[alt]\n"
    models = {"kind.yaml": kind, "kind.csv": "name,index,value,a,b\nasc,,,0,1\n"}
    root = write_project(tmp_path, build, HOSTEL_TABLES, others + step, models, code=HOSTELS)
    made = {"households": [], "persons": [], "trips": []}
    for rank in range(3):
        cg = choicegraph.open(root)
        cg.world._slice = rank, 3
        cg.run_package("travel")
        new = {t: cg.view(t).filter(cg.view(t)[f"{t[:-1]}_id"] > 1000) for t in made}
        assert new["persons"]["household"].sort().equals(new["households"]["household_id"].sort().alias("household"))
        guests = new["trips"].drop_nulls("person")["trip_id"].to_list()
        assert sorted(guests) == sorted(new["persons"]["person_id"])
        assert new["trips"].filter("truck").height == (12 if rank == 0 else 0)
        assert cg._held._frames["trips"].height == new["trips"].height
        there = {t: cg.view(t).height - new[t].height for t in made}
        assert there == {"households": 30, "persons": 3, "trips": 0}
        for table, rows in new.items():
            made[table] += rows[f"{table[:-1]}_id"].to_list()
    assert sorted(made["households"]) == sorted(made["persons"]) == list(range(1001, 1013))
    assert sorted(made["trips"]) == [*range(1001, 1013), *range(2001, 2013)]


def test_rows_that_a_model_makes_of_a_table_that_every_block_holds_whole_are_in_the_run_once(tmp_path):
    """A frequency model of the firms: every block has all of them choose, and makes the tours of all."""
    build = """import polars as pl


def build(world, **_):
    world.add("firms", pl.DataFrame({"firm_id": range(1, 31)}))
    world.add("counts", pl.DataFrame({"row_id": [1, 2], "alt": ["one", "two"], "truck": [1, 2]}))
    world.add("households", pl.DataFrame({"household_id": range(1, 7)}))
    world.add("tours", pl.DataFrame({"tour_id": range(1, 7), "kind": "own"}))
    world.link("tours.household", range(1, 7), range(1, 7))
"""
    tables = """entities:
  firms: {key: firm_id}
  counts: {key: row_id, attrs: [alt, truck]}
  households: {key: household_id}
  tours: {key: tour_id, attrs: [kind], links: {household: {to: households}, firm: {to: firms}}}
"""
    step = "  - model: models/firm_tours.yaml\n    kind: activitysim.generation\n"
    step += "    with: {makes: tours, link: firm, counts: counts, types: [truck], columns: {type: kind}}\n"
    spec = "model: firm_tours\nunit: firms\ncoefficients: firm_tours.csv\nalternatives: [one, two]\nutilities:\n  - p.asc[alt]\n"
    root = write_project(
        tmp_path,
        build,
        tables,
        step,
        {"firm_tours.yaml": spec, "firm_tours.csv": "name,index,value,one,two\nasc,,,,1\n"},
    )
    whole = choicegraph.open(root)
    whole.run_package("travel")
    made = []
    for rank in range(3):
        cg = choicegraph.open(root)
        cg.world._slice = rank, 3
        cg.run_package("travel")
        made.append(cg.view("tours").filter(kind="truck"))
        assert cg.view("tours").filter(kind="own").height == 6  # what was there stays
    assert made[0].height > 30 and made[0].equals(whole.view("tours").filter(kind="truck"))
    assert made[1].height == made[2].height == 0


def test_keys_made_from_parents_carry_the_steps_digit(tmp_path):
    # make_tours is the first step that adds tours (digit 0), second_tours the next (1):
    # a person's tours are person * 1000 + digit * 100 + 1, whoever else has tours
    cg = run(project(tmp_path, "second_tours", "[tours]", "[tours]"))
    t = cg.view("tours")
    assert t.height and t.height % 2 == 0
    assert sorted(t["tour_id"]) == sorted(p * 1000 + d * 100 + 1 for p in t["person"].unique() for d in (0, 1))
    cg.run_package("travel")  # the run again: the same keys, the rows replaced
    assert sorted(cg.view("tours")["tour_id"]) == sorted(t["tour_id"])


# ---------------------------------------------------------------- table steps
def test_a_table_step_takes_tables_and_returns_columns(tmp_path):
    cg = run(project(tmp_path, "flag_tours", "[tours, households]", "[tours.period, tours.long]"))
    tours = cg.view("tours")
    assert set(tours["period"]) == {"IP"} and set(tours["long"]) == {True}
    stored = cg.world.snapshot().raw("tours")
    assert "period" in stored.columns and "long" not in stored.columns  # long lasts the run


def test_a_table_step_returns_what_it_writes(tmp_path):
    with pytest.raises(SpecError, match="writes tours.period but does not return it"):
        run(project(tmp_path, "bare_tours", "[tours]", "[tours.period]"))
    with pytest.raises(SpecError, match="a table step takes the tables under reads:"):
        run(project(tmp_path / "b", "flag_tours", "[tours]", "[tours.period]"))
    problems = describe(project(tmp_path / "c", "flag_tours", "[tours]", "[tours.period]")).problems
    assert any("reads households, an argument of the table step" in p for p in problems)


@pytest.mark.parametrize("writes", ["[persons.work_zone]", "[persons, persons.work_zone]"])
def test_a_table_step_sets_the_links_it_names(tmp_path, writes):
    cg = choicegraph.open(project(tmp_path, "move", "[persons]", writes), options={"households": 60})
    cg.run_until("tour_mode")
    persons = cg.view("persons").sort("person_id")
    assert persons["work_zone"][0] is None and set(persons["work_zone"][1:]) == {401}
    assert set(cg.view("tours").drop_nulls("dest_zone")["dest_zone"]) == {401}


def test_a_link_that_a_table_step_changes_and_does_not_name_is_refused(tmp_path):
    with pytest.raises(SpecError, match="returns persons with a changed link work_zone; name persons.work_zone under"):
        run(project(tmp_path, "move", "[persons]", "[persons]"))
    with pytest.raises(SpecError, match="writes persons.work_zone but does not return it"):
        run(project(tmp_path / "b", "bare_persons", "[persons]", "[persons.work_zone]"))


def test_a_declared_column_that_a_step_attaches_is_stored_and_the_formulas_over_it_follow(tmp_path):
    cg = run(project(tmp_path, "raise_incomes", "[households]", "[households.income, households.rich]"))
    homes = cg.view("households")
    assert set(homes["income"]) == {500_000} and set(homes["income_group"]) == {"high"} and homes["rich"].all()
    stored = cg.world.snapshot().raw("households").columns
    assert "income" in stored and "rich" not in stored


@pytest.mark.parametrize(
    "target, column, match",
    [
        ("attach_a_group", "income_group", "households.income_group is a derived column, which entities.yaml works"),
        ("attach_a_link", "home_zone", r"households.home_zone is a link; set it with step.world.link"),
    ],
)
def test_attach_refuses_a_derived_column_and_a_link(tmp_path, target, column, match):
    with pytest.raises(SpecError, match=match):
        run(project(tmp_path, target, "[households]", "[households]"))


@pytest.mark.parametrize("target", ["forgets", "forgets_several"])
def test_a_table_returned_by_a_step_that_takes_the_step_is_an_error(tmp_path, target):
    with pytest.raises(SpecError, match="returns a table, which would be lost; write it with step.attach"):
        run(project(tmp_path, target, "[tours]", "[tours.period]"))


def test_a_then_hook_is_held_to_its_step(tmp_path):
    proj = tmp_path / "proj"
    copy_city(proj, "travel", "landuse")
    pkg = proj / "packages" / "landuse" / "package.yaml"
    pkg.write_text(pkg.read_text().replace("writes: [buildings.price]", "writes: [buildings.floorspace]"))
    cg = choicegraph.open(proj, options={"households": 60})
    cg.run_package("travel")
    with pytest.raises(
        SpecError, match=r"firm_location then steps.post_rents: updates buildings.price, not under writes:"
    ):
        cg.run_package("landuse")


def test_the_urban_example_names_what_its_steps_touch():
    g = describe(CITY)
    assert not g.problems
    vacant = next(n.id for n in g.nodes.values() if n.label == "vacant_dwellings")
    assert {e.src for e in g.edges if e.kind == "uses" and e.dst == vacant} == {"e:households", "e:zones"}


MOVED_OUT = """import polars as pl


def move_out(step):
    persons = step.table("persons").head(2)
    keys = step.new_keys("households", persons["person_id"])
    step.world.add("households", pl.DataFrame({"household_id": keys}))
"""


@pytest.mark.parametrize("file_has, stops", [(1001, True), (1004, False)])
def test_new_keys_stops_at_a_key_that_a_row_of_the_table_has(tmp_path, file_has, stops):
    """Person 1's first household is 1001. The step may run again, over the rows it made itself."""
    build = (
        "import polars as pl\n\n\ndef build(world, **_):\n"
        f"    world.add('households', pl.DataFrame({{'household_id': [1, 2, {file_has}]}}))\n"
        "    world.add_rows('persons', pl.DataFrame({'person_id': [1, 2, 3]}), {'household': [1, 2, 1]})\n"
    )
    step = "  - python: steps.move_out\n    reads: [persons]\n    writes: [households]\n"
    tables = "entities:\n  households: {key: household_id}\n  persons: {key: person_id, links: {household: {to: households}}}\n"
    root = write_project(tmp_path, build, tables, step, {}, code=MOVED_OUT)
    cg = choicegraph.open(root)
    if stops:
        with pytest.raises(
            DataError, match=r"step.new_keys gives 1 new row of households a key that a row has, such as 1001"
        ):
            cg.run_package("travel")
        return
    for _ in range(2):
        cg.run_package("travel")
        assert sorted(cg.view("households")["household_id"]) == [1, 2, 1001, 1004, 2001]
