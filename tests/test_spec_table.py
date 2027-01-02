"""One list of utility terms: p.name[alt] and the coefficient CSV's column per
alternative, blank cells, and the index rules (* per key, a|b lists, work/walk keys,
most specific row wins)."""

import ast

import numpy as np
import polars as pl
import pytest

from choicegraph import SpecError
from choicegraph.cli import main as cli
from choicegraph.engine import compile_model, load_coefficients
from choicegraph.expression_values import Evaluator
from choicegraph.spec import parse_spec
from choicegraph.spec_expressions import Ref
from toy_data import build_context

ALTS = ["car", "bus", "walk"]
TERMS = ["p.asc[hh.income_group, alt]", "p.b_cars[alt] * hh.cars", "p.b_cost * (hh.cars + 1) * 2"]


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=200)


def spec(utilities, **extra):
    return parse_spec({"model": "m", "unit": "tours", "alternatives": ALTS, **extra, "utilities": utilities})


def coefs(*rows):
    """(name, index, value or None, car, bus, walk)"""
    schema = {"name": pl.String, "index": pl.String, "value": pl.Float64, **dict.fromkeys(ALTS, pl.Float64)}
    return pl.DataFrame([r + (None,) * (6 - len(r)) for r in rows], schema=schema, orient="row")


CSV = coefs(
    ("asc", "low", None, None, 0.4, 0.4),
    ("asc", "*", None, None, -0.3, 0.6),
    ("b_cars", "", None, None, -0.5, -0.2),
    ("b_cost", "", -0.1),
)


def _value(bound, text):
    return bound.resolve(Ref(*text.split(".")), False)


def test_a_column_per_alternative_and_one_value_for_all(ctx):
    bound = compile_model(spec(TERMS), CSV).bind(ctx)
    U, names = bound.utilities(), bound.spec.alternative_names
    cars, low = _value(bound, "hh.cars"), _value(bound, "hh.income_group") == "low"
    cost = -0.1 * 2 * (1 + cars)
    assert low.any() and (~low).any()
    assert np.allclose(U[:, names.index("car")], cost)  # its cells are blank: the base
    assert np.allclose(U[:, names.index("bus")], np.where(low, 0.4, -0.3) - 0.5 * cars + cost)
    assert np.allclose(U[:, names.index("walk")], np.where(low, 0.4, 0.6) - 0.2 * cars + cost)


def test_a_blank_cell_takes_the_next_most_specific_row():
    table = coefs(("asc", "work", None, None, 1.0), ("asc", "*", None, None, 2.0, 3.0), ("b_cost", "", -0.1))
    m = compile_model(spec(["p.asc[hh.purpose, alt]", "p.b_cost * hh.cars"]), table)
    assert m.parameter("asc", ("work", "bus")) == 1.0
    assert m.parameter("asc", ("work", "walk")) == 3.0  # work's walk cell is blank


def test_a_factor_that_is_blank_takes_out_only_what_it_multiplies():
    m = compile_model(
        spec(["p.b * (hh.cars + p.w[alt] * hh.size)"]),
        coefs(("b", "", -1.0), ("w", "", None, None, 0.5, 0.5)),
    )
    car = m.spec.alternatives[0]
    assert [t.coef for t in car.terms] == ["b"] and set(m.coef_names) > {"b"}


def test_explain_shows_each_term_at_its_alternative(ctx):
    bound = compile_model(spec(TERMS), CSV).bind(ctx)
    terms = bound.explain(bound.ids[0]).filter(pl.col("alternative") == "bus")["term"].to_list()
    assert terms == [
        "asc[hh.income_group,alt] @ bus",
        "b_cars[alt] * hh.cars @ bus",
        "b_cost * (hh.cars + 1) * 2 @ bus",
        "= utility",
    ]
    assert "b_cars[alt] @ walk" in bound.compiled.coef_names  # the choice log's reasons, one per alternative


@pytest.mark.parametrize(
    "terms", [["p.a[alt] * hh.cars", "p.a['bus']"], ["p.a[alt] * (hh.cars - p.a['bus'] * hh.size)"]]
)
@pytest.mark.parametrize("alternatives", [["bus", "walk"], ["walk", "bus"]])
def test_a_coefficient_read_with_alt_and_by_an_alternatives_name_is_refused(terms, alternatives):
    m = spec(terms, alternatives=alternatives)
    with pytest.raises(SpecError, match=r"p\.a is read both with \[alt\] and without; use two names"):
        compile_model(m, coefs(("a", "", None, None, 5.0, 1.0)))


def test_a_term_that_is_the_same_everywhere_is_worked_out_once(ctx, monkeypatch):
    seen = []
    real = Evaluator._eval_node

    def spy(self, node, template):
        if ast.unparse(node) == "(hh.cars + 1) * 2":
            seen.append(node)
        return real(self, node, template)

    monkeypatch.setattr(Evaluator, "_eval_node", spy)
    compile_model(spec(TERMS), CSV).bind(ctx)
    assert len(seen) == 1  # not once per alternative


def test_new_coefficients_start_from_the_whole_spec_again():
    m = compile_model(spec(TERMS), CSV)
    assert [t.source for t in m.spec.alternatives[0].terms] == ["b_cost * (hh.cars + 1) * 2"]  # the others are blank
    all_filled = m.with_coefficients(
        coefs(("asc", "*", None, 1.0, 1.0, 1.0), ("b_cars", "", None, 1.0, 1.0, 1.0), ("b_cost", "", 1.0))
    )
    assert [len(a.terms) for a in all_filled.spec.alternatives] == [3, 3, 3]


def test_a_loaded_table_loads_again(tmp_path):
    (tmp_path / "m.csv").write_text("name,index,value,car,bus,note\nb,,1.5,,,x\nasc,,,,2,\n")
    once = load_coefficients(tmp_path / "m.csv")
    assert once.rows() == [("b", "", 1.5, ""), ("asc", "", 2.0, "bus")]
    assert compile_model(spec(["p.b * hh.cars", "p.asc[alt]"]), once).coefficients.equals(once)


@pytest.mark.parametrize(
    ("csv", "message"),
    [
        ("name,value,car\nb,1,2\nasc,,1\n", "row b, fills both value and car"),
        ("name,value,car\nb,,\nasc,,1\n", "row b, has no value"),
        ("name,value,car\nb,,1\nasc,,1\n", "row b, fills the column car, but m reads p.b without"),
        ("name,value,car\nb,1,\nasc,1,\n", r"row asc, fills value, but m reads p.asc\[..., alt\]"),
        ("name,value,tram\nb,1,\nasc,,1\n", "column 'tram', which is not an alternative of m"),
        ("name,value,car\nb,1,\nb,2,\nasc,,1\n", "duplicate coefficients"),
        ("name,value,car\nb,one,\nasc,,1\n", "a number or blank"),
    ],
)
def test_csv_errors(tmp_path, csv, message):
    (tmp_path / "m.csv").write_text(csv)
    with pytest.raises(SpecError, match=message):
        compile_model(spec(["p.b * hh.cars", "p.asc[alt]"]), tmp_path / "m.csv")


def test_missing_row_for_a_key_is_an_error():
    with pytest.raises(SpecError, match=r"no row in the coefficients file for asc\[\?, bus\]|asc\[work, bus\]"):
        compile_model(spec(["p.asc['work', alt]"]), coefs(("asc", "school", None, None, 1.0)))


def test_index_rules_star_lists_and_most_specific():
    m = compile_model(
        spec(["p.asc[hh.purpose, hh.cars, alt]"]),
        coefs(
            ("asc", "*/*", None, 0.0, 0.0, 0.0),
            ("asc", "work/*", None, None, 1.0, 1.0),
            ("asc", "work/0", None, None, 2.0),
            ("asc", "school|shop/*", None, 3.0, 3.0, 3.0),
        ),
    )
    for _ in range(2):  # the second time from what the first kept
        assert m.parameter("asc", ("work", "0", "bus")) == 2.0  # no *
    assert m.parameter("asc", ("work", "1", "walk")) == 1.0  # one *
    assert m.parameter("asc", ("shop", "1", "walk")) == 3.0  # from a list
    assert m.parameter("asc", ("other", "1", "car")) == 0.0  # all *
    with pytest.raises(SpecError):
        m.parameter("missing", ("work",))


def test_tied_rows_are_an_error_unless_a_more_specific_row_settles_them():
    m = spec(["p.asc[hh.purpose, hh.cars, alt]"])
    rows = [("asc", "work/*", None, 1.0, 1.0, 1.0), ("asc", "*/0", None, 2.0, 2.0, 2.0)]
    with pytest.raises(SpecError, match="equally well"):
        compile_model(m, coefs(*rows))
    assert compile_model(m, coefs(*rows, ("asc", "work/0", None, 3.0, 3.0, 3.0)))


def test_a_lone_star_matches_any_number_of_keys_and_the_alternative():
    m = spec(["p.asc[hh.purpose, hh.cars, alt]", "p.b[alt] * hh.size"])
    rows = [("asc", "*", None, 1.0, 1.0, 1.0), ("asc", "work/*", None, None, 2.0), ("b", "*", None, 3.0, 3.0, 3.0)]
    model = compile_model(m, coefs(*rows))
    assert model.parameter("asc", ("shop", "1", "bus")) == 1.0 and model.parameter("asc", ("work", "1", "bus")) == 2.0
    assert model.parameter("asc", ("work", "1", "walk")) == 1.0  # work's walk cell is blank
    assert model.parameter("b", ("car",)) == 3.0
    row = model.value_row("asc", ("shop", "1", "bus"))
    assert model.values.row(row) == ("asc", "*", 1.0, "bus")
    assert model.coefficient_table("asc").rows() == [("work", "*", 1.0, 2.0, 1.0), ("*", "*", 1.0, 1.0, 1.0)]
    both = compile_model(m, coefs(*rows, ("asc", "*/*", None, 4.0)))  # a * for each key says more than a lone one
    assert both.parameter("asc", ("shop", "1", "car")) == 4.0 and both.parameter("asc", ("shop", "1", "bus")) == 1.0


def test_a_lone_star_settles_no_tie():
    """It is the least specific row of all, so the lookup would take whichever tied row the file has first."""
    m = spec(["p.b[hh.income_group, hh.purpose, hh.cars]"])
    rows = [("b", "low/*/*", 1.0), ("b", "*/*/0", 2.0)]
    for more in ([], [("b", "*", 0.0)], [("b", "*/*/*", 0.0)]):
        with pytest.raises(SpecError, match=r"low/\*/\* and b,\*/\*/0 both match b\[low/\*/0\] equally well"):
            compile_model(m, coefs(*rows, *more))
    settled = compile_model(m, coefs(*rows, ("b", "*", 0.0), ("b", "low/*/0", 3.0)))
    assert settled.parameter("b", ("low", "work", "0")) == 3.0 and settled.parameter("b", ("mid", "work", "1")) == 0.0


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"utilities": {"car": ["p.asc"]}}, "write one list of terms for every alternative"),
        ({"base": "car", "utilities": ["p.asc[alt]"]}, "base: not used"),
        ({"utilities": [{"x": 1}]}, "each item is one term"),
        ({"utilities": [True]}, "each item is one term"),
        ({"utilities": "p.asc[alt]"}, "write the utility as a list with one term per item"),
        ({"utilities": []}, "write the utility as a list"),
        ({"utilities": ["p.asc[alt] + p.b * hh.cars"]}, r"utilities\[0\]: write one term per item"),
        ({"utilities": ["p.b * alt.size"]}, "alt. reads the table"),
        ({"utilities": ["p.b * od[alt].fare"]}, "alt only indexes a coefficient"),
        ({"utilities": ["p.b * (alt == 'car')"]}, "alt only indexes a coefficient"),
        ({"utilities": ["p.asc[alt, hh.cars]"]}, "alt comes last"),
        ({"alternatives": ["car", "value"], "utilities": ["p.b * hh.cars"]}, "no alternative may be named 'value'"),
        ({"utilities": ["p.b * hh.cars", "p.b[alt]"]}, None),
    ],
)
def test_spec_errors(raw, message):
    full = {"model": "m", "unit": "tours", "alternatives": ALTS, **raw}
    if message is None:  # read both ways: found when the coefficients are read
        with pytest.raises(SpecError, match="p.b is read both with \\[alt\\] and without"):
            compile_model(parse_spec(full), {"b": 1.0})
        return
    with pytest.raises(SpecError, match=message):
        parse_spec(full)


def test_a_table_of_alternatives_has_no_columns():
    with pytest.raises(SpecError, match="no column per alternative"):
        parse_spec(
            {
                "model": "m",
                "unit": "tours",
                "alternatives_from": "zones",
                "alternatives": ["zone"],
                "utilities": ["p.b[alt] * dest.jobs"],
            }
        )


def test_spec_show_joins_the_terms_and_their_coefficients(tmp_path, capsys):
    (tmp_path / "m.csv").write_text("name,index,value,bus,walk\nasc,,,0.4,0.6\nb,,-1.25,,\n")
    (tmp_path / "m.yaml").write_text(
        "model: m\nunit: tours\ncoefficients: m.csv\nalternatives: [car, bus, walk]\n"
        "utilities:\n  - p.asc[alt]\n  - p.b * hh.cars\n"
    )
    assert cli(["spec", "show", str(tmp_path / "m.yaml")]) == 0
    rows = [line for line in capsys.readouterr().out.splitlines() if line.startswith("│")]
    assert [c.strip() for c in rows[1].strip("│").split("┆")] == ["p.asc[alt]", "", "0.4", "0.6"]
    assert [c.strip() for c in rows[2].strip("│").split("┆")] == ["p.b * hh.cars", "-1.25", "-1.25", "-1.25"]


def test_spec_show_and_coefficients_read_the_constants_of_the_project_the_spec_sits_in(tmp_path, capsys):
    (tmp_path / "project.yaml").write_text("name: p\nseed: 1\nrun: []\n")
    (tmp_path / "constants.yaml").write_text("cost_per_mile: 0.2\n")
    (tmp_path / "m.csv").write_text("name,index,value,bus\nasc,,,0.4\n")
    (tmp_path / "m.yaml").write_text(
        "model: m\nunit: tours\ncoefficients: m.csv\nalternatives: [car, bus]\n"
        "utilities:\n  - p.asc[alt]\n  - c.cost_per_mile * hh.cars\n"
    )
    assert cli(["spec", "show", str(tmp_path / "m.yaml")]) == 0
    assert "c.cost_per_mile" in capsys.readouterr().out
    assert cli(["coefficients", str(tmp_path / "m.yaml"), "asc"]) == 0


def test_a_coefficients_row_with_too_many_fields_names_the_file(tmp_path):
    (tmp_path / "m.csv").write_text("name,index,value\nb,,-1.25,a note, with a comma\n")
    with pytest.raises(SpecError, match=r"m\.csv.*double quotes"):
        load_coefficients(tmp_path / "m.csv")


def test_coefficient_table_by_key_and_alternative(tmp_path, capsys):
    (tmp_path / "m.csv").write_text("name,index,value,bus,walk\nasc,low,,0.4,0.4\nasc,*,,-0.3,0.6\nb,,1,,\n")
    (tmp_path / "m.yaml").write_text(
        "model: m\nunit: tours\ncoefficients: m.csv\nalternatives: [car, bus, walk]\n"
        "utilities:\n  - p.asc[hh.income_group, alt]\n  - p.b * hh.cars\n"
    )
    assert cli(["coefficients", str(tmp_path / "m.yaml"), "asc"]) == 0
    rows = [line for line in capsys.readouterr().out.splitlines() if line.startswith("│")]
    assert "hh.income_group" in rows[0] and "car" in rows[0] and "walk" in rows[0]
    assert "low" in rows[1] and rows[1].count("0.4") == 2
    assert "*" in rows[2] and "-0.3" in rows[2] and "0.6" in rows[2]


def test_in_a_list_of_values(ctx):
    written = compile_model(
        spec(["p.b * (hh.cars in [0, 2])", "p.c * (hh.income_group not in ['low'])"]), {"b": 1.0, "c": 10.0}
    )
    U = written.bind(ctx).utilities()[:, 0]
    cars, low = _value(written.bind(ctx), "hh.cars"), _value(written.bind(ctx), "hh.income_group") == "low"
    assert np.allclose(U, np.isin(cars, [0, 2]) + 10.0 * ~low)


@pytest.mark.parametrize(
    ("term", "message"),
    [
        ("p.b * (hh.cars in hh.size)", "after 'in' write a list of values"),
        ("p.b * (hh.cars in [hh.size])", "after 'in' write a list of values"),
        ("p.b * (hh.cars in [])", "after 'in' write a list of values"),
        ("p.b * (hh.cars == [1])", "only allowed after 'in'"),
    ],
)
def test_list_errors(term, message):
    with pytest.raises(SpecError, match=message):
        spec([term])
