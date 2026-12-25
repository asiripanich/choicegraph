"""The activitysim extension's starter MWCOG project."""

from pathlib import Path

import choicegraph
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.steps.steps import ModelStep

MWCOG = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mwcog"
MODELS = [
    "work_from_home",
    "transit_pass_subsidy",
    "transit_pass_ownership",
    "auto_ownership",
    "free_parking",
    "telecommute_frequency",
    "telecommute_status",
]


def _steps():
    decl = ProjectDecl.load(MWCOG)
    return decl.declarations(decl.packages).packages["activitysim"].steps


def test_starter_project_runs_activitysim_models_in_order():
    assert [s.label for s in _steps()] == ["accessibility_peak", "accessibility_offpeak", *MODELS, "write_tables"]


def test_each_model_step_uses_the_extensions_definition():
    for step in _steps():
        if step.label == "write_tables":
            continue
        assert isinstance(step, ModelStep)
        assert step.options["use"] == f"activitysim.{step.label.removesuffix('_peak').removesuffix('_offpeak')}"
        assert Path(step.target).parts[-2:] == ("models", f"{step.label}.yaml")
