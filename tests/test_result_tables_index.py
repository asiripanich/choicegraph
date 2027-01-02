"""The index of a run (choicegraph.core.result_tables.index): its panels under any filter are what the plain way gives, which filters
the run's tables with Polars and works the summaries out of the rows left; it is made once, kept beside the run, and made
again when the run is another one."""

import json
import os
import shutil
from collections.abc import Collection, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

import dashboard_project
from choicegraph.compact_columns import widen_series
from choicegraph.core.compare_results.run_to_count import opened
from choicegraph.core.project import Project
from choicegraph.core.result_tables import columns, counting, filter_choices, index_files, row_codes, run_columns
from choicegraph.core.result_tables.index import Index
from choicegraph.core.result_tables.tables_shown import panels
from choicegraph.core.tables import table_formulas as cexpr
from choicegraph.core.tables.summaries import compute, counted_rows, merged
from choicegraph.errors import DataError, SpecError


class Plain:
    """The plain way: every table filtered with Polars, and each panel worked out of the rows left."""

    def __init__(self, project: Project) -> None:
        self.project, self.decl = project, project.declarations
        self.shown = panels(self.decl, project.packages).shown

    def kept(self, filters: Mapping[str, str], without: Collection[int] = ()) -> dict[str, pl.DataFrame]:
        """table -> the keys of the rows that the filters keep, for the tables of households."""
        out: dict[str, pl.DataFrame] = {}
        for table, level in Index(self.project).tree.items():
            key, links = self.decl.entities[table].key, [link.name for link in self.decl.one_links(table)]
            tree = cexpr.parse(filters.get(table, "True"))
            df = self.project._following(table, cexpr.names(tree) | cexpr.paths(tree))
            df = df.filter(cexpr.to_polars(tree, self.project.world.current_skims(), df.schema, self.decl.constants))
            if table == "households":
                df = df.filter(~pl.col(key).is_in(list(without)))
            elif level.parent is not None:
                above = out[level.parent].to_series()
                one = pl.col(str(level.link)).is_in(above.implode()).fill_null(False)
                if level.any_of is not None:  # any of the people who are on a joint tour keeps it
                    pairs = self.project.world.snapshot().links(f"{table}.{level.any_of}")
                    some = pairs.filter(pl.col("target").is_in(above.implode()))["source"]
                    with_others = pl.col(key).is_in(pairs["source"].implode())
                    one = pl.when(with_others).then(pl.col(key).is_in(some.implode())).otherwise(one)
                df = df.filter(one)
            assert links or table == "households"
            out[table] = df.select(key)
        return out

    def tables(
        self, filters: Mapping[str, str], without: Collection[int] = ()
    ) -> dict[str, tuple[pl.DataFrame, int | None, bool]]:
        """name -> the panel's table, the rows it counts, and whether the filters narrow it."""
        rows, skims = self.kept(filters, without), self.project.world.current_skims()
        filtered = bool(filters or without)
        out: dict[str, tuple[pl.DataFrame, int | None, bool]] = {}

        def reached(panel) -> bool:
            s = panel.summary
            if s.kind != "python":
                return s.table in rows
            return not s.reads and all(reached(self.shown[name]) for name in s.summaries)

        def one(panel, narrowed) -> pl.DataFrame:
            s = panel.summary

            def table(asked, name):
                df = self.project._summary_table(asked, name)
                return df.join(rows[name], on=rows[name].columns, how="semi") if narrowed and name in rows else df

            done = {name: one(self.shown[name], narrowed) for name in s.summaries}
            return compute(s, self.decl.packages[panel.package], table, skims, done, self.decl.constants)

        for name, panel in self.shown.items():
            narrowed, s = reached(panel), panel.summary
            count = None
            if s.kind != "python":
                df = self.project._summary_table(s, s.table)
                df = df.join(rows[s.table], on=rows[s.table].columns, how="semi") if narrowed else df
                count = counted_rows(s, df, skims, name, self.decl.constants)[0].height
            try:
                frame = one(panel, narrowed)
            except ZeroDivisionError:  # nobody is left, and everyone's number would pass for theirs
                frame = pl.DataFrame()
            out[name] = frame, count, narrowed or not filtered
        return out


def same(got: pl.DataFrame, want: pl.DataFrame, name: str = "") -> None:
    assert dict(got.schema) == dict(want.schema) and got.columns == want.columns, name
    for c in want.columns:
        if want[c].dtype.is_float():
            assert got[c].is_null().equals(want[c].is_null()), (name, c)
            values = (df[c].drop_nulls().to_list() for df in (got, want))
            assert next(values) == pytest.approx(next(values), rel=1e-9, abs=1e-12, nan_ok=True), (name, c)
        else:
            assert got[c].to_list() == want[c].to_list(), (name, c)


def check(index: Index, plain: Plain, filters: Mapping[str, str], without: Collection[int] = ()) -> None:
    masks = index.masks(filters, without)
    got, want = index.tables(masks), plain.tables(filters, without)
    assert list(got) == list(want)
    for name, (frame, rows, narrowed) in want.items():
        same(got[name].frame, frame, name)
        assert (got[name].rows, got[name].narrowed) == (rows, narrowed), name
    kept = plain.kept(filters, without)
    whole = plain.kept({})
    assert index.rows(masks) == {table: (df.height, whole[table].height) for table, df in kept.items()}


FILTERS = {
    "everyone": {},
    "people": {"persons": "age >= 18 and worker"},
    "tours": {"tours": "purpose == 'work' or start > 20"},
    "trips": {"trips": "miles > 2"},
    "vehicles": {"vehicles": "body == 'Van'"},
    "a column a model made": {"households": "cars == 'two'", "trips": "how in ['BUS', 'RAIL']"},
    "a derived column": {"households": "income_group == 'low' or num_workers > 1", "tours": "num_people > 1"},
    "an area": {"households": "home_zone.county == 1", "persons": "work_zone.county == 2"},
    "a path of two links": {"trips": "tour.person.age < 40"},
    "every level": {
        "households": "income > 20000",
        "persons": "age > 10",
        "tours": "start < 18",
        "trips": "number < 3",
    },
    "no value": {"persons": "isnull(work_zone)", "trips": "isnull(how) or isnull(miles) or isnull(purpose)"},
    "any value": {"tours": "not isnull(purpose) and purpose != 'work'", "trips": "not isnull(person.work_zone.county)"},
    "nothing left": {"households": "income < 0"},
    "nothing left of one table": {"trips": "miles < 0"},
}


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """A saved run of the small project, whose households and trips have weights."""
    return dashboard_project.run(dashboard_project.make(tmp_path_factory.mktemp("dashboard"), weights=True))


@pytest.fixture(scope="module")
def plain(run):
    return Plain(Project.load(run))


@pytest.mark.slow
def test_the_index_gives_what_the_filtered_tables_give(run, plain):
    for filters in FILTERS.values():
        check(opened(run), plain, filters)


def test_so_does_that_of_a_run_without_weights(tmp_path):
    run = dashboard_project.run(dashboard_project.make(tmp_path))
    index, plain = opened(run), Plain(Project.load(run))
    for name in ("everyone", "a column a model made", "every level", "nothing left"):
        check(index, plain, FILTERS[name])


def test_so_does_that_of_a_run_in_memory(plain):
    index = Index(plain.project)
    for name in ("everyone", "a derived column", "an area", "every level", "no value"):
        check(index, plain, FILTERS[name])


def test_households_left_out_take_their_people_and_trips_with_them(run, plain):
    keys = plain.project.view("households")["household_id"].to_list()
    index = opened(run)
    check(index, plain, {}, keys[:7])
    check(index, plain, {"persons": "age > 30"}, keys[10:30])
    check(index, plain, {}, [10**6])  # a household of another run


# ---------------------------------------------------------------- how it is worked out
def test_the_blocks_shares_put_together_are_the_whole(plain):
    """A run in blocks holds some households in each: their shares of a panel, merged, are the panel of all."""
    whole = Index(plain.project)
    keys = plain.project.view("households")["household_id"].to_list()
    for filters in (FILTERS["everyone"], FILTERS["every level"], FILTERS["nothing left"]):
        parts = [whole.partial(whole.masks(filters, set(keys) - set(keys[i::3]))) for i in range(3)]
        want = whole.tables(whole.masks(filters))
        for name, panel in whole.shown.shown.items():
            if panel.summary.kind == "python":
                assert name not in parts[0]
            elif parts[0][name].narrowed:
                same(merged(panel.summary, [p[name].frame for p in parts]), want[name].frame, name)
                assert sum(p[name].rows for p in parts) == want[name].rows


def small_blocks(monkeypatch) -> None:
    """Blocks of 100 rows, so that a table of the tests has several."""
    monkeypatch.setattr(counting, "BLOCK", 100)
    monkeypatch.setattr(columns, "BLOCK", 100)
    monkeypatch.setattr(row_codes, "BLOCK", 100)
    monkeypatch.setattr(counting.in_blocks, "__defaults__", (100,))


@pytest.mark.parametrize("most", [columns.MOST, 5], ids=["few values", "many values"])
def test_a_column_holds_what_a_step_is_given(run, plain, monkeypatch, most):
    """Every column of the levels and the zones, and every path of one or two links, whether it is kept as numbers of its values
    or as the values themselves."""
    monkeypatch.setattr(columns, "MOST", most)
    small_blocks(monkeypatch)
    decl, project = plain.decl, plain.project
    folder = columns.Columns(decl, run_columns.OfFolder(run, project), index_files.InMemory(), None)
    memory = columns.Columns(decl, run_columns.OfProject(project), index_files.InMemory(), None)
    for table in (*Index(project).tree, "zones"):
        names = {c for c in project.view(table).columns if c != "weight"}
        names |= {
            f"{a.name}.{c}" for a in decl.one_links(table) for c in project.view(a.target).columns if c != "weight"
        }
        names |= {
            f"{a.name}.{b.name}.{c}"
            for a in decl.one_links(table)
            for b in decl.one_links(a.target)
            for c in [*decl.entities[b.target].attrs, *decl.entities[b.target].derived]
        }
        want = project._following(table, names)
        for name in sorted(names):
            for made in (folder, memory):
                held = made.of(table, name)
                got = widen_series(made.some(held, 0, made.height(table)))
                assert got.to_list() == want[name].to_list(), (table, name)
                assert got.dtype == want[name].dtype
                if held.values is not None and "." not in name and name not in decl.entities[table].derived:
                    assert made._arrays.get(held.array).dtype == np.uint8 or len(held.values) > 255


@pytest.mark.slow
def test_the_compiled_loops_give_what_numpy_gives(plain, monkeypatch):
    """Large tables are counted by compiled loops, a block of rows at a time on several threads."""
    monkeypatch.setattr(counting, "FEW", 0)
    small_blocks(monkeypatch)
    for name in ("everyone", "every level", "nothing left"):
        check(Index(plain.project), plain, FILTERS[name])
    r = np.random.default_rng(0)
    n = 1001  # a last block of one row
    codes, weight, keep = r.integers(0, 6, n), r.choice([0.0, 0.5, 2.0], n), r.random(n) < 0.5
    codes[0] = 6  # a group of one row, that has no weight
    weight[0], keep[0] = 0.0, True
    for kind, values in ((np.uint8, r.random(n)), (np.uint16, r.random(n).astype(np.float32)), (np.uint32, None)):
        for w in (None, weight):
            for k in (None, keep):
                for extremes in (False, values is not None):
                    asked = counting.Asked(codes.astype(kind), 7, values, extremes)
                    fast = counting.counted([asked], k, w)[0]
                    monkeypatch.setattr(counting, "FEW", 10**9)
                    slow = counting.counted([asked], k, w)[0]
                    monkeypatch.setattr(counting, "FEW", 0)
                    for name in ("rows", "weights", "total", "low", "high"):
                        a, b = getattr(fast, name), getattr(slow, name)
                        assert (a is None) == (b is None)
                        assert a is None or a == pytest.approx(b, rel=1e-6)
    values = r.random(n)
    whole = counting.counted([counting.Asked(codes.astype(np.uint8), 7, values, True)])[0]  # over all of its blocks
    each = [values[codes == code] for code in range(1, 7)]  # code 0 is no group
    assert whole.low.tolist()[:6] == [v.min() for v in each] and whole.high.tolist()[:6] == [v.max() for v in each]


def test_a_group_takes_a_byte_while_there_are_few():
    column = pl.Series("x", [7, None, 7, -2], dtype=pl.Int16)
    codes, values = columns.numbered(column)
    assert (codes.dtype, codes.tolist(), values.to_list()) == (np.uint8, [2, 0, 2, 1], [None, -2, 7])
    many = pl.Series("x", np.arange(300)[::-1])
    codes, values = columns.numbered(many)
    assert codes.dtype == np.uint16 and values.gather(codes).to_list() == many.to_list()
    for odd in (
        ["b", None, "a", "b"],
        [0.5, float("inf"), None, 0.5],
        [10**15, 3, None, 3],
        [None, None],
        [True, None, False],
    ):
        column = pl.Series("x", odd)
        codes, values = columns.numbered(column)
        assert values.gather(codes).to_list() == odd and values.n_unique() == len(values)


def test_values_are_kept_whole():
    assert columns.exact(np.array([0.5, 3.0, np.inf])).dtype == np.float32
    assert columns.exact(np.array([0.1])).dtype == np.float64


# ---------------------------------------------------------------- on disk
@pytest.fixture
def own(run, tmp_path):
    """A copy of the project of `run`, to change."""
    root = tmp_path / "project"
    shutil.copytree(run.parent.parent, root, ignore=shutil.ignore_patterns("dashboard", "__pycache__"))
    return root


def _files(run) -> dict[str, tuple[int, int]]:
    folder = index_files.folder_of(run)
    return {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in folder.iterdir() if p.name != index_files.LOCK}


def _never(*_):
    raise AssertionError("it was made again")


def test_a_run_is_worked_out_once(own, plain, monkeypatch):
    run = own / "runs" / "base"
    first = opened(run)
    before = _files(run)
    monkeypatch.setattr(Index, "_make", _never)
    again = opened(run)
    assert _files(run) == before
    masks = again.masks(FILTERS["every level"])
    for name, table in first.tables(first.masks(FILTERS["every level"])).items():
        same(again.tables(masks)[name].frame, table.frame, name)
    monkeypatch.undo()
    check(again, plain, FILTERS["people"])


def test_a_question_asked_again_is_answered_from_memory(own, monkeypatch):
    index = opened(own / "runs" / "base")
    table = index.tables(index.masks({"persons": "age  > 10", "households": "size > 1"}))["how"].frame
    monkeypatch.setattr(Index, "_work_out_filter", _never)
    monkeypatch.setattr(Index, "partial", _never)
    masks = index.masks({"households": "size > 1", "persons": "age > 10"})
    assert index.tables(masks)["how"].frame is table


def test_a_run_replaced_under_the_same_name_is_worked_out_again(own):
    run = own / "runs" / "base"
    old = opened(run)
    before = set(_files(run))
    dashboard_project.run(own, homes=30)
    new = opened(run)
    said = json.loads((index_files.folder_of(run) / index_files.INDEX).read_text())
    assert set(_files(run)) == {*said["files"], index_files.INDEX} and before - set(
        _files(run)
    )  # the old ones are gone
    check(new, Plain(Project.load(run)), FILTERS["every level"])
    with pytest.raises(SpecError, match="open it again"):
        old.tables(old.masks({"households": "size > 1"}))


def test_so_is_one_whose_summaries_changed(own):
    run = own / "runs" / "base"
    opened(run)
    path = run / "config" / "packages" / "travel" / "models" / "summaries.yaml"
    path.write_text(
        path.read_text().replace("value: miles, by: how, stat: mean", "value: miles, by: purpose, stat: mean")
    )
    assert opened(run).tables({})["miles_by_how"].frame.columns == ["purpose", "count", "mean"]


@pytest.mark.slow
def test_a_folder_with_something_missing_is_made_again(own, plain):
    run = own / "runs" / "base"
    opened(run)
    folder = index_files.folder_of(run)
    for gone in ("an array", "part of an array", "an empty array", index_files.INDEX, index_files.TABLES, "all"):
        one = max(folder.glob("*.npy"), key=lambda p: p.stat().st_size)
        if gone == "all":
            shutil.rmtree(folder)
        elif gone == "part of an array":
            one.write_bytes(one.read_bytes()[:-8])
        elif gone == "an empty array":
            one.write_bytes(b"")
        else:
            (one if gone == "an array" else folder / gone).unlink()
        check(opened(run), plain, FILTERS["people"])


def test_a_build_that_is_killed_leaves_nothing_that_is_trusted(own, plain, monkeypatch):
    run = own / "runs" / "base"

    def dies(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(index_files.InFolder, "write", dies)
    with pytest.raises(KeyboardInterrupt):
        opened(run)
    monkeypatch.undo()
    folder = index_files.folder_of(run)
    (folder / "half.npy.1234.new").write_text("half")
    assert not (folder / index_files.INDEX).exists()
    check(opened(run), plain, FILTERS["trips"])
    assert not list(folder.glob("*.new"))


def test_two_that_open_a_run_at_once_work_it_out_once(own, monkeypatch):
    made: list[int] = []
    work_out = Index._work_out
    monkeypatch.setattr(Index, "_work_out", lambda self: (made.append(1), work_out(self)))
    with ThreadPoolExecutor(2) as both:
        first, second = both.map(opened, [own / "runs" / "base"] * 2)
    assert made == [1]
    for name, table in first.tables({}).items():
        assert_frame_equal(second.tables({})[name].frame, table.frame)


@pytest.mark.slow
def test_runs_share_the_arrays_they_have_in_common(own, monkeypatch):
    """A scenario leaves the people as they were, so what is worked out of them is one file on disk."""
    run, other = own / "runs" / "base", own / "runs" / "other"
    dashboard_project.run(own, name="other")
    opened(run)
    index = opened(other)
    both, base = _files(other), _files(run)
    names = [n for n in both if n.endswith(".npy")]
    assert names and all(both[n] == base[n] for n in names)
    text = (own / "packages/travel/models/cars.csv").read_text()
    (own / "packages/travel/models/cars.csv").write_text(text.replace("0.9", "-5.0"))
    third = dashboard_project.run(own, name="third")
    check(opened(third), Plain(Project.load(third)), FILTERS["a column a model made"])
    shared = [n for n, at in _files(third).items() if base.get(n) == at]
    assert 0 < len(shared) < len(names)
    shutil.rmtree(run)  # the files stay, as long as a run has them
    assert index.tables(index.masks({"households": "size > 1"}))["cars"].rows

    def no_links(*_):
        raise OSError("this disk has no links")

    shutil.rmtree(index_files.folder_of(third))
    monkeypatch.setattr(os, "link", no_links)
    opened(third)
    assert not {at for at, _ in _files(third).values()} & {at for at, _ in both.values()}


@pytest.mark.parametrize("error", [OSError, pl.exceptions.ComputeError])  # NumPy's and Python's, and that of Polars
def test_a_folder_that_cannot_be_written_is_no_obstacle(own, plain, monkeypatch, error):
    def full(at, *_):
        if error is not OSError:
            Path(at).write_text("half")
        raise error("No space left on device")

    if error is OSError:
        monkeypatch.setattr(index_files.np, "save", full)
    else:
        monkeypatch.setattr(pl.DataFrame, "write_parquet", lambda self, path: full(path))
    run = own / "runs" / "base"
    index = opened(run)
    check(index, plain, FILTERS["people"])
    check(index, plain, {"vehicles": "age > 3"})  # a column that is read for a filter
    assert not list(run.rglob("*.new"))


def test_a_run_that_is_deleted_while_it_is_read_does_not_come_back(own, monkeypatch):
    run = own / "runs" / "base"
    index, read = opened(run), run_columns.OfFolder._read

    def and_gone(self, file, *columns):
        found = read(self, file, *columns)
        shutil.rmtree(run, ignore_errors=True)
        return found

    monkeypatch.setattr(run_columns.OfFolder, "_read", and_gone)
    index.masks({"vehicles": "age > 3"})
    assert not run.exists()


def test_a_run_that_kept_its_results_only_says_so(own):
    path = own / "runs" / "base" / "run.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "saved_run": False}))
    with pytest.raises(SpecError, match=r"kept its results only .* run it again with --option save\.state=true"):
        opened(path.parent)


# ---------------------------------------------------------------- filters
def test_a_filter_reads_only_the_columns_it_names(own, monkeypatch):
    index = opened(own / "runs" / "base")
    asked = []
    load = Project._load.__func__
    monkeypatch.setattr(Project, "_load", classmethod(lambda cls, f, **k: asked.append(k["only"]) or load(cls, f, **k)))
    read = run_columns.OfFolder._read
    monkeypatch.setattr(run_columns.OfFolder, "_read", lambda self, file, *c: asked.append(c) or read(self, file, *c))
    index.masks({"vehicles": "age > 3"})
    assert asked == [("age",)]
    asked.clear()
    index.masks({"households": "home_zone.county == 1"})
    assert asked == [("county",), ("home_zone",), ("zone_id",)]
    asked.clear()
    index.masks({"households": "num_workers > 1"})  # a count of other rows, which the project makes
    assert {str(c): v for c, v in asked[0].items()} == {
        "households": {"num_workers"},
        "persons": {"household", "person_id", "worker"},
    }
    again = opened(own / "runs" / "base")
    asked.clear()
    again.masks({"households": "num_workers == 0 and home_zone.county == 2", "vehicles": "age > 5"})
    assert not asked  # it was kept beside the run


def test_filters_kept_in_memory_are_bounded(own, monkeypatch):
    monkeypatch.setattr("choicegraph.core.result_tables.index.HELD", 3)
    monkeypatch.setattr("choicegraph.core.result_tables.index.ASKED", 2)
    index = opened(own / "runs" / "base")
    for size in range(5):
        index.tables(index.masks({"households": f"size > {size}"}))
    assert (len(index._filters), len(index._answers)) == (3, 2)


def test_a_filter_that_cannot_be_says_what_is_wrong(run):
    index = opened(run)
    for table, text, error, says in (
        ("zones", "jobs > 1", SpecError, "no filter reaches 'zones'"),
        ("households", "incme > 1", DataError, "households has no column 'incme'; did you mean 'income'?"),
        ("persons", "household.incme > 1", DataError, "no column 'household.incme'; did you mean 'income'?"),
        ("households", "home_zone == None", SpecError, r"write isnull\(home_zone\) for the rows without a value"),
        ("persons", "work_zone in [1, None]", SpecError, r"not isnull\(work_zone\) for the others"),
        ("persons", "-" * 5000 + "age < 1", SpecError, "nested too deep"),
        ("persons", "not " * 3000 + "worker", SpecError, "nested too deep"),
        ("persons", "age" + " + 1" * 20000 + " < 1", SpecError, "nested too deep"),
        ("households", "income", SpecError, "true or false for each row"),
        ("households", "count(members, age > 5) > 1", SpecError, "make that a column of the table"),
        ("households", "home_zone.size > 1", DataError, "home_zone.size"),
        ("households", "income == 'low'", SpecError, "households: income == 'low'"),
    ):
        with pytest.raises(error, match=says):
            index.masks({table: text})


# ---------------------------------------------------------------- what a filter can be on
def test_the_columns_a_person_looks_for_come_first(run, plain):
    index = opened(run)
    found = {table: index.columns(table) for table in index.tree}
    assert found == {table: Index(plain.project).columns(table) for table in index.tree}
    names = {t: [c["name"] for c in columns if not c["more"]] for t, columns in found.items()}
    assert names["households"] == ["income", "size", "income_group", "cars", "home_zone.county", "home_zone.jobs"]
    assert names["trips"] == ["miles", "number", "purpose", "how"]
    at = {f"{table}.{c['name']}": c for table, columns in found.items() for c in columns}
    assert at["households.income"] == {
        "name": "income", "group": "inputs", "says": "", "unit": "dollars a year", "codes": [], "formula": None,
        "step": None, "steps": [], "zone": None, "more": False, "cannot": "",
    }  # fmt: skip
    cars = at["households.cars"]
    assert (cars["group"], cars["step"], cars["says"]) == ("models", "cars", "how many cars the household has")
    # worked out from what a model made, so it may differ between runs too
    assert (at["households.has_car"]["step"], at["households.has_car"]["formula"]) == ("cars", "cars != 'none'")
    assert at["households.num_workers"]["group"] == "inputs"
    county = at["persons.work_zone.county"]
    assert (county["group"], county["zone"]) == ("areas", "work")
    assert county["codes"] == [{"value": 1, "label": "North"}, {"value": 2, "label": "South"}]
    # a number that names a row, and formulas that no summary reads, are for who asks for more
    for name in ("households.household_id", "persons.household", "households.home_zone", "households.has_car"):
        assert at[name]["more"], name
    for name in at:  # each can be asked for
        table, _, column = name.partition(".")
        assert index.values(table, column, {}), name


def test_the_values_of_a_column(run, plain, monkeypatch):
    index, masks = opened(run), {"households": "income < 60000"}
    kept = plain.project._following("persons", {"ptype"}).join(plain.kept(masks)["persons"], on="person_id")
    want = kept["ptype"].value_counts().sort("ptype")
    values = index.values("persons", "ptype", index.masks(masks))
    text = {1: "works", 2: "studies", 3: "at home"}
    said = [{"value": v, "label": text[v], "rows": n} for v, n in want.iter_rows()]
    assert values == {"values": said, "more": 0, "empty": 0}
    how = index.values("trips", "how", {})["values"]
    assert [v["rows"] for v in how] == sorted((v["rows"] for v in how), reverse=True) and how[0]["label"] == how[0][
        "value"
    ]
    assert [v["label"] for v in index.values("households", "home_zone.county", {})["values"]] == ["North", "South"]
    # many numbers that each have a text are listed too, the most common first
    monkeypatch.setattr(filter_choices, "MOST", 2)
    said = index.values("persons", "ptype", {})["values"]
    assert {v["label"] for v in said} == {"works", "studies", "at home"}
    assert [v["rows"] for v in said] == sorted((v["rows"] for v in said), reverse=True)
    monkeypatch.undo()
    miles = plain.project.view("trips")["miles"]
    ends = {"low": miles.min(), "high": miles.max(), "empty": miles.null_count()}
    assert miles.null_count() and index.values("trips", "miles", {}) == ends
    monkeypatch.setattr(columns, "MOST", 5)
    for each in (index, Index(plain.project)):  # the second holds the values, and not numbers of them
        assert each.values("trips", "miles", {}) == ends
        assert each.values("trips", "miles", each.masks({"trips": "miles < 0"})) == {
            "values": [],
            "more": 0,
            "empty": 0,
        }
    with pytest.raises(SpecError, match="households has no column 'incme'; did you mean 'income'?"):
        index.values("households", "incme", {})


def test_rows_without_a_value_are_counted_and_asked_for(run, plain):
    """In a column of numbers, of text and of a link, and at the end of a path; every other comparison leaves them out."""
    index, project = opened(run), plain.project

    def kept(table: str, text: str) -> int:
        return index.rows(index.masks({table: text}))[table][0]

    zones = project.view("zones").select("zone_id", "county")
    at = {
        ("persons", "work_zone"): project.view("persons")["work_zone"],
        ("persons", "work_zone.county"): project.view("persons").join(
            zones, left_on="work_zone", right_on="zone_id", how="left"
        )["county"],
        ("tours", "purpose"): project.view("tours")["purpose"],
        ("trips", "miles"): project.view("trips")["miles"],
        ("trips", "how"): project.view("trips")["how"],
    }
    for (table, column), held in at.items():
        none, one = held.null_count(), held.drop_nulls()[0]

        assert none and index.values(table, column, {})["empty"] == none == kept(table, f"isnull({column})")
        assert kept(table, f"not isnull({column})") == len(held) - none
        assert kept(table, f"{column} != {one!r}") + kept(table, f"{column} == {one!r}") == len(held) - none
        masks = index.masks({table: f"not isnull({column})"})
        assert index.values(table, column, masks)["empty"] == 0


def test_a_value_that_no_row_has_is_told(run):
    index = opened(run)
    assert index.notes({"trips": "how in ['BUS', 'walk'] or purpose == 'Shop'", "households": "size == 2"}) == [
        "no trips have how 'walk'; did you mean 'WALK'?",
        "no trips have purpose 'Shop'; did you mean 'shop'?",
    ]
    none = index.values("persons", "work_zone", {})["empty"]
    assert index.notes({"persons": "work_zone == -1 and age != 200"}) == [
        f"no persons have work_zone -1; {none} have no value there, which isnull(work_zone) asks for",
        "no persons have age 200",
    ]
    many = index.notes({"persons": f"ptype in {[1, 7, *range(20, 5000)]}", "households": "home_zone.county == 2"})
    assert many == [
        *(f"no persons have ptype {k}" for k in (7, 20, 21)),
        "no persons have some more of the values that ptype is compared with",
    ]


def test_spaces_in_quotes_are_part_of_a_filter(run):
    index = opened(run)
    assert index.rows(index.masks({"vehicles": "body  ==  'Van'"}))["vehicles"][0]
    for text in ("body == 'Van '", "body == 'V  an' or  body == 'Van '"):
        assert index.masks({"vehicles": text}).asked[0] == (("vehicles", text.replace("or  ", "or ")),)
        assert not index.rows(index.masks({"vehicles": text}))["vehicles"][0]


# ---------------------------------------------------------------- a whole region's models
@pytest.mark.slow
def test_every_panel_of_the_mtc_starter(starter_run):
    """All models and summaries of the starter, on the slice of prototype_mtc, under filters at each level."""
    run = starter_run / "runs" / "base"
    plain, index = Plain(Project.load(run)), opened(run)
    assert set(index.shown.left_out) == {"accessibility_peak", "accessibility_offpeak"}
    for name, table in index.tables({}).items():
        panel = index.shown.shown[name]
        if panel.step is not None:
            assert table.rows, f"{name} counts nobody"
            assert not table.frame.null_count().sum_horizontal().sum(), f"{name} counts rows it did not choose for"
    for filters in (
        {},
        {"households": "auto_ownership > 0 and home_zone_id.county_id == 1", "trips": "trip_mode != 'WALK'"},
        {"persons": "ptype == 1 and workplace_zone_id.area_type < 2", "tours": "tour_category != 'atwork'"},
        {"households": "income < -10000000"},
    ):
        check(index, plain, filters)
