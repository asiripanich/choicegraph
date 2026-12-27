"""`choicegraph run PROJECT` saves to PROJECT/runs/NAME; run.json says how the run is going."""

import errno
import io
import json
import os
import re
import shutil
import warnings
from pathlib import Path

import pytest
import yaml

import choicegraph
import stops_project
from choicegraph.cli import main
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages.extensions import starters
from choicegraph.core.saved import runs, seeds, study_runs
from choicegraph.core.saved.results import Results
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from choicegraph.machine.files import discard
from choicegraph.machine.shared_log import Log
from choicegraph.schema import schema
from citydata import CITY, dies_after

REPO = Path(__file__).resolve().parent.parent
OPT = ["--option", "households=30", "-q", "--no-compile"]


def meta(folder):
    return json.loads((folder / "run.json").read_text())


def test_a_run_is_saved_to_runs_base_and_says_what_it_is(city):
    assert main(["run", str(city), *OPT]) == 0
    folder = city / "runs" / "base"
    m = meta(folder)
    assert m["status"] == "finished" and m["name"] == "base" and m["project"] == "../.."
    assert "seed" in m and m["seconds"] >= 0 and m["started"] < m["ended"] + "~" and "pid" not in m
    assert (folder / "steps.csv").exists() and (folder / "state" / "world").exists()
    log = (folder / "run.log").read_text()
    assert "saved" in log and "  accessibility " in log  # the steps too, though -q prints none
    assert choicegraph.load(folder).log.count() > 0


def progress_lines(folder):
    return [json.loads(line) for line in (folder / "progress.jsonl").read_text().splitlines()]


def test_progress_jsonl_has_a_start_and_an_end_line_for_every_step_as_steps_csv(city):
    import polars as pl

    assert main(["run", str(city), *OPT]) == 0
    folder = city / "runs" / "base"
    lines = progress_lines(folder)
    ends = [line for line in lines if line["event"] == "end"]
    steps = pl.read_csv(folder / "steps.csv")
    assert [(e["package"], e["step"], e["name"]) for e in ends] == list(
        steps.select("package", "step", "name").iter_rows()
    )
    assert [line["event"] for line in lines if line["event"] != "beat"] == ["start", "end"] * len(ends)
    first = ends[0]
    assert first["where"] is None and first["pid"] == os.getpid() and first["seconds"] >= 0 and "memory_gb" in first


def test_a_run_interrupted_as_a_step_starts_still_says_the_step_stopped(city, monkeypatch):
    from choicegraph.core.reporting import progress

    def interrupt(*args):  # Ctrl-C lands after the start line is written and before the step does anything
        raise KeyboardInterrupt

    monkeypatch.setattr(progress, "Heartbeat", interrupt)
    assert main(["run", str(city), *OPT]) == 130
    folder = city / "runs" / "base"
    assert meta(folder)["status"] == "stopped"
    assert [line["event"] for line in progress_lines(folder)] == ["start", "stopped"]


def test_a_name_keeps_runs_side_by_side_and_a_rerun_replaces_its_own(city, capsys):
    assert main(["run", str(city), *OPT]) == 0
    assert main(["run", str(city), "--name", "second", *OPT]) == 0
    assert capsys.readouterr().out.count("replacing") == 0
    stale = city / "runs" / "base" / "left_over.txt"
    stale.write_text("x")
    assert main(["run", str(city), *OPT]) == 0
    said = capsys.readouterr().out
    assert "replacing the run in" in said and "(finished)" in said
    assert not stale.exists() and (city / "runs" / "second" / "run.json").exists()
    assert meta(city / "runs" / "second")["name"] == "second"


def test_a_run_that_stops_before_its_first_step_leaves_the_last_one_as_it_was(city, capsys):
    base = city / "runs" / "base"
    assert main(["run", str(city), *OPT]) == 0
    made = {f.relative_to(base): f.stat().st_mtime_ns for f in base.rglob("*") if f.is_file()}
    assert main(["run", str(city), *OPT, "--option", "households=abc"]) == 1
    assert f"no step ran, so {base} is left as it was" in capsys.readouterr().out
    for flag in ("--until", "--checkpoint"):  # a step that is not there: refused before anything starts
        assert main(["run", str(city), *OPT, flag, "tour_mod"]) == 2
        assert "no step called 'tour_mod'; did you mean 'tour_mode'?" in capsys.readouterr().err
    assert {f.relative_to(base): f.stat().st_mtime_ns for f in base.rglob("*") if f.is_file()} == made
    assert [p.name for p in base.parent.iterdir()] == ["base"]


def test_a_run_that_fails_later_keeps_the_last_finished_one_until_one_finishes(city, capsys):
    base, before = city / "runs" / "base", city / "runs" / "base.before"
    assert main(["run", str(city), *OPT]) == 0
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    good = spec.read_text()
    spec.write_text(good.replace("\n\navailability:", "\n  - 0 * od.dist / (0 * od.dist)\n\navailability:"))
    for _ in range(2):  # the second time, the run that failed goes and the finished one stays
        assert main(["run", str(city), *OPT]) == 1
        assert f"kept in {before} until a run of base finishes" in capsys.readouterr().out
        assert meta(base)["status"] == "failed" and meta(before)["status"] == "finished"
    assert choicegraph.load(before).log.count() > 0
    spec.write_text(good)
    assert main(["run", str(city), *OPT]) == 0
    assert meta(base)["status"] == "finished" and not before.exists()


def test_only_a_saved_run_is_cleared_and_not_one_still_running(city, capsys):
    out = city / "mine"
    out.mkdir()
    (out / "notes.txt").write_text("keep")
    assert main(["run", str(city), "--out", str(out), *OPT]) == 2
    assert "not a saved run" in capsys.readouterr().err and (out / "notes.txt").exists()
    busy = city / "runs" / "base"
    busy.mkdir(parents=True)
    (busy / "run.json").write_text(json.dumps({"status": "running", "pid": os.getppid()}))
    assert main(["run", str(city), *OPT]) == 2
    assert "still going" in capsys.readouterr().err and (busy / "run.json").exists()
    (busy / "run.json").write_text(json.dumps({"status": "running", "pid": 2**22 + 12}))  # a run that died
    assert main(["run", str(city), *OPT]) == 0
    assert meta(busy)["status"] == "finished"


@pytest.mark.parametrize("last", ["steps.csv", "run.json"])
def test_a_run_that_was_half_deleted_does_not_stop_the_next(city, monkeypatch, last):
    """The process is killed while it deletes the run it replaced, after `last`."""
    base, before = city / "runs" / "base", city / "runs" / "base.before"
    assert main(["run", str(city), *OPT]) == 0
    with monkeypatch.context() as killed:
        killed.setattr(os, "unlink", dies_after(last))
        assert main(["run", str(city), *OPT]) == 130
    assert meta(base)["status"] == "finished"
    assert not any(before.iterdir()) or meta(before)["status"] == "deleted"  # not finished: half of its files are gone
    assert main(["run", str(city), *OPT]) == 0
    assert meta(base)["status"] == "finished" and not before.exists()


def test_a_copy_of_a_run_made_with_links_stays_when_the_run_is_replaced(city, tmp_path):
    base, kept = city / "runs" / "base", tmp_path / "kept"
    assert main(["run", str(city), *OPT]) == 0
    was = meta(base)
    shutil.copytree(base, kept, copy_function=os.link)
    assert main(["run", str(city), *OPT]) == 0
    assert meta(kept) == was and meta(base)["key"] != was["key"]


TAKEN = """

def takes(step):
    \"""Another machine starts a run of the same name in the folder.\"""
    import json
    folder = step.project.run_dir
    try:
        folder.rename(folder.with_name("moved"))
        folder.mkdir()
    except PermissionError:  # Windows moves no folder with an open file, here the run's log: the other writes over it
        pass
    (folder / "run.json").write_text(json.dumps({"status": "running", "key": "another's", "pid": 1, "host": "another"}))
"""


@pytest.mark.parametrize("how", [[], pytest.param(["--blocks", "2"], marks=pytest.mark.slow)])
def test_a_run_stops_once_another_took_its_folder(city, capsys, how):
    travel, base = city / "packages" / "travel", city / "runs" / "base"
    (travel / "steps.py").write_text((travel / "steps.py").read_text() + TAKEN)
    package = (travel / "package.yaml").read_text()
    takes = "  - {python: steps.takes, reads: [], writes: []}\n"
    package = package.partition("  - python: steps.accessibility")[0].replace("  - model:", takes + "  - model:")
    package = package.replace("publishes:\n  logsum: {key: zones, by: [purpose]}\n", "")
    (travel / "package.yaml").write_text(package)
    assert main(["run", str(city), *OPT, *how]) == 1
    said = capsys.readouterr()
    assert (
        "no longer holds this run" in said.err and f"{base} holds another run now, which is left as it is" in said.out
    )
    assert meta(base)["status"] == "running" and meta(base)["key"] == "another's"
    if (city / "runs" / "moved").exists():
        assert {p.name for p in base.iterdir()} <= {"run.json", "progress.jsonl"}
    assert main(["run", str(city), *OPT]) == 2  # it may still go, over there
    assert "still going (process 1 on another machine, another)" in capsys.readouterr().err


def test_a_seed_that_still_goes_keeps_the_folder_of_the_seeds(tmp_path):
    """The command that ran the seeds was killed, and one of its runs goes on."""
    folder = tmp_path / "base"
    seeds.Record(folder, tmp_path, "base", None, [0, 1]).end("stopped")
    going = {"status": "running", "pid": os.getppid(), "host": runs.process()["host"], "written": runs.now()}
    (folder / "seed_1").mkdir()
    runs.put(folder / "seed_1" / "run.json", going)
    with pytest.raises(SpecError, match="still going"):
        runs.prepare(folder)
    runs.put(folder / "seed_1" / "run.json", {**going, "status": "finished"})
    assert runs.prepare(folder) is not None


@pytest.mark.parametrize("there", [True, False])
def test_a_linked_run_folder_stays_a_link(city, tmp_path, there):
    """runs/base on a bigger disk: the run it held is set aside there."""
    big, base = tmp_path / "big" / "base", city / "runs" / "base"
    base.parent.mkdir()
    if there:
        big.mkdir(parents=True)
    base.symlink_to(big, target_is_directory=True)
    for _ in range(2):
        assert main(["run", str(city), *OPT]) == 0
        assert base.is_symlink() and meta(big)["status"] == "finished"
        assert [p.name for p in big.parent.iterdir()] == ["base"] and len(list(base.parent.iterdir())) == 1
    assert main(["run", str(city), *OPT, "--option", "households=abc"]) == 1  # the last one is put back
    assert base.is_symlink() and meta(big)["status"] == "finished"


def test_a_run_on_a_mounted_disk_is_not_set_aside(tmp_path, monkeypatch):
    run = tmp_path / "base"
    runs.Record.start(run, tmp_path, "base", 0).end("finished")
    monkeypatch.setattr(os.path, "ismount", lambda path: Path(path) == run)
    with pytest.raises(SpecError, match="is where a disk is mounted.*--out"):
        runs.prepare(run)
    assert meta(run)["status"] == "finished"


def test_a_run_is_not_named_as_one_that_is_set_aside(city, capsys):
    assert main(["run", str(city), *OPT, "--name", "base.before"]) == 2
    assert "a run's name does not end in .before" in capsys.readouterr().err
    assert not (city / "runs" / "base.before").exists()


def test_a_scenario_from_python_is_saved_as_the_command_saves_it(city):
    (city / "scenarios").mkdir()
    (city / "scenarios" / "same.yaml").write_text("constants: {}\n")
    assert main(["run", str(city), *OPT]) == 0
    was = meta(city / "runs" / "base")
    cg = choicegraph.open(city, scenario="same", options={"households": 30})
    cg.simulate()
    assert cg.save() == city / "runs" / "same"
    assert meta(city / "runs" / "same")["name"] == "same" and meta(city / "runs" / "base") == was


def test_deleting_a_linked_run_leaves_what_the_link_leads_to(tmp_path):
    run, link = tmp_path / "run", tmp_path / "link"
    runs.Record.start(run, tmp_path, "run", 0)
    link.symlink_to(run)
    runs.clear(link)
    assert not link.is_symlink() and meta(run)["status"] == "running"


def test_a_full_disk_does_not_stop_the_finished_run_from_coming_back(tmp_path, monkeypatch):
    run = tmp_path / "run"
    runs.Record.start(run, tmp_path, "run", 0).end("finished")
    was, replaced = meta(run), runs.prepare(run)
    runs.Record.start(run, tmp_path, "run", 1)
    with monkeypatch.context() as full:
        full.setattr(Path, "write_text", lambda *a, **k: (_ for _ in ()).throw(OSError("No space left on device")))
        replaced.put_back()
    assert meta(run) == was
    replaced.put_back()  # and what someone put back by hand is not deleted
    assert meta(run) == was


def test_runs_are_listed_while_files_of_one_go_away(tmp_path, monkeypatch):
    run = tmp_path / "runs" / "base"
    runs.Record.start(run, tmp_path, "run", 0).end("finished")
    for name in ("a.new", "b"):
        (run / name).write_bytes(b"12345")
    (run / "link").symlink_to(run / "b")
    whole = runs.list_runs(tmp_path)[0]["bytes"]
    look = os.lstat

    def gone(path, *a, **k):
        if str(path).endswith("a.new"):
            os.unlink(path)  # after its name was read
        return look(path, *a, **k)

    monkeypatch.setattr(os, "lstat", gone)
    assert runs.list_runs(tmp_path)[0]["bytes"] == whole - 5


def test_a_bad_name_is_refused(city, capsys):
    assert main(["run", str(city), "--name", ".hidden", *OPT]) == 2
    assert "--name" in capsys.readouterr().err
    assert not (city / "runs").exists()


def test_no_save_leaves_nothing_in_the_project(loop):
    def names():
        return sorted(p.name for p in loop.iterdir() if p.name != "__pycache__")

    before = names()
    assert main(["run", str(loop), "--no-save", *OPT]) == 0
    assert names() == before


def test_no_save_cannot_go_with_what_saves(city, capsys):
    for flag in (["--out", "x"], ["--name", "x"], ["--until", "tour_mode"]):
        assert main(["run", str(city), "--no-save", *flag, *OPT]) == 2
        assert "--no-save keeps nothing" in capsys.readouterr().err


def test_a_run_that_stops_says_so_and_is_never_left_as_running(city, capsys):
    assert main(["run", str(city), *OPT, "--option", "households=abc"]) == 1
    m = meta(city / "runs" / "base")
    assert m["status"] == "failed" and "TypeError" in m["message"] and "pid" not in m
    assert "TypeError" in (city / "runs" / "base" / "run.log").read_text()


def test_from_needs_a_name_and_cannot_replace_what_it_reads(city, capsys):
    assert main(["run", str(city), "--checkpoint", "all", *OPT]) == 0
    base = city / "runs" / "base"
    assert main(["run", "--from", str(base), "-q"]) == 2
    assert "--from starts a new run" in capsys.readouterr().err
    assert main(["run", "--from", str(base), "--name", "base", "-q"]) == 2
    assert "would write the new run over" in capsys.readouterr().err
    assert (base / "state" / "checkpoints").exists()
    assert main(["run", "--from", str(base), "--resume-after", "tour_mode", "--name", "again", "-q"]) == 0
    assert meta(city / "runs" / "again")["name"] == "again"


def test_a_run_opens_from_anywhere_and_finds_the_skims_it_wrote(loop, tmp_path, monkeypatch):
    assert main(["run", str(loop), *OPT]) == 0
    folder = loop / "runs" / "base"
    records = meta(folder)["state"]["skim_versions"]
    assert records and all(not os.path.isabs(r["folder"]) for r in records)
    other = tmp_path / "elsewhere"
    other.mkdir()
    monkeypatch.chdir(other)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # "the skims this run wrote are not all there"
        project = choicegraph.load(folder)
    assert len(project.world.skim_catalog.version_records()) == len(records)


def test_project_ref_is_relative_inside_the_project_and_absolute_outside(tmp_path):
    root = tmp_path / "p"
    (root / "runs" / "a").mkdir(parents=True)
    assert runs.project_ref(root, root / "runs" / "a") == "../.."
    assert runs.project_ref(root, tmp_path / "elsewhere") == str(root.resolve())
    assert runs.project_of(root / "runs" / "a", {"project": "../.."}) == root.resolve()


@pytest.mark.slow
def test_a_run_on_workers_is_named_and_records_its_skims_relative_to_its_folder(loop, tmp_path, monkeypatch):
    assert main(["run", str(loop), "--workers", "2", "--name", "w", *OPT]) == 0
    folder = loop / "runs" / "w"
    m = meta(folder)
    assert m["status"] == "finished" and m["name"] == "w" and m["project"] == "../.."
    records = m["state"]["skim_versions"]
    assert records and all(r["folder"].startswith("state/skims/") for r in records)
    where = {line["where"] for line in progress_lines(folder) if line["event"] == "end"}
    assert {"before the loop", "pass 1, block 1", "pass 1, block 2", "pass 1, once"} <= where  # as run.log has them
    assert not (folder / "workers").exists()
    monkeypatch.chdir(tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        choicegraph.load(folder)


def tree(folder, depth=1):
    return sorted(str(p.relative_to(folder)) for p in folder.glob("/".join(["*"] * depth)))


def test_a_run_keeps_what_you_open_in_outputs_and_what_choicegraph_reads_in_state(loop):
    assert main(["run", str(loop), "--checkpoint", "make_tours", *OPT]) == 0
    folder = loop / "runs" / "base"
    assert tree(folder) == [
        "config",
        "graph.html",
        "outputs",
        "progress.jsonl",
        "run.json",
        "run.log",
        "state",
        "steps.csv",
    ]
    outputs, state = (sorted(p.name for p in (folder / d).iterdir()) for d in ("outputs", "state"))
    assert "loop.parquet" in outputs and "demand.parquet" not in outputs  # the loop's final matrices are state
    assert (folder / "outputs" / "travel" / "summaries").is_dir()
    assert {"world", "log", "skims", "checkpoints"} <= set(state)
    assert (folder / "state" / "log" / "demand.parquet").exists()
    assert not (folder / "state" / "log" / "loop.parquet").exists()
    empty = [p for p in folder.rglob("*") if p.is_dir() and not any(p.iterdir())]
    assert not empty, f"a run leaves no empty folder: {empty}"
    # a checkpoint is a small saved run with its own inner layout
    checkpoint = next((folder / "state" / "checkpoints").iterdir())
    assert {"world", "log", "run.json"} <= {p.name for p in checkpoint.iterdir()}


def test_every_result_stays_when_state_is_deleted(loop):

    assert main(["run", str(loop), *OPT]) == 0
    folder = loop / "runs" / "base"
    before = tree(folder / "outputs", 2)
    discard(folder / "state")
    assert tree(folder / "outputs", 2) == before and before


@pytest.mark.slow
def test_a_run_on_workers_has_the_folders_of_a_run_on_one_process(loop):
    assert main(["run", str(loop), "--name", "one", *OPT]) == 0
    assert main(["run", str(loop), "--workers", "2", "--name", "two", *OPT]) == 0
    one, two = loop / "runs" / "one", loop / "runs" / "two"
    assert tree(two) == tree(one)
    assert {p.name for p in (two / "state").iterdir()} == {p.name for p in (one / "state").iterdir()}
    assert (two / "outputs" / "loop.parquet").exists() and (two / "state" / "log" / "models.json").exists()


def test_a_run_keeps_a_copy_of_what_it_was_made_from(city):
    (city / "local.yaml").write_text("options: {}\n")
    assert main(["run", str(city), *OPT]) == 0
    config = city / "runs" / "base" / "config"
    assert (config / "project.yaml").read_text() == (city / "project.yaml").read_text()
    assert (config / "packages" / "travel" / "package.yaml").exists()
    assert not (config / "local.yaml").exists() and not list(config.rglob("__pycache__"))
    data = (city / "project.yaml").read_text().count("data:")
    assert (config / "data.py").exists() == bool(data)


def test_a_run_reads_its_own_specs_after_the_project_is_edited(city):
    assert main(["run", str(city), *OPT]) == 0
    folder = city / "runs" / "base"
    before = choicegraph.load(folder).model("tour_mode").probabilities().sort("key", "alternative")
    coefficients = city / "packages" / "travel" / "models" / "tour_mode.csv"
    coefficients.write_text(coefficients.read_text().replace("b_cost,,-0.35", "b_cost,,-0.95"))
    again = choicegraph.load(folder)
    assert again.decl.config == folder / "config"
    assert again.model("tour_mode").probabilities().sort("key", "alternative").equals(before)


def test_a_run_folder_moved_away_opens_with_its_config_and_the_inputs_named(city, tmp_path):
    import shutil

    assert main(["run", str(city), *OPT]) == 0
    away = tmp_path / "elsewhere" / "base"
    shutil.copytree(city / "runs" / "base", away)
    project = choicegraph.load(away, project=city)  # the inputs come from the project named
    assert project.log.count() > 0 and project.decl.root == city
    assert project.model("tour_mode").probabilities().height > 0
    assert choicegraph.load(away).log.count() > 0  # with no project at all, what is in the folder still opens


def test_the_config_copy_holds_every_adapter_file_the_project_names(tmp_path):
    from choicegraph.core.settings.project_decl import ProjectDecl
    from choicegraph.core.world.inputs import InputDecl

    root = tmp_path / "p"
    (root / "packages" / "a").mkdir(parents=True)
    (root / "packages" / "a" / "package.yaml").write_text("x: 1\n")
    (root / "project.yaml").write_text("name: p\n")
    (root / "inputs.py").write_text("def build(): ...\n")
    (root / "adapters.py").write_text("def fix(): ...\n")
    decl = ProjectDecl(
        "p",
        root,
        ["a", "installed_only"],
        0,
        "inputs.py:build",
        inputs={"persons": InputDecl("persons", python="adapters.py:fix"), "zones": InputDecl("zones")},
    )
    dest = runs.write_config(decl, tmp_path / "run")
    assert sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()) == [
        "adapters.py",
        "inputs.py",
        "packages/a/package.yaml",
        "project.yaml",
    ]


def test_list_shows_the_projects_runs_and_names_stand_for_their_folders(city, loop, capsys, monkeypatch):
    assert main(["list", str(city)]) == 0
    assert "no runs yet" in capsys.readouterr().out
    assert main(["run", str(city), *OPT]) == 0
    assert main(["run", str(city), "--name", "second", *OPT]) == 0
    (city / "runs" / "half").mkdir()
    (city / "runs" / "half" / "run.json").write_text('{"status": "running", "pid": 999999999}')
    capsys.readouterr()
    monkeypatch.chdir(city / "packages")  # the project is found from any folder inside it
    assert main(["list"]) == 0
    rows = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert rows[0][:2] == ["name", "status"]
    assert {r[0]: r[1] for r in rows[1:]} == {"base": "finished", "half": "stopped", "second": "finished"}
    # a name stands for runs/NAME; a path that exists wins; lint and status need no project argument
    assert main(["status", "second"]) in (0, 1)
    capsys.readouterr()
    assert main(["lint"]) == 0
    assert main(["explain", "nope", "m"]) == 2
    err = capsys.readouterr().err
    assert "no run named nope" in err and "base" in err and "second" in err
    monkeypatch.chdir(city.parent)
    assert main(["explain", "base", "m"]) == 2
    assert "no project.yaml" in capsys.readouterr().err
    assert runs.resolve_run("base", city) == city / "runs" / "base"


def test_new_makes_a_project_that_extends_a_starter_or_copies_it(tmp_path, capsys):
    mine = tmp_path / "mine"
    assert main(["new", str(mine), "--from", "mtc", "--copy"]) == 0
    assert "a copy of mtc" in capsys.readouterr().out
    copied = (mine / "project.yaml").read_text()
    assert "\nextends:" not in copied and "a starter" not in copied
    assert "\n# sample: 10% " in copied and "\n# steps:" not in copied  # its package.yaml lists the steps
    assert (mine / "packages" / "activitysim" / "package.yaml").exists()
    assert (mine / "packages" / "activitysim" / "models" / "auto_ownership.yaml").exists()
    assert (mine / "inputs" / "README.md").exists() and (mine / "runs").is_dir()
    assert "inputs/" in (mine / ".gitignore").read_text().splitlines()
    assert main(["new", str(mine)]) == 2 and "not empty" in capsys.readouterr().err
    thin = tmp_path / "thin"
    assert main(["new", str(thin), "--from", "mtc"]) == 0
    assert yaml.safe_load((thin / "project.yaml").read_text()) == {"extends": "activitysim/mtc"}
    assert not (thin / "packages").exists()
    capsys.readouterr()
    assert main(["config", str(thin)]) == 0  # reads the starter through extends:
    assert "extends activitysim/mtc" in capsys.readouterr().out
    assert main(["new", str(tmp_path / "x"), "--from", "nope"]) == 2
    assert "starters:" in capsys.readouterr().err and not (tmp_path / "x").exists()
    # a project folder is a starter too, extended by path
    kid = tmp_path / "kid"
    assert main(["new", str(kid), "--from", str(mine)]) == 0
    assert "extends: ../mine" in (kid / "project.yaml").read_text()


def _without_hashes(text: str) -> str:
    """A new project.yaml with every setting that it lists as a comment put to use."""
    head, _, often = text.partition("concepts/packages.html\n")
    return head + "\n" + re.sub(r"(?m)^# ", "", often)


@pytest.mark.parametrize("starter", ["mtc", "sandag"])
def test_the_settings_that_a_new_project_lists_as_comments_work(tmp_path, starter):
    root = tmp_path / "mine"
    assert main(["new", str(root), "--from", starter]) == 0
    file = root / "project.yaml"
    file.write_text(_without_hashes(file.read_text()))
    listed = yaml.safe_load(file.read_text())
    assert list(listed) == ["extends", "sample", "seed", "save", "inputs", "skims", "steps", "coefficients"]
    data = {"inputs_dir": str(CITY.parent / "mtc")} if starter == "mtc" else {}  # lint reads the columns that are there
    assert describe(root, options=data).problems == []
    # the files and columns it shows are the starter's own
    theirs = yaml.safe_load((starters()[f"activitysim/{starter}"] / "project.yaml").read_text())
    assert listed["skims"] == theirs["skims"] and set(listed["inputs"]) == set(theirs["inputs"])
    for table, entry in listed["inputs"].items():
        assert entry["file"] == theirs["inputs"][table]["file"]
        assert entry.get("rename", {}).items() <= theirs["inputs"][table]["rename"].items()


def test_the_page_that_a_new_project_names_has_every_setting():
    page = (REPO / "docs" / "concepts" / "packages.md").read_text(encoding="utf-8")
    assert [key for key in schema("project")["properties"] if f"`{key}:" not in page] == []


def test_a_copy_lists_the_settings_that_it_does_not_have(tmp_path):
    assert main(["new", str(tmp_path / "mine"), "--from", str(CITY), "--copy"]) == 0
    text = (tmp_path / "mine" / "project.yaml").read_text()  # the city's has seed: and save:
    assert "\nseed: 42\n" in text and "\n# sample: 10% " in text and "\n# seed:" not in text and "\n# save:" not in text
    file = tmp_path / "mine" / "project.yaml"
    file.write_text(_without_hashes(text))
    assert ProjectDecl.load(tmp_path / "mine").options["sample"] == "10%"


def test_the_size_of_a_run_is_read_while_the_run_takes_files_away(tmp_path, monkeypatch):
    """A run in blocks removes its passes/ while `choicegraph list` or the app counts what the run holds."""
    folder = tmp_path / "runs" / "base"
    (folder / "passes").mkdir(parents=True)
    (folder / "run.json").write_text("{}")
    (folder / "passes" / "a").write_text("abc")
    lstat = os.lstat

    def gone(path, **kw):
        if str(path).endswith("a"):
            raise FileNotFoundError(path)
        return lstat(path, **kw)

    assert runs.list_runs(tmp_path)[0]["bytes"] == 5
    monkeypatch.setattr(os, "lstat", gone)
    assert runs.list_runs(tmp_path)[0]["bytes"] == 2


def test_a_run_goes_while_the_process_that_wrote_it_last_is_there(tmp_path):
    """A study that is carried on, or a run that is saved again, began before the process that now writes it."""
    folder, long_ago = tmp_path / "runs" / "base", "2026-01-01T00:00:00+00:00"
    runs.Record.start(folder, tmp_path, "base", 1)
    runs.write(folder, {**runs.read(folder), "started": long_ago})
    meta = runs.read(folder)
    assert meta["started"] == long_ago and runs.going(meta) and runs.status(meta) == "running"
    # the number of its process is another's by now, one that began later
    assert not runs.going({**meta, "written": long_ago}) and runs.status({**meta, "written": long_ago}) == "stopped"
    runs.write(folder, {**meta, "status": "finished"})
    assert not {"pid", "host", "written"} & runs.read(folder).keys()
    record = study_runs.Record(tmp_path / "runs" / "limits", tmp_path, {}, {"started": long_ago, "runs": {}})
    assert record.meta["started"] == long_ago and runs.going(record.meta)


def no_room(*args, **kwargs):
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def test_a_run_that_cannot_write_its_first_files_puts_the_last_one_back(city, monkeypatch, capsys):
    base = city / "runs" / "base"
    assert main(["run", str(city), *OPT]) == 0
    before = meta(base)
    with monkeypatch.context() as full:
        full.setattr(runs, "write_config", no_room)
        assert main(["run", str(city), *OPT]) == 2
        said = capsys.readouterr().err
        assert "cannot be written to" in said and "nothing was run" in said and "Traceback" not in said
    assert meta(base) == before and not (city / "runs" / "base.before").exists()
    with monkeypatch.context() as full:
        full.setattr(runs, "write_config", no_room)
        assert main(["run", str(city), "--name", "new", *OPT]) == 2
    assert not (city / "runs" / "new").exists()


def test_a_run_json_is_written_over_itself_on_a_full_disk(tmp_path, monkeypatch):
    marker = tmp_path / "run.json"
    runs.put(marker, {"status": "running"})
    write = Path.write_bytes
    monkeypatch.setattr(Path, "write_bytes", lambda p, b: no_room() if p.suffix == ".new" else write(p, b))
    runs.put(marker, {"status": "failed", "message": "x" * 200})
    assert json.loads(marker.read_text())["status"] == "failed" and list(tmp_path.iterdir()) == [marker]
    with pytest.raises(OSError):  # it needs another block of the disk
        runs.put(marker, {"status": "failed", "message": "x" * 5000})
    assert json.loads(marker.read_text())["message"] == "x" * 200


class SmallDisk(io.BytesIO):
    """A file on a disk that has room for ten bytes."""

    def write(self, text):
        return super().write(text) if self.tell() + len(text) <= 10 else no_room()


def test_a_log_on_a_full_disk_does_not_stop_the_run():
    disk = SmallDisk()
    log = Log(disk, encoding="utf-8", newline="\n", line_buffering=True)
    for line in ("first\n", "the second\n", "3\n"):  # it takes no more after the second, so that the log has no hole
        assert log.write(line) == len(line)
    assert disk.getvalue() == b"first\n" and log.lost is not None and log.lost.errno == errno.ENOSPC
    log.close()


def test_a_folder_that_cannot_be_set_aside_is_said(city, monkeypatch, capsys):
    """A network drive answers so while another program has a file open."""
    assert main(["run", str(city), *OPT]) == 0

    def busy(self, target):
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY), str(self))

    monkeypatch.setattr(Path, "rename", busy)
    assert main(["run", str(city), *OPT]) == 2
    said = capsys.readouterr().err
    assert "cannot be set aside for the new run" in said and "close it, or give the new run another --name" in said


def test_a_run_that_died_is_not_called_running(city):
    folder = city / "runs" / "base"
    assert main(["run", str(city), *OPT]) == 0
    (folder / "run.json").write_text(json.dumps({**meta(folder), "status": "running", "pid": 2**22 + 12}))
    with pytest.raises(SpecError, match="the run is stopped; compare reads finished runs"):
        Results.of(folder, "compare")


def test_a_fractional_run_names_the_steps_that_need_one_choice_before_it_starts(tmp_path, capsys):
    root = stops_project.make(tmp_path)
    assert main(["run", str(root), "--mode", "fractional", *OPT[2:]]) == 2
    said = capsys.readouterr().err
    assert "--mode fractional does not fit these steps, so nothing was run:" in said
    assert "td runs in micro mode only: each stop starts where the one before ended" in said
    assert not (root / "runs").exists()
    with pytest.raises(SpecError, match="td runs in micro mode only: each stop"):
        choicegraph.open(root).simulate(mode="fractional")
