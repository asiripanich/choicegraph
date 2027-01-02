"""`choicegraph ui` results: one saved run read from its folder."""

import json

import pytest

from choicegraph.cli import main
from choicegraph.core.check import graph
from choicegraph.core.status import status
from choicegraph.errors import SpecError
from choicegraph.ui.one_run_results import read_csv
from choicegraph.ui.project_view import Workspace
from citydata import copy_city, copy_loop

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


def test_codes_that_start_with_a_zero_are_shown_as_the_file_has_them(tmp_path):
    (tmp_path / "s.csv").write_text("county,late,count\n06075,0,3\n36001,0.5,0\n")
    assert read_csv(tmp_path / "s.csv")["rows"] == [["06075", 0, 3], ["36001", 0.5, 0]]


def test_one_run_has_its_steps_summaries_and_what_an_edit_made_stale(two):
    v = two.run("base")
    assert v["meta"]["status"] == "finished" and v["steps"][0]["name"] == "make_tours"
    assert "mode_share" in [s["name"] for s in v["summaries"]]
    assert [s["step"] for s in v["stale"] if s["own"]] == ["travel.tour_mode"]  # the coefficients changed after it ran
    assert two.run("dearer")["stale"] == []
    with pytest.raises(SpecError, match="no saved run"):
        two.run("nothing")


def test_a_run_is_compared_with_the_graph_of_its_own_flow_and_scenario(tmp_path, monkeypatch):
    """The app holds the project's graph, and makes none for a run that it is the graph of: that takes the most time."""
    root = copy_city(tmp_path / "city", "travel", "landuse")
    project = root / "project.yaml"
    flows = "run: {day: [travel], all: [travel, landuse]}"
    project.write_text(project.read_text().replace("run: [travel, landuse]", flows))
    (root / "scenarios").mkdir()
    (root / "scenarios/dear.yaml").write_text("coefficients: {tour_mode: dear.csv}\n")
    (root / "scenarios/dear.csv").write_text("name,value\nb_cost,-0.9\n")
    for name, how in {"day": [], "all": ["--flow", "all"], "dear": ["--scenario", "dear"]}.items():
        assert main(["run", str(root), "--name", name, *how, *OPT]) == 0
    csv = root / "packages/travel/models/tour_mode.csv"
    csv.write_text(csv.read_text().replace("b_cost,,-0.35,", "b_cost,,-0.7,"))
    now = {name: [s.to_json() for s in status(root / "runs" / name).stale] for name in ("day", "all", "dear")}
    assert "landuse.firm_location" in [s["step"] for s in now["all"]]  # a step that the flow of the app has not

    ws, made = Workspace(root), []
    ws.state()
    describe = graph.describe
    monkeypatch.setattr(graph, "describe", lambda *a, **k: made.append(k) or describe(*a, **k))
    assert ws.run("day")["stale"] == now["day"] and made == []
    assert ws.run("all")["stale"] == now["all"] and ws.run("dear")["stale"] == now["dear"]
    assert [(k["flow"], k["scenario"]) for k in made] == [("all", None), ("day", "dear")]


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
    assert rows["often"]["outcome"] == "finished" and rows["often"]["opens"] and rows["often/seed_42"]["opens"]
    assert rows["often"]["status"] == "2 seeds finished" and rows["often/seed_43"]["status"] == "finished"
    assert two.run("often/seed_43")["meta"]["seed"] == 43
    whole, each = two.run("often"), [two.run(f"often/seed_{k}") for k in (42, 43)]
    assert (whole["seeds"], whole["meta"]["status"], whole["summaries"]) == (2, "2 seeds finished", [])
    for step, *same in zip(whole["steps"], *(v["steps"] for v in each), strict=True):
        assert step["name"] == same[0]["name"] and step["peak_gb"] == max(s["peak_gb"] for s in same)
        assert step["seconds"] == pytest.approx(sum(s["seconds"] for s in same) / 2)
    assert whole["stale"] == each[0]["stale"]
    for name in ("often/seed_9", "often/base_000", "often/../base"):
        with pytest.raises(SpecError, match="no saved run"):
            two.run(name)
