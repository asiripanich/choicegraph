"""utilities: and utility: are lists with one term per item."""

import pytest

from choicegraph import SpecError
from choicegraph.spec import parse_spec, split_terms
from choicegraph.core.choices.entity_choice import parse_entity_choice
from choicegraph.schema import problems
from choicegraph.spec_files import load_spec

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
            "car": {"minutes": "od.TIME"},
        },
        "utilities": [
            "p.asc[purpose, alt]",
            "p.b * p.c[alt] * minutes",
            "p.d[alt] * boxcox(minutes, p.lam[alt])",
            "p.e * (far and wait > 2)",
            "p.f[alt] * far",
            "p.g['@ walk @ bus'] * far",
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
    assert first[0]["rail"][0] == ("asc[chooser.purpose,alt] @ rail", "1.0", "asc[chooser.purpose,alt] @ rail")
    assert first[0]["walk"][-2] == ("f[alt] @ walk", "od.DIST > 3", "f[alt] * far @ walk")
    for i in range(1, len(names)):
        assert read(names[i:] + names[:i]) == first
