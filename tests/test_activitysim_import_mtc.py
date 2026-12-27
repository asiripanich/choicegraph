"""The import of ActivitySim's prototype_mtc configs, held against the hand-built MTC starter.

The configs are ActivitySim 1.6.0's, checked in under tests/data/asim_configs (or the folder in
$ACTIVITYSIM_PROTOTYPE_MTC_CONFIGS). For each
model the importer wires, the imported spec has the same choosers, filter, files, sequence and
alternatives as the starter's, and the run-order step the same keys.
"""

import re
import shutil
from pathlib import Path

import polars as pl
import pytest
import yaml

from choicegraph.core.settings.parameters import cells, groups, parse
from choicegraph.core.steps.package_files import load_package
from choicegraph.engine import load_coefficients
from choicegraph.spec_files import load_spec
from mtcdata import asim_configs, copy_slice, copy_starter

pytestmark = pytest.mark.slow

STARTER = Path(__file__).parents[1] / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim"
KEYS = (
    "unit",
    "filter",
    "files",
    "alternatives_from",
    "sequence",
    "od",
    "alternatives",
    "keys",
    "logsums",
    "sample",
    "probabilities",
)
# starter keys that its project fills in by hand (a filter the model default already gives)
IGNORE = {
    "non_mandatory_tour_destination": {"filter"},
    "atwork_subtour_destination": {"filter"},
    "tour_mode_choice": {"keys"},  # the spec is indexed by tour_purpose here, the starter calls it purpose
    "trip_mode_choice": {"keys"},
    "non_mandatory_tour_frequency": {"od"},  # the starter leaves out the origin it does not read
    "atwork_subtour_frequency": {"od"},  # the starter reads the home zone from a prepare: column
}
# the models the importer wires completely; each one is added here when its imported spec matches
WIRED = [
    "auto_ownership",
    "free_parking",
    "mandatory_tour_frequency",
    "joint_tour_frequency",
    "joint_tour_composition",
    "joint_tour_participation",
    "joint_tour_scheduling",
    "non_mandatory_tour_scheduling",
    "atwork_subtour_frequency",
    "workplace_location",
    "school_location",
    "non_mandatory_tour_destination",
    "atwork_subtour_destination",
    "tour_mode_choice",
    "trip_mode_choice",
    "stop_frequency",
    "non_mandatory_tour_frequency",
    "atwork_subtour_scheduling",
    "mandatory_tour_scheduling_work",
    "mandatory_tour_scheduling_school",
    "trip_purpose",
    "trip_scheduling",
    "trip_destination",
]
SAMPLES = ["workplace_location", "school_location", "non_mandatory_tour_destination", "atwork_subtour_destination"]


def _configs(example: str = "prototype_mtc") -> Path:
    return asim_configs(example)


@pytest.fixture(scope="module")
def imported(imported_example):
    return imported_example("prototype_mtc")[0]


@pytest.mark.parametrize("model", WIRED)
def test_wired_spec_matches_the_starter(imported, model):
    got = yaml.safe_load((imported / f"packages/activitysim/models/{model}.yaml").read_text())
    want = yaml.safe_load((STARTER / f"models/{model}.yaml").read_text())
    keys = [k for k in KEYS if k not in IGNORE.get(model, ())]
    assert _normal({k: got.get(k) for k in keys}) == _normal({k: want.get(k) for k in keys})


def _normal(spec: dict) -> dict:
    """A key given as `name: chooser.column` is the same as `name: {from: chooser.column}`; the values
    it lists are the ones the chooser column can take, which the engine checks."""
    out = dict(spec)
    if out.get("keys"):
        out["keys"] = {k: (v["from"] if isinstance(v, dict) else v) for k, v in out["keys"].items()}
    return out


@pytest.mark.parametrize("model", SAMPLES)
def test_a_sample_is_drawn_by_the_models_own_spec(imported, model):
    """ActivitySim's sample specs are the models' own less their logsums, so neither project has a file for them."""
    for models in (imported / "packages/activitysim/models", STARTER / "models"):
        sample = load_spec(models / f"{model}.yaml").sample
        assert (sample.size, sample.spec, sample.leave_out) == (30, None, ())
        assert not (models / f"{model}_sample.yaml").exists()


def test_the_size_terms_are_the_starters(imported):
    """Of the work place alone: the other starters write their size terms in another layout."""

    def sizes(path):
        rows = path.read_text().splitlines()
        return sorted(tuple(r.replace('""', "").split(",")[:3]) for r in rows if r.startswith("size_"))

    got, want = (at / "models/workplace_location.csv" for at in (imported / "packages/activitysim", STARTER))
    assert sizes(got) == sizes(want)


def test_wired_steps_match_the_starter(imported):
    def steps(package):
        keep = ("with", "kind", "as", "link", "then")
        return {s.label: {k: v for k, v in s.options.items() if k in keep} for s in load_package(package).steps}

    got, want = steps(imported / "packages/activitysim"), steps(STARTER)
    for model in WIRED:
        if model in SAMPLES or model.endswith(
            "mode_choice"
        ):  # the starter's location steps carry prototype_mtc_extended's shadow pricing
            continue
        assert got[model] == want[model], model


def test_cdap_matches_the_starter(imported):
    """cdap is four files, not one spec: the individual spec, the household interactions, the fixed shares."""
    got_folder = imported / "packages/activitysim/models"

    def load(folder, name):
        return yaml.safe_load((folder / f"{name}.yaml").read_text())

    got, want = load(got_folder, "cdap"), load(STARTER / "models", "cdap")
    assert got == want
    got, want = load(got_folder, "cdap_indiv"), load(STARTER / "models", "cdap_indiv")
    for key in ("unit", "alternatives", "availability", "od"):
        assert got.get(key) == want.get(key), key
    assert len(got["utilities"]) == len(want["utilities"])


def test_tdd_alternatives_have_the_starter_columns(imported):
    """The columns of the start-and-end alternatives that scheduling and its logsum read."""

    def derived(path):
        return yaml.safe_load(path.read_text())["entities"]["tdd_alts"].get("derived") or {}

    got: dict = {}
    for path in sorted(imported.glob("packages/*/entities.yaml")):
        if "tdd_alts" in yaml.safe_load(path.read_text())["entities"]:
            got |= derived(path)
    want: dict = {}
    for path in sorted(STARTER.parent.glob("*/entities.yaml")) + [STARTER.parents[3] / "entities.yaml"]:
        if path.exists() and "tdd_alts" in yaml.safe_load(path.read_text())["entities"]:
            want |= derived(path)
    assert want, "the starter has no tdd_alts columns"
    for column in ("duration", "out_period", "in_period", "ls_duration_work", "ls_duration_school"):
        assert " ".join(str(got[column]).split()) == " ".join(str(want[column]).split()), column


LEFT: set[str] = set()  # the models whose rows are not all converted yet


def test_the_models_numbers_are_named_constants(imported):
    """CONSTANTS of the model yamls become constants.yaml and c.name: the cost per mile is one number read by both
    mode choice specs, the 8 names the two yamls disagree on are one constant per model, and the codes a spec only
    compares with stay numbers."""
    constants = yaml.safe_load((imported / "constants.yaml").read_text())
    assert constants["costPerMile"] == 18.29
    assert constants["walkThresh_tour_mode_choice"] == 1.5 and constants["walkThresh_trip_mode_choice"] == 1.0
    assert "walkThresh" not in constants and "ID_SAN_FRANCISCO" not in constants
    assert len([n for n in constants if n.endswith("_tour_mode_choice")]) == 8
    models = imported / "packages/activitysim/models"
    for model in ("tour_mode_choice", "trip_mode_choice"):
        text = (models / f"{model}.yaml").read_text()
        assert "c.costPerMile" in text and "18.29" not in text
    assert "c.walkThresh_trip_mode_choice" in (models / "trip_mode_choice.yaml").read_text()
    report = (imported / "import_report.md").read_text()
    assert "## Constants" in report and "ID_SAN_FRANCISCO" in report  # the codes left as numbers are listed


def test_only_the_models_not_yet_converted_have_rows_left(imported):
    """`choicegraph lint` of the imported project says what is left to run it: the models in LEFT, nothing else."""
    left = {
        model
        for model in (p.stem for p in (imported / "packages/activitysim/models").glob("*.yaml"))
        if "not_imported" in yaml.safe_load((imported / f"packages/activitysim/models/{model}.yaml").read_text())
    }
    assert left == LEFT


def test_lint_of_the_import_lists_only_the_models_left(imported, capsys):
    """Everything else lints clean: no spec reads a column nobody makes (the size term and shadow price rows of
    a location spec are the engine's, not chooser columns)."""
    from choicegraph.cli import main as cli

    cli(["lint", str(imported)])
    out = capsys.readouterr().out
    problems = [ln for ln in out.split("problems", 1)[-1].splitlines() if ln.startswith("  - ")]
    assert len(problems) == len(LEFT), problems
    assert all("not_imported" in ln or "could not convert" in ln for ln in problems), problems


def test_the_retry_step_is_the_starters(imported):
    """trip_purpose_and_destination is a step the extension ships, with ActivitySim's MAX_ITERATIONS."""

    got, want = (
        next(s for s in load_package(p).steps if s.label == "trip_purpose_and_destination").options
        for p in (imported / "packages/activitysim", STARTER)
    )
    assert got == want


def test_accessibility_is_the_asim_csv_with_the_skim_periods_named(imported):
    spec = yaml.safe_load((imported / "packages/activitysim/models/accessibility.yaml").read_text())
    assert spec["alternatives"][:2] == ["auPkRetail", "auPkTotal"]
    peak = spec["attributes"]["auPkRetail"]["jobs_auPkRetail"]
    assert peak == "dest.RETEMPN * exp((od.SOVTOLL_TIME__AM + do.SOVTOLL_TIME__PM) * -0.05)"


def test_every_coefficient_a_spec_reads_is_in_its_file(imported):
    """The run compiles each spec with its coefficients file: a name missing there stops the run."""
    import csv

    folder = imported / "packages/activitysim/models"
    for path in sorted(folder.glob("*.yaml")):
        spec = yaml.safe_load(path.read_text())
        if not isinstance(spec, dict) or not spec.get("coefficients") or "not_imported" in spec:
            continue
        names = {r["name"] for r in csv.DictReader((folder / spec["coefficients"]).open())}
        text = yaml.dump({k: v for k, v in spec.items() if k not in ("coefficients", "not_imported")})
        read = set(re.findall(r"\bp\.([A-Za-z_]\w*)", text))
        assert read <= names, (path.name, sorted(read - names)[:5])


def test_mwcog_imports_whole_and_lints_clean(imported_example, capsys):
    """MWCOG's configs list no columns for their input tables, split the non-mandatory scheduling by purpose, take
    their cdap interactions as numbers and read period hours by purpose: the import still converts every row,
    imports every model and lints clean."""
    from choicegraph.cli import main as cli

    out, report = imported_example("prototype_mwcog")
    assert sum(m.unconverted for m in report.models) == 0
    assert not [m for m in report.models if m.note.startswith("not imported")]
    assert _ties_of_two_values(out) == []
    cli(["lint", str(out)])
    assert "no problems" in capsys.readouterr().out
    # its tour mode choice has a cost coefficient beside the time's; its trip mode choice multiplies cost by the time's
    said = yaml.safe_load((out / "packages/activitysim/words.yaml").read_text())["terms"]
    assert said["tour_mode_choice.coef_ivt"] == "Travel time" and said["tour_mode_choice.coef_ivt_2"] == "Travel time 2"
    assert not [name for name in said if not name.startswith("tour_mode_choice.")]


def test_mwcog_does_not_ask_the_input_file_for_columns_a_python_hook_makes(imported_example):
    """joint_tour_frequency and joint_tour_composition get the time windows' overlaps from a python hook (ActivitySim's
    preprocessor makes them from the persons' windows). The import took them for columns of the households file, so
    entities.yaml declared them and write_tables listed them, and lint stopped the run: no file has them."""
    out, _ = imported_example("prototype_mwcog")
    package = out / "packages/activitysim"
    for path in (package / "entities.yaml", package / "models/write_tables.yaml", out / "project.yaml"):
        assert "time_window_overlap" not in path.read_text(), path.name
    hook = yaml.safe_load((package / "models/joint_tour_frequency.yaml").read_text())["prepare"]
    assert hook["python"] == "windows.household_overlaps" and "time_window_overlap_adult" in hook["adds"]


def test_mwcogs_models_read_a_hooks_column_as_the_preprocessor_scales_it(imported_example):
    """MWCOG's hours are half hours, and its preprocessors divide the longest free stretch and the overlaps by 2.25
    (`person_max_window(persons)/2.25`). The import read the undivided hours."""
    models = imported_example("prototype_mwcog")[0] / "packages/activitysim/models"
    alone, joint = (
        yaml.safe_load((models / f"{m}_tour_frequency.yaml").read_text()) for m in ("non_mandatory", "joint")
    )
    made = alone["prepare"]["derived"]
    assert (made["max_window_scaled"], made["log_max_window"]) == ("max_window / 2.25", "log(1 + max_window_scaled)")
    assert joint["prepare"]["derived"]["time_window_overlap_adult_scaled"] == "time_window_overlap_adult / 2.25"
    assert not [u for u in joint["utilities"] if re.search(r"chooser.time_window_overlap_(adult|child)\b", u)]


def test_mwcogs_home_workers_have_no_workplace_for_the_models_after_work_from_home(imported_example):
    """work_from_home sets a home worker's workplace_zone_id to -1 in ActivitySim, which the project leaves as it is. And
    the model asks who else in the household does not work among its choosers, the workers: ActivitySim has no others."""
    package = imported_example("prototype_mwcog")[0] / "packages/activitysim"
    home, parking, tours = (
        yaml.safe_load((package / f"models/{m}.yaml").read_text())
        for m in ("work_from_home", "free_parking", "mandatory_tour_frequency")
    )
    households = yaml.safe_load((package / "entities.yaml").read_text())["entities"]["households"]["derived"]
    count = "n_ptype_4_and_is_worker"
    assert home["prepare"]["derived"]["nonworking_adult_in_hh"] == f"household.{count} - (ptype == 4) > 0"
    assert households[count] == "count(members, ptype == 4 and is_worker)"
    assert parking["filter"] == "chooser.workplace_zone_id >= 0 and not chooser.work_from_home"
    assert "not chooser.work_from_home and chooser.workplace_zone_id > -1" in tours["availability"]["work1"]


def test_the_imported_mtc_project_runs_every_step_on_the_slice(imported, tmp_path):
    """The project imported from prototype_mtc's configs runs end to end on the checked-in slice (200 households
    of its 25 zones): every step runs, the tables it fills have rows, and it writes ActivitySim's outputs."""
    import h5py

    from choicegraph.cli import main as cli

    project = Path(shutil.copytree(imported, tmp_path / "imported"))
    data = copy_slice(tmp_path / "data")
    assert cli(["run", str(project), "--inputs-dir", str(data), "--sample", "100", "--no-compile"]) in (
        0,
        None,
    )
    steps = pl.read_csv(project / "runs/base/steps.csv")
    assert steps.height == 31
    assert steps["rows"].drop_nulls().min() > 0

    made = project / "runs/base/outputs/activitysim"
    tables = ("land_use", "accessibility", "households", "persons", "tours", "trips", "joint_tour_participants")
    assert {f.stem for f in made.glob("*.parquet")} == {f"final_{t}" for t in tables}
    trips = pl.read_parquet(made / "final_trips.parquet").join(
        pl.read_parquet(made / "final_tours.parquet").select("tour_id", "number_of_participants"), on="tour_id"
    )
    walked = trips.filter((pl.col("trip_mode") == "WALK") & pl.col("depart").is_between(6, 9))
    with h5py.File(made / "trips_am.omx") as f:  # the run took half of the slice's households
        assert f["data/WALK_AM"][:].sum() == pytest.approx(walked["number_of_participants"].sum() * 2)
    modes = pl.read_csv(made / "summaries/trips_by_mode_count.csv")
    assert modes["sum"].sum() == trips["number_of_participants"].sum()


def _as_prototype_mtc(project: Path) -> None:
    """The starter, less what it takes from prototype_mtc_extended (vehicles, school escorting, shadow pricing), and
    with the importer's name for the value of time draw, so that both projects draw the same numbers."""
    folder = project / "packages/activitysim"
    package = folder / "package.yaml"
    decl = yaml.safe_load(package.read_text())
    for group, steps in decl["steps"].items():
        decl["steps"][group] = [s for s in steps if not re.search("vehicle|escort|renumber_tours", s)]
    decl["steps"] = {group: steps for group, steps in decl["steps"].items() if steps}
    package.write_text(yaml.safe_dump(decl, sort_keys=False))
    for model in ("school_location", "workplace_location"):
        file = folder / f"models/{model}.yaml"
        spec = yaml.safe_load(file.read_text())
        del spec["shadow_pricing"]
        file.write_text(yaml.safe_dump(spec, sort_keys=False))
    entities = folder / "entities.yaml"
    text = entities.read_text()
    assert text.count("draw: {normal: vot}") == 1
    entities.write_text(text.replace("draw: {normal: vot}", "draw: {normal: hh_value_of_time}"))


def _differ(a: Path, b: Path) -> list[str]:
    """The columns of the final tables that two runs both have and that are not equal, with how many rows differ."""
    keys = {"households": "household_id", "persons": "person_id", "tours": "tour_id", "trips": "trip_id"}
    out = []
    for table, key in keys.items():
        one, two = (pl.read_parquet(run / f"outputs/activitysim/final_{table}.parquet").sort(key) for run in (a, b))
        if not one[key].equals(two[key]):
            out.append(f"{table}: {one.height} and {two.height} rows, or other ids")
            continue
        for name in [c for c in one.columns if c in two.columns]:
            x, y = one[name], two[name]
            if x.dtype.is_float() and y.dtype.is_float():
                same = ((x - y).abs() < 1e-4).fill_null(x.is_null() & y.is_null())
            elif x.dtype == y.dtype == pl.Boolean:  # workplace_in_cbd of a person with no workplace: blank, or false
                same = x.fill_null(False) == y.fill_null(False)
            else:
                same = x.cast(pl.String).eq_missing(y.cast(pl.String))
            if not same.all():
                out.append(f"{table}.{name}: {(~same).sum()} of {len(same)}")
    return out


def test_the_import_and_the_starter_make_the_same_choices(imported, tmp_path):
    """prototype_mtc's configs as the importer reads them, and as the starter has them, on the same draws: every
    column that both projects write is equal for every household, person, tour and trip, so a wrong number or formula
    in either one fails here."""
    from choicegraph.cli import main as cli

    starter = copy_starter(tmp_path / "starter")
    imported = Path(shutil.copytree(imported, tmp_path / "imported"))
    _as_prototype_mtc(starter)
    data = copy_slice(tmp_path / "data")
    zones = pl.read_csv(data / "land_use.csv")  # the slice is all in county 1: spread it, to reach every county's terms
    zones.with_columns(COUNTY=pl.col("TAZ") % 9 + 1).write_csv(data / "land_use.csv")
    for project in (starter, imported):
        assert cli(["run", str(project), "--inputs-dir", str(data), "--no-compile", "--name", "same"]) in (0, None)
    assert _differ(starter / "runs/same", imported / "runs/same") == []


def test_a_logsum_of_a_zone_is_of_a_chooser_that_is_no_tour(imported_example):
    """ARC's mode choice asks whether its chooser is a tour (`df.tour_type == 'work' if _DF_IS_TOUR else False`), and
    the choosers that ActivitySim gives it for a zone's logsum are not. A tour's hours are not known either while the
    model that schedules it asks: ARC has no file of the hours that stand for a pair of periods."""
    models = imported_example("prototype_arc")[0] / "packages/activitysim/models"
    given = {
        name: yaml.safe_load((models / f"{name}.yaml").read_text())["logsum_inputs"]["tour_mode_choice"]
        for name in ("workplace_location", "non_mandatory_tour_destination", "mandatory_tour_scheduling_univ")
    }
    assert given["workplace_location"]["tour_type"] == ""
    assert given["non_mandatory_tour_destination"].items() >= {"tour_type": "", "start": 28, "end": 28}.items()
    assert not any(given[name][flag] for name in given if name.endswith("ion") for flag in ("is_tour", "has_hours"))
    a_tour = given["mandatory_tour_scheduling_univ"]
    assert a_tour["has_hours"] is False and not {"start", "end", "is_tour", "tour_type"} & set(a_tour)


def test_a_stops_two_logsums_read_the_density_at_the_trips_own_origin(imported):
    """The preprocessor's `df[orig_col_name]` is the trip's origin column, also in the logsum from a stop to the end of the
    half tour, whose skims start at the stop. The import read it at the start of the logsum's leg."""
    models = imported / "packages/activitysim/models"
    mode, stop = (yaml.safe_load((models / f"trip_{m}.yaml").read_text()) for m in ("mode_choice", "destination"))
    density = "(chooser.origin_TOTPOP + chooser.origin_TOTEMP) / (chooser.origin_TOTACRE / 640)"
    assert mode["attributes"]["origin_density_measure"] == density
    assert stop["prepare"]["derived"]["origin_TOTPOP"] == "origin.TOTPOP"


def test_arc_imports_whole_and_lints_clean(imported_example):
    """ARC's stop frequency specs do not all list the same alternatives (a segment lacks 1out_2in): the merged
    spec has 0 for the segments that lack it. Its configs have no representative hours for the tour scheduling
    logsum (tour_departure_and_duration_segments.csv), so the logsum reads each alternative's own duration."""
    from choicegraph.core.lint.graph import describe

    out, report = imported_example("prototype_arc")
    stop = next(m for m in report.models if m.model == "stop_frequency")
    assert not stop.note.startswith("not imported")
    assert describe(out).problems == []
    # both a person and a household have is_suburban, and ActivitySim merges the household alone onto a joint tour here
    composition = out / "packages/activitysim/models/joint_tour_composition.yaml"
    derived = yaml.safe_load(composition.read_text())["prepare"]["derived"]
    assert derived["is_suburban"] == "person.household.is_suburban"
    assert _ties_of_two_values(out) == []


def test_the_import_skill_works_on_prototype_mtc(tmp_path):
    """The commands of choicegraph-import-activitysim: import, a report with nothing left, the outputs it says are made, lint clean."""
    from choicegraph import cli
    from choicegraph.core.lint.graph import describe

    skill = Path(__file__).parents[1] / "choicegraph/skills/choicegraph-import-activitysim/SKILL.md"
    out = tmp_path / "prototype_mtc"
    assert cli.main(["import", "activitysim", str(_configs()), str(out), "--name", "prototype_mtc"]) == 0
    report = (out / "import_report.md").read_text()
    assert "(0 not); 0 models not imported" in report
    assert describe(out).problems == []

    said = [line for line in report.splitlines() if "which ActivitySim writes there" in line]
    assert said == [  # what its final tables have more than the project's, which nothing said
        "- write_tables: households has no sample_rate, which ActivitySim writes there",
        "- write_tables: tours has no origin, tdd, destination_logsum, which ActivitySim writes there",
        "- write_tables: trips has no destination_logsum, which ActivitySim writes there",
    ]
    for name in ("write_tables", "trip_matrices", "summaries"):
        assert f"models/{name}.yaml" in skill.read_text()
        assert (out / f"packages/activitysim/models/{name}.yaml").is_file()
    assert "## What a run writes" in report


@pytest.mark.parametrize(
    "model", ["auto_ownership", "joint_tour_frequency", "mandatory_tour_scheduling_work", "workplace_location", "cdap"]
)
def test_parameters_cover_every_cell_once_and_a_tie_holds_one_value(imported, model):
    """<model>.parameters.yaml: each cell of the coefficients is in one entry or in fixed:, and the cells of an
    entry (one ActivitySim coefficient) are one number."""
    folder = imported / "packages/activitysim/models"
    block = yaml.safe_load((folder / f"{model}.parameters.yaml").read_text())
    table = load_coefficients(folder / f"{model}.csv")
    found, _ = groups(parse(block["parameters"], model), {model: table})
    fixed = block.get("fixed") or {}
    held, _ = groups(parse([{"name": "fixed", "rows": fixed}], "fixed"), {model: table}) if fixed else ([], [])
    picked = [c.shown for g in [*found, *held] for c in g.cells]
    live = [c.shown for c in cells(model, table) if abs(c.value) < 999]
    assert sorted(picked) == sorted(live)
    assert [g.name for g in found if len({c.value for c in g.cells}) > 1] == []


def _ties_of_two_values(project: Path) -> list[str]:
    """The entries of a project's parameters files whose cells are not one number."""
    files = sorted((project / "packages/activitysim/models").glob("*.parameters.yaml"))
    assert len(files) > 15
    out = []
    for file in files:
        model = file.name.removesuffix(".parameters.yaml")
        if entries := yaml.safe_load(file.read_text())["parameters"]:
            found, _ = groups(parse(entries, model), {model: load_coefficients(file.with_name(f"{model}.csv"))})
            out += [f"{model}: {g.name}" for g in found if len({c.value for c in g.cells}) > 1]
    return out


def test_no_entry_ties_two_values_and_models_of_one_spec_are_named(imported):
    assert _ties_of_two_values(imported) == []
    said = " ".join((imported / "import_report.md").read_text().split())
    assert "joint_tour_destination and non_mandatory_tour_destination read the same files in ActivitySim" in said


def test_a_mode_choice_coefficient_is_one_entry_over_its_alternatives_and_nests_are_held(imported):
    folder = imported / "packages/activitysim/models"
    block = yaml.safe_load((folder / "tour_mode_choice.parameters.yaml").read_text())
    ivt = next(e for e in block["parameters"] if e["name"] == "coef_ivt_atwork")
    assert len(ivt["rows"]["tour_mode_choice"]) > 10  # one ActivitySim coefficient, a cell for each mode
    assert "mu" in block["fixed"]["tour_mode_choice"]  # every nest coefficient has constrain T
    names = [e["name"] for e in block["parameters"]]
    assert len(names) == len(set(names)) and not any(n.startswith("nest ") for n in names)


def test_the_weights_of_a_size_are_entries_and_its_zeros_are_held(imported):
    folder = imported / "packages/activitysim/models"
    for model, free, held in (("workplace_location", "size_RETEMPN[1]", None), ("trip_destination", "size_TOTHH[escort]", "size_FPSEMPN[shopping]")):  # fmt: skip
        block = yaml.safe_load((folder / f"{model}.parameters.yaml").read_text())
        entry = next(e for e in block["parameters"] if e["name"] == free)
        assert entry == {"name": free, "rows": {model: [free]}, "group": "one"}
        assert held is None or held in block["fixed"][model]
