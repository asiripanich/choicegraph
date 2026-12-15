"""Checkpoints written as a run goes: choicegraph run --checkpoint, and resuming from any of them."""

import json
import shutil
from pathlib import Path

import pytest

import choicegraph
from choicegraph.cli import main
from choicegraph.core.checkpoints import Checkpoint, find, parse
from choicegraph.spec import SpecError

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture()
def urban(tmp_path):
    proj = tmp_path / "urban"
    shutil.copytree(
        EXAMPLES / "urban", proj, ignore=shutil.ignore_patterns("demography", "landuse", "__pycache__", "runs")
    )
    y = (proj / "project.yaml").read_text().replace("[demography, landuse, travel]", "[travel]")
    y = y.replace("years: 2026-2040", "years: 2026-2027")
    (proj / "project.yaml").write_text(y)
    return proj


@pytest.fixture()
def loop(tmp_path):
    proj = tmp_path / "loop"
    shutil.copytree(EXAMPLES / "travel_loop", proj, ignore=shutil.ignore_patterns("__pycache__", "runs"))
    (proj / "project.yaml").write_text(
        (proj / "project.yaml")
        .read_text()
        .replace("data: ../urban/data.py:build", f"data: {EXAMPLES / 'urban' / 'data.py'}:build")
    )
    package = proj / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("../../../urban/", f"{EXAMPLES / 'urban'}/"))
    return proj


def tables(project):
    out = {}
    for year, entity in sorted(project._views):
        df = project.view(entity, year)
        out[year, entity] = df.sort(df.columns[0])
    return out


def assert_same(a, b):
    ta, tb = tables(a), tables(b)
    assert ta.keys() == tb.keys()
    assert [k for k in ta if not ta[k].equals(tb[k])] == []
    key = ["year", "model", "key"]
    la = a.log.choices().sort(key)
    assert la.height > 0 and la.equals(b.log.choices().sort(key))
    assert {n: df.to_dicts() for n, df in a.summaries().items()} == {
        n: df.to_dicts() for n, df in b.summaries().items()
    }


def folders(root):
    return sorted(p for p in (root / "checkpoints").iterdir() if p.is_dir())


def meta(folder):
    return json.loads((folder / "checkpoint.json").read_text())


def test_a_run_with_checkpoints_equals_one_without(urban, tmp_path):
    plain = choicegraph.open(urban, households=40)
    plain.simulate()
    kept = choicegraph.open(urban, households=40)
    kept.log.stream_to(tmp_path / "run" / "log")
    kept.checkpoint_to(tmp_path / "run" / "checkpoints", "all")
    kept.simulate()
    assert_same(kept, plain)
    made = folders(tmp_path / "run")
    # three steps a year, three years, and not after the last step of the run
    assert [meta(f)["step"] for f in made[:3]] == ["make_tours", "tour_mode", "accessibility"]
    assert len(made) == 8 and meta(made[-1])["year"] == 2027 and meta(made[-1])["step"] == "tour_mode"


def test_a_checkpoint_writes_only_the_tables_its_step_changed(urban, tmp_path):
    cg = choicegraph.open(urban, households=40)
    cg.log.stream_to(tmp_path / "run" / "log")
    cg.checkpoint_to(tmp_path / "run" / "checkpoints", ["make_tours", "tour_mode", "accessibility"])
    cg.run("travel", 2025)
    first, second, third = folders(tmp_path / "run")
    assert "entity/tours" in meta(first)["wrote"] and "entity/persons" in meta(first)["wrote"]
    # tour_mode only logs choices, and accessibility only adds a measure: nothing else is written again
    assert meta(second)["wrote"] == [] and "entity/households" in meta(second)["linked"]
    assert meta(third)["wrote"] == ["measure/travel.logsum"]
    same = lambda a, b, name: (a / "world" / name).stat().st_ino == (b / "world" / name).stat().st_ino  # noqa: E731
    assert same(first, second, "entity/households.parquet") and same(first, third, "entity/tours.parquet")
    # the log's partitions are links too: the first step's choices are one file in every later folder
    choices = [p for p in (first / "log" / "choices").rglob("part.parquet")]
    assert all((third / "log" / p.relative_to(first / "log")).stat().st_ino == p.stat().st_ino for p in choices)


@pytest.mark.parametrize("after", [("make_tours", 2025), ("accessibility", 2025), ("tour_mode", 2026)])
def test_resuming_from_any_checkpoint_equals_the_unbroken_run(urban, tmp_path, after):
    whole = choicegraph.open(urban, households=40)
    whole.simulate()
    cg = choicegraph.open(urban, households=40)
    cg.log.stream_to(tmp_path / "run" / "log")
    cg.checkpoint_to(tmp_path / "run" / "checkpoints", "all")
    cg.simulate()
    step, year = after
    ck = find(tmp_path / "run", step, year)
    resumed = choicegraph.resume(ck, into=tmp_path / "rest").finish()
    assert_same(resumed, whole)
    assert (tmp_path / "run" / "checkpoints").exists() and len(folders(tmp_path / "run")) == 8  # all still there


def test_keeping_the_latest_leaves_one_folder_that_still_resumes(urban, tmp_path):
    whole = choicegraph.open(urban, households=40)
    whole.simulate()
    cg = choicegraph.open(urban, households=40)
    cg.log.stream_to(tmp_path / "run" / "log")
    cg.checkpoint_to(tmp_path / "run" / "checkpoints", "all", keep="latest")
    cg.simulate()
    (only,) = folders(tmp_path / "run")
    assert meta(only)["step"] == "tour_mode" and meta(only)["year"] == 2027
    assert_same(choicegraph.resume(only, into=tmp_path / "rest").finish(), whole)


def test_only_the_steps_named_are_checkpointed(urban, tmp_path):
    cg = choicegraph.open(urban, households=30)
    cg.log.stream_to(tmp_path / "run" / "log")
    cg.checkpoint_to(tmp_path / "run" / "checkpoints", ["accessibility"])
    cg.simulate()
    assert [(meta(f)["step"], meta(f)["year"]) for f in folders(tmp_path / "run")] == [
        ("accessibility", 2025),
        ("accessibility", 2026),
    ]  # not 2027's: it is the last step of the run


def test_no_checkpoint_once_a_loop_has_averaged_matrices(loop, tmp_path):
    cg = choicegraph.open(loop, households=40)
    cg.log.stream_to(tmp_path / "run" / "log")
    cg.checkpoint_to(tmp_path / "run" / "checkpoints", "all")
    cg.simulate()
    assert [meta(f)["step"] for f in folders(tmp_path / "run")] == ["make_tours"]  # the loop ends the run


def test_the_command_writes_checkpoints_and_resumes_after_a_step(urban, tmp_path, capsys):
    opt = ["--option", "households=40", "-q"]
    assert main(["run", str(urban), "--out", str(tmp_path / "run"), "--checkpoint", "all", *opt]) == 0
    assert len(folders(tmp_path / "run")) == 8
    assert main(["run", "--from", str(tmp_path / "run"), "--resume-after", "tour_mode", "-q"]) == 1
    assert "was checkpointed in [2025, 2026, 2027]: give --year" in capsys.readouterr().out
    done = ["--from", str(tmp_path / "run"), "--resume-after", "tour_mode", "--year", "2026"]
    assert main(["run", *done, "--out", str(tmp_path / "what_if"), "-q"]) == 0
    assert "resuming urban from" in capsys.readouterr().out
    whole = choicegraph.load(tmp_path / "run")
    resumed = choicegraph.load(tmp_path / "what_if")
    assert resumed.log.count() == whole.log.count() > 0
    assert main(["run", "--from", str(tmp_path / "run"), "--out", str(tmp_path / "latest"), "-q"]) == 0  # the latest
    assert main(["run", str(urban), "--checkpoint", "all", *opt]) == 1
    assert "so --out is needed" in capsys.readouterr().out


def test_the_command_keeps_the_latest_checkpoint_only(urban, tmp_path):
    args = ["run", str(urban), "--option", "households=30", "-q", "--out", str(tmp_path / "run")]
    assert main([*args, "--checkpoint", "make_tours,tour_mode", "--checkpoint-keep", "latest"]) == 0
    assert [meta(f)["step"] for f in folders(tmp_path / "run")] == ["tour_mode"]


def test_project_yaml_sets_the_checkpoints_and_a_bad_one_is_refused(urban, tmp_path):
    assert parse("all", "x") == Checkpoint("all", "all")
    assert parse(["a", "b"], "x") == Checkpoint(("a", "b"), "all")
    assert parse({"steps": "all", "keep": "latest"}, "x") == Checkpoint("all", "latest")
    assert parse("a,b", "x").steps == ("a", "b") and not parse(None, "x").on
    for bad in (3, {"steps": "all", "keep": "some"}, {"every": 1}, []):
        with pytest.raises(SpecError, match="checkpoint"):
            parse(bad, "project.yaml")
    yaml = urban / "project.yaml"
    yaml.write_text(yaml.read_text() + "checkpoint: {steps: [tour_mode], keep: latest}\n")
    assert choicegraph.open(urban, households=20).decl.checkpoint == Checkpoint(("tour_mode",), "latest")


def test_a_run_folder_without_that_checkpoint_says_what_it_has(urban, tmp_path):
    cg = choicegraph.open(urban, households=20)
    cg.log.stream_to(tmp_path / "run" / "log")
    cg.checkpoint_to(tmp_path / "run" / "checkpoints", ["tour_mode"])
    cg.run("travel", 2025)
    with pytest.raises(SpecError, match=r"no checkpoint after 'accessibility'; it has tour_mode \(2025\)"):
        find(tmp_path / "run", "accessibility")
    with pytest.raises(SpecError, match="has no checkpoints"):
        find(tmp_path)


@pytest.mark.slow
def test_a_run_of_every_package_resumes_from_a_checkpoint_in_the_middle_of_a_year(tmp_path):
    full = tmp_path / "full"
    shutil.copytree(EXAMPLES / "urban", full, ignore=shutil.ignore_patterns("__pycache__", "runs"))
    kw = dict(households=150, firms=50)
    whole = choicegraph.open(full, **kw)
    whole.simulate()
    cg = choicegraph.open(full, **kw)
    cg.log.stream_to(tmp_path / "run" / "log")
    cg.checkpoint_to(tmp_path / "run" / "checkpoints", "all", keep="all")
    cg.simulate()
    made = [meta(f) for f in folders(tmp_path / "run")]
    mixed = [m for m in made if m["wrote"] and m["linked"]]
    assert mixed, "some step changed a table and left the others alone"
    middle = next(f for f in folders(tmp_path / "run") if meta(f)["year"] == 2027 and meta(f)["package"] == "landuse")
    assert_same(choicegraph.resume(middle, into=tmp_path / "rest").finish(), whole)
