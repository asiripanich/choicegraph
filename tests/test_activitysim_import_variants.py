"""The import of configs that are not quite one of ActivitySim's examples, as a real region's are: what it cannot convert
rightly is in the report."""

import re
from pathlib import Path

import polars as pl
import pytest
import yaml

from choicegraph.core.lint.graph import describe
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.extensions.activitysim.importer.project import import_project
from choicegraph.extensions.activitysim.importer.report import Report
from choicegraph.spec import parse_spec
from mtcdata import asim_configs

EXTENDED = ("prototype_mtc_extended", "prototype_mtc")
MTC = ("prototype_mtc",)


def variant(folder: Path, examples: tuple[str, ...], models: list[str], files: dict[str, str]) -> Report:
    """The import of the examples' configs with these files in place of theirs, for these models alone, to folder/out."""
    mine = folder / "configs"
    mine.mkdir()
    for name, text in {"settings.yaml": yaml.dump({"inherit_settings": True, "models": models}), **files}.items():
        (mine / name).write_text(text, encoding="utf-8")
    return import_project([mine, *map(asim_configs, examples)], folder / "out")


def model(folder: Path, name: str) -> dict:
    """A model's file in the project, the step's settings and the spec in one."""
    text = (folder / "out/packages/activitysim/models" / f"{name}.yaml").read_text(encoding="utf-8")
    return {k: v for part in yaml.safe_load_all(text) for k, v in part.items()}


def left(report: Report) -> set[tuple[str, str]]:
    """The rows that were not converted. Without those of the extended example's mode choice, which read vehicles that these
    projects have no model for: it is imported for the logsums of school_location."""
    return {(row.model, row.label) for row in report.rows if row.model != "tour_mode_choice"}


def theirs(example: str, name: str) -> str:
    return (asim_configs(example) / name).read_text(encoding="utf-8")


def test_who_escorts_whom_to_school_is_as_the_yaml_says(tmp_path):
    more = "GENDER_WEIGHT: 50.0\nCHAPERONE_AGE_CUTOFF: 21\nESCORTEE_AGE_CUTOFF: 16\nAGE_COLUMN: years\n"
    yml = theirs("prototype_mtc_extended", "school_escorting.yaml").replace("NUM_CHAPERONES: 2", "NUM_CHAPERONES: 1")
    report = variant(tmp_path, EXTENDED, ["school_escorting"], {"school_escorting.yaml": yml + more})
    assert model(tmp_path, "school_escort_participants") == {
        "with": {"gender_weight": 50.0, "chaperone_age_cutoff": 21}  # 16 is what the step has
    }
    assert "school_escorting: the import does not read `NUM_CHAPERONES: 1`, `AGE_COLUMN: years`" in report.notes


def test_lint_names_the_rows_left_in_every_kind_of_file(tmp_path):
    bad = ",{0},persons.age.rank()\n"
    names = {
        "annotate_persons.csv": "prototype_mtc",
        "cdap_indiv_and_hhsize1.csv": "prototype_mtc",
        "annotate_proto_households.csv": "prototype_mtc_extended",
    }
    files = {name: theirs(example, name).rstrip("\n") + "\n" for name, example in names.items()}
    files["annotate_persons.csv"] += bad.format("left_a")
    files["annotate_proto_households.csv"] += bad.format("left_b").replace("persons.age", "households.income")
    files["cdap_indiv_and_hhsize1.csv"] += "left_c,persons.age.rank(),coef_full_time_worker_asc_M,,\n"
    models = ["initialize_households", "compute_disaggregate_accessibility", "school_location", "cdap"]
    report = variant(tmp_path, EXTENDED, models, files)
    assert {label for _, label in left(report)} == {"left_a", "left_b", "left_c"}
    problems = "\n".join(describe(tmp_path / "out").problems)
    for row in ("persons: the ActivitySim import could not convert left_a of annotate_persons", "left_b of", "left_c"):
        assert row in problems


def test_a_row_or_a_file_that_cannot_be_read_does_not_end_the_import(tmp_path):
    """A made-up household is in no zone yet, one file is not there, and one has another header."""
    proto = theirs("prototype_mtc_extended", "annotate_proto_households.csv").rstrip("\n") + "\n"
    zone = '"reindex(land_use.area_type, households.home_zone_id) < 4"'
    files = {
        "annotate_proto_households.csv": proto + f",urban,{zone}\n,rich,households.income > 90000\n",
        "annotate_landuse.csv": "Description,target,Expression\n,x,land_use.TOTHH\n",
        "school_location.yaml": theirs("prototype_mtc", "school_location.yaml").replace("_school\n", "_pupils\n"),
        "school_escorting.yaml": "ALTS: ways.csv\n",
    }
    models = ["initialize_landuse", "compute_disaggregate_accessibility", "school_location", "school_escorting"]
    report = variant(tmp_path, EXTENDED, models, files)
    assert left(report) == {
        ("annotate_proto_households", "urban"),
        ("annotate_landuse", "all of it"),
        ("annotate_persons_pupils", "all of it"),
        ("school_escorting", "all of it"),
    }
    problems = "\n".join(describe(tmp_path / "out").problems)
    for why in (
        "urban of annotate_proto_households: it reads home_zone_id.area_type, which a made-up row has only once it is",
        "annotate_landuse: annotate_landuse.csv has no column Target",
        "annotate_persons_pupils: annotate_persons_pupils not found in the configs folders",
        "school_escorting: ways.csv not found in the configs folders",
    ):
        assert why in problems


def test_a_file_that_excel_saved_reads_the_same(tmp_path):
    """Excel puts a byte order mark before the first name."""
    alts = "non_mandatory_tour_frequency_alternatives.csv"
    variant(tmp_path, EXTENDED, ["non_mandatory_tour_frequency"], {alts: "\ufeff" + theirs("prototype_mtc", alts)})
    spec = str(model(tmp_path, "non_mandatory_tour_frequency"))
    assert "alt.escort" in spec and "chooser.escort " not in spec


def test_a_setting_is_read_under_its_older_name_and_a_preprocessor_may_be_a_list(tmp_path):
    def given(name: str) -> str:
        return theirs("prototype_mtc", name)

    trips = "".join(
        line
        for line in given("trip_destination.yaml").splitlines(keepends=True)
        if not line.startswith(("SPEC:", "SAMPLE_SPEC:"))  # DESTINATION_SPEC and DESTINATION_SAMPLE_SPEC stay
    )
    parking = re.sub(
        r"\npreprocessor:\n(  .*\n)+", "\npreprocessor: [{SPEC: one}, {SPEC: two}]\n", given("free_parking.yaml")
    )
    *first, last = given("free_parking_annotate_persons_preprocessor.csv").rstrip("\n").splitlines(keepends=True)
    files = {
        "trip_destination.yaml": trips,
        "free_parking.yaml": parking,
        "one.csv": "".join(first),
        "two.csv": first[0] + last + "\n",
    }
    models = ["trip_destination", "free_parking"]
    made = []
    for folder, changed in ((tmp_path / "plain", {}), (tmp_path / "other", files)):
        folder.mkdir()
        assert not variant(folder, MTC, models, changed).rows
        made.append([model(folder, name) for name in (*models, "trip_destination_sample")])
    assert made[0] == made[1]


def test_a_setting_that_the_step_does_otherwise_is_in_the_report(tmp_path):
    files = {
        "tour_mode_choice.yaml": theirs("prototype_mtc", "tour_mode_choice.yaml")
        + "nontour_preprocessor: {SPEC: trip_purpose_annotate_trips_preprocessor}\n",
        "mandatory_tour_scheduling.yaml": theirs("prototype_mtc", "mandatory_tour_scheduling.yaml").replace(
            "work: workplace_zone_id", "work: home_zone_id"
        ),
    }
    report = variant(tmp_path, MTC, ["mandatory_tour_scheduling", "tour_mode_choice_simulate"], files)
    assert [(row.model, row.label) for row in report.rows] == [("tour_mode_choice_simulate", "nontour_preprocessor")]
    assert any("nontour_preprocessor" in problem for problem in describe(tmp_path / "out").problems)
    assert any("`DESTINATION_FOR_TOUR_PURPOSE: {'work': 'home_zone_id'" in note for note in report.notes)


def test_tours_are_made_and_numbered_as_the_alternatives_file_has_them(tmp_path):
    """Its columns in another order, and at-work subtours of one type more."""
    alts = ["joint_tour_frequency_alternatives.csv", "atwork_subtour_frequency_alternatives.csv"]
    joint, subtours = (theirs("prototype_mtc", name).partition("alt,")[2] for name in alts)
    rows = subtours.splitlines()
    files = {
        alts[0]: "alt," + joint.replace("shopping,othmaint", "othmaint,shopping"),
        alts[1]: "\n".join([f"alt,{rows[0]},gym", *(f"{row},0" for row in rows[1:])]) + "\n",
    }
    report = variant(tmp_path, MTC, ["joint_tour_frequency", "atwork_subtour_frequency"], files)
    assert model(tmp_path, "joint_tour_frequency")["with"] == {
        "order": ["othmaint", "shopping", "eatout", "social", "othdiscr"]
    }
    why = "the project's step makes no tours of this type, only eat, business, maint"
    assert ("gym", why) in [(row.label, row.reason) for row in report.rows]


def test_a_count_of_all_the_tours_so_far_is_left_while_later_models_make_more(tmp_path):
    annotate = theirs("prototype_mtc", "annotate_persons_mtf.csv").rstrip("\n") + "\n"
    count = "tours.groupby('person_id').size().reindex(persons.index).fillna(0)"
    models = ["mandatory_tour_frequency", "atwork_subtour_frequency"]
    files = {"annotate_persons_mtf.csv": f'{annotate},num_all,"{count}"\n'}
    report = variant(tmp_path, MTC, models, files)
    (row,) = (row for row in report.rows if row.model == "annotate_persons_mtf")
    assert row.label == "num_all" and "atwork_subtour_frequency makes more: test tour_category" in row.reason


def test_the_columns_that_pick_a_row_of_the_shares_are_the_yamls(tmp_path):
    more = "probs_join_cols: [primary_purpose, outbound]\nuse_depart_time: False\n"
    files = {"trip_purpose.yaml": theirs("prototype_mtc", "trip_purpose.yaml") + more}
    variant(tmp_path, MTC, ["trip_purpose"], files)
    assert model(tmp_path, "trip_purpose")["probabilities"] == {
        "table": "trip_purpose_probs.csv",
        "match": ["primary_purpose", "outbound"],
    }


def test_the_segments_of_a_location_model_are_those_with_an_id(tmp_path):
    sizes = theirs("prototype_mtc", "destination_choice_size_terms.csv")
    more = {
        "destination_choice_size_terms.csv": sizes.replace(
            "school,highschool,", "school,middle,0,1\nschool,highschool,"
        )
    }
    yml = theirs("prototype_mtc", "school_location.yaml")
    ids = {"school_location.yaml": yml.replace("  gradeschool: 1", "  middle: 4\n  gradeschool: 1")}
    for folder, files in ((tmp_path / "size", more), (tmp_path / "id", ids)):
        folder.mkdir()
        report = variant(folder, MTC, ["school_location"], files)
    keys = model(tmp_path / "size", "school_location")["keys"]
    assert sorted(keys["school_segment"]["values"]) == [1, 2, 3]
    assert "has nothing for the segment middle" in next(m.note for m in report.models if m.model == "school_location")


def test_a_destination_without_logsum_settings_reads_its_logsums_as_0(tmp_path):
    """LOGSUM_SETTINGS left blank: ActivitySim works out no logsum, and fills its columns with 0."""
    destinations = ["workplace_location", "non_mandatory_tour_destination", "trip_destination"]
    files = {f"{name}.yaml": theirs("prototype_mtc", f"{name}.yaml") for name in destinations}
    files = {name: re.sub("LOGSUM_SETTINGS: .*", "LOGSUM_SETTINGS:", text) for name, text in files.items()}
    report = variant(tmp_path, MTC, destinations, files)
    for name in destinations:
        made = model(tmp_path, name)
        assert not {"logsums", "logsum_inputs"} & {*made} and "logsum." not in str(made)
    assert "p.coef_mode_logsum * 0" in model(tmp_path, "workplace_location")["utilities"]
    zeros = [note for note in report.notes if "without LOGSUM_SETTINGS (ActivitySim gives it 0): read as 0" in note]
    assert [note.split(" without")[0] for note in zeros] == [
        "workplace_location: reads mode_choice_logsum",
        "non_mandatory_tour_destination: reads mode_choice_logsum",
        "trip_destination: reads od_logsum",
        "trip_destination: reads dp_logsum",
    ]
    assert not any("logsum" in str(problem) for problem in describe(tmp_path / "out").problems)


@pytest.mark.slow
def test_a_mode_choice_that_only_a_logsum_reads_is_a_spec_without_a_step(tmp_path):
    """settings.yaml need not run it: ActivitySim reads the yaml that LOGSUM_SETTINGS names, whatever its name."""
    work, school = (theirs("prototype_mtc", f"{name}_location.yaml") for name in ("workplace", "school"))
    mode = theirs("prototype_mtc", "tour_mode_choice.yaml")
    files = {
        "workplace_location.yaml": work.replace("tour_mode_choice.yaml", "mode_to_work.yaml"),
        "mode_to_work.yaml": mode.replace("walkThresh: 1.50", "walkThresh: 2.50"),
        "school_location.yaml": school.replace("tour_mode_choice.yaml", "mode_to_school.yaml"),
    }
    report = variant(tmp_path, MTC, ["school_location", "workplace_location", "trip_destination"], files)
    lines = {line.model: line for line in report.models}
    for name in ("mode_to_work", "trip_mode_choice"):
        assert model(tmp_path, name)["alternatives"] and lines[name].rows > 100 and lines[name].step == ""
        assert lines[name].note.startswith("a spec that only logsums read")
    package = yaml.safe_load((tmp_path / "out/packages/activitysim/package.yaml").read_text(encoding="utf-8"))
    assert package["steps"]["models"] == ["school_location", "workplace_location", "trip_destination"]
    constants = yaml.safe_load((tmp_path / "out/constants.yaml").read_text(encoding="utf-8"))
    assert constants["walkThresh_mode_to_work"] == 2.5
    assert report.not_imported == ["mode_to_school"] and "mode_to_school.yaml not found" in lines["mode_to_school"].note
    assert not any("No such file" in str(problem) for problem in describe(tmp_path / "out").problems)


def test_a_sample_keeps_its_own_coefficients(tmp_path):
    """A region may calibrate the sample's distance apart from the model's: the two were in one file, the model's."""
    name = "non_mandatory_tour_destination"
    head, first, *rows = theirs("prototype_mtc", f"{name}_sample.csv").splitlines()
    first = first.replace("coef_eatout_dist_0_2", "-9")
    variant(tmp_path, MTC, [name], {f"{name}_sample.csv": "\n".join([head, first, *rows])})
    assert model(tmp_path, name)["sample"]["spec"] == f"{name}_sample.yaml"
    files = [tmp_path / f"out/packages/activitysim/models/{name}{part}.csv" for part in ("", "_sample")]
    assert [",-9.0" in file.read_text(encoding="utf-8") for file in files] == [False, True]


@pytest.mark.parametrize(
    "less, more, sample",
    [
        ("", "", {}),
        ("util_dist_2_5", "", {"leave_out": ["dist_2_5"]}),
        ("", "left,,@df.age.rank(),1,1,1", {"spec": "school_location_sample.yaml"}),
        ("", "near,,@_DIST<1,1,1,1", {"spec": "school_location_sample.yaml"}),
    ],
    ids=["the same rows", "a row less", "a row that could not be converted", "a row more"],
)
def test_a_sample_with_the_models_terms_and_values_is_no_file_of_its_own(tmp_path, less, more, sample):
    """The rows that it lacks are named under leave_out:, but for the logsum's. A row that could not be converted keeps
    the file, whose lint names it."""
    rows = theirs("prototype_mtc", "school_location_sample.csv").rstrip("\n").splitlines()
    text = "\n".join([*(row for row in rows if not less or not row.startswith(less)), *([more] if more else [])])
    report = variant(tmp_path, MTC, ["school_location"], {"school_location_sample.csv": text})
    found = {k: v for k, v in model(tmp_path, "school_location")["sample"].items() if k != "size"}
    assert found == {"cap_at_available": True, **sample}
    line = next(m for m in report.models if m.model == "school_location")
    assert ("own spec" in line.note) == ("spec" not in sample)


def test_a_row_is_reported_under_the_file_that_it_is_in(tmp_path):
    """stop_frequency has a spec for each purpose, merged into one."""
    names = [f"stop_frequency_{purpose}.csv" for purpose in ("school", "eatout")]
    left = "left,,persons.age.rank(),coef_x\nempty,no Expression here,,coef_x\n"
    files = {name: theirs(*MTC, name).rstrip("\n") + "\n" + left for name in names}
    report = variant(tmp_path, MTC, ["stop_frequency"], files)
    assert sorted((row.file, row.label) for row in report.rows) == [(name, "left") for name in sorted(names)]
    assert all(any(note.startswith(f"{name}, empty: it has a coefficient") for note in report.notes) for name in names)


def test_a_setting_that_the_import_does_not_ask_for_is_in_the_report(tmp_path):
    """One rule for every yaml, and for the settings inside a setting."""
    auto = theirs("prototype_mtc", "auto_ownership.yaml")
    files = {
        "auto_ownership.yaml": auto + "preprocessor: {SPEC: pre, DF: households, SUFFIX: far}\nMY_OWN: 3\nNOTHING:\n",
        "pre.csv": "Description,Target,Expression\n,poor,df.income < 1000\n",
        "initialize_households.yaml": "annotate_tables: [{tablename: households, annotate: {SPEC: pre, ROOTS: [x]}}]\n",
        "school_location.yaml": theirs("prototype_mtc", "school_location.yaml").replace(
            "LOGSUM_PREPROCESSOR: nontour_preprocessor", "LOGSUM_PREPROCESSOR: preprocessor"
        ),
    }
    report = variant(tmp_path, MTC, ["auto_ownership_simulate", "school_location"], files)
    assert [note for note in report.notes if "the import does not read" in note] == [
        "auto_ownership_simulate: the import does not read `preprocessor.SUFFIX: far`, `MY_OWN: 3`",
        "school_location: the import does not read `LOGSUM_PREPROCESSOR: preprocessor`",
        "initialize_households: the import does not read `annotate_tables.annotate.ROOTS: ['x']`",
    ]


def test_columns_that_a_yaml_renames_are_not_left_without_a_word(tmp_path):
    given = "{tablename: persons, column_map: {AGEP: age}, annotate: {SPEC: annotate_persons, DF: persons}}"
    files = {"initialize_households.yaml": f"annotate_tables: [{given}]\n"}
    variant(tmp_path, MTC, ["initialize_households", "free_parking"], files)
    assert any("column_map: it renames AGEP to age" in problem for problem in describe(tmp_path / "out").problems)


def test_an_interaction_of_cdap_keeps_its_number_where_a_term_has_its_name(tmp_path):
    """The three specs of cdap read one file of coefficients."""
    spec = "cdap_indiv_and_hhsize1.csv"
    name = theirs("prototype_mtc", "cdap_interaction_coefficients.csv").splitlines()[5].split(",")[-1].strip()
    row = f"{name},age,-7,-8,\n"  # a term for two of the three patterns, so its name has a number for each
    variant(tmp_path, MTC, ["cdap"], {spec: theirs("prototype_mtc", spec).rstrip("\n") + "\n" + row})
    read = {one["coef"] for one in model(tmp_path, "cdap")["interactions"]}
    assert f"{name}_interaction" in read and name not in read
    said = yaml.safe_load(
        (tmp_path / "out/packages/activitysim/models/cdap.parameters.yaml").read_text(encoding="utf-8")
    )
    assert [e["rows"] for e in said["parameters"] if e["name"] == name] == [{"cdap": [f"{name}_interaction"]}]


def test_a_term_of_cdap_reads_a_yes_or_no_as_a_no_for_those_a_model_did_not_choose_for(tmp_path):
    """A blank here, and False in ActivitySim's table: each way to ask for it is one condition."""
    spec = "cdap_indiv_and_hhsize1.csv"
    asks = ["work_from_home == False", "work_from_home == 0", "~work_from_home", "@df.work_from_home < 1"]
    asks += [
        "@df.work_from_home.isin([0])",
        "@~df.work_from_home.isna() & ~df.work_from_home",
        "work_from_home != True",
    ]
    rows = "".join(f"\nAt work {i},{ask},,{i + 1},\n" for i, ask in enumerate(asks))
    variant(
        tmp_path, MTC, ["cdap"], {spec: theirs("prototype_mtc", spec) + rows + "\nAt home,work_from_home == True,,9,\n"}
    )
    terms = [u.partition(" * ")[2] for u in model(tmp_path, "cdap_indiv")["utilities"] if "work_from_home" in str(u)]
    assert len(terms) == len(asks) + 1 and terms[-1] == "(chooser.work_from_home == True)"
    m = {"model": "m", "unit": "persons", "alternatives": ["N"], "utilities": terms[:-1]}
    persons = pl.DataFrame({"id": [1, 2, 3], "work_from_home": [True, False, None]})
    got = compile_model(parse_spec(m), {}).bind(DataContext({"persons": persons}, {"persons": "id"}, {})).utilities()
    assert got[:, 0].tolist() == [0, len(asks), len(asks)]


@pytest.mark.parametrize("listed", [True, False], ids=["with keep_columns", "without"])
def test_a_code_in_the_data_that_has_the_name_of_a_models_yes_or_no_stays_a_code(tmp_path, listed):
    """No model of these configs writes transit_pass_ownership, so it is what persons.csv has. One writes free_parking_at_work."""
    spec, settings = "cdap_indiv_and_hhsize1.csv", yaml.safe_load(theirs("prototype_mtc", "settings.yaml"))
    persons = next(table for table in settings["input_table_list"] if table["tablename"] == "persons")
    persons["keep_columns"].append("transit_pass_ownership")
    if not listed:
        del persons["keep_columns"]
    files = {
        "settings.yaml": yaml.dump({**settings, "models": ["free_parking", "cdap"]}),
        spec: theirs("prototype_mtc", spec) + "\nA,transit_pass_ownership == 2,,7,\nB,free_parking_at_work == 0,,8,\n",
    }
    variant(tmp_path, MTC, [], files)
    terms = [u.partition(" * ")[2] for u in model(tmp_path, "cdap_indiv")["utilities"][-2:]]
    assert terms == ["(chooser.transit_pass_ownership == 2)", "((chooser.free_parking_at_work == True) == 0)"]


def test_a_999_row_of_cdap_reads_a_blank_as_pandas_does(tmp_path):
    spec, persons = "cdap_indiv_and_hhsize1.csv", "annotate_persons.csv"
    files = {
        spec: theirs("prototype_mtc", spec) + "\nOff,work_from_home != 1,,-999,\nOff,class_size < 20,-999,,\n",
        persons: theirs("prototype_mtc", persons)
        + '\n,class_size,"persons.ptype.map({6: 25, 7: 15})"\n,home,persons.work_from_home.fillna(0)\n',
    }
    variant(tmp_path, MTC, ["initialize_households", "cdap"], files)
    rules = model(tmp_path, "cdap_indiv")["availability"]
    assert rules["M"].endswith("not (not isnull(chooser.class_size) and chooser.class_size < 20)")
    assert rules["N"] == "not ((not isnull(chooser.work_from_home) and chooser.work_from_home == True) != 1)"


@pytest.mark.parametrize("filled", ["", ",home,persons.work_from_home.fillna(0)\n"], ids=["", "another row fills it"])
@pytest.mark.parametrize("ask", ["work_from_home == 0", "~work_from_home", "@df.work_from_home < 1"])
def test_a_999_row_of_cdap_closes_to_those_a_model_did_not_choose_for(tmp_path, ask, filled):
    """ActivitySim has False for them. The rule left the alternative open, or stopped the run."""
    spec, share, persons = "cdap_indiv_and_hhsize1.csv", "cdap_fixed_relative_proportions.csv", "annotate_persons.csv"
    files = {
        spec: theirs("prototype_mtc", spec) + f"\nOff,{ask},,-999,\n",
        share: f"Description,Expression,M,N,H\nOut,{ask},1,0,1\nAt home,work_from_home,0,1,1\n",
        persons: theirs("prototype_mtc", persons).rstrip("\n") + "\n" + filled,
    }
    variant(tmp_path, MTC, ["initialize_households", "cdap"], files)
    people = pl.DataFrame({"id": [1, 2, 3], "ptype": [1, 1, 1], "work_from_home": [True, False, None]})
    for name in ("cdap_indiv", "cdap_extra"):  # the members after the fifth have shares
        rule = {"N": model(tmp_path, name)["availability"]["N"]}
        m = {"model": "m", "unit": "persons", "alternatives": ["M", "N"], "utilities": ["0"], "availability": rule}
        bound = compile_model(parse_spec(m), {}).bind(DataContext({"persons": people}, {"persons": "id"}, {}))
        assert bound.avail[:, 1].tolist() == [True, False, False]


@pytest.mark.slow  # the extended example's mode choices, for tours and for trips
def test_the_modes_of_a_chauffeur_and_an_escortee_match_unless_the_mode_choice_says_not(tmp_path):
    yml = theirs("prototype_mtc_extended", "tour_mode_choice.yaml") + "FORCE_ESCORTEE_CHAUFFEUR_MODE_MATCH: False\n"
    models = ["school_escorting", "tour_mode_choice_simulate", "trip_mode_choice"]
    variant(tmp_path, EXTENDED, models, {"tour_mode_choice.yaml": yml})
    steps = (tmp_path / "out/packages/activitysim/package.yaml").read_text(encoding="utf-8")
    assert "school_escort_trip_modes" in steps and "school_escort_tour_modes" not in steps


def test_a_preprocessors_rows_read_the_table_as_it_is_before_their_file(tmp_path):
    """df.age is the persons' while the file that gives age runs, and that file's in the next one of a list."""
    head, again, reads = "Description,Target,Expression\n", ",age,df.age + 100\n", ",old,df.age > 60\n"
    yml = "SPEC: spec.csv\nCOEFFICIENTS: coefs.csv\nFREE_PARKING_ALT: 0\npreprocessor: "
    files = {
        "spec.csv": "Label,Expression,free,pay\nutil_old,old,coef_old,\nutil_age,age,coef_old,\n",
        "coefs.csv": "coefficient_name,value\ncoef_old,1\n",
        "both.csv": head + again + reads,
        "one.csv": head + again,
        "two.csv": head + reads,
    }
    made = {}
    for name, given in (("one_file", "{SPEC: both}"), ("two_files", "[{SPEC: one}, {SPEC: two}]")):
        (tmp_path / name).mkdir()
        assert not variant(tmp_path / name, MTC, ["free_parking"], {**files, "free_parking.yaml": yml + given}).rows
        made[name] = model(tmp_path / name, "free_parking")["prepare"]["derived"]
    assert made["one_file"] == {"age": "own_age + 100", "old": "own_age > 60"}
    assert made["two_files"] == {"age": "own_age + 100", "old": "age > 60"}


def test_a_column_that_a_later_model_makes_is_not_there_yet(tmp_path):
    rows = [
        f",{name},\"'{column}' in persons.columns\""
        for name, column in (("works", "workplace_zone_id"), ("parks", "free_parking_at_work"), ("aged", "age"))
    ]
    files = {"annotate_persons.csv": "\n".join(["Description,Target,Expression", *rows]) + "\n"}
    variant(tmp_path, MTC, ["initialize_households", "workplace_location", "free_parking"], files)
    entities = yaml.safe_load((tmp_path / "out/packages/activitysim/entities.yaml").read_text(encoding="utf-8"))
    derived = entities["entities"]["persons"]["derived"]
    assert [derived[name] for name in ("works", "parks", "aged")] == ["False", "False", "True"]


PARKING = "parking_location_choice"
WRITES = ("write_trip_matrices", "write_tables")
AUTO = "AUTO_MODES: [DRIVEALONEFREE, DRIVEALONEPAY]\n"  # which ActivitySim 1.6 asks for, and ARC's own file has not


def _by_segment(file: Path) -> dict[str, list[float]]:
    """The numbers of each segment in a parking spec's coefficients, whatever their names: '*' is every segment."""
    rows = pl.read_csv(file, comment_prefix="#").rows()
    segments = ("mandatory_free", "mandatory_pay", "nonmandatory")
    named = {name: dict.fromkeys(segments, 0.0) for name, *_ in rows}
    for name, index, value in sorted(rows, key=lambda row: row[1] != "*"):
        named[name] |= dict.fromkeys(segments if index == "*" else [index], value)
    return {s: sorted(v for of in named.values() if (v := of[s])) for s in segments}


def test_arcs_parking_model_is_a_choice_of_the_zone_to_park_in(tmp_path):
    """ARC's example has it switched off. tests/data/parking_location is the same spec, written by hand."""
    models = ["initialize_landuse", "initialize_households", "free_parking", "parking_location", *WRITES]
    yml = theirs("prototype_arc", f"{PARKING}.yaml") + AUTO
    report = variant(tmp_path, ("prototype_arc", *MTC), models, {f"{PARKING}.yaml": yml})
    assert not report.rows and not [note for note in report.notes if "parking" in note]
    assert model(tmp_path, "parked_trip_ends") == {"with": {"modes": ["DRIVEALONEFREE", "DRIVEALONEPAY"]}}
    od = model(tmp_path, "trip_matrices")["od_matrices"]
    assert (od["origin"], od["destination"]) == ("matrix_origin", "matrix_destination")
    package = yaml.safe_load((tmp_path / "out/packages/activitysim/package.yaml").read_text(encoding="utf-8"))
    ran = [step for stage in package["steps"].values() for step in stage]
    assert ran.index("parking_location_choice") < ran.index("parked_trip_ends") < ran.index("trip_matrices")
    got = model(tmp_path, PARKING)
    assert got["alternatives_from"] == "zones"
    assert got["filter"] == "chooser.is_park_eligible" and got["allow_zero_probs"] is True
    assert got["od"] == {"orig": "chooser.origin", "dest": "chooser.destination", "via": "alt"}
    assert got["availability"].startswith("alt.is_parking_zone and ")
    assert {"parking_zone_id": "fill(parking_zone, -1)"} in model(tmp_path, "write_tables")["trips"]["columns"]
    assert got["keys"]["parking_segment"]["from"] == "chooser.parking_segment"
    said = "\n".join(got["utilities"])
    for part in (
        "ov.SOV_FREE_DISTANCE__MD",
        "vd.SOV_FREE_DISTANCE__MD",
        "chooser.destination == alt.zone_id",
        "alt.PROPFREE",
    ):
        assert part in said
    assert "chooser.PROPFREE" not in said  # the trip has its destination's, which ActivitySim does not read here
    hand = _by_segment(Path(__file__).parent / "data/parking_location" / f"{PARKING}.csv")
    mine = _by_segment(tmp_path / f"out/packages/activitysim/models/{PARKING}.csv")
    assert {s: [v for v in values if v not in (5, -9999)] for s, values in hand.items()} == mine
    assert not [p for p in describe(tmp_path / "out").problems if f"{PARKING}.yaml" in str(p)]


def test_a_parking_model_reads_the_skims_of_the_trips_period_and_columns_made_for_the_zones(tmp_path):
    yml = theirs("prototype_arc", f"{PARKING}.yaml") + AUTO + "alts_preprocessor: {SPEC: parking_zones, DF: land_use}\n"
    spec = theirs("prototype_arc", f"{PARKING}.csv").rstrip("\n").splitlines()
    rows = [
        "time in,@opt_skims['SOV_TIME'],-1,-1,-1",
        "time out,@pdt_skims['SOV_TIME'],-1,-1,-1",
        "empty,spaces_an_hour,-1,-1,-1",
    ]
    files = {
        f"{PARKING}.yaml": yml,
        f"{PARKING}.csv": "\n".join([*spec, *rows]) + "\n",
        "parking_zones.csv": "Description,Target,Expression\n,spaces_an_hour,land_use.PARKTOT / (land_use.PARKLNG + 1)\n",
    }
    report = variant(
        tmp_path, ("prototype_arc", *MTC), ["initialize_landuse", "free_parking", "parking_location"], files
    )
    assert not report.rows, report.rows
    got = model(tmp_path, PARKING)
    assert got["od"]["period"] == "chooser.trip_period" and "trip_period" in got["prepare"]["derived"]
    said = "\n".join(got["utilities"])
    for part in ("ov.SOV_TIME", "vd.SOV_TIME", "alt.spaces_an_hour"):
        assert part in said


def test_without_the_drive_modes_the_matrices_leave_parking_out_and_the_report_says_so(tmp_path):
    models = ["initialize_landuse", "initialize_households", "free_parking", "parking_location", "write_trip_matrices"]
    report = variant(tmp_path, ("prototype_arc", *MTC), models, {})
    assert any("not to the zone it parks in" in line and "AUTO_MODES" in line for line in report.outputs)
    assert model(tmp_path, "trip_matrices")["od_matrices"]["destination"] == "destination"
    assert not (tmp_path / "out/packages/activitysim/models/parked_trip_ends.yaml").exists()
