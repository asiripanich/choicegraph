"""Utilities are lists with one term per item, for every alternative, all:, utility: and reply:."""

import pytest

from choicegraph import SpecError, parse_spec
from choicegraph.core.choice import parse_entity_choice
from choicegraph.schema import problems
from choicegraph.spec import load_spec, split_terms


@pytest.mark.parametrize(
    ("text", "terms"),
    [
        ("p.asc", ["p.asc"]),
        ("p.b * (od.fare + dest.parking)", ["p.b * (od.fare + dest.parking)"]),
        ("p.asc + p.b * x", ["p.asc", "p.b * x"]),
        ("p.a * x - p.b * y", ["p.a * x", "-p.b * y"]),
        ("p.a - (x < 2)", ["p.a", "-(x < 2)"]),
        ("p.a\n+ log(x + 1)", ["p.a", "log(x + 1)"]),
        ("-p.a * x", ["-p.a * x"]),
        ("p.a +", ["p.a +"]),  # does not parse: the parser reports it
    ],
)
def test_split_terms(text, terms):
    assert split_terms(text) == terms


def _spec(utilities):
    return {"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": utilities}


@pytest.mark.parametrize(
    ("utilities", "message"),
    [
        ({"a": "p.k", "b": [0]}, r"m.utilities.a: write the utility as a list with one term per item"),
        (
            {"a": ["p.k + p.j * x"], "b": [0]},
            r"m.utilities.a\[0\]: write one term per item; this item holds 2: p.k; p.j",
        ),
        ({"a": ["p.k"], "b": [True]}, r"m.utilities.b\[0\]: each item is one term"),
        ({"all": ["p.asc[alt]"], "a": [], "b": [0]}, r"m.utilities.a: write the utility as a list"),
        ({"all": ["p.asc[alt] + p.k"]}, r"m.utilities.all\[0\]: write one term per item"),
    ],
)
def test_utility_errors(utilities, message):
    with pytest.raises(SpecError, match=message):
        parse_spec(_spec(utilities))


def test_items_sum_to_the_same_terms_as_one_sum_grouped_by_coefficient():
    m = parse_spec(_spec({"a": ["p.k * chooser.x", "p.k * chooser.y", "p.j"], "b": [0]}))
    a, b = m.alternatives
    assert [t.coef for t in a.terms] == ["k", "j"]  # p.k's two items are one term, k x (x + y)
    assert a.utility.source == "p.k * chooser.x + p.k * chooser.y + p.j"
    assert [t.expr.source for t in b.terms] == ["0"]


def test_an_item_with_two_terms_names_its_file_and_line(tmp_path):
    (tmp_path / "m.yaml").write_text(
        "model: m\nunit: tours\nalternatives: [a, b]\nutilities:\n  a:\n    - p.k\n    - p.j * x + p.i\n  b:\n    - 0\n"
    )
    with pytest.raises(SpecError, match=r"m.yaml:7: m.utilities.a\[1\]: write one term per item"):
        load_spec(tmp_path / "m.yaml")


def test_choice_among_entities_and_its_reply_take_lists():
    raw = {"model": "m", "chooser": "firms", "alternatives": "buildings", "utility": "p.rent * price"}
    with pytest.raises(SpecError, match="m.utility: write the utility as a list"):
        parse_entity_choice(raw)
    with pytest.raises(SpecError, match=r"m.utility\[0\]: write one term per item"):
        parse_entity_choice({**raw, "utility": ["p.rent * price + p.size * floorspace"]})
    with pytest.raises(SpecError, match="m.match.reply: write the utility as a list"):
        parse_entity_choice({**raw, "utility": ["p.rent * price"], "match": {"reply": "p.a * age"}})


def test_schema_wants_a_list():
    spec = {"model": "m", "unit": "tours", "alternatives": ["a"], "utilities": {"a": "p.k"}}
    assert problems(spec, "model") == ["utilities.a: expected a list, got a string: a list with one term per item"]
    assert problems({**spec, "utilities": {"a": []}}, "model") == ["utilities.a: needs at least 1 item"]
    assert problems({**spec, "utilities": {"a": ["p.k", 0]}}, "model") == []
