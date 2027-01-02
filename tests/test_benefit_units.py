"""The `benefits:` block of a spec (choicegraph/benefit_units.py): check asks made-up choosers what one more dollar and one more minute take from
their utility, and says where the block says another amount."""

import pytest

from choicegraph.core.check.graph import describe

MODEL = "packages/travel/models/tour_mode.yaml"
BLOCK = """
benefits:
  money: -p.b_cost / income_scale
  minutes: -p.b_cost * p.wtp_auto_time / income_scale
  check: {money: {train_fare: 1}, minutes: {car_time: 1}}
"""


def with_block(city, *swaps: tuple[str, str]) -> list[str]:
    """What check says of the city once its model has the block, with these changes to the model."""
    path = city / MODEL
    text = path.read_text(encoding="utf-8").replace("\nnests:", f"{BLOCK}\nnests:")
    for old, new in swaps:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    return describe(city).problems


def test_a_block_that_says_what_the_model_does_is_right(city):
    assert with_block(city) == []
    assert describe(city).benefits_by == "tour_mode"


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("money: -p.b_cost", "money: p.b_cost", "has to be above 0 for everybody"),
        ("{train_fare: 1}", "{train_fare: 0.01}", "takes 100 times as much utility from train"),
        ("money: -p.b_cost / income_scale", "money: -p.b_cost", "is not one number for each chooser"),
        ("p.b_cost * (cost +", "p.b_cost * (log(cost + 1) +", "is not one number for each chooser"),
        ("{car_time: 1}", "{car_time: 1, train_ivt: 1}", "takes 0.6667 times as much utility from train"),
        ("{train_fare: 1}", "{tolls: 1}", "no option reads the skim tolls"),
        ("money: {train_fare: 1}, ", "", "name a skim of money"),
        ("check: {money: {train_fare: 1}, ", "income: 3 dollars\n  check: {money: {train_fare: 1}, ", "a household's income"),
        (
            "check: {money: {train_fare: 1}, ",
            "value_of_time: 15\n  check: {money: {train_fare: 1}, ",
            "without money:",
        ),
    ],
)  # fmt: skip
def test_a_block_that_says_something_else_is_a_problem_that_tells_what(city, old, new, says):
    problems = with_block(city, (old, new))
    assert len([p for p in problems if says in p and "benefits" in p]) == 1, problems


def test_a_coefficient_that_is_still_to_be_estimated_is_no_problem(city):
    rows = city / MODEL.replace(".yaml", ".csv")
    rows.write_text(rows.read_text(encoding="utf-8").replace("b_cost,,-0.35", "b_cost,,0"), encoding="utf-8")
    assert with_block(city) == []


def test_an_hour_from_a_study_says_where_it_is_from(city):
    minutes = "  money: -p.b_cost / income_scale\n", "  value_of_time: 15\n"
    check = "money: {train_fare: 1}, ", ""
    assert any("source: say where" in p for p in with_block(city, minutes, check))


def test_one_model_of_a_project_says_what_money_is_worth(city):
    models = city / "packages/travel/models"
    with_block(city)
    for ending in ("yaml", "csv"):
        text = (models / f"tour_mode.{ending}").read_text(encoding="utf-8")
        text = text.replace("model: tour_mode", "model: again").replace("tour_mode.csv", "again.csv")
        (models / f"again.{ending}").write_text(text, encoding="utf-8")
    package = city / "packages/travel/package.yaml"
    step = "  - model: models/tour_mode.yaml\n"
    package.write_text(
        package.read_text(encoding="utf-8").replace(step, f"{step}  - model: models/again.yaml\n"), encoding="utf-8"
    )
    assert any("benefits" in p and "tour_mode" in p and "again" in p for p in describe(city).problems)
