"""choicegraph used from a script or a notebook: what it writes, whose code it runs, and the processes it starts."""

import gc
import json
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

import choicegraph
from choicegraph.core.packages import extensions
from choicegraph.core.packages.own_code import load_file
from choicegraph.errors import SpecError
from citydata import copy_loop


def everything(folder: Path) -> dict[str, tuple[int, int]]:
    return {str(f): (f.stat().st_mtime_ns, f.stat().st_size) for f in folder.rglob("*") if f.is_file()}


# ------------------------------------------------------------------------------------------- what it writes
def test_an_opened_project_leaves_the_saved_run_alone_until_it_is_saved(city):
    base = city / "runs" / "base"
    choicegraph.run(city, options={"households": 30})
    was = everything(base)
    project = choicegraph.open(city, options={"households": 40})
    project.simulate()
    assert everything(base) == was and [p.name for p in base.parent.iterdir()] == ["base"]
    where = project.run_dir
    assert project.save() == base
    assert json.loads((base / "run.json").read_text())["options"]["households"] == 40
    assert [p.name for p in base.parent.iterdir()] == ["base"]  # the run before it is not kept beside it
    del project
    gc.collect()
    assert not where.exists()


def test_a_save_that_fails_puts_the_run_before_it_back(city, monkeypatch):
    base = city / "runs" / "base"
    choicegraph.run(city, options={"households": 30})
    was = everything(base)
    project = choicegraph.open(city, options={"households": 40})
    project.simulate()
    monkeypatch.setattr(type(project.log), "_save", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        project.save()
    assert everything(base) == was and [p.name for p in base.parent.iterdir()] == ["base"]


def test_a_project_and_its_run_stay_where_they_are_when_the_working_folder_changes(city, tmp_path, monkeypatch):
    for name in ("here", "there"):
        (tmp_path / name).mkdir()
    choicegraph.open(city, options={"households": 20}).run_until("tour_mode", save=tmp_path / "here" / "ck")

    def from_here(function, *args, **options):
        monkeypatch.chdir(tmp_path / "here")
        project = function(*args, **options)
        monkeypatch.chdir(tmp_path / "there")
        return project

    for _ in range(2):  # the second time the first run is set aside
        project = from_here(choicegraph.open, "../city", options={"households": 30}, run_dir="run")
        project.simulate()
        assert project.save() == tmp_path / "here" / "run"
        assert from_here(choicegraph.resume, "ck", into="rest").finish().save() == tmp_path / "here" / "rest"
    loaded = from_here(choicegraph.load, "run", project="../city")
    assert loaded.log.count() == project.log.count() > 0 and loaded.save() == tmp_path / "here" / "run"
    project = from_here(choicegraph.open, "../city", options={"households": 30})
    project.simulate()
    assert project.save().resolve() == city / "runs" / "base"
    assert sorted(p.name for p in (tmp_path / "here").iterdir()) == ["ck", "rest", "run"]
    assert not list((tmp_path / "there").iterdir())


def test_a_saved_project_takes_along_what_its_steps_wrote(tmp_path):
    """The skims a loop made: in the run's own folder, and there when the project that made them is gone."""
    loop = copy_loop(tmp_path / "loop")
    project = choicegraph.open(loop, options={"households": 60})
    project.simulate()
    project.save(tmp_path / "saved")
    made = project.world.skim_catalog.digest()
    versions = json.loads((tmp_path / "saved" / "run.json").read_text())["state"]["skim_versions"]
    assert versions and all(v["folder"].startswith("state/skims/") for v in versions)
    del project
    gc.collect()
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a version that is gone is a warning
        assert choicegraph.load(tmp_path / "saved").world.skim_catalog.digest() == made


def test_a_run_read_back_is_not_run_again(city, tmp_path):
    choicegraph.run(city, options={"households": 30})
    was = everything(city / "runs" / "base")
    project = choicegraph.load(city / "runs" / "base")
    for again in (project.simulate, lambda: project.run_package("travel")):
        with pytest.raises(SpecError, match="read back.*open the project again"):
            again()
    assert everything(city / "runs" / "base") == was


def test_a_checkpoint_read_back_is_not_run_on(city, tmp_path):
    """Nothing has checked it against the project as it is now, as a resume does."""
    choicegraph.open(city, options={"households": 30}).run_until("tour_mode", save=tmp_path / "ck")
    was = everything(tmp_path)
    project = choicegraph.load(tmp_path / "ck")
    for on in (project.finish, lambda: project.run_until("accessibility")):
        with pytest.raises(SpecError, match=r"ck read back.*choicegraph.resume\(folder\).finish\(\)"):
            on()
    assert everything(tmp_path) == was
    on = choicegraph.resume(tmp_path / "ck")
    assert on.run_until("accessibility").finish()._upto is None


def test_a_run_read_back_is_saved_where_it_is(city, tmp_path):
    choicegraph.run(city, options={"households": 30})
    choicegraph.run(city, options={"households": 20}, out=tmp_path / "small")
    was = everything(city / "runs")
    assert choicegraph.load(tmp_path / "small").save() == tmp_path / "small"  # and not over the project's runs/base
    assert everything(city / "runs") == was


# ------------------------------------------------------------------------------------------- whose code it runs
def test_an_edited_step_runs_in_the_same_process_and_a_mended_one_too(city):
    steps = city / "packages" / "travel" / "steps.py"
    was = steps.read_text()
    going = choicegraph.open(city, options={"households": 30})
    going.run_until("tour_mode")
    steps.write_text(
        was.replace("def ", "def not_", 1) + "\n\ndef make_tours(persons):\n    raise KeyError('edited')\n"
    )
    with pytest.raises(Exception, match="edited"):
        choicegraph.open(city, options={"households": 30}).simulate()
    going.simulate()  # a project goes on with the code it began with
    steps.write_text("import nothing_of_that_name\n" + was)
    for _ in range(2):  # the same error the second time, not "has no function"
        with pytest.raises(ModuleNotFoundError, match="nothing_of_that_name"):
            choicegraph.open(city, options={"households": 30}).simulate()
    steps.write_text(was)
    choicegraph.open(city, options={"households": 30}).simulate()


def test_a_file_of_the_project_may_hold_a_dataclass_and_its_own_errors_are_told(tmp_path):
    file = tmp_path / "adapters.py"
    file.write_text(
        "from __future__ import annotations\nfrom dataclasses import dataclass\n\n\n@dataclass\nclass A:\n    x: int\n"
    )
    assert load_file(file, "adapters").A(1).x == 1
    file.write_text("import math\nmath.nothing\n")
    with pytest.raises(AttributeError, match="module 'math' has no attribute 'nothing'"):
        load_file(file, "adapters")


def test_an_extension_that_no_longer_works_stops_only_a_project_that_names_it(city, tmp_path, monkeypatch):
    (tmp_path / "cg_broken").mkdir()
    (tmp_path / "cg_broken" / "__init__.py").write_text("raise RuntimeError('needs a licence file')\n")
    monkeypatch.syspath_prepend(tmp_path)
    broken = extensions.importlib.metadata.EntryPoint("broken", "cg_broken", extensions.GROUP)
    monkeypatch.setattr(extensions, "_entry_points", lambda: (broken,))
    choicegraph.open(city, options={"households": 30}).simulate()
    with pytest.raises(SpecError, match="extension 'broken': cannot import 'cg_broken': RuntimeError: needs a lic"):
        extensions.find_step("broken.assign")


# ------------------------------------------------------------------------------------------- the processes it starts
def test_a_process_does_not_run_the_script_again_that_started_it(tmp_path):
    """A script with no `if __name__ == "__main__":` around it."""
    script = tmp_path / "script.py"
    script.write_text(
        "import operator\nfrom choicegraph.machine.spawn import SPAWN\n"
        "print('the script runs')\np = SPAWN.Process(target=operator.truth, args=(1,))\n"
        "p.start()\np.join()\nprint(p.exitcode, __file__, __spec__)\n"
    )
    got = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=60)
    assert got.stdout.splitlines() == ["the script runs", f"0 {script} None"], got.stderr


def test_a_command_it_starts_does_not_take_pythons_modules_from_the_project(tmp_path):
    (tmp_path / "random.py").write_text("raise RuntimeError('the file of the project')\n")
    code = "import subprocess, sys; from choicegraph.machine.spawn import python; sys.exit(subprocess.call(python('-c', 'import random')))"
    got = subprocess.run([sys.executable, "-P", "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
