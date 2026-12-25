"""The scripts of benchmarks/ work on what choicegraph is today: a run folder's layout and the kernels of a project."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from choicegraph.cli import main
from citydata import CITY, copy_city

BENCHMARKS = Path(__file__).resolve().parents[1] / "benchmarks"


def _compare_runs() -> ModuleType:
    spec = importlib.util.spec_from_file_location("bench_compare_runs", BENCHMARKS / "kernels" / "compare_runs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def saved(tmp_path_factory) -> Path:
    """The runs folder of a city run twice with one seed (base, again) and once with another (other)."""
    city = copy_city(tmp_path_factory.mktemp("compare") / "city")
    opt = ["--option", "households=100", "-q", "--no-compile"]
    for name, *seed in (["base"], ["again"], ["other", "--seed", "7"]):
        assert main(["run", str(city), "--name", name, *seed, *opt]) == 0
    return city / "runs"


def test_compare_runs_counts_the_choices_that_differ(saved, tmp_path, capsys):
    compare = _compare_runs().main
    assert compare([str(saved / "base"), str(saved / "again"), "--json", str(tmp_path / "out.json")]) == 0
    out = json.loads((tmp_path / "out.json").read_text())
    assert out["choices"] > 0 and out["differ"] == 0
    assert f"{out['choices']:,} after, 0 differ" in capsys.readouterr().out
    assert compare([str(saved / "base"), str(saved / "other")]) == 1
    assert not capsys.readouterr().out.splitlines()[0].endswith(" 0 differ")


def test_a_step_in_a_loop_counts_every_pass(tmp_path):
    head = "name,seconds,rows,memory_gb,peak_gb\n"
    for run, slower in (("one", 0), ("two", 2)):
        (tmp_path / run).mkdir()
        passes = f"tours,1,5,0.1,0.1\nmode,{2 + slower},7,0.2,0.3\nmode,{3 + slower},7,0.4,0.3\n"
        (tmp_path / run / "steps.csv").write_text(head + passes)
    table = _compare_runs().steps([str(tmp_path / "one"), str(tmp_path / "two")])
    assert table.rows() == [("tours", 1.0, 5, 0.1, 0.1), ("mode", 7.0, 7, 0.4, 0.3)]  # the median of 5 and 9 seconds


def test_compare_runs_refuses_a_folder_without_a_choice_log(tmp_path):
    with pytest.raises(SystemExit, match="no choice log"):
        _compare_runs().choices(str(tmp_path))


def test_the_digest_is_the_same_for_the_same_choices(saved):
    command = [sys.executable, str(BENCHMARKS / "memory" / "digest.py")]
    done = subprocess.run(
        [*command, *(str(saved / n) for n in ("base", "again", "other"))], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    base, again, other = (json.loads(line.split(" ", 1)[1]) for line in done.stdout.splitlines())
    assert base == again != other
    assert base["households"][0] == 100 and list(base) == ["households", "persons", "tours"]


@pytest.mark.slow  # compiles a kernel into an empty cache
def test_compile_profile_shows_the_passes_of_a_models_kernel():
    command = [sys.executable, str(BENCHMARKS / "kernels" / "compile_profile.py"), str(CITY)]
    done = subprocess.run([*command, "residential_location"], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("residential_location: utilities over a table, 0 skims\ncompiles in ")
    assert str(Path("numba/core/lowering.py")) in done.stdout and "(_runPass)" in done.stdout
    refused = subprocess.run([*command, "tour_mode"], capture_output=True, text=True)
    assert refused.returncode == 1 and "tour_mode has no kernel" in refused.stderr
