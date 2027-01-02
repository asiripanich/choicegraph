"""local.yaml: this machine's options and runs folder, over project.yaml and under --option."""

import json
from pathlib import Path

import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.world.skim_catalog import inputs_folder, skims_folder
from choicegraph.errors import SpecError

OPT = ["-q", "--no-compile"]


def test_local_options_win_over_project_yaml_and_lose_to_the_command_line(city, capsys):
    (city / "local.yaml").write_text("options:\n  households: 20\n")
    decl = ProjectDecl.load(city)
    assert decl.options["households"] == 20 and decl.option_sources["households"] == "local.yaml"
    assert main(["run", str(city), *OPT]) == 0
    assert "local.yaml sets households=20" in capsys.readouterr().out
    m = json.loads((city / "runs" / "base" / "run.json").read_text())
    assert m["options"]["households"] == 20 and m["option_sources"]["households"] == "local.yaml"
    assert main(["run", str(city), "--name", "b", "--option", "households=30", *OPT]) == 0
    m = json.loads((city / "runs" / "b" / "run.json").read_text())
    assert m["options"]["households"] == 30 and m["option_sources"]["households"] == "--option"


def test_local_runs_puts_the_runs_elsewhere(city, tmp_path):
    (city / "local.yaml").write_text(f"runs_dir: {tmp_path / 'bigdisk'}\n")
    assert main(["run", str(city), "--option", "households=20", *OPT]) == 0
    assert (tmp_path / "bigdisk" / "base" / "run.json").exists() and not (city / "runs").exists()


def test_local_yaml_takes_only_what_leaves_the_results_the_same(city):
    (city / "local.yaml").write_text("seed: 3\n")
    with pytest.raises(
        SpecError, match="local.yaml takes inputs_dir:, skims_dir:, runs_dir:, .*, sample:, options:, not seed"
    ):
        ProjectDecl.load(city)
    (city / "local.yaml").write_text("options:\n  househlds: 20\n")
    with pytest.raises(SpecError, match="did you mean 'households'"):
        ProjectDecl.load(city)


def test_the_data_folders_and_the_sample_are_keys_of_their_own(city, tmp_path, capsys):
    data = tmp_path / "data"
    (city / "local.yaml").write_text(f"inputs_dir: {data}\nskims_dir: ~/stores\nsample: 10%\n")
    decl = ProjectDecl.load(city)
    assert inputs_folder(city, decl.options) == data and skims_folder(city, decl.options) == Path.home() / "stores"
    assert decl.options["sample"] == "10%" and decl.option_sources["sample"] == "local.yaml"
    assert main(["config", str(city), "--sample", "20"]) == 0
    rows = {line.split()[0]: line for line in capsys.readouterr().out.splitlines()[1:]}
    assert "local.yaml" in rows["inputs_dir"] and "20" in rows["sample"] and "--sample" in rows["sample"]
    assert inputs_folder(city, {}) == skims_folder(city, {}) == city / "inputs"
    (city / "local.yaml").write_text("options: {sample: 5}\n")
    with pytest.raises(SpecError, match="sample: is a setting of its own; write sample: at the top"):
        ProjectDecl.load(city)


@pytest.mark.parametrize("name", ["save.state", "save.reasons", "save.margin", "kernels", "skip_failed_households"])
def test_what_only_the_command_of_a_run_says_is_refused_under_options(city, name):
    """A run takes these from its own --option alone: under options: they did nothing, and nothing said so."""
    config = city / "project.yaml"
    raw = yaml.safe_load(config.read_text())
    raw.setdefault("options", {})[name] = 1
    config.write_text(yaml.safe_dump(raw))
    with pytest.raises(SpecError, match=f"options: {name}: is a setting of the run"):
        ProjectDecl.load(city)
