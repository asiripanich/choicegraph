"""`choicegraph find`: the runs that a search makes, what it keeps of them, its answer in words and as a scenario (core.find). The
runs are stand-ins here; tests/test_extra_runs.py makes real ones."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core import find, several_runs
from choicegraph.core.find_ask import Knob, Wanted, Watched
from choicegraph.core.find_search import JUMPS, MET, SEVERAL, SHORT, TIRED
from choicegraph.core.reporting import colour
from choicegraph.core.result_tables.index import Table
from choicegraph.core.result_tables.tables_shown import Panel
from choicegraph.core.saved import extra_run_files
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.start_run import NotRun
from choicegraph.core.tables.summaries import Summary
from choicegraph.errors import SpecError
from citydata import copy_city
from dashboard_city import make

COST = Knob("constants", "costPerMile", 20.0)


def fewer_cars(cost: float) -> float:
    """1,000 car trips at 20 cents a mile, and fewer as it costs more: a curve, not a line."""
    return 1000.0 * (20.0 / cost) ** 0.1


@dataclass
class StandIn:
    """What a search asks of core.extra_runs.Batch, with a formula in place of the model."""

    result: object = fewer_cars
    chance: float | None = 0.5
    loop: float = 0.0  # what the base made once more differs by
    fails: tuple[float, ...] = ()
    about: dict = field(default_factory=dict)
    there: dict = field(default_factory=dict)  # a run's changes -> its value
    made: list[list[float]] = field(default_factory=list)
    folder: Path = Path("runs/find-costPerMile")
    base: Path = Path("runs/base")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    @staticmethod
    def x_of(run) -> float:
        (text,) = run.files.values()
        return yaml.safe_load(text)["constants"]["costPerMile"]

    def make(self, runs):
        self.made.append([x for r in runs if (x := self.x_of(r)) not in self.there])
        self.names = {**getattr(self, "names", {}), **{r.name: self.x_of(r) for r in runs}}
        self.there |= {x: 1 for r in runs if (x := self.x_of(r)) not in self.fails}
        return {r.name: self.folder / r.name if self.x_of(r) in self.there else None for r in runs}

    def find(self, run):
        return self.folder / run.name if self.x_of(run) in self.there else None

    def why(self, name):
        return "it ran out of memory"

    def say(self, **about):
        self.about |= about

    def measure(self, name, panel, keys, value):
        base, y = self.result(20.0), self.result(self.names[name])
        return SimpleNamespace(
            base=base, value=y, range=self.chance and (y - base - self.chance, y - base + self.chance)
        )

    @property
    def board(self):
        panel = Panel("mode", "travel", Summary("mode", "share_of", table="trips", share_of="mode"), "mode")

        def table(cars):
            return Table(pl.DataFrame({"mode": ["CAR", "BUS"], "count": [cars, 200.0]}), 2)

        shown = SimpleNamespace(
            panel=panel, columns=[SimpleNamespace(pairs=[(table(1000.0), table(1000.0 - self.loop))])]
        )
        return SimpleNamespace(look=lambda *_: SimpleNamespace(shown=[shown]), also=lambda *_: None)


def search(
    goal: str = "-5%", between=(20.0, 80.0), most: int = 10, tolerance: float = 0.5, result=fewer_cars
) -> find.Search:
    kind, amount = ("percent", float(goal[:-1]) / 100) if goal.endswith("%") else ("value", float(goal))
    return find.Search(
        COST,
        Watched("mode", "CAR", (("CAR",),), "count"),
        Wanted(goal, kind, amount),
        between,
        None,
        most,
        result(20.0),
        tolerance,
    )


def said(asked: find.Search) -> str:
    return colour.bare(" ".join(find.answer(asked)))


def test_three_at_once_then_one_at_a_time():
    batch, asked = StandIn(), search()
    end = find.follow(batch, asked)
    assert end.how == MET and end.best.y == pytest.approx(950.0, abs=0.5)
    assert batch.made[0] == [40.0, 60.0, 80.0]  # the lowest is the project's own value, which needs no run
    assert all(len(runs) == 1 for runs in batch.made[1:]) and len(batch.made) <= 5
    assert end.low < end.best.x < end.high


def test_what_the_app_reads_of_it():
    batch = StandIn()
    find.follow(batch, search())
    said = batch.about["find"]
    assert (said["knob"], said["own"], said["until"], said["is"]) == ("constants/costPerMile", 20.0, "mode[CAR]", "-5%")
    assert said["goal"] == pytest.approx(950.0) and said["end"]["how"] == MET
    assert [p["x"] for p in said["points"]][:4] == [20.0, 40.0, 60.0, 80.0] and said["points"][0]["own"]
    assert "next" not in said


def test_a_stopped_search_goes_on_from_its_runs():
    whole = StandIn()
    answer = find.follow(whole, search())
    batch = StandIn()
    find.follow(batch, search(most=3))
    before = len(batch.made)
    assert find.follow(batch, search()).best == answer.best
    again = [x for runs in batch.made[before:] for x in runs]
    assert sorted([*(x for runs in batch.made[:before] for x in runs), *again]) == sorted(
        x for runs in whole.made for x in runs
    )


def test_another_goal_uses_the_same_runs():
    batch = StandIn()
    find.follow(batch, search("-5%"))
    before = len(batch.made)
    end = find.follow(batch, search("-8%"))
    assert end.how == MET and end.best.y == pytest.approx(920.0, abs=0.5)
    new = [x for runs in batch.made[before:] for x in runs]
    assert 0 < len(new) <= 3  # the first three were there


def test_a_run_that_failed_stops_the_search_and_says_why():
    batch = StandIn(fails=(60.0,))
    with pytest.raises(NotRun, match="with costPerMile at 60 failed.*ran out of memory.*goes on from them"):
        find.follow(batch, search())
    batch.fails = ()
    assert find.follow(batch, search()).how == MET
    assert [runs for runs in batch.made if runs][1] == [60.0]


@pytest.mark.parametrize(
    "result, goal, how, says",
    [
        (
            fewer_cars,
            "-50%",
            SHORT,
            "nothing from 20 to 80 gives it. The nearest, costPerMile 80, gives 870.6, -12.94%",
        ),
        (lambda x: 1000.0 + (x - 50) ** 2, "1200", SEVERAL, "about .*, about .*Give --between around one of them"),
        (lambda x: 1000.0 if x < 47 else 900.0, "950", JUMPS, "1,000 at .* and 900 at .*, with nothing between"),
    ],
)
def test_goals_that_no_value_gives(result, goal, how, says):
    asked = search(goal, most=30, result=result)
    assert find.follow(StandIn(result, chance=None), asked).how == how
    assert re.search(says, said(asked))


def test_runs_that_are_used_up():
    asked = search(most=3)
    assert find.follow(StandIn(chance=None), asked).how == TIRED
    assert "it lies between 20 and 40; the same command with more --runs goes on" in said(asked)


def test_the_answer_in_words():
    asked = search()
    end = find.follow(StandIn(), asked)
    assert re.fullmatch(
        rf"costPerMile {end.best.x:g} gives \d+(\.\d)?, -\d\.\d\d% "
        rf"by chance alone it could be from {end.low:.4g} to {end.high:.4g}",
        said(asked),
    )


# --------------------------------------------------------------------------- the command
@pytest.fixture
def city(tmp_path, monkeypatch) -> Path:
    """The test city, whose tours cost so many cents a mile, with the stand-in for its runs."""
    root = copy_city(tmp_path / "city")
    (root / "constants.yaml").write_text("costPerMile: 20.0\nunread: 1.0\n", encoding="utf-8")
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    text = spec.read_text(encoding="utf-8")
    assert "cost: od.car_cost +" in text
    spec.write_text(text.replace("cost: od.car_cost +", "cost: c.costPerMile / 20 * od.car_cost +"), encoding="utf-8")
    return root


def ask(root: Path, monkeypatch, batch: StandIn, *more: str, what: str = "costPerMile") -> int:
    asked = {}
    monkeypatch.setattr(find.Batch, "open", lambda project, **how: asked.update(how) or batch)
    batch.asked = asked
    words = ["find", what, str(root), "--between", "20", "80", "--until", "mode[CAR]", "--is", "-5%", *more]
    return main(words)


def test_the_command_finds_and_keeps_the_answer(city, monkeypatch, capsys):
    batch = StandIn()
    assert ask(city, monkeypatch, batch, "--keep", "dearer") == 0
    out = capsys.readouterr().out
    assert batch.asked["name"] == "find-costPerMile" and batch.asked["kind"] == "find"
    assert (
        "costPerMile, now 20, between 20 and 80" in out
        and "until mode[CAR] (count) is -5%: 950, from 1,000 in base" in out
    )
    assert "costPerMile 40: 933 ± 0.5, -6.70%" in out
    kept = ProjectDecl.load(city, scenario="dearer").constants.values["costPerMile"]
    assert fewer_cars(kept) == pytest.approx(950.0, abs=0.5)
    assert ask(city, monkeypatch, batch, "--keep", "dearer") == 0  # its own file is written again
    (city / "scenarios" / "mine.yaml").write_text("constants: {costPerMile: 1.0}\n", encoding="utf-8")
    assert ask(city, monkeypatch, batch, "--keep", "mine") == 2
    assert "has a scenario of this name already" in capsys.readouterr().err


def test_a_loop_that_has_not_settled_widens_what_will_do(city, monkeypatch, capsys):
    assert ask(city, monkeypatch, StandIn(loop=4.0)) == 0
    assert "4 more or less will do" in capsys.readouterr().out


@pytest.mark.parametrize(
    "what, more, says",
    [
        ("unread", (), "no step of the run reads unread"),
        ("costPerMile", ("--until", "modes[CAR]"), "the base has no table modes; closest: mode"),
        ("costPerMile", ("--is", "1000"), "is that in the base already"),
        ("costPerMile", ("--runs", "2"), "--runs is at least 3"),
        ("costPerMile", ("--between", "30", "30"), "two different values"),
        ("costPerMile", ("--keep", "a b"), "a scenario's name is letters"),
    ],
)
def test_what_is_refused_before_a_run(city, monkeypatch, capsys, what, more, says):
    batch = StandIn()
    assert ask(city, monkeypatch, batch, *more, what=what) == 2
    assert says in capsys.readouterr().err and not batch.made


def test_a_goal_out_of_reach_is_exit_code_1(city, monkeypatch, capsys):
    assert ask(city, monkeypatch, StandIn(), "--is", "-50%", "--keep", "dearer") == 1
    assert "not reached: nothing from 20 to 80 gives it" in capsys.readouterr().out
    assert not (city / "scenarios").exists()


def test_a_run_is_named_by_its_value():
    assert find.run_name(COST, 33.32) == "costPerMile-33.32"
    assert find.run_name(Knob("skims", "*_FAR", 1.0), 0.5) == "FAR-0.5"
    assert find.run_name(Knob("constants", "fare[bus]", 1.0), -2.0) == "fare-bus-minus-2"
    with pytest.raises(SpecError):
        find.limits(COST, ("a", "2"))


# --------------------------------------------------------------------------- with the model
@pytest.mark.slow
def test_the_model_itself_is_brought_to_a_goal(tmp_path, monkeypatch, capsys):
    """Fewer walk as the longest walk gets shorter; the runs are made in this process."""

    def run_all(todo, machine, *, began, ended, **_):
        for run in todo:
            began(run)
            run.code = main(run.argv)
            ended(run)

    monkeypatch.setattr(several_runs, "run_all", run_all)
    root = make(tmp_path / "city")
    words = ["find", "walk_limit", str(root), "--between", "1", "9", "--until", "tour_mode[walk]"]
    assert main([*words, "--is", "-30%", "--within", "10%", "--keep", "fewer_walks"]) == 0
    out = capsys.readouterr().out
    assert "until tour_mode[walk] (count) is -30%" in out and "kept as" in out
    batch = extra_run_files.read(root / "runs" / "find-walk_limit")
    said = batch["about"]["find"]
    assert said["end"]["how"] == MET and abs(said["end"]["best"]["y"] / said["base"] - 0.7) <= 0.1
    assert said["end"]["low"] <= said["end"]["best"]["x"] <= said["end"]["high"]
    made = len(batch["runs"])
    assert main([*words, "--is", "-30%", "--within", "10%"]) == 0  # nothing is made again
    assert len(extra_run_files.read(root / "runs" / "find-walk_limit")["runs"]) == made
