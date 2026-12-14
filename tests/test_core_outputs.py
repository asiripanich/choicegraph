"""outputs: in project.yaml: the tables and columns a run writes, and whether it keeps
the world and the choice log."""

import shutil
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph import DataError, SpecError
from choicegraph.cli import main as cli
from choicegraph.core.graph import describe
from choicegraph.core.outputs import parse_outputs

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def project(tmp_path, outputs=""):
    for name in ("urban", "travel_loop"):  # the loop's people and zones are urban's
        shutil.copytree(EXAMPLES / name, tmp_path / name, dirs_exist_ok=True)
    proj = tmp_path / "travel_loop"
    path = proj / "project.yaml"
    path.write_text(path.read_text() + "\n" + outputs)
    return proj


def run(proj, out, **options):
    cg = choicegraph.open(proj, households=100, run_dir=out, **options)
    cg.simulate()
    cg.save(out)
    return cg


TABLES = """
outputs:
  tables:
    tours: [tour_mode, person, income_group]
    persons: all
"""


def test_tables_hold_the_columns_asked_for(tmp_path):
    out = tmp_path / "out"
    proj = project(tmp_path, TABLES)
    assert describe(proj).problems == []
    cg = run(proj, out)
    tours, seen = pl.read_parquet(out / "tables" / "tours.parquet"), cg.view("tours", 2025)
    assert tours.columns == ["year", "tour_id", "tour_mode", "person", "income_group"]
    assert tours.drop("year").equals(seen.select(tours.columns[1:]))
    persons = pl.read_parquet(out / "tables" / "persons.parquet")
    e = cg.declarations.entities["persons"]
    assert {e.key, *e.attrs, "household"} <= set(persons.columns)
    assert not set(e.derived) & set(persons.columns)
    assert choicegraph.load(out).view("tours", 2025).height == tours.height  # still a saved run


def test_a_run_without_the_world_and_the_choices(tmp_path, capsys):
    out = tmp_path / "out"
    proj = project(tmp_path, TABLES)
    run(proj, out)  # a whole run, which the next one replaces
    assert (out / "world").exists() and (out / "log" / "choices").exists()
    run(proj, out, **{"outputs.saved_run": False})
    assert not (out / "world").exists()
    assert {p.name for p in (out / "log").iterdir()} == {"skims.parquet", "loops.parquet", "demand.parquet"}
    assert pl.read_parquet(out / "log" / "loops.parquet").height > 1
    assert (out / "tables" / "tours.parquet").exists() and (out / "summaries").exists()
    with pytest.raises(DataError, match="saved_run: false"):
        choicegraph.load(out)
    assert cli(["explain", str(out), "tour_mode"]) == 1
    assert "saved_run: false" in capsys.readouterr().err


def test_the_command_line_streams_choices_elsewhere_and_leaves_none(tmp_path, capsys):
    out = tmp_path / "out"
    proj = project(tmp_path, TABLES.replace("outputs:", "outputs:\n  format: csv\n  saved_run: false"))
    assert cli(["run", str(proj), "--option", "households=100", "--out", str(out), "-q"]) == 0
    assert "saved 2 tables, with steps.csv, to" in capsys.readouterr().out
    assert not (out / "log" / "choices").exists() and not (out / "world").exists()
    assert pl.read_csv(out / "tables" / "tours.csv")["year"].unique().to_list() == [2025]


def test_every_year_is_in_the_table(tmp_path):
    proj = project(tmp_path).parent / "urban"
    path = proj / "project.yaml"
    path.write_text(path.read_text() + "\noutputs: {tables: {tours: [dest_zone]}}\n")
    cg = choicegraph.open(proj, packages=["travel"], households=50)
    cg.simulate(years="2026-2027")
    cg.save(tmp_path / "out")
    tours = pl.read_parquet(tmp_path / "out" / "tables" / "tours.parquet")
    assert tours["year"].unique().sort().to_list() == [2025, 2026, 2027]
    assert tours["dest_zone"].null_count() == 0


def test_lint_names_tables_and_columns_that_are_not_there(tmp_path):
    proj = project(tmp_path, "outputs: {tables: {tour: all, tours: [tour_mode, mod]}}\n")
    problems = describe(proj).problems
    assert any("'tour' is not a declared table" in p for p in problems)
    assert any("outputs.tables.tours: no column 'mod'" in p for p in problems) and len(problems) == 2
    with pytest.warns(UserWarning, match="no column mod in 2025"):  # from Python, without lint
        run(proj, tmp_path / "out")
    assert pl.read_parquet(tmp_path / "out" / "tables" / "tours.parquet").columns == ["year", "tour_id", "tour_mode"]


@pytest.mark.parametrize(
    "raw, says",
    [
        ({"table": {}}, "takes tables:"),
        ({"tables": ["tours"]}, "maps each table"),
        ({"tables": {"tours": []}}, "is all, or a list of columns"),
        ({"tables": {"tours": "some"}}, "is all, or a list of columns"),
        ({"format": "hdf5"}, "parquet or csv"),
        ({"saved_run": "no"}, "true or false"),
    ],
)
def test_bad_settings_are_refused(raw, says):
    with pytest.raises(SpecError, match=says):
        parse_outputs(raw, "project.yaml")
