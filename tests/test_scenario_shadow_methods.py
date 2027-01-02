"""A scenario that finds the shadow prices of a model another way: `steps:` in its file (core.settings.extends.over)."""

import json

import polars as pl
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core.compare_results.benefits import why_not
from choicegraph.core.saved.compare_two_runs import edited_between, told_differently
from choicegraph.core.saved.results import Results
from choicegraph.core.settings.extends import config_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.scenario_parts import Parts
from choicegraph.errors import SpecError
from shadow_project import make

QUIET = ["--quiet"]
STEP = "workplace_location"


def scenario(proj, name, steps, **more):
    path = proj / "scenarios" / f"{name}.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(yaml.safe_dump({**more, **({} if steps is None else {"steps": steps})}, sort_keys=False))
    return path


def prices(**given):
    return {STEP: {"shadow_pricing": given}}


def found(proj, name=None):
    """How the model finds its prices, in the scenario: its settings as the step is given them."""
    (step,) = ProjectDecl.load(proj, scenario=name).load_package("work").steps
    return step.options.get("shadow_pricing")


@pytest.fixture
def proj(tmp_path):
    """The prices by simulation, as the spec says it, with settings of its own."""
    return make(tmp_path / "p", "method: simulation, max_iterations: 4, fail_threshold: 1")


def test_a_scenario_names_the_method(proj):
    scenario(proj, "expected", prices(method="expected"))
    assert found(proj) == {"method": "simulation", "max_iterations": 4, "fail_threshold": 1}
    assert found(proj, "expected") == {"method": "expected"}  # none of the other method's settings


def test_one_setting_goes_over_those_of_the_same_method(proj):
    scenario(proj, "longer", prices(max_iterations=9))
    assert found(proj, "longer") == {"method": "simulation", "max_iterations": 9, "fail_threshold": 1}


def test_a_method_in_project_yaml_starts_from_its_own_defaults_too(proj):
    project = proj / "project.yaml"
    project.write_text(project.read_text() + yaml.safe_dump({"steps": prices(method="ctramp", damping=0.5)}))
    assert found(proj) == {"method": "ctramp", "damping": 0.5}
    scenario(proj, "expected", prices(method="expected"))
    scenario(proj, "damped", prices(damping=0.8))
    assert found(proj, "expected") == {"method": "expected"}
    assert found(proj, "damped") == {"method": "ctramp", "damping": 0.8}


def test_a_scenario_takes_the_method_of_the_one_it_starts_from(proj):
    scenario(proj, "expected", {f"work.{STEP}": {"shadow_pricing": {"method": "expected", "max_iterations": 30}}})
    scenario(proj, "policy", prices(max_iterations=7), extends="expected")
    scenario(proj, "back", prices(method="simulation"), extends="expected")
    assert found(proj, "policy") == {"method": "expected", "max_iterations": 7}
    assert found(proj, "back") == {"method": "simulation"}


def test_null_finds_no_prices(proj):
    scenario(proj, "none", {STEP: {"shadow_pricing": None}})
    assert not found(proj, "none")


@pytest.mark.parametrize(
    "steps, said",
    [
        ({STEP: None}, r"none\.yaml:3: steps: workplace_location: a scenario can't take a step out"),
        ({STEP: {"with": {"keep": 1}}}, "with: cannot change in a scenario, which sets only shadow_pricing: of a step"),
        ({STEP: {}}, "says how the step's shadow prices are found"),
        ({STEP: {"shadow_pricing": {}}}, "says how the step's shadow prices are found"),
        ([STEP], "steps: maps a step to how its shadow prices are found"),
        ({"workplace": {"shadow_pricing": {"method": "expected"}}}, r"workplace: the run has no such step; closest: w"),
        ({"home.x": {"shadow_pricing": {"method": "expected"}}}, "home.x: the run has no such step"),
        (prices(supply="1"), "changes how the prices are found"),
    ],
)
def test_what_a_scenario_may_not_say_of_a_step(proj, steps, said):
    path = scenario(proj, "none", steps, description="x")
    with pytest.raises(SpecError, match=said) as error:
        found(proj, "none")
    assert path.name in str(error.value)


def test_a_misspelt_method_is_said_at_the_scenarios_file(proj, capsys):
    scenario(proj, "wrong", prices(method="expcted"))
    assert main(["run", str(proj), "--scenario", "wrong", *QUIET]) != 0
    said = capsys.readouterr().err
    assert "'expcted'" in said and "wrong.yaml" in said


def test_settings_over_no_prices_need_a_method(proj):
    scenario(proj, "none", {STEP: {"shadow_pricing": None}})
    scenario(proj, "more", prices(max_iterations=7), extends="none")
    with pytest.raises(SpecError, match=r"more\.yaml.*finds no shadow prices here, so name the method"):
        ProjectDecl.load(proj, scenario="more")


def test_config_says_which_file_finds_the_prices(proj):
    scenario(proj, "expected", prices(method="expected"))
    rows = {key: by for key, _, by in config_rows(ProjectDecl.load(proj, scenario="expected"))}
    assert rows[f"steps.work.{STEP}"] == "scenarios/expected.yaml"


def test_a_part_of_a_scenario_keeps_or_leaves_the_method(proj):
    scenario(proj, "both", prices(method="expected"), coefficients={STEP: {"pull": 1.0}})
    decl = ProjectDecl.load(proj, scenario="both")
    parts = Parts.of(decl.scenario, ProjectDecl.load(proj))
    method = f"shadow prices of {STEP}"
    assert [p.name for p in parts.parts] == ["pull", method]
    assert "steps" not in yaml.safe_load(parts.files("a", ["pull"])["a.yaml"])
    assert yaml.safe_load(parts.files("a", [method])["a.yaml"])["steps"] == prices(method="expected")


# --------------------------------------------------------------------------- runs of two methods
@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """The project by simulation, a scenario by the expected method, and a policy that starts from that one."""
    proj = make(tmp_path_factory.mktemp("methods") / "p", "method: simulation, max_iterations: 4, fail_threshold: 1")
    scenario(proj, "expected", prices(method="expected"))
    scenario(proj, "policy", None, extends="expected", coefficients={STEP: {"pull": 1.0}})
    for args in ([], ["--scenario", "expected"], ["--scenario", "policy"]):
        assert main(["run", str(proj), *args, *QUIET]) == 0
    return proj


def of(proj, *names):
    return [Results.of(proj / "runs" / name, "a test") for name in names]


def test_compare_says_that_the_methods_differ(runs, capsys):
    base, expected, policy = of(runs, "base", "expected", "policy")
    line = f"shadow prices of {STEP}: base by simulation, expected by expected"
    assert told_differently(base, expected) == [line]
    assert told_differently(base, expected, prices=False) == [] == told_differently(expected, policy)
    assert main(["compare", "expected", str(runs)]) == 0
    assert line in " ".join(capsys.readouterr().out.split())


def test_an_edit_of_the_step_in_the_project_is_still_seen(runs, tmp_path):
    base, expected = of(runs, "base", "expected")
    state = json.loads(json.dumps(expected.meta))
    state["state"]["own_settings"][f"work.{STEP}"] = "edited"
    assert edited_between(base, expected) == []
    assert edited_between(base, Results(expected.folder, state)) == [f"the settings of work.{STEP}"]


def test_who_gains_is_refused_between_two_methods(runs):
    base, expected, policy = of(runs, "base", "expected", "policy")
    assert f"the shadow prices of {STEP} by different methods (base by simulation, expected by expected)" in why_not(
        base, expected
    )
    assert "by different methods" not in why_not(expected, policy)


def test_the_run_says_that_the_prices_start_afresh(runs, capsys):
    capsys.readouterr()
    assert main(["run", str(runs), "--scenario", "expected", "--name", "again", *QUIET]) == 0
    said = "workplace_location starts afresh (runs/base found them by simulation, and this run does by expected)"
    assert f"shadow prices: {said}" in capsys.readouterr().out
    folder = "shadow_prices"
    one, other = (next((runs / "runs" / n).rglob(f"{folder}/{STEP}.parquet")) for n in ("expected", "again"))
    assert pl.read_parquet(one).equals(pl.read_parquet(other))


def test_prices_of_another_method_cannot_be_kept(runs, capsys):
    scenario(runs, "by_ctramp", prices(method="ctramp"), extends="expected")
    args = ["--scenario", "by_ctramp", "--base", "expected", "--option", "keep_shadow_prices=true"]
    assert main(["run", str(runs), *args, *QUIET]) != 0
    err = capsys.readouterr()
    assert "workplace_location by expected there and by ctramp here" in " ".join((err.out + err.err).split())


def test_the_runs_of_a_study_keep_the_method(runs):
    from choicegraph.core.settings import studies
    from choicegraph.core.settings.study_draws import Changes

    (runs / "studies").mkdir(exist_ok=True)
    (runs / "studies" / "pulls.yaml").write_text(
        "runs: 2\nscenarios: [expected]\n"
        + yaml.safe_dump({"vary": {"coefficients": {STEP: {"pull": {"from": "-10%", "to": "+10%"}}}}})
    )
    decl = ProjectDecl.load(runs, scenario="policy")
    study = studies.read(decl.chain, "pulls")
    made, _ = Changes.of(study, decl, None).files(None, "a", "x")
    assert yaml.safe_load(made["a.yaml"])["steps"] == {f"work.{STEP}": {"shadow_pricing": {"method": "expected"}}}
