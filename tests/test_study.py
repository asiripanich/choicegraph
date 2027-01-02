"""`choicegraph study`: the runs it makes, carries on from and puts together (core.study, core.saved.study_runs). The
project's own run is a real one of the test city; the drawn ones are stand-ins, copies of it whose summary says what
their scenario file changed."""

import json
import re
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core import several_runs, study_plan
from choicegraph.core.saved import resume, runs, study_runs
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.machine.locks import lock_file
from choicegraph.ui import commands
from citydata import Ended, copy_city

SMALL = ["--sample", "30", "--at-once", "2"]


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """The city with a study of two constants and a scenario, and the run that base_000 of a study makes."""
    city = copy_city(tmp_path_factory.mktemp("study") / "city")
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text().replace("od.dist <= 3", "od.dist <= c.walk_limit"))
    (city / "constants.yaml").write_text("walk_limit: 3\nbike_limit: 12\n")
    (city / "scenarios").mkdir()
    (city / "scenarios" / "short.yaml").write_text("constants: {walk_limit: 1}\n")
    (city / "studies").mkdir()
    study = {
        "description": "how far can walking move?",
        "runs": 9,
        "scenarios": ["short"],
        "vary": {
            "constants": {
                "walk_limit": {"from": "-50%", "to": "+50%"},
                "bike_limit": {"from": "-5%", "to": "+5%", "name": "bikes"},
            }
        },
    }
    (city / "studies" / "limits.yaml").write_text(yaml.safe_dump(study, sort_keys=False))
    out = city / "runs" / "limits" / "runs" / "base_000"
    argv = ["run", str(city), "--quiet", "--sample", "30", "--out", str(out), "--option", "save.state=true"]
    assert main([*argv, "--no-compile"]) == 0
    made = city.parent / "base_000"
    out.rename(made)
    shutil.rmtree(city / "runs")
    return city, made


def as_it_is(meta, out, decl):
    """What a run keeps of the project that it read, from the project as it is now."""
    state, own = meta["state"], [*decl.load_package("travel").changed]
    state["project"] |= {k: str(v) for k, v in {**decl.options, "seed": decl.seed}.items() if k != "sample"}
    state["summaries"] = resume.summaries_digest([decl.load_package("travel")])
    state["changed"] = [f"travel/{rel.as_posix()}" for rel in own]
    meta["seed"] = decl.seed
    shutil.rmtree(out / "config")
    runs.write_config(decl, out)


@pytest.fixture()
def city(ran, tmp_path, monkeypatch):
    """A copy of the project, where a run takes no time: `started` keeps the command lines, and `fails` the names of the
    runs that fail."""
    project, made = ran
    shutil.copytree(project, tmp_path / "city")

    class City:
        root = tmp_path / "city"
        folder = root / "runs" / "limits"
        started: list = []
        fails: set = set()
        before: dict = {}  # name of a run -> what happens just before it starts
        homes: dict = {}  # scenario -> how many households its runs have, where these are not the project's
        edited = False

        def study(self, *args):
            self.started.clear()
            return main(["study", "limits", str(self.root), *SMALL, *args])

        def names(self):
            return [Path(argv[argv.index("--out") + 1]).name for argv in self.started]

        def edit(self, file, old, new):
            path = self.root / file
            assert old in path.read_text()
            path.write_text(path.read_text().replace(old, new))
            City.edited = True

    def start(argv, console):
        City.started.append(argv)
        out = Path(argv[argv.index("--out") + 1])
        City.before.get(out.name, lambda: None)()
        file = argv[argv.index("--scenario") + 1] if "--scenario" in argv else None
        shutil.rmtree(out, ignore_errors=True)
        shutil.copytree(made, out)
        meta, failed = json.loads((out / "run.json").read_text()), out.name in City.fails
        if City.edited:
            as_it_is(meta, out, ProjectDecl.load(City.root, scenario=file))
        elif file is not None:
            shutil.copytree(Path(file).parent, out / "config" / "scenarios")
        meta |= {"name": out.name, "peak_gb": 0.5} | ({"status": "failed", "message": "no luck"} if failed else {})
        meta |= {"households": City.homes.get(out.name.rsplit("_", 1)[0], meta["households"])}
        if file is not None:
            walk = yaml.safe_load(Path(file).read_text()).get("constants", {}).get("walk_limit", 3)
            meta |= {"scenario": Path(file).stem, "scenario_file": file}
            (out / "outputs" / "travel" / "summaries" / "tour_count.csv").write_text(f"count\n{1000 + 100 * walk}\n")
        (out / "run.json").write_text(json.dumps(meta))
        return Ended(int(failed))

    City.started, City.fails, City.before, City.homes = [], set(), {}, {}
    monkeypatch.setattr(several_runs, "start", start)
    # not time's own: a thread of choicegraph's waits with it on Windows
    monkeypatch.setattr(several_runs, "time", SimpleNamespace(perf_counter=time.perf_counter, sleep=lambda s: None))
    return City()


@pytest.mark.slow
def test_a_study_makes_its_runs_and_says_what_moves_them(city, capsys):
    assert city.study() == 0
    out = capsys.readouterr().out
    assert "9 draws, for the project and for short: 20 runs" in out
    assert "walk_limit  3               from -50% to +50%" in out
    first, *others = city.started
    assert city.names()[:5] == ["base_000", "short_000", "base_001", "short_001", "base_002"] and len(others) == 19
    assert "--scenario" not in first and first[-1] == "save.state=true"
    for argv in others:
        assert argv[argv.index("--base") + 1] == str(city.folder / "runs" / "base_000")
        assert "save.state=false" in argv and "sample=30" in argv
    # what is left: base_000 whole, of the others what their results are read from
    assert (city.folder / "runs" / "base_000" / "state").is_dir()
    left = {p.name for p in (city.folder / "runs" / "short_004").iterdir()}
    assert left == {"run.json", "run.log", "steps.csv", "outputs", "numbers.parquet"}
    assert {p.name for p in (city.folder / "runs" / "short_004" / "outputs" / "travel").iterdir()} == {"summaries"}
    # what it says
    inputs = pl.read_csv(city.folder / "inputs.csv")
    assert inputs.columns == ["draw", "walk_limit", "bikes"] and inputs.row(0) == (0, 3.0, 12.0)
    tours = pl.read_csv(city.folder / "ranges" / "totals.csv").filter(row="tour_count")
    base, short, change = tours.iter_rows(named=True)
    walk = inputs["walk_limit"][1:]
    assert base["scenario"] == "base"
    assert [base["low"], base["high"]] == pytest.approx([1000 + 100 * walk.min(), 1000 + 100 * walk.max()], abs=0.05)
    assert (base["moved_by"], base["share"]) == ("walk_limit", pytest.approx(1, abs=0.01))
    assert short["low"] == pytest.approx(1000 + 100 * walk.min() / 3, abs=0.05)  # a percent of the scenario's own 1
    assert change["scenario"] == "short beside base" and change["high"] == pytest.approx(
        -200 * walk.min() / 3, abs=0.05
    )
    assert (
        "walk_limit 100%" in out and (city.folder / "report.html").read_text(encoding="utf-8").count("walk_limit") > 2
    )
    every = pl.read_parquet(city.folder / "values.parquet")
    assert every.select("scenario", "draw").unique().height == 20


def test_a_study_from_python_gives_its_tables(city, capsys):
    import choicegraph as cg

    done = cg.study(city.root, "limits", sample=30, at_once=2, options={"save.reasons": False})
    assert "--option sample=30" in " ".join(city.started[0]) and "--option save.reasons=False" in " ".join(
        city.started[0]
    )
    assert done.folder == city.folder and done.report.is_file()
    assert set(done.runs["status"]) == {"finished"} and done.runs.height == 20
    count = done.ranges["tour_count"].filter(scenario="base").row(0, named=True)
    assert count["project"] == done.values.filter(scenario="base", draw=0, table="tour_count")["number"][0]
    assert count["moved_by"] == "walk_limit" and "tour_count" in done.totals["row"].to_list()
    assert done.inputs.height == 10 and set(done.effects["input"]) == {"walk_limit", "bikes"}
    city.started.clear()
    city.fails |= {"base_010"}
    more = cg.study(city.root, "limits", runs=10, sample=30, at_once=2, options={"save.reasons": False})
    assert city.names() == ["base_010", "short_010"]  # the others are there
    assert more.runs.filter(status="failed").select("run", "message").rows() == [("base_010", "no luck")]
    assert cg.load_study(city.folder).runs.equals(more.runs)


def test_a_study_from_python_that_stops_or_is_refused(city, tmp_path):
    import choicegraph as cg

    city.fails |= {"base_000"}
    with pytest.raises(cg.ChoicegraphError, match="base_000, the project as it is, failed"):
        cg.study(city.root, "limits", sample=30)
    with pytest.raises(cg.SpecError, match="sample: .*a study takes text"):
        cg.study(city.root, "limits", sample=[1, 2])
    with pytest.raises(cg.SpecError, match="holds no study"):
        cg.load_study(tmp_path)


def test_a_scenario_is_beside_the_one_of_the_study_that_it_starts_from(city, capsys):
    """Draw by draw; and one line says when the other has other households."""
    for name, text in (
        ("future", "constants: {walk_limit: 6}"),
        ("policy", "extends: future\nconstants: {walk_limit: 2}"),
    ):
        (city.root / "scenarios" / f"{name}.yaml").write_text(f"{text}\n")
    city.edit("studies/limits.yaml", "runs: 9\nscenarios:\n- short", "runs: 2\nscenarios:\n- policy")
    assert city.study("--plan") == 0
    said = " ".join(capsys.readouterr().out.split())
    assert (
        "note: policy starts from future, which the study does not run, so its change holds that of future too" in said
    )
    city.edit("studies/limits.yaml", "- policy", "- future\n- policy")
    city.homes["future"] = city.homes["policy"] = 45
    assert city.study() == 0
    out = capsys.readouterr().out
    assert "which the study does not run" not in out
    assert re.findall(r"^(\w+ beside .+), same draws$", out, re.M) == ["future beside the base", "policy beside future"]
    says = "future has other households than the base, 45 instead of 30. Totals hold that difference"
    page = (city.folder / "report.html").read_text(encoding="utf-8")
    assert (
        out.count("other households than") == page.count("other households than") == 1 and says in out and says in page
    )
    assert json.loads((city.folder / "study.json").read_text())["starts_from"] == {"future": [], "policy": ["future"]}
    change = pl.read_csv(city.folder / "ranges" / "totals.csv").filter(
        row="tour_count", scenario="policy beside future"
    )
    limits = pl.read_csv(city.folder / "inputs.csv")["walk_limit"][1:] / 3  # each draw's, of the scenario's own
    assert change.select("low", "high").row(0) == pytest.approx((-400 * limits.max(), -400 * limits.min()), abs=0.05)


@pytest.mark.slow
def test_the_same_command_carries_on(city, capsys):
    city.fails |= {"short_002"}
    assert city.study("--runs", "2") == 1
    out = capsys.readouterr().out
    assert "1 of 6 runs failed and are left out; the same command tries them again:\n  short_002: no luck" in out
    assert study_runs.read(city.folder)["status"] == "failed"
    city.fails.clear()
    assert city.study("--runs", "2") == 0 and city.names() == ["short_002"]
    assert "5 of 6 runs are there already; 1 to go" in capsys.readouterr().out
    assert city.study("--runs", "2") == 0 and city.names() == []


@pytest.mark.slow
def test_more_or_fewer_draws(city, capsys):
    assert city.study("--runs", "1") == 0
    numbers = city.folder / "runs" / "short_001" / "numbers.parquet"
    numbers.write_bytes(numbers.read_bytes()[:-9])  # a damaged one is made again
    assert city.study("--runs", "2") == 0 and city.names() == ["short_001", "base_002", "short_002"]
    capsys.readouterr()
    assert city.study("--runs", "1") == 0 and city.names() == []  # the first draw of the 2
    assert "the one run gives" in capsys.readouterr().out
    assert city.study("--runs", "2", "--plan") == 0
    assert "nothing was run (--plan); 6 of 6 runs are there" in capsys.readouterr().out


@pytest.mark.slow
def test_the_app_is_told_which_runs_are_there_and_what_changed(city):
    limits = city.root / "studies" / "limits.yaml"
    limits.write_text(limits.read_text().replace("runs: 9", "runs: 2"))

    def asked(**more):
        form = {"things": ["study/limits"], "sample": "30", **more}
        return commands.plan(city.root, form)["studies"]["limits"], commands.asked(city.root, form)[0]

    told, command = asked()
    assert told == {"runs": 6, "kept": 0, "changed": ""} and command.count == 6 and not command.way
    city.fails |= {"short_002"}
    assert city.study() == 1
    told, command = asked(again=True)  # nothing changed, so only the run that failed is made
    assert told == {"runs": 6, "kept": 5, "changed": ""} and command.count == 1 and "--again" not in command.argv
    city.edit("constants.yaml", "walk_limit: 3", "walk_limit: 4")
    told, command = asked()
    assert told["runs"] == 6 and told["kept"] == 0 and "walk_limit" in told["changed"] and not command.way
    told, command = asked(again=True)
    assert command.typed == "choicegraph study limits --sample 30 --again" and command.way == ("limits",)
    assert command.again and command.count == 6 and command.changed == told["changed"]


@pytest.mark.slow
def test_an_edit_while_the_study_runs_stops_it(city, capsys):
    """A run of another project is never put beside the others, whether the draws change the edited file or not."""
    limits = city.root / "studies" / "limits.yaml"
    study = yaml.safe_load(limits.read_text())
    study["vary"]["coefficients"] = {"tour_mode": {"b_cost": {"sd": "10%"}}}
    limits.write_text(yaml.safe_dump(study, sort_keys=False))
    table = ("packages/travel/models/tour_mode.csv", "-0.35", "-0.3")
    city.before["short_001"] = lambda: city.edit(*table)
    assert city.study("--runs", "1") == 1
    assert (
        "the project was edited while the study ran (tour_mode.csv), so the study stops here" in capsys.readouterr().out
    )
    assert city.study("--runs", "1") == 2 and "coefficients changed: tour_mode.csv" in capsys.readouterr().err
    city.edit(table[0], table[2], table[1])
    made = city.folder / "runs" / "base_000" / "run.json"
    now = made.read_text()
    city.before["short_001"] = lambda: made.write_text(re.sub(r'(tour_mode.yaml": ")', r"\1x", now))
    assert city.study("--runs", "1") == 1 and "short_001" in city.names()
    assert "the project was edited while the study ran (tour_mode.yaml)" in capsys.readouterr().out
    made.write_text(now)
    city.before.clear()
    assert city.study("--runs", "1") == 0


@pytest.mark.parametrize(
    ("file", "old", "new", "said"),
    [
        ("project.yaml", "seed: 42", "seed: 43", "seed"),
        ("project.yaml", "households: 3000", "households: 500", "households"),
        ("packages/travel/models/summaries.yaml", "stat: count", "stat: count, where: period == 1", "the summaries"),
    ],
)
def test_an_edit_that_compare_has_a_line_of_its_own_for_stops_it_too(city, capsys, file, old, new, said):
    city.before["base_001"] = lambda: city.edit(file, old, new)
    assert city.study("--runs", "1") == 1
    assert f"base_001: the project was edited while the study ran ({said})" in capsys.readouterr().out
    city.before.clear()
    city.edit(file, new, old)
    assert city.study("--runs", "1") == 0 and set(city.names()) == {"base_001", "short_001"}


def test_a_step_that_is_gone_is_an_edit(city, capsys):
    assert city.study("--runs", "1") == 0
    made = city.folder / "runs" / "base_000" / "run.json"
    now = json.loads(made.read_text())
    now["state"]["reads"]["travel.parking"] = {}
    now["state"]["plan"]["steps"].append("travel.parking")
    made.write_text(json.dumps(now))
    capsys.readouterr()
    assert city.study("--runs", "2") == 2
    assert "  - the project: travel.parking is no longer a step of it" in capsys.readouterr().err


def test_a_run_starts_where_the_first_one_ended(city, capsys, monkeypatch):
    """With a loop or shadow prices the results of the project as it is are those of a run that starts like the others."""
    monkeypatch.setattr(study_plan, "starts_warm", lambda decl: True)
    assert city.study("--runs", "2") == 0
    assert city.names()[:3] == ["base_000", "base_again", "short_000"] and "7 runs" in capsys.readouterr().out
    assert yaml.safe_load((city.folder / "changes" / "base_again.yaml").read_text()).keys() == {"description"}
    first, again, *others = city.started  # the steps before a change come from the run that the results are beside
    assert all(argv[argv.index("--checkpoint") + 1] == "stages" for argv in (first, again))
    assert {argv[argv.index("--steps-from") + 1] for argv in others} == {again[again.index("--out") + 1]}
    totals = pl.read_csv(city.folder / "ranges" / "totals.csv").filter(row="tour_count")
    assert totals["project"].to_list() == [1300, 1100, -200]


def test_one_command_at_a_time(city, capsys):
    assert city.study("--runs", "1") == 0
    with lock_file(city.root / "runs" / ".limits.lock"):
        assert city.study("--runs", "2") == 2
    assert "is being written by another `choicegraph study limits`" in capsys.readouterr().err
    # a killed study leaves its runs going: this process is one
    name = city.folder / "runs" / "base_001"
    runs.put(name / "run.json", {**runs.read(name), "status": "running", **runs.process()})
    meta = study_runs.read(city.folder)
    meta["runs"]["base_001"]["status"] = "running"
    runs.put(city.folder / "study.json", meta)
    assert city.study("--runs", "2") == 2
    assert "that was killed are still going" in capsys.readouterr().err


@pytest.mark.slow
def test_a_study_that_was_killed_reads_the_run_that_had_finished(city):
    assert city.study("--runs", "2") == 0
    meta = study_runs.read(city.folder)
    for name in ("base_001", "base_002"):  # finished, and going, when the study was killed
        meta["runs"][name]["status"] = "running"
        (city.folder / "runs" / name / "numbers.parquet").unlink()
    runs.put(city.folder / "study.json", meta | {"status": "running", "pid": 2**22 + 1})
    going = city.folder / "runs" / "base_002" / "run.json"
    going.write_text(going.read_text().replace('"finished"', '"running"'))
    meta["runs"]["short_001"]["status"] = "running"  # read already, and its folder half thinned
    runs.put(city.folder / "study.json", meta | {"status": "running", "pid": 2**22 + 1})
    read, left = city.folder / "runs" / "short_001" / "numbers.parquet", city.folder / "runs" / "short_001" / "state"
    was = read.stat().st_mtime_ns
    left.mkdir()
    assert city.study("--runs", "2") == 0 and city.names() == ["base_002"]
    assert read.stat().st_mtime_ns == was and not left.exists()


@pytest.mark.slow
def test_a_study_that_was_killed_during_its_first_run_reads_that_run(city, capsys):
    assert city.study("--runs", "1") == 0
    meta = study_runs.read(city.folder)
    first = {**meta["runs"]["base_000"], "status": "running"}
    runs.put(city.folder / "study.json", meta | {"status": "running", "pid": 2**22 + 1, "runs": {"base_000": first}})
    (city.folder / "runs" / "base_000" / "numbers.parquet").unlink()
    assert city.study("--runs", "1") == 0 and city.names() == ["short_000", "base_001", "short_001"]


def test_a_study_that_was_killed_before_the_new_one_had_a_run_comes_back(city, capsys):
    assert city.study("--runs", "1") == 0
    first = study_runs.read(city.folder)
    city.folder.rename(city.root / "runs" / "limits.before")
    city.folder.mkdir()
    going = {"base_000": {**first["runs"]["base_000"], "status": "running"}}
    runs.put(city.folder / "study.json", first | {"status": "running", "pid": 2**22 + 1, "runs": going})
    capsys.readouterr()
    assert city.study("--runs", "1") == 0 and city.names() == []
    assert "limits is as it was" in capsys.readouterr().out and not (city.root / "runs" / "limits.before").exists()


@pytest.mark.slow
def test_a_study_json_that_cannot_be_read_is_not_replaced(city, capsys, monkeypatch):
    assert city.study("--runs", "1") == 0
    file = city.folder / "study.json"
    shutil.copytree(city.folder, before := city.root / "runs" / "limits.before")  # one that it replaces
    file.write_text(file.read_text()[:200])
    assert city.study("--runs", "1") == 2 and city.names() == []
    assert "study.json cannot be read, so its runs are not known" in capsys.readouterr().err
    assert before.is_dir() and (city.folder / "runs" / "short_001").is_dir()
    shutil.rmtree(before)
    file.write_text('{"status": "deleted"}')  # as one that was being removed
    monkeypatch.chdir(city.root)
    assert main(["study"]) == 0 and "0 runs finished" in capsys.readouterr().out
    assert city.study("--runs", "1") == 0 and len(city.names()) == 4


@pytest.mark.slow
def test_runs_of_another_project_are_not_mixed(city, capsys):
    assert city.study("--runs", "1") == 0
    models = "packages/travel/models/"
    for file, old, new, said in [
        ("studies/limits.yaml", "+50%", "+40%", "walk_limit: 3, from -50% to +50%, now 3, from -50% to +40%"),
        ("constants.yaml", "12", "11", "bikes: 12, from -5% to +5%, now 11, from -5% to +5%"),
        ("scenarios/short.yaml", "1", "1.5", "scenarios/short.yaml"),
        (models + "tour_mode.csv", "-0.35", "-0.3", "the project: coefficients changed: tour_mode.csv"),
        (models + "summaries.yaml", "stat: count", "stat: count, where: period == 1", "the project's summaries"),
        ("project.yaml", "seed: 42", "seed: 43", "seed: 42, now 43"),
    ]:
        city.edit(file, old, new)
        capsys.readouterr()
        assert city.study("--runs", "1") == 2 and city.names() == [], said
        err = capsys.readouterr().err
        assert "the 4 runs in" in err and "--again" in err and f"  - {said}" in err
        city.edit(file, new, old)
    assert city.study("--runs", "1", "--option", "firms=7") == 2 and city.names() == []
    assert "  - option firms: 2000, now 7" in capsys.readouterr().err
    assert city.study("--runs", "1", "--again", "--option", "firms=7") == 0 and len(city.names()) == 4
    assert [p.name for p in (city.root / "runs").iterdir() if p.is_dir()] == ["limits"]  # the one it replaced is gone


def test_a_study_whose_project_fails_as_it_is_stops_there(city, capsys):
    assert city.study("--runs", "1") == 0
    before = (city.folder / "study.json").read_text()
    city.fails |= {"base_000"}
    assert city.study("--runs", "3", "--again") == 1 and city.names() == ["base_000"]
    out = capsys.readouterr().out
    assert "base_000, the project as it is, failed, so the study stops here" in out
    assert "no run finished, so" in out and (city.folder / "study.json").read_text() == before


def test_a_study_whose_drawn_runs_all_fail_stops_and_keeps_the_finished_one(city, capsys):
    assert city.study("--runs", "1") == 0
    city.fails = {f"{s}_{k:03d}" for s in ("base", "short") for k in range(9)} - {"base_000"}
    type(city).fails = city.fails
    assert city.study("--runs", "3", "--again") == 1 and len(city.names()) < 6
    assert "drawn runs all failed, so the study stops here" in capsys.readouterr().out
    assert (city.root / "runs" / "limits.before").is_dir()  # the finished one is kept until this one has its runs


@pytest.mark.slow
def test_a_study_replaced_by_one_that_stops_is_kept_until_the_new_one_is_whole(city, capsys):
    kept = city.root / "runs" / "limits.before"
    assert city.study("--runs", "1") == 0
    first = study_runs.read(city.folder)["started"]

    def stop():
        raise KeyboardInterrupt

    city.before["base_001"] = stop
    assert city.study("--runs", "1", "--again") == 130
    city.before = {"short_001": stop}  # again: of the two that are there, the one with more runs is kept
    type(city).before = city.before
    assert city.study("--runs", "1", "--again") == 130 and study_runs.read(kept)["started"] == first
    out = capsys.readouterr().out
    assert "stopped; 3 of 4 runs are kept, and the same command without --again carries on from them" in out
    assert f"the study it replaces is kept in {kept}" in out and study_runs.read(kept)["started"] == first
    city.before.clear()
    assert city.study("--runs", "1") == 0 and city.names() == ["short_001"]
    assert not kept.exists()


@pytest.mark.slow
def test_draws_that_always_fail_do_not_stop_the_others_twice(city, capsys):
    city.fails |= {"short_000", "base_001", "short_001"}
    assert city.study("--runs", "3") == 1 and set(city.names()) >= city.fails
    assert "drawn runs all failed" in capsys.readouterr().out
    assert city.study("--runs", "3") == 1
    assert set(city.names()[-3:]) == city.fails and "3 of 8 runs failed" in capsys.readouterr().out


def test_what_a_study_refuses(city, capsys):
    city.edit("constants.yaml", "walk_limit: 3", "walk_limit: three")
    assert city.study() == 2
    city.edit("constants.yaml", "walk_limit: three", "walk_limit: 3")
    city.edit("packages/travel/models/tour_mode.yaml", "c.walk_limit", "c.walk_limits")
    capsys.readouterr()
    assert city.study() == 2 and "check found problems in the project, so nothing was run" in capsys.readouterr().err
    assert not city.folder.exists()
    city.folder.mkdir(parents=True)
    (city.folder / "run.json").write_text("{}")
    city.edit("packages/travel/models/tour_mode.yaml", "c.walk_limits", "c.walk_limit")
    assert city.study() == 2 and "holds a run, not the study limits" in capsys.readouterr().err
    assert city.study("--plan") == 2 and "holds a run, not the study limits" in capsys.readouterr().err
    limits = city.root / "studies" / "limits.yaml"
    limits.write_text(limits.read_text() + "  options: {firms: {values: [1000, 2000]}}\n")
    assert city.study("--option", "firms=7") == 2
    assert "--option firms: the study draws it for every run (studies/limits.yaml:" in capsys.readouterr().err
    assert city.study("--option", "firm=7") == 2 and "no such option" in capsys.readouterr().err


def test_the_other_commands_know_a_study(city, capsys):
    assert main(["study", "--sample", "30"]) == 2  # no project here
    assert city.study("--runs", "2") == 0
    root = str(city.root)
    capsys.readouterr()
    assert main(["list", root]) == 0
    assert "limits  study, 6 runs finished" in capsys.readouterr().out
    assert main(["run", root, "--name", "limits"]) == 2
    assert "holds the runs of the study limits" in capsys.readouterr().err
    assert main(["compare", "limits/short_001", root, "--base", "limits/base_001"]) == 0
    assert "short_001 beside base_001" in capsys.readouterr().out
    assert main(["status", "limits", root]) == 2 and "name one of them" in capsys.readouterr().err
    assert main(["status", "limits/short_009", root]) == 2
    assert "the study limits has no run short_009" in capsys.readouterr().err


@pytest.mark.slow
def test_a_whole_study_of_the_city(ran, tmp_path):
    """Real runs, each a process of its own, two at a time, of a project whose own runs keep checkpoints."""
    city = tmp_path / "city, tested"
    shutil.copytree(ran[0], city)
    project = city / "project.yaml"
    project.write_text(project.read_text().replace("save:\n", "save:\n  checkpoints: all\n"))
    assert main(["study", "limits", str(city), "--runs", "1", *SMALL]) == 0
    ranges = pl.read_csv(city / "runs" / "limits" / "ranges" / "tour_periods.csv")
    assert ranges.height and set(ranges["scenario"]) == {"base", "short", "short beside base"}
    metas = [runs.read(p) for p in (city / "runs" / "limits" / "runs").iterdir()]
    assert len(metas) == 4 and {m["seed"] for m in metas} == {42} and {m["status"] for m in metas} == {"finished"}
