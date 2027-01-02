"""keys: names the data that indexes coefficients, and can declare its values."""

import pytest

from choicegraph import SpecError
from choicegraph.engine import compile_model
from choicegraph.schema import problems
from choicegraph.spec import parse_spec
from choicegraph.spec_expressions import Ref


def _raw(keys, utilities=("p.b[purpose]", "p.asc[purpose, alt]"), **extra):
    return {
        "model": "m",
        "unit": "tours",
        "alternatives": ["car", "bus"],
        "keys": keys,
        "utilities": list(utilities),
        **extra,
    }


SHORT = {"purpose": "chooser.tour_purpose"}
DECLARED = {"purpose": {"from": "chooser.tour_purpose", "values": ["work", "school"]}}


def _table(*rows):
    import polars as pl

    return pl.DataFrame(
        [r + (None,) * (5 - len(r)) for r in rows], schema=["name", "index", "value", "car", "bus"], orient="row"
    )


FULL = [("b", "work", 1.0), ("b", "school", 2.0), ("asc", "*", None, None, 0.5)]


@pytest.mark.parametrize("keys", [SHORT, DECLARED])
def test_a_key_stands_for_its_data_reference(keys):
    named = parse_spec(_raw(keys))
    written = parse_spec(_raw(None, ["p.b[chooser.tour_purpose]", "p.asc[chooser.tour_purpose, alt]"]))
    assert [[t.source for t in a.terms] for a in named.alternatives] == [
        [t.source for t in a.terms] for a in written.alternatives
    ]
    assert named.effective_keys() == written.effective_keys()
    assert compile_model(named, _table(*FULL))


def test_param_reads_are_the_different_reads_of_each_parameter_with_their_keys():
    m = parse_spec(
        _raw(
            SHORT,
            ["p.b[purpose, 2] * time", "p.asc[purpose, alt]", "p.asc[purpose, alt] * boxcox(chooser.x, p.lam)"],
            attributes={"time": "c.speed * chooser.x"},
            availability={"bus": "chooser.x > c.speed"},
        )
    )
    purpose = Ref("chooser", "tour_purpose")
    assert {(r.name, r.index, r.by_alt) for r in m.param_reads} == {
        ("b", (purpose, 2), False),
        ("asc", (purpose, "car"), True),
        ("asc", (purpose, "bus"), True),
        ("lam", (), False),
        ("c.speed", (), False),
    }
    assert len({r.text for r in m.param_reads}) == len(m.param_reads) == 5
    assert m.parameter_names() == {"b", "asc", "lam", "c.speed"}


def test_declared_values_need_a_row_each():
    rows = [("b", "work", 1.0), ("asc", "*", None, None, 0.5)]
    assert compile_model(parse_spec(_raw(SHORT)), _table(*rows))  # found when the model runs
    with pytest.raises(SpecError, match=r"no row in the coefficients file for b\[school\]"):
        compile_model(parse_spec(_raw(DECLARED)), _table(*rows))


def test_declared_values_need_a_cell_for_each_alternative_that_has_the_term():
    rows = [("b", "*", 1.0), ("asc", "work", None, None, 0.5)]
    with pytest.raises(SpecError, match=r"asc\[school, bus\]"):
        compile_model(parse_spec(_raw(DECLARED)), _table(*rows))


@pytest.mark.parametrize("index", ["wrok", "work|shop"])
def test_a_row_may_not_name_an_undeclared_value(index):
    with pytest.raises(SpecError, match=r"not one of keys.purpose.values"):
        compile_model(parse_spec(_raw(DECLARED)), _table(*FULL, ("b", index, 3.0)))


@pytest.mark.parametrize("values", [[1, 2], [1.0, 2.0], ["1", "2.0"]])
@pytest.mark.parametrize("rows", [("1", "2"), ("1.0", "2.0")])
def test_declared_whole_numbers_are_the_codes_of_the_csv_in_either_form(values, rows):
    keys = {"purpose": {"from": "chooser.tour_purpose", "values": values}}
    spec = parse_spec(_raw(keys, ["p.b[purpose]"]))
    model = compile_model(spec, _table(*((("b", row, float(i)) for i, row in enumerate(rows)))))
    assert [model.parameter("b", (code,)) for code in ("1", "2")] == [0.0, 1.0]


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        (["purpose"], "give a mapping"),
        ({"alt": "chooser.x"}, "not a valid key name"),
        ({"purpose": "tour_purpose"}, "not a valid data reference"),
        ({"purpose": "dest.area"}, "reads the chooser"),
        ({"purpose": {"from": "chooser.x"}}, "from: and values:"),
        ({"purpose": {"from": "chooser.x", "values": []}}, "give a list"),
        ({"purpose": {"from": "chooser.x", "values": ["a", "a"]}}, "listed twice"),
        ({"purpose": {"from": "chooser.x", "values": [1, 1.0]}}, "listed twice"),
        (
            {k: {"from": "chooser.x", "values": ["a"]} for k in ("purpose", "other")},
            "declares values for chooser.x already",
        ),
    ],
)
def test_key_errors(keys, message):
    with pytest.raises(SpecError, match=message):
        parse_spec(_raw(keys))


def test_a_key_is_not_an_attribute_and_only_indexes():
    with pytest.raises(SpecError, match="is an attribute too"):
        parse_spec(_raw(SHORT, attributes={"purpose": "chooser.x"}))
    with pytest.raises(SpecError, match="unknown name 'purpose'"):
        parse_spec(_raw(SHORT, ["p.b * (purpose == 'work')"]))


@pytest.mark.parametrize("read", ["p.b[dest.area]", "p.b[alt.area]", "p.b[od.dist]", "c.b[dest.area]"])
def test_a_key_that_differs_by_alternative_is_refused(read):
    raw = {"model": "m", "unit": "tours", "od": {"orig": "chooser.home"}, "alternatives": ["zone"]}
    raw |= {"alternatives_from": "zones"}
    with pytest.raises(SpecError, match=r"differs by alternative.*b_x \* "):
        parse_spec({**raw, "utilities": [f"{read} * dest.jobs"]})
    parse_spec({**raw, "utilities": ["p.b[orig.area] * dest.jobs"]})
    lot = {"od": {"orig": "chooser.home", "dest": "chooser.work", "via": "alt"}}
    parse_spec({**raw, **lot, "utilities": ["p.b[dest.area] * alt.jobs"]})  # the chooser's own destination


def test_schema_takes_both_forms():
    for keys in (SHORT, DECLARED):
        assert problems(_raw(keys), "model") == []
    assert problems(_raw({"purpose": {"from": "chooser.x"}}), "model")
