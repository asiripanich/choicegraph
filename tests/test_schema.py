"""JSON Schemas for the YAML files: editors read them, lint checks them."""

import json
import shutil
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

import pytest
from citydata import CITY, copy_city
import yaml

from choicegraph._yaml import read_yaml
from choicegraph.cli import main as cli
from choicegraph.core import estimate, estimation, parameters
from choicegraph.core.graph import describe
from choicegraph.schema import ESTIMATION, GLOBS, KINDS, NOT_MODELS, PARAMETERS, check, problems, schema
from choicegraph.spec import SpecError, with_named_specs

ROOT = Path(__file__).resolve().parents[1]
NAMED = {
    "project.yaml": "project",
    "package.yaml": "package",
    "entities.yaml": "entities",
    "models.yaml": "extension_models",
    "summaries.yaml": "summaries",
    "constants.yaml": "constants",
    "estimation.yaml": "estimation",
}


def _repo_files():
    for f in sorted(ROOT.glob("**/*.yaml")):
        rel = f.relative_to(ROOT).as_posix()
        if (
            rel.startswith((".", "benchmarks/activitysim/activitysim_configs", "tests/data/asim_configs"))
            or "/." in rel
        ):
            continue
        kind = "parameters" if f.name.endswith(".parameters.yaml") else NAMED.get(f.name)
        if kind is None and f.name in NOT_MODELS:
            continue
        if kind is None and ("/models/" in rel or rel.startswith(("benchmarks/skims/specs/", "tests/data/"))):
            kind = "model"
        if kind is not None:
            yield f, kind


def test_every_yaml_file_in_the_repository_fits_its_schema():
    files = list(_repo_files())
    assert len(files) > 50
    assert {k for _, k in files} == set(KINDS)
    found = [p for f, k in files for p in check(f, k)]
    assert found == []


def test_each_schema_is_a_draft_7_schema_with_a_title():
    for kind in KINDS:
        s = schema(kind)
        assert s["$schema"].startswith("http://json-schema.org/draft-07")
        assert s["title"].startswith("choicegraph")
        json.dumps(s)  # plain JSON


@pytest.mark.parametrize(
    "data, kind, expected",
    [
        (
            {"model": "m", "unit": "t", "nestz": {}},
            "model",
            "nestz: unknown key 'nestz'; did you mean 'nests'?",
        ),
        (
            {"model": "m", "unit": "t", "xyz": 1},
            "model",
            "xyz: unknown key 'xyz'; the file takes allow_zero_probs, alternatives",
        ),
        ({"package": "p", "skims": ["x"]}, "package", "skims: unknown key 'skims'"),
        (
            {"steps": [{"model": "a.yaml", "skims": ["x"]}]},
            "package",
            "steps[0].skims: unknown key 'skims'; steps[0] takes",
        ),
        ({"steps": [{"python": "s.f", "reads": 3}]}, "package", "steps[0].reads: a name, or a list of names"),
        ({"model": "m", "type": "activitysim.joint", "group": "g"}, "model", "needs member:"),
        ({"model": "m", "chooser": "firms", "alternatives": "zones"}, "model", "needs utility:"),
        ({"run": 3}, "project", "run: "),
        ({"model": "m", "unit": "t", "od": {"origin": "chooser.a"}}, "model", "od.origin: unknown key 'origin'"),
        ({"steps": [{"model": "a.yaml", "chunk_mb": 0}]}, "package", "steps[0].chunk_mb: must be above 0"),
        ({"save": {"reasons": "lots"}}, "project", "save.reasons: all, none, or a percent such as 1%"),
        (
            {"model": "m", "unit": "t", "type": "probit"},
            "model",
            "type: 'probit' is not one of ['mnl', 'nested_logit']",
        ),
        ({"entities": {"persons": {"key": "person_id", "links": {"home": {}}}}}, "entities", "links.home: needs to:"),
    ],
)
def test_problems_name_the_key_and_what_is_wrong(data, kind, expected):
    found = problems(data, kind)
    assert any(expected in p for p in found), found


def test_the_schemas_of_an_estimation_take_the_keys_its_reader_takes():
    entries, one, none = PARAMETERS["properties"]["parameters"]["anyOf"]
    models = ESTIMATION["properties"]["models"]["additionalProperties"]["anyOf"][0]
    assert set(one["properties"]) == set(parameters.PARAMETER_KEYS) and entries["items"] is one
    assert set(ESTIMATION["properties"]) == set(estimation.KEYS)
    assert set(models["properties"]) == set(estimation.MODEL_KEYS)
    assert all(ESTIMATION["properties"][k] is v for k, v in PARAMETERS["properties"].items())


@pytest.mark.parametrize(
    "good, bad, where, meant",
    [
        ("rows:", "row:", "parameters[0].row", "rows"),
        ("keep_sign:", "keep_sgn:", "parameters[1].keep_sgn", "keep_sign"),
        ("observed:", "observd:", "models.tour_mode.observd", "observed"),
        ("min_choosers:", "min_choser:", "min_choser", "min_choosers"),
    ],
)
def test_a_misspelt_key_of_an_estimation_is_refused_by_its_schema_and_its_reader(tmp_path, good, bad, where, meant):
    folder = tmp_path / "estimations/modes"
    shutil.copytree(ROOT / "tests/data/estimations/modes", folder)
    (tmp_path / "survey").mkdir()
    (tmp_path / "survey/project.yaml").write_text("name: survey\n")
    file = folder / "estimation.yaml"
    chain = [SimpleNamespace(folder=tmp_path)]
    assert check(file, "estimation") == [] and estimation.read(chain, "modes").min_choosers == 20
    file.write_text(file.read_text().replace(good, bad, 1))
    line = file.read_text().split(bad)[0].count("\n") + 1
    said = [p for p in check(file, "estimation") if f"{where}: unknown key" in p]
    assert len(said) == 1 and f"estimation.yaml:{line}:" in said[0] and f"did you mean '{meant}'?" in said[0]
    with pytest.raises(SpecError, match=f"{bad[:-1]}|needs rows:"):
        estimation.read(chain, "modes")


def test_a_parameters_file_is_no_model_spec():
    assert "!**/models/**/*.parameters.yaml" in GLOBS["model"]
    assert GLOBS["parameters"] == [f"**/*{estimate.SIDECAR}"]
    assert problems({"parameters": [], "fixd": {}}, "parameters") == ["fixd: unknown key 'fixd'; did you mean 'fixed'?"]


def test_every_form_of_step_takes_a_stage():
    od = {"from": "trips", "origin": "o", "destination": "d", "classes": "c"}
    for step in ({"model": "a.yaml"}, {"python": "s.f"}, {"use": "x.y", "spec": "a.yaml"}, {"od_matrices": od}):
        assert problems({"steps": [{**step, "stage": "trips"}]}, "package") == []
        assert problems({"steps": [{**step, "stage": 3}]}, "package") != []


def test_lint_reports_an_unknown_key_by_file_and_line(tmp_path, monkeypatch):
    root = tmp_path / "city"
    shutil.copytree(CITY, root, ignore=shutil.ignore_patterns("output*", "__pycache__"))
    monkeypatch.chdir(root)
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    text = spec.read_text().replace("\nnests:", "\nnestz:")
    spec.write_text(text)
    line = text.splitlines().index("nestz:") + 1
    found = describe(root).problems
    assert any(p.startswith(f"packages/travel/models/tour_mode.yaml:{line}: nestz: unknown key") for p in found), found


def test_lint_checks_the_specs_a_spec_names(tmp_path):
    root = copy_city(tmp_path / "city")
    models = root / "packages" / "travel" / "models"
    spec = (models / "tour_mode.yaml").read_text()
    (models / "to_work.yaml").write_text(f"{spec}\nwhen: chooser.age > 0\n")
    (models / "tour_mode.yaml").write_text(f"{spec}\nlogsums: {{to_work: to_work.yaml}}\n")
    (problem,) = [p for p in describe(root).problems if "unknown key 'when'" in p]
    assert "models/to_work.yaml:" in problem


def test_the_specs_a_spec_names_are_its_sample_its_logsums_and_its_members_models():
    models = Path(str(files("choicegraph.extensions.activitysim"))) / "projects/mtc/packages/activitysim/models"
    named = {n: {f.stem for f in with_named_specs(models / f"{n}.yaml")} - {n} for n in ("cdap", "school_location")}
    assert named == {
        "cdap": {"cdap_indiv", "cdap_extra"},
        "school_location": {"school_location_sample", "tour_mode_choice"},
    }


@pytest.mark.parametrize("text, where", [("a: 1\nb:\n  c: 1\n  d: 2\n  c: 3\n", "5"), ("a: {b: 1, b: 2}\n", "1")])
def test_a_key_written_twice_is_an_error(tmp_path, text, where):
    f = tmp_path / "m.yaml"
    f.write_text(text)
    with pytest.raises(SpecError, match=rf"m.yaml:{where}: not valid YAML: the key '[bc]' is written twice, first on"):
        read_yaml(f)
    f.write_text("a: &x {k: 1, j: 1}\nb: &y {<<: *x, k: 2}\nc: {<<: *y, k: 3}\n")  # a key over a merged one is not
    assert read_yaml(f)["c"] == {"j": 1, "k": 3}


def test_a_broken_yaml_file_says_where(tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text("model: m\nunit: [\n")
    (p,) = check(f, "model")
    assert "m.yaml:" in p and "not valid YAML" in p


def test_the_schema_command_writes_schemas_and_vscode_settings(tmp_path, capsys):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "project.yaml").write_text("name: p\npackages: []\n")
    assert cli(["schema", str(root)]) == 0
    assert "yaml.schemas" in capsys.readouterr().out
    written = sorted(p.name for p in (root / ".choicegraph" / "schemas").iterdir())
    assert written == sorted(f"{k}.schema.json" for k in KINDS)
    assert not (root / ".vscode").exists()

    settings = root / ".vscode" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"editor.tabSize": 2}))
    assert cli(["schema", str(root), "--vscode"]) == 0
    got = json.loads(settings.read_text())
    assert got["editor.tabSize"] == 2
    assert got["yaml.schemas"][".choicegraph/schemas/model.schema.json"] == GLOBS["model"]
    assert "!**/models/**/summaries.yaml" in GLOBS["model"]  # not a model spec, though it sits in models/
    assert yaml.safe_load((root / ".choicegraph/schemas/project.schema.json").read_text())["title"]

    settings.write_text('{\n  // a comment\n  "editor.tabSize": 2\n}\n')
    assert cli(["schema", str(root), "--vscode"]) == 0
    assert "// a comment" in settings.read_text()
    assert "not plain JSON" in capsys.readouterr().out


def test_the_schema_command_needs_a_project(tmp_path):
    assert cli(["schema", str(tmp_path)]) == 2
