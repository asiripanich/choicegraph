"""m.check(): the shares a model's probabilities give against the shares of the choices the run logged."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.errors import DataError
from citydata import copy_with_destination
from projects import write_project

CITY = Path(__file__).resolve().parent / "data" / "city"


@pytest.fixture(scope="module")
def ran():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 1500})
    cg.run_package("travel")
    return cg


def test_a_micro_run_lies_within_chance_of_its_probabilities(ran):
    got = ran.model("tour_mode").check()
    assert got.columns == ["alternative", "analytic", "simulated", "z"]
    assert got["analytic"].sum() == pytest.approx(1.0) and got["simulated"].sum() == pytest.approx(1.0)
    assert got["z"].abs().max() < 4
    by = ran.model("tour_mode").check(by=["period"])
    assert by.columns[:2] == ["period", "alternative"] and by.height > got.height
    assert by["z"].abs().max() < 4.5 and 0.5 < by["z"].std() < 1.5  # a spread of about one, not zero or wild
    assert np.allclose(by.group_by("period").agg(pl.col("analytic").sum())["analytic"], 1.0)


def test_a_fractional_run_is_its_probabilities_exactly():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 150})
    cg.run_package("travel", mode="fractional")
    got = cg.model("tour_mode").check()
    assert np.allclose(got["analytic"], got["simulated"], rtol=0, atol=1e-12)
    assert got["z"].abs().max() < 1e-9


def test_other_coefficients_show_how_far_the_logged_choices_are(ran):
    m = ran.model("tour_mode")
    far = m.with_coefficients({"asc[*/walk]": 3.0, "asc[*/train]": -3.0}).check()
    assert far["z"].abs().max() > 8 > m.check()["z"].abs().max()


def test_an_alternative_nobody_took_still_has_a_row():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 12})
    cg.run_package("travel")
    got = cg.model("tour_mode").check()
    assert got.height == 7 and (got["simulated"] == 0).any()  # seven modes, a dozen households
    assert got["analytic"].sum() == pytest.approx(1.0) and got["simulated"].sum() == pytest.approx(1.0)


def test_a_destination_model_streams_through_check(tmp_path):
    cg = choicegraph.open(copy_with_destination(tmp_path / "proj", b_cbd=0.3), options={"households": 1500})
    cg.run_package("travel")
    got = cg.model("tour_destination").check(by="period")
    assert got["alternative"].dtype == pl.Int64 and got["z"].abs().max() < 5


def test_choosers_group_by_a_column_the_model_does_not_read(ran):
    m, tours = ran.model("tour_mode"), ran.view("tours")
    assert "purpose" not in m.choosers.columns
    got = m.check(by=["purpose", "period"])
    assert set(got["purpose"]) == set(tours["purpose"]) and got["z"].abs().max() < 5
    counted = m.shares(by="purpose").group_by("purpose").agg(pl.col("weight").sum()).sort("purpose")
    assert np.allclose(counted["weight"], tours.group_by("purpose").len().sort("purpose")["len"])
    assert m.check(by="tour_id")["tour_id"].n_unique() == m.choosers.height  # the key is a column too


BLANKS = """
import numpy as np, polars as pl
def build(world, **_):
    whole = np.arange(240) % 3
    codes = lambda *values: pl.Series([values[i] for i in whole])
    world.add("households", pl.DataFrame({"household_id": np.arange(1, 241), "income": np.arange(240) % 7,
        "size": np.arange(240) % 4, "whole": whole,
        "block": codes(None, 1, 2), "area": codes(None, "a", "b"), "yard": codes(None, False, True)}))
"""


def _cars(root: Path, data: str, households: str, terms: str = ""):
    """A run of one model, of none or one car for each household of these data."""
    spec = "model: cars\nunit: households\nalternatives: [none, one]\ncoefficients: cars.csv\nutilities:\n"
    files = {
        "cars.yaml": f"{spec}  - p.asc[alt]\n  - p.inc[alt] * chooser.income\n{terms}",
        "cars.csv": "name,none,one\nasc,,0.5\ninc,,-0.1\n",
    }
    entities = f"entities: {{households: {{key: household_id, {households}}}}}\n"
    cg = choicegraph.open(write_project(root, data, entities, "  - model: models/cars.yaml\n    as: cars\n", files))
    cg.simulate()
    return cg


def test_the_choosers_with_an_empty_cell_are_one_group(tmp_path):
    terms = "  - 0 * (chooser.block == chooser.whole and chooser.area == 'a' and chooser.yard)\n"
    cg = _cars(tmp_path / "p", BLANKS, "attrs: [income, size, whole, block, area, yard]", terms)
    m = cg.model("cars")
    for ask in (m.check, m.shares):
        want = ask(by="whole")  # 0 where the others are empty, which sort first
        assert want.height == 6
        for column in ("block", "area", "yard"):
            got = ask(by=column)
            assert got[column].dtype == cg.view("households")[column].dtype
            assert got.drop(column).equals(want.drop("whole")), column
    assert m.shares(weight="size")["weight"].sum() == pytest.approx(360)  # a weight the model does not read


NAMES = """
import numpy as np, polars as pl
def build(world, **_):
    i = np.arange(60)
    world.add("households", pl.DataFrame({"household_id": i + 1, "income": i % 7, "share": i % 2, "weight": 1.0 + i % 2}))
"""


def test_only_a_name_of_the_results_own_columns_is_refused_as_a_group(tmp_path):
    m = _cars(tmp_path / "p", NAMES, "attrs: [income, share], derived: {again: weight}").model("cars")
    got = m.check(by=["weight", "share"])
    assert got.columns == ["weight", "share", "alternative", "analytic", "simulated", "z"]
    assert got.rows() == m.check(by=["again", "share"]).rows() and set(got["weight"]) == {1.0, 2.0}
    for name in ("weight", "share"):
        with pytest.raises(DataError, match=rf"^cars: by \['{name}'\] are names of the result's own columns"):
            m.shares(by=["household_id", name])
    assert dict(m.shares(by="again").group_by("again").agg(pl.col("weight").sum()).rows()) == {1.0: 30.0, 2.0: 60.0}


def test_without_the_runs_choices_it_says_so():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 100})
    cg.run_until("tour_mode")
    with pytest.raises(DataError, match="this project has none"):
        cg.model("tour_mode").check()


def test_explain_shares_analytic(tmp_path, capsys):
    from choicegraph.cli import main as cli

    out = tmp_path / "run"
    args = [
        "run",
        str(CITY),
        "--packages",
        "travel",
        "--option",
        "households=600",
        "--out",
        str(out),
    ]
    assert cli([*args, "-q"]) == 0
    capsys.readouterr()
    assert cli(["explain", str(out), "tour_mode", "--shares", "--analytic", "--by", "period"]) == 0
    printed = capsys.readouterr().out
    assert all(said in printed for said in ("period", "option", "expected", "took it", "walk", "Beyond 3 either way: "))
    for bad, says in [
        (["--analytic"], "go with --shares"),
        (["--shares", "--analytic", "--where", "weight=2"], "group them with --by"),
        (["--shares", "--analytic", "--by", "nosuch"], "cannot compare: tour_mode: by ['nosuch'] are not columns"),
    ]:
        assert cli(["explain", str(out), "tour_mode", *bad]) == 2
        assert says in capsys.readouterr().err
