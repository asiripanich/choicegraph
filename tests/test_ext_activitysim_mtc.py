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
    assert [s.label for s in steps] == ["accessibility_peak", "accessibility_offpeak", "school_location",
                                        "workplace_location", "auto_ownership"]


def test_use_step_takes_the_extensions_definition():
    from choicegraph.core.project import ProjectDecl
    decl = ProjectDecl.load(MTC)
    steps = decl.declarations(decl.packages).packages["activitysim"].steps
    step = steps[4]
    assert step.kind == "model" and step.target.endswith("auto_ownership.yaml")
    assert step.options["use"] == "activitysim.auto_ownership"
    assert step.options["as"] == "auto_ownership" and step.options["choosers"] == "households"
    work = steps[3]
    assert work.options["link"] == "work_zone" and work.target.endswith("workplace_location.yaml")
