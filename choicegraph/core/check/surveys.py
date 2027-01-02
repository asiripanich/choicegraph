"""A survey project: one that `extends:` ours and has the survey's own tables under `inputs:`. An estimation reads what
its people chose (core.estimation.estimation_file) and a calibration works its targets out from it
(core.calibration.survey_targets)."""

from __future__ import annotations

from dataclasses import replace
from itertools import takewhile
from pathlib import Path
from typing import TYPE_CHECKING

from ...errors import SpecError
from ..packages.run_order import Ref
from ..packages.step_dependencies import table_id
from ..settings import local
from ..settings.project_settings import ProjectDecl
from ..world import homes_kept_aside
from ..world.inputs import SAMPLE_OPTION, InputDecl, file_columns, table_file
from .graph import SystemGraph
from .missing_files import missing_inputs

if TYPE_CHECKING:
    from ..settings.extends import Layer


def own_layers(decl: ProjectDecl, project: ProjectDecl) -> list[Layer]:
    ours = project.root.resolve()
    return list(takewhile(lambda layer: layer.folder.resolve() != ours, decl.chain))


def as_survey(decl: ProjectDecl, own: list[Layer]) -> ProjectDecl:
    """The survey project without what only our runs need of the project it extends: `sample:`, and the stages and loops
    of `run:`, of which it keeps the packages. Of those it runs the ones whose package.yaml is the survey's own.
    Without the homes that keep_aside: keeps for validate."""
    labels = {layer.label for layer in own}
    if own and decl.option_sources.get(SAMPLE_OPTION) not in {None, local.FILE, *labels}:
        decl = replace(decl, options={k: v for k, v in decl.options.items() if k != SAMPLE_OPTION})
    if own and decl.origins.get("run") not in labels:
        decl = replace(decl, run=[Ref(p) for p in decl.packages if package_file(own, p).is_file()])
    return replace(decl, survey_part=homes_kept_aside.REST) if decl.keep_aside is not None else decl


def package_file(own: list[Layer], package: str) -> Path:
    """The survey's own package.yaml of a package; where it would be, when there is none."""
    files = [layer.folder / "packages" / package / "package.yaml" for layer in own]
    return next((f for f in files if f.is_file()), files[0])


def inputs_used(decl: ProjectDecl, own: list[Layer], graph: SystemGraph) -> dict[str, InputDecl]:
    """inputs: without the entries that only our runs need (a road network): inherited, with no file of the survey, of
    tables that nothing in the estimation reads and no other table links to."""
    labels = {layer.label for layer in own}
    gone = set(missing_inputs(decl.inputs, decl.root, decl.options))
    spare = {t for t in gone if own and decl.origins.get(f"inputs.{t}") not in labels}
    spare -= {table for t in graph.touched for table, _ in t.reads | t.writes} | {n.entity for n in graph.needs}
    links = [(e.src, e.dst) for e in graph.edges if e.kind == "link"]
    while linked := {t for t in spare for a, b in links if b == table_id(t) and a not in map(table_id, spare)}:
        spare -= linked
    return {t: d for t, d in decl.inputs.items() if t not in spare}


def columns(decl: ProjectDecl, table: str) -> set[str] | None:
    """The columns an inputs: entry fills, by the table's names; None when only reading it would tell."""
    d = decl.inputs[table]
    if d.python is not None or d.file is None:
        return None
    try:
        path = table_file(d, decl.root, decl.options)
    except SpecError:
        return None
    columns = file_columns(path, d.comment) if path.exists() else None
    return None if columns is None else {d.rename.get(c, c) for c in columns} | set(d.links)
