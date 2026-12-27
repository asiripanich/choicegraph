"""choicegraph status RUN: which steps an edit made stale, from the hashes a saved run kept."""

import json
from pathlib import Path

import pytest

import choicegraph
from choicegraph import cli
from choicegraph.core.choices.models import Models
from choicegraph.core.lint.graph import describe
from choicegraph.core.lint.trace import trace
from choicegraph.core.packages.depends import ALL
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.status import status
from citydata import CITY, copy_city

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture()
def run(tmp_path):
    proj = copy_city(tmp_path / "city")
    p = choicegraph.open(proj, options={"households": 30})
    p.simulate()
    p.save(tmp_path / "run")
    return proj, tmp_path / "run"


def stale(proj, run):
    return {s.step: s.reason for s in status(run, proj).stale}


def test_an_untouched_project_is_up_to_date(run, capsys):
    proj, folder = run
    assert stale(proj, folder) == {}
    assert cli.main(["status", str(folder)]) == 0
    assert "up to date" in capsys.readouterr().out


def test_an_edited_spec_makes_its_step_and_what_follows_stale(run, capsys):
    proj, folder = run
    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + "\n# edited\n")
    got = stale(proj, folder)
    assert got["tour_mode"] == "spec changed: tour_mode.yaml"
    assert "make_tours" not in got
    assert got["accessibility"] == "after tour_mode"
    assert cli.main(["status", str(folder), "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert [s["step"] for s in out["stale"]] == ["travel.tour_mode", "travel.accessibility"]


def test_an_edited_coefficient_file_and_entities_are_seen(run):
    proj, folder = run
    csv = proj / "packages" / "travel" / "models" / "tour_mode.csv"
    csv.write_text(csv.read_text().replace("-1.5", "-1.6", 1))
    assert stale(proj, folder)["tour_mode"] == "coefficients changed: tour_mode.csv"
    csv.write_text(csv.read_text().replace("-1.6", "-1.5", 1))
    ent = proj / "packages" / "travel" / "entities.yaml"
    ent.write_text(ent.read_text() + "\n# edited\n")
    assert stale(proj, folder)["make_tours"].startswith("declarations changed")


@pytest.mark.parametrize(
    "file, old, new, why",
    [
        ("project.yaml", "seed: 42", "seed: 7", "seed 42, now 7"),
        ("project.yaml", "seed: 42", "seed: 42\nmethod: monte_carlo", "method eet, now monte_carlo"),
        ("project.yaml", "firms: 2000", "firms: 100", "firms 2000, now 100"),
        ("project.yaml", "seed: 42", "seed: 42\nskip_failed_households: 3", "skip_failed_households none, now 3"),
        ("data.py", "import", "# edited\nimport", "data.py"),
    ],
)
def test_a_setting_of_the_whole_run_makes_every_step_stale(run, capsys, file, old, new, why):
    proj, folder = run
    edited = proj / file
    edited.write_text(edited.read_text().replace(old, new, 1))
    got = stale(proj, folder)
    assert len(got) == 3 and set(got.values()) == {f"changed for the whole run: {why}"}
    assert cli.main(["status", str(folder)]) == 1
    assert capsys.readouterr().out.splitlines()[1:] == [f"  every step  changed for the whole run: {why}"]


def test_what_the_command_gave_is_not_compared_with_the_projects_files(tmp_path):
    proj = copy_city(tmp_path / "city")
    opt = ["--option", "households=30", "--seed", "5", "-q"]
    assert cli.main(["run", str(proj), "--out", str(tmp_path / "run"), *opt]) == 0
    project = proj / "project.yaml"
    project.write_text(project.read_text().replace("seed: 42", "seed: 7").replace("households: 3000", "households: 9"))
    assert stale(proj, tmp_path / "run") == {}


def test_a_changed_setting_of_one_step_makes_it_stale(run):
    proj, folder = run
    project = proj / "project.yaml"
    project.write_text(project.read_text() + "steps: {tour_mode: {as: mode_2}}\n")
    assert stale(proj, folder)["tour_mode"] == "settings changed"


@pytest.mark.parametrize(
    "file, step, why",
    [
        ("packages/travel/models/tour_mode.yaml", "tour_mode", "spec changed: tour_mode.yaml"),
        ("packages/travel/models/tour_mode.csv", "tour_mode", "coefficients changed: tour_mode.csv"),
        # the module that the project read for its first step, and kept for the ones after it
        ("packages/travel/steps.py", "make_tours", "code changed: steps.py"),
        ("packages/travel/steps.py", "accessibility", "code changed: steps.py"),
        ("packages/travel/entities.yaml", "accessibility", "declarations changed: entities.yaml"),
    ],
)
def test_an_edit_made_while_the_run_goes_makes_the_step_that_ran_before_it_stale(tmp_path, file, step, why):
    proj = copy_city(tmp_path / "city")
    cg = choicegraph.open(proj, options={"households": 30})
    cg.run_until("accessibility")
    edited = proj / file
    text = edited.read_text()
    edited.write_text(text.replace("-1.5", "-1.6", 1) if file.endswith(".csv") else text + "\n# edited\n")
    cg.finish().save(tmp_path / "run")
    assert stale(proj, tmp_path / "run")[step] == why


def test_a_run_of_another_version_says_so_and_is_not_stale_for_it(run, capsys):
    proj, folder = run
    meta = json.loads((folder / "run.json").read_text())
    (folder / "run.json").write_text(json.dumps({**meta, "choicegraph": "0.0.9"}))
    assert cli.main(["status", str(folder)]) == 0
    assert "made with choicegraph 0.0.9; this is" in capsys.readouterr().out


def test_every_file_a_spec_names_is_one_of_its_steps_files():
    """Its table of probabilities, its alternatives, the specs it names and their own files."""
    decl = ProjectDecl.load(EXAMPLES / "mtc_small")
    models = Models(decl, decl.declarations(["activitysim"]))
    steps = {s.label: s for s in models.declarations.packages["activitysim"].steps}

    def files(label):
        return {f.name for f in steps[label].files(models)}

    assert "trip_scheduling_probs.csv" in files("trip_scheduling")
    assert "stop_frequency_alternatives.csv" in files("stop_frequency")
    more = {"non_mandatory_tour_frequency_extension_probs.csv", "non_mandatory_tour_frequency_alternatives.csv"}
    assert more <= files("non_mandatory_tour_frequency")
    destination = {"trip_destination_sample.yaml", "trip_mode_choice.yaml", "trip_mode_choice.csv"}
    assert destination <= files("trip_destination")


def test_a_copy_of_a_parents_file_is_stale_only_once_edited(tmp_path, capsys):
    """`choicegraph copy` moves where a step's files are read from; the step is as it was until the copy is edited."""
    copy_city(tmp_path / "city")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city\n")
    p = choicegraph.open(child, options={"households": 30})
    p.simulate()
    folder = tmp_path / "run"
    p.save(folder)
    assert cli.main(["copy", "tour_mode", "--project", str(child)]) == 0
    models = child / "packages" / "travel" / "models"
    assert (models / "tour_mode.yaml").is_file() and (models / "tour_mode.csv").is_file()
    assert stale(child, folder) == {}
    csv = models / "tour_mode.csv"
    csv.write_text(csv.read_text().replace("-1.5", "-1.6", 1))
    assert stale(child, folder)["tour_mode"] == "coefficients changed: tour_mode.csv"
    (models / "tour_mode.yaml").write_text((models / "tour_mode.yaml").read_text() + "\n# edited\n")
    assert stale(child, folder)["tour_mode"] == "spec changed: tour_mode.yaml"


def test_a_changed_run_order_makes_every_step_from_there_stale(tmp_path):
    proj = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    p = choicegraph.open(proj, options={"households": 30})
    p.simulate()
    p.save(tmp_path / "run")
    folder = tmp_path / "run"
    text = (proj / "project.yaml").read_text()
    (proj / "project.yaml").write_text(
        text.replace("run: [travel, landuse, housing]", "run: [travel, housing, landuse]")
    )
    got = stale(proj, folder)
    assert "make_tours" not in got and "tour_mode" not in got
    first = status(folder, proj).stale[0]
    assert first.own and first.reason == "run order changed here"
    assert all(r.startswith("after ") for s, r in got.items() if s != first.step)


def test_run_from_a_run_starts_at_the_latest_checkpoint_before_the_first_stale_step(tmp_path, capsys):
    proj = copy_city(tmp_path / "city")
    run = tmp_path / "run"
    opt = ["--option", "households=30", "-q"]
    assert cli.main(["run", str(proj), "--out", str(run), "--checkpoint", "all", *opt]) == 0
    capsys.readouterr()

    assert cli.main(["run", "--from", str(run), "--out", str(tmp_path / "same"), "-q"]) == 0
    assert "nothing to rerun" in capsys.readouterr().out
    assert not (tmp_path / "same").exists()

    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + "\n# edited\n")
    assert cli.main(["run", "--from", str(run), "--out", str(tmp_path / "again"), "-q"]) == 0
    out = capsys.readouterr().out
    assert "latest checkpoint before tour_mode" in out and "make_tours" in out
    assert (tmp_path / "again" / "run.json").exists()

    steps = proj / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + "\n# edited\n")
    assert cli.main(["run", "--from", str(run), "--out", str(tmp_path / "early"), "-q"]) == 2
    out = capsys.readouterr().err
    assert "no checkpoint" in out and "--checkpoint all" in out


def test_a_finished_run_folder_holds_its_step_graph_page(run):
    _, folder = run
    assert "<html" in (folder / "graph.html").read_text(encoding="utf-8")[:2000].lower()


def test_trace_says_which_steps_write_and_read_a_column(tmp_path, capsys, monkeypatch):
    proj = copy_city(tmp_path / "city")
    assert cli.main(["trace", "tours.tour_mode", str(proj)]) == 0
    out = capsys.readouterr().out
    assert "written by:\n  travel.make_tours (the whole table)\n  travel.tour_mode\n" in out
    assert "travel.accessibility" in out.split("read by:")[1]
    for wrong in ("tour.tour_mode", "tours.tour_mod"):  # a step that takes the whole table does not make it a column
        assert cli.main(["trace", wrong, str(proj)]) == 2
        assert "did you mean tours.tour_mode" in capsys.readouterr().err
    assert cli.main(["trace", str(proj), "tours.tour_mode"]) == 2
    assert f"choicegraph trace tours.tour_mode {proj}" in capsys.readouterr().err
    monkeypatch.chdir(proj)
    assert cli.main(["trace", "tours.tour_mode", "--json"]) == 0
    assert [use["step"] for use in json.loads(capsys.readouterr().out)["written"]] == [
        "travel.make_tours",
        "travel.tour_mode",
    ]


def test_trace_tells_a_column_that_a_step_names_from_one_it_meets_in_the_whole_table():
    """firm_location's spec names columns of buildings, and its then: function reads the whole table."""
    g, decl = describe(CITY), ProjectDecl.load(CITY).declarations()
    for t in g.touched:  # the whole table first: the order of a set is another in each process
        t.reads = sorted(t.reads, key=lambda pair: pair[1] != ALL)

    def whole(column: str) -> bool:
        return next(u.whole for u in trace(g, f"buildings.{column}", decl).read if u.step == "landuse.firm_location")

    columns = ("price", "use", "vacant_floorspace", "zone", "floorspace")
    assert [c for c in columns if whole(c)] == ["floorspace"]


def _fails(proj):
    steps = proj / "packages" / "travel" / "steps.py"
    good = steps.read_text()
    steps.write_text(
        good.replace("def accessibility(step):", "def accessibility(step):\n    raise RuntimeError('oops')")
    )
    return steps, good


def test_a_run_that_failed_is_compared_by_its_latest_checkpoint(tmp_path, capsys):
    proj = copy_city(tmp_path / "city")
    steps, good = _fails(proj)
    opt = ["--option", "households=30", "-q", "--no-compile"]
    assert cli.main(["run", str(proj), "--name", "a", "--checkpoint", "all", *opt]) == 1
    capsys.readouterr()
    failed = proj / "runs" / "a"
    assert stale(proj, failed) == {"accessibility": "did not run"}
    assert cli.main(["status", str(failed)]) == 1
    assert "the run did not finish; this is its latest checkpoint, " in capsys.readouterr().out
    steps.write_text(good)  # mended: the steps that ran are of a file that changed
    assert set(stale(proj, failed)) == {"make_tours", "accessibility", "tour_mode"}


def test_a_run_that_failed_without_a_checkpoint_says_what_to_do(tmp_path, capsys):
    proj = copy_city(tmp_path / "city")
    _fails(proj)
    assert cli.main(["run", str(proj), "--name", "a", "--option", "households=30", "-q", "--no-compile"]) == 1
    capsys.readouterr()
    assert cli.main(["status", str(proj / "runs" / "a")]) == 2
    assert "this run failed and has no checkpoint" in capsys.readouterr().err
