"""The whole utility of an option, as the app writes it (ui/option_formulas.py)."""

from types import SimpleNamespace

from choicegraph.core.editing.spec_reader import read_model
from choicegraph.ui.option_formulas import option_formulas

SPEC = """\
unit: zones
attributes:
  places: dest.shops + dest.food
  car: {by_car: places, time: od.car + od.wait}
  bus: {by_bus: "where(od.BOARDS > 0, places, 0)", time: od.ride, fare: od.fare}
sets: {pt: [bus]}
alternatives: [car, bus, walk]
utilities:
- by_car * exp(-od.car / p.car_minutes)
- by_bus * exp(-od.ride / p.bus_minutes)
- p.time * time
- p.walk * (alt == 'walk') * od.dist
- p.asc[alt] + p.pt * (alt in pt)
- p.money * (fare + by_bus + od.toll) / chooser.income
"""


def formulas(tmp_path):
    spec = tmp_path / "m.yaml"
    spec.write_text(SPEC, encoding="utf-8")
    view = read_model(spec, lambda name: None, spec.name)
    got = option_formulas(view, SimpleNamespace(ask=lambda token: None))
    assert got is not None
    return {code: [got["texts"][i] for i in places] for code, places in got["options"].items()}


def test_an_option_has_the_terms_that_are_not_0_for_it_with_its_own_attributes_written_out(tmp_path):
    got = {code: [t["text"] for t in terms] for code, terms in formulas(tmp_path).items()}
    assert got["car"] == [
        "places * exp(-od.car / p.car_minutes)",
        "p.time * (od.car + od.wait)",
        "p.asc[alt]",  # nor the part of the sum for another group
        "p.money * od.toll / chooser.income",  # no part of the sum that it does not have
    ]
    assert got["bus"] == [
        "where(od.BOARDS > 0, places, 0) * exp(-od.ride / p.bus_minutes)",
        "p.time * od.ride",
        "p.asc[alt] + p.pt * (alt in pt)",
        "p.money * (od.fare + where(od.BOARDS > 0, places, 0) + od.toll) / chooser.income",
    ]
    # it has no time, and nothing of what car and bus reach
    assert got["walk"] == [
        "p.walk * (alt == 'walk') * od.dist",
        "p.asc[alt]",
        "p.money * od.toll / chooser.income",
    ]


def test_a_term_is_dropped_with_a_number_that_multiplies_it_and_not_with_one_that_divides(tmp_path):
    car = formulas(tmp_path)["car"]
    assert [(t["refs"], t["drops"]) for t in car] == [([0], []), ([0], [0]), ([0], [0]), ([0], [0])]


def test_a_model_whose_options_are_not_listed_has_none(tmp_path):
    spec = tmp_path / "m.yaml"
    spec.write_text("unit: persons\nutilities:\n- p.a * person.age\n", encoding="utf-8")
    assert option_formulas(read_model(spec, lambda name: None, spec.name), SimpleNamespace()) is None
