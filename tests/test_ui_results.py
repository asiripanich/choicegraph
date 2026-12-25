"""`choicegraph ui` results: one saved run read from its folder."""

import json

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


@pytest.mark.slow  # a process for each seed
def test_a_run_of_several_seeds_lists_each_seeds_run(two):
    assert main(["run", str(two.root), "--name", "often", "--seeds", "2", *OPT]) == 0
    rows = {r["name"]: r for r in two.runs()["runs"]}
    assert [n for n in rows if n.startswith("often")] == ["often", "often/seed_42", "often/seed_43"]
    assert rows["often"]["status"] == "2 seeds finished" and rows["often/seed_43"]["status"] == "finished"
    assert two.run("often/seed_43")["meta"]["seed"] == 43
    for name in ("often/seed_9", "often", "often/../base"):
        with pytest.raises(SpecError, match="no saved run"):
            two.run(name)
