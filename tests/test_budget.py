"""The memory budget (core.parallel.budget): how many blocks of households, and how many at once, fit the memory a run
is given."""

import sys
from dataclasses import replace
from types import SimpleNamespace

import polars as pl
import pytest

from blockdata import city_project, fake_blocks, plan_of, shadow_with_tours, two_loops
from choicegraph.core.parallel import budget
from choicegraph.core.saved import runs
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError
from choicegraph.machine import cores, memory, system_limits


def gb(n: float, asked: bool = False) -> budget.Budget:
    return budget.Budget(n, "asked for" if asked else "what is available", asked)


@pytest.fixture(autouse=True)
def linux(monkeypatch):
    """The figures of Linux, whatever the tests run on."""
    monkeypatch.setattr(budget, "FIGURES", budget.figures("linux"))


def test_memory_is_gb_or_a_percent_of_the_machine():
    for value, want in ((None, None), (16, 16.0), ("12.5", 12.5), ("16GB", 16.0), ("8 gb", 8.0)):
        assert memory.parse_memory(value, "project.yaml") == want, value
    assert memory.parse_memory("80%", "x") == pytest.approx(memory.machine_gb() * 0.8)


def test_memory_must_be_a_number_above_zero():
    for value in (0, -4, "lots", True, [16], "0%", "-5%", "%"):
        with pytest.raises(SpecError, match="memory: is GB of memory"):
            memory.parse_memory(value, "project.yaml")


def test_the_budget_is_what_is_asked_for_or_what_is_available_less_ten_percent(tmp_path, monkeypatch):
    decl, total = ProjectDecl.load(city_project(tmp_path)), memory.machine_gb()
    assert total is not None and total > 0
    monkeypatch.setattr(memory, "available_gb", lambda: total * 0.6)
    found = budget.settle(None, decl)
    assert found.gb == pytest.approx(total * 0.5) and "10% margin" in found.how and not found.asked
    monkeypatch.setattr(memory, "available_gb", lambda: 0.0)
    assert budget.settle(None, decl).gb == 0.5  # never below a floor
    monkeypatch.setattr(memory, "available_gb", lambda: None)
    assert budget.settle(None, decl) is None  # a machine that does not say
    in_project = replace(decl, memory_gb=8.0)
    assert budget.settle(None, in_project) == gb(8.0, asked=True)
    assert budget.settle(4.0, in_project) == gb(4.0, asked=True)  # --memory wins


def test_available_memory_is_read_from_the_os():
    free = memory.available_gb()
    assert free is None or 0 <= free <= memory.machine_gb() + 1e-6


V1, V2 = "/sys/fs/cgroup/memory/", "/sys/fs/cgroup/"
CONTAINERS = {  # 8 GB, 7 of them used: 5 by files' cache, half of one by shared memory, which counts as cache and stays
    "v2": {
        V2 + "memory.max": "8000000000\n",
        V2 + "memory.current": "7000000000\n",
        V2 + "memory.stat": "anon 1500000000\nfile 5500000000\nshmem 500000000\n"
        "inactive_anon 1900000000\ninactive_file 3000000000\nactive_file 2000000000\n",
    },
    "v1": {  # of the container's own processes, then of those in groups below it too
        V1 + "memory.limit_in_bytes": "8000000000\n",
        V1 + "memory.usage_in_bytes": "7000000000\n",
        V1 + "memory.stat": "cache 100\ninactive_file 60\nactive_file 40\ntotal_cache 5500000000\n"
        "total_shmem 500000000\ntotal_inactive_file 3000000000\ntotal_active_file 2000000000\n",
    },
}


@pytest.mark.skipif(memory.sys.platform != "linux", reason="Linux's files")
@pytest.mark.parametrize("version", CONTAINERS)
@pytest.mark.parametrize(
    "machine, stat, free",
    [
        ("64000000", True, 6.0),
        ("4000000", True, 4.096),  # the machine has less than the container may use
        ("64000000", False, 1.0),  # a system that does not say how much is cache: all that is used is
    ],
)
def test_in_a_container_the_cache_of_files_is_free_and_the_rest_of_what_is_used_is_not(
    monkeypatch, version, machine, stat, free
):
    files = {"/proc/meminfo": f"MemTotal: 99 kB\nMemAvailable: {machine} kB\n", **CONTAINERS[version]}

    def read_text(self, *a, **k):
        if str(self) not in files or (self.name == "memory.stat" and not stat):
            raise FileNotFoundError(str(self))
        return files[str(self)]

    monkeypatch.setattr(memory.Path, "read_text", read_text)
    assert memory.available_gb() == pytest.approx(free)


# ------------------------------------------------------------------ the pick


def test_the_fewest_blocks_that_fit_are_picked_and_the_run_is_counted_in_all_three_parts(tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    pick = budget.pick(2_875_192, gb(16.0), plan=plan, cores=1)  # one core: one block at a time
    assert pick.blocks is not None and pick.blocks > 1 and pick.at_once == 1
    assert pick.fits and set(pick.phases) == {"shared", "blocks", "combine"}
    # one block fewer would not have fit
    assert budget.blocks_gb(2_875_192, pick.blocks - 1, 1) > 16.0
    assert pick.phases["blocks"] == pytest.approx(budget.blocks_gb(2_875_192, pick.blocks, 1))
    assert pick.block_households == pytest.approx(2_875_192 / pick.blocks)


def test_blocks_and_at_once_given_are_used_as_they_are(tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    pick = budget.pick(2_875_192, gb(16.0), plan=plan, blocks=2, at_once=2)
    assert (pick.blocks, pick.at_once) == (2, 2)
    assert not pick.fits and "over the budget" in pick.lines()[-1]  # said, not refused


def test_part_1_that_does_not_fit_is_reported_because_blocks_cannot_lower_it(tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    plan.whole_summaries = {}  # with summaries the combine phase is the larger (test below)
    pick = budget.pick(2_875_192, gb(4.0), plan=plan)
    assert pick.blocks is not None and not pick.fits and pick.setting == "shared"
    assert any("the shared phase alone takes" in n and "shadow pricing" in n for n in pick.notes)


def test_blocks_are_not_picked_when_part_1_makes_the_tours(tmp_path):
    project = shadow_with_tours(tmp_path / "project", "ctramp", late=True)
    steps = project / "packages/work/steps.py"  # a step that no block can run, so the shared phase goes on past it
    by_parent = 'step.new_keys("tours", p["person_id"])'
    steps.write_text(steps.read_text().replace(by_parent, 'step.world.new_keys("tours", p.height)'))
    plan = plan_of(project)
    assert plan.made
    pick = budget.pick(2_875_192, gb(16.0), plan=plan)
    assert pick.blocks is None and any("would not lower the peak" in n for n in pick.notes)
    assert f"; one piece, about {pick.one_piece_gb:.1f} GB" in pick.lines()[0]


def test_a_project_blocks_cannot_run_is_run_in_one_piece_with_the_reason(tmp_path):
    from citydata import copy_loop

    plan = plan_of(two_loops(copy_loop(tmp_path / "city")))  # blocks run one loop, not two
    pick = budget.pick(2_875_192, gb(16.0), plan=plan)
    assert pick.blocks is None and any("'demand_supply' and 'second'" in n for n in pick.notes)


def test_no_block_is_smaller_than_the_least_worth_having(tmp_path):
    plan = plan_of(city_project(tmp_path))
    pick = budget.pick(3_000, gb(0.5), plan=plan)
    assert pick.blocks is None or pick.blocks <= 3  # 3,000 households: three blocks at the most


# ------------------------------------------------------------------ counting the households
def project_with(tmp_path, file: str, more: str = "", key: str = "file"):
    (tmp_path / "project.yaml").write_text(f"run: [travel]\n{more}inputs:\n  households: {{{key}: {file}}}\n")
    (tmp_path / "inputs").mkdir(exist_ok=True)
    return ProjectDecl.load(tmp_path)


def rows(tmp_path, name: str, n: int):
    (tmp_path / "inputs").mkdir(exist_ok=True)
    pl.DataFrame({"hh_id": range(n)}).write_csv(tmp_path / "inputs" / name)


def test_households_are_counted_from_the_file_without_loading_it(tmp_path):
    rows(tmp_path, "households.csv", 1000)
    assert budget.count_households(project_with(tmp_path, "households.csv"), {}) == 1000
    pl.DataFrame({"hh_id": range(500)}).write_parquet(tmp_path / "inputs" / "households.parquet")
    assert budget.count_households(project_with(tmp_path, "households"), {}) == 500


def test_a_sample_is_counted(tmp_path):
    rows(tmp_path, "households.csv", 1000)
    for sample, count in (("10%", 100), (250, 250), (5000, 1000)):
        assert budget.count_households(project_with(tmp_path, "households", f"sample: {sample}\n"), {}) == count
    assert budget.count_households(project_with(tmp_path, "households", "sample: 250\n"), {"sample": 40}) == 40
    pl.DataFrame({"hh_id": [3, 5, 8]}).write_csv(tmp_path / "inputs" / "mine.csv")
    assert budget.count_households(project_with(tmp_path, "households", "sample: mine.csv\n"), {}) == 3


def test_options_of_project_yaml_and_extends_count_before_option_flags(tmp_path):
    rows(tmp_path, "small.csv", 30)
    rows(tmp_path, "big.csv", 60)
    decl = project_with(tmp_path, "'{hh}'", "options: {hh: small.csv}\n")
    assert budget.count_households(decl, {}) == 30  # project.yaml's option, as the run has it
    assert budget.count_households(decl, {"hh": "big.csv"}) == 60  # --option on top


def test_the_full_region_goes_as_many_at_once_as_the_cores_with_a_figure_for_each_system(tmp_path, monkeypatch):
    f = budget.FIGURES["block"]
    assert budget.FIGURES["one piece"] is f
    assert 0.7 < f.gb(25_000) < 0.8 and 8.8 < f.gb(1_440_000) < 9.0 and 16.0 < f.gb(2_875_192) < 16.2
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    for asked in (True, False):  # the same rule for an asked-for budget and the default
        pick = budget.pick(2_875_192, gb(16.0, asked=asked), plan=plan, cores=16)
        # 29 blocks fit 8 at once; the shared phase runs on 8 processes, so blocks are a multiple of 8
        assert (pick.blocks, pick.at_once) == (32, 8)
        assert any("rounded up from 29 to 32" in n for n in pick.notes)
        assert pick.phases["blocks"] <= 0.85 * 16.0 and not pick.why
    four = budget.pick(2_875_192, gb(16.0, asked=True), plan=plan, cores=4)  # 4 cores: blocks stay big
    assert four.at_once == 4 and four.block_households >= 100_000
    small = budget.pick(300_000, gb(1.0, asked=True), plan=plan, cores=8)
    assert small.at_once == 1
    monkeypatch.setattr(budget, "FIGURES", budget.figures("darwin"))  # where a process keeps what it frees
    mac = budget.pick(2_875_192, gb(15.0), plan=plan, cores=11)
    assert mac.phases["blocks"] / mac.at_once > 1.1 * budget.LINUX["block"].gb(mac.block_households)
    assert budget.blocks_gb(2_875_192, 28, 7) >= 14.75 and budget._shared_gb(plan, 2_875_192, 7) >= 13.72  # measured


def test_a_run_that_fits_goes_in_blocks_for_its_cores_and_says_why_or_why_not(tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    pick = budget.pick(500_000, gb(14.0), plan=plan, cores=4)
    assert pick.one_piece_gb < 14.0 and (pick.blocks, pick.at_once) == (4, 4)
    assert pick.lines()[0].endswith("4 blocks of about 125,000 households, 4 at once, to use the 4 cores")
    tight = budget.pick(500_000, gb(5.5), plan=plan, cores=4)  # smaller blocks, not fewer at once
    assert tight.at_once == 4 and tight.blocks > 4 and tight.phases["blocks"] <= 0.85 * 5.5
    for households, cores_, limit, why in (
        (500_000, 1, 14.0, "only one block"),
        (25_000, 4, 14.0, "with so few, blocks on 4 cores would save little time"),
        (50_000, 2, 14.0, "with so few, blocks on 2 cores"),
        (45_000, 4, 1.05, "two blocks at once do not fit"),
        (45_000, 4, 2.5, "the blocks that fit would save little time"),
    ):
        pick = budget.pick(households, gb(limit), plan=plan, cores=cores_)
        assert pick.blocks is None and f"; one piece, about {pick.one_piece_gb:.1f} GB: {why}" in pick.lines()[0]
    plan.made = {"tours": "work.tours"}
    pick = budget.pick(500_000, gb(14.0), plan=plan, cores=4)
    assert pick.blocks is None and "tours rows are made before the blocks" in pick.why


def test_at_most_half_of_a_large_machines_processors_run_blocks_at_once():
    for cores_, most in ((1, 1), (4, 4), (8, 8), (11, 8), (16, 8), (17, 8), (18, 9), (28, 14), (64, 32), (128, 64)):
        assert budget.most_at_once(cores_) == most, cores_


def test_a_large_machine_runs_more_than_8_at_once_and_a_small_run_takes_fewer(tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))

    def at_once(households, cores_, limit):
        return budget.pick(households, gb(limit), plan=plan, cores=cores_).at_once

    for cores_ in (11, 16):  # up to 16 processors, 8 at the most
        assert at_once(2_875_192, cores_, 500.0) == 8
    assert at_once(2_875_192, 32, 500.0) == 16
    assert at_once(2_875_192, 50, 500.0) == 24  # 25 would be allowed: 24 is within 5% of the fastest
    assert at_once(45_000, 50, 500.0) < at_once(2_875_192, 50, 500.0)
    assert at_once(2_875_192, 50, 16.0) < 24  # memory still rules
    pick = budget.pick(2_875_192, gb(64.0), plan=plan, cores=50)
    assert pick.fits and pick.phases["shared"] <= 64.0  # the shared phase on as many processes


def test_a_run_nobody_divided_stays_in_one_piece_where_blocks_could_change_it(tmp_path):
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    assert plan_of(project).whole_because == ""
    plan = replace(plan_of(project), whole_because="its own code works out a mean")
    assert budget.pick(500_000, gb(14.0), plan=plan, cores=4).blocks is None
    assert budget.pick(2_875_192, gb(14.0), plan=plan, cores=4).blocks is not None  # it does not fit in one piece


def test_households_are_not_counted_when_the_project_does_not_say(tmp_path):
    assert budget.count_households(ProjectDecl.load(city_project(tmp_path)), {}) is None  # data: makes them
    assert budget.count_households(project_with(tmp_path, "nowhere.csv"), {}) is None
    assert budget.count_households(project_with(tmp_path, "'adapt.py:households'", key="python"), {}) is None


# ------------------------------------------------------------------ after the run
def test_the_report_sets_each_phase_against_its_estimate_and_names_the_figure_to_use(tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    pick = budget.pick(100_000, gb(0.8), plan=plan)
    assert pick.blocks is not None
    lines = budget.report(pick, {"shared": 0.9, "blocks": 0.7, "combine": 0.6}, [0.5, 0.7], [20_000, 20_000])
    said = "\n".join(lines)
    assert "shared 0.90 GB (" in said and "set by shared" in said
    assert "busiest block took 0.70 GB for 20,000 households" in said and "12.5 KB per household" in said
    small = budget.report(pick, {"blocks": 0.3}, [0.3], [70])  # less than the figure for an empty process
    assert "busiest block took 0.30 GB for 70 households" in small[-1] and "KB per household" not in small[-1]
    assert budget.report(None, {"shared": None, "blocks": None}, [], []) == []


def test_skims_that_do_not_fit_in_memory_add_to_every_process_that_holds_households(tmp_path, monkeypatch):
    project = city_project(tmp_path)
    decl = replace(ProjectDecl.load(project), skims=[("skims", [], None)])
    (project / "inputs" / "skims").mkdir(parents=True, exist_ok=True)
    (project / "inputs" / "skims" / "skims.bin").write_bytes(bytes(1000))
    monkeypatch.setattr(budget, "fits", lambda size: size < 1000)
    assert budget.kept_skims_gb(replace(decl, skims=[]), {}, "linux") == 0
    assert budget.kept_skims_gb(decl, {}, "linux") == pytest.approx(budget.KEPT * 512 * 2**20 / 1e9)
    assert budget.kept_skims_gb(decl, {}, "darwin") == pytest.approx(budget.KEPT_MACOS * 512 * 2**20 / 1e9)
    assert budget.kept_skims_gb(replace(decl, chunk_mb=128), {}, "linux") == pytest.approx(budget.KEPT * 0.134217728)
    monkeypatch.setattr(budget, "fits", lambda size: True)
    assert budget.kept_skims_gb(decl, {}, "linux") == 0

    plan = plan_of(shadow_with_tours(tmp_path / "shadow", "ctramp"))
    without = budget.pick(1_000_000, gb(32, asked=True), plan=plan, blocks=8, at_once=8)
    with budget.keeping(1.0):
        held = budget.pick(1_000_000, gb(32, asked=True), plan=plan, blocks=8, at_once=8)
        assert budget.blocks_gb(1_000_000, 8, 8) == pytest.approx(without.phases["blocks"] + 8)
    assert held.phases["blocks"] == pytest.approx(without.phases["blocks"] + 8)
    assert held.phases["shared"] > without.phases["shared"] and held.phases["combine"] == without.phases["combine"]
    assert "1.0 GB a process" in "\n".join(held.lines()) and "a process" not in "\n".join(without.lines())
    assert budget.blocks_gb(1_000_000, 8, 8) == pytest.approx(without.phases["blocks"])  # put back
    said = budget.report(held, {"blocks": 30.0}, [3.0], [125_000])
    assert "and 1.0 GB of kept skims" in said[-1]


# ------------------------------------------------------------------ the command


def test_blocks_given_override_the_pick_and_the_budget_is_default_available_less_a_margin(
    tmp_path, monkeypatch, capsys
):
    from choicegraph.cli import main

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 2_875_192)
    monkeypatch.setattr(memory, "machine_gb", lambda: 20.0)
    monkeypatch.setattr(memory, "available_gb", lambda: 18.0)
    asked = fake_blocks(monkeypatch)
    assert main(["run", str(project), "--blocks", "3", "--workers", "2", "--no-compile", "-q"]) == 0
    of = "memory: 16.0 GB (18.0 GB available at start, less a 10% margin"
    assert asked == [(3, 2)] and of in capsys.readouterr().out
    assert main(["run", str(project), "--no-compile", "-q"]) == 0  # no flags: the default budget
    assert len(asked) == 2 and asked[1][0] > 1 and of in capsys.readouterr().out


def test_memory_in_project_yaml_is_the_budget_and_a_small_run_goes_in_one_piece(tmp_path, monkeypatch, capsys):
    from choicegraph.cli import main

    project = city_project(tmp_path)
    (project / "local.yaml").write_text("memory: 8\n")
    assert ProjectDecl.load(project).memory_gb == 8.0
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 3_000)
    asked = fake_blocks(monkeypatch)
    assert main(["run", str(project), "--no-compile", "-q", "--no-save"]) == 0
    said = capsys.readouterr().out
    assert asked == [] and "memory: 8.0 GB (asked for); 3,000 households in one piece (about 0.5 GB): " in said


def test_a_budget_that_cannot_be_read_or_that_goes_with_a_checkpoint_stops_the_command(tmp_path, capsys):
    from choicegraph.cli import main

    project = city_project(tmp_path)
    assert main(["run", str(project), "--memory", "lots"]) == 2
    assert "memory: is GB of memory" in capsys.readouterr().err
    assert main(["run", str(project), "--memory", "8", "--until", "tour_mode", "--out", str(tmp_path / "o")]) == 2
    assert "--until cannot go with --memory" in capsys.readouterr().err


def test_workers_are_blocks_at_once_in_blocks_even_when_one_piece_fits(tmp_path, monkeypatch, capsys):
    from choicegraph.cli import main

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    asked = fake_blocks(monkeypatch)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 3_000)
    assert main(["run", str(project), "--workers", "3", "--memory", "16", "--no-compile", "-q"]) == 0
    said = capsys.readouterr().out
    assert asked == [(3, 3)] and "in 3 blocks of about 1,000 households, 3 at once" in said
    assert "so the run is in" not in said  # one piece would have fitted: the user asked for the cores
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 2_875_192)
    assert main(["run", str(project), "--workers", "4", "--memory", "16", "--no-compile", "-q"]) == 0
    # a block reads the save of one process of the shared phase
    assert asked[1][1] == 4 and asked[1][0] >= 4 and asked[1][0] % 4 == 0
    assert main(["run", str(project), "--workers", "4", "--blocks", "6", "--no-compile", "-q"]) == 0
    assert asked[2] == (6, 4)  # the user's blocks are left alone: the shared phase uses 3 processes, which divide 6
    assert main(["run", str(project), "--workers", "auto", "--memory", "16", "--no-compile", "-q"]) == 0
    assert asked[3][1] >= 1 and asked[3][0] >= asked[3][1]  # what the budget picks for 16 GB


def test_with_nothing_set_a_large_run_uses_every_core_and_one_worker_or_one_core_does_not(
    tmp_path, monkeypatch, capsys
):
    from choicegraph.cli import main

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    asked = fake_blocks(monkeypatch)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 500_000)
    monkeypatch.setattr(cores, "available", lambda: 4)
    monkeypatch.setattr(memory, "machine_gb", lambda: 16.0)
    monkeypatch.setattr(memory, "available_gb", lambda: 15.0)
    run = ["run", str(project), "--no-compile", "-q", "--no-save"]
    assert main(run) == 0
    assert asked == [(4, 4)] and "4 at once, to use the 4 cores" in capsys.readouterr().out
    assert main([*run, "--workers", "1"]) == 0
    assert len(asked) == 1 and "one block" in capsys.readouterr().out
    assert main([*run, "--workers", "1", "--blocks", "3", "--memory", "14"]) == 0
    assert asked[1:] == [(3, 1)]
    monkeypatch.setattr(cores, "available", lambda: 1)
    assert main(run) == 0
    assert len(asked) == 2


def test_rows_that_blocks_cannot_divide_start_a_run_nobody_divided_again_in_one_piece(tmp_path, monkeypatch, capsys):
    from choicegraph.cli import main
    from choicegraph.core.parallel import blocks
    from choicegraph.errors import BlocksError

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 500_000)
    monkeypatch.setattr(cores, "available", lambda: 4)
    monkeypatch.setattr(memory, "machine_gb", lambda: 16.0)
    monkeypatch.setattr(memory, "available_gb", lambda: 15.0)

    def run(*a, **k):
        raise BlocksError("tours: two blocks gave 3 rows the same tour_id")

    monkeypatch.setattr(blocks, "run", run)
    assert main(["run", str(project), "--no-compile", "-q"]) == 0
    assert "starts again in one piece" in capsys.readouterr().out
    assert runs.read(project / "runs" / "base")["status"] == "finished"
    assert not (project / "runs" / "base.before").exists()
    assert main(["run", str(project), "--no-compile", "-q", "--workers", "4"]) == 1  # who asked for blocks is told


def test_workers_auto_keeps_the_blocks_the_user_gave(tmp_path, monkeypatch):
    from choicegraph.cli import main

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    asked = fake_blocks(monkeypatch)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 2_875_192)
    monkeypatch.setattr(cores, "available", lambda: 4)
    monkeypatch.setattr(memory, "machine_gb", lambda: 5.0)
    monkeypatch.setattr(memory, "available_gb", lambda: 4.5)
    auto = ["--workers", "auto", "--blocks", "40", "--no-compile", "-q"]
    for limit in ("10", "8", "5.6"):
        assert main(["run", str(project), *auto, "--memory", limit]) == 0
    assert main(["run", str(project), *auto]) == 0  # 4 GB: what is available, less the margin
    assert asked == [(40, 4), (40, 3), (40, 1), (40, 1)]  # as many at once as fit, the shared phase on as many too


def test_workers_auto_on_a_large_machine_is_what_a_run_picks(tmp_path, monkeypatch):
    from choicegraph.cli import main

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    asked = fake_blocks(monkeypatch)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 2_875_192)
    monkeypatch.setattr(cores, "available", lambda: 50)
    assert main(["run", str(project), "--workers", "auto", "--memory", "500", "--no-compile", "-q"]) == 0
    assert asked[0][1] == 24  # of 25 at most, not 12 (half of half the processors)


def test_workers_that_do_not_fit_are_lowered_and_it_is_said():
    assert budget.for_workers(100_000, gb(8.0), 4) == (4, 4, [])
    assert budget.for_workers(None, None, 3) == (3, 3, [])
    assert budget.for_workers(100_000, gb(8.0), 4, blocks=6) == (6, 4, [])
    blocks_n, at_once, notes = budget.for_workers(2_875_192, gb(16.0), 4)
    assert at_once == 4 and blocks_n > 4 and not notes
    assert budget.blocks_gb(2_875_192, blocks_n, 4) <= 16.0
    blocks_n, at_once, notes = budget.for_workers(2_875_192, gb(3.0), 8)
    assert at_once < 8 and notes and "would not fit 3.0 GB" in notes[0]
    assert budget.blocks_gb(2_875_192, blocks_n, at_once) <= 6.0


def test_windows_with_an_older_python_runs_at_most_60_blocks_at_once(tmp_path, monkeypatch, capsys):
    from choicegraph.cli import main

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    asked = fake_blocks(monkeypatch)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 2_875_192)
    monkeypatch.setattr(cores, "available", lambda: 96)
    many = ["run", str(project), "--memory", "2000", "--no-compile", "-q"]
    for python, most in (((3, 12), 60), ((3, 13), 96)):
        monkeypatch.setattr(
            system_limits, "sys", SimpleNamespace(platform="win32", version_info=python, maxsize=sys.maxsize)
        )
        assert main([*many, "--workers", "96"]) == 0
        said = capsys.readouterr().out
        assert ("--workers 96: Python before 3.13" in said and "so 60 at once" in said) == (most == 60)
        assert main([*many, "--blocks", "96"]) == 0
        assert asked == [(most, most), (96, most)]
        asked.clear()


def test_shared_processes_divide_the_blocks_the_budget_rounds_up_and_the_user_is_left_alone(tmp_path):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    assert plan.shared_alone == ""
    # --workers 4 with the shared phase on 4 processes: blocks are multiples of 4, whatever fits
    assert budget.for_workers(100_000, gb(8.0), 4, shared=True) == (4, 4, [])
    blocks_n, at_once, _ = budget.for_workers(2_875_192, gb(16.0), 4, shared=True)
    assert at_once == 4 and blocks_n % 4 == 0 and budget.blocks_gb(2_875_192, blocks_n, 4) <= 16.0
    assert budget.for_workers(2_875_192, gb(16.0), 4)[0] <= blocks_n  # without it any number of blocks
    # a shared phase that stays one process has no need of it
    plan.shared_alone = "capacity"
    assert plan.shared_processes(4, 8) == 1
    plan.shared_alone = ""
    # a --blocks the user gave is not rounded up, and the shared phase uses fewer processes
    fixed = budget.pick(2_875_192, gb(16.0), plan=plan, cores=16, blocks=26, at_once=4)
    assert fixed.blocks == 26 and not any("rounded" in n for n in fixed.notes)
    assert plan.shared_processes(4, 26) == 2 and plan.shared_processes(4, 28) == 4 and plan.shared_processes(4, 5) == 1
    # the shared phase on several processes: the hub and each process at its share of the households
    assert budget._shared_gb(plan, 100_000, 1) == pytest.approx(budget.FIGURES["shared meeting"].gb(100_000))
    assert budget._shared_gb(plan, 100_000, 4) == pytest.approx(
        budget.HUB_GB + 4 * budget.FIGURES["shared process"].gb(25_000)
    ) and budget._shared_gb(plan, 100_000, 4) > budget._shared_gb(plan, 100_000, 1)


def test_workers_is_a_number_or_auto(tmp_path, capsys):
    from choicegraph.cli import main
    from choicegraph.core.start_run import parse_workers
    from choicegraph.errors import SpecError

    assert (
        parse_workers(None) is None
        and parse_workers("1") == 1
        and parse_workers("3") == 3
        and parse_workers("AUTO") == "auto"
    )
    with pytest.raises(SpecError, match="a number or auto"):
        parse_workers("many")
    with pytest.raises(SpecError, match="at least 1"):
        parse_workers("0")
    project = city_project(tmp_path)
    assert main(["run", str(project), "--workers", "many"]) == 2
    assert "a number or auto" in capsys.readouterr().err


def test_check_blocks_says_what_the_budget_would_pick(tmp_path, monkeypatch, capsys):
    from choicegraph.cli import main

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    (project / "local.yaml").write_text("memory: 16\n")
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 2_875_192)
    assert main(["check", str(project), "--blocks"]) == 0
    said = capsys.readouterr().out
    assert "memory: 16.0 GB (asked for); 2,875,192 households" in said and "blocks of about" in said


@pytest.mark.slow
def test_a_budget_that_asks_for_blocks_runs_them_for_real_and_reports_the_peaks(tmp_path, monkeypatch, capsys):
    from choicegraph.cli import main

    project = city_project(tmp_path)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 3_000)
    assert main(["run", str(project), "--memory", "0.9", "--blocks", "2", "-q", "--verbose", "--no-compile"]) == 0
    said = capsys.readouterr().out
    assert "in 2 blocks, 1 at once" in said
    assert "peak memory by phase (real, estimated): shared" in said and "the peak," in said
    assert (project / "runs" / "base" / "note.txt").exists()


VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               100000.
Pages active:                             500000.
Pages inactive:                           800000.
Pages speculative:                         10000.
Pages purgeable:                           20000.
File-backed pages:                        300000.
"""


def test_macos_available_is_free_file_backed_and_purgeable_not_inactive(monkeypatch):
    import subprocess

    real_read = memory.Path.read_text

    def no_meminfo(self, *a, **k):
        if str(self) == "/proc/meminfo":
            raise OSError
        return real_read(self, *a, **k)

    monkeypatch.setattr(memory.sys, "platform", "darwin")
    monkeypatch.setattr(memory.Path, "read_text", no_meminfo)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=VM_STAT, stderr=""))
    assert memory.available_gb() == pytest.approx((100000 + 300000 + 20000) * 16384 / 1e9)


def test_a_run_that_stops_at_a_step_still_says_its_memory(tmp_path, monkeypatch, capsys):
    from choicegraph.cli import main

    project = city_project(tmp_path)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 3_000)
    main(["run", str(project), "--no-compile", "-q", "--until", "travel.make_tours", "--out", str(tmp_path / "o")])
    assert "memory: " in capsys.readouterr().out


def test_a_project_with_summaries_on_every_household_is_given_the_bigger_combine_figure(tmp_path):
    """The combine phase of a project with summaries that blocks cannot add up loads the columns they read for all
    households: 9.64 GB at the full region on the cloud against 3.1 GB for the tables alone."""
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    assert plan.summaries == 0  # the test project's one summary, a share of the tours, is added up block by block
    plain = budget.pick(2_875_192, gb(16.0), plan=plan, cores=1).phases["combine"]
    assert plain == pytest.approx(budget.FIGURES["combine"].gb(2_875_192))
    plan.whole_summaries = {f"work.summaries.s{i}": "a Python summary that reads tours" for i in range(24)}
    with_summaries = budget.pick(2_875_192, gb(16.0), plan=plan, cores=1).phases["combine"]
    assert with_summaries == pytest.approx(budget.FIGURES["combine with summaries"].gb(2_875_192))
    # a line through the cloud runs: 9.64 real at 2,875,192
    assert 9.64 <= with_summaries <= 11.0 and with_summaries > plain * 1.5
    assert budget.FIGURES["combine with summaries"].gb(100_000) >= 0.66  # and above the 100,000-household run
    assert budget.FIGURES["combine with summaries"].gb(500_000) >= 2.09  # and the 500,000-household run
    # and a budget under it is told that more blocks cannot help
    small = budget.pick(2_875_192, gb(4.0), plan=plan, cores=1)
    assert small.setting == "combine" and not small.fits
    assert any("the combine phase alone takes" in n and "24 summaries" in n for n in small.notes)
