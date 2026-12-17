"""outputs: in project.yaml (whether a run keeps the world and the choice log), and the tables a run writes, a step of
the run (`use: activitysim.write_tables`): chunked, in ActivitySim's names, and joined from the blocks of a run in blocks."""

from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from blockdata import city_project, whole_run
from citydata import copy_loop
from choicegraph import DataError, SpecError
from choicegraph.cli import main as cli
from choicegraph.core import blocks
from choicegraph.core.graph import describe
from choicegraph.core.outputs import parse_outputs, parse_tables
from choicegraph.core.project import ProjectDecl

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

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
    proj = copy_loop(tmp_path / "loop")
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text().rstrip("\n") + "\n" + STEP.format(more=more))
    (proj / "packages" / "travel" / "tables.yaml").write_text(tables)
    run = proj / "project.yaml"
    run.write_text(run.read_text().rstrip("\n") + "\n  - travel.outputs\n")
    return proj


def run(proj, out, **options):
    cg = choicegraph.open(proj, households=100, run_dir=out, **options)
    cg.simulate()
    cg.save(out)
    return cg


def read(out, name):
    return pl.read_parquet(Path(out) / "outputs" / "travel" / f"{name}.parquet")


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
    assert {"purpose", "period", "weight"} <= set(tours.columns[6:])  # the other stored columns follow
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
    assert read(out, "zones").columns == ["zone_id", "parking_cost"]
    assert choicegraph.load(out).view("tours").height == tours.height  # still a saved run


def test_only_is_false_unless_the_file_says_true():
    kept = parse_tables({"tours": {"columns": ["tour_id"]}, "persons": {"columns": ["person_id"], "only": True}}, "t")
    assert kept["tours"]["only"] is False and kept["persons"]["only"] is True


def test_fill_writes_a_number_for_an_empty_link_and_a_name_ending_in_id_is_kept(tmp_path):
    from types import SimpleNamespace

    from choicegraph.core.outputs import column_of, fill_of, written_name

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


def test_a_table_writes_every_column_stored_then_derived_and_columns_only_come_first(tmp_path):
    out = tmp_path / "out"
    cg = run(loop_project(tmp_path, "persons:\n  columns: [person_id, licensed_adult]\n"), out)
    e = cg.declarations.entities["persons"]
    people = read(out, "persons")
    assert people.columns[:2] == ["person_id", "licensed_adult"]
    assert set(e.derived) <= set(people.columns) and {*e.attrs, "household_id", "weight"} <= set(people.columns)
    rest = [c for c in people.columns[2:]]
    assert rest == [
        *(c for c in rest if c not in e.derived),
        *(c for c in rest if c in e.derived),
    ]  # stored, then derived
    want = cg.view("persons").sort("person_id")
    assert people.sort("person_id")["has_transit_pass"].to_list() == want["has_transit_pass"].to_list()


def test_a_run_without_the_step_writes_no_tables(tmp_path):
    proj = copy_loop(tmp_path / "loop")
    run(proj, tmp_path / "out")
    assert not list((tmp_path / "out" / "outputs").glob("*/*.parquet"))  # summaries only


@pytest.mark.parametrize("chunk_mb", [0.01, 0.1, 1000])
def test_the_tables_are_the_same_in_any_number_of_chunks(tmp_path, chunk_mb):
    one = tmp_path / "one"
    run(loop_project(tmp_path / "a", more=", chunk_mb: 100000"), one)
    many = tmp_path / "many"
    run(loop_project(tmp_path / "b", more=f", chunk_mb: {chunk_mb}"), many)
    for name in ("final_households", "tours", "persons", "zones"):
        a, b = read(one, name), read(many, name)
        key = a.columns[0]
        assert_frame_equal(a.sort(key), b.sort(key))


@pytest.mark.slow
def test_a_run_in_blocks_writes_the_tables_a_run_of_one_process_writes(tmp_path):
    from test_blocks import plan_of

    proj = with_tables(city_project(tmp_path), TABLES)
    one = whole_run(proj, tmp_path / "one")
    plan = plan_of(proj)
    assert not plan.problems, plan.problems
    assert plan.steps[-1].phase == blocks.BLOCKS and "the combine phase puts them together" in plan.steps[-1].why
    blocks.run(proj, None, plan, 3, 2, out=tmp_path / "many", quiet=True)
    assert not (tmp_path / "many" / "blocks").exists()
    for name in ("final_households", "tours", "persons", "zones"):
        a, b = read(tmp_path / "one", name), read(tmp_path / "many", name)
        key = a.columns[0]
        assert a.height > 0
        assert_frame_equal(a.sort(key), b.sort(key))
    assert read(tmp_path / "many", "zones").height == read(tmp_path / "one", "zones").height  # whole, not once a block
    assert one.log.count() > 0


@pytest.mark.slow
def test_a_loop_run_in_blocks_writes_the_tables_after_the_loop(tmp_path):
    proj = loop_project(tmp_path)
    args = ["run", str(proj), "--option", "households=300", "-q", "--no-compile"]
    assert cli([*args, "--out", str(tmp_path / "one")]) == 0
    assert cli([*args, "--workers", "2", "--out", str(tmp_path / "two")]) == 0
    for name in ("final_households", "tours", "persons", "zones"):
        a, b = read(tmp_path / "one", name), read(tmp_path / "two", name)
        assert_frame_equal(a.sort(a.columns[0]), b.sort(a.columns[0]))


def test_csv_tables(tmp_path):
    out = tmp_path / "out"
    run(loop_project(tmp_path, more=", format: csv"), out)
    assert pl.read_csv(out / "outputs" / "travel" / "tours.csv").columns[0] == "tour_id"
    assert not (out / "outputs" / "travel" / "tours.parquet").exists()


def test_a_run_without_the_world_and_the_choices(tmp_path, capsys):
    out = tmp_path / "out"
    proj = loop_project(tmp_path, TABLES.replace("    - mode_logsum: logsum(tour_mode)\n", ""))
    run(proj, out)  # a whole run, which the next one replaces
    assert (out / "state" / "world").exists() and (out / "state" / "log" / "choices").exists()
    run(proj, out, **{"outputs.saved_run": False})
    assert not (out / "state" / "world").exists()
    assert {p.name for p in (out / "state" / "log").iterdir()} == {"skims.parquet", "demand.parquet"}
    assert (
        pl.read_parquet(out / "outputs" / "loop.parquet").height > 1
        and (out / "state" / "log" / "demand.parquet").exists()
    )
    assert read(out, "tours").height > 0 and (out / "outputs" / "travel" / "summaries").exists()
    with pytest.raises(DataError, match="saved_run: false"):
        choicegraph.load(out)
    assert cli(["explain", str(out), "tour_mode"]) == 1
    assert "saved_run: false" in capsys.readouterr().err


def test_the_command_line_says_how_many_tables_it_saved(tmp_path, capsys):
    out = tmp_path / "out"
    proj = loop_project(tmp_path, TABLES.replace("    - mode_logsum: logsum(tour_mode)\n", ""))
    assert cli(["run", str(proj), "--option", "households=100", "--out", str(out), "-q", "--no-compile"]) == 0
    assert "saved the world and the choice log and 4 tables, with steps.csv, to" in capsys.readouterr().out


def test_lint_names_tables_and_columns_that_are_not_there(tmp_path):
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


def test_outputs_no_longer_takes_tables(tmp_path):
    with pytest.raises(SpecError, match="no longer takes tables"):
        parse_outputs({"tables": {"tours": "all"}}, "project.yaml")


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


def test_saved_run_must_be_true_or_false():
    with pytest.raises(SpecError, match="true or false"):
        parse_outputs({"saved_run": "no"}, "project.yaml")


# ------------------------------------------------------------------ the MTC starter's final tables
LEFT_OUT = {  # what ActivitySim's final tables hold that choicegraph's do not (docs/extensions/activitysim/final-tables.md)
    "final_households": {"sample_rate"},
    "final_tours": {"tdd", "destination_logsum", "origin"},
    "final_trips": {"destination_logsum"},
}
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


def _assert_ids_first(file, written):
    lead = [c for c in ID_FIRST.get(file, []) if c in written]
    assert written[: len(lead)] == lead, f"{file}: id columns first, in this order: {written}"


def _assert_links_suffixed(t, links):
    """A link column is written with the _id suffix, whatever its name in the file (the spec's name is not the written one)."""
    for name, (_, what) in zip(_written(t, links), t["columns"]):
        if what in links:
            assert name.endswith("_id"), f"{t['file']}: link {what} is written as {name}, not {what}_id"


@pytest.mark.slow
def test_the_mtc_starters_final_tables_name_every_column_activitysim_writes(tmp_path):
    """tests/data/asim_final_columns.json: the columns of ActivitySim 1.6.0's final tables on prototype_mtc (200 households)."""
    import json

    from choicegraph._yaml import load_yaml
    from choicegraph.extensions.activitysim import projects

    start = Path(projects.__path__[0]) / "mtc"
    asim = json.loads((Path(__file__).parent / "data" / "asim_final_columns.json").read_text())
    tables = parse_tables(
        load_yaml((start / "packages" / "activitysim" / "models" / "write_tables.yaml").read_text()),
        "write_tables.yaml",
    )
    decl = ProjectDecl.load(start).declarations(None)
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
        written = _written(t, links)
        # the listed columns are ActivitySim's names; the id columns come first, the rest (stored and derived) fill in
        assert all(ASIM_NAME.get(c, c) in columns for c in written), (
            f"{file}: {[c for c in written if c not in columns]}"
        )
        _assert_ids_first(file, written)
        _assert_links_suffixed(t, links)
    assert describe(start).problems == [], describe(start).problems


@pytest.mark.slow
@pytest.mark.parametrize(
    ("starter", "files"),
    [
        (
            "sandag",
            {
                "households",
                "persons",
                "tours",
                "trips",
                "joint_tour_participants",
                "vehicles",
                "land_use",
                "accessibility",
            },
        ),
        ("mwcog", {"households", "persons", "tours", "trips", "joint_tour_participants", "land_use", "accessibility"}),
    ],
)
def test_the_starters_write_their_output_tables_as_a_step(starter, files):
    """The SANDAG and MWCOG starters list write_tables in their outputs stage, with the tables of their output_tables."""
    from choicegraph._yaml import load_yaml
    from choicegraph.extensions.activitysim import projects

    start = Path(projects.__path__[0]) / starter
    tables = parse_tables(
        load_yaml((start / "packages" / "activitysim" / "models" / "write_tables.yaml").read_text()),
        "write_tables.yaml",
    )
    assert {t["file"] for t in tables.values()} == {f"final_{name}" for name in files}
    assert describe(start).problems == [], describe(start).problems
    package = (start / "packages" / "activitysim" / "package.yaml").read_text()
    assert "use: activitysim.write_tables" in package


@pytest.mark.slow
@pytest.mark.parametrize("starter", ["mwcog", "sandag"])
def test_the_starters_final_tables_write_activitysim_columns_ids_first(starter):
    """tests/data/asim_<starter>_final_columns.json: the columns of ActivitySim 1.6.0's final tables on the example
    (MWCOG: 100 households; SANDAG: 50,000). Every column the starter lists is one of them, and the id columns come first."""
    import json

    from choicegraph._yaml import load_yaml
    from choicegraph.extensions.activitysim import projects

    start = Path(projects.__path__[0]) / starter
    asim = json.loads((Path(__file__).parent / "data" / f"asim_{starter}_final_columns.json").read_text())
    tables = parse_tables(
        load_yaml((start / "packages" / "activitysim" / "models" / "write_tables.yaml").read_text()),
        "write_tables.yaml",
    )
    decl = ProjectDecl.load(start).declarations(None)
    for t in tables.values():
        name = t["file"].removeprefix("final_")
        assert name in asim, name
        links = {link.name for link in decl.one_links(t["table"])}
        written = _written(t, links)
        columns = asim[name]
        assert all(ASIM_NAME.get(c, c) in columns for c in written), (
            f"{name}: {[c for c in written if c not in columns]}"
        )
        _assert_ids_first(t["file"], written)
        _assert_links_suffixed(t, links)
    assert describe(start).problems == [], describe(start).problems


@pytest.mark.slow
@pytest.mark.parametrize("starter", ["mtc", "sandag", "mwcog"])
def test_the_starters_final_tables_write_every_link_with_its_id_suffix(starter):
    """A link column of a final table is written as <link>_id, not by the name the spec gives it (MTC: tours.destination
    was written as destination; it is destination_id now)."""
    from choicegraph._yaml import load_yaml
    from choicegraph.extensions.activitysim import projects

    start = Path(projects.__path__[0]) / starter
    tables = parse_tables(
        load_yaml((start / "packages" / "activitysim" / "models" / "write_tables.yaml").read_text()),
        "write_tables.yaml",
    )
    decl = ProjectDecl.load(start).declarations(None)
    for t in tables.values():
        links = {link.name for link in decl.one_links(t["table"])}
        _assert_links_suffixed(t, links)
