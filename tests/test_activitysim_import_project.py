"""`choicegraph import activitysim`: a configs folder becomes a project and a report."""

from pathlib import Path

import pytest
import yaml

from choicegraph import SpecError
from choicegraph.spec import parse_spec
from choicegraph.cli import main as cli
from choicegraph.extensions.activitysim.importer.configs import Configs
from choicegraph.extensions.activitysim.importer.project import import_project

SETTINGS = """
inherit_settings: true
models:
  - initialize_landuse
  - initialize_households
  - auto_ownership_simulate
  - free_parking
  - write_tables
input_table_list:
  - tablename: households
    filename: households.csv
    index_col: household_id
    rename_columns: {HHID: household_id, VEHICL: auto_ownership, TAZ: home_zone_id}
    keep_columns: [home_zone_id, income, auto_ownership]
  - tablename: persons
    filename: persons.csv
    index_col: person_id
    rename_columns: {PERID: person_id}
    keep_columns: [household_id, age]
  - tablename: land_use
    filename: land_use.csv
    index_col: zone_id
    rename_columns: {TAZ: zone_id}
    keep_columns: [TOTHH, county_id]
"""
AUTO_YAML = "SPEC: auto_ownership.csv\nCOEFFICIENTS: auto_ownership_coefficients.csv\n"
AUTO_SPEC = """Label,Description,Expression,cars0,cars1,cars2
util_income,income,income / 1000,,coef_inc1,coef_inc2
util_hh,zone households,TOTHH,,coef_zone,coef_zone
util_asc,constant,1,,coef_asc1,coef_asc2
"""
AUTO_COEFS = "coefficient_name,value\ncoef_inc1,0.1\ncoef_inc2,0.2\ncoef_zone,0.01\ncoef_asc1,-1\ncoef_asc2,-2\n"
FREE_YAML = (
    "SPEC: free_parking.csv\nCOEFFICIENTS: free_parking_coefficients.csv\n"
    "preprocessor:\n  SPEC: free_parking_pre\n  DF: persons\n  TABLES: [land_use]\n"
)
ANNOTATE_YAML = (
    "annotate_tables:\n  - tablename: households\n    annotate: {SPEC: annotate_households, DF: households}\n"
)
ANNOTATE = 'Description,Target,Expression\n,income_k,"(households.income / 1000).clip(lower=0)"\n'
FREE_PRE = 'Description,Target,Expression\n,county,"reindex(land_use.county_id, persons.workplace_zone_id)"\n'
FREE_SPEC = """Label,Description,Expression,free,pay
util_age,age,@df.age > 60,coef_age,0
util_county,county,@df.county == 3,coef_county,0
util_bad,not translatable,@df.age.rank(),coef_rank,0
"""
FREE_COEFS = "coefficient_name,value\ncoef_age,0.5\ncoef_rank,0.1\ncoef_county,0.3\n"


def make_configs(folder: Path) -> Path:
    folder.mkdir(parents=True)
    for name, text in {
        "settings.yaml": SETTINGS,
        "auto_ownership.yaml": AUTO_YAML,
        "auto_ownership.csv": AUTO_SPEC,
        "auto_ownership_coefficients.csv": AUTO_COEFS,
        "free_parking.yaml": FREE_YAML,
        "free_parking.csv": FREE_SPEC,
        "free_parking_coefficients.csv": FREE_COEFS,
        "free_parking_pre.csv": FREE_PRE,
        "initialize_households.yaml": ANNOTATE_YAML,
        "annotate_households.csv": ANNOTATE,
        "network_los.yaml": "taz_skims:\n  omx: skims.omx\n",
    }.items():
        (folder / name).write_text(text)
    return folder


def test_the_project_has_inputs_run_order_and_specs(tmp_path):
    out = tmp_path / "out"
    report = import_project([make_configs(tmp_path / "configs")], out, name="small")
    project = yaml.safe_load((out / "project.yaml").read_text())
    assert project["packages"] == ["activitysim"]
    assert project["inputs"]["households"]["rename"] == {
        "HHID": "household_id",
        "VEHICL": "auto_ownership_input",  # a model writes auto_ownership, so the file's is its input
        "TAZ": "home_zone_id",
    }
    assert project["inputs"]["persons"]["links"] == {"household": "household_id"}
    assert project["inputs"]["zones"]["rename"] == {"TAZ": "zone_id"}
    assert project["skims"]["omx"] == "{data_dir}/skims.omx"
    steps = yaml.safe_load((out / "packages/activitysim/package.yaml").read_text())["steps"]
    assert steps == [
        {"use": "activitysim.auto_ownership", "spec": "models/auto_ownership.yaml"},
        {"use": "activitysim.free_parking", "spec": "models/free_parking.yaml"},
    ]
    auto = yaml.safe_load((out / "packages/activitysim/models/auto_ownership.yaml").read_text())
    assert auto["alternatives"] == [0, 1, 2]  # cars0, cars1, cars2: the number of cars
    assert auto["od"] == {"orig": "chooser.home_zone_id"}
    assert any("orig.TOTHH" in t for t in auto["utilities"])
    assert "not_imported" not in auto
    ents = yaml.safe_load((out / "packages/activitysim/entities.yaml").read_text())["entities"]
    assert ents["households"]["attrs"] == ["income", "auto_ownership_input", "auto_ownership"]
    assert ents["persons"]["attrs"] == ["age", "free_parking_at_work"]  # household_id is the link
    assert ents["households"]["derived"] == {"income_k": "max(income / 1000, 0)"}  # annotate_households.csv
    assert [m.model for m in report.models if m.note.startswith("covered")] == [
        "initialize_landuse",
        "initialize_households",
        "write_tables",
    ]


def test_a_person_model_reads_its_household_by_link_name(tmp_path):
    out = tmp_path / "out"
    import_project([make_configs(tmp_path / "configs")], out, name="small")
    free = yaml.safe_load((out / "packages/activitysim/models/free_parking.yaml").read_text())
    assert free["unit"] == "persons"
    assert free["utilities"][0] == "p.coef_age[alt] * (chooser.age > 60)"
    assert free["prepare"] == {"derived": {"county": "workplace_zone_id.county_id"}}  # the preprocessor, as prepare:
    assert "p.coef_county[alt] * (chooser.county == 3)" in free["utilities"]


def test_rows_left_are_in_the_report_and_lint_fails(tmp_path, capsys):
    out = tmp_path / "out"
    report = import_project([make_configs(tmp_path / "configs")], out, name="small")
    assert [(r.model, r.label) for r in report.rows] == [("free_parking", "util_bad")]
    text = (out / "import_report.md").read_text()
    assert "| free_parking | free_parking.csv | util_bad |" in text
    free = yaml.safe_load((out / "packages/activitysim/models/free_parking.yaml").read_text())
    assert free["not_imported"][0].startswith("util_bad")
    with pytest.raises(SpecError, match="util_bad.*import_report.md"):
        parse_spec(free)
    assert cli(["lint", str(out)]) == 1
    assert "not_imported" in capsys.readouterr().out


def test_the_first_configs_folder_wins_and_settings_inherit(tmp_path):
    base = make_configs(tmp_path / "configs")
    mp = tmp_path / "configs_mp"
    mp.mkdir()
    (mp / "settings.yaml").write_text("inherit_settings: true\nhouseholds_sample_size: 50\nmodels: [free_parking]\n")
    (mp / "free_parking.csv").write_text(FREE_SPEC.splitlines()[0] + "\n" + FREE_SPEC.splitlines()[1] + "\n")
    cfgs = Configs([mp, base])
    settings = cfgs.settings()
    assert settings["models"] == ["free_parking"] and settings["households_sample_size"] == 50
    assert "input_table_list" in settings  # inherited from the next folder
    assert cfgs.path("free_parking.csv").parent == mp.resolve()
    assert cfgs.path("auto_ownership.csv").parent == base.resolve()
    out = tmp_path / "out"
    report = import_project([mp, base], out, name="small")
    assert report.rows == []  # the first folder's spec has only the row that converts
    project = yaml.safe_load((out / "project.yaml").read_text())
    assert project["options"]["households"] is None and project["inputs"]["households"]["sample"] == "{households}"


def test_the_import_command(tmp_path, capsys):
    configs = make_configs(tmp_path / "configs")
    assert cli(["import", "activitysim", str(configs), str(tmp_path / "out"), "--name", "small"]) == 0
    printed = capsys.readouterr().out
    assert "2 steps; 1 rows not converted" in printed
    assert (tmp_path / "out" / "import_report.md").is_file()


def test_a_file_the_configs_do_not_have_is_reported_not_raised(tmp_path):
    configs = make_configs(tmp_path / "configs")
    (configs / "auto_ownership.yaml").write_text(AUTO_YAML + "COEFFICIENT_TEMPLATE: missing_template.csv\n")
    (configs / "network_los.yaml").write_text("taz_skims: skims*.omx\n")
    report = import_project([configs], tmp_path / "out", name="small")
    line = next(m for m in report.models if m.model == "auto_ownership_simulate")
    assert line.note.startswith("not imported: missing_template.csv not found") and "--configs-dir" in line.note
    assert any("skims*.omx" in n for n in report.notes)
    assert "skims" not in yaml.safe_load((tmp_path / "out" / "project.yaml").read_text())


def test_a_keep_columns_entry_the_data_file_lacks_is_reported(tmp_path):
    configs = make_configs(tmp_path / "ex" / "configs")
    data = tmp_path / "ex" / "data"
    data.mkdir()
    (data / "households.csv").write_text(
        "HHID,TAZ,income\n1,1,10\n"
    )  # no VEHICL, which keep_columns names as auto_ownership
    (data / "persons.csv").write_text("PERID,household_id,age\n1,1,30\n")
    report = import_project([configs], tmp_path / "out", name="small")
    assert any("households.csv: settings keep_columns lists auto_ownership" in n for n in report.notes)
    assert not any("persons.csv" in n for n in report.notes)


def test_a_column_annotate_starts_at_a_number_and_a_model_sets_is_reported(tmp_path):
    configs = make_configs(tmp_path / "configs")
    (configs / "settings.yaml").write_text(
        SETTINGS.replace(", auto_ownership]", "]").replace("VEHICL: auto_ownership, ", "")
    )
    (configs / "annotate_households.csv").write_text(ANNOTATE + ",auto_ownership,0\n")
    out = tmp_path / "out"
    report = import_project([configs], out, name="small")
    assert any("households.auto_ownership: ActivitySim's annotate starts it at 0" in n for n in report.notes)
    # the settings keep no auto_ownership column, so the input file's is never read: nothing is renamed
    assert "auto_ownership_input" not in (out / "project.yaml").read_text()
