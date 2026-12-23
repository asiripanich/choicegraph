"""A model step keeps its chooser rows and the tables they reach through links in their stored (narrow)
types and widens a chunk of rows, or a value read through a link, only when it is computed with: a
narrow integer near its type's limit and an Enum label give what their wide forms give, for any chunk size."""

import polars as pl

import choicegraph
from choicegraph.core import choice

ENTITIES = """
entities:
  households: {key: hh_id, attrs: [income, kind]}
  persons:    {key: person_id, attrs: [age], links: {household: {to: households}}}
"""

# income is stored as Int8 (twice the largest, 60, is 120): 60 * 3 = 180 would wrap around in 8 bits.
# kind is an Enum. Both are read by a utility term through the link, and by a prepare formula.
GO = """
model: go
unit: persons
alternatives: [stay, go]
prepare:
  derived:
    hh_income: household.income
    hh_big: household.kind == 'big'
    age3: age * 3
attributes:
  go: {is_go: 1}
utilities:
  - is_go * 100 * (household.income * 3 - 150)
  - is_go * 100 * (chooser.hh_income * 3 - 150)
  - is_go * 100 * (chooser.age3 - 120)
  - is_go * 100 * (household.kind == 'big')
  - is_go * 100 * chooser.hh_big
coefficients: coef.csv
"""

DATA = """
import polars as pl

def build(world, **_):
    n = 120
    world.add("households", pl.DataFrame({
        "hh_id": list(range(1, 41)),
        "income": [60 if i % 2 else 20 for i in range(40)],
        "kind": ["big" if i % 4 == 1 else "small" for i in range(40)],
    }))
    world.add("persons", pl.DataFrame({"person_id": list(range(1, n + 1)), "age": [40 if i % 2 else 41 for i in range(n)]}))
    world.link("persons.household", list(range(1, n + 1)), [1 + i % 40 for i in range(n)])
"""


def make(tmp_path, chunk=None):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("data: data.py:build\nrun: [travel]\n")
    (tmp_path / "local.yaml").write_text("" if chunk is None else f"chunk_mb: {chunk}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text("package: travel\nsteps:\n  - model: models/go.yaml\n    as: going\n")
    (pkg / "models" / "go.yaml").write_text(GO)
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\n")
    return tmp_path


def _persons(root):
    cg = choicegraph.open(root)
    assert cg.world._rows["households"]["income"].dtype == pl.Int8
    assert isinstance(cg.world._rows["households"]["kind"].dtype, pl.Enum)
    cg.run_package("travel")
    return cg.view("persons").sort("person_id")


def test_a_narrow_value_through_a_link_and_a_label_compute_as_their_wide_forms_do(tmp_path, monkeypatch):
    seen: list[int] = []
    concat = choice._concat_results
    monkeypatch.setattr(choice, "_concat_results", lambda parts: (seen.append(len(parts)), concat(parts))[1])
    whole = _persons(make(tmp_path / "whole"))
    small = _persons(make(tmp_path / "small", chunk=0.003))
    assert seen and max(seen) > 5  # the second run was in many chunks
    assert small.equals(whole)
    income = [60 if i % 2 else 20 for i in range(40)]
    big = [i % 4 == 1 for i in range(40)]
    # the utility of "go" is far above or below 0 in 64 bits: 60 * 3 - 150 = 30 (Int8 would give -76 - 150)
    # plus the same through prepare, age * 3 - 120 (40 and 41 give 0 and 3), plus 1 for a "big" household.
    for person_id, going in zip(whole["person_id"], whole["going"], strict=True):
        hh = (person_id - 1) % 40
        age3 = 3 * (40 if (person_id - 1) % 2 else 41) - 120
        total = 2 * (income[hh] * 3 - 150) + age3 + 2 * big[hh]
        assert going == ("go" if total > 0 else "stay"), person_id
