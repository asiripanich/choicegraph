"""A batch of runs beside one base run (core.extra_runs): what is made, taken and kept, and the range of chance it leaves."""

import json
from pathlib import Path

import numpy as np
import pytest
from polars.testing import assert_frame_equal

from choicegraph.cli import main
from choicegraph.core import extra_runs, several_runs
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.extra_runs import Batch, asked, board_of, standing
from choicegraph.core.saved import extra_run_files, runs
from choicegraph.core.settings import scenarios
from choicegraph.core.settings.extends import Layer
from choicegraph.core.start_run import NotRun
from choicegraph.errors import SpecError
from dashboard_city import make

SHORT = asked("short", {"constants": {"walk_limit": 1}})
MODES = "tour_mode"


@pytest.fixture(scope="module")
def city(tmp_path_factory) -> Path:
    return make(tmp_path_factory.mktemp("batch") / "city")


@pytest.fixture(autouse=True)
def in_process(monkeypatch):
    """The runs of a batch in this process, one after another: a process of its own takes seconds to start."""

    def run_all(todo, machine, *, began, ended, **_):
        for run in todo:
            began(run)
            run.code = main(run.argv)
            ended(run)

    monkeypatch.setattr(several_runs, "run_all", run_all)


@pytest.fixture
def made(monkeypatch) -> list[str]:
    """The names of the runs that are made from now on."""
    seen: list[str] = []
    make_them = Batch._make
    monkeypatch.setattr(Batch, "_make", lambda self, todo: seen.extend(r.name for r in todo) or make_them(self, todo))
    return seen


def test_a_thin_run_says_what_the_same_run_with_its_rows_says(city):
    whole = asked("whole", {"constants": {"walk_limit": 1}}, whole=True)
    with Batch.open(city, kind="test", name="thin") as b:
        assert b.start == b.base == (city / "runs" / "base").absolute()
        thin = b.make([SHORT])["short"]
        assert not (thin / "state").exists() and not (thin / "config").exists()
        kept = b.make([whole])["whole"]  # a thin run is not enough for it
        assert (kept / "state" / "world").is_dir()
        for filters in ({}, {"households": "income < 60000"}):
            view = b.board.look(extra_run_files.START, ["short", "whole"], filters)
            for shown in view.shown:
                (_, a), (_, z) = (c.pairs[0] for c in shown.columns)
                assert_frame_equal(a.frame, z.frame)
                assert (a.rows, a.narrowed) == (z.rows, z.narrowed)
                for mine, its in ((a.lots, z.lots), (a.count_lots, z.count_lots)):
                    assert (mine is None) == (its is None)
                    if mine is not None:
                        np.testing.assert_allclose(mine, its, atol=1e-6)
            for level in view.said["levels"]:
                assert level["values"]["short"] == level["values"]["whole"]
                assert level["changes"]["short"] == pytest.approx(level["changes"]["whole"], abs=1e-4)


def test_a_number_is_rows_added_up_with_their_range(city):
    with Batch.open(city, kind="test", name="numbers") as b:
        b.make([SHORT])
        modes = {m: b.measure("short", MODES, [(m,)], "count") for m in ("walk", "drive_alone", "train")}
        both = b.measure("short", MODES, [("drive_alone",), ("train",)], "count")
        share = b.measure("short", MODES, [("walk",)])
        with pytest.raises(SpecError, match="no row"):
            b.measure("short", MODES, [("rocket",)])
        with pytest.raises(SpecError, match="there is no summary or decision mode_of_tour"):
            b.measure("short", "mode_of_tour")
    assert modes["walk"].change < 0 < both.change == modes["drive_alone"].change + modes["train"].change
    np.testing.assert_allclose(both.lots, modes["drive_alone"].lots + modes["train"].lots, atol=1e-4)
    low, high = both.range
    assert low < both.change < high
    n = modes["walk"].base / share.base  # every tour
    assert share.change == pytest.approx(modes["walk"].change / n) and share.range[1] < 0
    said = board_of(city / "runs" / "numbers").view(extra_run_files.START, ["short"])  # as the Results screen has it
    walk = next(p for p in said["panels"] if p["name"] == MODES)["alternatives"]
    walk = next(row for row in walk if row["key"] == ["walk"])["changes"]["short"]
    assert (walk["low"], walk["high"]) == pytest.approx(share.range)


def test_nothing_is_made_twice(city, made):
    with Batch.open(city, kind="test", name="again") as b:
        assert b.find(SHORT) is None
        b.make([SHORT])
        b.say(found=[1, 2])
        other = asked("other", {"constants": {"walk_limit": 1.0}}, "the same in other words")
        assert b.make([other])["other"] == b.find(SHORT)
        taken = b.make([asked("saved", {"constants": {"walk_limit": 0.5}})])["saved"]
        assert taken.resolve() == (city / "runs" / "short_walks").resolve()  # the scenario of the same change
        assert b.measure("saved", MODES, [("walk",)]).change < 0
    assert made == ["short"]
    with Batch.open(city, kind="test", name="again") as b:  # carries on
        assert b.about == {"found": [1, 2]}
        assert None not in b.make([SHORT, asked("saved", {"constants": {"walk_limit": 0.5}})]).values()
    assert made == ["short"]
    with Batch.open(city, kind="test", name="again", again=True) as b:
        assert b.about == {}
        b.make([SHORT])
    assert made == ["short", "short"]
    assert runs.read(extra_run_files.run_folder(city / "runs" / "again", "short"))["status"] == "finished"


def test_a_scenario_that_starts_from_another_is_known_by_what_both_change(tmp_path):
    def said(text: str) -> str:
        (tmp_path / "scenarios/it.yaml").write_text(text, encoding="utf-8")
        return extra_runs._said(scenarios.read([Layer(tmp_path)], "it"))

    (tmp_path / "scenarios").mkdir()
    for below, own in (
        ("inputs: {homes: 2050/homes}", "inputs: {homes: {columns: {size: hhsize}}}"),
        ("skims: {times: {RAIL: 0.9}}", "skims: {times: {CAR: 1.2}}"),
    ):
        (tmp_path / "scenarios/2050.yaml").write_text(below, encoding="utf-8")
        assert said(f"extends: 2050\n{own}") != said(own)
    (tmp_path / "scenarios/2050.yaml").write_text("constants: {fuel: 2}", encoding="utf-8")
    assert said("extends: 2050\nconstants: {toll: 3}") == said("constants: {toll: 3.0, fuel: 2}")


def test_a_run_that_fails_says_why_and_the_others_stay(city, monkeypatch):
    real = several_runs.run_all

    def one_fails(todo, machine, *, ended, **more):
        real([run for run in todo if run.what != "bad"], machine, ended=ended, **more)
        for run in todo:
            if run.what == "bad":
                run.code, run.seconds = 1, 1.0
                ended(run)

    monkeypatch.setattr(several_runs, "run_all", one_fails)
    with Batch.open(city, kind="test", name="fails") as b:
        with pytest.raises(SpecError, match="no constant"):
            b.make([asked("wrong", {"constants": {"walk_limits": 1}})])
        found = b.make([SHORT, asked("bad", {"constants": {"walk_limit": 9}})])
        assert found["bad"] is None and found["short"].is_dir()
        assert b.why("bad") == "it ended with code 1"
    rows = {r["name"]: r["meta"] for r in runs.list_runs(city)}
    assert rows["fails"]["status"] == "test, 1 of 2 runs"
    assert "fails" not in [r["name"] for r in Board(city).runs()]


def test_the_list_of_runs_shows_the_sample_of_a_batch(tmp_path):
    base, batch = tmp_path / "runs" / "base", tmp_path / "runs" / "fuel-parts"
    for folder in (base, batch):
        folder.mkdir(parents=True)
    (base / "run.json").write_text(json.dumps({"status": "finished", "options": {"sample": 1000}}))
    (batch / extra_run_files.FILE).write_text(
        json.dumps({"status": "finished", "kind": "parts", "base": {"folder": "../base"}})
    )

    def samples() -> list[str]:
        heads, *rows = runs.format_runs(runs.list_runs(tmp_path)).splitlines()
        return [row[heads.index("sample") :].split()[0] for row in rows]

    assert samples() == ["1000", "1000"]
    (base / "run.json").unlink()
    assert samples() == ["-"]  # not "all", which nobody said


def test_a_stopped_batch_carries_on(city, monkeypatch, made):
    real = several_runs.run_all

    def one(todo, machine, **more):
        real(todo[:1], machine, **more)
        raise KeyboardInterrupt

    two = [SHORT, asked("long", {"constants": {"walk_limit": 20}})]
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(several_runs, "run_all", one)
        with Batch.open(city, kind="test", name="stops") as b:
            b.make(two)
    assert extra_run_files.read(city / "runs" / "stops")["status"] == "stopped"
    made.clear()
    with Batch.open(city, kind="test", name="stops") as b:
        assert None not in b.make(two).values()
    assert made == ["long"]


def test_what_cannot_be_asked_of_a_run_is_refused(city):
    def refused(why: str, **more) -> None:
        with pytest.raises(SpecError, match=why), Batch.open(city, **{"kind": "test", "name": "refused", **more}):
            pass

    refused("no run named nothing", base="nothing")
    refused("of the scenario short_walks", base="short_walks")
    refused("holds another run", name="base")
    constants = city / "constants.yaml"
    text = constants.read_text()
    constants.write_text("walk_limit: 8\n")
    try:
        with pytest.raises(NotRun) as why, Batch.open(city, kind="test", name="refused"):
            pass
        assert "walk_limit" in str(why.value.problems)
    finally:
        constants.write_text(text)
    assert not (city / "runs" / "refused").exists()


def test_a_batch_beside_another_base_run_starts_afresh(city, made, capsys):
    with Batch.open(city, kind="test", name="fresh") as b:
        b.make([SHORT])
    meta = extra_run_files.read(city / "runs" / "fresh")
    meta["base"]["key"] = "another"
    (city / "runs" / "fresh" / extra_run_files.FILE).write_text(json.dumps(meta))
    with Batch.open(city, kind="test", name="fresh") as b:
        b.make([SHORT])
    assert made == ["short", "short"] and "made beside another run" in capsys.readouterr().out


def test_what_stands_is_told_without_holding_the_batch(city):
    long, saved = asked("long", {"constants": {"walk_limit": 20}}), asked("saved", {"constants": {"walk_limit": 0.5}})

    def stands(**more):
        return standing(city, [SHORT, long, saved], kind="test", name="stands", **more)

    walks = (city / "runs" / "short_walks").absolute()
    assert stands() == ({"short": None, "long": None, "saved": walks}, "")
    with Batch.open(city, kind="test", name="stands") as b:
        short = b.make([SHORT])["short"]
        assert stands() == ({"short": short, "long": None, "saved": walks}, "")  # while it is held
    file = city / "runs" / "stands" / extra_run_files.FILE
    meta = extra_run_files.read(file.parent)
    file.write_text(json.dumps(meta | {"base": meta["base"] | {"key": "another"}}))
    why = "the runs from before were made beside another run"
    assert stands() == ({"short": None, "long": None, "saved": walks}, why)
    there, why = stands(base="short_walks")
    assert not any(there.values()) and "of the scenario short_walks" in why


def test_a_batch_and_a_run_never_take_the_place_of_each_other(tmp_path):
    for name, marker in (("batch", runs.BATCH), ("run", "run.json")):
        (tmp_path / name).mkdir()
        (tmp_path / name / marker).write_text(json.dumps({"status": "finished"}))
    with pytest.raises(SpecError, match="made to answer a question"):
        runs.replaceable(tmp_path / "batch")
    with pytest.raises(SpecError, match="another run of the project"):
        runs.replaceable(tmp_path / "run", many=runs.BATCH)
    assert runs.replaceable(tmp_path / "batch", many=runs.BATCH) == {"status": "finished"}


def test_with_a_warm_start_changes_are_measured_from_the_project_once_more(city, monkeypatch, made):
    monkeypatch.setattr(extra_runs, "starts_warm", lambda decl, base: True)
    with Batch.open(city, kind="test", name="warm") as b:
        b.make([SHORT])
        assert b.start.name == "base_again"
        assert b.measure("short", MODES, [("walk",)]).change < 0
    assert made == ["base_again", "short"]
    with Batch.open(city, kind="test", name="warm") as b:
        assert b.start.name == "base_again"
    assert made == ["base_again", "short"]
