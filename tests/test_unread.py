"""What `choicegraph lint` says of a project that holds something nothing uses, or that it could not check: a package
no flow runs, a coefficient row no term reads, an input file that is not there (core.lint.unread)."""

import polars as pl
import pytest

from choicegraph.core.lint.graph import describe
from choicegraph.core.world.catalog import build_catalog, parse_catalog
from choicegraph.errors import DataError
from citydata import copy_city


def _edit(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_a_package_no_flow_runs_is_a_problem(tmp_path):
    city = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    _edit(city / "project.yaml", "run: [travel, landuse, housing]", "run: [travel, housing]")
    (problem,) = describe(city).problems
    assert problem.startswith("project.yaml: run: names no package landuse, so nothing runs packages/landuse")
    _edit(
        city / "project.yaml", "run: [travel, housing]", "run:\n  short: [travel, housing]\n  long: [travel, landuse]"
    )
    assert describe(city).problems == []  # another flow runs it


def test_a_coefficient_row_no_term_reads_is_a_note(tmp_path):
    city = copy_city(tmp_path / "city")
    models = city / "packages" / "travel" / "models"
    assert not [n for n in describe(city).notes if "no term reads" in n]
    with (models / "tour_mode.csv").open("a") as f:
        f.write("b_extra,,1.5\n")
    g = describe(city)
    assert not g.problems
    assert "packages/travel/models/tour_mode.csv: no term reads b_extra" in g.notes


def test_a_missing_coefficient_is_told_with_the_row_it_may_be(tmp_path):
    city = copy_city(tmp_path / "city")
    models = city / "packages" / "travel" / "models"
    _edit(models / "tour_mode.csv", "b_one_car,", "b_one_cars,")
    g = describe(city)
    assert any(
        "missing from file: ['b_one_car']; did you mean b_one_cars, a row that no term reads?" in p for p in g.problems
    )


def test_input_files_and_a_skim_store_that_are_not_there_are_notes(tmp_path):
    city = copy_city(tmp_path / "city")
    _edit(
        city / "project.yaml",
        "data: data.py:build\n",
        "data: data.py:build\nskims: skims\ninputs:\n  households: {file: households}\n"
        "  persons: {file: persons.csv}\n",
    )
    (city / "inputs").mkdir()
    pl.DataFrame({"hh_id": [1]}).write_csv(city / "inputs" / "households.csv")
    g = describe(city)
    assert "inputs: not there, so their columns were not checked: inputs/persons.csv (persons)" in g.notes
    assert "skims: there is no skim store at inputs/skims yet, so skim names were not checked" in g.notes
    elsewhere = describe(city, options={"inputs_dir": str(tmp_path)})  # the run's own options say where to look
    assert any(f"{tmp_path}/households.csv (households)" in n for n in elsewhere.notes)


def test_each_store_of_a_list_that_is_not_there_is_named_with_its_own_files(tmp_path):
    city = copy_city(tmp_path / "city")
    skims = "skims: [skims.omx, {store: tolls, omx: [am.omx, pm.omx]}, counted]\n"
    _edit(city / "project.yaml", "data: data.py:build\n", f"data: data.py:build\n{skims}")
    (city / "inputs").mkdir(exist_ok=True)
    (city / "inputs" / "am.omx").touch()
    first, second, third = [n for n in describe(city).notes if n.startswith("skims:")]
    assert "neither the store inputs/skims nor inputs/skims.omx is there" in first
    assert "neither the store inputs/tolls nor inputs/pm.omx is there" in second
    assert "there is no skim store at inputs/counted yet" in third


@pytest.mark.parametrize("skims", ["skims.omx", "../elsewhere/skims.omx"])
def test_a_skim_file_that_is_not_there_is_named_with_where_it_was_looked_for(tmp_path, skims):
    city = copy_city(tmp_path / "city")
    _edit(city / "project.yaml", "data: data.py:build\n", f"data: data.py:build\nskims: {skims}\n")
    where = str(city / "elsewhere/skims.omx") if "/" in skims else str(city / "inputs/skims.omx")
    (note,) = [n for n in describe(city).notes if n.startswith("skims:")]
    shown = where.removeprefix(f"{city}/")
    assert note.startswith(f"skims: neither the store {shown.removesuffix('.omx')} nor {shown} is there")
    assert note.endswith("a path in skims: counts from inputs/")
    with pytest.raises(DataError, match="skims.omx: the skim file is not there"):
        build_catalog(parse_catalog(skims, "project.yaml"), city, {}).build_stores()
    (city / "elsewhere").mkdir(exist_ok=True)
    (city / "inputs").mkdir(exist_ok=True)
    (city / "inputs" / skims).write_bytes(b"")  # not converted yet: only the store is missing
    assert any("there is no skim store at" in n for n in describe(city).notes)
