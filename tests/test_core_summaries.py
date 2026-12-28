"""summaries.yaml: the four kinds, weighted, written with the run and checked by lint."""

import shutil
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph import DataError, SpecError
from choicegraph.core.lint.graph import describe
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.tables.summaries import compute, parse_summaries

CITY = Path(__file__).resolve().parent / "data" / "city"

TRIPS = pl.DataFrame(
    {"mode": ["car", "car", "walk", "walk"], "am": [1, 0, 1, 1], "miles": [2.0, 5.0, 1.0, 0.0], "weight": [2, 1, 1, 0]}
)


def _one(body):
    return parse_summaries({"summaries": {"s": body}}, "summaries.yaml")["s"]


def _run(body, df=TRIPS):
    return compute(_one(body), type("P", (), {"name": "p"}), lambda s, name: df).to_dicts()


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


def test_a_column_of_0_and_1_says_which_rows_count():
    assert _run({"from": "trips", "where": "am", "stat": "count"}) == [{"count": 3.0}]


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
    out = compute(pkg.summaries["total"], pkg, lambda s, name: TRIPS)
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
    project.run_package("travel")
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


# ---- a run in blocks: each block adds up its share, the combine phase puts the shares together

ROWS = pl.DataFrame(
    {
        "mode": ["car", "walk", "bus", None] * 25,
        "am": [i % 3 for i in range(100)],
        "miles": [None if i % 17 == 0 else (i * 0.37) % 9.0 for i in range(100)],
        "weight": [1 + i % 4 for i in range(100)],
    }
)
BODIES = [
    {"from": "trips", "share_of": "mode"},
    {"from": "trips", "share_of": "mode", "within": "am", "where": "miles > 1"},
    {"from": "trips", "stat": "count"},
    {"from": "trips", "stat": "count", "by": ["am", "mode"]},
    {"from": "trips", "value": "miles", "stat": "sum", "by": "mode"},
    {"from": "trips", "value": "miles * 2", "stat": "mean", "by": "am"},
    {"from": "trips", "value": "miles", "stat": "mean"},
    {"from": "trips", "value": "miles", "stat": "min", "by": "mode"},
    {"from": "trips", "value": "miles", "stat": "max"},
    {"from": "trips", "value": "miles", "bins": [0, 2, 5, 10]},
    {"from": "trips", "value": "miles", "bins": {"start": 0, "width": 0.5}, "by": "am"},
    {"from": "trips", "value": "miles", "bins": {"start": 0, "width": 2.0}, "where": "am == 1"},
]


@pytest.mark.parametrize("body", BODIES)
def test_the_blocks_shares_put_together_are_the_summary_of_all_rows(body):
    from choicegraph.core.tables.summaries import merged, partial

    s = _one(body)
    whole = compute(s, type("P", (), {"name": "p"}), lambda s, name: ROWS)
    # three blocks of rows, one with no rows at all, one with the small values only
    ordered = ROWS.sort("miles", nulls_last=True)
    parts = [ordered[:30], ordered[30:30], ordered[30:]]
    out = merged(s, [partial(s, p) for p in parts])
    assert out.columns == whole.columns
    assert out.height == whole.height
    for column in whole.columns:
        a, b = whole[column].to_list(), out[column].to_list()
        if whole[column].dtype == pl.Float64:
            assert b == pytest.approx(a, rel=1e-12, nan_ok=True), column
        else:
            assert a == b, column


def test_equal_bins_line_up_across_blocks_whatever_value_each_reaches():
    from choicegraph.core.tables.summaries import merged, partial

    s = _one({"from": "trips", "value": "miles", "bins": {"start": 0, "width": 0.25}})
    # 0.75 + 1e-10 is within 1e-9 of a bin's edge: the first block's own bins end at 0.75 and take it in their last
    rows = pl.DataFrame({"miles": [0.0, 0.25, 0.5, 0.75 + 1e-10, 2.0]})
    whole = compute(s, type("P", (), {"name": "p"}), lambda s, name: rows)
    out = merged(s, [partial(s, rows[:4]), partial(s, rows[4:])])
    assert out.equals(whole)
    assert whole["count"].to_list() == [2.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    alone = compute(s, type("P", (), {"name": "p"}), lambda s, name: rows[:4])
    assert alone["count"].to_list() == [2.0, 1.0, 1.0]


def _package(tmp_path, summaries: str, code: str):
    (tmp_path / "package.yaml").write_text("package: p\n")
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "summaries.yaml").write_text(summaries)
    (tmp_path / "summaries.py").write_text(code)
    return load_package(tmp_path)


def test_a_python_summary_takes_other_summaries(tmp_path):
    from choicegraph.core.tables.summaries import compute_all

    pkg = _package(
        tmp_path,
        "summaries:\n"
        "  per_trip: {python: summaries.per_trip, summaries: [miles, trips]}\n"
        "  miles: {from: trips, value: miles, stat: sum}\n"
        "  trips: {from: trips, stat: count}\n",
        "import polars as pl\n"
        "def per_trip(miles, trips):\n"
        "    return pl.DataFrame({'per_trip': [miles['sum'][0] / trips['count'][0]]})\n",
    )
    out = compute_all(pkg, lambda s, name: TRIPS)
    assert list(out) == ["per_trip", "miles", "trips"]  # the file's order
    assert out["per_trip"].to_dicts() == [{"per_trip": 10.0 / 4.0}]  # weighted miles over weighted trips
    # a run in blocks gives the summaries it put together, which are not worked out again
    given = {"miles": pl.DataFrame({"count": [1.0], "sum": [3.0]}), "trips": pl.DataFrame({"count": [2.0]})}
    assert compute_all(pkg, lambda s, name: None, merged=given)["per_trip"].to_dicts() == [{"per_trip": 1.5}]


def test_summaries_that_take_each_other_are_refused(tmp_path):
    from choicegraph.core.tables.summaries import compute_all

    pkg = _package(
        tmp_path,
        "summaries:\n  a: {python: summaries.f, summaries: [b]}\n  b: {python: summaries.f, summaries: [a]}\n",
        "def f(a=None, b=None):\n    return a\n",
    )
    with pytest.raises(SpecError, match="goes round in a circle"):
        compute_all(pkg, lambda s, name: TRIPS)
    with pytest.raises(SpecError, match="itself"):
        _one({"python": "summaries.f", "summaries": ["s"]})


def test_lint_names_a_summary_a_python_summary_takes_that_is_not_there(tmp_path):
    root = tmp_path / "city"
    shutil.copytree(CITY, root)
    (root / "packages" / "travel" / "models" / "summaries.yaml").write_text(
        "summaries:\n  x: {python: summaries.x, summaries: [nothing]}\n"
        "  y: {python: summaries.x, summaries: [z]}\n  z: {python: summaries.x, summaries: [y]}\n"
    )
    (root / "packages" / "travel" / "summaries.py").write_text("def x(nothing=None, y=None, z=None):\n    return y\n")
    problems = describe(root, packages=["travel"]).problems
    assert any("'nothing'" in p and "does not have" in p for p in problems), problems
    assert any("neither can be worked out first" in p for p in problems), problems


def test_which_summaries_blocks_add_up(tmp_path):
    """A summary of a divided table is added up by blocks, unless it reads skims or a column that adds up rows of the
    whole region; a python summary that reads a divided table is worked out from every household's rows."""
    from choicegraph.core.settings.project_decl import ProjectDecl
    from choicegraph.core.tables.summaries import whole_region
    from choicegraph.core.world.links import partitioned_entities

    root = tmp_path / "city"
    shutil.copytree(CITY, root)
    entities = root / "packages" / "travel" / "entities.yaml"
    text = entities.read_text()
    text = text.replace("links: {home_zone: {to: zones}}", "links: {home_zone: {to: zones, back: residents}}")
    text = text.replace(
        "  zones:      {key: zone_id, attrs: [parking_cost, is_cbd]}",
        "  zones:\n    key: zone_id\n    attrs: [parking_cost, is_cbd]\n    derived: {residents_n: count(residents)}",
    )
    text = text.replace(
        "      income_group: person.household.income_group",
        "      income_group: person.household.income_group\n      work_residents: person.work_zone.residents_n",
    )
    entities.write_text(text)
    decl = ProjectDecl.load(root).declarations(["travel"])
    part = partitioned_entities(decl)
    assert {"households", "persons", "tours"} <= part and "zones" not in part

    def why(body):
        return whole_region(_one(body), decl, part)

    assert why({"from": "tours", "share_of": "purpose", "within": "income_group"}) is None
    assert why({"from": "zones", "value": "residents_n", "stat": "sum"}) is None  # zones: whole in the combine phase
    assert "adds up rows of the whole region" in why({"from": "tours", "value": "work_residents", "stat": "mean"})
    assert "skims" in why({"from": "tours", "value": "skim('DIST', 'AM', home_zone, dest_zone)", "stat": "sum"})
    assert "reads tours" in why({"python": "m.f", "reads": ["tours.purpose", "zones"]})
    assert why({"python": "m.f", "reads": ["zones"]}) is None
    assert why({"python": "m.f", "summaries": ["a"]}) is None
