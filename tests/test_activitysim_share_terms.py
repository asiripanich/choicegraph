"""The converter's shared terms: rows that alternatives repeat become `utilities: all:` terms."""

import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "activitysim" / "scripts"))

from asim_importer import share_terms  # noqa: E402

COEFS = pl.DataFrame(
    {
        "name": ["walk_asc", "bus_asc", "walk_age", "walk_age", "bus_age", "bus_age", "b_cost"],
        "index": ["", "", "work", "shop", "work", "shop", ""],
        "value": [0.5, -0.2, 0.1, 0.2, 0.3, 0.3, -0.4],
    }
)
UTILITIES = {
    "car": [0],
    "walk": ["p.walk_asc", "p.walk_age[chooser.purpose] * chooser.age"],
    "bus": ["p.bus_asc", "p.bus_age[chooser.purpose] * chooser.age", "-p.b_cost * od.fare"],
}


def rows(df):
    return {(r["name"], r["index"]): r["value"] for r in df.iter_rows(named=True)}


def test_alternative_coefficients_become_one_alt_indexed_parameter():
    s = share_terms(UTILITIES, COEFS)
    assert s.all == ["p.asc[alt]", "p.age[chooser.purpose, alt] * chooser.age"]
    assert s.base == "car"
    # the negative term stays where it was; walk has nothing else
    assert s.utilities == {"car": [0], "walk": [0], "bus": ["-p.b_cost * od.fare"]}
    assert rows(s.coefficients) == {
        ("b_cost", ""): -0.4,
        ("asc", "walk"): 0.5,
        ("asc", "bus"): -0.2,
        ("age", "work/walk"): 0.1,
        ("age", "shop/walk"): 0.2,
        ("age", "*/bus"): 0.3,  # the same for every purpose
    }


def test_a_coefficient_used_elsewhere_stays_put():
    # walk_asc is also a nest scale here, so the constants are left in each alternative
    s = share_terms(
        UTILITIES, COEFS, "\n".join(str(t) for u in UTILITIES.values() for t in u) + "\nnests: {x: p.walk_asc}"
    )
    assert s.all == ["p.age[chooser.purpose, alt] * chooser.age"]
    assert s.utilities["walk"] == ["p.walk_asc"] and s.utilities["bus"][0] == "p.bus_asc"


def test_a_term_every_alternative_writes_alike_moves_as_it_is():
    s = share_terms(
        {"a": ["p.b * x", "p.ka"], "b": ["p.b * x"]},
        pl.DataFrame({"name": ["b", "ka"], "index": ["", ""], "value": [1.0, 2.0]}),
    )
    assert s.all == ["p.b * x"] and s.utilities == {"a": ["p.ka"], "b": [0]} and s.base is None
