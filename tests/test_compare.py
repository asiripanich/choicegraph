"""choicegraph compare: a scenario's saved run beside its base run (core.compare, core.compare_many)."""

import json
import shutil
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core import compare_printout
from choicegraph.core.compare import Comparison
from choicegraph.core.compare_many import Compared, compare_many
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.reporting.colour import bare
from choicegraph.core.saved.compare_two_runs import edited_between, mean_of, side_by_side, types_in_all
from choicegraph.core.saved.results import Results, key_columns
from choicegraph.errors import SpecError
from choicegraph.omx import write_omx
from citydata import Ended, copy_city

OPT = ["--option", "households=30", "-q", "--no-compile"]


def lines(found: Compared) -> list[str]:
    """What is printed, without its colours."""
    return [bare(line) for line in compare_printout.lines(found)]


def shown(city: Path, run: str = "short_walks", base: str = "base") -> Compared:
    """What `choicegraph compare RUN --base BASE` has to print."""
    return compare_many(Board(city, models=False), base, [run])


def compare(city: Path, run: str = "short_walks", base: str = "base") -> Comparison:
    """The tables it writes."""
    return shown(city, run, base).each[run]


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    """The test city run as it is (runs/base) and with walking made rare (runs/short_walks)."""
    proj = copy_city(tmp_path_factory.mktemp("two_runs") / "city")
    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text().replace("od.dist <= 3", "od.dist <= c.walk_limit"))
    (proj / "constants.yaml").write_text("walk_limit: 3\n")
    (proj / "scenarios").mkdir()
    (proj / "scenarios" / "short_walks.yaml").write_text(yaml.safe_dump({"constants": {"walk_limit": 0.5}}))
    assert main(["run", str(proj), *OPT]) == 0
    assert main(["run", str(proj), "--scenario", "short_walks", *OPT]) == 0
    return proj


@pytest.fixture()
def city(two_runs, tmp_path):
    """A copy of the project and its two runs: a saved run does not know the folder it is in."""
    return shutil.copytree(two_runs, tmp_path / "city")


def test_compare_puts_every_summary_beside_the_base(city, capsys):
    capsys.readouterr()
    assert main(["compare", "short_walks", str(city)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("short_walks beside base") and "peak memory (GB)" in out
    folder = city / "runs" / "short_walks" / "compare"
    assert json.loads((folder / "compare.json").read_text()) == {
        "base": "base",
        "scenario": "short_walks",
        "left_out_households": {"base": 0, "short_walks": 0},
        "told_differently": [],
        "ranges": {
            "of": "chance alone: other random numbers, and other households like these",
            "worked_out_from": "its households",
            "without": [],
            "for_coefficients_and_inputs": "choicegraph study",
        },
    }
    periods = pl.read_csv(folder / "summaries" / "tour_periods.csv")
    assert periods.columns == [
        "purpose", "period", "count_base", "count_scenario", "count_change",
        "share_base", "share_scenario", "share_change", "share_low", "share_high",
    ]  # fmt: skip
    base = pl.read_csv(city / "runs" / "base" / "outputs" / "travel" / "summaries" / "tour_periods.csv")
    assert periods["count_base"].sum() == base["count"].sum()
    assert (periods["count_scenario"] - periods["count_base"] == periods["count_change"]).all()
    runs = pl.read_csv(folder / "runs.csv")
    assert runs["measure"].to_list()[:2] == ["seconds", "peak memory (GB)"]
    assert sorted(p.name for p in (folder / "summaries").iterdir()) == [
        "household_income.csv", "tour_count.csv", "tour_periods.csv",
    ]  # fmt: skip


def test_households_either_run_skipped_are_left_out_of_both(city, capsys):
    scen = city / "runs" / "short_walks"
    households = pl.read_csv(city / "runs" / "base" / "outputs" / "travel" / "summaries" / "household_income.csv")
    one = int(pl.read_parquet(next((scen / "state").rglob("households*.parquet")))["hh_id"][0])
    skipped = pl.DataFrame({"household": [one], "model": ["tour_mode"]}, schema_overrides={"household": pl.Int64})
    skipped.write_parquet(scen / "outputs" / "skipped_households.parquet")
    capsys.readouterr()
    assert main(["compare", "short_walks", str(city)]) == 0
    said = " ".join(capsys.readouterr().out.split())
    assert "the households that a run skipped are left out of all (1 by short_walks), but for the trips" in said
    income = pl.read_csv(scen / "compare" / "summaries" / "household_income.csv")
    assert income["count_base"].sum() == households["count"].sum() - 1  # the base's own summaries, without it
    assert income["count_scenario"].sum() == households["count"].sum() - 1


def test_trip_matrices_and_road_volumes_are_added_up(city):
    for name, scale in (("base", 1.0), ("short_walks", 2.0)):
        out = city / "runs" / name / "outputs" / "roads"
        out.mkdir()
        write_omx(out / "trips_am.omx", np.array([1, 2]), [("car", np.full((2, 2), scale))])
        pl.DataFrame(
            {
                "link_id": [1, 2],
                "period": ["AM", "PM"],
                "time": [6.0, 30.0],
                "volume": [10.0 * scale, 2.0],
                "distance": [1.5, 4.0],
            }  # fmt: skip
        ).write_parquet(out / "links.parquet")
    roads = Results.of(city / "runs" / "base", "this test").roads
    assert roads.filter(pl.col("period") == "all").rows() == [
        ("all", "vehicle_distance", 23.0),
        ("all", "vehicle_hours", 2.0),
    ]
    result = compare(city)
    assert result.trips.row(0) == ("roads/trips_am.omx", "car", 4.0, 8.0, 4.0)
    am = result.roads.filter(pl.col("period") == "AM")
    assert am["measure"].to_list() == ["vehicle_distance", "vehicle_hours"] and am["change"].to_list() == [15.0, 1.0]
    assert any(line.startswith("vehicle distance") and "+15 (+65.2%)" in line for line in lines(shown(city)))


def test_transit_riders_are_added_up(city):
    for name, scale in (("base", 1.0), ("short_walks", 3.0)):
        out = city / "runs" / name / "outputs" / "transit"
        out.mkdir()
        pl.DataFrame(
            {
                "segment_id": [1, 2, 1],
                "line": ["A", "A", "A"],
                "type": ["local", "local", "local"],
                "period": ["AM", "AM", "PM"],
                "minutes": [6.0, 3.0, 6.0],
                "distance": [1.0, 0.5, 1.0],
                "boardings": [10.0 * scale, 0.0, 4.0],
                "load": [10.0 * scale, 10.0 * scale, 4.0],
            }  # fmt: skip
        ).write_parquet(out / "transit.parquet")
    riders = Results.of(city / "runs" / "base", "this test").transit
    assert riders.filter((pl.col("period") == "all") & (pl.col("type") == "all")).rows() == [
        ("all", "all", "boardings", 14.0),
        ("all", "all", "passenger_hours", 1.9),  # (10 x 6 + 10 x 3 + 4 x 6) / 60
        ("all", "all", "passenger_distance", 19.0),
    ]
    result = compare(city)
    am = result.transit.filter((pl.col("period") == "AM") & (pl.col("type") == "local"))
    assert am["measure"].to_list() == ["boardings", "passenger_hours", "passenger_distance"]
    assert am["change"].to_list() == pytest.approx([20.0, 3.0, 30.0])
    assert any(line.startswith("transit boardings") and "+20 (+142.9%)" in line for line in lines(shown(city)))


def test_rows_only_one_run_has_count_zero_and_rows_without_keys_match_in_order():
    base = pl.DataFrame({"mode": ["car", "walk"], "count": [3.0, 1.0]})
    scen = pl.DataFrame({"mode": ["car", "bike"], "count": [2.0, 2.0]})
    out = side_by_side(base, scen, ["mode"])
    assert out.rows() == [("bike", 0.0, 2.0, 2.0), ("car", 3.0, 2.0, -1.0), ("walk", 1.0, 0.0, -1.0)]
    assert side_by_side(base, scen, ["mode"], zero=False)["count_scenario"].to_list() == [2.0, 2.0, None]
    total = side_by_side(pl.DataFrame({"count": [4.0]}), pl.DataFrame({"count": [5.0]}), [])
    assert total.rows() == [(4.0, 5.0, 1.0)]


def _periods(run: Path, labels: Sequence[str], counts: Sequence[int]) -> None:
    """Write the shares of a run's work tours by period, as a run does."""
    rows = "".join(f"work,{label},{n},{n / 100}\n" for label, n in zip(labels, counts, strict=True))
    (run / "outputs" / "travel" / "summaries" / "tour_periods.csv").write_text(f"purpose,period,count,share\n{rows}")


# the labels as the runs write them, the last in one of the runs alone, and as compare names them
LABELS = {
    "text": (["0", "1", "2+"], ["0", "1", "2+"]),
    "leading and trailing zeros": (["0.50", "05", "75+"], ["0.5", "5", "75+"]),
    "true and false": (["false", "true", "unknown"], ["False", "True", "unknown"]),
    "fractions": (["1", "2", "2.5"], [1, 2, 2.5]),
}


@pytest.mark.parametrize(("labels", "named"), LABELS.values(), ids=LABELS.keys())
def test_labels_name_the_same_rows_though_one_run_has_one_more(city, labels, named):
    """A CSV column of 0 and 1 is read as whole numbers, beside a 2+ as text, and beside a 2.5 as fractions."""
    few, more = (labels[:2], [65, 35]), (labels, [60, 36, 4])
    for sides, change in (((few, more), [-5.0, 1.0, 4.0]), ((more, few), [5.0, -1.0, -4.0])):
        for run, (own, counts) in zip(("base", "short_walks"), sides, strict=True):
            _periods(city / "runs" / run, own, counts)
        found = shown(city)
        table = found.each["short_walks"].summaries["tour_periods"]
        assert (table["period"].to_list(), table["count_change"].to_list()) == (named, change)
        printed = [line.split() for line in lines(found) if line.startswith("  work, ")]
        assert [(line[1], line[-2]) for line in printed] == [(str(k), f"{c:+.1f}") for k, c in zip(named, change)]


@pytest.mark.parametrize("kind", ["leading and trailing zeros", "fractions"])
def test_labels_name_the_same_rows_in_every_seed(city, kind):
    """Only the scenario's second seed has the last label, so the first pair's tables hold none of it."""
    from choicegraph.core.saved import seeds

    labels, named = LABELS[kind]
    for name, once in (("many", "base"), ("other", "short_walks")):
        record = seeds.Record(city / "runs" / name, city, name, None, [42, 43])
        for seed in (42, 43):
            run = shutil.copytree(city / "runs" / once, city / "runs" / name / f"seed_{seed}")
            meta = json.loads((run / "run.json").read_text())
            (run / "run.json").write_text(json.dumps({**meta, "seed": seed}))
            _periods(run, labels[:2], [65, 35])
            record.add(seed, "finished")
    _periods(run, labels, [60, 36, 4])
    found = shown(city, "other", "many")
    table = found.each["other"].summaries["tour_periods"].select("period", "count_base", "count_scenario")
    assert table.rows() == list(zip(named, [65, 35, 0], [62.5, 35.5, 2], strict=True))
    printed = [line.split()[1:4] for line in lines(found) if line.startswith("  work, ")]
    assert printed == [[str(k), f"{a:.1f}%", f"{b:.1f}%"] for k, (_, a, b) in zip(named, table.rows())]


def test_a_summary_without_rows_in_one_run_stands_beside_the_others(city):
    """Its CSV has a header alone, of which every column is read as text."""
    for sides in (("base", "short_walks"), ("short_walks", "base")):
        for run, counts in zip(sides, ([65, 35], []), strict=True):
            _periods(city / "runs" / run, ["0", "1"][: len(counts)], counts)
        found = shown(city)
        table = found.each["short_walks"].summaries["tour_periods"]
        assert table["period"].to_list() == [0, 1] and table["count_change"].abs().to_list() == [65, 35]
        assert f"nobody is in the rows of tour_periods in {sides[1]}" in lines(found)


def test_a_share_within_a_group_that_nobody_is_in_is_empty_and_the_counts_are_0(city):
    """tour_periods shares out each purpose: nobody makes a leisure tour in short_walks."""
    head = "purpose,period,count,share\n"
    work = "work,AM,60,0.6\nwork,PM,40,0.4\n"
    of = {"base": f"{head}leisure,AM,2,1.0\n{work}", "short_walks": f"{head}work,AM,100,1.0\n"}
    for run, csv in of.items():
        (city / "runs" / run / "outputs" / "travel" / "summaries" / "tour_periods.csv").write_text(csv)
    found = shown(city)
    table = found.each["short_walks"].summaries["tour_periods"]
    share = ["share_base", "share_scenario", "share_change"]
    assert table.select("purpose", "period", "count_scenario", "count_change").rows() == [
        ("leisure", "AM", 0, -2), ("work", "AM", 100, 40), ("work", "PM", 0, -40),
    ]  # fmt: skip
    assert table.select(share).rows() == [(1, None, None), (0.6, 1, 0.4), (0.4, 0, -0.4)]
    printed = {line[:13].strip(): line[13:].split() for line in lines(found)}
    assert printed["leisure, AM"] == ["100.0%", "-", "-"]
    panel = found.view.panels["tour_periods"]
    assert panel["alternatives"][0]["values"] == {"": 1, "short_walks": None}
    assert panel["biggest"]["short_walks"]["label"].startswith("work")


def test_the_mean_over_seeds_leaves_out_the_seeds_that_have_nobody_in_the_group():
    keys, schema = ["purpose", "period"], ["purpose", "period", "count", "share"]
    both = pl.DataFrame(
        [("work", "AM", 6.0, 0.6), ("work", "PM", 4.0, 0.4), ("leisure", "AM", 2.0, 1.0)], schema, orient="row"
    )
    work = pl.DataFrame([("work", "AM", 8.0, 1.0)], schema, orient="row")
    pairs = [side_by_side(a, b, keys, within=["purpose"]) for a, b in ((both, both), (both, work), (work, work))]
    mean = {
        row[:2]: row[2:]
        for row in mean_of(pairs, zero=True, within=["purpose"]).drop("^count_.*$", "^.*_(low|high)$").rows()
    }
    assert mean["leisure", "AM"] == (1, 1, 0)  # the first seed alone has it on both sides
    assert mean["work", "PM"] == pytest.approx((0.8 / 3, 0.4 / 3, -0.4 / 3))


def test_the_type_a_column_takes_in_every_run():
    fares = pl.DataFrame({"fare": [1.0, 2.5], "count": [5, 6]})
    zones = pl.DataFrame({"fare": ["1.0", "2.5", "free"], "count": [4, 6, 3]})
    assert types_in_all([fares, fares]) == types_in_all([zones, zones]) == {}  # as each has them: "1.0" stays that
    assert types_in_all([fares, zones]) == {"fare": pl.String}
    empty = zones.with_columns(
        pl.lit(None, pl.String).alias(c) for c in zones.columns
    )  # as a CSV's empty column is read
    assert (
        types_in_all([fares, empty]) == types_in_all([empty.clear(), fares]) == {"fare": pl.Float64, "count": pl.Int64}
    )


def test_the_rows_of_a_python_summary_are_named_by_text_and_the_numbers_that_tell_them_apart():
    zones = pl.DataFrame({"mode": ["car", "car"], "zone": [1, 2], "trips": [5, 6], "count": [1, 2]})
    assert key_columns(None, zones) == ["mode", "zone"]
    assert key_columns(None, zones.drop("mode")) == ["zone"]
    assert key_columns(None, pl.DataFrame({"trips": [5], "miles": [2.5]})) == []  # one row of two values
    assert key_columns(None, pl.DataFrame({"mode": ["car", "car"], "count": [1, 2]})) == []


def test_a_run_given_as_a_folder_is_compared_from_anywhere(city, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)  # in no project
    assert main(["compare", str(city / "runs" / "short_walks")]) == 0
    assert "short_walks beside base" in capsys.readouterr().out
    assert main(["compare", "short_walks"]) == 2
    assert "short_walks is no folder, and there is no project.yaml" in capsys.readouterr().err
    runs = city / "runs"
    for a, b in (("short_walks", "base"), (runs / "short_walks", runs / "base")):
        for where in (city, tmp_path) if Path(a).is_absolute() else (city,):
            monkeypatch.chdir(where)
            capsys.readouterr()
            assert main(["compare", str(a), str(b)]) == 2  # the second would be read as the project
            assert f"to compare two runs, use choicegraph compare {a} --base {b}" in capsys.readouterr().err


def test_compare_needs_a_finished_base(city, capsys):
    meta = city / "runs" / "base" / "run.json"
    meta.write_text(meta.read_text().replace('"status": "finished"', '"status": "failed"'))
    with pytest.raises(SpecError, match="the run is failed; compare reads finished runs"):
        compare(city)
    assert main(["compare", "short_walks", str(city), "--base", "short_walks"]) == 2
    assert "give --base another run" in capsys.readouterr().err
    (city / "runs" / "base" / "run.json").unlink()
    assert main(["compare", "short_walks", str(city)]) == 2  # no base run to compare with


def test_compare_stops_when_the_runs_are_of_different_people(city, capsys):
    scen = city / "runs" / "short_walks"
    meta = scen / "run.json"
    was = json.loads(meta.read_text())
    meta.write_text(json.dumps({**was, "sample_rates": {"households": 0.2}}))
    with pytest.raises(SpecError, match="base ran all households and short_walks 20% of households, .*--anyway"):
        compare(city)
    meta.write_text(json.dumps({**was, "seed": 7, "options": {**was["options"], "households": 60, "sample": 9}}))
    assert main(["compare", "short_walks", str(city)]) == 2
    capsys.readouterr()
    assert main(["compare", "short_walks", str(city), "--anyway"]) == 0
    out = capsys.readouterr().out
    assert "note: short_walks: base ran with seed 42 and short_walks with seed 7" in out
    assert "note: short_walks: option households: base 30, short_walks 60" in out
    assert "note: short_walks: option sample: base has none, short_walks 9" in out
    assert len(json.loads((scen / "compare" / "compare.json").read_text())["told_differently"]) == 3


def test_compare_names_what_was_edited_between_the_two_runs(city, capsys):
    """What the scenario changes itself (walk_limit, and here the coefficients of tour_mode) is not among it."""
    scenario = city / "scenarios" / "short_walks.yaml"
    (city / "scenarios" / "rows.csv").write_text("name,index,value\nb_cost,,-0.55\n")
    scenario.write_text("constants: {walk_limit: 0.5}\ncoefficients: {tour_mode: rows.csv}\n")
    assert main(["run", str(city), "--scenario", "short_walks", *OPT]) == 0
    base, scen = city / "runs" / "base", city / "runs" / "short_walks"
    assert compare(city).told == []
    # nor of another step that reads the logsum of tour_mode, and its coefficients with it
    kept = {run: (run / "run.json").read_text() for run in (base, scen)}
    for run, text in kept.items():
        meta = json.loads(text)
        reads = meta["state"]["reads"]
        reads["travel.make_tours"].update({f: d for f, d in reads["travel.tour_mode"].items() if f.endswith(".csv")})
        (run / "run.json").write_text(json.dumps(meta))
    assert compare(city).told == []
    for run, text in kept.items():
        (run / "run.json").write_text(text)
    project, steps = city / "project.yaml", city / "packages" / "travel" / "steps.py"
    project.write_text(project.read_text() + "method: monte_carlo\n")
    steps.write_text(steps.read_text() + "\n# edited\n")
    assert main(["run", str(city), "--scenario", "short_walks", *OPT]) == 0
    meta = scen / "run.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "choicegraph": "0.0.9"}))
    edits, version = compare(city).told
    assert edits == "the project was edited between the two runs: steps.py, method"
    assert version.startswith("choicegraph: base ") and version.endswith(", short_walks 0.0.9")


def test_compare_says_when_one_run_kept_no_record_of_the_declarations(city):
    """As one of choicegraph 0.2.0, which has the hash of each entities.yaml in its place."""
    file = city / "runs" / "base" / "run.json"
    meta = json.loads(file.read_text())
    del meta["state"]["tables"]
    meta["state"]["declared"] = {"packages/travel/entities.yaml": "0" * 64}
    file.write_text(json.dumps(meta))
    [told] = compare(city).told
    assert told.startswith("base was saved before runs kept a record of what the tables declare (entities.yaml)")
    assert told.endswith("so an edit to that between the two runs is not known")
    other = city / "runs" / "short_walks" / "run.json"  # with a step that runs a model whose own step is in neither run
    now = json.loads(other.read_text())
    now["state"]["reads"]["travel.make_tours"]["packages/travel/models/mine.yaml"] = "1" * 64
    now["state"]["settings"]["travel.make_tours"] += "\nworker"  # who chooses in it
    other.write_text(json.dumps(now))
    [told] = compare(city).told
    assert told.endswith("so an edit to that, or to mine.yaml, between the two runs is not known")


def test_coefficients_that_the_scenario_changes_are_no_edit_in_any_step_that_reads_them(city):
    """A model that takes a logsum of tour_mode reads the rows that the scenario changes too."""
    run = city / "runs" / "short_walks"
    scenario = run / "config" / "scenarios" / "short_walks.yaml"
    scenario.write_text(scenario.read_text() + "coefficients: {tour_mode: rows.csv}\n")
    scenario.with_name("rows.csv").write_text("name,index,value\nb_cost,,-0.4\n")
    for folder, digest in ((city / "runs" / "base", "as they are"), (run, "with the scenario's rows")):
        meta = json.loads((folder / "run.json").read_text())
        reads = meta["state"]["reads"]
        for step in ("travel.tour_mode", next(s for s in reads if s != "travel.tour_mode")):
            reads[step]["packages/travel/models/tour_mode.csv"] = digest
        meta["state"]["changed"] = ["travel/models/tour_mode.csv"] if folder == run else []
        (folder / "run.json").write_text(json.dumps(meta))
    base, other = (Results.of(city / "runs" / name, "compare") for name in ("base", "short_walks"))
    assert edited_between(base, other) == []
    table = run / "config" / "packages" / "travel" / "models" / "tour_mode.csv"  # without the scenario's rows
    lines = table.read_bytes().splitlines()
    table.write_bytes(b"\r\n".join([*lines, b""]))  # as git or an editor on Windows ends them
    assert edited_between(base, other) == []
    table.write_bytes(b"\n".join([*lines, b""]).replace(b"-0.35", b"-0.3"))
    assert edited_between(base, other) == ["tour_mode.csv"]


def test_an_edit_to_a_key_of_a_table_that_the_scenario_does_not_change(city):
    base, run = (city / "runs" / name for name in ("base", "short_walks"))
    scenario = run / "config" / "scenarios" / "short_walks.yaml"
    says = yaml.safe_load(scenario.read_text())
    scenario.write_text(yaml.safe_dump({**says, "constants": {**says.get("constants", {}), "fare": {"bus": 2}}}))
    for folder, fare in ((base, {"bus": 1, "rail": 3}), (run, {"bus": 2, "rail": 3})):
        meta = json.loads((folder / "run.json").read_text())
        meta["state"]["constants"]["declared"]["fare"] = str(fare)  # the run read it
        (folder / "run.json").write_text(json.dumps(meta))
        file = folder / "config" / "constants.yaml"
        file.write_text(yaml.safe_dump({**(yaml.safe_load(file.read_text()) if file.exists() else {}), "fare": fare}))
    two = [Results.of(folder, "compare") for folder in (base, run)]
    assert edited_between(*two) == []
    file.write_text(file.read_text().replace("rail: 3", "rail: 4"))
    assert edited_between(*two) == ["c.fare"]


def test_compare_does_not_name_an_option_the_scenario_sets(city):
    scen = city / "runs" / "short_walks"
    was = json.loads((scen / "run.json").read_text())
    source = {**was["option_sources"], "fare": "scenarios/short_walks.yaml"}
    (scen / "run.json").write_text(
        json.dumps({**was, "options": {**was["options"], "fare": 3}, "option_sources": source})
    )
    assert compare(city).told == []


# --------------------------------------------------------------------------- several seeds
@pytest.mark.slow
def test_seeds_run_the_base_and_a_scenario_and_compare_gives_the_range(tmp_path, capsys, monkeypatch):
    from choicegraph.core import several_runs
    from choicegraph.core.saved import seeds

    def here(argv, console):  # in this process: the runs are small
        cut = argv.index("--cores") if "--cores" in argv else len(argv)
        code = main(argv[:cut])
        return Ended(code)

    monkeypatch.setattr(several_runs, "start", here)
    proj = copy_city(tmp_path / "city")
    (proj / "scenarios").mkdir()
    (proj / "scenarios" / "same.yaml").write_text("description: nothing changes\n")
    assert main(["run", str(proj), "--scenario", "same", "--seeds", "3", *OPT]) == 0
    assert "base was not run with these seeds" in capsys.readouterr().out
    assert main(["run", str(proj), "--seeds", "3", *OPT]) == 0
    base = proj / "runs" / "base"
    meta = json.loads((base / "seeds.json").read_text())
    assert meta["seeds"] == [42, 43, 44] and meta["status"] == "finished" and "pid" not in meta
    metas = seeds.run_metas(base)
    assert [m["seed"] for m in metas.values()] == [42, 43, 44] and metas[43]["name"] == "base/seed_43"
    choices = [pl.read_parquet(sorted((base / f"seed_{k}").rglob("choices/**/*.parquet"))) for k in (42, 43)]
    assert not choices[0].equals(choices[1])  # another seed, other draws

    capsys.readouterr()
    assert main(["compare", "same", str(proj)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("same beside base") and "means over 3 seeds" in out
    periods = pl.read_csv(proj / "runs" / "same" / "compare" / "summaries" / "tour_periods.csv")
    assert (periods["count_change"] == 0).all() and (periods["count_low"] == 0).all()  # the same draws in each pair
    assert pl.read_csv(proj / "runs" / "same" / "compare" / "seeds.csv")["seed"].unique().sort().to_list() == [
        42,
        43,
        44,
    ]

    assert main(["list", str(proj)]) == 0
    assert "3 seeds finished" in capsys.readouterr().out
    made = (base / "seeds.json").read_bytes()
    assert (
        main(["run", str(proj), "--seeds", "2", *OPT[2:], "--option", "households=abc"]) == 1
    )  # no seed starts a step
    assert f"no step ran, so {base} is left as it was" in capsys.readouterr().out
    assert (base / "seeds.json").read_bytes() == made and not (proj / "runs" / "base.before").exists()
    assert main(["compare", "same/seed_43", str(proj)]) == 0  # one seed, beside the base's run of that seed
    out = capsys.readouterr().out
    assert out.startswith("same/seed_43 beside base\n") and "only seed 43 is in both" in out
    assert main(["status", "same", str(proj)]) == 2
    assert "holds a run for each of 3 seeds: name one of them" in capsys.readouterr().err
    more = ["--scenario", "same", "--base", "base", "--name", "more", "--seeds", "1"]
    assert main(["run", str(proj), *more, "--seed", "45", *OPT]) == 0
    assert "compare needs it: run it with the same --seeds" in capsys.readouterr().out
    assert main(["run", str(proj), *more, *OPT]) == 0
    assert "was not run with these seeds" not in capsys.readouterr().out
    assert json.loads((proj / "runs" / "more" / "seed_42" / "run.json").read_text())["base_run"] == "runs/base"


def test_the_mean_over_seeds_and_the_range_of_its_change():
    pairs = [({"car": 10.0}, {"car": 8.0}), ({"car": 12.0}, {"car": 9.0}), ({"car": 11.0, "bus": 3.0}, {"car": 7.0})]
    frames = [
        side_by_side(*(pl.DataFrame({"mode": list(d), "count": list(d.values())}) for d in pair), ["mode"])
        for pair in pairs
    ]
    out = {r["mode"]: r for r in mean_of(frames, zero=True).iter_rows(named=True)}
    assert out["car"]["count_base"] == 11 and out["car"]["count_change"] == -3
    assert out["car"]["count_low"] == pytest.approx(-3 - 4.303 / 3**0.5)  # changes -2, -3, -4: their deviation is 1
    assert out["car"]["count_high"] == pytest.approx(-3 + 4.303 / 3**0.5)
    assert out["bus"]["count_base"] == 1 and out["bus"]["count_change"] == -1  # 0 in the two seeds without a row
    two = mean_of(frames[:2], zero=True)
    assert two["count_change"].to_list() == [-2.5] and two["count_low"].to_list() == [None]


def test_a_seed_that_did_not_finish_is_left_out_and_one_run_pairs_with_its_own_seed(city):
    from choicegraph.core.saved import seeds

    many = city / "runs" / "many"
    record = seeds.Record(many, city, "many", None, [42, 43, 44])
    for k, status in ((42, "finished"), (43, "finished"), (44, "failed")):
        shutil.copytree(city / "runs" / "base", many / f"seed_{k}")
        meta = json.loads((many / f"seed_{k}" / "run.json").read_text())
        (many / f"seed_{k}" / "run.json").write_text(json.dumps({**meta, "seed": k, "status": status}))
        record.add(k, status)
    beside = compare(city, "short_walks", "many")
    assert beside.base.folder == many / "seed_42"  # the base's run with the scenario's seed
    shutil.copytree(many, city / "runs" / "other")
    result = compare(city, "other", "many")
    assert list(result.by_seed) == [42, 43]
    assert result.told == ["only seeds 42, 43 are in both many and other, so the change is of them alone"]
    assert any("means over 2 seeds" in line for line in lines(shown(city, "other", "many")))


def test_a_table_by_zone_is_counted_and_not_printed(city):
    """One zone holds few trips, and moves the most by chance."""
    zones = list(range(40))
    for name, first in (("base", 1.0), ("short_walks", 9.0)):
        table = pl.DataFrame({"zone": zones, "trips": [first] + [1.0] * 39})
        table.write_csv(city / "runs" / name / "outputs" / "travel" / "summaries" / "by_zone.csv")
        config = city / "runs" / name / "config" / "packages" / "travel"
        file = config / "models" / "summaries.yaml"
        file.write_text(file.read_text() + "  by_zone: {python: steps.by_zone, reads: [tours.origin]}\n")
        (config / "steps.py").write_text(
            (config / "steps.py").read_text() + "\ndef by_zone(tours):\n    return tours\n"
        )
    found = shown(city)
    assert found.each["short_walks"].summaries["by_zone"]["trips_change"].to_list() == [8.0, *[0.0] * 39]
    printed = lines(found)
    assert not any(line.startswith("by_zone") for line in printed)
    assert any(line.startswith("1 more table changed") for line in printed)


def test_seeds_goes_with_a_saved_run_and_a_known_project(city, capsys):
    for flags, said in (
        (["--seeds", "0"], "--seeds is at least 1"),
        (["--seeds", "2", "--no-save"], "cannot go with --no-save"),
        (["--seeds", "2", "--out", "x"], "--out cannot go with --seeds"),
    ):
        assert main(["run", str(city), *flags]) == 2
        assert said in capsys.readouterr().err
