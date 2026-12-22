"""package.yaml lists steps by name and by stage; a step's settings are the step: block of models/<name>.yaml.

    uses: activitysim
    steps:
      long_term: [school_location, workplace_location]

A step written out in full stays valid, in either form of steps:.
"""

import pytest

from choicegraph import schema
from choicegraph.core.decl import SpecError, load_package


def _package(tmp_path, steps: str, files: dict[str, str], uses: str | None = "activitysim"):
    root = tmp_path / "pkg"
    (root / "models").mkdir(parents=True)
    for name, text in files.items():
        (root / "models" / f"{name}.yaml").write_text(text)
    head = "package: pkg\n" + (f"uses: {uses}\n" if uses else "")
    (root / "package.yaml").write_text(f"{head}steps:\n{steps}")
    return root


def test_names_by_stage_are_the_steps_written_in_full(tmp_path):
    by_name = _package(
        tmp_path / "a",
        "  long_term: [school_location, workplace_location]\n  tours: [tour_mode_choice, atwork_subtour_mode_choice]\n",
        {
            "school_location": "step: {with: {shadow_pricing: {method: simulation}}}\nmodel: school_location\n",
            "workplace_location": "model: workplace_location\n",
            "tour_mode_choice": "model: tour_mode_choice\n",
            "atwork_subtour_mode_choice": "step: {spec: models/tour_mode_choice.yaml}\n",
        },
    )
    in_full = _package(
        tmp_path / "b",
        "  - stage: long_term\n    use: activitysim.school_location\n    with: {shadow_pricing: {method: simulation}}\n"
        "  - use: activitysim.workplace_location\n"
        "  - stage: tours\n    use: activitysim.tour_mode_choice\n"
        "  - use: activitysim.atwork_subtour_mode_choice\n    spec: models/tour_mode_choice.yaml\n",
        {"school_location": "", "workplace_location": "", "tour_mode_choice": ""},
    )
    got, want = load_package(by_name).steps, load_package(in_full).steps
    assert [s.label for s in got] == [
        "school_location",
        "workplace_location",
        "tour_mode_choice",
        "atwork_subtour_mode_choice",
    ]
    assert [(s.label, s.kind, s.stage, s.options) for s in got] == [(s.label, s.kind, s.stage, s.options) for s in want]
    assert [s.target.rsplit("/", 1)[-1] for s in got][-1] == "tour_mode_choice.yaml"
    # a named step points at the file and line that hold its settings; one with no file, at package.yaml
    assert got[0].file.endswith("models/school_location.yaml") and got[0].line == 1
    assert got[3].file.endswith("models/atwork_subtour_mode_choice.yaml")
    assert not schema.check(by_name / "package.yaml", "package")
    assert not schema.check(by_name / "models" / "atwork_subtour_mode_choice.yaml", "model")


def test_a_step_says_what_it_is_when_its_name_is_not_the_extensions(tmp_path):
    root = _package(
        tmp_path,
        "  accessibility: [accessibility_peak]\n  own: [cars_per_worker, av, trip_matrices, write_tables]\n",
        {
            "accessibility_peak": "step: {use: activitysim.accessibility}\nmodel: accessibility_peak\n",
            "cars_per_worker": "step: {python: steps.cars_per_worker, reads: [households.cars], writes: [households.x]}\n",
            "av": "step: {as: {av: owns_av}}\nmodel: av\n",  # no extension model of this name: the spec the file holds
            "trip_matrices": (
                "step: {od_matrices: {from: trips, origin: origin, destination: destination, "
                "classes: models/trip_matrices.yaml#classes}}\nclasses: {all: {}}\n"
            ),
            "write_tables": "step: {description: the final tables}\ntrips: {columns: [trip_id]}\n",
        },
    )
    steps = load_package(root).steps
    assert [(s.label, s.kind, s.stage) for s in steps] == [
        ("accessibility_peak", "model", "accessibility"),
        ("cars_per_worker", "python", "own"),
        ("av", "model", "own"),
        ("od_matrices.trip_matrices", "od_matrices", "own"),  # listed by the matrices' name
        ("write_tables", "python", "own"),  # a step the extension ships
    ]
    assert steps[0].options["use"] == "activitysim.accessibility"
    assert steps[0].target.endswith("models/accessibility_peak.yaml")  # the file is the model's spec
    assert steps[2].options["as"] == {"av": "owns_av"} and "use" not in steps[2].options
    assert steps[4].options["description"] == "the final tables"


def test_a_stage_takes_names_and_steps_in_full_together(tmp_path):
    root = _package(
        tmp_path,
        "  long_term:\n    - school_location\n    - use: activitysim.workplace_location\n      spec: models/other.yaml\n"
        "    - activitysim.auto_ownership\n",
        {"school_location": "model: x\n", "other": "", "auto_ownership": ""},
    )
    steps = load_package(root).steps
    assert [(s.label, s.stage) for s in steps] == [
        ("school_location", "long_term"),
        ("other", "long_term"),
        ("auto_ownership", "long_term"),
    ]
    assert steps[1].file.endswith("package.yaml") and steps[1].line == 6


def test_a_list_takes_names_too_and_project_yaml_changes_a_named_step(tmp_path):
    root = _package(
        tmp_path,
        "  - school_location\n  - stage: later\n    use: activitysim.workplace_location\n",
        {
            "school_location": "step: {with: {shadow_pricing: {method: simulation}}}\nmodel: x\n",
            "workplace_location": "",
        },
    )
    assert [(s.label, s.stage) for s in load_package(root).steps] == [
        ("school_location", "pkg"),
        ("workplace_location", "later"),
    ]
    changed = load_package(root, changes={"school_location": {"with": {"shadow_pricing": None}}}).steps[0]
    assert "shadow_pricing" not in (changed.options.get("with") or {})


@pytest.mark.parametrize(
    "steps, files, uses, problem",
    [
        ("  a: [nothing_here]\n", {}, "activitysim", "there is no models/nothing_here.yaml and no model or step"),
        ("  a: [nothing_here]\n", {}, None, "uses: names no extension"),
        ("  a: [only_settings]\n", {"only_settings": "step: {with: {x: 1}}\n"}, None, "says no step"),
        ("  a: [school_location]\n", {"school_location": "step: [1]\n"}, "activitysim", "step: is a mapping"),
        ("  a: [school_location]\n", {"school_location": "step: {stage: b}\n"}, "activitysim", "can't set stage"),
        ("  a: [school_location]\n  a2: []\n", {"school_location": ""}, "activitysim", "a stage is a list"),
        (
            "  a: [{stage: b, use: activitysim.school_location}]\n",
            {"school_location": ""},
            "activitysim",
            "take stage: out",
        ),
        ("  Bad Name: [school_location]\n", {"school_location": ""}, "activitysim", "stage: is a name"),
        (  # the name a step is listed by is the name a run, status and project.yaml's steps: know it by
            "  a: [work]\n",
            {"work": "step: {use: activitysim.workplace_location, spec: models/other.yaml}\n", "other": ""},
            "activitysim",
            "is the step 'other'",
        ),
        ("  a: [school_location]\n", {"school_location": ""}, "no_such_extension", "no installed extension"),
    ],
)
def test_what_is_refused(tmp_path, steps, files, uses, problem):
    with pytest.raises(SpecError, match=problem):
        load_package(_package(tmp_path, steps, files, uses))


def test_a_project_that_replaces_a_spec_keeps_its_parents_step_settings(tmp_path):
    parent = _package(
        tmp_path / "parent",
        "  a: [school_location]\n",
        {
            "school_location": "# the parent's\nstep: {with: {shadow_pricing: {method: simulation}}}\nmodel: school_location\n"
        },
    )
    child = tmp_path / "child"
    (child / "models").mkdir(parents=True)
    spec = child / "models" / "school_location.yaml"
    settings = lambda: load_package([child, parent]).steps[0]  # noqa: E731
    spec.write_text("model: school_location\n")
    step = settings()
    assert step.target == str(spec) and step.options["with"]["shadow_pricing"] == {"method": "simulation"}
    assert step.file.startswith(str(parent)) and step.line == 2  # where the settings are written
    spec.write_text("step: {with: {shadow_pricing: {method: ctramp}}}\nmodel: school_location\n")
    assert settings().options["with"]["shadow_pricing"] == {"method": "ctramp"}  # its own block takes its place whole
    spec.write_text("step: {}\nmodel: school_location\n")
    assert "shadow_pricing" not in (settings().options.get("with") or {})  # and an empty one says none


@pytest.mark.parametrize(
    "step, file",
    [
        ("  - use: activitysim.school_location\n", "school_location"),
        ("  - use: activitysim.workplace_location\n    spec: models/own.yaml\n", "own"),
    ],
)
def test_a_step_block_nothing_reads_is_an_error(tmp_path, step, file):
    text = "step: {with: {shadow_pricing: {method: simulation}}}\nmodel: m\n"
    with pytest.raises(
        SpecError, match=rf"models/{file}.yaml: its step: block is read only for a step package.yaml lists by its name"
    ):
        load_package(_package(tmp_path, step, {file: text}))


def test_a_spec_is_read_without_its_step_block(tmp_path):
    from choicegraph._yaml import load_spec_yaml

    text = "step: {with: {counts: alts}}\nmodel: m\nunit: persons\n"
    assert load_spec_yaml(text) == {"model": "m", "unit": "persons"}
    file = tmp_path / "m.yaml"
    file.write_text("step: {with: {counts: alts}, no_such_key: 1}\nmodel: m\nunit: persons\nalternatives: [a, b]\n")
    problems = schema.check(file, "model")
    assert len(problems) == 1 and "no_such_key" in problems[0]
