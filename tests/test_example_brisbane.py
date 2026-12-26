"""examples/brisbane: its estimations read as they should, who counts as having travelled together, and a build that stops when a
publisher has replaced a file. The data are downloads, so the build itself is not run here (docs/brisbane-reproduce.md)."""

import shutil
import sys
from pathlib import Path

import polars as pl
import pytest

from choicegraph.cli import main

CITY = Path(__file__).resolve().parents[1] / "examples" / "brisbane"
ESTIMATIONS = sorted(p.name for p in (CITY / "project/estimations").iterdir())


@pytest.fixture
def scripts(monkeypatch):
    monkeypatch.syspath_prepend(str(CITY))
    yield
    for name in ("survey", "sources"):
        sys.modules.pop(name, None)


@pytest.fixture(scope="module")
def unfitted(tmp_path_factory):
    """The example at its starting values: without the fitted ones, which take longer to check."""
    folder = tmp_path_factory.mktemp("brisbane")
    for name in ("project", "survey"):
        shutil.copytree(CITY / name, folder / name, ignore=shutil.ignore_patterns("inputs", "runs", "coefficients"))
    settings = folder / "project/project.yaml"
    settings.write_text(settings.read_text(encoding="utf-8").split("\ncoefficients:")[0] + "\n", encoding="utf-8")
    return folder / "project"


@pytest.mark.parametrize("name", ESTIMATIONS)
def test_an_estimation_has_no_problems(name, unfitted, capsys):
    assert main(["lint", str(unfitted), "--estimation", name]) == 0
    assert f"{name}: no problems" in capsys.readouterr().out


@pytest.mark.slow
def test_the_fitted_values_belong_to_the_models(capsys):
    assert main(["lint", str(CITY / "project"), "--estimation", "modes"]) == 0
    assert "modes: no problems" in capsys.readouterr().out


def _tours(*rows: tuple[int, str, str, str]) -> pl.DataFrame:
    """Tours of one household from home: person, purpose, mode, and what `same` says of its trips' times and places."""
    columns = ["person_id", "tour_type", "tour_mode", "same"]
    tours = pl.DataFrame(rows, schema=columns, orient="row")
    return tours.with_columns(
        HHID=pl.lit("a"), tour=pl.int_range(1, pl.len() + 1), sub=pl.lit(0), tour_category=pl.lit("non_mandatory")
    )


@pytest.mark.parametrize(
    ("first", "second", "joint"),
    [
        (("shopping", "SHARED2", "17:36 A"), ("shopping", "SHARED2", "17:36 A"), True),
        (("escort", "SHARED2", "17:36 A"), ("social", "SHARED2", "17:36 A"), True),  # one drives the other there
        (("shopping", "SHARED2", "17:36 A"), ("shopping", "SHARED2", "17:40 A"), False),
        (("shopping", "BIKE", "17:36 A"), ("shopping", "WALK", "17:36 A"), False),
        (("shopping", "DRIVEALONE", "17:36 A"), ("shopping", "DRIVEALONE", "17:36 A"), False),
        (("work", "SHARED2", "7:36 A"), ("work", "SHARED2", "7:36 A"), False),
    ],
)
def test_who_made_a_tour_together(scripts, first, second, joint):
    import survey

    tours, who = survey.together(_tours((1, *first), (2, *second)))
    assert len(tours) == (1 if joint else 2)
    assert who["person_id"].to_list() == ([1, 2] if joint else [])
    if joint:
        assert tours.select("tour_category", "party").row(0) == ("joint", 2)
        assert tours["tour_type"][0] != "escort"


def test_a_file_that_its_publisher_replaced_stops_the_build(scripts, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow")
    import sources

    (tmp_path / "copies").mkdir()
    (tmp_path / "copies/timetable.zip").write_text("last month")
    pinned = sources.checksum(tmp_path / "copies/timetable.zip")
    (tmp_path / "today.zip").write_text("this month")
    (tmp_path / "list.csv").write_text(
        f"what,file,address,copy,licence,bytes,sha256\ntimetable,timetable.zip,{tmp_path / 'today.zip'},,,,{pinned}\n"
    )
    monkeypatch.setattr(sources, "LIST", tmp_path / "list.csv")
    with pytest.raises(SystemExit, match=r"timetable.zip: it is not the file"):
        sources.get(tmp_path / "data")
    kept = sources.get(tmp_path / "data", copies=str(tmp_path / "copies"))
    assert kept["timetable"][0].read_text() == "last month"
    today = sources.get(tmp_path / "other", new=("timetable.zip",))
    assert today["timetable"][0].read_text() == "this month"
