"""Model kinds: an extension's code runs a model step whose spec the project owns."""
import shutil
import sys
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph.core import extensions
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"

KIND = '''
from choicegraph.core.choice import run_named

CALLS = []

def plain(step, model, compiled):
    choosers = step.table(model.choosers)
    data = step.snapshot.context(model.choosers, choosers=choosers, table=step.table)
    CALLS.append(dict(step.step.options["with"]))
    return run_named(compiled, data, choosers, year=step.year, streams=step.project.streams, kind=step.mode)

KINDS = {"plain": plain}
'''


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "fakeext_kinds.py").write_text(KIND)
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    monkeypatch.setattr(extensions, "modules", lambda: {"fakeext": "fakeext_kinds"})
    proj = tmp_path / "proj"
    shutil.copytree(URBAN / "packages" / "travel", proj / "packages" / "travel")
    shutil.copy(URBAN / "data.py", proj / "data.py")
    text = (URBAN / "project.yaml").read_text().replace("packages: [demography, landuse, travel]",
                                                          "packages: [travel]")
    (proj / "project.yaml").write_text(text.replace("each_year: [demography, landuse, travel]", "each_year: [travel]"))
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text().replace("  - model: models/tour_mode.yaml\n",
                                           "  - model: models/tour_mode.yaml\n    kind: fakeext.plain\n"
                                           "    with: {sample: 30}\n"))
    yield proj, pkg
    sys.modules.pop("fakeext_kinds", None)


def test_kind_runs_the_projects_spec(project):
    proj, _ = project
    cg = choicegraph.open(proj, households=300)
    cg.run("travel", 2025)
    import fakeext_kinds
    assert fakeext_kinds.CALLS == [{"sample": 30}]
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
        choicegraph.open(proj, households=50)
