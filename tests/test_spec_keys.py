"""keys: names the data that indexes coefficients, and can declare its values."""

import pytest

from choicegraph import SpecError, compile_model, parse_spec
from choicegraph.schema import problems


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


def test_keys_index_nest_scales():
    raw = _raw(DECLARED, ["p.asc[alt]"], nests={"car": {"scale": "p.mu[purpose]", "members": ["car"]}})
    with pytest.raises(SpecError, match=r"mu\[school\]"):
        compile_model(parse_spec(raw), _table(("asc", "", None, None, 0.5), ("mu", "work", 0.5)))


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


def test_schema_takes_both_forms():
    for keys in (SHORT, DECLARED):
        assert problems(_raw(keys), "model") == []
    assert problems(_raw({"purpose": {"from": "chooser.x"}}), "model")
