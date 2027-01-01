"""choicegraph.compare: saved runs beside their base as tables, the same as those that `choicegraph compare` writes."""

import shutil

import polars as pl
import pytest

import choicegraph as cg
from choicegraph.cli import main
from dashboard_city import drawn, edit_meta, make, seeds_of


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    return make(tmp_path_factory.mktemp("python") / "city")


@pytest.fixture()
def city(two_runs, tmp_path):
    return shutil.copytree(two_runs, tmp_path / "city")


def same(table: pl.DataFrame, run: str, path) -> None:
    """The rows of a run are those of the file that the command wrote."""
    mine = table.filter(run=run).drop("run")
    file = pl.read_csv(path, infer_schema_length=None)
    assert mine.select(file.columns).write_csv() == file.write_csv(), path


def test_the_tables_are_those_of_the_command(city, capsys):
    runs = city / "runs"
    shutil.copytree(runs / "short_walks", runs / "third")
    edit_meta(runs / "third", base_run="runs/short_walks")
    capsys.readouterr()
    found = cg.compare(city, [cg.RunResult("finished", runs / "short_walks"), "third"])
    assert capsys.readouterr().out == "" and not (runs / "third" / "compare").exists()
    assert found.bases == {"short_walks": "base", "third": "short_walks"}
    assert main(["compare", "short_walks,third", str(city)]) == 0
    for run in found.bases:
        for kind, tables in (("summaries", found.summaries), ("models", found.models)):
            files = {p.stem: p for p in (runs / run / "compare" / kind).glob("*.csv")}
            assert files.keys() == tables.keys()
            for name, path in files.items():
                same(tables[name], run, path)
        same(found.costs, run, runs / run / "compare" / "runs.csv")
    bikes = found.models["tour_mode"].filter(run="short_walks", mode="bike").row(0, named=True)
    assert bikes["share_low"] < bikes["share_change"] < bikes["share_high"]  # of chance
    assert found.totals.columns[:5] == ["run", "measure", "base", "scenario", "change"] and found.seeds is None

    part = cg.compare(city, "short_walks", segment="morning")
    assert main(["compare", "short_walks", str(city), "--segment", "morning"]) == 0
    same(part.models["tour_mode"], "short_walks", runs / "short_walks/compare/morning/models/tour_mode.csv")
    assert not cg.compare(city, "short_walks", models=False).models


def test_seeds_and_a_study(city):
    runs = city / "runs"
    for name, of in (("many", "base"), ("less", "short_walks")):
        seeds_of(city, name, dict.fromkeys((42, 43), runs / of))
    found = cg.compare(city, runs / "less", base="many")
    assert set(found.seeds["seed"]) == {42, 43} and set(found.seeds["run"]) == {"less"}
    drawn(city, "how_sure", draws=2)
    found = cg.compare(city, "how_sure")
    assert main(["compare", "how_sure", str(city)]) == 0
    same(found.summaries["tour_count"], "how_sure", runs / "how_sure/compare/summaries/tour_count.csv")


def test_what_it_refuses(city):
    runs = city / "runs"
    shutil.copytree(runs / "short_walks", runs / "other")
    edit_meta(runs / "other", sample_rates={"households": 0.5})
    with pytest.raises(cg.SpecError, match=r"other: base ran all households.*anyway=True"):
        cg.compare(city, ["short_walks", "other"])
    assert "base ran all households" in " ".join(cg.compare(city, "other", anyway=True).notes["other"])
    with pytest.raises(cg.SpecError, match="not saved"):
        cg.compare(city, cg.RunResult("finished"))
