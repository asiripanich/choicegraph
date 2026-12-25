"""The results of a study: ranges of made-up results, what moves them, and the files, lines and page made of them
(core.study_results)."""

import json
from html.parser import HTMLParser

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.study_results import beside, changes, lines, numbers, ranges, report, write
from choicegraph.errors import SpecError
from citydata import copy_city

NAMES = np.array(["low", "middle", "high"])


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


@pytest.mark.parametrize(("n", "mean", "largest"), [(30, 0.034, 0.21), (100, 0.02, 0.09)])
def test_the_share_that_chance_gives_an_input(n, mean, largest):
    """A result of noise alone gives each of 5 inputs 3.4% on average with 30 runs, and 2% with 100; the largest of the
    five is under 21% and 9% in 19 of 20 studies. `chance` is what one input stays under in 19 of 20."""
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
    assert (found.effects["share"] > found.effects["chance"]).mean() == pytest.approx(0.06, abs=0.02)
    assert found.ranges["explained"].mean() < 0.06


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
    assert (r["low"], r["middle"], r["high"], r["same_sign"]) == (1, 10, 19, 19)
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
    change = changes({k: runs[k] for k in (0, 4, 5)}, dict.fromkeys((0, 4, 5, 6), runs[0]))
    assert list(change) == [0, 4, 5]
    assert change[5].filter(table="trips")["number"].to_list() == [0, 0] and change[5].height == 3
    assert change[4].filter(table="mean_miles")["number"].to_list() == [4, 0]
    with pytest.raises(ValueError, match="input a: 3 values for 2 drawn runs"):
        ranges(change, {"a": np.arange(3)})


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
    change = ranges(changes(free, base), x)
    return {"base": ranges(base, x), "free": ranges(free, x), beside("free"): change}, x


def test_the_printed_lines_say_the_range_what_moves_it_and_the_change_beside_the_base(study):
    found, x = study
    out = [" ".join(line.split()) for line in lines(found)]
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
    few = {"base": ranges({k: run(trips=k) for k in range(4)}, {"a": np.arange(3.0), "b": np.ones(3)})}
    assert lines(few)[-1] == "what moves a result takes 4 runs to say with these inputs; there are 3"


def test_the_files_have_the_group_columns_and_a_row_for_each_scenario(study, tmp_path):
    found, _ = study
    paths = write(found, tmp_path)
    assert [str(p.relative_to(tmp_path)) for p in paths] == [
        "ranges/totals.csv", "ranges/trips_by_mode.csv", "ranges/by_zone.csv", "effects.csv",
    ]  # fmt: skip
    modes = pl.read_csv(paths[1])
    assert modes.columns[:4] == ["scenario", "mode", "value", "project"] and modes.height == 12
    assert modes["scenario"].unique(maintain_order=True).to_list() == ["base", "free", "free beside base"]
    totals = pl.read_csv(paths[0]).filter(scenario="base", row="vehicle distance").row(0, named=True)
    assert (totals["project"], totals["moved_by"], totals["share"]) == (50_000, "cost", 1)
    effects = pl.read_csv(paths[3])
    assert effects.columns == ["scenario", "table", "row", "value", "input", "effect", "share"]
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
    text = path.read_text()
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
