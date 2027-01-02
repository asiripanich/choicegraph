"""m.with_coefficients(changes): other coefficients, computed again without reading the tables again."""

import re
import shutil

import polars as pl
import pytest

import choicegraph
from choicegraph.core.choices import coefficient_changes
from choicegraph.engine import _normalise_coefs, compile_model, load_coefficients
from choicegraph.errors import SpecError
from choicegraph.expression_values import Evaluator
from choicegraph.spec import parse_spec
from choicegraph.spec_files import load_spec
from citydata import CITY, copy_city

CHANGES = {
    "asc[low/shared_ride]": 0.5,
    "b_cost": -0.3,
    "wtp_auto_time": 0.9,
    "mu[auto]": 0.6,
    "b_one_car[drive_alone]": 0.1,
}


def project(tmp_path):
    return copy_city(tmp_path / "proj")


def stopped(folder):
    cg = choicegraph.open(folder, options={"households": 120})
    cg.run_until("tour_mode")
    return cg.model("tour_mode")


def sort(df):
    return df.sort("key", "alternative")


@pytest.mark.parametrize("changes", [CHANGES, {"asc[*/drive_alone]": 1.5}], ids=["values", "a blank cell"])
def test_new_coefficients_give_what_a_fresh_project_on_the_edited_csv_gives(tmp_path, changes):
    """asc[*/drive_alone] has no cell, so the term is not in the model; giving it one adds the term."""
    folder = project(tmp_path)
    before = stopped(folder)
    old = sort(before.probabilities())
    changed = before.with_coefficients(changes)
    changed.save_coefficients(tmp_path / "a" / "new folder" / "tour_mode.csv")
    shutil.copy(tmp_path / "a" / "new folder" / "tour_mode.csv", folder / "packages" / "travel" / "models")
    fresh = stopped(folder)
    assert sort(changed.probabilities()).equals(sort(fresh.probabilities()))  # bit for bit
    assert sort(changed.utilities()).equals(sort(fresh.utilities()))
    assert changed.logsums().equals(fresh.logsums())
    assert not old.equals(sort(fresh.probabilities()))


def test_a_change_with_a_key_of_no_row_is_noted(tmp_path):
    m = stopped(project(tmp_path))
    with pytest.warns(UserWarning, match=r"asc\[lwo\] is added as a new row: .* 'lwo'; did you mean 'low'\?"):
        changed = m.with_coefficients({"asc[lwo/bus]": 0.5})
    assert len(changed.warnings) == 1 and m.with_coefficients({"asc[low/bus]": 0.5}).warnings == []


def test_a_change_works_the_data_again_only_for_terms_that_read_the_changed_value(tmp_path, monkeypatch):
    m = stopped(project(tmp_path))
    m.probabilities()
    seen = []
    real = Evaluator.eval
    monkeypatch.setattr(
        Evaluator, "eval", lambda self, node, template: (seen.append(id(node)), real(self, node, template))[1]
    )

    def terms_worked(changes):
        seen.clear()
        again = m.with_coefficients(changes)
        again.probabilities()
        every = {id(t.expr.tree) for a in again.compiled.spec.alternatives for t in a.terms}
        return len(every & set(seen)), len(every)

    worked, every = terms_worked({"b_cost": -0.3, "asc[low/train]": 0.2})
    assert worked == 0  # every term's data was kept
    worked, every = terms_worked({"wtp_auto_time": 0.9})  # a coefficient made of parameters: no data
    assert worked == 0
    worked, every = terms_worked({"lambda_walk": 0.4})  # a parameter inside a term's data (Box-Cox)
    assert 0 < worked < every


def test_the_original_call_is_unchanged_and_changes_chain(tmp_path):
    m = stopped(project(tmp_path))
    before = m.probabilities()
    a = m.with_coefficients({"b_cost": -0.3})
    b = a.with_coefficients({"b_cost": -0.35})  # back to the first value
    assert m.probabilities().equals(before) and not a.probabilities().equals(before)
    assert sort(b.probabilities()).equals(sort(before))
    assert a.coefficients().filter(pl.col("name") == "b_cost")["value"].to_list() == [-0.3]
    assert 0 < m.kept_mb < 5


def test_a_typo_names_the_closest_coefficient(tmp_path):
    m = stopped(project(tmp_path))
    with pytest.raises(SpecError, match="did you mean 'b_cost'"):
        m.with_coefficients({"b_cots": -0.3})
    with pytest.raises(SpecError, match="did you mean 'shared_ride'"):
        m.with_coefficients({"asc[low/shared_rid]": 0.3})
    with pytest.raises(SpecError, match="keys"):
        m.with_coefficients({"asc[shared_ride]": 0.3})
    with pytest.raises(SpecError, match="not name or"):
        m.with_coefficients({"b cost": 1})
    with pytest.raises(SpecError, match="a dict or a Polars table"):
        m.with_coefficients([("b_cost", 1)])
    with pytest.raises(SpecError, match="table with columns"):
        m.with_coefficients(pl.DataFrame({"name": ["b_cost"], "val": [1.0]}))


def test_a_row_of_several_keys_is_split_so_one_key_changes(tmp_path):
    compiled = compile_model(load_spec(CITY / "packages" / "travel" / "models" / "tour_mode.yaml"))
    table = compiled.coefficients.with_columns(
        pl.when((pl.col("name") == "asc") & (pl.col("index") == "low") & (pl.col("alt") == "bus"))
        .then(pl.lit("low|high"))
        .otherwise(pl.col("index"))
        .alias("index")
    )
    base = compiled.with_coefficients(table)
    assert base.parameter("asc", ("high", "bus")) == base.parameter("asc", ("low", "bus"))
    new = base.with_coefficients(coefficient_changes.override(base, {"asc[low/bus]": 0.9}))
    assert new.parameter("asc", ("low", "bus")) == 0.9
    assert new.parameter("asc", ("high", "bus")) == base.parameter("asc", ("high", "bus"))
    added = coefficient_changes.override(base, {"asc[high/train]": 7.0})  # a key the CSV doesn't have, above the * rows
    rows = added.filter(pl.col("name") == "asc")
    assert rows["index"].to_list().index("high") < rows["index"].to_list().index("*")
    assert base.with_coefficients(added).parameter("asc", ("high", "train")) == 7.0
    assert base.with_coefficients(added).parameter("asc", ("low", "train")) == base.parameter("asc", ("low", "train"))


def test_a_change_of_several_keys_is_one_row_over_the_rows_that_had_them():
    table = _normalise_coefs(
        pl.DataFrame({"name": ["a"] * 4, "index": ["low|mid", "high", "none", "*"], "value": [1.0, 2.0, 3.0, 4.0]})
    )

    def after(index: str) -> list[tuple]:
        changes = pl.DataFrame({"name": ["a"], "index": [index], "value": [9.0]})
        return (
            coefficient_changes.override_table("m", table, {"a": (False, {1})}, [], changes)
            .select("index", "value")
            .rows()
        )

    assert after("mid | low") == [("low|mid", 9.0), ("high", 2.0), ("none", 3.0), ("*", 4.0)]  # as the file has it
    assert after("mid|high") == [("mid|high", 9.0), ("low", 1.0), ("none", 3.0), ("*", 4.0)]
    assert after("high|none") == [("low|mid", 1.0), ("high|none", 9.0), ("*", 4.0)]
    both = pl.DataFrame({"name": ["a", "a"], "index": ["mid", "low|mid"], "value": [8.0, 9.0]})
    with pytest.raises(SpecError, match=r"changed twice: a\[mid\]"):
        coefficient_changes.override_table("m", table, {}, [], both)


def test_a_change_of_every_row_of_a_large_csv_is_quick():
    """As an accepted estimation gives: the time goes with the rows, not with their square (this test has a time limit)."""
    n = 10_000
    rows = {"name": ["a"] * n + ["b"], "index": [str(i) for i in range(n)] + ["*"], "value": [1.0] * (n + 1)}
    changes = pl.DataFrame(rows).head(n).with_columns(value=pl.lit(2.0))
    table = _normalise_coefs(pl.DataFrame(rows))
    new = coefficient_changes.override_table("m", table, {"a": (False, {1}), "b": (False, {1})}, [], changes)
    assert new.select("name", "index").equals(table.select("name", "index"))
    assert new["value"].to_list() == [2.0] * n + [1.0]


def test_a_lone_star_row_is_changed_as_the_file_has_it():
    """It matches an index of any number of keys, also where the coefficient is read with two of them."""
    table = _normalise_coefs(
        pl.DataFrame(
            {"name": ["a", "a", "b"], "index": ["*", "x/y", "*"], "value": [1.0, 2.0, None], "bus": [None, None, 3.0]}
        )
    )
    reads: coefficient_changes.Reads = {"a": (False, {2}), "b": (True, {3})}
    new = coefficient_changes.override_table("m", table, reads, ["bus"], {"a[*]": 5.0, "b[*/bus]": 6.0})
    assert new.rows() == [("a", "*", 5.0, ""), ("a", "x/y", 2.0, ""), ("b", "*", 6.0, "bus")]
    with pytest.raises(SpecError, match="a is read with 2 keys, not 1"):
        coefficient_changes.override_table("m", table, reads, ["bus"], {"a[x]": 5.0})


@pytest.mark.parametrize("held, changed", [("1", "1.0"), ("1.0", "1"), ("1.0|2", "1")])
def test_a_change_replaces_the_row_of_its_code_however_the_csv_writes_it(held, changed):
    raw = {"model": "m", "unit": "persons", "alternatives": ["car", "bus"], "utilities": ["p.t[chooser.k, alt]"]}
    csv = pl.DataFrame({"name": ["t", "t"], "index": [held, "*"], "value": [None, None], "car": [2.0, 0.5], "bus": 1.0})
    new, table = coefficient_changes.edit(compile_model(parse_spec(raw), csv), {f"t[{changed}/car]": -2.0})
    assert new.parameter("t", ("1", "car")) == -2.0 and new.parameter("t", ("1", "bus")) == 1.0
    assert new.parameter("t", ("2", "car")) == (2.0 if "|" in held else 0.5)
    assert table.height == 4 + held.count("|")  # no row beside the one it replaces
    with pytest.raises(SpecError, match="changed twice"):
        coefficient_changes.edit(new, {"t[1/car]": 1, "t[1.0/car]": 2})


def test_the_csv_layout_reads_back_to_the_same_table(tmp_path):
    compiled = compile_model(load_spec(CITY / "packages" / "travel" / "models" / "tour_mode.yaml"))
    path = coefficient_changes.write_csv(compiled.coefficients, compiled.spec.alternative_names, tmp_path / "c.csv")
    assert (
        load_coefficients(path).sort("name", "index", "alt").equals(compiled.coefficients.sort("name", "index", "alt"))
    )


def test_what_is_not_known_to_be_free_of_a_changed_value_is_worked_out_again(tmp_path):
    """A kept value the recomputing does not recognise is dropped, not trusted."""
    m = stopped(project(tmp_path))
    old = m._bound
    old._cache[("mystery", 1)] = "worked out from the old coefficients"
    old._cache[("local", "x", False)] = "a derived local may hold a parameter"
    new = m.with_coefficients({"b_cost": -0.3})._bound
    assert ("mystery", 1) not in new._cache and ("local", "x", False) not in new._cache
    assert any(k[0] == "term" for k in new._cache)  # what is data alone stays


def test_a_csv_that_is_not_of_coefficients_says_why(tmp_path):
    path = tmp_path / "tour_mode.csv"
    good = (CITY / "packages" / "travel" / "models" / "tour_mode.csv").read_text()
    for text, says in (
        ("", "is empty; its first line names the columns, such as name,index,value"),
        (good.replace("b_pass,", ",", 1), "a row has no name: "),
        (good.replace("name,", "nam,", 1), "needs a name column"),
        ("name,index,value,note\nb,,1.0,dépense\n", "save it as UTF-8 text"),
    ):
        path.write_bytes(text.encode("latin-1"))
        with pytest.raises(SpecError, match=re.escape(says)) as e:
            load_coefficients(path)
        assert str(path) in str(e.value)


def test_empty_lines_of_a_csv_say_nothing(tmp_path):
    path = tmp_path / "tour_mode.csv"
    path.write_text("name,index,value,note\nb,,1.0,\n,,,\n\nc,,2.0,\n")
    assert load_coefficients(path)["name"].to_list() == ["b", "c"]
