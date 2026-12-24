"""Model kinds: an extension's code runs a model step whose spec the project owns."""

import re
import sys

import polars as pl
import pytest

import choicegraph
from citydata import copy_city
from choicegraph.core.packages import extensions
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError


KIND = """
from choicegraph.extend import Kind, SpecError, never

CALLS = []

def options(model, given, decl):
    if given.get("sample", 1) <= 0:
        raise SpecError("with: sample: is above 0")
    if "tours" not in decl.entities:
        raise SpecError("with: the project has no tours")
    return {"sample": 10, "share": 0.5, **given}


def plain(step, model, compiled):
    CALLS.append(step.options)
    return step.run(model, compiled)


def seen(model, options):
    CALLS.append(options)
    return []


def meets(model, options):
    CALLS.append(options)


def flag(step, model, compiled):
    tours = step.table(model.choosers)
    step.attach(model.choosers, tours.select("tour_id", (tours["tour_id"] % 2 == 0).alias("even")))
    return None


def flag_writes(model, options):
    return [f"{model.choosers}.even"]


def broken_writes(model, options):
    return [f"{model.choosers}.{options['column']}"]  # a KeyError unless the step gives column:


def strange_writes(model, options):
    return ["cars.colour", "skims.time"]


def odd_shape(model, options):
    return {model.choosers: ["even"]}


KINDS = {
    "plain": Kind(run=plain, options=options, meets=never),
    "flag": Kind(run=flag, writes=flag_writes, chooses=False, meets=never),
    "broken": Kind(run=plain, options=options, writes=broken_writes, meets=never),
    "strange": Kind(run=plain, options=options, writes=strange_writes, meets=never),
    "odd": Kind(run=plain, options=options, reads=odd_shape, meets=never),
    "seen": Kind(run=plain, options=options, reads=seen, writes=seen, meets=meets),
    "forgets": Kind(run=plain, options=lambda model, given, decl: None, meets=never),
    "bare": plain,
}
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "fakeext_kinds.py").write_text(KIND)
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    monkeypatch.setattr(extensions, "modules", lambda: {"fakeext": "fakeext_kinds"})
    proj = tmp_path / "proj"
    copy_city(proj)
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(
        pkg.read_text().replace(
            "  - model: models/tour_mode.yaml\n",
            "  - model: models/tour_mode.yaml\n    kind: fakeext.plain\n    with: {sample: 30}\n",
        )
    )
    yield proj, pkg
    sys.modules.pop("fakeext_kinds", None)


def test_kind_runs_the_projects_spec(project):
    proj, _ = project
    cg = choicegraph.open(proj, options={"households": 300})
    cg.run_package("travel")
    import fakeext_kinds

    assert fakeext_kinds.CALLS == [{"sample": 30, "share": 0.5}]
    assert cg.log.frame.filter(pl.col("model") == "tour_mode").height > 0


def test_graph_shows_the_kind_and_lints_unknown_ones(project):
    proj, pkg = project
    g = describe(proj)
    assert not g.problems, g.problems
    assert any("kind: fakeext.plain" in d for n in g.nodes.values() for d in n.detail)
    pkg.write_text(pkg.read_text().replace("fakeext.plain", "fakeext.nope"))
    assert any("has no kind 'nope'" in p for p in describe(proj).problems)


def test_kind_names_and_options_are_checked(project):
    proj, pkg = project
    with pytest.raises(SpecError, match="<extension>.<kind>"):
        extensions.find_kind("plain")
    with pytest.raises(SpecError, match="no installed extension"):
        extensions.find_kind("other.plain")
    pkg.write_text(pkg.read_text().replace("    kind: fakeext.plain\n", ""))
    with pytest.raises(SpecError, match="name the kind"):
        choicegraph.open(proj, options={"households": 50})


def test_kind_can_write_columns_instead_of_choosing(project):
    proj, pkg = project
    models = pkg.parent / "models"
    (models / "flag.yaml").write_text(
        (models / "tour_mode.yaml").read_text().replace("model: tour_mode", "model: flag")
    )
    pkg.write_text(pkg.read_text() + "  - model: models/flag.yaml\n    kind: fakeext.flag\n")
    g = describe(proj)
    assert not g.problems, g.problems
    node = next(n for n in g.nodes.values() if n.label == "flag")
    assert "works out tours columns; nothing is chosen" in node.detail
    assert any(e.kind == "writes" and e.src == node.id and e.label == "even" for e in g.edges)
    cg = choicegraph.open(proj, options={"households": 300})
    assert all(r.model != "flag" for r in cg.run_package("travel"))
    assert cg.log.frame.filter(pl.col("model") == "flag").height == 0
    tours = cg.view("tours")
    assert tours["even"].to_list() == (tours["tour_id"] % 2 == 0).to_list()


def test_a_kind_that_fails_is_a_lint_problem_not_silence(project):
    proj, pkg = project
    pkg.write_text(pkg.read_text().replace("fakeext.plain", "fakeext.broken"))
    problems = describe(proj).problems
    assert any("kind fakeext.broken" in p and "writes() of kind 'plain' failed: KeyError" in p for p in problems), (
        problems
    )
    pkg.write_text(pkg.read_text().replace("fakeext.broken", "fakeext.odd"))
    problems = describe(proj).problems
    assert any("kind fakeext.odd" in p and "returns" in p and "a list of names" in p for p in problems), problems


def test_every_function_of_a_kind_gets_the_settings_its_options_returns(project):
    proj, pkg = project
    pkg.write_text(pkg.read_text().replace("fakeext.plain", "fakeext.seen"))
    cg = choicegraph.open(proj, options={"households": 50})
    step = next(st for st in cg.declarations.packages["travel"].steps if st.options.get("kind") == "fakeext.seen")
    import fakeext_kinds

    fakeext_kinds.CALLS.clear()
    step.of_kind(cg.declarations)
    step.meets(cg.declarations, frozenset())
    assert fakeext_kinds.CALLS == [{"sample": 30, "share": 0.5}] * 3  # reads, writes and meets


@pytest.mark.parametrize(
    "kind, given, says",
    [
        ("plain", "{sample: 0}", "with: sample: is above 0"),
        ("plain", "{sample: many}", "options() of kind 'plain' failed: TypeError"),
        ("flag", "{sample: 30}", "takes no with:; unknown: sample"),
        ("forgets", "{sample: 30}", "options() of kind 'plain' returned None; it returns the settings, a dict"),
    ],
)
def test_a_bad_setting_is_a_lint_problem_and_stops_the_run(project, kind, given, says):
    proj, pkg = project
    pkg.write_text(pkg.read_text().replace("fakeext.plain", f"fakeext.{kind}").replace("{sample: 30}", given))
    says = f"tour_mode (kind fakeext.{kind}): {says}"
    problems = [p for p in describe(proj).problems if says in p]
    assert len(problems) == 1 and problems[0].count(f"kind fakeext.{kind}") == 1, describe(proj).problems
    with pytest.raises(SpecError, match=re.escape(says)):
        choicegraph.open(proj, options={"households": 50}).run_package("travel")


def test_the_names_a_kind_gives_are_checked_as_a_steps_are(project):
    proj, pkg = project
    pkg.write_text(pkg.read_text().replace("fakeext.plain", "fakeext.strange"))
    problems = [p for p in describe(proj).problems if "kind fakeext.strange" in p]
    assert any("writes 'cars.colour', which is not a table" in p for p in problems), problems
    assert any("writes skims.time, but only a python step writes skims" in p for p in problems), problems
    assert all(p.step and p.file for p in problems)


def test_a_kind_that_fails_is_an_error_when_keys_are_numbered(project):
    proj, pkg = project
    pkg.write_text(pkg.read_text().replace("fakeext.plain", "fakeext.broken"))
    cg = choicegraph.open(proj, options={"households": 50})
    step = next(st for st in cg.declarations.packages["travel"].steps if st.options.get("kind") == "fakeext.broken")
    with pytest.raises(SpecError, match="writes.. of kind 'plain' failed: KeyError"):
        step.adds(cg.declarations)


def test_a_kind_must_be_a_kind(project):
    with pytest.raises(SpecError, match="not a Kind"):
        extensions.find_kind("fakeext.bare")


def test_a_kind_says_whether_households_meet_and_its_answer_is_checked():
    with pytest.raises(SpecError, match="kind 'run': say whether households meet.*meets=never"):
        extensions.Kind(run=run)
    assert extensions.Kind(run=run, meets=extensions.never).why_meet(None, {}) == ""
    assert (
        extensions.Kind(run=run, meets=lambda model, options: options["why"]).why_meet(None, {"why": "a price"})
        == "a price"
    )
    with pytest.raises(SpecError, match="meets.. of kind 'run' failed: KeyError"):
        extensions.Kind(run=run, meets=lambda model, options: options["why"]).why_meet(None, {})
    with pytest.raises(SpecError, match="meets.. of kind 'run' returned True"):
        extensions.Kind(run=run, meets=lambda model, options: True).why_meet(None, {})


def run(step, model, compiled):
    return None
