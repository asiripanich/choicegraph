"""`choicegraph check --data`: load a project as a run does, with every household, and say all that is wrong with its data,
before any model. It runs no model and saves no run.

What a run checks as it starts (core.world.input_checks), and what no run looks at: the values of the skims that steps read
(core.world.skim_checks), and which of the columns that models read entities.yaml says nothing about.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..errors import DataError, SpecError
from ..skimstore import ALL
from .project import Project
from .settings.project_settings import ProjectDecl
from .tables import table_formulas as cexpr
from .world import skim_checks
from .world.input_checks import Found
from .world.inputs import SAMPLE_OPTION, needs_by_table

if TYPE_CHECKING:
    from .check.graph import SystemGraph

ZONES = "zones"  # the table of the zones that skims lie between
NAMED = 5  # columns named in a note
# the start of the line that `check --data --report-line` ends with: what it found as JSON, for the app (ui/data_check.py)
REPORT = "choicegraph-data-report: "


def check_data(
    decl: ProjectDecl, packages: list[str] | None, options: dict[str, Any], graph: "SystemGraph"
) -> tuple[Found, Project | None]:
    """What is wrong with the project's data, and the project as loaded, None when loading stopped. graph: `describe` of the
    project, which the plain check made. The project's `sample:` is not taken, so that every household is looked at; one
    that `options` give is."""
    found = Found()
    if SAMPLE_OPTION not in options and decl.options.get(SAMPLE_OPTION) is not None:
        options = {**options, SAMPLE_OPTION: "all"}
    try:
        project = Project(decl, packages, options, graph=graph, found=found)
        _check_skims(project, graph, found)
    except (DataError, SpecError) as exc:  # loading cannot go on past this one
        found.errors.append(str(exc))
        return found, None
    found.notes += _undeclared(project, graph)
    return found, project


def _check_skims(project: Project, graph: "SystemGraph", found: Found) -> None:
    """The zones that the skims lack, and the values of the skims that steps and derived columns read."""
    read = {name for step in graph.touched if step.in_plan for where, name in step.reads if where == "skims"}
    for entity in project.declarations.entities.values():
        for source in entity.derived.values():
            read |= {name for name, _ in cexpr.skims_used(cexpr.parse(source))}
    if not read:
        return
    skims = project.world.current_skims()
    if skims is None:
        return
    zones = project.declarations.entities.get(ZONES)
    if zones is not None:
        rows = project.world.snapshot().raw(ZONES)
        if wrong := skim_checks.zones_without(rows[zones.key], skims):
            found.errors.append(wrong)
    found.warnings += skim_checks.value_problems(skims, skims.names() if ALL in read else read & skims.names())


def _undeclared(project: Project, graph: "SystemGraph") -> list[str]:
    """One line for each table of inputs: with columns that models read and that have no type: or codes: in entities.yaml,
    so that nothing checks their values. The tables of alternatives that a model's spec names are not the user's data."""
    out = []
    inputs = project.decl.inputs
    for table, needs in needs_by_table(graph.needs).items():
        entity = project.declarations.entities.get(table)
        if entity is None or (inputs and table not in inputs):
            continue
        bare = [n.column for n in needs if not n.link and n.column in entity.attrs and not entity.attrs[n.column].type]
        if bare:
            named = ", ".join(bare[:NAMED]) + (f" and {len(bare) - NAMED} more" if len(bare) > NAMED else "")
            one = len(bare) == 1
            out.append(
                f"{table}: {len(bare)} column{'' if one else 's'} that models read {'has' if one else 'have'} no type: or "
                f"codes: in entities.yaml, so {'its values are' if one else 'their values are'} not checked: {named}"
            )
    return out
