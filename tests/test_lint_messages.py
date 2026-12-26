"""`choicegraph lint` says each mistake once, in one line, at the file and line to change, with the nearest name; what it
could not check because of that mistake it does not complain about."""

import numpy as np
import pytest

from choicegraph.cli import main
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages.extensions import extension_model
from choicegraph.errors import SpecError
from choicegraph.omx import convert_omx, write_omx
from citydata import copy_city


def _edit(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))
    return 1 + text[: text.index(old)].count("\n")


def _only(proj) -> str:
    (problem,) = describe(proj).problems
    assert "\n" not in problem
    return problem


def test_a_file_that_is_not_yaml_is_one_line_with_its_file_and_line(city, capsys):
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    line = _edit(spec, "nests:", "nests: a: b")
    assert f"tour_mode.yaml:{line}: not valid YAML: mapping values are not allowed" in _only(city)
    (city / "project.yaml").write_text("name: city\npackages: [travel\n")
    assert main(["lint", str(city)]) == 2
    err = capsys.readouterr().err
    assert "project.yaml:" in err and "not valid YAML" in err and "Traceback" not in err


def test_a_misspelt_column_points_at_the_spec_with_the_nearest_name(city):
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    line = _edit(spec, "person.has_transit_pass", "person.has_transit_pas")
    problem = _only(city)
    assert f"tour_mode.yaml:{line}: " in problem
    assert problem.endswith("which persons does not declare; did you mean 'has_transit_pass'?")


def test_the_columns_a_formula_lacks_are_named_in_the_same_order_in_every_run(city):
    _edit(
        city / "packages" / "travel" / "entities.yaml",
        "age >= 17 and has_licence",
        "zinc + tin + iron + gold + lead > 0",
    )
    found = [p.split("reads ")[1].split(",")[0] for p in describe(city).problems if "persons.licensed_adult" in p]
    assert found == ["'gold'", "'iron'", "'lead'", "'tin'", "'zinc'"]


def test_a_link_the_choosers_do_not_have_names_the_one_that_has_the_column(city):
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    line = _edit(spec, "(hh.cars == 1)", "(home.cars == 1)")
    problem = _only(city)
    assert f"tour_mode.yaml:{line}: " in problem
    assert problem.endswith("reads home.cars, but no link from tours is called 'home'; write hh.cars or household.cars")


def test_the_short_name_of_a_table_the_choosers_do_not_reach_is_a_problem(tmp_path):
    city = copy_city(tmp_path / "city", "travel", "landuse")
    # firms choose here, and no link leads from a firm to a household, though households are called hh
    _edit(
        city / "packages" / "landuse" / "models" / "firm_relocation.yaml", "utilities:", "utilities:\n- 0.1 * hh.cars"
    )
    problem = _only(city)
    assert "reads hh.cars, but no link from firms is called 'hh'; they reach building, parcel" in problem


def test_a_misspelt_key_in_package_yaml_is_the_only_problem(city):
    package = city / "packages" / "travel" / "package.yaml"
    (city / "constants.yaml").write_text("unread: 3\n")
    was = package.read_text()
    for step, says in (
        ("{model: models/tour_mode.yaml, as: tour_mode, descripton: x}", "did you mean 'description'?"),
        ("{modle: models/tour_mode.yaml}", "each step needs exactly one of 'model'"),
    ):
        package.write_text(was.replace("steps:\n", f"steps:\n  - {step}\n", 1))
        g = describe(city)
        assert len(g.problems) == 1 and says in g.problems[0], g.problems
        assert g.notes == ["nothing else was checked, since package travel did not load"]


def test_a_cell_that_is_not_a_number_names_the_row_and_the_csv(city):
    _edit(city / "packages" / "travel" / "models" / "tour_mode.csv", "b_pass,,0.8", "b_pass,,0.8x")
    problem = _only(city)
    assert problem.split(" ")[0].endswith("tour_mode.csv:")
    assert "b_pass has '0.8x' under value; every value and alternative cell is a number or blank" in problem


@pytest.mark.parametrize("named", ["tour_mod.csv", "."], ids=["no file", "a folder"])
def test_a_coefficients_file_that_is_not_there_names_the_spec_and_its_line(city, named):
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    line = _edit(spec, "coefficients: tour_mode.csv", f"coefficients: {named}")
    problem = _only(city)
    assert f"tour_mode.yaml:{line}: " in problem
    assert (
        f"tour_mode.coefficients: {(spec.parent / named).resolve()} not found; it holds the values of p.asc, "
        in problem
    )


def test_a_misspelt_skim_is_one_problem_that_names_the_steps(city, tmp_path):
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    names = ["car_cost", "car_time", "dist"]
    omx = tmp_path / "skims.omx"
    write_omx(omx, np.array([1, 2]), [(n, np.ones((2, 2))) for n in names])
    convert_omx([omx], city / "inputs" / "store")
    _edit(city / "project.yaml", "data: data.py:build\n", "data: data.py:build\nskims: store\n")
    before = [p for p in describe(city).problems if "no store holds" in p]
    line = _edit(spec, f"od.{names[0]}", f"od.{names[0]}x")
    (problem,) = [p for p in describe(city).problems if "no store holds" in p and p not in before]
    assert f"tour_mode.yaml:{line}: reads skims that no store holds: {names[0]}x" in problem
    assert f"did you mean {names[0]!r}?" in problem and "(read by step tour_mode)" in problem


def test_verbose_lists_what_the_engine_does_and_the_files_replaced(city, capsys):
    child = city.parent / "child"
    child.mkdir()
    (child / "project.yaml").write_text("name: child\nextends: ../city\n")
    (child / "packages" / "travel").mkdir(parents=True)
    (child / "packages" / "travel" / "steps.py").write_text(
        (city / "packages" / "travel" / "steps.py").read_text() + "\n# mine\n"
    )
    assert main(["lint", str(child)]) == 0
    short = capsys.readouterr().out
    assert short.startswith("extends ../city\n") and "replaces" not in short
    assert main(["lint", str(child), "--verbose"]) == 0
    assert "packages/travel: replaces 1 file of ../city: steps.py" in capsys.readouterr().out


def test_two_runs_named_side_by_side_get_the_command_to_use(city, monkeypatch, capsys):
    assert main(["run", str(city), "--option", "households=20", "-q", "--no-compile"]) == 0
    monkeypatch.chdir(city)
    assert main(["compare", "other", "base"]) == 2
    assert "use choicegraph compare other --base base" in capsys.readouterr().err
    assert main(["explain", "base", "tour_mode", "--where", "chosen=walk"]) == 2
    assert "use option=walk" in capsys.readouterr().err


def test_an_extension_model_that_is_not_there_names_the_nearest():
    with pytest.raises(SpecError, match="did you mean 'free_parking'"):
        extension_model("activitysim.free_parkin")
