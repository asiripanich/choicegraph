"""choicegraph status RUN: which steps an edit made stale, from the hashes a saved run kept."""

import json

import pytest

import choicegraph
from choicegraph import cli
from choicegraph.core.status import status
from citydata import copy_city, copy_loop


@pytest.fixture()
def run(tmp_path):
    proj = copy_city(tmp_path / "city")
    p = choicegraph.open(proj, households=30)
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
    assert [s["step"] for s in out["stale"]] == ["tour_mode", "accessibility"]


def test_an_edited_coefficient_file_and_entities_are_seen(run):
    proj, folder = run
    csv = proj / "packages" / "travel" / "models" / "tour_mode.csv"
    csv.write_text(csv.read_text().replace("-1.5", "-1.6", 1))
    assert stale(proj, folder)["tour_mode"] == "coefficients changed: tour_mode.csv"
    csv.write_text(csv.read_text().replace("-1.6", "-1.5", 1))
    ent = proj / "packages" / "travel" / "entities.yaml"
    ent.write_text(ent.read_text() + "\n# edited\n")
    assert stale(proj, folder)["make_tours"].startswith("declarations changed")


def test_a_changed_setting_or_filter_makes_its_step_stale_and_is_named(tmp_path):
    proj = copy_loop(tmp_path / "city")
    package = proj / "packages" / "travel" / "package.yaml"
    text = package.read_text()
    p = choicegraph.open(proj, households=30)
    p.simulate()
    p.save(tmp_path / "run")
    folder = tmp_path / "run"
    package.write_text(text.replace("description: one work tour per worker", "description: other words"))
    assert stale(proj, folder) == {}  # words do not change what a step does
    package.write_text(text.replace("mode: tour_mode\n", "mode: tour_mode\n      expand: false\n"))
    got = status(folder, proj).stale
    assert [(s.step, s.reason) for s in got if s.own] == [
        ("od_matrices.demand", "setting changed: expand (true, now false)")
    ]


def test_a_copy_of_a_parents_file_is_stale_only_once_edited(tmp_path, capsys):
    """`choicegraph copy` moves where a step's files are read from; the step is as it was until the copy is edited."""
    copy_city(tmp_path / "city")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city\n")
    p = choicegraph.open(child, households=30)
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


def test_a_starter_that_moved_to_another_folder_is_the_same(tmp_path):
    """As when choicegraph is installed in another place: the same files, read from elsewhere."""
    parent = copy_city(tmp_path / "parent")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text(f"extends: {parent}\n")
    p = choicegraph.open(child, households=30)
    p.simulate()
    p.save(tmp_path / "run")
    parent.rename(tmp_path / "elsewhere")
    (child / "project.yaml").write_text(f"extends: {tmp_path / 'elsewhere'}\n")
    assert stale(child, tmp_path / "run") == {}


def test_a_changed_run_order_makes_every_step_from_there_stale(tmp_path):
    proj = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    p = choicegraph.open(proj, households=30)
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
    assert cli.main(["run", "--from", str(run), "--out", str(tmp_path / "early"), "-q"]) == 1
    out = capsys.readouterr().out
    assert "no checkpoint" in out and "--checkpoint all" in out


def test_a_finished_run_folder_holds_its_step_graph_page(run):
    _, folder = run
    assert "<html" in (folder / "graph.html").read_text(encoding="utf-8")[:2000].lower()


def test_trace_says_which_steps_write_and_read_a_column(tmp_path, capsys):
    proj = copy_city(tmp_path / "city")
    assert cli.main(["trace", str(proj), "tours.tour_mode"]) == 0
    out = capsys.readouterr().out
    assert "written by:\n  travel.make_tours (the whole table)\n  travel.tour_mode\n" in out
    assert "travel.accessibility" in out.split("read by:")[1]
    assert cli.main(["trace", str(proj), "tour.tour_mode"]) == 2
    assert "did you mean" in capsys.readouterr().err
