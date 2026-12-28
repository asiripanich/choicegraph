"""package.yaml lists steps by name and by stage; a step's settings are top-level keys of models/<name>.yaml, beside its
spec.

    steps:
      long_term: [school_location, workplace_location]

A step written out in full stays valid, in either form of steps:.
"""

from pathlib import Path

import pytest

from choicegraph import schema
from choicegraph._yaml import read_spec_yaml
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.steps.steps import MatricesStep, ModelStep, PythonStep, ShippedStep
from choicegraph.errors import SpecError

PRICED = "model: x\nalternatives_from: zones\nshadow_pricing: {method: simulation, supply: dest.jobs}\n"


def _package(tmp_path, steps: str, files: dict[str, str], name: str = "activitysim"):
    """A package folder; one named after an installed extension has the extension's models and steps by name."""
    root = tmp_path / name
    (root / "models").mkdir(parents=True)
    for file, text in files.items():
        (root / "models" / f"{file}.yaml").write_text(text)
    (root / "package.yaml").write_text(f"steps:\n{steps}")
    return root


def _said(steps):
    return [(s.label, type(s), s.stage, s.options) for s in steps]


def test_names_by_stage_are_the_steps_written_in_full(tmp_path):
    files = {
        "school_location": "with: {logsum_as: school_logsum}\n" + PRICED,
        "workplace_location": "model: workplace_location\n",
        "tour_mode_choice": "model: tour_mode_choice\n",
    }
    by_name = _package(
        tmp_path / "a",
        "  long_term: [school_location, workplace_location]\n  tours: [tour_mode_choice, atwork_subtour_mode_choice]\n",
        files,
    )
    in_full = _package(
        tmp_path / "b",
        "  - stage: long_term\n    use: activitysim.school_location\n    spec: models/school_location.yaml\n"
        "    with: {logsum_as: school_logsum}\n"
        "  - use: activitysim.workplace_location\n    spec: models/workplace_location.yaml\n"
        "  - stage: tours\n    use: activitysim.tour_mode_choice\n"
        "  - use: activitysim.atwork_subtour_mode_choice\n    spec: models/tour_mode_choice.yaml\n",
        {**files, "school_location": PRICED},
    )
    got, want = load_package(by_name).steps, load_package(in_full).steps
    assert [s.label for s in got][:3] == ["school_location", "workplace_location", "tour_mode_choice"]
    assert _said(got) == _said(want)
    assert got[0].options["shadow_pricing"] == {"method": "simulation"}
    assert (
        Path(got[3].target) == by_name / "models" / "tour_mode_choice.yaml"
    )  # the extension's model says whose spec it takes
    # a named step points at the file that holds its settings; one with no file, at package.yaml
    assert Path(got[0].file) == by_name / "models" / "school_location.yaml" and got[0].line == 1
    assert got[3].file.endswith("package.yaml")
    assert not schema.check(by_name / "package.yaml", "package")


def test_a_step_says_what_it_is_when_its_name_is_not_the_extensions(tmp_path):
    root = _package(
        tmp_path,
        "  accessibility: [accessibility_peak]\n  own: [cars_per_worker, av, trip_matrices, write_tables]\n",
        {
            "accessibility_peak": "use: accessibility\nmodel: accessibility_peak\n",
            "cars_per_worker": "python: steps.cars_per_worker\nreads: [households.cars]\nwrites: [households.x]\n",
            "av": "as: {av: owns_av}\nmodel: av\n",  # no extension model of this name: the spec the file holds
            "trip_matrices": "od_matrices: {from: trips, origin: origin, destination: destination}\nclasses: {all: {}}\n",
            "write_tables": "trips: {columns: [trip_id]}\n",
        },
    )
    steps = load_package(root).steps
    assert [(s.label, type(s), s.stage) for s in steps] == [
        ("accessibility_peak", ModelStep, "accessibility"),
        ("cars_per_worker", PythonStep, "own"),
        ("av", ModelStep, "own"),
        ("od_matrices.trip_matrices", MatricesStep, "own"),  # listed by the matrices' name
        ("write_tables", ShippedStep, "own"),  # a step the extension ships
    ]
    assert steps[0].options["use"] == "activitysim.accessibility"
    assert Path(steps[0].target) == root / "models" / "accessibility_peak.yaml"  # the file is the model's spec
    assert steps[2].options["as"] == {"av": "owns_av"} and "use" not in steps[2].options
    assert steps[4].options["with"]["tables"]["trips"]["columns"] == [["", "trip_id"]]  # the rest of the file
    for name in ("accessibility_peak", "cars_per_worker", "trip_matrices"):
        assert not schema.check(root / "models" / f"{name}.yaml", "step"), name


def test_like_starts_from_another_steps_settings(tmp_path):
    root = _package(
        tmp_path,
        "  a: [first, second]\n",
        {
            "first": "python: steps.first\nreads: [a]\nwrites: [b]\nwith: {gap: 1, cores: 4, classes: {car: 1}}\n",
            "second": "python: steps.second\nreads: [a]\nwrites: [b]\nlike: first\nwith: {gap: null, classes: {truck: 2}}\n",
        },
        "pkg",
    )
    first, second = load_package(root).steps
    assert second.options["with"] == {"cores": 4, "classes": {"car": 1, "truck": 2}}
    assert first.options["with"] == {"gap": 1, "cores": 4, "classes": {"car": 1}}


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
    assert steps[1].file.endswith("package.yaml") and steps[1].line == 4


def test_a_plain_list_takes_names_too(tmp_path):
    root = _package(
        tmp_path,
        "  - school_location\n  - stage: later\n    use: activitysim.workplace_location\n",
        {"school_location": "model: x\n", "workplace_location": ""},
    )
    assert [(s.label, s.stage) for s in load_package(root).steps] == [
        ("school_location", "activitysim"),
        ("workplace_location", "later"),
    ]


def test_project_yaml_changes_how_a_steps_prices_are_found(tmp_path):
    root = _package(tmp_path, "  a: [school_location]\n", {"school_location": PRICED})

    def prices(change):
        return load_package(root, changes={"school_location": {"shadow_pricing": change}}).steps[0].options

    assert prices({"max_iterations": 3})["shadow_pricing"] == {"method": "simulation", "max_iterations": 3}
    assert "shadow_pricing" not in prices(None)
    with pytest.raises(SpecError, match="not supply; for that, give the project its own copy"):
        prices({"supply": "dest.other"})
    (root / "models" / "school_location.yaml").write_text("model: x\nshadow_pricing: {supply: space}\n")
    with pytest.raises(SpecError, match="null is for a model with alternatives_from:"):
        prices(None)


def test_a_step_leaves_alone_the_settings_of_the_one_whose_spec_it_shares(tmp_path):
    """The tours from work choose with the spec of tour_mode_choice, and a package may take them without the tours from home."""
    spec = "with: {cars: {modes: [DRIVEALONE]}}\nmodel: x\n"
    (step,) = load_package(_package(tmp_path, "  a: [atwork_subtour_mode_choice]\n", {"tour_mode_choice": spec})).steps
    assert step.label == "atwork_subtour_mode_choice" and "cars" not in str(step.options)


def test_project_yaml_adds_a_step_the_package_holds_and_does_not_list(tmp_path):
    root = _package(
        tmp_path,
        "  a: [school_location]\n  b: [auto_ownership]\n",
        {"school_location": "model: x\n", "auto_ownership": "model: x\n", "extra": "model: x\n"},
    )
    steps = load_package(root, changes={"extra": {"after": "activitysim.school_location"}}).steps
    assert [(s.label, s.stage) for s in steps] == [("school_location", "a"), ("extra", "a"), ("auto_ownership", "b")]


@pytest.mark.parametrize(
    "steps, files, name, problem",
    [
        (
            "[nothing_here]",
            {},
            "activitysim",
            "there is no models/nothing_here.yaml, and the extension activitysim has no",
        ),
        ("[nothing_here]", {}, "pkg", "there is no models/nothing_here.yaml; "),
        ("[only_settings]", {"only_settings": "with: {x: 1}\n"}, "pkg", "does not say what the step is"),
        ("[school_location]\n  a2: x", {"school_location": ""}, "activitysim", "list of"),
        ("[{stage: b, use: activitysim.school_location}]", {"school_location": ""}, "activitysim", "take stage: out"),
        ("[both]", {"both": "python: steps.a\nuse: activitysim.write_tables\n"}, "pkg", "not both"),
        ("[s]", {"s": "python: steps.s\nreads: [a]\nwrites: []\nwth: {x: 1}\n"}, "pkg", r"unknown keys \['wth'\]"),
        *(  # settings that say what happens to a choice, on a step that makes none
            ("[s]", {"s": f"python: steps.s\nreads: []\nwrites: []\n{key}: b\n"}, "pkg", f"{key}: is for model steps")
            for key in ("as", "link", "then")
        ),
        *(
            ("[m]", {"m": f"as: {{{columns}}}\nmodel: m\n"}, "pkg", f"as: makes one column .* this names {said}")
            for columns, said in (("a: go, b: stay", "a, b"), ("", "none"))
        ),
        ("[{model: models/m.yaml, choosers: b}]", {"m": "model: m\n"}, "pkg", "says who chooses, with unit:"),
        ("[s]", {"s": "with: {x: 1\nmodel: s\n"}, "pkg", r"models[/\\]s.yaml:\d+: not valid YAML"),
        ("[a, b]", {"a": "like: b\npython: s.a\n", "b": "like: a\npython: s.b\n"}, "pkg", "round in a circle"),
        (  # the name a step is listed by is the name a run, status and project.yaml's steps: know it by
            "[work]",
            {"work": "use: workplace_location\nspec: other.yaml\n", "other": ""},
            "activitysim",
            "is the step 'other'",
        ),
        (  # settings in a file that a written-out step does not read
            "[{model: models/m.yaml}]",
            {"m": "as: {m: x}\nmodel: m\n"},
            "pkg",
            "nothing reads as: in .*m.yaml, since package.yaml writes the step out",
        ),
    ],
)
def test_what_is_refused(tmp_path, steps, files, name, problem):
    with pytest.raises(SpecError, match=problem):
        load_package(_package(tmp_path, f"  a: {steps}\n", files, name))


def test_a_spec_is_read_without_the_steps_settings(tmp_path):
    text = "with: {counts: alts}\nmodel: m\nunit: persons\nshadow_pricing: {method: ctramp, supply: dest.jobs}\n"
    file = tmp_path / "m.yaml"
    file.write_text(text)
    assert read_spec_yaml(file) == {"model": "m", "unit": "persons", "shadow_pricing": {"supply": "dest.jobs"}}
    file.write_text("wiht: {counts: alts}\nmodel: m\nunit: persons\nalternatives: [a, b]\n")
    problems = schema.check(file, "model")
    assert len(problems) == 1 and "wiht" in problems[0]
