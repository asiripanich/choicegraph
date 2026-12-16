"""choicegraph status RUN: which steps an edit made stale, from the hashes a saved run kept."""

import json

import pytest

import choicegraph
from choicegraph import cli
from choicegraph.core.status import status
from citydata import copy_city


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
