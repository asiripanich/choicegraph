"""save: {state: ...} in project.yaml (whether a run keeps the world and the choice log), and the tables a run writes, a step of
the run (`write_tables`): chunked, in ActivitySim's names, and joined from the blocks of a run in blocks."""

import gc
import json
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from blockdata import city_project, plan_of, whole_run
from choicegraph import DataError, SpecError
from choicegraph._yaml import load_yaml
from choicegraph.cli import main as cli
from choicegraph.core.check.graph import describe
from choicegraph.core.packages.block_phases import BLOCKS
from choicegraph.core.parallel import blocks
from choicegraph.core.result_tables import results_only_runs
from choicegraph.core.saved import runs
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.start_run import RunRequest
from choicegraph.core.status import status
from choicegraph.core.steps.outputs import column_of, fill_of, parse_tables, written_name
from choicegraph.extensions.activitysim import projects
from citydata import add_step, copy_city, copy_loop
from projects import write_project

STEP = """  - stage: outputs
    use: activitysim.write_tables
    with: {{tables: tables.yaml{more}}}
"""

TABLES = """
households:
  file: final_households
  columns: [hh_id, income, income_group, home_zone]
  only: true
tours:
  columns:
    - tour_id
    - household_id: person.household
    - person
    - tour_mode
    - mode_logsum: logsum(tour_mode)
    - income_group
persons: all
zones:
  columns: [zone_id, parking_cost]
  only: true
"""


def with_tables(proj, tables=TABLES, more=""):
    """The project with the step that writes the tables, last in its package."""
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text().rstrip("\n") + "\n" + STEP.format(more=more))
    (proj / "packages" / "travel" / "tables.yaml").write_text(tables)
    return proj


def loop_project(tmp_path, tables=TABLES, more=""):
    proj = with_tables(copy_loop(tmp_path / "loop", passes=2), tables, more)
    run = proj / "project.yaml"
    run.write_text(run.read_text().rstrip("\n") + "\n  - travel.outputs\n")
    return proj


def run(proj, out, **options):
    cg = choicegraph.open(proj, run_dir=out, options={**options, "households": 100})
    cg.simulate()
    cg.save(out)
    return cg


def read(out, name):
    return pl.read_parquet(Path(out) / "outputs" / "travel" / f"{name}.parquet")


def assert_same_tables(one, many):
    for name in ("final_households", "tours", "persons", "zones"):
        a, b = read(one, name), read(many, name)
        key = a.columns[0]
        assert a.height > 0
        assert_frame_equal(a.sort(key), b.sort(key))


def test_tables_are_written_in_the_order_and_names_the_file_gives(tmp_path):
    out = tmp_path / "out"
    proj = loop_project(tmp_path)
    assert describe(proj).problems == []
    cg = run(proj, out)
    assert sorted(p.name for p in (out / "outputs" / "travel").iterdir() if p.is_file()) == [
        "final_households.parquet",
        "persons.parquet",
        "tours.parquet",
        "zones.parquet",
    ]
    homes = read(out, "final_households")
    assert homes.columns == ["hh_id", "income", "income_group", "home_zone_id"]  # a link is written <link>_id
    tours, seen = read(out, "tours"), cg.view("tours")
    assert tours.columns[:6] == ["tour_id", "household_id", "person_id", "tour_mode", "mode_logsum", "income_group"]
    assert (
        tours.sort("tour_id")
        .select("tour_id", "tour_mode", "income_group")
        .equals(seen.sort("tour_id").select("tour_id", "tour_mode", "income_group"))
    )
    derived = cg.declarations.entities["tours"].derived
    rest = tours.columns[6:]  # the other stored columns follow, then the derived ones
    assert {"purpose", "period", "weight"} <= set(rest) and {*derived} - {"income_group"} <= set(rest)
    assert rest == [c for c in rest if c not in derived] + [c for c in rest if c in derived]
    # household_id is the person's household (a link hop), and the logsum is the choice log's
    persons = cg.view("persons").select(pl.col("person_id"), pl.col("household").alias("hh"))
    assert tours.join(persons, left_on="person_id", right_on="person_id")["hh"].equals(tours["household_id"])
    logged = cg.log.choices("tour_mode").select(pl.col("key").alias("tour_id"), "logsum")
    got = tours.join(logged, on="tour_id")
    assert (got["mode_logsum"] - got["logsum"].cast(pl.Float32)).abs().max() < 1e-6 and tours.height > 0
    people = read(out, "persons")
    e = cg.declarations.entities["persons"]
    assert {e.key, *e.attrs, "household_id", "work_zone_id"} <= set(people.columns)
    assert set(e.derived) <= set(people.columns)  # every column: the derived ones too
    want = cg.view("persons").sort("person_id")
    assert people.sort("person_id")["has_transit_pass"].to_list() == want["has_transit_pass"].to_list()
    assert read(out, "zones").columns == ["zone_id", "parking_cost"]
    assert choicegraph.load(out).view("tours").height == tours.height  # still a saved run


def test_fill_writes_a_number_for_an_empty_link_and_a_name_ending_in_id_is_kept(tmp_path):
    assert fill_of("fill(work_zone, -1)") == ("work_zone", -1) and fill_of("work_zone") is None
    assert column_of("fill(work_zone, -1)") == "work_zone" and column_of("age") == "age"
    stub = SimpleNamespace(
        declarations=SimpleNamespace(one_links=lambda t: [SimpleNamespace(name=n) for n in ("home_zone_id", "person")])
    )
    assert written_name(stub, "tours", "", "home_zone_id") == "home_zone_id"  # already ActivitySim's name
    assert written_name(stub, "tours", "", "person") == "person_id"
    out = tmp_path / "out"
    tables = "persons:\n  columns: [person_id, {work_zone_id: 'fill(work_zone, -1)'}]\n  only: true\n"
    proj = loop_project(tmp_path, tables)
    assert describe(proj).problems == []
    cg = run(proj, out)
    got = read(out, "persons").sort("person_id")
    was = cg.view("persons").sort("person_id")
    assert got.columns == ["person_id", "work_zone_id"]
    assert (
        got["work_zone_id"].to_list() == was["work_zone"].fill_null(-1).to_list() and (got["work_zone_id"] == -1).any()
    )


def test_the_tables_are_the_same_in_any_number_of_chunks(tmp_path):
    one = tmp_path / "one"
    run(loop_project(tmp_path / "a", more=", chunk_mb: 100000"), one)
    many = tmp_path / "many"
    run(loop_project(tmp_path / "b", more=", chunk_mb: 0.01"), many)
    assert_same_tables(one, many)


PEOPLE = """entities:
  households: {key: household_id}
  persons: {key: person_id, links: {household: {to: households}}}
  tours: {key: tour_id, attrs: [kind], links: {person: {to: persons}}}
  trips: {key: trip_id, links: {person: {to: persons}, tour: {to: tours}}, derived: {kind: tour.kind}}
"""

TRIPS = """import polars as pl


def build(world, households=None, **_):
    keys = list(range(1, 41))
    world.add("households", pl.DataFrame({"household_id": keys}))
    world.add_rows("persons", pl.DataFrame({"person_id": keys}), {"household": keys})
    world.add_rows("tours", pl.DataFrame({"tour_id": keys, "kind": keys}), {"person": keys})
    world.add_rows("trips", pl.DataFrame({"trip_id": keys}), {"tour": keys})
"""


def test_a_trip_that_names_its_tour_alone_is_written_with_what_it_reads_of_the_tour(tmp_path):
    proj = write_project(tmp_path / "trips", TRIPS, PEOPLE, STEP.format(more=", chunk_mb: 0.01"))
    (proj / "packages" / "travel" / "tables.yaml").write_text("trips: all\n")
    run(proj, tmp_path / "out")
    assert read(tmp_path / "out", "trips").sort("trip_id")["kind"].to_list() == list(range(1, 41))


PAIRS = """import polars as pl


def build(world, households=None, **_):
    keys = pl.Series(range(1, 41))
    world.add("households", pl.DataFrame({"household_id": keys}))
    world.add("zones", pl.DataFrame({"zone_id": keys}))
    of = {"household": keys, "zone": [min(k, 41 - k) for k in keys]}
    world.add_rows("persons", pl.DataFrame({"person_id": keys, "age": keys}), of)
"""


@pytest.mark.parametrize("column", ["others", "zone.years", "zone.old"])
def test_a_table_counts_the_people_of_a_zone_whatever_chunk_they_are_in(tmp_path, column):
    """Two persons live in each zone, in two households of two chunks. By a derived column, and by a path."""
    people = """entities:
  households: {key: household_id}
  persons:
    key: person_id
    attrs: [age]
    links: {household: {to: households}, zone: {to: zones, back: people}}
    derived: {others: zone.years - age}
  zones: {key: zone_id, derived: {years: "sum(people, age)", old: years > 40}}
"""
    proj = write_project(tmp_path / "pairs", PAIRS, people, STEP.format(more=", chunk_mb: 0.0001"))
    tables = f"persons: {{columns: [person_id, {{found: {column}}}], only: true}}\n"
    (proj / "packages" / "travel" / "tables.yaml").write_text(tables)
    run(proj, tmp_path / "out")
    wanted = {"others": range(40, 0, -1), "zone.years": [41] * 40, "zone.old": [True] * 40}[column]
    assert read(tmp_path / "out", "persons").sort("person_id")["found"].to_list() == list(wanted)


def test_status_lists_the_final_tables_when_a_step_that_writes_the_end_of_a_path_changes(tmp_path):
    """Though the file writes no table of households."""
    move = "  - python: steps.move\n    reads: [households, zones]\n    writes: [households.home_zone]\n    with: {to: 0}\n"
    code = (
        "\n\ndef move(step):\n"
        "    ids = step.table('households')['hh_id']\n"
        "    step.world.link('households.home_zone', ids, pl.repeat(step.table('zones')['zone_id'][step.options['to']], len(ids), eager=True))\n"
    )
    proj = add_step(copy_city(tmp_path / "city"), move, code)
    with_tables(proj, "persons: {columns: [person_id, {zone: household.home_zone}], only: true}\n")
    run(proj, tmp_path / "out")
    assert read(tmp_path / "out", "persons")["zone"].n_unique() == 1 and not status(tmp_path / "out").stale
    package = proj / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("{to: 0}", "{to: 1}"))
    assert {s.step: s.reason for s in status(tmp_path / "out").stale}["write_tables"] == "after move"


@pytest.mark.slow
def test_a_run_in_blocks_writes_the_tables_a_run_of_one_process_writes(tmp_path):
    proj = with_tables(city_project(tmp_path), TABLES)
    whole_run(proj, tmp_path / "one")
    plan = plan_of(proj)
    assert not plan.problems, plan.problems
    assert plan.steps[-1].phase == BLOCKS and "the combine phase puts them together" in plan.steps[-1].why
    blocks.run(RunRequest(proj, quiet=True), plan, 3, 2, out=tmp_path / "many")
    assert not (tmp_path / "many" / "blocks").exists()
    assert_same_tables(tmp_path / "one", tmp_path / "many")  # the zones once, not once a block


def test_csv_tables(tmp_path):
    out = tmp_path / "out"
    run(loop_project(tmp_path, more=", format: csv"), out)
    assert pl.read_csv(out / "outputs" / "travel" / "tours.csv").columns[0] == "tour_id"
    assert not (out / "outputs" / "travel" / "tours.parquet").exists()


def test_a_run_that_keeps_its_results_only_has_the_outputs_of_a_whole_one_and_no_state(tmp_path, capsys):
    proj = loop_project(tmp_path)
    whole, lean = results_only(proj)
    assert {"loop.parquet", "travel/tours.parquet", "travel/summaries/mode_share.csv"} <= whole.keys() and whole == lean
    out = proj / "runs" / "lean"
    assert not status(out).stale and [r["name"] for r in runs.list_runs(proj)] == ["lean", "whole"]
    with pytest.raises(DataError, match="so it kept its results only.*Run it again with --option save.state=true"):
        choicegraph.load(out)
    capsys.readouterr()
    assert cli(["explain", str(out), "tour_mode"]) == 2
    assert "save: {state: false}, so it kept its results only" in capsys.readouterr().err
    assert cli(["run", "--from", str(out), "--no-save"]) == 1
    assert "save: {state: false}, so it kept its results only" in capsys.readouterr().err


@pytest.mark.slow
def test_a_loop_run_in_blocks_writes_the_tables_after_the_loop_and_no_state_when_it_keeps_its_results_only(tmp_path):
    proj = loop_project(tmp_path)
    whole, lean = results_only(proj, "--blocks", "2")
    assert "travel/tours.parquet" in whole and whole == lean
    run(proj, tmp_path / "one")
    assert_same_tables(tmp_path / "one", proj / "runs" / "whole")


def results_only(proj, *flags) -> tuple[dict, dict]:
    """What is in outputs/ of a run that keeps its state, and of one that keeps its results only, but for the dashboard's
    tables that the second leaves (core.result_tables.results_only_runs)."""
    args = ["run", str(proj), "--option", "households=100", "-q", "--no-compile", *flags]
    whole, lean = proj / "runs" / "whole", proj / "runs" / "lean"
    assert cli([*args, "--out", str(whole)]) == cli([*args, "--out", str(lean), "--option", "save.state=false"]) == 0
    assert {p.name for p in (whole / "state").iterdir()} >= {"world", "log", "skims"}
    assert not (lean / "state").exists()  # the city has no shadow prices
    said = runs.read(lean)
    assert said["status"] == "finished" and said["state"]["skim_versions"] == said["state"]["extra"] == []
    assert results_only_runs.left(lean) and not results_only_runs.left(
        whole
    )  # the dashboard's tables, which it can't work out later
    results = files_in(lean / "outputs")
    del results[results_only_runs.FILE]
    return files_in(whole / "outputs"), results


def files_in(folder) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_a_project_that_keeps_its_results_only_runs_and_saves_again(tmp_path):
    """Its own save took the road times away that the loop would delete as it goes on."""
    cg = run(loop_project(tmp_path), tmp_path / "out", **{"save.state": False})
    assert cg.model("tour_mode").probabilities().height > 0  # the open files stay readable
    cg.simulate()
    cg.save()
    cg.save(tmp_path / "copy")
    del cg
    gc.collect()  # Windows keeps the road times until the project goes
    for name in ("out", "copy"):
        assert read(tmp_path / name, "tours").height > 0 and not (tmp_path / name / "state").exists()


def test_windows_keeps_the_road_times_that_a_project_still_reads(tmp_path, as_windows):
    """Elsewhere a map outlives its file. There the file goes with the project, unless its folder is another run's by then."""
    proj, out, lean = loop_project(tmp_path), tmp_path / "out", {"save.state": False}
    cg = run(proj, out, **lean)
    assert [p.name for p in (out / "state").iterdir()] == ["skims"]  # the rest went
    assert cg.model("tour_mode").probabilities().height > 0
    del cg
    gc.collect()
    assert not (out / "state").exists()
    before = run(proj, out, **lean)
    run(proj, out)
    del before
    gc.collect()
    assert choicegraph.load(out).model("tour_mode").probabilities().height > 0
    args = ["run", str(proj), "--option", "households=100", "-q", "--no-compile", "--option", "save.state=false"]
    assert cli([*args, "--name", "one"]) == 0 and not (proj / "runs" / "one" / "state").exists()  # nobody reads on


def test_the_temporary_folder_of_a_project_goes_with_it_on_windows(tmp_path, as_windows):
    """With the road times in it, which the project has open to the last."""
    cg = choicegraph.open(loop_project(tmp_path), options={"households": 100})
    cg.simulate()
    folder = cg.run_dir
    assert cg.model("tour_mode").probabilities().height > 0 and list(folder.rglob("skims.bin"))
    del cg
    gc.collect()
    assert not folder.exists()


def test_the_command_line_says_how_many_tables_it_saved(tmp_path, capsys):
    out = tmp_path / "out"
    proj = loop_project(tmp_path, TABLES.replace("    - mode_logsum: logsum(tour_mode)\n", ""))
    assert cli(["run", str(proj), "--option", "households=100", "--out", str(out), "-q", "--no-compile"]) == 0
    assert "saved the world and the choice log and 4 tables, with steps.csv, to" in capsys.readouterr().out


def test_check_names_tables_and_columns_that_are_not_there(tmp_path):
    bad = "tour: all\ntours:\n  columns: [tour_id, tour_mode, mod, person.nobody, person.household]\n"
    proj = loop_project(tmp_path, bad)
    problems = describe(proj).problems
    assert any("'tour' is not a declared table" in p for p in problems), problems
    assert any("no column 'mod'" in p for p in problems)
    assert any("person.nobody: persons has no link 'nobody'" in p for p in problems)


def test_a_column_that_is_not_there_is_said_and_left_out(tmp_path):
    proj = loop_project(tmp_path, "tours:\n  columns: [tour_id, tour_mode, mod]\n  only: true\n")
    with pytest.warns(UserWarning, match="no column mod"):
        run(proj, tmp_path / "out")
    assert read(tmp_path / "out", "tours").columns == ["tour_id", "tour_mode"]


def test_the_step_reads_its_own_file_and_writes_parquet_with_no_with(tmp_path):
    proj = loop_project(tmp_path)
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text().replace("    with: {tables: tables.yaml}\n", ""))
    assert any("models/write_tables.yaml" in p for p in describe(proj).problems)  # no such file yet
    (proj / "packages" / "travel" / "tables.yaml").rename(proj / "packages" / "travel" / "models" / "write_tables.yaml")
    assert describe(proj).problems == []
    out = tmp_path / "out"
    run(proj, out)
    assert (out / "outputs" / "travel" / "final_households.parquet").is_file()


@pytest.mark.parametrize(
    "raw, says",
    [
        ({"outputs": {"takes": 1}}, "takes table:, file:, columns: and only:"),
        ({"tours": {"columns": []}}, "is a list of columns"),
        ({"tours": {"columns": [{"a": "b", "c": "d"}]}}, "a name, or"),
        ({"tours": {"columns": ["tour_id", "tour_id"]}}, "written twice"),
        ({"tours": {"columns": ["tour_id"], "only": "yes"}}, "only: is true or false"),
        ({"tours": {"only": True}}, "needs columns:"),
        ({"tours": {"file": "a/b"}}, "is a name"),
        ({"tours": {"file": "x"}, "trips": {"file": "x"}}, "same file"),
    ],
)
def test_bad_settings_are_refused(raw, says):
    with pytest.raises(SpecError, match=says):
        parse_tables(raw, "tables")


# ------------------------------------------------------------------ the MTC starter's final tables
ENTITY = {
    "final_joint_tour_participants": "joint_tour_participants",
    "final_land_use": "zones",
    "final_accessibility": "zones",
}
# the id columns of each final table, in the order they come first: the table's own key, its parent keys nearest to
# farthest, then any other id column (a zone, parent_tour). A starter lists them; the other columns follow.
ID_FIRST = {
    "final_households": ["household_id", "home_zone_id"],
    "final_persons": ["person_id", "household_id", "home_zone_id", "school_zone_id", "workplace_zone_id"],
    "final_tours": ["tour_id", "person_id", "household_id", "parent_tour_id"],
    "final_trips": ["trip_id", "tour_id", "person_id", "household_id"],
    "final_joint_tour_participants": ["participant_id", "tour_id", "person_id", "household_id"],
    "final_land_use": ["zone_id", "county_id"],
    "final_accessibility": ["zone_id"],
}


def _written(t, links):
    """The names a table's listed columns are written under: a link as <link>_id, unless it is named."""
    return [w or (what + "_id" if what in links and not what.endswith("_id") else what) for w, what in t["columns"]]


# ActivitySim's name for a zone link it writes under its own name; choicegraph writes every link with the _id suffix
ASIM_NAME = {"destination_id": "destination", "origin_id": "origin"}


def _assert_columns(t, links, columns):
    """The listed columns are ActivitySim's names (the rest, stored and derived, fill in), the id columns come first, and
    a link has the _id suffix, whatever its name in the file (MTC: tours.destination was written as destination)."""
    file, written = t["file"], _written(t, links)
    assert not [c for c in written if ASIM_NAME.get(c, c) not in columns], file
    lead = [c for c in ID_FIRST.get(file, []) if c in written]
    assert written[: len(lead)] == lead, f"{file}: id columns first, in this order: {written}"
    for name, (_, what) in zip(written, t["columns"], strict=True):
        assert what not in links or name.endswith("_id"), f"{file}: link {what} is written as {name}, not {what}_id"


def _starter(name):
    """What the write_tables step of a starter lists, and the starter's declarations."""
    root = Path(projects.__path__[0]) / name
    file = root / "packages" / "activitysim" / "models" / "write_tables.yaml"
    return parse_tables(load_yaml(file.read_text()), file.name), ProjectDecl.load(root).declarations(None)


@pytest.mark.slow
def test_the_mtc_starters_final_tables_name_every_column_activitysim_writes(tmp_path):
    """tests/data/asim_final_columns.json: the columns of ActivitySim 1.6.0's final tables on prototype_mtc (200 households)."""
    asim = json.loads((Path(__file__).parent / "data" / "asim_final_columns.json").read_text())
    tables, decl = _starter("mtc")
    files = {t["file"]: t for t in tables.values()}
    extra = {  # not ActivitySim's output_tables: every column, since users read only outputs/; the key and household first
        "final_vehicles": ["vehicle_id", "household"],
        "final_escort_bundles": ["bundle_id", "household"],
    }
    assert set(files) - set(extra) == set(asim) - {"final_checkpoints"} and set(extra) <= set(files)
    for f, lead in extra.items():
        assert [what for _, what in files[f]["columns"]] == lead, f
    for file, columns in asim.items():
        t = files[file]
        links = {link.name for link in decl.one_links(t["table"])}
        assert t["table"] == ENTITY.get(file, file.removeprefix("final_"))
        _assert_columns(t, links, columns)


@pytest.mark.slow
def test_the_sandag_starters_final_tables_write_activitysim_columns_ids_first():
    """tests/data/asim_sandag_final_columns.json: the columns of ActivitySim 1.6.0's final tables on the example, of
    50,000 households. Every column the starter lists is one of them, and the id columns come first."""
    asim = json.loads((Path(__file__).parent / "data" / "asim_sandag_final_columns.json").read_text())
    tables, decl = _starter("sandag")
    listed = "households persons tours trips joint_tour_participants vehicles land_use accessibility"
    assert {t["file"] for t in tables.values()} == {f"final_{name}" for name in listed.split()}
    for t in tables.values():
        links = {link.name for link in decl.one_links(t["table"])}
        _assert_columns(t, links, asim[t["file"].removeprefix("final_")])
    assert decl.packages["activitysim"].steps[-1].label == "write_tables"
