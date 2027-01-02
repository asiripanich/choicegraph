"""`choicegraph tune` (core.tune): the numbers it tries, what it predicts from two timed sizes, and the ceiling it saves."""

import json
import sys
from types import SimpleNamespace

import pytest

from blockdata import city_project, plan_of, shadow_with_tours
from choicegraph.cli import main
from choicegraph.core import several_runs, tune
from choicegraph.core.parallel import budget
from choicegraph.core.saved import runs
from choicegraph.core.settings import local
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError
from choicegraph.machine import cores, memory


@pytest.fixture
def machine(monkeypatch):
    """A machine with 4 cores and 16 GB, whatever the tests run on."""
    for name in ("available", "machine"):
        monkeypatch.setattr(cores, name, lambda: 4)
    monkeypatch.setattr(memory, "machine_gb", lambda: 16.0)
    monkeypatch.setattr(memory, "available_gb", lambda: 15.0)
    monkeypatch.delenv(budget.TUNED_ENV, raising=False)


def test_the_ladder_goes_up_to_every_core_and_one_step_down():
    assert tune.ladder(4, 4) == ([4], 2)
    assert tune.ladder(2, 2) == ([2], 1)
    assert tune.ladder(8, 11) == ([8, 11], 5)
    assert tune.ladder(25, 50) == ([25, 40, 50], 16)


def test_the_climb_ends_when_a_step_saves_little_and_goes_down_when_the_first_does_not():
    def searched(seconds, up=(8, 13, 21), down=5):
        return list(tune.search(list(up), down, seconds.get))

    assert searched({8: 100, 13: 80, 21: 78}) == [8, 13, 21]
    assert searched({8: 100, 13: 98, 5: 90}) == [8, 13, 5]
    assert searched({8: 100, 13: 80, 21: 90}) == [8, 13, 21]
    assert searched({4: 100, 2: 150}, up=[4], down=2) == [4, 2]
    assert searched({8: 100}, up=[8, 13]) == [8]  # a number that cannot be tried is left out


def test_the_fewest_at_once_within_5_percent_of_the_fastest_is_taken():
    assert tune.best({8: 100.0, 13: 97.0, 21: 96.0}) == 8
    assert tune.best({8: 100.0, 13: 80.0, 21: 79.0}) == 13


def test_two_sizes_give_the_start_and_the_rate_and_noise_gives_neither_below_zero():
    assert tune.line((10, 7.0), (20, 9.0)) == pytest.approx((5.0, 0.2))
    assert tune.line((10, 9.0), (20, 8.0)) == (8.0, 0.0)
    assert tune.line((10, 1.0), (20, 8.0)) == (0.0, 0.4)
    rung = tune.fit(4, 20_000, tune.Timed(10.0, 4.0), tune.Timed(14.0, 6.0))
    assert rung.total(400_000, 4) == pytest.approx(rung.rest[0] + rung.rest[1] * 400_000 + 6 + 100_000 * 0.0004)


def test_a_repeat_is_judged_by_the_seconds_it_timed_and_averaged():
    first = tune.fit(4, 20_000, tune.Timed(10.0, 4.0), tune.Timed(14.0, 6.0))
    same, apart = tune.again(first, tune.fit(4, 20_000, tune.Timed(10.5, 4.0), tune.Timed(14.0, 6.0)))
    assert apart == pytest.approx(0.5 / 24) and same.small.blocks == 10.25
    assert tune.again(first, tune.fit(4, 20_000, tune.Timed(13.0, 4.0), tune.Timed(18.0, 6.0)))[1] > tune.STEADY


def test_the_ceiling_is_saved_beside_the_lines_that_are_there(tmp_path):
    (tmp_path / "local.yaml").write_text("memory: 12   # mine\n")
    local.save_max_workers(tmp_path, 6, 16, "2027-01-05")
    local.save_max_workers(tmp_path, 9, 16, "2027-01-06")
    assert (tmp_path / "local.yaml").read_text() == (
        "memory: 12   # mine\n# found by `choicegraph tune`: 2027-01-06\nmax_workers: 9\nmax_workers_cores: 16\n"
    )
    read = local.read(tmp_path)
    assert (read.max_workers, read.max_workers_cores, read.memory_gb) == (9, 16, 12.0)
    (tmp_path / "local.yaml").write_text("{memory: 12}\n")
    with pytest.raises(SpecError):
        local.save_max_workers(tmp_path, 9, 16, "now")
    assert (tmp_path / "local.yaml").read_text() == "{memory: 12}\n"  # as it was
    (tmp_path / "local.yaml").write_text("max_workers: lots\n")
    with pytest.raises(SpecError, match="a whole number from 1"):
        local.read(tmp_path)


def test_the_ceiling_is_not_used_on_another_number_of_cores_and_runs_at_once_share_it(machine, monkeypatch):
    assert budget.ceiling(3, 4) == (3, "") and budget.ceiling(3, None) == (3, "")
    found, said = budget.ceiling(32, 64)
    assert found is None and "choicegraph tune" in said
    both = several_runs.Machine(None, 4, None, max_workers=12)
    assert both.environment(1) == {} and both.environment(4) == {budget.TUNED_ENV: "3"}
    monkeypatch.setenv(budget.TUNED_ENV, "3")
    assert budget.ceiling(12, 4) == (3, "")


def test_a_run_takes_no_more_at_once_than_the_ceiling(machine, tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    limit = budget.Budget(500.0, "asked for", True)
    assert budget.pick(2_875_192, limit, plan=plan).at_once == 4
    assert budget.pick(2_875_192, limit, plan=plan, tuned=(2, 4)).at_once == 2
    assert budget.pick(2_875_192, limit, plan=plan, cores=50, tuned=(12, 4)).at_once == 12
    stale = budget.pick(2_875_192, limit, plan=plan, tuned=(2, 8))
    assert stale.at_once == 4 and "tune` again" in stale.lines()[-1]
    large = budget.pick(2_875_192, limit, plan=plan, cores=50)
    assert f"{large.at_once} of 50 cores' worth at once; `choicegraph tune`" in "\n".join(large.lines())
    assert "tune" not in "\n".join(budget.pick(2_875_192, limit, plan=plan, cores=50, tuned=(20, 4)).lines())


def _timed(monkeypatch, seconds):
    """Runs that take what `seconds(at_once, size, how many so far)` says, in place of real ones."""
    calls = []

    def run(self, at_once, size):
        calls.append((at_once, size))
        return tune.Timed(seconds(at_once, size, len(calls)), 1.0)

    monkeypatch.setattr(tune._Trials, "run", run)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 500_000)
    monkeypatch.setattr(tune, "Project", lambda *a, **k: _Probe(*a, **k))
    return calls


class _Probe:
    """A project that plans as any does, without a skim store to build."""

    def __new__(cls, *args, **kwargs):
        from choicegraph.core.project import Project

        real = Project(*args, **kwargs)
        real.world = SimpleNamespace(skim_catalog=SimpleNamespace(build_stores=lambda: None))
        return real


def test_tune_saves_the_fastest_number_and_a_dry_run_saves_nothing(machine, tmp_path, monkeypatch, capsys):
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    calls = _timed(monkeypatch, lambda n, size, k: 5 + size / 1000)  # as long with 4 busy as with 2
    run = ["tune", str(project)]
    assert main([*run, "--dry-run"]) == 0
    assert not (project / "local.yaml").exists() and "max_workers: 4" in capsys.readouterr().out
    assert set(calls) == {(n, size) for n in (4, 2) for size in (12_500, 25_000)}
    assert main(run) == 0
    decl = ProjectDecl.load(project)
    assert (decl.max_workers, decl.max_workers_cores) == (4, 4) and "best" in capsys.readouterr().out


def test_a_busy_machine_saves_nothing(machine, tmp_path, monkeypatch, capsys):
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    _timed(monkeypatch, lambda n, size, k: (5 + size / 1000) * (2 if k > 4 else 1))
    assert main(["tune", str(project)]) == 1
    assert "busy with other work" in capsys.readouterr().out and not (project / "local.yaml").exists()


def test_there_is_nothing_to_tune_on_one_core_or_with_few_households_or_one_piece(
    machine, tmp_path, monkeypatch, capsys
):
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 3_000)
    assert main(["tune", str(project)]) == 2
    assert "3,000 households, with so few" in capsys.readouterr().err
    monkeypatch.setattr(budget, "count_households", lambda decl, options: None)
    assert main(["tune", str(project)]) == 2
    assert "name a households file" in capsys.readouterr().err
    monkeypatch.setattr(cores, "available", lambda: 1)
    assert main(["tune", str(city_project(tmp_path))]) == 2
    assert "one core" in capsys.readouterr().err


def test_a_block_is_estimated_by_what_the_last_run_took(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "FIGURES", budget.figures("linux"))
    figure = budget.FIGURES["block"]
    with budget.learnt(("base", 1.0, 100_000)):
        block = budget.FIGURES["block"]
        assert block.gb(100_000) == pytest.approx(1.15)
        assert block.gb(100_000) < figure.gb(100_000)
        assert block.gb(10_000) == pytest.approx(figure.gb(10_000))  # a smaller block, no more than the figure says
        assert block.gb(200_000) == pytest.approx(2.3)
        assert block.gb(200_001) == figure.gb(200_001)
    with budget.learnt(("base", 3.0, 100_000)):  # a project heavier than the figure
        assert budget.FIGURES["block"].gb(10_000) == pytest.approx(3.45)
    assert budget.FIGURES["block"] is figure
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    limit = budget.Budget(16.0, "asked for", True)
    without = budget.pick(2_875_192, limit, plan=plan, cores=4)
    with budget.learnt(("base", 1.0, 200_000)):
        with_it = budget.pick(2_875_192, limit, plan=plan, cores=4)
    assert with_it.blocks < without.blocks and "from the run base" in "\n".join(with_it.lines())


def test_the_newest_finished_run_in_blocks_of_the_same_packages_is_learnt_from(tmp_path):
    block = {"gb": 1.0, "households": 100, "platform": sys.platform, "packages": ["work"]}
    for name, more in (
        ("old", {"ended": "2027-01-01", "block": block}),
        ("new", {"ended": "2027-01-02", "block": {**block, "gb": 2.0}}),
        ("failed", {"ended": "2027-01-03", "status": "failed", "block": {**block, "gb": 3.0}}),
        ("other", {"ended": "2027-01-04", "block": {**block, "platform": "nowhere"}}),
        ("whole", {"ended": "2027-01-05"}),
    ):
        folder = tmp_path / "runs" / name
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps({"status": "finished", **more}))
    assert runs.busiest_block(tmp_path, ["work"]) == ("new", 2.0, 100)
    assert runs.busiest_block(tmp_path, ["work", "more"]) is None


@pytest.mark.slow
def test_a_run_in_blocks_leaves_its_busiest_block_for_the_next(tmp_path, monkeypatch, capsys):
    project = city_project(tmp_path)
    assert main(["run", str(project), "--blocks", "2", "--no-compile", "-q"]) == 0
    kept = runs.read(project / "runs" / "base")["block"]
    assert kept["households"] > 0 and kept["gb"] > 0 and kept["platform"] == sys.platform
    capsys.readouterr()
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 3_000)  # the city names no households file
    assert main(["run", str(project), "--blocks", "2", "--memory", "16", "--no-compile"]) == 0
    assert "the memory of a block is from the run base" in capsys.readouterr().out
