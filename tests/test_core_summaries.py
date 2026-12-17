"""summaries.yaml: the four kinds, weighted, written with the run and checked by lint."""

import shutil
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph import DataError, SpecError
from choicegraph.core.decl import load_package
from choicegraph.core.graph import describe
from choicegraph.core.summaries import compute, parse_summaries

CITY = Path(__file__).resolve().parent / "data" / "city"

TRIPS = pl.DataFrame(
    {"mode": ["car", "car", "walk", "walk"], "am": [1, 0, 1, 1], "miles": [2.0, 5.0, 1.0, 0.0], "weight": [2, 1, 1, 0]}
)


def _one(body):
    return parse_summaries({"summaries": {"s": body}}, "summaries.yaml")["s"]


def _run(body, df=TRIPS):
    return compute(_one(body), type("P", (), {"name": "p"}), lambda name: df).to_dicts()


def test_share_counts_each_row_by_its_weight():
    assert _run({"from": "trips", "share_of": "mode"}) == [
        {"mode": "car", "count": 3.0, "share": 0.75},
        {"mode": "walk", "count": 1.0, "share": 0.25},
    ]
    within = _run({"from": "trips", "share_of": "mode", "within": "am", "where": "miles > 0"})
    assert [(r["am"], r["mode"], r["share"]) for r in within] == [
        (0, "car", 1.0),
        (1, "car", 2 / 3),
        (1, "walk", 1 / 3),
    ]


def test_statistics_by_group_and_overall():
    assert _run({"from": "trips", "value": "miles", "stat": "sum", "by": ["mode"]}) == [
        {"mode": "car", "count": 3.0, "sum": 9.0},
        {"mode": "walk", "count": 1.0, "sum": 1.0},
    ]
    assert _run({"from": "trips", "value": "miles * 2", "stat": "mean"}) == [{"count": 4.0, "mean": 5.0}]
    assert _run({"from": "trips", "stat": "count"}) == [{"count": 4.0}]
    assert _run({"from": "trips", "value": "miles", "stat": "min"}) == [
        {"count": 4.0, "min": 1.0}
    ]  # weight 0 is nobody


def test_distribution_bins_are_closed_on_the_right_and_keep_empty_ones():
    out = _run({"from": "trips", "value": "miles", "bins": [0, 2, 4, 6]})
    assert [(r["lo"], r["hi"], r["count"]) for r in out] == [(0, 2, 3.0), (2, 4, 0.0), (4, 6, 1.0)]
    by_width = _run({"from": "trips", "value": "miles", "bins": {"start": 0, "width": 2.5}, "by": "mode"})
    assert [(r["mode"], r["hi"], r["count"]) for r in by_width] == [
        ("car", 2.5, 2.0),
        ("car", 5.0, 1.0),
        ("walk", 2.5, 1.0),
        ("walk", 5.0, 0.0),
    ]
    with pytest.raises(DataError, match="outside the bins"):
        _run({"from": "trips", "value": "miles", "bins": [0, 2]})


@pytest.mark.parametrize(
    "body, message",
    [
        ({"from": "trips"}, "exactly one of"),
        ({"from": "trips", "stat": "mean"}, "needs value"),
        ({"from": "trips", "share_of": "mode", "by": "am"}, "unknown keys"),
        ({"from": "trips", "value": "miles", "bins": [2, 1]}, "each above"),
        ({"python": "summaries.f"}, "reads"),
    ],
)
def test_bad_settings_are_refused(body, message):
    with pytest.raises(SpecError, match=message):
        _one(body)


def test_python_summary_takes_the_tables_it_reads(tmp_path):
    (tmp_path / "package.yaml").write_text("package: p\n")
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "summaries.yaml").write_text(
        "summaries:\n  total: {python: summaries.total, reads: [trips]}\n"
    )
    (tmp_path / "summaries.py").write_text("def total(trips):\n    return trips.select('miles').sum()\n")
    pkg = load_package(tmp_path)
    out = compute(pkg.summaries["total"], pkg, lambda name: TRIPS)
    assert out.to_dicts() == [{"miles": 8.0}]


def test_a_python_summary_names_the_columns_it_reads(tmp_path):
    (tmp_path / "package.yaml").write_text("package: p\n")
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "summaries.yaml").write_text(
        "summaries:\n  total: {python: summaries.total, reads: [trips.miles, trips.am]}\n"
    )
    pkg = load_package(tmp_path)
    s = pkg.summaries["total"]
    assert s.tables() == ["trips"] and s.wanted("trips") == {"miles", "am"} and s.wanted("tours") == set()
    plain = parse_summaries({"summaries": {"s": {"python": "m.f", "reads": ["trips", "trips.miles"]}}}, "s.yaml")["s"]
    assert plain.wanted("trips") is None  # a table named alone has every column


def test_a_run_writes_its_summaries(tmp_path):
    project = choicegraph.open(CITY, packages=["travel"])
    project.run("travel")
    project.save(tmp_path / "out")
    shares = pl.read_csv(tmp_path / "out" / "outputs" / "travel" / "summaries" / "tour_periods.csv")
    assert shares.columns == ["purpose", "period", "count", "share"]
    tours = project.view("tours")
    assert shares["count"].sum() == tours.height
    assert shares.group_by("purpose").agg(pl.col("share").sum())["share"].to_list() == pytest.approx(
        [1.0] * tours["purpose"].n_unique()
    )


def test_lint_names_a_python_summarys_column_no_step_makes(tmp_path):
    root = tmp_path / "city"
    shutil.copytree(CITY, root)
    (root / "packages" / "travel" / "models" / "summaries.yaml").write_text(
        "summaries:\n  x: {python: summaries.x, reads: [tours.colour]}\n"
    )
    (root / "packages" / "travel" / "summaries.py").write_text("def x(tours):\n    return tours\n")
    assert any("tours.colour" in p for p in describe(root, packages=["travel"]).problems)


def test_lint_names_a_column_no_step_makes(tmp_path):
    root = tmp_path / "city"
    shutil.copytree(CITY, root)
    (root / "packages" / "travel" / "models" / "summaries.yaml").write_text(
        "summaries:\n  x: {from: tours, share_of: colour}\n"
    )
    assert any("colour" in p for p in describe(root, packages=["travel"]).problems)


def test_a_summaries_file_beside_package_yaml_is_refused(tmp_path):
    (tmp_path / "package.yaml").write_text("package: p\n")
    (tmp_path / "summaries.yaml").write_text("summaries:\n  total: {python: summaries.total, reads: [trips]}\n")
    with pytest.raises(SpecError, match="move it to models/summaries.yaml"):
        load_package(tmp_path)
