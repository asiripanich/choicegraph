"""A problem lint reports says which step it is about and where to mend it, beside its text (core.lint.problems)."""

import pickle

from choicegraph.core.lint.graph import describe
from choicegraph.core.lint.problems import Problem
from choicegraph.yaml_lines import shown
from citydata import copy_city


def _step(graph, label):
    return next(n.id for n in graph.nodes.values() if n.id.startswith("s:") and n.label == label)


def test_a_problem_names_its_step_file_and_line(tmp_path):
    city = copy_city(tmp_path / "city")
    package = city / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("reads: [log, tours, zones]", "reads: [log, tours, zones, nowhere]"))
    g = describe(city)
    (problem,) = g.problems
    assert problem.step == _step(g, "accessibility")
    assert problem.file == shown(package) and problem.startswith(f"{problem.file}:{problem.line}: travel.steps[")
    assert "- python: steps.accessibility" in package.read_text().splitlines()[problem.line - 1]
    assert g.problems_of(problem.step) == [problem] and g.problems_of(_step(g, "make_tours")) == []


def test_a_problem_in_a_spec_file_is_its_steps(tmp_path):
    city = copy_city(tmp_path / "city")
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + "\nnonsense: 1\n")
    g = describe(city)
    found = g.problems_of(_step(g, "tour_mode"))
    assert any(p.file == shown(spec) and p.line == len(spec.read_text().splitlines()) for p in found)
    assert g.problems_of(_step(g, "make_tours")) == []


def test_the_place_goes_first_and_the_rest_of_the_text_stays():
    assert Problem("no such table").located() == "no such table"
    here = Problem("travel.steps[0]: no such table", step="s:travel:0").located("package.yaml:12")
    assert here == "package.yaml:12: travel.steps[0]: no such table"
    assert (here.step, here.file, here.line) == ("s:travel:0", "package.yaml", 12)
    spec = Problem("travel.steps[0]: models/m.yaml:3: bad name").located("package.yaml:12")
    assert (spec, spec.file, spec.line) == ("models/m.yaml:3: travel.steps[0]: bad name", "models/m.yaml", 3)
    flow = here.of(f"flow am: {here}")
    assert flow.startswith("flow am: package.yaml:12") and flow.step == "s:travel:0"
    assert vars(pickle.loads(pickle.dumps(here))) == vars(here)
