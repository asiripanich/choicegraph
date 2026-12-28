"""Who gains from a scenario (core.dashboard.benefits and gains): the city with a toll on every kilometre that is driven, whose
money is counted here again from the tours, the distances and the ways they went."""

import runpy
import shutil

import numpy as np
import polars as pl
import pytest

import choicegraph as cg
from choicegraph.cli import main
from choicegraph.core.dashboard import benefits
from choicegraph.core.dashboard.board import Board
from choicegraph.errors import SpecError
from choicegraph.omx import convert_omx, write_omx
from citydata import CITY, copy_city

TOLL = 0.1  # dollars a kilometre
MODES = ("drive_alone", "shared_ride", "train", "bus", "ferry", "walk", "bike")
TRANSIT = ("train", "bus", "ferry")
MODEL = "packages/travel/models/tour_mode.yaml"
BLOCK = """
benefits:
  money: -p.b_cost / income_scale
  minutes: -p.b_cost * p.wtp_auto_time / income_scale
  check: {money: {train_fare: 1, bus_fare: 1}, minutes: {car_time: 1}}
  income: households.income
  prices: dollars of a made-up year
"""


def edit(path, *swaps) -> None:
    text = path.read_text(encoding="utf-8")
    for old, new in swaps:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


def skims_of_the_city() -> tuple[np.ndarray, dict]:
    data = runpy.run_path(str(CITY / "data.py"))
    return data["ZONES"], data["_skims"](data["_zones"](np.random.default_rng(7))[2])._m


def make(root, block: str = BLOCK):
    copy_city(root)
    toll = "drive_alone: {cost: od.car_cost + c.toll * od.dist + dest.parking_cost,"
    edit(root / MODEL, ("drive_alone: {cost: od.car_cost + dest.parking_cost,", toll), ("\nnests:", f"{block}\nnests:"))
    edit(root / "project.yaml", ("seed: 42", "seed: 42\nmethod: eet\nskims: store"))
    zones, skims = skims_of_the_city()  # in a store, so that a scenario can change them
    write_omx(root / "skims.omx", zones, [(f"{name}__{period}", m) for (name, period), m in skims.items()])
    convert_omx([root / "skims.omx"], root / "inputs/store")
    edit(root / "data.py", ('    world.use_skims(_skims(dist), "zones")\n', ""))
    (root / "constants.yaml").write_text("toll: 0\n", encoding="utf-8")
    (root / "scenarios").mkdir()
    for name, change in {
        "toll": f"constants: {{toll: {TOLL}}}",
        "fares": "skims: {times: {'*_fare': 2}}",
        "tastes": "coefficients: {tour_mode: tastes.csv}",
    }.items():
        (root / "scenarios" / f"{name}.yaml").write_text(f"{change}\n", encoding="utf-8")
    (root / "scenarios/tastes.csv").write_text("name,value\nb_cost,-0.5\n", encoding="utf-8")
    return root


def run(root, name: str, scenario: str = "", homes: int = 600) -> None:
    change = ("--scenario", scenario) if scenario else ()
    how = ("--option", f"households={homes}", "-q", "--no-compile")
    assert main(["run", str(root), "--name", name, *change, *how]) == 0


@pytest.fixture(scope="module")
def city_(tmp_path_factory):
    root = make(tmp_path_factory.mktemp("benefits") / "city")
    run(root, "base")
    for name in ("toll", "fares"):
        run(root, name, name)
    return root


@pytest.fixture(scope="module")
def more_runs(city_, tmp_path_factory):
    """The city with runs that can't be asked."""
    root = shutil.copytree(city_, tmp_path_factory.mktemp("others") / "city")
    run(root, "tastes", "tastes")
    run(root, "fewer", homes=100)
    edit(root / "project.yaml", ("method: eet", "method: monte_carlo"))
    run(root, "drawn")
    edit(root / MODEL, (BLOCK, ""))
    run(root, "plain")
    return root


@pytest.fixture(autouse=True)
def here(monkeypatch):
    """Worked out in this process, as a new one takes a second to start; the command's test starts one."""

    def work(args, given_up):
        found = benefits.worked_out(*map(benefits.Path, args[:2]))
        monkeypatch.setattr(benefits.sys, "argv", ["", *args])
        monkeypatch.setattr(benefits, "worked_out", lambda *a: found)
        benefits._main()
        return True

    monkeypatch.setattr(benefits, "_in_its_own_process", work)


def paid_more(root, name: str, scenario: str) -> pl.DataFrame:
    """What the people of a run pay more by the scenario for the way that each tour went, from the tables that it saved."""
    state = root / "runs" / name / "state"
    entity = {t: pl.read_parquet(state / f"world/entity/{t}.parquet") for t in ("tours", "persons", "households")}
    log = pl.read_parquet(state / "log/choices/iteration=0/model=tour_mode/part.parquet")
    persons = entity["persons"].select("work_zone", person="person_id", home="household")
    homes = entity["households"].select("home_zone", home="hh_id")
    out = entity["tours"].join(persons, on="person").join(homes, on="home")
    out = out.join(log.select("option", tour_id="key"), on="tour_id")
    zones, skims = skims_of_the_city()
    at = [np.searchsorted(zones, out[c].to_numpy()) for c in ("home_zone", "work_zone")]

    def on_the_way(skim: str) -> np.ndarray:
        return skims[skim, "AM"][*at]  # as in the other period

    way = np.array(MODES)[out["option"].to_numpy()]
    more = {
        "toll": np.where(way == "drive_alone", TOLL * on_the_way("dist"), 0),
        "fares": np.select([way == m for m in TRANSIT], [on_the_way(f"{m}_fare") for m in TRANSIT], 0),
    }[scenario]
    return out.with_columns(more=more)


def by_home(found: benefits.Found, column: str) -> dict[int, float]:
    some = found.each.group_by("household").agg(pl.col(column).sum()).filter(pl.col(column).abs() > 1e-9)
    return dict(some.sort("household").iter_rows())


# --------------------------------------------------------------------------- the money
@pytest.mark.parametrize("scenario", ["toll", "fares"])
def test_the_money_lies_between_what_more_is_paid_for_the_old_tours_and_for_the_new(city_, scenario):
    runs = [city_ / "runs" / name for name in ("base", scenario)]
    found = benefits.worked_out(*runs)
    old, new = (paid_more(city_, name, scenario) for name in ("base", scenario))
    for column, paid in (("as_before", old), ("as_now", new)):
        more = paid.group_by("home").agg(pl.col("more").sum()).filter(pl.col("more") > 1e-9).sort("home")
        assert by_home(found, column) == pytest.approx({home: -x for home, x in more.iter_rows()})
    assert 0 < new["more"].sum() < -found.each["money"].sum() < old["more"].sum()
    assert found.each["trips"].sum() == old.height == new.height
    assert found.each["minutes"].to_numpy() == pytest.approx(found.each["money"].to_numpy() / 0.3)  # wtp_auto_time


def test_the_way_back_is_worth_the_same_the_other_way_round(city_):
    there, back = (
        benefits.worked_out(city_ / "runs" / a, city_ / "runs" / b).each
        for a, b in (("base", "toll"), ("toll", "base"))
    )
    assert there["money"].to_numpy() == pytest.approx(-back["money"].to_numpy())
    assert there["as_before"].to_numpy() == pytest.approx(-back["as_now"].to_numpy())


def test_a_model_asked_under_another_run_answers_as_with_its_constants_or_its_skims(city_):
    base, toll, fares = (cg.load(city_ / "runs" / name) for name in ("base", "toll", "fares"))
    model = base.model("travel.tour_mode")
    under = {
        name: base.model("travel.tour_mode", under=run).logsums() for name, run in (("toll", toll), ("fares", fares))
    }
    own = model.with_constants({"toll": TOLL}).logsums()
    assert under["toll"]["logsum"].to_numpy() == pytest.approx(own["logsum"].to_numpy(), abs=1e-12)
    assert (under["fares"]["logsum"] <= model.logsums()["logsum"]).all()


# --------------------------------------------------------------------------- who they are
def line(frame: pl.DataFrame, measure: str = "money") -> float:
    return float(frame[measure].sum() / frame.height)


@pytest.fixture
def homes(city_) -> pl.DataFrame:
    """Every household of the base with what it gains, and 0 for those who make no tour."""
    found = benefits.worked_out(city_ / "runs/base", city_ / "runs/toll")
    out = pl.read_parquet(city_ / "runs/base/state/world/entity/households.parquet")
    each = found.each.group_by("household").agg(pl.col("money", "minutes").sum())
    return out.join(each, left_on="hh_id", right_on="household", how="left").fill_null(0)


def test_the_groups_are_of_the_bases_households_and_make_up_everyone(city_, homes):
    said = Board(city_).gains("base", ["toll"], run="toll")
    assert said["by"]["column"] == "income" and said["unit"] == "households" and said["homes"] == [600, 600]
    for group in said["groups"]:
        its = homes.filter(
            pl.col("income").is_between(group["low"] or 0, group["high"] or 1e12, closed="left")
            & (pl.col("income") > 0)
        )
        assert group["rows"] == its.height
        assert group["money"]["value"] == pytest.approx(line(its), rel=1e-5)
        assert group["of_income"] == pytest.approx(line(its) / (its["income"].sum() / its.height / 365), rel=1e-5)
    total = said["total"]
    assert total["money"]["value"] == pytest.approx(line(homes), rel=1e-5) and total["money"]["clear"]
    assert total["money"]["low"] < total["money"]["value"] < total["money"]["high"] < 0
    assert total["sum"] == pytest.approx(homes["money"].sum(), rel=1e-5)
    assert total["lose"] == pytest.approx(homes.filter(pl.col("money") <= -0.01).height / 600, rel=1e-5)


def test_a_filter_and_a_group_of_persons_count_persons(city_):
    board = Board(city_)
    everyone = board.gains("base", ["toll"], {"persons": "worker"}, run="toll", by=("households", "cars"))
    assert everyone["unit"] == "persons" and [g["label"] for g in everyone["groups"]] == ["0", "1", "2", "3"]
    one = board.gains("base", ["toll"], {"persons": "worker", "households": "cars == 2"}, run="toll")
    line = everyone["groups"][2]
    assert (one["total"]["rows"], one["total"]["money"]) == (line["rows"], pytest.approx(line["money"]))
    assert everyone["groups"][0]["money"]["value"] > -0.01  # who has no car drives nowhere


def test_the_map_is_of_where_they_live(city_, homes):
    said = Board(city_).gains("base", ["toll"], run="toll", on_map=True)["map"]
    assert said["by"] == "" and said["names"] is None and said["zones"] == 25
    for zone, rows, money in zip(said["ids"], said["rows"], said["money"], strict=True):
        its = homes.filter(pl.col("home_zone") == zone)
        assert rows == its.height and money["value"] == pytest.approx(line(its), rel=1e-5, abs=1e-9)


# --------------------------------------------------------------------------- what can't be said
@pytest.mark.parametrize(
    ("asks", "why"),
    [
        ({"run": "tastes"}, "changes its coefficients b_cost"),
        ({"run": "drawn"}, "drew its choices with method: monte_carlo"),
        ({"run": "base"}, "a benefit is of a change"),
        ({"run": "fewer"}, "households"),
        ({"base": "plain", "run": "toll"}, "plain: none of its models says what a dollar or a minute is worth"),
    ],
)
def test_it_says_why_nothing_can_be_said(more_runs, asks, why):
    said = Board(more_runs).gains(asks.get("base", "base"), [asks["run"]], run=asks["run"], anyway=[asks["run"]])
    assert why in said["why"] and "total" not in said


def test_only_what_a_person_has_all_day_says_who_gains(city_):
    board = Board(city_)
    with pytest.raises(SpecError, match="a filter on tours says nothing of who gains"):
        board.gains("base", ["toll"], {"tours": "purpose == 'work'"}, run="toll")
    with pytest.raises(SpecError, match="not of tours"):
        board.gains("base", ["toll"], run="toll", by=("tours", "purpose"))


# --------------------------------------------------------------------------- how it is asked
def test_a_run_is_asked_once_and_by_nobody_who_has_given_up(city_, monkeypatch):
    root = city_
    kept = root / "runs/fares/state/benefits"
    assert Board(root).gains("base", ["fares"], run="fares")["why"] == ""
    files = list(kept.iterdir())
    monkeypatch.setattr(benefits, "_in_its_own_process", lambda *a: pytest.fail("it is known"))
    assert Board(root).gains("base", ["fares"], run="fares")["why"] == "" and list(kept.iterdir()) == files


def test_of_many_households_an_even_part_is_asked(city_, monkeypatch):
    whole = benefits.worked_out(city_ / "runs/base", city_ / "runs/toll")
    monkeypatch.setattr(benefits, "MOST", 200)
    part = benefits.worked_out(city_ / "runs/base", city_ / "runs/toll")
    assert part.homes == (200, 600) and part.each["household"].n_unique() < whole.each["household"].n_unique()
    same = whole.each.join(part.each, on=["household", "person"], how="inner")
    assert same.height == part.each.height and same["money"].to_numpy() == pytest.approx(same["money_right"].to_numpy())


def test_the_command_prints_and_writes_them(city_, monkeypatch, capsys):
    monkeypatch.undo()  # a process of its own works it out
    shutil.rmtree(city_ / "runs/toll/state/benefits", ignore_errors=True)
    monkeypatch.chdir(city_)
    assert main(["compare", "toll", "--benefits", "--by", "households.cars"]) == 0
    out = capsys.readouterr().out
    assert "Households lose $0.1" in out and "a day on average" in out and "households.cars" in out
    table = pl.read_csv(city_ / "runs/toll/compare/benefits.csv")
    assert table["group"].to_list() == ["everyone", "0", "1", "2", "3"] and (table["money"] <= 0).all()
    assert table["households"][0] == table["households"][1:].sum() == 600
    assert main(["compare", "toll", "--by", "households.cars"]) == 2
    assert "--benefits" in capsys.readouterr().err
