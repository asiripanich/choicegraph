"""The results of a study: ranges of made-up results, what moves them, and the files, lines and page made of them
(core.study_results)."""

import json
from html.parser import HTMLParser

import numpy as np
import polars as pl
import pytest
from rich.cells import cell_len

from choicegraph.cli import main
from choicegraph.core import study_results
from choicegraph.core.reporting.colour import bare, mark
from choicegraph.core.saved.study_ranges import Grid, beside, changes, numbers, ranges, runs_needed
from choicegraph.core.settings.studies import ESTIMATED
from choicegraph.core.study_results import report, write
from choicegraph.errors import SpecError
from citydata import copy_city

NAMES = np.array(["low", "middle", "high"])


def lines(found) -> list[str]:
    """What is printed, without its colours."""
    return [bare(line) for line in study_results.lines(found)]


def draws(n, inputs):
    """n values from -1 to 1 of each input, one in each n-th of the way."""
    rng = np.random.default_rng(1)
    return {name: 2 * (rng.permutation(n) + rng.random(n)) / n - 1 for name in inputs}


def run(**numbers_of):
    """What `numbers` gives of a run: a total for each name, or a table for each dict of its rows."""
    rows = []
    for name, x in numbers_of.items():
        if isinstance(x, dict):
            value = "mean" if name.startswith("mean") else "count"
            rows += [(name, json.dumps({"mode": k}), value, float(v)) for k, v in x.items()]
        else:
            rows.append(("totals", name.replace("_", " "), "total", float(x)))
    return pl.DataFrame(rows, schema=["table", "row", "value", "number"], orient="row")


def cells(grid):
    """(table, mode) or a total's name -> its number in each run of a Grid."""
    names = [
        r["row"] if r["table"] == "totals" else (r["table"], json.loads(r["row"])["mode"]) for r in grid.rows.to_dicts()
    ]
    return dict(zip(names, grid.number.tolist(), strict=True))


def fitted(inputs, **results):
    """input -> share and effect, and what they explain together, of each result (an array over the drawn runs)."""
    n = len(next(iter(results.values())))
    found = ranges(
        {
            0: run(**dict.fromkeys(results, 0)),
            **{k + 1: run(**{r: y[k] for r, y in results.items()}) for k in range(n)},
        },
        inputs,
    )
    out = {}
    for r in found.ranges.iter_rows(named=True):
        mine = found.effects.filter(row=r["row"])
        out[r["row"].replace(" ", "_")] = (mine["share"].to_list(), mine["effect"].to_list(), r)
    return out


def test_the_shares_of_results_whose_shares_are_known():
    x = draws(200, "abcd")
    a, b, c, d = x.values()
    names = NAMES[((d + 1) * 1.5).astype(int)]
    level = np.select([names == "low", names == "middle"], [0.0, 1.0], 3.0)
    got = fitted(
        {**x, "d": names},
        line=3 * a - b,
        square=a + 2 * b**2,
        names=2 * a + level,
        together=a * b,
        product=(3 + a) * (3 + b),
        still=np.full(200, 7.0),
    )
    shares, effects, r = got["line"]
    assert shares == pytest.approx([0.9, 0.1, 0, 0], abs=0.02) and r["explained"] == pytest.approx(1)
    assert effects == pytest.approx([3 * 1.8, -1.8, 0, 0], abs=0.05) and (r["moved_by"], r["share"]) == ("a", shares[0])
    assert got["square"][0] == pytest.approx([1 / 3 / (1 / 3 + 16 / 45), 16 / 45 / (1 / 3 + 16 / 45), 0, 0], abs=0.03)
    spread = np.var([0, 1, 3])
    assert got["names"][0] == pytest.approx([4 / 3 / (4 / 3 + spread), 0, 0, spread / (4 / 3 + spread)], abs=0.03)
    assert got["names"][1][3] == pytest.approx(3)  # from low to high
    assert got["together"][2]["explained"] < 0.1  # no input moves it alone
    assert got["product"][0][:2] == pytest.approx([3 / (6 + 1 / 9)] * 2, abs=0.04)  # nearly a sum of the two
    assert got["still"] == ([], [], {**got["still"][2], "share": None, "moved_by": None, "explained": None, "sd": 0.0})


def test_the_estimated_coefficients_have_what_the_other_inputs_leave_over():
    """They are drawn anew in every run, so no fit can follow them: 3 parts in 4 of y are theirs, all of z, none of x."""
    n = 400
    a = draws(n, "a")["a"]
    e = np.random.default_rng(2).normal(size=n)
    y = a / a.std() + np.sqrt(3) * e
    got = fitted({"a": a, ESTIMATED: np.arange(n)}, x=a, y=y, z=e)
    for name, share in {"x": (1, 0), "y": (0.25, 0.75), "z": (0, 1)}.items():
        shares, effect, r = got[name]
        assert shares == pytest.approx(share, abs=0.05) and sum(shares) == pytest.approx(1) == r["explained"]
        assert r["moved_by"] == ("a" if share[0] > share[1] else ESTIMATED)
        assert effect[1] == pytest.approx(0 if name == "x" else r["high"] - r["low"], rel=0.2, abs=1e-3)
    (_, r), few = [(s, r) for s, _, r in fitted({ESTIMATED: np.arange(4)}, y=e[:4]).values()][0], runs_needed
    assert r["moved_by"] == ESTIMATED and r["share"] == 1 and few({ESTIMATED: e, "a": a}) == few({"a": a})


@pytest.mark.parametrize(("n", "mean", "largest"), [(12, 0.094, 0.56), (30, 0.034, 0.21), (100, 0.02, 0.09)])
def test_the_share_that_chance_gives_an_input(n, mean, largest):
    """A result of noise alone gives each of 5 inputs 3.4% on average with 30 runs, and 2% with 100; the largest of the
    five is under 21% and 9% in 19 of 20 studies. `chance` is what one input stays under in 19 of 20, also when few
    runs are left over after the fit."""
    noise = np.random.default_rng(0).normal(size=(3000, n))
    x = draws(n, "abcde")
    runs = {
        k + 1: pl.DataFrame({"table": "totals", "row": range(3000), "value": "total", "number": noise[:, k]})
        for k in range(n)
    }
    found = ranges({k: df.with_columns(pl.col("row").cast(pl.String)) for k, df in runs.items()}, x)
    share = found.effects["share"].to_numpy().reshape(-1, 5)
    assert share.mean() == pytest.approx(mean, abs=0.004)
    assert np.percentile(share.max(1), 95) == pytest.approx(largest, abs=0.02)
    assert (found.effects["share"] > found.effects["chance"]).mean() == pytest.approx(0.05, abs=0.01)
    assert found.ranges["moved_by"].count() < 0.1 * 3000


def test_inputs_that_go_together_by_chance_share_only_what_both_move():
    x = draws(60, "ab")
    x["b"] = 0.4 * x["a"] + 0.6 * x["b"]  # correlated 0.55
    got = fitted(x, both=x["a"] + x["b"], one=x["a"])
    assert got["one"][0] == pytest.approx([1, 0], abs=1e-6)
    assert sum(got["both"][0]) == pytest.approx(1)
    same = fitted({"a": x["a"], "b": x["a"]}, y=x["a"])  # two names of one draw
    assert same["y"][0] == pytest.approx([0.5, 0.5])


def test_the_range_is_90_in_100_runs_or_all_of_a_few():
    x = {"a": np.arange(1.0, 101)}
    many = ranges({k: run(trips=k) for k in range(101)}, x)
    r = many.ranges.row(0, named=True)
    assert (many.runs, r["project"], r["low"], r["middle"], r["high"]) == (100, 0, 5.95, 50.5, 95.05)
    few = ranges({k: run(trips=k) for k in range(20)}, {"a": x["a"][:19]})
    r = few.ranges.row(0, named=True)
    assert (r["low"], r["middle"], r["high"], r["up"], r["down"]) == (1, 10, 19, 19, 0)
    assert (
        "90 in 100 runs lie between" in lines({"base": many})[0]
        and "all 19 runs lie between" in lines({"base": few})[0]
    )


def test_a_row_a_run_lacks_counts_0_in_a_count_and_is_left_out_of_a_mean():
    runs = {k: run(trips={"walk": k, "car": 10}, mean_miles={"walk": k, "car": 2}) for k in range(13)}
    runs[5] = run(trips={"car": 10}, mean_miles={"car": 2})
    found = ranges(runs, {"a": np.arange(1.0, 13)})
    got = {(r["table"], json.loads(r["row"])["mode"]): r for r in found.ranges.iter_rows(named=True)}
    assert (got["trips", "walk"]["low"], got["trips", "walk"]["runs"]) == (0, 12)
    assert (got["mean_miles", "walk"]["low"], got["mean_miles", "walk"]["runs"]) == (1, 11)
    assert got["mean_miles", "walk"]["explained"] == pytest.approx(1) and got["trips", "walk"]["explained"] < 1
    change = changes(Grid.of({k: runs[k] for k in (0, 4, 5)}), Grid.of(dict.fromkeys((0, 4, 5, 6), runs[0])))
    assert change.runs == [0, 4, 5]
    assert cells(change)["trips", "walk"] == [0, 4, 0] and cells(change)["trips", "car"] == [0, 0, 0]
    assert cells(change)["mean_miles", "walk"] == pytest.approx([0, 4, np.nan], nan_ok=True)
    with pytest.raises(ValueError, match="input a: 3 values for 2 drawn runs"):
        ranges(change, {"a": np.arange(3)})


def test_a_mean_that_only_the_scenario_has_is_no_change_of_0():
    base = {k: run(trips={"car": 10}, mean_miles={"car": 2}) for k in range(3)}
    free = {k: run(trips={"car": 9, "bus": 1 + k}, mean_miles={"car": 2, "bus": 7}) for k in range(3)}
    got = cells(changes(Grid.of(free), Grid.of(base)))
    assert got == {
        ("trips", "car"): [-1, -1, -1], ("trips", "bus"): [1, 2, 3], ("mean_miles", "car"): [0, 0, 0],
    }  # fmt: skip
    riders = pl.DataFrame(
        {"table": "transit", "row": '{"mode": "ferry"}', "value": "boardings", "number": [40.0]}
    )  # a sum, though it isn't called one
    assert cells(changes(Grid.of({0: pl.concat([free[0], riders])}), Grid.of(base)))["transit", "ferry"] == [40]


def test_a_share_of_nobody_is_left_out_of_a_run_and_does_not_count_0():
    def shares(**of):
        rows = [("modes", json.dumps({"mode": k}), "share", v) for k, v in of.items()]
        return pl.DataFrame(rows, schema=["table", "row", "value", "number"], orient="row")

    grid = Grid.of({0: shares(car=0.5, walk=0.5), 1: shares(car=1.0), 2: shares().cast(shares(car=1.0).schema)})
    got = cells(grid)
    assert got["modes", "car"] == pytest.approx([0.5, 1, np.nan], nan_ok=True)
    assert got["modes", "walk"] == pytest.approx([0.5, 0, np.nan], nan_ok=True)
    change = cells(changes(Grid.of(dict.fromkeys(range(3), shares(car=1.0))), grid))
    assert change["modes", "walk"] == pytest.approx([-0.5, 0, np.nan], nan_ok=True)


def test_a_share_within_a_group_that_nobody_is_in_is_left_out_of_a_run():
    def shares(**of):
        rows = [
            ("modes", json.dumps({"cars": k, "mode": mode}), value, x)
            for k, its in of.items()
            for mode, n in its.items()
            for value, x in (("count", n), ("share", n / sum(its.values())))
        ]
        return pl.DataFrame(rows, schema=["table", "row", "value", "number"], orient="row", strict=False)

    def of_none(grid):
        return dict(zip(grid.rows.select("row", "value").rows(), grid.number.tolist(), strict=True))

    runs = {
        0: shares(none={"bus": 1, "walk": 1}, one={"bus": 2}),
        1: shares(none={"bus": 3}),
        2: shares(one={"bus": 1}),
    }
    grid, none = Grid.of(runs, {"modes": ["cars"]}), json.dumps({"cars": "none", "mode": "walk"})
    assert of_none(grid)[none, "count"] == [1, 0, 0]
    assert of_none(grid)[none, "share"] == pytest.approx([0.5, 0, np.nan], nan_ok=True)
    change = changes(Grid.of(dict.fromkeys(range(3), runs[0]), {"modes": ["cars"]}), grid)
    assert of_none(change)[none, "share"] == pytest.approx([0, 0.5, np.nan], nan_ok=True)
    found = ranges(grid, {"a": np.array([1.0, 2])}).ranges.filter(row=none)
    assert dict(found.select("value", "runs").iter_rows()) == {"count": 2, "share": 1}


def test_the_grid_of_runs_read_from_their_files_one_by_one(tmp_path):
    runs = {k: run(b=k, trips={"car": k}) if k % 2 else run(a=1, b=k) for k in range(4)}
    for k, df in runs.items():
        df.write_parquet(tmp_path / f"{k}.parquet")
    files = Grid.of({k: tmp_path / f"{k}.parquet" for k in reversed(runs)})
    assert files.runs == [0, 1, 2, 3]
    want = {"a": [1, np.nan, 1, np.nan], "b": [0, 1, 2, 3], ("trips", "car"): [0, 1, 0, 3]}
    got = cells(files)
    assert list(got) == list(want) and all(got[k] == pytest.approx(want[k], nan_ok=True) for k in want)


def test_a_study_with_no_drawn_run_yet_says_so(tmp_path):
    for runs in ({}, {0: run(trips=3)}):
        found = {
            "base": ranges(runs, {"a": np.array([])}),
            beside("free"): ranges(changes(Grid.of({}), Grid.of(runs)), {}),
        }
        assert lines(found)[0] == "no drawn run has finished yet"
        write(found, tmp_path)
        assert "No drawn run has finished yet." in report(found, {"a": np.array([])}, {}, tmp_path).read_text(
            encoding="utf-8"
        )


def test_the_runs_it_takes_to_say_what_moves_a_result():
    x = {**draws(12, "ab"), "still": np.ones(12), "land": NAMES[np.arange(12) % 3]}
    assert runs_needed(x) == 2 * (1 + 2 + 1 + 2) == ranges({k: run(y=k) for k in range(13)}, x).needed
    assert runs_needed({}) == 2


def test_no_input_is_named_for_what_chance_or_all_of_them_give(tmp_path):
    x = draws(40, "abcdef")
    y = {"noise": np.random.default_rng(5).normal(size=40), "together": x["a"] * x["b"], "one": x["c"]}
    found = {
        "base": ranges(
            {0: run(**dict.fromkeys(y, 1)), **{k + 1: run(**{n: v[k] for n, v in y.items()}) for k in range(40)}}, x
        )
    }
    out = {line.split()[0]: line for line in lines(found)[1:]}
    assert out["noise"].endswith("no one input ?") and out["together"].endswith("no one input ?")
    assert out["one"].endswith("   c 100%")
    rows = pl.read_csv(write(found, tmp_path)[0]).select("row", "moved_by", "share", "runs").rows()
    assert rows == [("noise", None, None, 40), ("together", None, None, 40), ("one", "c", 1, 40)]
    one = {"base": ranges({k: run(y=[7, 0, 3, 9, 1, 8, 2][k % 7]) for k in range(29)}, {"a": np.arange(28.0)})}
    assert lines(one)[-1].startswith("? less than half of this follows the input:")


def test_what_a_run_cost_and_its_loop_passes_are_no_results():
    def one(k):
        cost = pl.DataFrame(
            {
                "table": "totals",
                "row": ["loop passes: main", "households skipped"],
                "value": "total",
                "number": [3.0 + k, k],
            },
            schema_overrides={"number": pl.Float64},
        )
        return pl.concat([cost, run(trips=100 + k)])

    out = lines({"base": ranges({k: one(k) for k in range(8)}, {"a": np.arange(7.0)})})
    assert out[1].startswith("trips ") and not any("passes" in line for line in out)
    assert "the runs left households out: 0 in the project's own, 1 to 7 in the others (see run.log)" in out


@pytest.fixture()
def study():
    """30 runs of a base and of free transit: fares move the riders, cost moves the miles, and `odd` takes both."""
    n = 30
    x = {**draws(n, ["fares", "cost"]), "land": NAMES[np.arange(n) % 2]}

    def one(fares, cost, free):
        riders, miles = 1000 * (1.2 if free else 1 - 0.1 * fares) + 20 * cost, 50_000 - 2_000 * cost
        modes = {"car": miles / 10, "bus": riders, "<b>bold</b>": 100, "odd": 50 + 40 * fares * cost}
        zones = {str(z): z + round(5 * cost) for z in range(30)}
        return run(
            vehicle_distance=miles, transit_boardings=riders, seconds=n, people=500, trips_by_mode=modes, by_zone=zones
        )

    def runs(free):
        return {0: one(0, 0, free), **{k + 1: one(x["fares"][k], x["cost"][k], free) for k in range(n)}}

    base, free = runs(False), runs(True)
    change = ranges(changes(Grid.of(free), Grid.of(base)), x)
    return {"base": ranges(base, x), "free": ranges(free, x), beside("free"): change}, x


def test_the_printed_lines_say_the_range_what_moves_it_and_the_change_beside_the_base(study):
    found, x = study
    out = [" ".join(line.split()) for line in lines(found)]
    marked = "\n".join(study_results.lines(found))
    assert (
        mark("strong", "trips_by_mode (count)") in marked
        and mark("strong", "free beside the base, same draws") in marked
    )
    assert out[0] == "project 90 in 100 runs lie between moved most by"
    assert out[1] == "vehicle distance 50,000 48,200 and 51,700 cost 100%"
    assert out[2].startswith("transit boardings 1,000 9") and "fares 9" in out[2]
    assert out[3] == "trips_by_mode (count)" and out[4].startswith("car 5,000") and out[6].endswith("?")
    assert "2 of 37 results are the same in every run, and are left out" in out
    assert "more tables: 1 by zone, by hour or by two columns; every table is in ranges/" in out
    i = out.index("free beside the base, same draws")
    assert out[i + 2].startswith("transit boardings +200 +110 and +290 up in 30 of 30 runs fares 100%")
    assert out[-2] == "35 of 37 results do not change in any run, and are left out"
    assert out[-1].startswith("? less than half of this comes from the inputs one by one")
    assert not any("seconds" in line or "people" in line for line in out)
    few = {"base": ranges({k: run(trips=k) for k in range(4)}, {"a": np.arange(3.0)})}
    assert lines(few)[-1] == "what moves a result takes 4 runs to say with these inputs; there are 3"
    short = {"base": found["base"], beside("free"): few["base"]}
    assert lines(short)[-1].startswith("? less") and lines(short)[-2].endswith("there are 3 of free")


def test_a_scenario_shows_the_shares_that_it_changes_most():
    """Not the first by name, and not the one that chance moves most beside its whole."""

    def one(k, bus):
        shares = {"cars": {"0": 0.5 + 0.002 * k, "1": 0.5 - 0.002 * k}, "trips": {"car": 0.9 - bus, "bus": 0.1 + bus}}
        return pl.concat([run(**{t: v}).with_columns(value=pl.lit("share")) for t, v in shares.items()])

    x = {"fares": np.linspace(-1, 1, 12)}
    base = Grid.of({k: one(k % 3, 0.0) for k in range(13)})
    free = Grid.of({k: one(k % 2, 0.05 + 0.001 * k) for k in range(13)})
    out = lines({"base": ranges(base, x), beside("free"): ranges(changes(free, base), x)})
    beside_it = out[out.index("free beside the base, same draws") :]
    assert any(line.startswith("trips (share)") for line in beside_it)
    assert not any(line.startswith("cars (share)") for line in beside_it)


def test_the_printed_numbers_keep_a_small_bound_and_the_sign_of_most_runs():
    x = {"a": np.arange(12.0)}
    small = [
        line.split()
        for line in lines({"base": ranges({k: run(y=1 if k else 300, z=k * 100 + 3.4) for k in range(13)}, x)})
    ]
    assert small[1][:5] == ["y", "300", "1", "and", "1"]
    low = lines({"base": ranges({k: run(y=[0.04, 0.04, 310.3][min(k, 2)]) for k in range(13)}, x)})[1].split()
    assert low[:5] == ["y", "0.04", "0.04", "and", "310"]  # not 0, which no run came near
    turns = {k: run(up_or_down=(-1) ** k * (k > 0), stays=5 * (k == 0), wide=k) for k in range(13)}
    out = lines({"base": ranges(turns, x), beside("free"): ranges(turns, x)})
    out = [" ".join(line.split()) for line in out[out.index("free beside the base, same draws") :]]
    assert "up in 6, down in 6 of 12 runs" in out[2] and "no change in any run" in out[3] and "up in 12 of 12" in out[4]
    thai = lines({"base": ranges({k: run(ค่าที่=k, ab=k, 北京=k) for k in range(13)}, x)})
    assert [cell_len(line[: line.index(" and")]) for line in thai[1:4]] == [
        cell_len(thai[1][: thai[1].index(" and")])
    ] * 3


def test_the_files_have_the_group_columns_and_a_row_for_each_scenario(study, tmp_path):
    found, _ = study
    paths = write(found, tmp_path)
    assert [p.relative_to(tmp_path).as_posix() for p in paths] == [
        "ranges/totals.csv", "ranges/trips_by_mode.csv", "ranges/by_zone.csv", "effects.csv",
    ]  # fmt: skip
    modes = pl.read_csv(paths[1])
    assert modes.columns[:4] == ["scenario", "mode", "value", "project"] and modes.height == 12
    assert modes["scenario"].unique(maintain_order=True).to_list() == ["base", "free", "free beside base"]
    totals = pl.read_csv(paths[0]).filter(scenario="base", row="vehicle distance").row(0, named=True)
    assert (totals["project"], totals["moved_by"], totals["share"]) == (50_000, "cost", 1)
    effects = pl.read_csv(paths[3])
    assert effects.columns == ["scenario", "table", "row", "value", "input", "effect", "share", "chance"]
    assert "mode car" in effects["row"].to_list() and "vehicle distance" in effects["row"].to_list()


class Words(HTMLParser):
    """The words of a page, and the tags that are open at its end."""

    def __init__(self, page: str):
        super().__init__()
        self.said, self.open = "", []
        self.feed(page)

    def handle_data(self, data):
        self.said += data

    def handle_starttag(self, tag, attrs):
        if tag not in ("meta", "br", "wbr"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag


def test_the_page_stands_alone_and_says_the_main_results(study, tmp_path):
    found, x = study
    path = report(found, x, {"name": "fares", "description": "How far?", "varies": {"fares": "from -20%"}}, tmp_path)
    text = path.read_text(encoding="utf-8")
    words = Words(text)
    assert path == tmp_path / "report.html" and not words.open
    assert "<script" not in text and "http" not in text and "<b>bold" not in text  # a name is text, not HTML
    for said in (
        "How far?",
        "The project ran once as it is and 30 times with other values of 3 inputs.",
        "and fares moves it most",
        "free beside the base",
        "up in 30 of 30 runs",
        "low in 15 runs, middle in 15 runs",
        "The inputs and their ranges",
    ):
        assert said in words.said


def test_the_page_draws_what_a_scenario_changes_even_when_the_base_has_none_of_it(tmp_path):
    n = 12
    x = {"a": np.arange(float(n))}
    base = Grid.of({k: run(trips=100, still=7, riders={"car": 50 + k, "bus": 50}) for k in range(n + 1)})
    free = {k: run(trips=90 - k, still=8, riders={"car": 50 + k, "bus": 50, "ferry": 20 + k}) for k in range(n + 1)}
    found = {"base": ranges(base, x), beside("free"): ranges(changes(Grid.of(free), base), x)}
    words = Words(report(found, x, {}, tmp_path).read_text(encoding="utf-8")).said
    page = words[words.index("free beside the base") : words.index("Every table")]
    assert "tripsas it is \u221210" in page and "stillas it is +1" in page  # the base's trips and still never move
    assert "ferryas it is +20" in page and "bus" not in page
    assert "A result without a bar is 0 in the project, so it has no percent." in page
    del free[0]  # the scenario's own first run failed
    found[beside("free")] = ranges(changes(Grid.of(free), base), x)
    words = Words(report(found, x, {}, tmp_path).read_text(encoding="utf-8")).said
    page = words[words.index("free beside the base") : words.index("Every table")]
    assert "tripsas it is -" in page and "all 12 runs lie between \u221222 to \u221211" in page


@pytest.fixture()
def finished(tmp_path):
    def make(name, **summaries):
        folder = tmp_path / name
        (folder / "outputs" / "p" / "summaries").mkdir(parents=True)
        (folder / "run.json").write_text('{"status": "finished", "seconds": 5}')
        for summary, text in summaries.items():
            (folder / "outputs" / "p" / "summaries" / f"{summary}.csv").write_text(text)
        return folder

    return make


@pytest.mark.parametrize(
    ("project", "drawn"),
    [
        ("1,100\n2,50\nunknown,1\n", "1,110\n2,55\n"),
        ("1,100\n2,50\n", "1.0,110\n2.0,55\n2.5,1\n"),
        ("true,100\nfalse,50\n", "true,110\nfalse,55\nmaybe,1\n"),
        ("01,100\n02,50\nn/a,1\n", "01,110\n02,55\n"),
    ],
)
def test_a_group_is_one_whatever_type_its_column_has_in_a_run(finished, project, drawn):
    first = numbers(finished("a", sizes=f"size,count\n{project}"))
    found = ranges({0: first, 1: numbers(finished("b", sizes=f"size,count\n{drawn}"), first)}, {}).ranges
    rows = found.filter(pl.col("table") == "sizes").select("project", "low", "high").rows()
    assert rows[:2] == [(100, 110, 110), (50, 55, 55)] and len(rows) == 3


def test_a_group_column_called_row(finished, tmp_path):
    first = numbers(finished("a", by="row,count\nA,100\nB,50\n"))
    second = numbers(finished("b", by="row,count\nA,101\nB,51\n"), first)
    files = write({"base": ranges({0: first, 1: second}, {})}, tmp_path)
    by = pl.read_csv(next(p for p in files if p.name == "by.csv"))
    assert by.select("row", "project", "low").rows() == [("A", 100, 101), ("B", 50, 51)]


def test_a_share_is_at_most_all_of_it():
    x = {"a": np.array([-0.9, -0.6, -0.2, 0.1, 0.3, 0.5, 0.8, 1.0])}
    x["b"] = x["a"] + np.array([0.3, -0.3, 0.2, -0.2, 0.2, -0.3, 0.3, -0.2])
    share = fitted(x, y=x["a"] - 0.3 * x["b"])["y"][0]
    assert share == pytest.approx([1, 0]) and max(share) <= 1


def test_the_page_of_results_that_differ_by_rounding_alone(tmp_path):
    """Most runs give 0.3 or 0.1 + 0.2, and two of the hundred 0.31."""
    x = draws(100, "a")
    minutes = {k: 0.31 if k in (3, 70) else 0.3 if k % 2 else 0.1 + 0.2 for k in range(101)}
    found = {"base": ranges({k: run(trips=100 + k, mean_trip={"car": m, "bus": m}) for k, m in minutes.items()}, x)}
    page = report(found, x, {"name": "s"}, tmp_path).read_text(encoding="utf-8")
    assert "0.3000" in page and "0.30000" not in "\n".join([page, *lines(found)])


def test_totals_that_only_seem_to_move_alike_are_rows_of_their_own(tmp_path):
    """Those that move in fewer than 5 runs of 100 have the range 0 to 0, and those that a scenario takes to 0 one end."""
    x = draws(100, "a")
    base = {k: run(ferry=50, toll=20, moved=1000 + 5 * (k in (3, 50)), school=77 + (k == 9)) for k in range(101)}
    free = {k: run(ferry=0, toll=0, moved=1000, school=77) for k in range(101)}
    change = ranges(changes(Grid.of(free), Grid.of(base)), x)
    page = report({"base": ranges(base, x), beside("free"): change}, x, {"name": "s"}, tmp_path).read_text(
        encoding="utf-8"
    )
    assert "ferry, toll" not in page and "moved, school" not in page and "−20" in page and "77" in page


def test_the_names_of_the_tables_and_the_rows_are_the_same_in_every_run(finished, tmp_path):
    odd = {
        "roads": "zone,count\n7,1\n8,2\n", "seconds": "count\n4\n", "totals": "zone,count\n1,2\n2,3\n",
        "totals_summary": "zone,count\n1,4\n2,5\n",
    }  # fmt: skip
    first = numbers(finished("a", **odd, trips="mode,lanes,count\ncar,1,10\nbus,2,20\n"))
    assert first.filter(table="totals").select("row", "number").rows() == [("seconds", 5), ("seconds_summary", 4)]
    assert set(first["table"]) == {
        "totals", "roads_summary", "seconds", "totals_summary_summary", "totals_summary", "trips"
    }  # fmt: skip
    # with its rows alone, the second run's trips would go by mode and lanes, and no row would be the first's
    second = numbers(finished("b", trips="mode,lanes,count\ncar,1,11\ncar,2,4\nbus,2,21\n"), first)
    trips = second.filter(table="trips", value="count").select("row", "number").rows()
    assert trips == [('{"mode": "car"}', 11), ('{"mode": "car", "row": 2}', 4), ('{"mode": "bus"}', 21)]
    found = ranges({0: first, 1: second}, {})
    assert found.ranges.filter(row='{"mode": "bus"}', value="count").select("project", "low").rows() == [(20, 21)]
    text = pl.read_csv(next(p for p in write({"base": found}, tmp_path) if p.name == "trips.csv"))
    assert text.columns[:4] == ["scenario", "mode", "row", "value"]


def test_the_numbers_of_two_runs_of_the_city(tmp_path):
    proj = copy_city(tmp_path / "city")
    (proj / "constants.yaml").write_text("walk_limit: 3\n")
    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text().replace("od.dist <= 3", "od.dist <= c.walk_limit"))
    (proj / "scenarios").mkdir()
    (proj / "scenarios" / "short.yaml").write_text("constants: {walk_limit: 0.5}\n")
    options = ["--option", "households=30", "-q", "--no-compile"]
    assert main(["run", str(proj), *options]) == 0
    assert main(["run", str(proj), "--scenario", "short", *options]) == 0
    base, short = (numbers(proj / "runs" / name) for name in ("base", "short"))
    assert {"seconds", "peak memory (GB)", "households skipped"} <= set(base.filter(table="totals")["row"])
    folder = proj / "runs" / "base" / "outputs" / "travel" / "summaries"
    for name, keys in (("tour_periods", ["purpose", "period"]), ("household_income", ["lo", "hi"])):
        summary = pl.read_csv(folder / f"{name}.csv")
        rows = base.filter(table=name, value="count")
        assert rows["number"].to_list() == summary["count"].to_list()
        assert [json.loads(r) for r in rows["row"]] == summary.select(keys).to_dicts()
    found = ranges({0: base, 1: short}, {"walk_limit": np.array([0.5])})
    assert found.runs == 1 and found.effects.height == 0 and found.ranges["project"].null_count() == 0
    (proj / "runs" / "base" / "run.json").write_text('{"status": "failed"}')
    with pytest.raises(SpecError, match="the run is failed; a study reads finished runs"):
        numbers(proj / "runs" / "base")
