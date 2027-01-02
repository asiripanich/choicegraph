"""save: {passes: ...}: each pass of a loop kept whole, and what changed from one to the next (core.saved.kept_passes)."""

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph.cli import main
from choicegraph.core.settings.save import Passes, parse, parse_passes
from choicegraph.errors import SpecError
from citydata import copy_loop


@pytest.mark.parametrize(
    ("written", "read"),
    [
        (None, Passes()),
        ("none", Passes()),
        ("all", Passes(every=True)),
        ([3, 1, 1], Passes(numbers=(1, 3))),
        (2, Passes(numbers=(2,))),  # --option save.passes=2
        ("1,2", Passes(numbers=(1, 2))),
        ("[1, 2]", Passes(numbers=(1, 2))),
        ({"last": 3}, Passes(last=3)),
        ("{last: 3}", Passes(last=3)),
    ],
)
def test_passes_as_they_are_written(written, read):
    assert parse_passes(written, "passes:") == read


@pytest.mark.parametrize("written", [[], [0], "some", {"last": 0}, {"first": 1}, True, "[1"])
def test_passes_that_say_nothing_are_refused(written):
    with pytest.raises(SpecError, match="passes: is all, none, a list"):
        parse_passes(written, "passes:")


def test_passes_need_the_state():
    with pytest.raises(SpecError, match="passes need the tables"):
        parse({"passes": "all", "state": False}, "project.yaml")


def _run(city, name, passes, *more):
    assert (
        main(
            [
                "run",
                str(city),
                "--out",
                str(city / "runs" / name),
                "--option",
                f"save.passes={passes}",
                "--no-compile",
                *more,
            ]
        )
        == 0
    )
    return city / "runs" / name


@pytest.fixture(scope="module")
def run_of_the_loop(tmp_path_factory):
    city = copy_loop(tmp_path_factory.mktemp("passes") / "city")
    return city, _run(city, "one", "all")


def _choices(project):
    return project.log.choices("tour_mode").sort("key")


@pytest.mark.xdist_group("passes")
def test_the_last_pass_is_the_run_and_each_pass_is_what_it_was(run_of_the_loop):
    _, one = run_of_the_loop
    loops = pl.read_parquet(one / "outputs" / "loop.parquet")
    folders = sorted((one / "state" / "passes").iterdir())
    assert [f.name for f in folders] == [str(k) for k in loops["iteration"]]
    final, last = choicegraph.load(one), choicegraph.load(folders[-1])
    assert_frame_equal(_choices(last), _choices(final))
    assert last.log.loops.height == loops.height
    second = choicegraph.load(folders[1])
    assert second.log.loops.height == 2
    # the pass is explained as it chose, on the road times it read
    logged = _choices(second).row(0, named=True)
    again = second.model("tour_mode").probabilities().filter(key=logged["key"])["prob"]
    assert logged["prob"] == pytest.approx(again[logged["option"]], abs=1e-6)
    assert "Note" not in str(second.explain("tour_mode", key=logged["key"]))


@pytest.mark.xdist_group("passes")
def test_the_changes_are_those_counted_by_hand(run_of_the_loop):
    _, one = run_of_the_loop
    table = pl.read_csv(one / "outputs" / "loop_changes.csv")
    for row in table.iter_rows(named=True):
        k = row["iteration"]
        then, now = (_choices(choicegraph.load(one / "state" / "passes" / str(i))) for i in (k - 1, k))
        both = then.join(now, on="key", suffix="_now")
        assert row["choosers"] == both.height
        assert row["changed"] == both.filter(pl.col("option") != pl.col("option_now")).height
        assert row["share"] == pytest.approx(row["changed"] / both.height)
        assert (row["new"], row["gone"]) == (0, 0)
    moved = pl.read_csv(one / "outputs" / "loop_trips_moved.csv")
    assert set(moved["iteration"]) == set(table["iteration"]) and (moved["moved"] > 0).any()


@pytest.mark.slow  # each block of each pass has a process, and a Mac takes over a second to start one
@pytest.mark.xdist_group("passes")
def test_passes_in_blocks_are_those_of_one_process(run_of_the_loop):
    city, one = run_of_the_loop
    blocks = _run(city, "blocks", "all", "--blocks", "2")
    for name in ("loop_changes.csv", "loop_trips_moved.csv"):
        assert_frame_equal(pl.read_csv(blocks / "outputs" / name), pl.read_csv(one / "outputs" / name))
    for folder in sorted((one / "state" / "passes").iterdir()):
        a, b = choicegraph.load(folder), choicegraph.load(blocks / "state" / "passes" / folder.name)
        assert_frame_equal(_choices(b).drop("prob", "logsum"), _choices(a).drop("prob", "logsum"))
        assert_frame_equal(b.view("tours").sort("tour_id"), a.view("tours").sort("tour_id"), check_column_order=False)
        for file in ("demand", "demand_raw"):
            assert_frame_equal(_demand(blocks / "state" / "passes" / folder.name, file), _demand(folder, file))


def _demand(folder, file):
    return pl.read_parquet(folder / "log" / f"{file}.parquet").sort("class", "period", "origin", "destination")


@pytest.mark.xdist_group("passes")
def test_explain_takes_a_pass_and_a_pass_is_not_carried_on_from(run_of_the_loop, capsys):
    city, one = run_of_the_loop
    key = _choices(choicegraph.load(one))["key"][0]
    assert main(["explain", str(one), "tour_mode", "--pass", "2", "--where", f"key={key}"]) == 0
    assert main(["explain", str(one), "tour_mode", "--pass", "99"]) != 0
    assert "has no pass 99; the passes it kept: 1, 2" in capsys.readouterr().err
    assert main(["run", "--from", str(one / "state" / "passes" / "2"), "--out", str(city / "runs" / "on")]) != 0
    assert "a saved pass of a loop" in capsys.readouterr().err


@pytest.mark.parametrize("blocks", [(), pytest.param(("--blocks", "2"), marks=pytest.mark.slow)])
def test_only_the_passes_asked_for_are_kept(tmp_path, capsys, blocks):
    city = copy_loop(tmp_path / "city", passes=3)
    last = _run(city, "last", "{last: 2}", *blocks)
    total = pl.read_parquet(last / "outputs" / "loop.parquet").height
    assert sorted(p.name for p in (last / "state" / "passes").iterdir()) == [str(total - 1), str(total)]
    some = _run(city, "some", "[2, 40]", *blocks)
    assert [p.name for p in (some / "state" / "passes").iterdir()] == ["2"]
    said = capsys.readouterr()
    assert "so there is no pass 40 to keep" in said.out + said.err
    # every pass is compared, whichever are kept
    assert pl.read_csv(some / "outputs" / "loop_changes.csv")["iteration"].to_list() == list(range(2, total + 1))


def test_a_run_that_fails_in_a_pass_keeps_those_before(tmp_path):
    city = copy_loop(tmp_path / "city")
    steps = city / "packages" / "travel" / "steps.py"
    text = steps.read_text(encoding="utf-8")
    at = "def assign("
    assert at in text
    head, _, rest = text.partition(at)
    body = rest.index(":\n") + 2
    fail = "    CALLS.append(1)\n    if len(CALLS) == 3:\n        raise RuntimeError('the third pass')\n"
    steps.write_text(f"{head}CALLS = []\n\n\n{at}{rest[:body]}{fail}{rest[body:]}", encoding="utf-8")
    out = city / "runs" / "one"
    with pytest.raises(RuntimeError, match="the third pass"):
        choicegraph.run(city, out=out, options={"save.passes": "all"})
    assert sorted(p.name for p in (out / "state" / "passes").iterdir()) == ["1", "2"]
    assert choicegraph.load(out / "state" / "passes" / "2").log.loops.height == 2


def test_a_run_without_the_setting_has_the_files_it_had(tmp_path):
    city = copy_loop(tmp_path / "city")
    assert main(["run", str(city), "--out", str(city / "runs" / "plain")]) == 0
    assert not (city / "runs" / "plain" / "state" / "passes").exists()
    assert not list((city / "runs" / "plain" / "outputs").glob("loop_*.csv"))


def test_a_run_saved_from_python_takes_its_passes_along(tmp_path):
    city = copy_loop(tmp_path / "city")
    project = choicegraph.open(city, options={"save.passes": "[1]"})
    project.simulate()
    saved = project.save(tmp_path / "saved")
    assert (saved / "state" / "passes" / "1" / "run.json").exists() and (
        saved / "outputs" / "loop_changes.csv"
    ).exists()
