"""`choicegraph import activitysim`: a configs folder becomes a project and a report."""

from pathlib import Path

import pytest
import yaml

from choicegraph import SpecError
from choicegraph.core.parameters import cells, groups, parse
from choicegraph.engine import load_coefficients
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
    assert project["run"] == ["activitysim"]
    assert project["inputs"]["households"]["rename"] == {
        "HHID": "household_id",
        "VEHICL": "auto_ownership_input",  # a model writes auto_ownership, so the file's is its input
        "TAZ": "home_zone_id",
    }
    assert "links" not in project["inputs"]["persons"]  # household_id fills the link household by its name
    assert project["inputs"]["zones"]["rename"] == {"TAZ": "zone_id"}
    assert project["skims"] == "skims.omx"
    steps = yaml.safe_load((out / "packages/activitysim/package.yaml").read_text())["steps"]
    assert steps == {"models": ["auto_ownership", "free_parking"], "outputs": ["write_tables"]}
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
    ]


def test_shared_and_constrained_coefficients_are_written_as_parameters_and_fixed(tmp_path):
    configs = make_configs(tmp_path / "configs")
    (configs / "auto_ownership_coefficients.csv").write_text(
        "coefficient_name,value,constrain\ncoef_inc1,0.1,\ncoef_inc2,0.2,\ncoef_zone,0.01,\ncoef_asc1,-1,\ncoef_asc2,-2,T\n"
    )
    out = tmp_path / "out"
    report = import_project([configs], out, name="small")
    models = out / "packages/activitysim/models"
    block = yaml.safe_load((models / "auto_ownership.parameters.yaml").read_text())
    # coef_zone is one name in two cells (cars1, cars2) of the CSV: one entry that ties them
    zone = next(e for e in block["parameters"] if e["name"] == "coef_zone")
    assert zone["rows"] == {"auto_ownership": ["coef_zone"]} and zone["group"] == "one"
    assert block["fixed"] == {"auto_ownership": ["asc[2]"]}  # constrain T
    assert ("auto_ownership", 4, 5, 1) in report.ties
    assert "## Shared and fixed coefficients" in (out / "import_report.md").read_text()
    # core.parameters reads it: every cell is in one group or fixed
    table = load_coefficients(models / "auto_ownership.csv")
    found, _ = groups(parse(block["parameters"], "auto_ownership"), {"auto_ownership": table})
    fixed, _ = groups(parse([{"name": "fixed", "rows": block["fixed"]}], "fixed"), {"auto_ownership": table})
    assert {c.shown for g in found + fixed for c in g.cells} == {cell.shown for cell in cells("auto_ownership", table)}
    assert next(g for g in found if g.name == "coef_zone").cells[0].value == 0.01


def test_a_spec_that_holds_its_numbers_has_nothing_free_and_says_how_to_fit_some(tmp_path):
    configs = make_configs(tmp_path / "configs")
    spec = AUTO_SPEC
    for name, value in (("inc1", 0.1), ("inc2", 0.2), ("zone", 0.01), ("asc1", -1), ("asc2", -2)):
        spec = spec.replace(f"coef_{name}", str(value))
    (configs / "auto_ownership.csv").write_text(spec)
    out = tmp_path / "out"
    report = import_project([configs], out, name="small")
    assert [t[:3] for t in report.ties if t[0] == "auto_ownership"] == [("auto_ownership", 0, 0)]
    text = (out / "packages/activitysim/models/auto_ownership.parameters.yaml").read_text()
    assert yaml.safe_load(text)["parameters"] == []
    assert "name them under parameters: in estimation.yaml" in text
    assert "has its numbers in ActivitySim's spec itself" in (out / "import_report.md").read_text()
    free = (out / "packages/activitysim/models/free_parking.parameters.yaml").read_text()
    assert "is empty" not in free


def test_one_number_for_each_direction_is_no_tie(tmp_path):
    """trip_departure_choice has a column of numbers for each direction: the import names the row, ActivitySim not."""
    configs = make_configs(tmp_path / "configs")
    (configs / "settings.yaml").write_text(SETTINGS.replace("  - free_parking\n", "  - trip_departure_choice\n"))
    (configs / "trip_departure_choice.yaml").write_text("SPECIFICATION: trip_departure_choice.csv\n")
    (configs / "trip_departure_choice.csv").write_text(
        "Description,Expression,outbound,inbound\nstop time,stop_time_duration,1.3611,0.93302\n"
    )
    (configs / "tour_departure_and_duration_alternatives.csv").write_text("start,end\n5,5\n5,7\n")
    out = tmp_path / "out"
    import_project([configs], out, name="small")
    block = yaml.safe_load((out / "packages/activitysim/models/trip_departure_choice.parameters.yaml").read_text())
    assert block == {"parameters": [], "fixed": {"trip_departure_choice": ["coef_stop_time"]}}


def test_models_that_activitysim_gives_one_spec_and_coefficients_are_named(tmp_path):
    configs = make_configs(tmp_path / "configs")
    report = import_project([configs], tmp_path / "apart", name="small")
    assert "read the same files" not in report.markdown()
    (configs / "free_parking.yaml").write_text("include_settings: auto_ownership.yaml\n")
    report = import_project([configs], tmp_path / "out", name="small")
    said = " ".join(report.markdown().split())
    assert "auto_ownership and free_parking read the same files in ActivitySim (auto_ownership.csv, " in said
    assert "`- rows: {auto_ownership: NAME, free_parking: NAME}`" in said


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
    assert "sample" not in project and "options" not in project  # every household


def test_the_import_command(tmp_path, capsys):
    configs = make_configs(tmp_path / "configs")
    assert cli(["import", "activitysim", str(configs), str(tmp_path / "out"), "--name", "small"]) == 0
    printed = capsys.readouterr().out
    assert "3 steps; 1 rows not converted" in printed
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


OUTPUT_TABLES = """
output_tables:
  action: include
  prefix: out_
  file_type: csv
  tables:
    - checkpoints
    - land_use
    - tablename: households
      decode_columns: {home_zone_id: land_use.zone_id}
"""
MATRICES_YAML = """
CONSTANTS:
  time_periods:
    AM: {first_hour: 6, last_hour: 9}
    MD: {first_hour: 10, last_hour: 18}
    NT: {first_hour: 19, last_hour: 5}
  OCC: 3.5
MATRICES:
"""
MATRICES_PRE = """Description,Target,Expression
,tour_participants,trips.tour_id.map(tours.number_of_participants)
,is_am,"trips.depart.between(6, 9)"
"""


def _with_matrices(folder: Path) -> Path:
    """Three periods, two files each: cars, and transit by the leg of the tour."""
    make_configs(folder)
    text, rows = MATRICES_YAML, MATRICES_PRE
    for p in ("am", "md", "nt"):
        P = p.upper()
        text += f"  - file_name: car_{p}.omx\n    tables: [{{name: POOL, data_field: POOL_{P}}}]\n"
        text += f"  - file_name: bus_{p}.omx\n    tables: [{{name: RIDE, data_field: RIDE_{P}}}, {{name: BACK, data_field: BACK_{P}}}]\n"
        rows += f",POOL_{P},\"((trips.trip_mode.isin(['HOV', 'TNC'])) & is_{p}) * tour_participants / OCC\"\n"
        rows += f",RIDE_{P},((trips.trip_mode == 'PNR') & is_{p} & trips.outbound) * tour_participants\n"
        rows += f",BACK_{P},((trips.trip_mode == 'PNR') & is_{p} & ~trips.outbound) * tour_participants\n"
    (folder / "write_trip_matrices.yaml").write_text(text)
    (folder / "write_trip_matrices_annotate_trips_preprocessor.csv").write_text(rows)
    settings = folder / "settings.yaml"
    settings.write_text(
        settings.read_text().replace("  - write_tables\n", "  - write_trip_matrices\n  - write_tables\n")
    )
    return folder


def test_output_tables_become_the_write_tables_step(tmp_path):
    configs = make_configs(tmp_path / "configs")
    (configs / "settings.yaml").write_text(SETTINGS + OUTPUT_TABLES)
    out = tmp_path / "out"
    report = import_project([configs], out)
    package = out / "packages/activitysim"
    steps = yaml.safe_load((package / "package.yaml").read_text())["steps"]
    assert steps["outputs"] == ["write_tables"]
    tables = yaml.safe_load((package / "models/write_tables.yaml").read_text())
    assert tables.pop("with") == {"format": "csv"}
    assert list(tables) == ["land_use", "households"]
    assert tables["land_use"]["file"] == "out_land_use"
    # ActivitySim's names and order for the columns it knows, then the project's own
    assert tables["households"]["columns"] == [
        "household_id",
        "home_zone_id",
        "income",
        "auto_ownership",
        "auto_ownership_input",
        "income_k",
    ]
    assert any("checkpoints is not written" in line for line in report.outputs)
    assert "## What a run writes" in (out / "import_report.md").read_text()


def test_trip_matrices_are_read_from_the_preprocessors_rows(tmp_path):
    out = tmp_path / "out"
    import_project([_with_matrices(tmp_path / "configs")], out)
    package = out / "packages/activitysim"
    od = yaml.safe_load((package / "models/trip_matrices.yaml").read_text())
    assert od["od_matrices"]["period"] == "depart_period"
    assert od["classes"] == {
        "POOL": {"modes": ["HOV", "TNC"], "occupancy": {"HOV": 3.5, "TNC": 3.5}},
        "RIDE": {"modes": ["PNR"], "where": "outbound"},
        "BACK": {"modes": ["PNR"], "where": "inbound"},
    }
    steps = yaml.safe_load((package / "package.yaml").read_text())["steps"]
    assert steps["outputs"] == ["trip_matrices", "write_trip_matrices", "write_tables"]
    write = yaml.safe_load((package / "models/write_trip_matrices.yaml").read_text())
    assert write["with"] == {
        "tables": {"car_{period}.omx": {"POOL": "POOL"}, "bus_{period}.omx": {"RIDE": "RIDE", "BACK": "BACK"}},
        "periods": {"AM": "am", "MD": "md", "NT": "nt"},
        "named": "{table}",
    }
    trips = yaml.safe_load((package / "entities.yaml").read_text())["entities"]["trips"]["derived"]
    # NT runs over midnight, so it is what the others leave
    assert trips["depart_period"] == (
        "where(depart >= 6 and depart <= 9, 'AM', where(depart >= 10 and depart <= 18, 'MD', 'NT'))"
    )


def test_a_matrix_the_import_cannot_read_is_in_the_report(tmp_path):
    configs = _with_matrices(tmp_path / "configs")
    rows = configs / "write_trip_matrices_annotate_trips_preprocessor.csv"
    rows.write_text(rows.read_text().replace("& is_am & trips.outbound)", "& is_am & trips.outbound & big)"))
    report = import_project([configs], tmp_path / "out")
    assert any(line.startswith("write_trip_matrices: RIDE_AM was not converted") for line in report.outputs)
    line = next(m for m in report.models if m.model == "write_trip_matrices")
    assert line.note.startswith("not made: bus_{period}.omx does not hold the same matrices")
