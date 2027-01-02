"""What looks wrong in a finished run (core.saved.odd_results), from run folders written by hand."""

import json

import polars as pl

from choicegraph.chat import results
from choicegraph.cli import main
from choicegraph.core.saved import odd_results
from choicegraph.core.world.choice_log import LOOP_SCHEMA
from choicegraph.ui.compare_results import Dashboard
from choicegraph.ui.project_view import Workspace
from citydata import copy_loop


def run(folder, shadow=None, loops=(), **meta):
    """A finished run with these shadow price tables and loop rows."""
    (folder / "state" / "shadow_prices").mkdir(parents=True)
    (folder / "outputs").mkdir()
    (folder / "run.json").write_text(json.dumps({"status": "finished", **meta}), encoding="utf-8")
    for model, table in (shadow or {}).items():
        table.write_parquet(folder / "state" / "shadow_prices" / f"{model}.parquet")
    if loops:
        rows = [{"run": "r", "loop": "supply", "trips": 1.0, "skim_change": None, **row} for row in loops]
        pl.DataFrame(rows, schema=LOOP_SCHEMA).write_parquet(folder / "outputs" / "loop.parquet")
    return folder


def prices(modelled, target, method="simulation", balance="match"):
    """A shadow price table: segment -> people by zone, and the zones' targets."""
    rows = [
        (segment, zone, method, balance, float(t), float(m))
        for segment, people in modelled.items()
        for zone, (t, m) in enumerate(zip(target[segment], people, strict=True))
    ]
    columns = ["segment", "zone", "method", "balance", "target", "modelled"]
    return pl.DataFrame(rows, schema=columns, orient="row")


def test_crowded_zones(tmp_path):
    even = {"all": [10, 10, 10, 10, 10]}
    piled = prices({"all": [200, 25, 25, 25, 25]}, {"all": [10, 30, 30, 30, 30]})  # 200 in a zone for 23
    healthy = prices({"all": [60, 60, 60, 60, 60]}, even)
    few = prices({"all": [15, 0, 0, 0, 0]}, even)  # under 20 people is luck
    # two segments that share a supply fill it together, whether their targets are scaled to each or not
    shared = prices({"low": [100, 0], "high": [0, 900]}, {"low": [10, 90], "high": [90, 810]})
    (found,) = odd_results.findings(run(tmp_path / "a", {"school_location": piled}, households=10000))
    assert (found.code, found.step, found.numbers["share"]) == ("crowded", "school_location", 200 / 300)
    assert found.says.startswith("School location: 67% of those who chose are crowded")
    assert "than its 10,000" in found.do and "Expected demand" in found.do
    (found,) = odd_results.findings(
        run(tmp_path / "b", {"school_location": piled.with_columns(method=pl.lit("expected"))})
    )
    assert "Expected demand" not in found.do  # it uses that already
    fine = {"healthy": healthy, "few": few, "shared": shared, "cap": piled.with_columns(balance=pl.lit("ceiling"))}
    assert odd_results.findings(run(tmp_path / "c", fine)) == []
    assert odd_results.findings(run(tmp_path / "d", {"school_location": piled}, kept_prices=True)) == []


def test_a_loop_that_stopped_unsettled(tmp_path):
    def last(folder, **row):
        first = {"iteration": 1, "demand_change": None, "until": row["until"], "converged": False}
        return odd_results.findings(run(folder, loops=[first, {"iteration": 2, **row}]))

    (found,) = last(tmp_path / "a", demand_change=0.024, until=0.01, converged=False)
    assert (found.code, found.step) == ("unsettled", "supply")
    assert "after 2 passes" in found.says and "2.4%" in found.says and "under 1%" in found.says
    assert last(tmp_path / "b", demand_change=0.004, until=0.01, converged=True) == []
    assert last(tmp_path / "c", demand_change=0.024, until=None, converged=False) == []  # nothing to meet


def test_households_left_out_and_whose_findings(tmp_path):
    left = {"households": 3, "share": 0.0002}
    (found,) = odd_results.findings(run(tmp_path / "a", skipped=left))
    assert found.says.startswith("3 households were left out of the run (0.02%)")
    few = odd_results.findings(tmp_path / "a", few=20)[0].says  # no count, and no percentage that gives it away
    assert few == "A few households were left out of the run, as a choice of theirs had no available alternative."
    assert odd_results.findings(run(tmp_path / "b", skipped={"households": 0, "share": 0.0})) == []
    assert odd_results.findings(run(tmp_path / "c", skipped=left, status="failed")) == []
    # of a study, its own run of the project as it is; of several seeds, each finding once, at its worst
    study = tmp_path / "study"
    run(study / "runs" / "base_000", skipped=left)
    (study / "study.json").write_text("{}", encoding="utf-8")
    assert [f.numbers["households"] for f in odd_results.findings(study)] == [3]
    seeds = tmp_path / "seeds"
    for k, count in enumerate((3, 30)):
        run(seeds / f"seed_{k}", skipped={"households": count, "share": count / 1000})
    (seeds / "seeds.json").write_text(json.dumps({"seeds": [0, 1]}), encoding="utf-8")
    assert [f.numbers["households"] for f in odd_results.findings(seeds)] == [30]


def test_the_command_the_app_and_the_chat_say_it(tmp_path, capsys):
    root = copy_loop(tmp_path / "city", passes=2)  # the loop settles in its fifth
    for name in ("base", "again"):
        assert main(["run", str(root), "--name", name, "--option", "households=300", "--no-compile"]) == 0
        assert "warning: The loop demand_supply stopped after 2 passes" in capsys.readouterr().out
    assert main(["compare", "again", str(root), "--base", "base"]) == 0
    out = capsys.readouterr().out
    assert out.index("warning: base: The loop") < out.index("warning: again: The loop") < out.index("again beside base")
    ws = Workspace(root)
    assert ws.run("base")["found"][0]["says"].startswith("The loop demand_supply")
    assert ws.run("base")["found"][0]["open"] is None  # only a crowded model has a step to open
    told = results.told(Dashboard(ws), "again").text
    assert "choicegraph found\n- again: The loop" in told and told.index("choicegraph found") < told.index("Totals")
    assert "- base:" not in told  # a run of the project as it is stands alone
