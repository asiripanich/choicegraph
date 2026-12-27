"""`choicegraph import activitysim`: a configs folder becomes a project and a report."""

import re
from pathlib import Path

import pytest
import yaml

from choicegraph import SpecError
from choicegraph.cli import main as cli
from choicegraph.core.settings.parameters import cells, groups, parse
from choicegraph.engine import load_coefficients
from choicegraph.extensions.activitysim.importer.configs import NOT_FOUND, Configs
from choicegraph.extensions.activitysim.importer.project import import_project
from choicegraph.spec import parse_spec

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
    often = (out / "project.yaml").read_text().partition("concepts/packages.html\n")[2]  # comments, each a setting
    assert list(yaml.safe_load(re.sub(r"(?m)^# ", "", often))) == ["sample", "seed", "save", "map"]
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
    # core.settings.parameters reads it: every cell is in one group or fixed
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


def test_a_tour_model_reads_the_configs_periods_and_its_persons_columns(tmp_path):
    """The persons and tours files list no columns, so a column that a spec reads is one of a file: the persons' here."""
    configs = make_configs(tmp_path / "configs")
    models = SETTINGS.replace("  - free_parking\n", "  - free_parking\n  - tour_mode_choice_simulate\n")
    tables = "  - tablename: tours\n    filename: tours.csv\n    index_col: tour_id\n"
    (configs / "settings.yaml").write_text(models.replace("    keep_columns: [household_id, age]\n", "") + tables)
    (configs / "network_los.yaml").write_text("skim_time_periods: {periods: [0, 10, 24], labels: [AM, PM]}\n")
    (configs / "free_parking.csv").write_text(FREE_SPEC.replace("@df.age > 60", "@df.is_member"))
    (configs / "tour_mode_choice.yaml").write_text("SPEC: tmc.csv\nCOEFFICIENTS: free_parking_coefficients.csv\n")
    (configs / "tmc.csv").write_text(
        "Label,Description,Expression,car,bus\nutil_a,a,df.is_member,coef_age,0\nutil_b,b,df.has_bike,coef_age,0\n"
    )
    import_project([configs], tmp_path / "out", name="small")
    package = tmp_path / "out/packages/activitysim"
    derived = yaml.safe_load((package / "models/tour_mode_choice.yaml").read_text())["prepare"]["derived"]
    assert derived["out_period"] == "where(start <= 10, 'AM', 'PM')"
    assert derived["in_period"] == "where(end <= 10, 'AM', 'PM')"
    assert derived["is_member"] == "person.is_member"
    entities = yaml.safe_load((package / "entities.yaml").read_text())["entities"]
    assert "is_member" in entities["persons"]["attrs"]
    assert "has_bike" in entities["tours"]["attrs"] and "is_member" not in entities["tours"]["attrs"]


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
    settings = cfgs.yaml("settings")
    assert settings["models"] == ["free_parking"] and settings["households_sample_size"] == 50
    assert "input_table_list" in settings  # inherited from the next folder
    assert cfgs.path("free_parking.csv").parent == mp.resolve()
    assert cfgs.path("auto_ownership.csv").parent == base.resolve()
    out = tmp_path / "out"
    report = import_project([mp, base], out, name="small")
    assert report.rows == []  # the first folder's spec has only the row that converts
    project = yaml.safe_load((out / "project.yaml").read_text())
    assert "sample" not in project and "options" not in project  # every household


def test_a_models_yaml_inherits_as_activitysim_has_it(tmp_path):
    """From the folder after it, and from there by another name: each key as the first that sets it has it."""
    yamls = {
        "a/tours.yaml": "inherit_settings: True\nSPEC: mine.csv\n",
        "b/tours.yaml": "inherit_settings: usual.yaml\nSPEC: b.csv\nCONSTANTS: {speed: 3.5}\n",
        "b/usual.yaml": "CONSTANTS: {speed: 9.0, more: 1.0}\nCOEFFICIENTS: usual.csv\n",
        "c/tours.yaml": "LOGIT_TYPE: MNL\n",
        "c/usual.yaml": "LOGIT_TYPE: MNL\n",
        "c/own.yaml": "inherit_settings: own.yaml\n",
    }
    for name, text in yamls.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    cfgs = Configs([tmp_path / folder for folder in "abc"])
    assert cfgs.yaml("tours") == {"SPEC": "mine.csv", "CONSTANTS": {"speed": 3.5}, "COEFFICIENTS": "usual.csv"}
    with pytest.raises(SpecError, match="own.yaml inherits its settings from itself"):
        cfgs.yaml("own")


def test_a_key_written_twice_in_a_config_keeps_its_last_value(tmp_path):
    (tmp_path / "m.yaml").write_text("SPEC: a.csv\nLOGIT_TYPE: MNL\nSPEC: b.csv\n")
    assert Configs([tmp_path]).yaml("m") == {"SPEC": "b.csv", "LOGIT_TYPE": "MNL"}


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


def test_every_skim_file_that_the_configs_list_is_kept(tmp_path):
    configs, data = make_configs(tmp_path / "configs"), tmp_path / "data"
    data.mkdir()
    for name in ("road.omx", "bus_am.omx", "bus_pm.omx"):
        (data / name).write_bytes(b"")
    (configs / "network_los.yaml").write_text("taz_skims:\n  - road.omx\n  - bus_*.omx\n")
    import_project([configs], tmp_path / "out", name="small")
    skims = yaml.safe_load((tmp_path / "out" / "project.yaml").read_text())["skims"]
    assert skims == {"store": "skims", "omx": ["road.omx", "bus_am.omx", "bus_pm.omx"]}


@pytest.mark.parametrize(
    "asim, files, why",
    [
        (
            "auto_ownership_simulate",
            {"auto_ownership_coefficients.csv": AUTO_COEFS + "coef_new,\n"},
            "auto_ownership_coefficients.csv: coefficient coef_new has no value",
        ),
        (
            "trip_scheduling_choice",  # its alternatives are made of the longest tour, which this file gives
            {
                "trip_scheduling_choice.yaml": "SPEC: trip_scheduling_choice.csv\n",
                "trip_scheduling_choice.csv": "Description,Expression,stage_one\nlength,main_leg_duration,1\n",
            },
            f"tour_departure_and_duration_alternatives.csv {NOT_FOUND}",
        ),
        (
            "trip_purpose",
            {"trip_purpose.yaml": "PROBS_SPEC: shares.csv\n"},
            f"shares.csv {NOT_FOUND}",
        ),
        (
            "stop_frequency",
            {
                "stop_frequency.yaml": "SEGMENT_COL: primary_purpose\n"
                "SPEC_SEGMENTS: [{primary_purpose: work, SPEC: stops_work.csv}]\n",
                "stops_work.csv": "Description,Expression,none,one\nno number to write,1,inf,inf\n",
            },
            "cannot read term '1e309'",
        ),
        (
            "stop_frequency",
            {
                "stop_frequency.yaml": "SEGMENT_COL: primary_purpose\nSPEC_SEGMENTS:\n"
                "- {primary_purpose: work, SPEC: stops_work.csv}\n- {primary_purpose: school, SPEC: stops_school.csv}\n",
                "stops_work.csv": "Description,Expression,none,one\nout,df.outbound,0.5,0.5\n",
            },
            f"stops_school.csv {NOT_FOUND}",
        ),
        ("compute_accessibility", {}, f"accessibility.csv {NOT_FOUND}"),
    ],
)
def test_a_model_that_cannot_be_converted_is_a_line_of_the_report(tmp_path, asim, files, why):
    configs = make_configs(tmp_path / "configs")
    (configs / "settings.yaml").write_text(SETTINGS.replace("  - free_parking\n", f"  - free_parking\n  - {asim}\n"))
    for name, text in files.items():
        (configs / name).write_text(text)
    out = tmp_path / "out"
    report = import_project([configs], out)
    assert asim in report.not_imported and "free_parking" not in report.not_imported
    line = next(m for m in report.models if m.model == asim)
    assert line.note == f"not imported: {why}"
    stub = yaml.safe_load((out / f"packages/activitysim/models/{line.step}.yaml").read_text())
    assert stub["not_imported"] == [why]


def test_a_keep_columns_entry_the_data_file_lacks_is_reported(tmp_path):
    configs = make_configs(tmp_path / "ex" / "configs")
    data = tmp_path / "ex" / "data"
    data.mkdir()
    (data / "households.csv").write_text(
        "HHID,TAZ,income\n1,1,10\n"
    )  # no VEHICL, which keep_columns names as auto_ownership
    (data / "persons.csv").write_text("PERID,household_id,age,AGEP\n1,1,30,31\n")
    settings = yaml.safe_load(SETTINGS)
    settings["input_table_list"][0]["rename_columns"]["hinc"] = "income"  # the file has the new name already
    settings["input_table_list"][1] |= {
        "rename_columns": {"AGEP": "age", "PERID": "person_id"},
        "drop_columns": ["age"],
    }
    (configs / "settings.yaml").write_text(yaml.safe_dump(settings))
    report = import_project([configs], tmp_path / "out", name="small")
    assert "hinc" not in (tmp_path / "out/project.yaml").read_text()
    assert any("households: households.csv has no " in n and "hinc" in n for n in report.notes)
    assert any("households.csv: settings keep_columns lists auto_ownership" in n for n in report.notes)
    assert ["its age" in n for n in report.notes if "persons.csv" in n] == [True]
    assert not any("keep_columns lists income" in n for n in report.notes)


def _with_persons_rows(folder: Path, rows: str) -> Path:
    """make_configs whose persons have weekly hours, and an annotate file with these rows."""
    configs = make_configs(folder)
    settings = yaml.safe_load(SETTINGS)
    settings["input_table_list"][1]["keep_columns"].append("hours")
    (configs / "settings.yaml").write_text(yaml.safe_dump(settings))
    more = "  - {tablename: persons, annotate: {SPEC: annotate_persons, DF: persons}}\n"
    (configs / "initialize_households.yaml").write_text(ANNOTATE_YAML + more)
    (configs / "annotate_persons.csv").write_text("Description,Target,Expression\n" + rows)
    return configs


def _derived(out: Path, table: str) -> dict[str, str]:
    entities = yaml.safe_load((out / "packages/activitysim/entities.yaml").read_text())["entities"]
    return entities[table]["derived"]


OTHER_HOURS = ',other_hours,"np.where(persons.hours != 40, 1, 0)"\n'  # 1 for a blank, which pandas has unequal to 40
SETTLED = "where(not where(hours == 40, True, False), 1, 0)"


@pytest.mark.parametrize(
    "test",
    [
        "persons.hours.isna()",
        "pd.isna(persons.hours)",
        "np.isnan(persons.hours)",
        "persons['hours'].fillna(0)",
        'pd.notna(persons[""hours""])',
    ],
)
def test_a_column_that_a_row_tests_for_a_blank_may_be_one(tmp_path, test):
    configs = _with_persons_rows(tmp_path / "configs", f'{OTHER_HOURS},tested,"{test}"\n')
    import_project([configs], tmp_path / "out")
    assert _derived(tmp_path / "out", "persons")["other_hours"] == SETTLED


def test_another_person_that_a_spec_asks_for_may_have_a_blank(tmp_path):
    """other_than counts the household's persons whose hours are not 40, and those with a blank are among them."""
    configs = _with_persons_rows(tmp_path / "configs", ",no_hours,persons.hours.isna()\n")
    row = 'util_other,,"@other_than(df.household_id, df.hours != 40)",coef_age,0\n'
    (configs / "free_parking.csv").write_text(FREE_SPEC.partition("util_bad")[0] + row)
    import_project([configs], tmp_path / "out")
    [count] = [text for text in _derived(tmp_path / "out", "households").values() if "count(" in text]
    assert count == "count(members, not where(hours == 40, True, False) and workplace_zone_id >= 0)"


def test_a_column_with_an_empty_cell_in_the_data_file_may_be_a_blank(tmp_path):
    """No row of the configs tests hours. The data file is looked at where it is next to the configs, as in the examples."""
    configs = _with_persons_rows(tmp_path / "ex" / "configs", OTHER_HOURS)
    report = import_project([configs], tmp_path / "unseen")
    assert _derived(tmp_path / "unseen", "persons")["other_hours"] == "where(hours != 40, 1, 0)"
    assert any(n.startswith("households.csv, persons.csv, land_use.csv: not in the data folder") for n in report.notes)
    settings = yaml.safe_load((configs / "settings.yaml").read_text())
    settings["input_table_list"][1]["rename_columns"]["WKHP"] = "hours"
    (configs / "settings.yaml").write_text(yaml.safe_dump(settings))
    (configs.parent / "data").mkdir()
    for cell, ours in (("", SETTLED), ("20", "where(hours != 40, 1, 0)")):
        persons = f"PERID,household_id,age,WKHP\n1,1,30,40\n2,1,8,{cell}\n"
        (configs.parent / "data" / "persons.csv").write_text(persons)
        out = tmp_path / f"seen{cell}"
        report = import_project([configs], out)
        assert _derived(out, "persons")["other_hours"] == ours
        assert any(n.startswith("households.csv, land_use.csv: not in the data folder") for n in report.notes)


@pytest.mark.parametrize(
    "row, rule",
    [
        ("@df.hours < 30", "not isnull(chooser.hours) and chooser.hours < 30"),
        ("hours != 40", "isnull(chooser.hours) or chooser.hours != 40"),
        ("@df.hours.fillna(0) < 30", "where(isnull(chooser.hours), 0, chooser.hours) < 30"),
    ],
)
def test_a_999_row_reads_an_empty_cell_of_the_data_file_as_pandas_does(tmp_path, row, rule):
    """A rule that a blank decides would stop the run."""
    configs = _with_persons_rows(tmp_path / "ex" / "configs", "")
    (configs / "free_parking.csv").write_text(FREE_SPEC.partition("util_bad")[0] + f"util_off,,{row},,-999\n")
    (configs.parent / "data").mkdir()
    (configs.parent / "data" / "persons.csv").write_text("PERID,household_id,age,hours\n1,1,30,40\n2,1,8,\n")
    import_project([configs], tmp_path / "out")
    spec = yaml.safe_load((tmp_path / "out/packages/activitysim/models/free_parking.yaml").read_text())
    assert spec["availability"] == {"pay": f"not ({rule})"}


@pytest.mark.parametrize(
    "row, rule",
    [
        ("@df.hours < 30", "not isnull(chooser.hours) and chooser.hours < 30"),
        ("half_hours != 20", "isnull(chooser.half_hours) or chooser.half_hours != 20"),
        ("@df.workplace_zone_id > 0", "chooser.workplace_zone_id > 0"),  # false for an empty link as it is
        (
            "@np.where(df.age > 30, df.workplace_zone_id, 0) > 0",
            "not isnull({0}) and {0} > 0".format("where(chooser.age > 30, chooser.workplace_zone_id, 0)"),
        ),
    ],
)
def test_a_999_row_reads_the_blanks_that_the_configs_test_for_or_make_as_pandas_does(tmp_path, row, rule):
    """No data file is there to say which columns have empty cells."""
    rows = ",no_hours,persons.hours.isna()\n,half_hours,persons.hours / 2\n"
    configs = _with_persons_rows(tmp_path / "configs", rows)
    (configs / "free_parking.csv").write_text(FREE_SPEC.partition("util_bad")[0] + f'util_off,,"{row}",,-999\n')
    import_project([configs], tmp_path / "out")
    spec = yaml.safe_load((tmp_path / "out/packages/activitysim/models/free_parking.yaml").read_text())
    assert spec["availability"] == {"pay": f"not ({rule})"}


def test_the_data_file_says_which_columns_have_fractions_and_which_are_true_or_false(tmp_path):
    """The configs do not say it, and pandas cuts wage off in .astype(int) and makes True + True one True."""
    rows = ",whole_wage,persons.wage.astype(int)\n,whole_age,persons.age.astype(int)\n,either,persons.licence + persons.card\n"
    rows += (
        ",whole_size,persons.size.astype(int)\n"  # the households' size is a whole number, and a kind goes by the name
    )
    configs = _with_persons_rows(tmp_path / "ex" / "configs", rows)
    settings = yaml.safe_load((configs / "settings.yaml").read_text())
    settings["input_table_list"][1]["keep_columns"] += ["wage", "licence", "card", "size"]
    (configs / "settings.yaml").write_text(yaml.safe_dump(settings))
    report = import_project([configs], tmp_path / "unseen")
    made = _derived(tmp_path / "unseen", "persons")
    assert (made["whole_wage"], made["either"]) == ("wage", "licence + card")
    assert any("`x.astype(int)` keeps the fraction" in note for note in report.notes)
    (configs.parent / "data").mkdir()
    persons = "PERID,household_id,age,wage,licence,card,size\n1,1,30,10.9,True,True,1.5\n2,1,8,-7.2,True,False,2\n"
    (configs.parent / "data" / "persons.csv").write_text(persons)
    (configs.parent / "data" / "households.csv").write_text("household_id,size\n1,2\n")
    import_project([configs], tmp_path / "seen")
    made = _derived(tmp_path / "seen", "persons")
    assert made["whole_wage"] == "where(wage >= 0, wage // 1, -(-wage // 1))"
    assert (made["whole_age"], made["either"], made["whole_size"]) == ("age", "licence or card", "size")


def test_a_column_with_blanks_that_the_file_gives_again_has_them_under_its_other_name(tmp_path):
    """The rows before it, and persons.hours after it, read the data file's column, which is hours_input here."""
    configs = _with_persons_rows(tmp_path / "configs", f"{OTHER_HOURS},hours,persons.hours.fillna(0)\n")
    import_project([configs], tmp_path / "out")
    assert _derived(tmp_path / "out", "persons")["other_hours"] == SETTLED.replace("hours", "hours_input")


def test_a_model_reads_a_later_models_column_as_annotate_starts_it(tmp_path):
    """ARC: a household has 0 cars until auto ownership has run, and the models before it read that."""
    configs = make_configs(tmp_path / "configs")
    settings = SETTINGS.replace(", auto_ownership]", "]").replace("VEHICL: auto_ownership, ", "")
    settings = yaml.safe_load(settings) | {"models": ["free_parking", "auto_ownership_simulate"]}
    (configs / "settings.yaml").write_text(yaml.safe_dump(settings))
    (configs / "annotate_households.csv").write_text(ANNOTATE + ",auto_ownership,0\n")
    (configs / "free_parking_pre.csv").write_text(
        FREE_PRE + ',one_car,"reindex(households.auto_ownership, df.household_id) == 1"\n'
    )
    (configs / "free_parking.csv").write_text(
        FREE_SPEC + "u,no cars,auto_ownership == 0,coef_age,0\nv,one car,one_car,coef_age,0\n"
    )
    out = tmp_path / "out"
    import_project([configs], out, name="small")
    # the settings keep no auto_ownership column, so the input file's is never read: nothing is renamed
    assert "auto_ownership_input" not in (out / "project.yaml").read_text()
    package = out / "packages/activitysim"
    households = yaml.safe_load((package / "entities.yaml").read_text())["entities"]["households"]
    assert households["derived"]["auto_ownership_input"] == "0" and "auto_ownership" not in households["derived"]
    free = yaml.safe_load((package / "models/free_parking.yaml").read_text())
    assert free["prepare"]["derived"]["one_car"] == "household.auto_ownership_input == 1"
    assert "p.coef_age[alt] * (household.auto_ownership_input == 0)" in free["utilities"]


def test_an_annotate_row_reads_a_later_models_column_as_it_is_when_the_row_runs(tmp_path):
    """The table has the data file's cars while the file's rows run, a bare name the ones that the file gives, and neither
    those that auto ownership chooses later."""
    configs = make_configs(tmp_path / "configs")
    cars = "households.auto_ownership"
    rows = f',had_car,{cars} > 0\n,auto_ownership,"{cars}.clip(0, 4)"\n,had_no_car,{cars} == 0\n,no_car,auto_ownership == 0\n'
    (configs / "annotate_households.csv").write_text(ANNOTATE + rows)
    import_project([configs], tmp_path / "out")
    inputs = yaml.safe_load((tmp_path / "out/project.yaml").read_text())["inputs"]
    assert inputs["households"]["rename"]["VEHICL"] == "auto_ownership_data"
    households = yaml.safe_load((tmp_path / "out/packages/activitysim/entities.yaml").read_text())["entities"][
        "households"
    ]
    assert {
        c: households["derived"].get(c)
        for c in ("had_car", "had_no_car", "auto_ownership_input", "no_car", "auto_ownership")
    } == {
        "had_car": "auto_ownership_data > 0",
        "had_no_car": "auto_ownership_data == 0",
        "auto_ownership_input": "min(max(auto_ownership_data, 0), 4)",
        "no_car": "auto_ownership_input == 0",
        "auto_ownership": None,  # the model's
    }


def test_a_column_that_a_second_annotate_file_changes_is_the_input_files_under_another_name(tmp_path):
    """The first file only copies it, which changes nothing."""
    configs = make_configs(tmp_path / "configs")
    more = "  - {tablename: households, annotate: {SPEC: annotate_more}}\n"
    (configs / "initialize_households.yaml").write_text(ANNOTATE_YAML + more)
    (configs / "annotate_households.csv").write_text("Description,Target,Expression\n,income,households.income\n")
    (configs / "annotate_more.csv").write_text(
        'Description,Target,Expression\n,income,"np.where(households.income < 0, 0, households.income)"\n'
    )
    out = tmp_path / "out"
    import_project([configs], out, name="small")
    inputs = yaml.safe_load((out / "project.yaml").read_text())["inputs"]
    assert inputs["households"]["rename"]["income"] == "income_input"
    households = yaml.safe_load((out / "packages/activitysim/entities.yaml").read_text())["entities"]["households"]
    assert "income_input" in households["attrs"]
    assert households["derived"]["income"] == "where(income_input < 0, 0, income_input)"


def test_a_column_that_a_file_copies_and_then_changes_is_the_input_files_under_another_name(tmp_path):
    """The project read the data file's age under that name, and the row that changes it did nothing."""
    configs = _with_persons_rows(tmp_path / "configs", ',age,persons.age\n,age,"np.where(persons.hours > 0, 40, 10)"\n')
    import_project([configs], tmp_path / "out")
    persons = yaml.safe_load((tmp_path / "out/project.yaml").read_text())["inputs"]["persons"]
    assert persons["rename"]["age"] == "age_input"
    assert _derived(tmp_path / "out", "persons")["age"] == "where(hours > 0, 40, 10)"


def test_a_column_given_again_after_a_model_is_left_since_the_models_before_read_it(tmp_path):
    """income_k is annotate_households.csv's, and the data file has income."""
    configs = make_configs(tmp_path / "configs")
    (configs / "auto_ownership.yaml").write_text(AUTO_YAML + "annotate_households: {SPEC: annotate_late}\n")
    rows = ",income_k,households.income_k * 2\n,income,0\n,cars_k,households.auto_ownership * 1000\n"
    (configs / "annotate_late.csv").write_text("Description,Target,Expression\n" + rows)
    report = import_project([configs], tmp_path / "out")
    left = {row.label: row.reason for row in report.rows if row.file == "annotate_late"}
    assert set(left) == {"income_k", "income"}
    assert "the models that run before it would read this one" in left["income"]


def test_a_column_that_a_persons_and_a_households_model_read_is_the_households(tmp_path):
    """The settings list no columns of either table, and no file says which of them has num_workers."""
    configs = make_configs(tmp_path / "configs")
    settings = yaml.safe_load(SETTINGS)
    for table in settings["input_table_list"][:2]:
        del table["keep_columns"]
    settings["models"] = ["free_parking", "joint_tour_frequency"]
    (configs / "settings.yaml").write_text(yaml.safe_dump(settings))
    (configs / "free_parking.csv").write_text(FREE_SPEC + "util_w,workers,num_workers > 1,coef_age,0\n")
    (configs / "joint_tour_frequency.yaml").write_text(AUTO_YAML)
    (configs / "auto_ownership.csv").write_text(AUTO_SPEC + "util_w,workers,num_workers,,coef_inc1,coef_inc2\n")
    out = tmp_path / "out"
    import_project([configs], out, name="small")
    data = out / "packages/activitysim"
    entities = yaml.safe_load((data / "entities.yaml").read_text())["entities"]
    assert "num_workers" in entities["households"]["attrs"] and "num_workers" not in entities["persons"]["attrs"]
    spec = yaml.safe_load((data / "models/free_parking.yaml").read_text())
    assert spec["prepare"]["derived"]["num_workers"] == "household.num_workers"


def test_a_trip_purpose_reads_what_the_annotate_files_and_its_own_counts_make(tmp_path):
    """A column that annotate_persons.csv changes is read as it leaves it, and a count of the household's persons is a
    column of the household."""
    configs = make_configs(tmp_path / "configs")
    (configs / "settings.yaml").write_text(SETTINGS.replace("  - write_tables\n", "  - trip_purpose\n"))
    for name, text in {
        "initialize_households.yaml": ANNOTATE_YAML + "  - {tablename: persons, annotate: {SPEC: annotate_persons}}\n",
        "annotate_persons.csv": 'Description,Target,Expression\n,age,"np.where(persons.age > 90, 90, persons.age)"\n',
        "trip_purpose.yaml": "PROBS_SPEC: shares.csv\npreprocessor: {SPEC: trip_purpose_pre}\n",
        "trip_purpose_pre.csv": "Description,Target,Expression\n"
        ',how_old,"reindex(persons.age, df.person_id)"\n'
        ",_COUNT,\"lambda exp, persons: persons.query(exp).groupby('household_id').size()\"\n"
        ",kids,\"reindex_i(_COUNT('age < 16', persons), df.household_id)\"\n",
        "shares.csv": "primary_purpose,work\nwork,1\n",
    }.items():
        (configs / name).write_text(text)
    out = tmp_path / "out"
    import_project([configs], out)
    entities = yaml.safe_load((out / "packages/activitysim/entities.yaml").read_text())["entities"]
    assert entities["persons"]["derived"]["age"] == "where(age_input > 90, 90, age_input)"
    assert entities["households"]["derived"]["n_age_16"] == "count(members, age < 16)"
    spec = yaml.safe_load((out / "packages/activitysim/models/trip_purpose.yaml").read_text())
    assert spec["prepare"]["derived"] == {"how_old": "person.age", "kids": "person.household.n_age_16"}


def test_a_models_yaml_of_another_name_is_read_whole(tmp_path):
    """settings.yaml's names are not always the yaml's: auto_ownership_simulate reads auto_ownership.yaml, and
    atwork_subtour_scheduling reads tour_scheduling_atwork.yaml."""
    configs = make_configs(tmp_path / "configs")
    (configs / "settings.yaml").write_text(SETTINGS.replace("  - write_tables\n", "  - atwork_subtour_scheduling\n"))
    (configs / "auto_ownership.yaml").write_text(AUTO_YAML + "MY_OWN: 3\n")
    (configs / "tour_scheduling_atwork.yaml").write_text("annotate_persons: {SPEC: annotate_persons_atwork}\n")
    (configs / "annotate_persons_atwork.csv").write_text("Description,Target,Expression\n,old,persons.age > 60\n")
    out = tmp_path / "out"
    report = import_project([configs], out)
    assert "auto_ownership_simulate: the import does not read `MY_OWN: 3`" in report.notes
    persons = yaml.safe_load((out / "packages/activitysim/entities.yaml").read_text())["entities"]["persons"]
    assert persons["derived"] == {"old": "age > 60"}


OUTPUT_TABLES = """
output_tables:
  action: include
  prefix: out_
  file_type: csv
  tables:
    - checkpoints
    - land_use
    - tablename: households
      decode_columns: {home_zone_id: nonnegative | land_use.zone_id, income: land_use.county}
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
    (configs / "settings.yaml").write_text(SETTINGS + OUTPUT_TABLES + "recode_pipeline_columns: True\n")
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
    assert "write_tables: households has no sample_rate, which ActivitySim writes there" in report.outputs
    assert any("`decode_columns` (income: land_use.county) is not read" in line for line in report.outputs)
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


def test_a_matrix_of_more_than_one_class_or_of_other_ends_is_in_the_report(tmp_path):
    configs = _with_matrices(tmp_path / "configs")
    matrices = configs / "write_trip_matrices.yaml"
    text = re.sub(
        r"name: BACK, data_field: BACK_(\w+)}",
        r"name: BACK, data_field: BACK_\1, origin: lot}, {name: RIDE, data_field: BACK_\1}",
        matrices.read_text(),
    )
    matrices.write_text(text + "HH_EXPANSION_WEIGHT_COL: weight\n")
    report = import_project([configs], tmp_path / "out")
    lines = "\n".join(report.outputs)
    assert "leaves out BACK_AM, which ActivitySim adds up in BACK from lot to destination" in lines
    assert "leaves out BACK_AM, which ActivitySim adds up in RIDE from origin to destination" in lines
    assert "`HH_EXPANSION_WEIGHT_COL: weight` is not read" in lines
