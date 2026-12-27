"""utilities: and utility: are lists with one term per item."""

import pytest

from choicegraph import SpecError
from choicegraph.core.choices.entity_choice import parse_entity_choice
from choicegraph.schema import problems
from choicegraph.spec import parse_spec, split_terms
from choicegraph.spec_files import load_spec
from choicegraph.spec_tree import unparse

DESCRIBED = "one list of terms for every alternative; p.name[alt] is a CSV column per alternative"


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
        ("p.k", r"m.utilities: write the utility as a list with one term per item"),
        (["p.k + p.j * x"], r"m.utilities\[0\]: write one term per item; this item holds 2: p.k; p.j"),
        ([True], r"m.utilities\[0\]: each item is one term"),
    ],
)
def test_utility_errors(utilities, message):
    with pytest.raises(SpecError, match=message):
        parse_spec(_spec(utilities))


def test_each_item_is_a_term_of_every_alternative():
    m = parse_spec(_spec(["p.k * chooser.x", "p.k * chooser.y", "p.j"]))
    for a in m.alternatives:
        assert [t.coef for t in a.terms] == ["k", "k", "j"]
        assert a.utility.source == "p.k * chooser.x + p.k * chooser.y + p.j"


def test_text_in_quotes_keeps_its_spaces():
    """A label of two spaces is compared as the data has it, wherever a spec or a formula of a step reads it."""
    is_band = "chooser.band  ==\n '20  to 30'"
    raw = {
        **_spec([f"p.k * ({is_band})", "p.k * in_band"]),
        "attributes": {"in_band": is_band},
        "availability": {"a": is_band},
        "filter": is_band,
    }
    m = parse_spec(raw)
    (first, second), rule = m.alternatives[0].terms, m.alternatives[0].available
    assert "'20  to 30'" in first.source and "'20  to 30'" in unparse(second.expr.tree)
    assert rule is not None and m.filter is not None
    assert rule.source == m.filter.source == "chooser.band == '20  to 30'"
    assert split_terms("p.a * (x  == 'b  c') + p.d") == ["p.a * (x == 'b  c')", "p.d"]
    raw = {
        "model": "m",
        "chooser": "firms",
        "alternatives": "buildings",
        "utility": ["p.k * (kind  == 'semi  detached')"],
    }
    assert "'semi  detached'" in parse_entity_choice(raw).spec.alternatives[0].terms[0].source


def test_an_item_with_two_terms_names_its_file_and_line(tmp_path):
    (tmp_path / "m.yaml").write_text(
        "model: m\nunit: tours\nalternatives: [a, b]\nutilities:\n  - p.k\n  - p.j * x + p.i\n"
    )
    with pytest.raises(SpecError, match=r"m.yaml:6: m.utilities\[1\]: write one term per item"):
        load_spec(tmp_path / "m.yaml")


def test_choice_among_entities_and_its_reply_take_lists():
    raw = {"model": "m", "chooser": "firms", "alternatives": "buildings", "utility": "p.rent * price"}
    with pytest.raises(SpecError, match="m.utility: write the utility as a list"):
        parse_entity_choice(raw)
    with pytest.raises(SpecError, match=r"m.utility\[0\]: write one term per item"):
        parse_entity_choice({**raw, "utility": ["p.rent * price + p.size * floorspace"]})


def test_schema_wants_a_list():
    spec = {"model": "m", "unit": "tours", "alternatives": ["a"], "utilities": "p.k"}
    assert problems(spec, "model") == ["utilities: expected a list, got a string: " + DESCRIBED]
    assert problems({**spec, "utilities": []}, "model") == ["utilities: needs at least 1 item"]
    assert problems({**spec, "utilities": ["p.k", 0]}, "model") == []


def test_a_utility_of_hundreds_of_terms_parses():
    """A mode choice spec imported from ActivitySim has one term per row: the sum is as deep as it is long."""
    spec = parse_spec(
        {
            "model": "many",
            "unit": "persons",
            "alternatives": ["a"],
            "utilities": [f"p.b{i} * chooser.x" for i in range(900)],
        }
    )
    assert len(spec.alternatives[0].terms) == 900


def test_an_item_is_read_for_each_alternative_as_if_it_were_the_only_one():
    """An item is parsed for the first alternative and given to the ones that read it alike, so whichever comes first,
    each alternative has the same terms."""
    raw = {
        "model": "m",
        "unit": "tours",
        "alternatives": ["walk", "bus", "rail", "car"],
        "sets": {"transit": ["bus", "rail"]},
        "keys": {"purpose": "chooser.purpose"},
        "attributes": {
            "far": "od.DIST > 3",
            "for alt in transit": {"wait": "od[alt].WAIT", "minutes": "wait + 5"},
            "car": {"minutes": "od.TIME", "fee": "chooser.fee"},
            "cost": "far + fee",  # only a car has a fee: for the others this is far itself
        },
        "utilities": [
            "p.asc[purpose, alt]",
            "p.b * p.c[alt] * minutes",
            "p.d[alt] * boxcox(minutes, p.lam[alt])",
            "p.h * boxcox(far, p.lam[alt])",
            "where(p.i[alt] > 2 and not p.i[alt] > c.top, p.j[alt], p.k) * cost",
            "p.e * (far and wait > 2)",
            "p.f[alt] * far",
            "p.g['@ walk @ bus'] * cost",
            "p.s[alt] * ((p.r[alt] > 2) * far - (p.r['walk'] > 2) * cost)",  # told apart at walk as well
            "minutes",
        ],
        "availability": {"for alt in transit": "od[alt].WAIT > 0"},
    }

    def read(alternatives):
        m = parse_spec({**raw, "alternatives": alternatives})
        terms = {a.name: [(t.coef, t.expr.source, t.source) for t in a.terms] for a in m.alternatives}
        reads = {a.name: (a.utility.source, a.utility.params, a.utility.refs) for a in m.alternatives}
        return terms, reads, {k: e.source for k, e in m.effective.items()}, m.requires()

    names = raw["alternatives"]
    first = read(names)
    assert first[0]["rail"][0] == ("asc[chooser.purpose,alt] @ rail", "1.0", "asc[chooser.purpose,alt]")
    assert ("f[alt] @ walk", "od.DIST > 3", "f[alt] * far") in first[0]["walk"]
    for alt in ("walk", "bus"):  # each alternative's own coefficients, and the attributes that the item names
        assert ("h", f"boxcox(far, p.lam['{alt}'])", f"h * boxcox(far, p.lam['{alt}'])") in first[0][alt]
        condition = "where(i[alt] > 2 and (not i[alt] > c.top),j[alt],k)"
        assert (f"{condition} @ {alt}", "od.DIST > 3", f"{condition} * cost") in first[0][alt]
        assert {f"s[alt]*(r[alt] > 2) @ {alt}", f"s[alt]*(r[walk] > 2) @ {alt}"} <= {t[0] for t in first[0][alt]}
    for i in range(1, len(names)):
        assert read(names[i:] + names[:i]) == first


@pytest.mark.parametrize(
    ("item", "shown"),
    [
        ("(p.a > p.b) * chooser.x", "(a > b) * chooser.x"),
        ("(p.a + p.b) * chooser.x", "(a+b) * chooser.x"),
        ("p.a / p.b * chooser.x", "a/b * chooser.x"),
        ("(p.a > p.b) * far", "(a > b) * far"),
        ("p.a * far", "a * far"),
        ("p.a * (chooser.x > 1)", "a * (chooser.x > 1)"),
        ("p.a * (chooser.x > 1 and not chooser.y)", "a * (chooser.x > 1 and (not chooser.y))"),
        ("p.a * (chooser.x + 1) * chooser.y", "a * (chooser.x + 1) * chooser.y"),
        ("p.a * chooser.x / chooser.y", "a * chooser.x / chooser.y"),
        ("p.a * -chooser.x", "a * -chooser.x"),
        ("p.a * (chooser.x % 24) * chooser.y", "a * (chooser.x % 24 * chooser.y)"),
    ],
)
def test_the_text_of_a_term_reads_as_the_term(item, shown):
    m = parse_spec({**_spec([item]), "attributes": {"far": "chooser.x > 3"}})
    assert [t.source for a in m.alternatives for t in a.terms] == [shown, shown]
