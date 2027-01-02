"""What a scenario changes that a benefit does not count, for who gains (core.compare_results.benefits).

A benefit is what changes for a trip as one model picks its mode: the same trip is asked under the settings of both runs. A change
that only an earlier choice reads, such as how far from school a pupil may still be driven there, is the same trip twice to that
model, and so the benefit of it is 0 whatever people lose. `changes` finds these: what differs between two runs and is read by a
step, but not by one that counts. The steps that count are the model itself, and those that make the skims or the zones that it
reads, such as an assignment.

    ["walk_to_school_km", "tour_mode_choice.csv", "jobs of zones"]
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from pathlib import Path

import polars as pl

from ..packages.declarations import Declarations
from ..packages.run_order import step_id
from ..packages.step_dependencies import ALL, Names, Touched, node_id, node_place, stored
from ..project import Project
from ..saved import resume
from ..settings.groups import Group
from ..steps.steps import ModelStep
from ..tables import table_formulas as cexpr
from ..world.links import partitioned_entities
from ..world.run_folder_layout import Layout
from ..world.skim_catalog import Scaling, skim_pattern

SKIMS, MEASURES = "skims", "measures"


def changes(base: Project, run: Project, step: ModelStep) -> list[str]:
    """What `run` changes that the benefit by the model of `step` does not count."""
    graph = run._described()
    if graph is None:
        return []
    decl = run.declarations
    labels = {node_id(name, i): s for name, pkg in decl.packages.items() for i, s in enumerate(pkg.steps)}
    # a step that only measures changes nothing for anybody
    steps = [t for t in graph.touched if t.in_plan and t.step in labels and {w for w, _ in t.writes} != {MEASURES}]
    reads = {t.step: _all_read(decl, t.reads | t.pointed) for t in steps}
    mine = next((t.step for t in steps if step_id(labels[t.step]) == step_id(step)), None)
    if mine is None:
        return []
    count = _that_count(steps, reads, mine, {SKIMS, *decl.entities} - set(partitioned_entities(decl)))

    return list(dict.fromkeys(what for what, by in _changed(base, run, steps, reads) if by and not by & count))


def _all_read(decl: Declarations, pairs: Names) -> Names:
    """With what the derived columns are worked out from, and of a table that is read whole with all of them."""
    whole = {table for table, name in pairs if name == ALL and table in decl.entities}
    return stored(decl, pairs | {(table, name) for table in whole for name in decl.entities[table].derived})


def _that_count(steps: Sequence[Touched], reads: Mapping[str, Names], mine: str, shared: Collection[str]) -> set[str]:
    """The model's own step, and those that make what it reads of the skims and the zones (`shared`), which a run has of its own."""
    count, known = {mine}, 0
    while known != len(count):
        known = len(count)
        need = {pair for one in count for pair in reads[one] if pair[0] in shared}
        whole, some = {t for t, name in need if name == ALL}, {t for t, _ in need}
        for t in steps:
            if any(p in need or p[0] in whole or p[1] == ALL and p[0] in some for p in t.writes):
                count.add(t.step)
    return count


def _changed(
    base: Project, run: Project, steps: Sequence[Touched], reads: Mapping[str, Names]
) -> Iterator[tuple[str, set[str]]]:
    """Each thing that differs between the runs, and the steps that read it."""
    decl = run.declarations
    constants = {t.step: t.constants | _in_formulas(decl, reads[t.step]) for t in steps}
    for name in _apart(*(_with_groups(p, dict(p.decl.constants.values), lambda g: g.constants) for p in (base, run))):
        yield name, {one for one, names in constants.items() if name in names}

    for pattern in _apart(*(_with_groups(p, _times(p.decl.scaling), lambda g: _times(g.scaling)) for p in (base, run))):
        fits = skim_pattern(pattern).fullmatch
        yield (
            pattern,
            {one for one, pairs in reads.items() if any(table == SKIMS and fits(name) for table, name in pairs)},
        )

    ids = {step_id(decl.packages[t.package].steps[node_place(t.step)[1]]): t.step for t in steps}
    before, after = (resume.noted((p._read_back or {}).get("state") or {}) for p in (base, run))
    files: dict[str, set[str]] = {}
    for key in ids.keys() & before.keys() & after.keys():
        was = before[key].reads
        for file, digest in after[key].reads.items():
            # a run of another computer, or of the page in a browser tab, has the same file under another path
            named = [was[file]] if file in was else [d for f, d in was.items() if Path(f).name == Path(file).name]
            if digest not in named:
                files.setdefault(Path(file).name, set()).add(ids[key])
    yield from sorted(files.items())

    for table, column in _columns(base, run, steps):
        yield f"{column} of {table}", {one for one, pairs in reads.items() if pairs & {(table, column), (table, ALL)}}


def _apart(was: Mapping, now: Mapping) -> list[str]:
    """The names, without the group that they are for, of what differs."""
    return list(
        dict.fromkeys(name for name, group in {**now, **was} if was.get((name, group)) != now.get((name, group)))
    )


def _with_groups(p: Project, everybody: Mapping, own: Callable[[Group], Mapping]) -> dict[tuple[str, str], object]:
    """The numbers of everybody, and those that a group of the scenario has of its own: (name, group) -> number."""
    groups = p.decl.scenario.groups if p.decl.scenario is not None else {}
    return {
        (name, group): x
        for group, its in (("", everybody), *((g, own(of)) for g, of in groups.items()))
        for name, x in its.items()
    }


def _times(scaling: Scaling | None) -> dict[str, float]:
    """Skims read times 1 are as they are."""
    return {} if scaling is None else {pattern: x for pattern, x in scaling.patterns.items() if x != 1}


def _in_formulas(decl: Declarations, pairs: Names) -> set[str]:
    """The constants in the formulas of the derived columns among these."""
    formulas = [decl.entities[t].derived[c] for t, c in pairs if t in decl.entities and c in decl.entities[t].derived]
    return {name for text in formulas for name in cexpr.constants_read(cexpr.parse(text))}


def _columns(base: Project, run: Project, steps: Sequence[Touched]) -> Iterator[tuple[str, str]]:
    """The columns of the zones, and of any other table that all households share, that differ though no step writes them: jobs, say,
    in the land use of another year."""
    written = {pair for t in steps for pair in t.writes}
    theirs = partitioned_entities(run.declarations)
    for name, entity in run.declarations.entities.items():
        files = [Layout.of(p._saved_run or "").world / "entity" / f"{name}.parquet" for p in (base, run)]
        if name in theirs or (name, ALL) in written or not all(f.exists() for f in files):
            continue
        was, now = (pl.read_parquet(f).sort(entity.key) for f in files)
        same = was[entity.key].equals(now[entity.key])
        for column in now.columns:
            if column != entity.key and (name, column) not in written:
                if not same or column not in was.columns or not was[column].equals(now[column]):
                    yield name, column
