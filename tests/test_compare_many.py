"""choicegraph compare A,B: several runs beside one base (core.compare_many), and what is printed (core.compare_printout)."""

import json
import re
import shutil

import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core import compare_many, compare_printout
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.reporting.colour import bare, mark
from choicegraph.core.result_tables.index import Table
from choicegraph.errors import SpecError
from dashboard_city import Side, edit_meta, make, seeds_of, set_modes, shares, study_of, tables_of, tours


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    return make(tmp_path_factory.mktemp("many") / "city")


@pytest.fixture()
def city(two_runs, tmp_path):
    return shutil.copytree(two_runs, tmp_path / "city")


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_text() for p in folder.rglob("*") if p.is_file()}


def row(out: str, label: str) -> list[str]:
    """The cells of the first line of this name."""
    line = next(line for line in out.splitlines() if line.strip().startswith(f"{label} "))
    return [cell.strip() for cell in line.split("  ") if cell.strip()][1:]


def test_several_runs_have_a_column_each_and_their_own_files(city, capsys):
    runs = city / "runs"
    shutil.copytree(runs / "short_walks", runs / "bikes")
    set_modes(runs / "bikes", dict.fromkeys(tours(runs / "base")["tour_id"].to_list(), "bike"))
    assert main(["compare", "short_walks", str(city)]) == 0
    alone = files(runs / "short_walks" / "compare")
    assert capsys.readouterr().out.endswith("what every model chose too: add --models\n")
    assert main(["compare", "short_walks", str(city), "--models"]) == 0  # what the UI's Results screen shows of it
    was, walks = (shares(tours(runs / name), "mode")["bike"] for name in ("base", "short_walks"))
    printed = row(capsys.readouterr().out, "bike")
    assert printed[:3] == [f"{was:.1%}", f"{walks:.1%}", f"{100 * (walks - was):+.1f} pts"]
    low, high = (float(x) for x in printed[3].removesuffix(" pts").split(" to "))  # and the range of chance
    assert low < 100 * (walks - was) < high
    assert main(["compare", "short_walks, bikes", str(city)]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "short_walks and bikes beside base" and lines[2].split() == ["base", "short_walks", "bikes"]
    was, walks = (shares(tours(runs / name), "mode") for name in ("base", "short_walks"))
    expected = [f"{was['bike']:.1%}", *(f"{100 * (x - was['bike']):+.1f} pts" for x in (walks["bike"], 1.0))]
    assert [re.sub(r" ±[\d.]+", "", cell).removesuffix(" ?") for cell in row(out, "bike")] == expected
    assert all("±" in cell for cell in row(out, "bike")[1:])  # how far chance could move it to either side
    words = " ".join(out.split())
    assert (
        "The range holds the average change of many runs, with other random numbers and other households like these, 95"
        in words
    )
    assert "choicegraph study makes the range of those" in words
    assert max(len(line) for line in lines if str(city) not in line) <= 100
    # the files are those of one run, and the models' beside them
    now = files(runs / "short_walks" / "compare")
    assert {k: v for k, v in now.items() if not k.startswith("models/")} == alone
    table = pl.read_csv(runs / "bikes" / "compare" / "models" / "tour_mode.csv")
    assert dict(table.select("mode", "count_scenario").iter_rows())["bike"] == tours(runs / "base").height


def test_a_run_that_can_not_be_shown_is_said_and_the_command_ends_with_one(city, capsys):
    shutil.copytree(city / "runs" / "short_walks", city / "runs" / "other")
    edit_meta(city / "runs" / "other", sample_rates={"households": 0.5})
    capsys.readouterr()
    assert main(["compare", "short_walks,other", str(city)]) == 1
    out = capsys.readouterr().out
    assert "not shown: other: base ran all households and other 50% of households" in out and "--anyway" in out
    assert main(["compare", "short_walks,other", str(city), "--anyway"]) == 0
    assert "note: other: base ran all households" in capsys.readouterr().out
    assert main(["compare", "other", str(city), "--segment", "morning"]) == 2  # nothing is left to show
    assert "base ran all households and other 50% of households" in capsys.readouterr().err


def test_which_base_and_which_runs(city, capsys):
    runs = city / "runs"
    shutil.copytree(runs / "short_walks", runs / "third")
    edit_meta(runs / "third", base_run="runs/short_walks")
    for asked, says in (
        (["base,short_walks"], "is the run itself; give --base another run, or leave base out"),
        (["short_walks,nope"], "has no run named nope"),
        ([","], "name the runs to compare"),
    ):
        capsys.readouterr()
        assert main(["compare", *asked, str(city)]) == 2
        assert says in capsys.readouterr().err
    head = lambda *more: [
        main(["compare", "short_walks,third", str(city), *more]),
        capsys.readouterr().out.splitlines()[0],
    ]
    assert head() == [0, "short_walks beside base; third beside short_walks"]
    assert head("--base", "base") == [0, "short_walks and third beside base"]


def test_a_mark_says_which_changes_may_be_chance(city, capsys):
    runs = city / "runs"
    seeds_of(city, "many", dict.fromkeys((42, 43, 44), runs / "base"))
    less = seeds_of(city, "less", dict.fromkeys((42, 43, 44), runs / "base"))
    ids = {m: tours(runs / "base").filter(pl.col("mode") == m)["tour_id"].to_list() for m in ("bike", "drive_alone")}
    for k, n in ((42, 0), (43, 9), (44, 1)):  # bikes that go by train: now none, now nine
        by_car = dict.fromkeys(ids["drive_alone"][:6], "walk")  # and in every seed six cars that stay at home
        set_modes(less / f"seed_{k}", {**dict.fromkeys(ids["bike"][:n], "train"), **by_car})
    shutil.copytree(runs / "short_walks", runs / "third")
    capsys.readouterr()
    assert main(["compare", "less,third", str(city), "--base", "many"]) == 0
    out = capsys.readouterr().out
    assert "pts ?" in "  ".join(row(out, "train")) and "?" not in "  ".join(row(out, "walk"))
    assert "means over 3 seeds; ? marks a change that may be chance" in out
    assert "note: third: only seed 42 is in both many and third" in out


def test_more_runs_than_fit_are_printed_in_tables_of_four(city, capsys):
    names = [f"a_scenario_with_a_long_name_{k}" for k in range(5)]
    for name in names:
        shutil.copytree(city / "runs" / "short_walks", city / "runs" / name)
    capsys.readouterr()
    assert main(["compare", ",".join(names), str(city)]) == 0
    out = capsys.readouterr().out
    assert "runs 1 to 4 of 5" in out and "run 5 of 5" in out
    assert max(len(line) for line in out.splitlines() if str(city) not in line) <= 100
    assert len(row(out, "walk")) == 5


def test_how_many_rows_a_run_has_is_printed_once(city, capsys):
    (city / "segments.yaml").write_text("walkers:\n  tours: mode == 'walk'\n")
    assert main(["compare", "short_walks", str(city), "--segment", "walkers"]) == 0
    out = capsys.readouterr().out
    was, now = (tours(city / "runs" / r).filter(pl.col("mode") == "walk").height for r in ("base", "short_walks"))
    assert row(out, "tours")[:2] == [f"{was}", f"{now}"] and was != now
    assert "tour_count" not in out


def test_a_study_is_printed_and_written_with_its_ranges(city, monkeypatch):
    runs = city / "runs"
    study_of(city)
    ranges = {"tour_mode": pl.DataFrame({"mode": ["walk"], "low": [-0.4], "high": [-0.01], "moved_by": ["fuel"]})}
    n = tours(runs / "base").height
    of_own = {"tour_mode": pl.DataFrame({"mode": ["walk"], "low": [0.0], "high": [0.9], "moved_by": ["walk_limit"]})}
    own = Side("how_sure", None, 2, tables_of(runs / "base", {}), of_own)
    fewer = {**tables_of(runs / "short_walks", {}), "tour_count": Table(pl.DataFrame({"count": [n - 7]}), n - 7)}
    sides = [own, Side("how_sure: short", "short", 2, fewer, ranges)]
    monkeypatch.setattr(Board, "_sides", lambda board, study, asked: sides)
    found = compare_many.compare_many(Board(city), "base", ["how_sure"])
    compare_many.write(found)
    marked = "\n".join(compare_printout.lines(found))
    printed = bare(marked)
    a, b = (shares(tours(runs / name), "mode").get("walk", 0) for name in ("base", "short_walks"))
    # its project as it is has its range and what moves it most, and not a change of 0 that may be chance
    assert "project as it is  moved most by" in printed and "may be chance" not in printed
    range_ = f"{-100 * a:+.1f} to {100 * (0.9 - a):+.1f} pts"
    change = [f"{100 * (b - a):+.1f} pts", "-40.0 to -1.0 pts"]
    assert row(printed, "walk") == [f"{100 * a:.1f}%", range_, "walk_limit", *change]
    assert row(printed, "tour_count") == [
        f"{n}",
        "-",
        "-",
        f"{-700 / n:.1f}%",
        "-",
    ]  # how many tours is only in its tables
    assert mark("less", f"{-700 / n:.1f}%") in marked  # red, as each draw has fewer
    words = " ".join(printed.split())
    assert "the range of how_sure is that of all 2 runs: how far the inputs can move a number, and not chance" in words
    assert "beside a scenario of a study, ? marks a change that goes up in some draws and down in others" in words
    folder = runs / "how_sure" / "compare"
    table = pl.read_csv(folder / "models" / "tour_mode.csv")
    walk = table.filter(pl.col("mode") == "walk").sort("scenario", nulls_last=False)
    assert walk["share_change"].to_list() == pytest.approx([0, b - a])
    assert walk["share_low"].to_list() == pytest.approx([-a, -0.4])
    assert walk["moved_by"].to_list() == ["walk_limit", "fuel"]
    assert json.loads((folder / "compare.json").read_text())["draws"] == {"": 2, "short": 2}


def test_a_study_is_compared_with_its_own_run_of_the_project_as_it_is(city, monkeypatch, capsys):
    """Without a segment, and without a run of the project that is not one of the study's."""
    own = Side("how_sure", None, 2, tables_of(study_of(city) / "runs" / "base_000", {}))
    monkeypatch.setattr(Board, "_sides", lambda board, study, asked: [own])
    shutil.rmtree(city / "runs" / "base")
    capsys.readouterr()
    assert main(["compare", "how_sure", str(city), "--base", "how_sure/base_000"]) == 0
    assert "moved most by" in capsys.readouterr().out


def test_other_households_are_refused_with_what_to_do(city, capsys):
    edit_meta(city / "runs" / "short_walks", sample_rates={"households": 0.2})
    for more in ([], ["--segment", "low_income"]):
        assert main(["compare", "short_walks", str(city), *more]) == 2
        assert "on the same households and seed, or compare them with --anyway" in capsys.readouterr().err


def test_the_same_from_python(city):
    folders = compare_many.save(Board(city), "base", ["short_walks"], "low_income")
    assert folders == {"short_walks": city / "runs" / "short_walks" / "compare" / "low_income"}
    with pytest.raises(SpecError, match="no segment 'nobody'"):
        compare_many.save(Board(city), "base", ["short_walks"], "nobody")


def test_a_change_without_a_range_says_so_and_what_gives_it_one(city, capsys):
    """The households say how sure the tours for each person are, and not the oldest age, nor what a run that kept no tables has."""
    runs = city / "runs"
    capsys.readouterr()
    set_modes(runs / "short_walks", {})
    code = city / "runs" / "short_walks" / "outputs" / "travel" / "summaries" / "oldest.csv"
    code.write_text("oldest\n12\n")
    assert main(["compare", "short_walks", str(city)]) == 0
    out = capsys.readouterr().out
    assert row(out, "oldest")[-1] == "- *" and "±" not in out
    assert (
        "* has no range, as the households alone can't tell it: running both with --seeds 4 gives it one"
        in " ".join(out.split())
    )
    said = json.loads((runs / "short_walks" / "compare" / "compare.json").read_text())["ranges"]
    assert "oldest" in said["without"] and said["for_those"] == "run both with --seeds 4"
