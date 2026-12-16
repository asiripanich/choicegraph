"""A chooser with no available alternative: the error names each clause of the availability."""

from pathlib import Path

import polars as pl
import pytest

from choicegraph import DataError, compile_model, parse_spec
from choicegraph.data import DataContext
from choicegraph.no_alternative import NoAlternative, clauses
from toy_data import build_context


def named():
    return parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a", "b"],
            "utilities": ["p.k * 1"],
            "availability": {"a": "hh.cars > 99 and hh.cars >= 0", "b": "hh.cars >= 0 and hh.cars < 0"},
        }
    )


def test_each_clause_alone_and_the_others_together():
    ctx = build_context(n_tours=40)
    with pytest.raises(NoAlternative, match=r"m: 40 choosers have no available alternative, e\.g\. ids \[") as e:
        compile_model(named(), {"k": 1.0}).bind(ctx)
    rows = e.value.rows
    assert isinstance(e.value, DataError)
    got = {
        (r["alternative"], r["clause"]): (r["leaves"], r["others_leave"])
        for r in rows.unique(["alternative", "clause"]).iter_rows(named=True)
    }
    # a clause on one alternative leaves the other one, and the rest of that alternative's clauses decide the same
    assert got[("a", "hh.cars > 99")] == (1, 1)  # without it, a would be available
    assert got[("a", "hh.cars >= 0")] == (2, 0)
    assert got[("b", "hh.cars < 0")] == (1, 1)
    assert rows["id"].n_unique() == 40
    assert "hh.cars > 99 (a) leaves 1 of 2" in str(e.value)


def test_a_clause_whose_removal_would_leave_alternatives():
    ctx = build_context(n_tours=40)
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a", "b"],
            "utilities": ["p.k * 1"],
            "availability": {"a": "hh.cars > 99", "b": "hh.cars >= 0"},
        }
    )
    compile_model(spec, {"k": 1.0}).bind(ctx)  # b is available to everyone
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a"],
            "utilities": ["p.k * 1"],
            "availability": {"a": "hh.cars >= 0 and hh.cars > 99"},
        }
    )
    with pytest.raises(NoAlternative) as e:
        compile_model(spec, {"k": 1.0}).bind(ctx)
    rows = e.value.rows.filter(pl.col("id") == e.value.ids[0])
    assert dict(zip(rows["clause"], rows["others_leave"], strict=True)) == {"hh.cars >= 0": 0, "hh.cars > 99": 1}


def test_template_alternatives_count_over_the_alternatives_table():
    alts = pl.DataFrame({"alt": [1, 2, 3, 4], "size": [1, 2, 3, 4]})
    people = pl.DataFrame({"pid": [1, 2], "age": [5, 50]})
    ctx = DataContext({"people": people, "alts": alts}, {"people": "pid", "alts": "alt"})
    spec = parse_spec(
        {
            "model": "m",
            "unit": "people",
            "alternatives_from": "alts",
            "alternatives": ["alt"],
            "utilities": ["alt.size"],
            "availability": {"alt": "alt.size > chooser.age and chooser.age > 0"},
        }
    )
    empty = pl.DataFrame({"name": [], "value": []}, schema={"name": pl.String, "value": pl.Float64})
    with pytest.raises(NoAlternative) as e:
        compile_model(spec, empty).bind(ctx)
    assert e.value.ids.tolist() == [1, 2]
    one = e.value.rows.filter(pl.col("id") == 2)
    assert dict(zip(one["clause"], one["leaves"], strict=True)) == {"alt.size > chooser.age": 0, "chooser.age > 0": 4}
    assert dict(zip(one["clause"], one["others_leave"], strict=True)) == {
        "alt.size > chooser.age": 4,
        "chooser.age > 0": 0,
    }
    assert "alt.size > chooser.age leaves 0 of 4; the other clauses together leave 4" in str(e.value)


def test_clauses_flatten_nested_and():
    import ast

    tree = ast.parse("a and (b and c) and not (d or e)", mode="eval").body
    assert [ast.unparse(c) for c in clauses(tree)] == ["a", "b", "c", "not (d or e)"]


def test_a_run_that_stops_names_the_households_and_writes_every_row(tmp_path):
    import choicegraph
    from no_alt_project import make

    proj = make(tmp_path / "p")
    cg = choicegraph.open(proj)
    with pytest.raises(NoAlternative) as e:
        cg.simulate()
    text = str(e.value)
    assert "choose: 2 choosers have no available alternative, e.g. ids [3, 7] (households 3, 7)" in text
    assert "chooser.bad == 0 (a) leaves 1 of 2; the other clauses together leave 1" in text
    path = Path(text.split("every row and clause: ")[1].strip())
    assert path.name == "choose.parquet" and path.parent.name == "no_alternative"
    rows = pl.read_parquet(path)
    assert sorted(rows["tours"].unique().to_list()) == [3, 7] and sorted(rows["household"].unique().to_list()) == [3, 7]
    assert {"clause", "alternative", "leaves", "others_leave", "of"} <= set(rows.columns)
