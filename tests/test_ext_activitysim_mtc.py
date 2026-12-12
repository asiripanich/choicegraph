"""The activitysim extension's starter MTC project: it lints clean without its data."""
from pathlib import Path

import choicegraph
from choicegraph.core.graph import describe

MTC = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"


def test_starter_project_lints_clean():
    d = describe(MTC)
    assert not d.problems, d.problems


def test_starter_project_runs_activitysim_models_in_order():
    from choicegraph.core.project import ProjectDecl
    decl = ProjectDecl.load(MTC)
    assert decl.packages == ["mtc", "activitysim"]
    steps = decl.declarations(decl.packages).packages["activitysim"].steps
    assert [s.label for s in steps] == ["accessibility", "auto_ownership"]
