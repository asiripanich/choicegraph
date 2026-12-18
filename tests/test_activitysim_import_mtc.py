"""The import of ActivitySim's prototype_mtc configs, held against the hand-built MTC starter.

The configs come from ActivitySim 1.6.0's source distribution on PyPI (or the folder in
$ACTIVITYSIM_PROTOTYPE_MTC_CONFIGS); a machine that cannot reach it skips these tests. For each
model the importer wires, the imported spec has the same choosers, filter, files, sequence and
alternatives as the starter's, and the run-order step the same keys.
"""

import io
import json
import os
import tarfile
import tempfile
import urllib.request
from pathlib import Path

import pytest
import yaml

from choicegraph.extensions.activitysim.importer.project import import_project

pytestmark = pytest.mark.slow

VERSION = "1.6.0"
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
    if example == "prototype_mtc" and os.environ.get("ACTIVITYSIM_PROTOTYPE_MTC_CONFIGS"):
        return Path(os.environ["ACTIVITYSIM_PROTOTYPE_MTC_CONFIGS"])
    return _example_folder(example, "configs")


def _example_folder(example: str, sub: str) -> Path:
    """`sub` (configs or data) of an example in the ActivitySim sdist, downloaded once into the temp folder."""
    folder = Path(tempfile.gettempdir()) / f"choicegraph-activitysim-{VERSION}"
    configs = folder / f"activitysim/examples/{example}/{sub}"
    if configs.exists():
        return configs
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/activitysim/{VERSION}/json", timeout=30) as r:
            url = next(f["url"] for f in json.load(r)["urls"] if f["packagetype"] == "sdist")
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
    except Exception as exc:  # no network, or PyPI changed
        pytest.skip(f"ActivitySim {VERSION} source not reachable: {exc}")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        prefix = f"activitysim-{VERSION}/activitysim/examples/{example}/{sub}/"
        members = [m for m in tar.getmembers() if m.name.startswith(prefix) and m.isfile()]
        for m in members:
            target = configs / m.name[len(prefix) :]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(m).read())  # type: ignore[union-attr]
    return configs


@pytest.fixture(scope="module")
def imported(tmp_path_factory):
    out = tmp_path_factory.mktemp("imported_mtc")
    import_project([_configs()], out)
    return out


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
def test_sample_spec_matches_the_starter(imported, model):
    folder = imported / "packages/activitysim/models"
    got = yaml.safe_load((folder / f"{model}_sample.yaml").read_text())
    want = yaml.safe_load((STARTER / f"models/{model}_sample.yaml").read_text())
    for key in ("unit", "alternatives_from", "od", "alternatives"):
        assert got.get(key) == want.get(key), key

    if model != "workplace_location":  # the other starters write their size terms in another layout
        return

    def sizes(path):
        rows = path.read_text().splitlines()
        return sorted(r for r in rows if r.startswith("size_"))

    def rounded(rows):
        return sorted(tuple(r.replace('""', "").split(",")[:3]) for r in rows)

    assert rounded(sizes(folder / f"{model}.csv")) == rounded(sizes(STARTER / f"models/{model}.csv"))


def test_wired_steps_match_the_starter(imported):
    def steps(path):
        return {  # a model's step, or one step per spec file where a model has several
            Path(s["spec"]).stem if "spec" in s else s["use"].split(".")[1]: {
                k: v for k, v in s.items() if k not in ("stage", "use", "spec")
            }
            for s in yaml.safe_load(path.read_text())["steps"]
            if "use" in s
        }

    got = steps(imported / "packages/activitysim/package.yaml")
    want = steps(STARTER / "package.yaml")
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
    """trip_purpose_and_destination is a step of python, with ActivitySim's MAX_ITERATIONS."""

    def python_steps(path):
        steps = yaml.safe_load(path.read_text())["steps"]
        return [s for s in steps if s.get("python") == "trips.trip_purpose_and_destination"]

    got = python_steps(imported / "packages/activitysim/package.yaml")
    assert got and got == python_steps(STARTER / "package.yaml")


def test_accessibility_is_the_asim_csv_with_the_skim_periods_named(imported):
    spec = yaml.safe_load((imported / "packages/activitysim/models/accessibility.yaml").read_text())
    assert spec["alternatives"][:2] == ["auPkRetail", "auPkTotal"]
    peak = spec["attributes"]["auPkRetail"]["jobs_auPkRetail"]
    assert peak == "dest.RETEMPN * exp((od.SOVTOLL_TIME__AM + do.SOVTOLL_TIME__PM) * -0.05)"


def test_every_coefficient_a_spec_reads_is_in_its_file(imported):
    """The run compiles each spec with its coefficients file: a name missing there stops the run."""
    import csv
    import re

    folder = imported / "packages/activitysim/models"
    for path in sorted(folder.glob("*.yaml")):
        spec = yaml.safe_load(path.read_text())
        if not isinstance(spec, dict) or not spec.get("coefficients") or "not_imported" in spec:
            continue
        names = {r["name"] for r in csv.DictReader((folder / spec["coefficients"]).open())}
        text = yaml.dump({k: v for k, v in spec.items() if k not in ("coefficients", "not_imported")})
        read = set(re.findall(r"\bp\.([A-Za-z_]\w*)", text))
        assert read <= names, (path.name, sorted(read - names)[:5])


def test_mwcog_imports_whole_and_lints_clean(tmp_path, capsys):
    """MWCOG's configs list no columns for their input tables, split the non-mandatory scheduling by purpose, take
    their cdap interactions as numbers and read period hours by purpose: the import still converts every row,
    imports every model and lints clean."""
    from choicegraph.cli import main as cli

    report = import_project([_configs("prototype_mwcog")], tmp_path / "mwcog")
    assert sum(m.unconverted for m in report.models) == 0
    assert not [m for m in report.models if m.note.startswith("not imported")]
    cli(["lint", str(tmp_path / "mwcog")])
    assert "no problems" in capsys.readouterr().out


@pytest.mark.slow
def test_mwcog_runs_every_step_on_the_examples_data(tmp_path):
    """The imported MWCOG project runs end to end on the example's 53-zone data (a sample of households): its
    tables are open, so the columns the specs read are the file's; a destination choice's own logsum is stored
    for the models after it; the skim periods are the configs' own."""
    import shutil

    from choicegraph.cli import main as cli

    project = tmp_path / "mwcog"
    data = _example_folder("prototype_mwcog", "data")  # beside the configs: the import globs the skims file there
    import_project([_configs("prototype_mwcog")], project)
    (project / "inputs").mkdir()
    for f in [*data.glob("*.csv"), data / "skims.omx"]:
        shutil.copy(f, project / "inputs" / f.name)
    text = (project / "project.yaml").read_text()
    (project / "project.yaml").write_text(text.replace("      hh_id: household_id\n", ""))  # the file has the new name
    assert cli(["run", str(project), "--option", "households=150", "--no-compile"]) in (0, None)
    steps = (project / "runs/base/steps.csv").read_text().splitlines()
    assert len(steps) - 1 == 37
    package = (project / "packages/activitysim/package.yaml").read_text()
    assert "logsum_as: workplace_location_logsum" in package


def test_arc_imports_its_stop_frequency_whose_segments_have_different_alternatives(tmp_path):
    """ARC's stop frequency specs do not all list the same alternatives (a segment lacks 1out_2in): the merged
    spec has 0 for the segments that lack it."""
    report = import_project([_configs("prototype_arc")], tmp_path / "arc")
    stop = next(m for m in report.models if m.model == "stop_frequency")
    assert not stop.note.startswith("not imported")


def test_the_import_skill_works_on_prototype_mtc(tmp_path):
    """The commands of choicegraph-import-activitysim: import, a report with nothing left, the write_tables step, lint clean."""
    import re
    import textwrap

    from choicegraph import cli
    from choicegraph.core.graph import describe

    skill = Path(__file__).parents[1] / "choicegraph/skills/choicegraph-import-activitysim/SKILL.md"
    out = tmp_path / "prototype_mtc"
    assert cli.main(["import", "activitysim", str(_configs()), str(out), "--name", "prototype_mtc"]) == 0
    report = (out / "import_report.md").read_text()
    assert "(0 not); 0 models not imported" in report
    assert describe(out).problems == []

    step = re.search(r"^ +(- use: activitysim\.write_tables\n(?: +(?!```)\S.*\n)+)", skill.read_text(), re.M)
    package = out / "packages/activitysim/package.yaml"
    package.write_text(package.read_text() + textwrap.dedent("   " + step.group(1)))
    assert describe(out).problems == []
