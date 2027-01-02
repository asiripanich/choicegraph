"""The line beside Gumbel that says what the AI assistant waits for: ui/work_line.py."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from choicegraph.core.saved import runs
from choicegraph.ui.run_queue import Runner
from choicegraph.ui.work_line import WorkLine, span

NOW = datetime.now(timezone.utc)


def put(root: Path, name: str, ago: float, marker: str = "run.json", **said: object) -> None:
    """A run that began so many seconds ago; one without a status goes on, in this process."""
    folder = root / "runs" / name
    folder.mkdir(parents=True, exist_ok=True)
    meta = {
        "name": name,
        "started": (NOW - timedelta(seconds=ago)).isoformat(),
        "flow": "default",
        "options": {"sample": 300},
    }
    goes = {} if "status" in said else {"status": "running", **runs.process()}
    (folder / marker).write_text(json.dumps({**meta, **goes, **said}))


def line(root: Path, does: str = "runs", tool: str = "") -> str | None:
    it = WorkLine(Runner(root)).now(does, tool)
    return it and " | ".join(filter(None, (it["says"], it["more"])))


def test_a_run_says_the_time_left_of_one_of_the_same_size(tmp_path):
    put(tmp_path, "half_fares", 20)
    assert line(tmp_path) == "Running half_fares | 20 s so far"
    put(tmp_path, "small", 900, status="finished", ended="2027-01-02", seconds=5, options={"sample": 10})
    assert line(tmp_path) == "Running half_fares | 20 s so far"  # another size says nothing
    put(tmp_path, "base", 900, status="finished", ended="2027-01-01", seconds=60)
    assert line(tmp_path) == "Running half_fares | about 40 s left"
    put(tmp_path, "half_fares", 90)  # it takes longer than that one did
    assert line(tmp_path) == "Running half_fares | 2 min so far"


def test_a_run_of_several_seeds_says_how_many_are_done(tmp_path):
    put(tmp_path, "fares", 90, "seeds.json", seeds=[0, 1, 2, 3], options=None)
    meta = json.loads((tmp_path / "runs/fares/seeds.json").read_text())
    (tmp_path / "runs/fares/seeds.json").write_text(
        json.dumps({k: v for k, v in meta.items() if k not in ("flow", "options")})
    )
    put(tmp_path, "fares/seed_0", 90, status="finished", seconds=40)
    put(tmp_path, "fares/seed_1", 50, status="finished", seconds=40)
    put(tmp_path, "fares/seed_2", 10)
    assert line(tmp_path) == "Running fares | 2 of 4 runs done, about 1 min left"


def test_the_end_of_a_run_opens_it_beside_the_base_and_goes_again(tmp_path):
    now = [0.0]
    it = WorkLine(Runner(tmp_path), lambda: now[0])
    put(tmp_path, "base", 900, status="finished", ended="2027-01-01", seconds=60)
    put(tmp_path, "half_fares", 20)
    shown = it.now("runs")
    assert shown and shown["run"] == "half_fares" and shown["stop"]
    put(tmp_path, "half_fares", 20, status="finished", seconds=62.0, scenario="half_fares")
    now[0] = 3.0
    shown = it.now("done")
    assert shown and (shown["says"], shown["more"]) == ("half_fares finished", "It took 1 min")
    assert (shown["see"], shown["base"], shown["stop"]) == ("finished", "base", False)
    put(tmp_path, "warm", 900, status="finished", seconds=60)
    put(tmp_path, "half_fares", 20, status="finished", scenario="half_fares", base_run="runs/warm")
    assert it.now("rest") == {**shown, "base": "warm"}
    now[0] = 40.0
    assert it.now("rest") is None


def test_a_run_that_others_wait_for_names_them_and_its_end_is_no_news(tmp_path):
    runner, now = Runner(tmp_path), [0.0]
    runner.of_chat = ["base", "half_fares"]
    it = WorkLine(runner, lambda: now[0])
    put(tmp_path, "base", 20)
    shown = it.now("runs")
    assert shown and shown["more"] == "20 s so far, then half_fares"
    put(tmp_path, "base", 20, status="finished", seconds=21)
    now[0] = 3.0
    shown = it.now("runs")
    assert shown and shown["says"] == "Starting half_fares"
    put(tmp_path, "half_fares", 1)
    now[0] = 6.0
    assert it.now("runs")
    put(tmp_path, "half_fares", 1, status="stopped")
    now[0] = 9.0
    shown = it.now("rest")
    assert shown and (shown["says"], shown["see"]) == ("half_fares was stopped", "")


@pytest.mark.parametrize("does, tool, says", [
    ("", "results", None),
    ("rest", "", None),
    ("reads", "who_gains", "Working out who gains"),
    ("reads", "a_tool_without_words", None),
    ("waits", "", "Waiting for you | Finish what you are writing first. Enter or Save keeps it, Esc leaves it"),
])  # fmt: skip
def test_what_is_told_without_a_run(tmp_path, does, tool, says):
    (tmp_path / "runs").mkdir()
    assert line(tmp_path, does, tool) == says


def test_every_tool_that_it_names_is_one(tmp_path):
    from choicegraph.chat import server
    from choicegraph.ui.work_line import TOOLS

    text = Path(server.__file__).read_text(encoding="utf-8")
    assert [name for name in TOOLS if f"    def {name}(" not in text] == []


@pytest.mark.parametrize(
    "seconds, text", [(3, "3 s"), (12, "10 s"), (41, "40 s"), (58, "1 min"), (200, "3 min"), (5400, "1 h 30 min")]
)
def test_a_time_is_said_as_people_say_it(seconds, text):
    assert span(seconds) == text
