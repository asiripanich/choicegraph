"""The bands that a person picks for the distance to the chosen zone (core.result_tables.distance_bands), on the Results screen's board."""

import pytest

import day_project
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.result_tables.distance_bands import MOST, Bands
from choicegraph.errors import SpecError

NAME = "workplace_location"


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    models = dict(day_project.MODELS)
    models[f"{NAME}.yaml"] = models[f"{NAME}.yaml"].replace("od.MINUTES", "od.DIST")
    root = day_project.make(tmp_path_factory.mktemp("bands") / "project", models=models)
    day_project.skims(root, also="DIST")
    day_project.run(root)
    coefficients = root / "packages" / "travel" / "models" / f"{NAME}.csv"
    coefficients.write_text(coefficients.read_text(encoding="utf-8").replace("-0.05", "-0.3"), encoding="utf-8")
    day_project.run(root, "nearer")
    return Board(root)


def panel(view: dict) -> dict:
    return next(p for p in view["panels"] if p["name"] == NAME)


def test_the_edges_hold_everybody_and_the_last_band_is_open():
    inf = float("inf")
    assert Bands.parse([0, 20, 5]).edges == (0, 5, 10, 15, 20, inf)
    assert Bands.parse([10, 30, 15]).edges == (0, 10, 25, 30, inf)  # nearer than the first; a narrower last band
    assert Bands.parse([0, 0.3, 0.1]).edges == (0, 0.1, 0.2, 0.3, inf)
    assert len(Bands.parse([0, MOST, 1]).edges) == MOST + 2
    for wrong in ([0, 20], "0,20,5", [0, 20, "5"], [-1, 5, 1], [5, 5, 1], [0, 5, 0], [0, MOST + 1, 1], [0, inf, 1]):
        with pytest.raises(SpecError):
            Bands.parse(wrong)


def test_the_shares_are_those_of_the_same_rows_in_other_bands(board):
    """Of two runs, under a filter, in bands that the distances do not fill and that some lie beyond."""
    bands, filters = {NAME: Bands(10, 20, 4)}, {"persons": "age > 30"}
    view = board.view("base", ["nearer"], filters, bands=bands)
    found, standard = panel(view), panel(board.view("base", ["nearer"], filters))
    assert [r["label"] for r in found["alternatives"]] == ["0 to 10", "10 to 14", "14 to 18", "18 to 20", ">20"]
    assert found["cut"] and found["rows"] == standard["rows"] and len(standard["alternatives"]) != 5
    for run in ("", "nearer"):
        its = [r["values"][run] for r in found["alternatives"]]
        assert sum(its) == pytest.approx(1)
        shares = {r["label"]: r["values"][run] for r in standard["alternatives"]}
        assert its[0] == pytest.approx(sum(shares[b] for b in ("0 to 1", "1 to 2", "2 to 5", "5 to 10")))
        assert its[-1] == pytest.approx(sum(shares[b] for b in ("20 to 50", ">50")))
    moved = found["alternatives"][0]["changes"]["nearer"]
    assert moved["change"] > 0 and moved["low"] <= moved["change"] <= moved["high"]
    assert panel(board.view("base", ["nearer"], filters)) == standard  # the run's own bands are as they were


def test_a_row_in_every_run_is_of_the_same_bands(board):
    bands = {NAME: Bands(0, 20, 10)}
    row = panel(board.view("base", ["nearer"], bands=bands))["alternatives"][0]
    spread = board.spread("base", ["nearer"], {}, (), NAME, row["key"], bands=bands)
    assert [p["value"] for p in spread["columns"]["nearer"]["points"]] == [row["values"]["nearer"]]


def test_bands_reach_only_a_model_that_chooses_a_zone(board):
    view = board.view("base", [], bands={"tour_mode_choice": Bands(0, 20, 10), "no_such": Bands(0, 20, 10)})
    assert not next(p for p in view["panels"] if p["name"] == "tour_mode_choice")["cut"]
