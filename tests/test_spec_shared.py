"""Shared utility terms: utilities: all:, p.name[alt], base:, and the coefficient CSV's
index rules (* per key, a|b lists, work/walk keys, most specific row wins)."""

import ast
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "examples")]

from choicegraph import SpecError, compile_model, parse_spec  # noqa: E402
from choicegraph.cli import main as cli  # noqa: E402
from choicegraph.engine import BoundModel  # noqa: E402
from toy_data import build_context  # noqa: E402

ALTS = ["car", "bus", "walk"]


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=200)


def spec(utilities, **extra):
    return parse_spec({"model": "m", "unit": "tours", "alternatives": extra.pop("alternatives", ALTS), **extra,
                       "utilities": utilities})  # fmt: skip


def coefs(*rows):
    return pl.DataFrame(rows, schema=["name", "index", "value"], orient="row")


SHARED = {"all": ["p.asc[hh.income_group, alt]", "p.b_cars[alt] * hh.cars", "p.b_cost * (hh.cars + 1) * 2"]}
CSV = coefs(
    ("asc", "low/bus|walk", 0.4),
    ("asc", "*/bus", -0.3),
    ("asc", "*/walk", 0.6),
    ("asc", "*", 9.0),  # never read: car is the base
    ("b_cars", "bus", -0.5),
    ("b_cars", "walk", -0.2),
    ("b_cost", "", -0.1),
)
WRITTEN = {
    "car": ["p.b_cost * (hh.cars + 1) * 2"],
    "bus": ["p.asc[hh.income_group, 'bus']", "p.b_cars['bus'] * hh.cars", "p.b_cost * (hh.cars + 1) * 2"],
    "walk": ["p.asc[hh.income_group, 'walk']", "p.b_cars['walk'] * hh.cars", "p.b_cost * (hh.cars + 1) * 2"],
}


def test_shared_terms_equal_writing_each_alternative_out(ctx):
    shared = compile_model(spec(SHARED, base="car"), CSV).bind(ctx)
    written = compile_model(spec(WRITTEN), CSV).bind(ctx)
    assert np.allclose(shared.utilities(), written.utilities())
    low = shared._resolve(_ref("hh.income_group"), False) == "low"
    bus = shared.spec.alternative_names.index("bus")
    U = shared.utilities()[:, bus] - (-0.5 * _cars(shared) - 0.1 * 2 * (1 + _cars(shared)))
    assert low.any() and (~low).any()
    assert np.allclose(U[low], 0.4) and np.allclose(U[~low], -0.3)


def _ref(text):
    from choicegraph.spec import Ref

    return Ref(*text.split("."))


def _cars(bound):
    return bound._resolve(_ref("hh.cars"), False)


def test_base_alternative_gets_no_alt_coefficient_even_under_a_star():
    m = spec(SHARED, base="car")
    car = m.alternatives[0]
    assert [t.source for t in car.terms] == ["b_cost * (hh.cars + 1) * 2 @ car"]
    assert compile_model(m, CSV)  # asc,* and no b_cars row for car: fine, car is the base


def test_explain_shows_each_shared_term_at_its_alternative(ctx):
    bound = compile_model(spec(SHARED, base="car"), CSV).bind(ctx)
    terms = bound.explain(bound.ids[0]).filter(pl.col("alternative") == "bus")["term"].to_list()
    assert terms == [
        "asc[hh.income_group,alt] @ bus",
        "b_cars[alt] * hh.cars @ bus",
        "b_cost * (hh.cars + 1) * 2 @ bus",
        "= utility",
    ]
    assert "b_cars[alt] @ walk" in bound.compiled.coef_names  # the choice log's reasons, one per alternative


def test_shared_term_is_worked_out_once(ctx, monkeypatch):
    seen = []
    real = BoundModel._eval_node

    def spy(self, node, template):
        if ast.unparse(node) == "(hh.cars + 1) * 2":
            seen.append(node)
        return real(self, node, template)

    monkeypatch.setattr(BoundModel, "_eval_node", spy)
    compile_model(spec(SHARED, base="car"), CSV).bind(ctx)
    assert len(seen) == 1  # not once per alternative


def test_alternatives_only_in_all_need_no_own_utility():
    m = spec({"all": ["p.asc[alt]"], "walk": ["p.b * hh.cars"]})
    assert [a.name for a in m.alternatives] == ALTS
    assert len(m.alternatives[2].terms) == 2


def test_missing_row_for_an_alternative_is_an_error():
    m = spec({"all": ["p.asc[alt]"]}, base="car")
    with pytest.raises(SpecError, match=r"no row in the coefficients file for asc\[walk\]"):
        compile_model(m, coefs(("asc", "bus", 1.0)))
    assert compile_model(m, coefs(("asc", "bus", 1.0), ("asc", "*", 0.0)))  # *,0 covers the rest


def test_index_rules_star_lists_and_most_specific():
    m = compile_model(
        spec({"all": ["p.asc[hh.purpose, hh.cars, alt]"]}),
        coefs(
            ("asc", "*/*/*", 0.0),
            ("asc", "work/*/bus|walk", 1.0),
            ("asc", "work/0/bus", 2.0),
            ("asc", "school|shop/*/*", 3.0),
        ),
    )
    assert m.parameter("asc", ("work", "0", "bus")) == 2.0  # no *
    assert m.parameter("asc", ("work", "1", "walk")) == 1.0  # one *
    assert m.parameter("asc", ("shop", "1", "walk")) == 3.0  # two *, from a list
    assert m.parameter("asc", ("other", "1", "car")) == 0.0  # all *


def test_tied_rows_are_an_error_unless_a_more_specific_row_settles_them():
    m = spec({"all": ["p.asc[hh.purpose, alt]"]})
    rows = [("asc", "work/*", 1.0), ("asc", "*/walk", 2.0), ("asc", "*/*", 0.0)]
    with pytest.raises(SpecError, match=r"asc,work/\* and asc,\*/walk both match asc\[work/walk\]"):
        compile_model(m, coefs(*rows))
    assert compile_model(m, coefs(*rows, ("asc", "work/walk", 3.0))).parameter("asc", ("work", "walk")) == 3.0


def test_two_rows_giving_one_index_are_an_error():
    with pytest.raises(SpecError, match=r"asc,bus\|walk and asc,walk both give asc\[walk\]"):
        compile_model(spec({"all": ["p.asc[alt]"]}), coefs(("asc", "bus|walk", 1.0), ("asc", "walk", 2.0)))


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"alternatives": ["all", "bus"], "utilities": {"bus": ["1"]}}, "no alternative may be named 'all'"),
        ({"base": "car", "utilities": {"car": ["1"], "bus": ["1"], "walk": ["1"]}}, "has no all:"),
        ({"base": "tram", "utilities": {"all": ["p.asc[alt]"]}}, "'tram' is not one of the alternatives"),
        ({"utilities": {"all": ["p.asc[alt]"]}, "availability": {"all": "hh.cars > 0"}}, "all: is for utilities"),
        ({"utilities": {"all": [{"x": 1}]}}, "each item is one term"),
        ({"utilities": {"all": "p.asc[alt]"}}, "write the utility as a list with one term per item"),
        ({"utilities": {"all": ["p.asc[alt]"], "car": ["p.b * hh.cars + p.c"]}}, r"car\[0\]: write one term per item"),
        ({"utilities": {"all": ["p.asc[alt]"], "car": []}}, "write the utility as a list"),
        ({"utilities": {"all": ["p.b * alt.size"]}}, "alt. reads the table"),
    ],
)
def test_spec_errors(raw, message):
    with pytest.raises(SpecError, match=message):
        parse_spec({"model": "m", "unit": "tours", "alternatives": ALTS, **raw})


def test_alt_is_only_bound_inside_all():
    with pytest.raises(SpecError, match="alt names each alternative only inside utilities: all:"):
        spec({"car": ["p.asc[alt]"], "bus": ["1"], "walk": ["1"]})


def test_coefficient_table_by_key_and_alternative(tmp_path, capsys):
    (tmp_path / "m.csv").write_text("name,index,value\nasc,low/bus|walk,0.4\nasc,*/bus,-0.3\nasc,*/walk,0.6\nb,,1\n")
    (tmp_path / "m.yaml").write_text(
        "model: m\nunit: tours\ncoefficients: m.csv\nalternatives: [car, bus, walk]\nbase: car\n"
        "utilities:\n  all:\n    - p.asc[hh.income_group, alt]\n  car:\n    - p.b * hh.cars\n"
    )
    assert cli(["coefficients", str(tmp_path / "m.yaml"), "asc"]) == 0
    out = capsys.readouterr().out
    rows = [line for line in out.splitlines() if line.startswith("│")]
    assert "hh.income_group" in rows[0] and "car" in rows[0] and "walk" in rows[0]
    assert "low" in rows[1] and rows[1].count("0.4") == 2  # bus and walk, from one row with a list
    assert "*" in rows[2] and "-0.3" in rows[2] and "0.6" in rows[2]  # any other income group
    assert all(" 0.0 " in r for r in rows[1:])  # car is the base
