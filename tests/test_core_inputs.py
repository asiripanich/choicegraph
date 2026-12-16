"""inputs: in project.yaml: which file fills which table, renames, draws, samples, links and adapters."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.data import DataError
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [area]}
  households:
    key: household_id
    attrs: [income, noise, choice]
    links: {home_zone: {to: zones}}
  persons:
    key: person_id
    attrs: [age]
    links: {household: {to: households, back: members}, work_zone: {to: zones}}
  alts: {key: alt_id, attrs: [name]}
"""
INPUTS = """
inputs:
  zones: {file: "{data}/zones", rename: {TAZ: zone_id}}
  households:
    file: "{data}/households"
    rename: {HHID: household_id, TAZ: home_zone, INC: income}
    draw: {noise: {normal: noise}}
    sample: "{households}"
  persons:
    file: "{data}/persons"
    rename: {PERID: person_id}
    links: {household: household_id}
  alts: {file: "{data}/alts.csv", comment: "#", number_rows: true}
"""
N = 200


def project(tmp_path, inputs=INPUTS, options="data: inputs\n  households: null"):
    (tmp_path / "packages" / "base").mkdir(parents=True, exist_ok=True)
    (tmp_path / "packages" / "base" / "entities.yaml").write_text(ENTITIES)
    (tmp_path / "packages" / "base" / "package.yaml").write_text("package: base\nsteps: []\n")
    (tmp_path / "project.yaml").write_text(f"packages: [base]\nrun: [base]\nseed: 3\n{inputs}options:\n  {options}\n")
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
    cg = choicegraph.open(project(tmp_path), households=20)
    hh, per = rows(cg, "households"), rows(cg, "persons")
    assert hh.height == 20 and per.height == 40
    assert set(per["household"].to_list()) == set(hh["household_id"].to_list())
    assert cg.sample_rate("persons") == 0.1
    again = choicegraph.open(tmp_path, households=20)
    assert rows(again, "households")["household_id"].to_list() == hh["household_id"].to_list()


def test_a_draw_does_not_depend_on_the_sample(tmp_path):
    whole = rows(choicegraph.open(project(tmp_path)), "households")
    some = rows(choicegraph.open(tmp_path, households=20), "households")
    both = some.join(whole, on="household_id", suffix="_all")
    assert both["noise"].to_list() == both["noise_all"].to_list()


def test_an_adapter_makes_the_table(tmp_path):
    adapted = INPUTS.replace(
        "    links: {household: household_id}\n",
        '    links: {household: household_id}\n    python: adapters.py:adults\n    args: {above: "{limit}"}\n',
    )
    project(tmp_path, adapted, "data: inputs\n  households: null\n  limit: 30")
    (tmp_path / "adapters.py").write_text(
        "def adults(world, table, above, project):\n"
        "    assert (project / 'project.yaml').exists()\n"
        "    return table.filter(table['age'] > above)\n"
    )
    cg = choicegraph.open(tmp_path)
    assert rows(cg, "persons")["age"].min() == 31
    assert set(rows(cg, "persons")["household"].to_list()) <= set(rows(cg, "households")["household_id"].to_list())


def test_lint_reports_names_that_cannot_be_right(tmp_path):
    bad = INPUTS.replace("links: {household: household_id}", "links: {housewhold: household_id}").replace(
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
        choicegraph.open(project(tmp_path, options="households: null"))
    with pytest.raises(DataError, match="no columns \\['NOPE'\\] to rename"):
        choicegraph.open(project(tmp_path, INPUTS.replace("TAZ: zone_id", "NOPE: zone_id")))
    (tmp_path / "inputs" / "zones.csv").unlink()
    with pytest.raises(DataError, match="zones.csv: the input file is not there"):
        choicegraph.open(tmp_path)


def test_mwcog_adds_where_persons_work_when_given_a_file(tmp_path):
    import importlib.util
    from pathlib import Path

    import choicegraph as cg

    path = Path(cg.__file__).parent / "extensions/activitysim/projects/mwcog/adapters.py"
    spec = importlib.util.spec_from_file_location("mwcog_adapters", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    persons = pl.DataFrame({"person_id": [1, 2, 3]})
    assert mod.add_workplaces(None, persons, None, tmp_path) is persons
    pl.DataFrame(
        {"person_id": [1, 2], "workplace_zone_id": [7, -1], "workplace_location_logsum": [0.5, 0.0], "x": [0, 0]}
    ).write_csv(tmp_path / "w.csv")
    out = mod.add_workplaces(None, persons, "w.csv", tmp_path)
    assert out["work_zone"].to_list() == [7, None, None] and out["workplace_location_logsum"].to_list() == [
        0.5,
        0.0,
        None,
    ]
