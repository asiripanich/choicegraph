"""An option the project does not take is an error that names the closest one, wherever it is given."""

import shutil

import pytest

import choicegraph
from choicegraph import cli
from choicegraph.core.launch import option_pairs
from choicegraph.core.settings import options
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from mtcdata import copy_starter


def test_open_refuses_a_misspelt_option_and_names_the_closest(city):
    with pytest.raises(
        SpecError, match="option 'household': the project has no such option; did you mean 'households'"
    ):
        choicegraph.open(city, options={"household": 50})
    with pytest.raises(SpecError, match="option 'scenari'.*scenario is set with --scenario, or open"):
        choicegraph.open(city, options={"scenari": "x"})
    with pytest.raises(SpecError, match="option 'memory'.*memory is set with --memory"):
        choicegraph.open(city, options={"memory": 1})
    with pytest.raises(SpecError, match="option 'zzz'.*it has firms, households, seed, segment_size"):
        choicegraph.open(city, options={"zzz": 1})


def test_open_takes_a_flow_and_the_graph_is_of_that_flow(city):
    path = city / "project.yaml"
    path.write_text(path.read_text().replace("run: [travel]", "run: {main: [travel], other: [travel]}"))
    project = choicegraph.open(city, flow="other", options={"households": 50})
    assert project.decl.flow == project.graph.flow == "other"
    with pytest.raises(SpecError, match="no flow 'othr'"):
        choicegraph.open(city, flow="othr", options={"households": 50})


def test_run_refuses_a_misspelt_option_and_leaves_the_base_run_alone(city, capsys):
    base = city / "runs" / "base"
    base.mkdir(parents=True)
    (base / "run.json").write_text("{}")
    for more in ([], ["--blocks", "2"]):
        assert cli.main(["run", str(city), "--no-compile", "--option", "household=50", *more]) == 2
        assert (
            "option 'household': the project has no such option; did you mean 'households'?" in capsys.readouterr().err
        )
        assert (base / "run.json").read_text() == "{}"


def test_lint_and_config_refuse_a_misspelt_option(city, capsys):
    assert cli.main(["lint", str(city), "--option", "household=50"]) == 1
    assert "did you mean 'households'?" in capsys.readouterr().out
    assert cli.main(["config", str(city), "--option", "household=50"]) == 2
    assert "did you mean 'households'?" in capsys.readouterr().err


def test_a_scenario_refuses_a_misspelt_option_and_names_its_file(city):
    folder = city / "scenarios"
    folder.mkdir()
    (folder / "few.yaml").write_text("options: {firm: 10}\n")
    with pytest.raises(SpecError, match="few.yaml: options: 'firm': .*did you mean 'firms'?"):
        ProjectDecl.load(city, scenario="few")
    (folder / "few.yaml").write_text("options: {firms: 10}\n")
    assert ProjectDecl.load(city, scenario="few").options["firms"] == 10


def test_a_starter_takes_its_options_the_names_in_braces_and_every_projects_options(tmp_path):
    mtc = copy_starter(tmp_path / "mtc")
    path = mtc / "project.yaml"
    path.write_text(path.read_text().replace("file: land_use", "file: '{plan}'"))
    decl = ProjectDecl.load(mtc)
    assert {"sample", "inputs_dir", "skims_dir", "plan", *options.RUN_OPTIONS} <= options.taken(decl)
    assert not options.problems(["save.reasons", "kernels", "plan"], decl)
    assert options.problems(["sampel"], decl)[0].endswith("did you mean 'sample'?")


@pytest.mark.parametrize(
    "arguments, reads",
    [
        ("world, **_", set()),
        ("world, packages, households=None, *, flip=False, **_", {"households", "flip"}),
        ("world, **rest", None),
    ],
)
def test_what_a_data_function_reads(tmp_path, arguments, reads):
    body = "    print(rest)\n" if "rest" in arguments else "    pass\n"
    (tmp_path / "data.py").write_text(f"def build({arguments}):\n{body}")
    assert options._arguments(tmp_path / "data.py", "build") == reads
    shutil.rmtree(tmp_path)


@pytest.mark.parametrize("typed", ["007", "2020_10", "2020_100", "00", "-08", "0_5", "007.5"])
def test_a_name_that_looks_like_a_number_stays_as_it_is_typed(typed):
    """It may be part of a file's name: inputs: {households: {file: 'households_{draw}'}} with --option draw=007."""
    assert option_pairs([f"draw={typed}"], "--option") == {"draw": typed}


def test_a_number_on_the_command_line_is_a_number():
    typed = {"30": 30, "0": 0, "-5": -5, "+5": 5, "0.10": 0.1, "50_000": 50000, "1_250_000": 1250000, "1e-3": 0.001}
    for text, number in typed.items():
        value = option_pairs([f"x={text}"], "--option")["x"]
        assert value == number and type(value) is type(number), text
