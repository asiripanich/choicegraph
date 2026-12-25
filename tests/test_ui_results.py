"""`choicegraph ui` results: one saved run read from its folder, and two side by side as `choicegraph compare`."""

import json
import shutil

import pytest

from choicegraph.cli import main
from choicegraph.errors import SpecError
from choicegraph.ui.results import read_csv
from choicegraph.ui.workspace import Workspace
from citydata import copy_loop

OPT = ["--option", "households=300", "-q", "--no-compile"]


@pytest.fixture(scope="module")
def two(tmp_path_factory):
    root = copy_loop(tmp_path_factory.mktemp("results") / "city")
    assert main(["run", str(root), "--name", "base", *OPT]) == 0
    csv = root / "packages" / "travel" / "models" / "tour_mode.csv"
    csv.write_text(csv.read_text().replace("b_cost,,-0.35,", "b_cost,,-0.7,"))
    assert main(["run", str(root), "--name", "dearer", *OPT]) == 0
    return Workspace(root)


def test_a_summary_csv_keeps_inf_as_text_so_the_page_gets_json(tmp_path):
    (tmp_path / "s.csv").write_text("lo,hi,count\n0,50000.0,3\n150000.0,inf,1\n")
    got = read_csv(tmp_path / "s.csv")
    assert got["rows"] == [[0, 50000.0, 3], [150000.0, "inf", 1]]
    json.dumps(got, allow_nan=False)


def test_one_run_has_its_steps_summaries_and_what_an_edit_made_stale(two):
    v = two.run("base")
    assert v["meta"]["status"] == "finished" and v["steps"][0]["name"] == "make_tours"
    assert "mode_share" in [s["name"] for s in v["summaries"]]
    assert [s["step"] for s in v["stale"] if s["own"]] == ["travel.tour_mode"]  # the coefficients changed after it ran
    assert two.run("dearer")["stale"] == []
    with pytest.raises(SpecError, match="no saved run"):
        two.run("nothing")


def test_two_runs_side_by_side_rank_the_summaries_that_moved_first(two):
    v = two.compare("base", "dearer")
    assert v["summaries"][0]["moved"] is not None and v["summaries"][0]["name"].startswith("mode_share")
    assert "runs" in v["tables"] and v["saved"] is None
    json.dumps(v, allow_nan=False)
    assert two.compare("base", "dearer", save=True)["saved"] == "runs/dearer/compare"


def test_runs_with_different_seeds_are_compared_only_when_asked_anyway(two):
    project = two.root / "project.yaml"
    was = project.read_text()
    project.write_text(was.replace("seed: 42", "seed: 8"))
    assert main(["run", str(two.root), "--name", "reseeded", *OPT]) == 0
    project.write_text(was)
    v = two.compare("base", "reseeded")
    assert "seed 8" in v["refused"] and "--anyway" not in v["refused"] and "summaries" not in v
    v = two.compare("base", "reseeded", anyway=True)
    assert v["anyway"] and "seed 8" in v["told"][0] and v["summaries"]


def test_an_edit_between_two_runs_is_told_apart_from_other_differences(two):
    v = two.compare("base", "dearer")
    assert "tour_mode.csv" in v["edited"] and v["told"] == []


def test_a_run_that_was_killed_can_be_opened(two):
    folder = two.root / "runs" / "killed"
    folder.mkdir()
    meta = {"status": "running", "pid": 2**22 + 12, "started": "2026-01-01T00:00:00+00:00"}
    (folder / "run.json").write_text(json.dumps(meta))
    lines = [
        {"event": e, "package": "travel", "step": 1, "name": "make_tours", "seconds": 1.5} for e in ("start", "end")
    ]
    lines.append({"event": "start", "package": "travel", "step": 2, "name": "tour_mode"})
    (folder / "progress.jsonl").write_text("\n".join(map(json.dumps, lines)))
    row = {r["name"]: r for r in two.runs()["runs"]}["killed"]
    assert (row["status"], row["outcome"], row["opens"]) == ("stopped", "stopped", True)
    v = two.run("killed")
    assert v["meta"]["status"] == "stopped" and [s["status"] for s in v["steps"]] == ["done", "stopped"]


@pytest.mark.slow  # a process for each seed
def test_a_run_of_several_seeds_lists_each_seeds_run(two):
    assert main(["run", str(two.root), "--name", "often", "--seeds", "2", *OPT]) == 0
    rows = {r["name"]: r for r in two.runs()["runs"]}
    assert [n for n in rows if n.startswith("often")] == ["often", "often/seed_42", "often/seed_43"]
    assert (rows["often"]["outcome"], rows["often"]["opens"]) == ("finished", False) and rows["often/seed_42"]["opens"]
    assert rows["often"]["status"] == "2 seeds finished" and rows["often/seed_43"]["status"] == "finished"
    assert two.run("often/seed_43")["meta"]["seed"] == 43
    v = two.compare("often/seed_42", "often/seed_43", anyway=True)
    assert (v["base"], v["scenario"]) == ("often/seed_42", "often/seed_43") and v["summaries"][0]["moved"]
    for name in ("often/seed_9", "often", "often/../base"):
        with pytest.raises(SpecError, match="no saved run"):
            two.run(name)


def test_a_comparison_is_saved_with_the_run_when_runs_are_kept_outside_the_project(two, tmp_path):
    shutil.copytree(two.root / "runs", tmp_path / "kept")
    local = two.root / "local.yaml"
    local.write_text(f"runs_dir: {tmp_path / 'kept'}\n")
    try:
        assert two.compare("base", "dearer", save=True)["saved"] == str(tmp_path / "kept" / "dearer" / "compare")
    finally:
        local.unlink()
