"""type: activitysim.joint in a project: a household's members choose together, through the cdap kind."""

import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError
from joint_project import CDAP, KIND, make


def test_members_choose_and_the_pattern_lands_on_persons(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    log = cg.log.frame.filter(pl.col("model") == "cdap")
    assert sorted(log["key"]) == list(range(1, 10))
    assert "this kind of model keeps no reasons" in cg.log.where(model="cdap").explain().text
    assert log["prob"].is_between(0, 1).all() and (log["prob"] > 0).all()
    persons = cg.view("persons")
    assert set(persons["cdap_activity"]) <= {"M", "N", "H"} and persons["cdap_activity"].null_count() == 0
    # members of a household share the household's logsum
    ls = log.join(persons.select(pl.col("person_id").alias("key"), "household"), on="key")
    assert (ls.group_by("household").agg(pl.col("logsum").n_unique())["logsum"] == 1).all()


def test_runs_are_reproducible(tmp_path):
    a = choicegraph.open(make(tmp_path / "a"))
    a.simulate()
    b = choicegraph.open(make(tmp_path / "b"))
    b.simulate()
    pick = lambda cg: cg.view("persons").sort("person_id")["cdap_activity"].to_list()
    assert pick(a) == pick(b)


def test_lints_clean_and_shows_the_group(tmp_path):
    g = describe(make(tmp_path))
    assert not g.problems, g.problems
    assert any("together by household" in d for n in g.nodes.values() for d in n.detail)


def test_lint_catches_wrong_group_and_member(tmp_path):
    g = describe(
        make(tmp_path, CDAP.replace("group: household", "group: family").replace("member: person_id", "member: pid"))
    )
    assert any("group 'family'" in p for p in g.problems) and any("member 'pid'" in p for p in g.problems)


def test_micro_only(tmp_path):
    cg = choicegraph.open(make(tmp_path, step_extra=KIND))
    with pytest.raises(SpecError, match="micro mode"):
        cg.run_package("travel", mode="fractional")


def test_member_model_must_be_a_file(tmp_path):
    with pytest.raises(SpecError, match="spec file beside"):
        choicegraph.open(make(tmp_path, CDAP.replace("cdap_indiv.yaml", "cdap_indiv"))).simulate()


@pytest.mark.parametrize("file", ["cdap", "cdap_indiv", "cdap_extra"])
def test_a_coefficients_file_that_is_not_there_is_named_with_the_spec_that_names_it(tmp_path, file):
    root = make(tmp_path)
    spec = root / "packages" / "travel" / "models" / f"{file}.yaml"
    text = spec.read_text().replace("coefficients: cdap.csv", "coefficients: gone.csv")
    spec.write_text(text)
    line = 1 + text[: text.index("coefficients:")].count("\n")
    with pytest.raises(SpecError, match=rf"{file}\.yaml:{line}: {file}\.coefficients: .*gone\.csv not found"):
        choicegraph.open(root).simulate()


def test_a_step_without_the_kind_is_refused_and_lint_says_so(tmp_path):
    root = make(tmp_path, step_extra="    as: cdap_activity\n")
    assert any("run by a model kind" in p for p in describe(root).problems)
    with pytest.raises(SpecError, match="run by a model kind"):
        choicegraph.open(root).simulate()


def test_a_type_from_an_extension_that_is_not_installed_is_named_in_the_error(tmp_path):
    with pytest.raises(SpecError, match="no installed extension 'nope'"):
        choicegraph.open(make(tmp_path, CDAP.replace("activitysim.joint", "nope.joint"))).simulate()
