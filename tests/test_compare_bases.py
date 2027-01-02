"""`choicegraph compare A,B` where each run stands beside the run of the scenario that it starts from: what is printed
(core.compare_printout) and what goes into the runs' folders (core.compare_many)."""

import json
import re
import shutil

import polars as pl
import pytest

from choicegraph.cli import main
from dashboard_city import drawn, make, shares, tours, years

POLICY = "2050_walks"


@pytest.fixture(scope="module")
def four(tmp_path_factory):
    return years(make(tmp_path_factory.mktemp("bases") / "city"))


@pytest.fixture()
def city(four, tmp_path):
    return shutil.copytree(four, tmp_path / "city")


def compare(city, capsys, names: str, *more: str) -> str:
    capsys.readouterr()
    assert main(["compare", names, str(city), *more]) == 0
    return capsys.readouterr().out


def heads(out: str) -> list[list[str]]:
    """The names over the columns of each table: the line above that of the persons."""
    lines = out.splitlines()
    return [above.split() for above, line in zip(lines, lines[1:], strict=False) if line.startswith("persons ")]


def cells(out: str, row: str) -> list[list[str]]:
    """A row's cells in each table, without the range of a change and the mark of one that may be chance."""
    its = [line.strip() for line in out.splitlines() if line.strip().startswith(f"{row} ")]
    return [[re.sub(r" ±[\d.]+| \?$", "", cell.strip()) for cell in re.split(r"\s{2,}", line)] for line in its]


def files(folder) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8") for p in folder.rglob("*") if p.is_file()}


def test_one_table_has_a_group_of_columns_for_each_run_that_others_stand_beside(city, capsys):
    out = compare(city, capsys, f"2050,{POLICY},short_walks")
    assert out.splitlines()[0] == f"2050 and short_walks beside base; {POLICY} beside 2050"
    assert heads(out) == [["base", "2050", "short_walks", "|", "2050", POLICY]]
    share = {n: shares(tours(city / "runs" / n), "mode")["bike"] for n in ("base", "2050", "short_walks", POLICY)}
    change = lambda run, base: f"{100 * (share[run] - share[base]):+.1f} pts"
    first = [f"{share['base']:.1%}", change("2050", "base"), change("short_walks", "base")]
    assert cells(out, "bike") == [["bike", *first, "|", f"{share['2050']:.1%}", change(POLICY, "2050")]]
    words = " ".join(out.split())
    counted = {name: tours(city / "runs" / name).height for name in ("base", "2050")}
    assert f"tour_mode (share): {counted['base']} tours in base, {counted['2050']} in 2050 (few) by mode" in words
    assert "household_income (share): 80 households in base, 120 in 2050 (few)" in words
    assert "changes are in percent of the run that each stands beside" in words
    said = (
        "note: 2050 has other households than base, 120 instead of 80. Totals hold that difference; shares and numbers"
    )
    assert said in words and words.count("other households than") == 1


def test_the_files_of_a_run_are_those_of_the_pair_alone(city, capsys):
    folder = city / "runs" / POLICY / "compare"
    assert compare(city, capsys, POLICY).splitlines()[0] == f"{POLICY} beside 2050"
    alone = files(folder)
    shutil.rmtree(folder)
    compare(city, capsys, f"2050,{POLICY},short_walks")
    assert {name: text for name, text in files(folder).items() if not name.startswith("models/")} == alone
    bases = {n: json.loads((city / f"runs/{n}/compare/compare.json").read_text())["base"] for n in ("2050", POLICY)}
    assert bases == {"2050": "base", POLICY: "2050"}


def test_one_base_for_all_of_them_is_asked_for_by_name(city, capsys):
    out = compare(city, capsys, f"2050,{POLICY}", "--base", "base")
    assert out.splitlines()[0] == f"2050 and {POLICY} beside base" and heads(out) == [["base", "2050", POLICY]]
    assert f"note: 2050 and {POLICY} have other households than base, 120 instead of 80." in " ".join(out.split())


def test_more_columns_than_fit_are_a_table_for_each_base(city, capsys):
    for k in (2, 3):
        shutil.copytree(city / "runs" / POLICY, city / f"runs/dear_{k}")
    out = compare(city, capsys, f"2050,short_walks,{POLICY},dear_2,dear_3")
    assert heads(out) == [["base", "2050", "short_walks"], ["2050", POLICY, "dear_2", "dear_3"]]
    counted = [tours(city / "runs" / name).height for name in ("base", "2050")]
    assert re.findall(r"tour_mode \(share\): (\d+) tours \(few\) by mode", out) == [str(n) for n in counted]
    assert max(len(line) for line in out.splitlines() if str(city) not in line) <= 100


def test_a_study_has_a_table_for_each_scenario_that_others_start_from(city, capsys):
    """And stands beside the project as it is when nobody says which, whatever its scenarios start from."""
    folder = drawn(city, draws=2, scenarios=["2050", POLICY], moved=["base", "2050"])
    out = compare(city, capsys, "limits")
    assert out.splitlines()[0] == "limits beside base"
    assert "note: limits: 2050 has other households than limits, 120 instead of 80." in " ".join(out.split())
    walk = {
        s: [shares(tours(folder / "runs" / f"{s}_{k:03d}"), "mode").get("walk", 0) for k in range(3)]
        for s in ("base", "2050", POLICY)
    }
    changes = [100 * (now - was) for now, was in zip(walk[POLICY], walk["2050"], strict=True)]
    first, last = cells(out, "walk")
    assert first[1] == f"{walk['base'][0]:.1%}" and last[1:3] == [f"{walk['2050'][0]:.1%}", f"{changes[0]:+.1f} pts"]
    said = json.loads((folder / "compare" / "compare.json").read_text(encoding="utf-8"))
    assert (said["base"], said["beside"]) == ("base", {"2050": "", POLICY: "2050"})
    table = pl.read_csv(folder / "compare" / "models" / "tour_mode.csv", schema_overrides={"scenario": pl.String})
    its = table.filter(scenario=POLICY, mode="walk").row(0, named=True)
    assert 100 * its["share_low"] == pytest.approx(min(changes[1:]))
    assert 100 * its["share_high"] == pytest.approx(max(changes[1:]))
