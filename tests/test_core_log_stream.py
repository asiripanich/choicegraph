"""A streamed choice log: each step's choices and reasons go to Parquet as they are
logged, partitioned by iteration and model, and reads open only what they need."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.choices.choice import ChoiceResult
from choicegraph.core.world.log import ChoiceLog

CITY = Path(__file__).resolve().parent / "data" / "city"


def city(stream=None):
    cg = choicegraph.open(CITY, options={"households": 200, "firms": 100})
    if stream is not None:
        cg.log._stream_to(stream)
    cg.simulate()
    return cg


def sort(df):
    return df.sort(df.columns)


def test_streamed_log_matches_the_log_in_memory(tmp_path):
    held, streamed = city(), city(tmp_path / "log")
    assert streamed.log._parts == {}  # nothing kept in memory
    assert sort(streamed.log.frame).equals(sort(held.log.frame))
    assert sort(streamed.log.reasons).equals(sort(held.log.reasons))
    assert streamed.log.count() == held.log.count() == held.log.frame.height
    part = tmp_path / "log" / "choices" / "iteration=0" / "model=tour_mode" / "part.parquet"
    assert part.exists()
    assert (tmp_path / "log" / "reasons" / "iteration=0" / "model=tour_mode").exists()
    q = streamed.log.where(model="tour_mode")
    assert q.explain().text == held.log.where(model="tour_mode").explain().text
    assert streamed.log.view("tour_mode").equals(held.log.view("tour_mode"))


def test_reads_open_only_their_partitions(tmp_path):
    cg = city(tmp_path / "log")
    others = [p for p in (tmp_path / "log").rglob("part.parquet") if p.parent.name != "model=tour_mode"]
    assert others
    for p in others:
        p.write_text("not Parquet")
    assert cg.log.where(model="tour_mode").explain().count > 0


class Catalog:
    iteration = 0

    def record(self):
        return {"iteration": self.iteration}


def log_with_iterations(tmp_path, keep):
    catalog = Catalog()
    log = ChoiceLog(SimpleNamespace(skim_catalog=catalog), keep_iterations=keep)  # type: ignore[arg-type]
    log._stream_to(tmp_path / "log")
    for i in (0, 1, 2):
        catalog.iteration = i
        log._record(
            ChoiceResult(
                model="mode",
                chooser="tours",
                keys=[1, 2],
                options=[0, i % 2],
                prob=[0.5, 0.5],
                logsum=[0.0, 0.0],
                weight=[1.0, 1.0],
                labels=["car", "bus"],
                reasons=pl.DataFrame({"key": [1], "option": [0], "term": ["time"], "value": [float(i)]}),
                kind="micro",
            ),
            run="run",
        )
    return log


def iterations(folder, kind="choices"):
    return sorted(p.name for p in (folder / kind).iterdir())


def test_a_new_iteration_replaces_the_last_by_default(tmp_path):
    log = log_with_iterations(tmp_path, keep=False)
    assert iterations(tmp_path / "log") == iterations(tmp_path / "log", "reasons") == ["iteration=2"]
    assert log.choices("mode")["option"].to_list() == [0, 0]
    assert log.reasons_for("mode")["value"].to_list() == [2.0]


def test_keep_iterations_keeps_each(tmp_path):
    log = log_with_iterations(tmp_path, keep=True)
    assert iterations(tmp_path / "log") == ["iteration=0", "iteration=1", "iteration=2"]
    assert log.count() == 6
    log.world = None  # the stand-in world above has no entities to name
    assert log.where(model="mode").explain().terms["mean"].to_list() == [1.0]  # of 0, 1 and 2


def test_save_load_and_a_new_run_in_an_old_folder(tmp_path):
    cg = city(tmp_path / "run" / "state" / "log")
    cg.run_dir = tmp_path / "run"
    cg.save()  # streamed there already: only the model list and skims
    copy = tmp_path / "copy"
    cg.save(copy)
    again = choicegraph.load(copy)
    assert again.log.folder == copy / "state" / "log" and again.log._parts == {}
    assert sort(again.log.frame).equals(sort(cg.log.frame))
    assert again.log.where(model="firm_location").explain().count > 0
    log = ChoiceLog()
    log._stream_to(tmp_path / "run" / "state" / "log")  # a new run there starts with nothing
    assert log.count() == 0
    assert not (tmp_path / "run" / "state" / "log" / "choices").exists()


def test_streaming_writes_what_was_held(tmp_path):
    log = ChoiceLog()
    log._record(
        ChoiceResult(
            model="m",
            chooser="tours",
            keys=np.arange(3),
            options=[0, 1, 0],
            prob=[1.0] * 3,
            logsum=[0.0] * 3,
            weight=[1.0] * 3,
            labels=["a", "b"],
            kind="micro",
        ),
        run="run",
    )
    log._stream_to(tmp_path)
    assert log._parts == {} and log.count() == 3
    assert log.view("m")["m"].to_list() == ["a", "b", "a"]


def test_count_without_reading_rows(tmp_path):
    cg = city(tmp_path / "log")
    assert cg.log.count() == cg.log.frame.height
    assert cg.log.choices("tour_mode").height == cg.log.frame.filter(pl.col("model") == "tour_mode").height
