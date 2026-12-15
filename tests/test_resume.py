"""A checkpoint (run_until(..., save=folder)) can be resumed: the run on from it equals one that never stopped."""

import shutil
from pathlib import Path

import pytest

import choicegraph
from choicegraph.spec import SpecError

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture()
def urban(tmp_path):
    proj = tmp_path / "urban"
    shutil.copytree(
        EXAMPLES / "urban", proj, ignore=shutil.ignore_patterns("demography", "landuse", "__pycache__", "runs")
    )
    y = (proj / "project.yaml").read_text().replace("[demography, landuse, travel]", "[travel]")
    (proj / "project.yaml").write_text(y)
    return proj


@pytest.fixture()
def full(tmp_path):
    proj = tmp_path / "full"
    shutil.copytree(EXAMPLES / "urban", proj, ignore=shutil.ignore_patterns("__pycache__", "runs"))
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
    package.write_text(package.read_text().replace("../../../urban/", f"{EXAMPLES / 'urban'}/"))  # its mode model
    return proj


def tables(project):
    """Every table of every year, and the choice log, in a fixed order."""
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


def test_a_resumed_run_equals_one_that_never_stopped(urban, tmp_path):
    whole = choicegraph.open(urban, households=60)
    whole.simulate()
    first = choicegraph.open(urban, households=60)
    first.run_until("tour_mode", save=tmp_path / "ck")
    resumed = choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest").finish()
    assert resumed._upto is None
    assert_same(resumed, whole)


def test_the_checkpoint_is_left_as_it_was_and_can_be_resumed_again(urban, tmp_path):
    choicegraph.open(urban, households=40).run_until("tour_mode", save=tmp_path / "ck")
    before = sorted(
        (p.relative_to(tmp_path / "ck"), p.stat().st_size) for p in (tmp_path / "ck").rglob("*") if p.is_file()
    )
    one = choicegraph.resume(tmp_path / "ck", into=tmp_path / "a").finish()
    two = choicegraph.resume(tmp_path / "ck", into=tmp_path / "b").finish()
    after = sorted(
        (p.relative_to(tmp_path / "ck"), p.stat().st_size) for p in (tmp_path / "ck").rglob("*") if p.is_file()
    )
    assert before == after
    assert_same(one, two)


def test_a_resume_can_be_saved_as_a_finished_run(urban, tmp_path):
    choicegraph.open(urban, households=40).run_until("tour_mode", save=tmp_path / "ck")
    done = choicegraph.resume(tmp_path / "ck", into=tmp_path / "done").finish()
    done.save(tmp_path / "done")
    back = choicegraph.load(tmp_path / "done")
    assert back._upto is None and (tmp_path / "done" / "summaries").exists()
    assert not (tmp_path / "ck" / "summaries").exists()  # a checkpoint holds no summaries
    assert back.log.count() == done.log.count() > 0


def test_a_finished_run_is_not_a_checkpoint(urban, tmp_path):
    cg = choicegraph.open(urban, households=30)
    cg.simulate()
    cg.save(tmp_path / "done")
    with pytest.raises(SpecError, match="finished run"):
        choicegraph.resume(tmp_path / "done")


def test_a_checkpoint_before_a_loop_resumes_and_a_stop_inside_one_cannot(loop, tmp_path):
    choicegraph.open(loop, households=40).run_until("make_tours", save=tmp_path / "ck")
    resumed = choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest").finish()
    whole = choicegraph.open(loop, households=40)
    whole.simulate()
    assert_same(resumed, whole)
    assert resumed.log.loops.height == whole.log.loops.height > 0  # the loop ran again, as the whole run's did
    inside = choicegraph.open(loop, households=40)
    inside.run_until("tour_mode")  # the loop runs to its end, and the project stops inside it
    with pytest.raises(SpecError, match="inside a loop"):
        inside.finish()


def test_a_checkpoint_taken_inside_a_loop_is_refused_at_the_resume(loop, tmp_path):
    choicegraph.open(loop, households=40).run_until("tour_mode", save=tmp_path / "ck")
    with (
        pytest.warns(UserWarning, match="skim version"),
        pytest.raises(SpecError, match="inside a loop.*before the loop"),
    ):
        choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest")  # the loop's last version went back with the tables


def checkpoint(urban, tmp_path, before):
    choicegraph.open(urban, households=40).run_until(before, save=tmp_path / "ck")
    return tmp_path / "ck"


def test_a_changed_file_a_saved_step_read_is_refused_naming_the_file_and_the_step(urban, tmp_path):
    ck = checkpoint(urban, tmp_path, "accessibility")  # make_tours and tour_mode ran
    coefficients = urban / "packages" / "travel" / "models" / "tour_mode.csv"
    coefficients.write_text(coefficients.read_text() + "\n")
    with pytest.raises(SpecError) as err:
        choicegraph.resume(ck, into=tmp_path / "rest")
    text = str(err.value)
    assert "tour_mode.csv changed, read by travel.tour_mode (2025)" in text and "Run from an earlier checkpoint" in text


def test_a_changed_python_module_is_refused_too(urban, tmp_path):
    ck = checkpoint(urban, tmp_path, "tour_mode")  # make_tours ran
    steps = urban / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + "\n# edited\n")
    with pytest.raises(SpecError, match=r"steps.py changed, read by travel.make_tours \(2025\)"):
        choicegraph.resume(ck, into=tmp_path / "rest")


def test_a_file_only_later_steps_read_may_change(urban, tmp_path):
    ck = checkpoint(urban, tmp_path, "tour_mode")  # tour_mode has not run: its coefficients are free to change
    coefficients = urban / "packages" / "travel" / "models" / "tour_mode.csv"
    coefficients.write_text(coefficients.read_text().replace("b_cost,,-0.35", "b_cost,,-0.55"))
    resumed = choicegraph.resume(ck, into=tmp_path / "rest").finish()
    assert resumed.log.count() > 0  # carried on with the edited coefficients


def test_steps_that_changed_before_the_checkpoint_are_refused(urban, tmp_path):
    ck = checkpoint(urban, tmp_path, "accessibility")
    package = urban / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("models/tour_mode.yaml", "models/tour_mode_again.yaml"))
    shutil.copy(package.parent / "models" / "tour_mode.yaml", package.parent / "models" / "tour_mode_again.yaml")
    with pytest.raises(SpecError, match=r"steps of travel before the checkpoint were \['make_tours', 'tour_mode'\]"):
        choicegraph.resume(ck, into=tmp_path / "rest")


def test_skim_versions_that_are_gone_are_a_warning_on_a_resume(urban, tmp_path):
    import json

    ck = checkpoint(urban, tmp_path, "tour_mode")
    meta = json.loads((ck / "run.json").read_text())
    meta["state"]["skim_versions"] = {"2025": [{"iteration": 1, "folder": str(tmp_path / "gone"), "digest": "x"}]}
    (ck / "run.json").write_text(json.dumps(meta))
    with pytest.warns(UserWarning, match="skim version 1 is gone"):
        choicegraph.resume(ck, into=tmp_path / "rest")


@pytest.mark.slow
def test_a_multi_year_run_with_every_package_resumes_from_any_year(full, tmp_path):
    kw = dict(households=200, firms=60)
    whole = choicegraph.open(full, **kw)
    whole.simulate()
    for step, year in [("accessibility", 2026), ("tour_mode", 2027)]:
        choicegraph.open(full, **kw).run_until(step, year, save=tmp_path / f"ck{year}")
        resumed = choicegraph.resume(tmp_path / f"ck{year}", into=tmp_path / f"rest{year}").finish()
        assert_same(resumed, whole)


def run_cli(*args):
    from choicegraph.cli import main

    return main(["run", *map(str, args)])


def test_the_command_stops_before_a_step_and_carries_on_from_the_checkpoint(urban, tmp_path, capsys):
    opt = ["--option", "households=40", "-q"]
    assert run_cli(urban, "--until", "tour_mode", "--out", tmp_path / "ck", *opt) == 0
    assert "stopped before tour_mode; checkpoint saved" in capsys.readouterr().out
    assert run_cli("--from", tmp_path / "ck", "--out", tmp_path / "done", "-q") == 0
    assert "resuming urban" in capsys.readouterr().out
    assert run_cli(urban, "--out", tmp_path / "whole", *opt) == 0
    capsys.readouterr()
    for name in ("travel_mode_share", "tour_modes"):
        a, b = tmp_path / "done" / "summaries", tmp_path / "whole" / "summaries"
        if (a / f"{name}.csv").exists():
            assert (a / f"{name}.csv").read_text() == (b / f"{name}.csv").read_text()
    done, whole = choicegraph.load(tmp_path / "done"), choicegraph.load(tmp_path / "whole")
    assert done.log.count() == whole.log.count() > 0
    assert sorted(p.name for p in (tmp_path / "done" / "summaries").iterdir()) == sorted(
        p.name for p in (tmp_path / "whole" / "summaries").iterdir()
    )


def test_the_command_says_what_cannot_go_together(urban, tmp_path, capsys):
    assert run_cli(urban, "--until", "tour_mode") == 1
    assert "--until saves a checkpoint to --out" in capsys.readouterr().out
    assert run_cli(urban, "--from", tmp_path) == 1
    assert "not both" in capsys.readouterr().out
    assert run_cli("--from", tmp_path / "nowhere") == 1
    assert "has no checkpoints" in capsys.readouterr().out
    choicegraph.open(urban, households=30).run_until("tour_mode", save=tmp_path / "ck")
    assert run_cli("--from", tmp_path / "ck", "--years", "2026", "--mode", "fractional") == 1
    out = capsys.readouterr().out
    assert "--years, --mode cannot go with --from" in out
    coefficients = urban / "packages" / "travel" / "models" / "tour_mode.csv"
    choicegraph.open(urban, households=30).run_until("accessibility", save=tmp_path / "ck2")
    coefficients.write_text(coefficients.read_text().replace("b_cost,,-0.35", "b_cost,,-0.55"))
    assert run_cli("--from", tmp_path / "ck2", "-q") == 1
    assert "tour_mode.csv changed, read by travel.tour_mode" in capsys.readouterr().out
