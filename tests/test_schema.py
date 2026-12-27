"""JSON Schemas for the YAML files: editors read them, lint checks them."""

import functools
import json
import re
import shutil
from dataclasses import fields
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from choicegraph._yaml import SOLVE_KEYS, read_yaml
from choicegraph.cli import main as cli
from choicegraph.core.choices.capacity import EntityShadowPrice, Solve
from choicegraph.core.choices.models import load_model
from choicegraph.core.estimation import estimate, estimation
from choicegraph.core.lint.graph import describe
from choicegraph.core.settings import calibration, local, parameters
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.steps.package_files import load_package
from choicegraph.errors import SpecError
from choicegraph.schema import (
    CALIBRATION,
    CHOICE_SPEC,
    ENTITY_SPEC,
    ESTIMATION,
    GLOBS,
    KINDS,
    LOCAL,
    NOT_MODELS,
    PARAMETERS,
    check,
    problems,
    schema,
)
from choicegraph.spec import GRID_KEYS, PREPARE_KEYS, PROBABILITY_KEYS, SAMPLE_KEYS, SHADOW_KEYS, parse_spec
from choicegraph.spec_files import with_named_specs
from citydata import CITY, PACKAGES, copy_city

ROOT = Path(__file__).resolve().parents[1]
NAMED = {
    "project.yaml": "project",
    "region-project.yaml": "project",  # docs/mtc_loop_output/, which a run of the example writes
    "region-local.yaml": "local",
    "package.yaml": "package",
    "entities.yaml": "entities",
    "models.yaml": "extension_models",
    "summaries.yaml": "summaries",
    "segments.yaml": "segments",
    "constants.yaml": "constants",
    "calibration.yaml": "calibration",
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
        folder = {"scenarios": "scenario", "studies": "study"}.get(f.parent.name)
        kind = "parameters" if f.name.endswith(".parameters.yaml") else folder or NAMED.get(f.name)
        if kind is None and f.name in NOT_MODELS:
            continue
        if kind is None and ("/models/" in rel or rel.startswith("tests/data/")):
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
        ({"steps": [{"python": "s.f", "link": "home"}]}, "package", "steps[0].link: unknown key 'link'"),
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
        ({"skims": {"times": {"FAR": -1}}}, "scenario", "skims.times.FAR: must be 0 or more"),
        (
            {"skims": {"times": {"FAR": 2}}},
            "project",
            "an OMX file, a store folder, or store: and omx: (and small_zones:, times:); a list lays each over the ones before it, got a mapping",
        ),
    ],
)
def test_problems_name_the_key_and_what_is_wrong(data, kind, expected):
    found = problems(data, kind)
    assert any(expected in p for p in found), found


def test_whole_number_alternatives_are_members_of_a_nest_as_they_are_alternatives():
    spec = {"model": "cars", "unit": "households", "alternatives": [0, 1, 2], "utilities": ["p.asc[alt]"]}
    numbers, texts = ({**spec, "nests": {"own": members}} for members in ([1, 2], ["1", "2"]))
    assert problems(numbers, "model") == problems(texts, "model") == []
    assert parse_spec(numbers).nests == parse_spec(texts).nests
    wrong = problems({**spec, "nests": {"own": 1}}, "model")
    assert wrong == ["nests.own: a list of members, or a set's name, got an integer"]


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


def _of(schema: dict, *path) -> dict:
    """The mapping that a key takes: of the forms of a value, the one with keys."""
    for key in path:
        schema = schema["properties"][key]
        schema = next((form for form in schema.get("anyOf", ()) if "properties" in form), schema)
    return schema["properties"]


def test_the_schemas_of_a_calibration_and_local_yaml_take_the_keys_their_readers_take():
    assert set(LOCAL["properties"]) == set(local.KEYS)
    assert set(CALIBRATION["properties"]) == set(calibration.KEYS)
    assert set(_of(CALIBRATION, "run")) == set(calibration.RUN_KEYS)
    assert set(_of(CALIBRATION, "survey")) == set(calibration.SURVEY_KEYS)
    assert set(_of(CALIBRATION, "parameters")) == {*parameters.PARAMETER_KEYS, "link"}
    link = _of(CALIBRATION, "parameters", "link")
    assert set(link) == set(calibration.LINK_KEYS) and link["direction"]["enum"] == list(calibration.DIRECTIONS)
    goal = CALIBRATION["properties"]["targets"]["anyOf"][1]["additionalProperties"]["anyOf"][0]["properties"]
    assert set(goal) == set(calibration.TARGET_KEYS) and goal["loss"]["enum"] == list(calibration.LOSSES)
    method = _of(CALIBRATION, "method")
    assert method["use"]["enum"] == [m for m in method if m != "use"] and set(method) == {"use", *calibration.METHODS}
    for name, options in calibration.METHODS.items():
        assert set(_of(CALIBRATION, "method", name)) == set(options)


@pytest.mark.parametrize(
    ("file", "text", "said"),
    [
        ("local.yaml", "memroy: 16\n", r"local.yaml:1: memroy: .*; did you mean 'memory'\?"),
        ("local.yaml", "cores: 2\nruns_dir: 3\n", "local.yaml:2: runs_dir: expected a string or empty, got an integer"),
        ("local.yaml", "memory 16\n", "local.yaml: expected a mapping, got a string"),
        ("calibration.yaml", "targets: [a]\nwacth: [b]\n", r"calibration.yaml:2: wacth: .*; did you mean 'watch'\?"),
        ("calibration.yaml", "targets:\n  a:\n    weight: 0\n", "calibration.yaml:3: targets.a: weight: is a number"),
        ("calibration.yaml", "targets: [a]\ndescription: 3\n", "calibration.yaml:2: description: is text"),
        ("estimation.yaml", "models: {}\nsurvy: a\n", r"estimation.yaml:2: survy: .*; did you mean 'survey'\?"),
    ],
)
def test_a_mistake_in_a_settings_file_names_its_line(tmp_path, monkeypatch, file, text, said):
    root = copy_city(tmp_path / "city")
    monkeypatch.chdir(root)
    kind = file.removesuffix(".yaml")
    path = root / (file if kind == "local" else f"{kind}s/mine/{file}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    with pytest.raises(SpecError, match=f"^{path.parent.relative_to(root).as_posix()}/".removeprefix("^./") + said):
        chain = ProjectDecl.load(root).chain
        {"calibration": calibration.read, "estimation": estimation.read}[kind](chain, "mine")


def test_a_parameters_file_is_no_model_spec():
    assert "!**/models/**/*.parameters.yaml" in GLOBS["model"]
    assert GLOBS["parameters"] == [f"**/*{estimate.SIDECAR}"]
    assert problems({"parameters": [], "fixd": {}}, "parameters") == ["fixd: unknown key 'fixd'; did you mean 'fixed'?"]


def test_the_schema_names_the_keys_the_loaders_take():
    choice, entity = CHOICE_SPEC["properties"], ENTITY_SPEC["properties"]
    grid = choice["alternatives_from"]["anyOf"][1]
    for block, keys in (
        (grid, GRID_KEYS),
        (choice["prepare"], PREPARE_KEYS),
        (choice["probabilities"], PROBABILITY_KEYS),
        (choice["sample"], SAMPLE_KEYS),
        (choice["shadow_pricing"], SHADOW_KEYS),
        (entity["shadow_pricing"], [f.name for f in fields(EntityShadowPrice)]),
    ):
        assert list(block["properties"]) == list(keys)
    assert {f.name for f in fields(Solve)} <= set(SOLVE_KEYS)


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
    assert f"{models / 'to_work.yaml'}:" in problem


def test_the_specs_a_spec_names_are_its_sample_its_logsums_and_its_members_models():
    models = Path(str(files("choicegraph.extensions.activitysim"))) / "projects/mtc/packages/activitysim/models"
    named = {n: {f.stem for f in with_named_specs(models / f"{n}.yaml")} - {n} for n in ("cdap", "trip_destination")}
    assert named == {
        "cdap": {"cdap_indiv", "cdap_extra"},
        "trip_destination": {"trip_destination_sample", "trip_mode_choice"},
    }


@pytest.mark.parametrize("text, where", [("a: 1\nb:\n  c: 1\n  d: 2\n  c: 3\n", "5"), ("a: {b: 1, b: 2}\n", "1")])
def test_a_key_written_twice_is_an_error(tmp_path, text, where):
    f = tmp_path / "m.yaml"
    f.write_text(text)
    with pytest.raises(SpecError, match=rf"m.yaml:{where}: not valid YAML: the key '[bc]' is written twice, first on"):
        read_yaml(f)
    f.write_text("a: &x {k: 1, j: 1}\nb: &y {<<: *x, k: 2}\nc: {<<: *y, k: 3}\n")  # a key over a merged one is not
    assert read_yaml(f)["c"] == {"j": 1, "k": 3}


def test_each_reader_of_a_yaml_file_gets_its_own_copy(tmp_path):
    path = tmp_path / "project.yaml"
    path.write_text("name: p\nseed: 3\nrun: [travel]\n")
    first = read_yaml(path, kind="project")
    first["run"].append("mine")
    assert read_yaml(path, kind="project")["run"] == ["travel"]


def test_a_broken_yaml_file_says_where(tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text("model: m\nunit: [\n")
    (p,) = check(f, "model")
    assert "m.yaml:" in p and "not valid YAML" in p


def _places(value, path=()):
    yield path
    for key, inner in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
        yield from _places(inner, (*path, key))


def _with(value, path, put):
    """value with `put` at path."""
    if not path:
        return put
    out = value.copy()
    out[path[0]] = _with(value[path[0]], path[1:], put)
    return out


def test_a_wrong_type_at_any_place_is_refused_by_its_file(tmp_path):
    root = copy_city(tmp_path / "city", *PACKAGES)
    project = ProjectDecl.load(root)
    accepted, elsewhere = [], []
    for file in sorted(root.rglob("*.yaml")):
        text = file.read_text()
        data = yaml.safe_load(text)
        for path in _places(data):
            if path[:1] == ("options",) and len(path) > 1:
                continue  # an option holds what the project's own code takes
            here = functools.reduce(lambda v, key: v[key], path, data)
            wrong = _with(data, path, 3 if isinstance(here, (dict, list)) else [["a"]])
            file.write_text(yaml.dump(wrong, Dumper=getattr(yaml, "CSafeDumper", yaml.SafeDumper), sort_keys=False))
            try:
                if file.name == "project.yaml":
                    ProjectDecl.load(root)
                else:
                    for step in project.load_package(file.relative_to(root / "packages").parts[0]).models:
                        step.load()
                accepted.append((file.name, path))
            except SpecError as exc:
                if file.name not in str(exc):
                    elsewhere.append(str(exc))
        file.write_text(text)
    assert accepted == [] and elsewhere == []


@pytest.mark.parametrize(
    "file, old, new, said",
    [
        ("project.yaml", "seed: 42", "seed: a", "project.yaml:3: seed: expected an integer, got a string"),
        (
            "packages/travel/package.yaml",
            "[purpose]",
            "3",
            "package.yaml:4: publishes.logsum.by: a name, or a list of names, got an integer",
        ),
        ("packages/travel/package.yaml", "reads: [persons]", "reads: 3", "steps[0].reads: a name, or a list of names"),
        (
            "packages/travel/entities.yaml",
            "key: hh_id",
            "key: [hh_id]",
            "households.key: expected a string, got a list",
        ),
        ("packages/travel/models/tour_mode.yaml", "unit: tours", "unit: 3", "unit: expected a string, got an integer"),
    ],
)
def test_lint_says_where_a_type_is_wrong(tmp_path, capsys, file, old, new, said):
    root = copy_city(tmp_path / "city")
    text = (root / file).read_text()
    assert old in text
    (root / file).write_text(text.replace(old, new, 1))
    assert cli(["lint", str(root)]) != 0
    out = capsys.readouterr()
    assert said in out.out + out.err


def test_a_reader_that_minds_a_wrong_type_says_so_itself(tmp_path):
    f = tmp_path / "package.yaml"
    f.write_text("package: p\nsteps: {a: 3}\n")
    with pytest.raises(SpecError, match=r"package.yaml:2: p.steps.a: a stage is a list of its steps, in the order"):
        load_package(tmp_path)


def test_a_block_left_empty_is_an_error_only_where_it_cannot_be_read(tmp_path):
    root = copy_city(tmp_path / "city")
    file = root / "project.yaml"
    file.write_text(re.sub(r"(?m)^  (households|firms): .*\n", "", file.read_text()))
    assert any("options: expected a mapping, got empty" in p for p in describe(root).problems)
    assert ProjectDecl.load(root).options == {}
    file = root / "packages/travel/models/tour_mode.yaml"
    file.write_text(re.sub(r"(?m)^  pt: .*$", "  pt:", file.read_text()))
    with pytest.raises(SpecError, match=r"tour_mode.yaml:13: sets.pt: expected a list, got empty"):
        load_model(file)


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
