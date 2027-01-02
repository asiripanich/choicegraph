"""What the dashboard shows of a run: a table for every model that chooses, and the project's summaries.

A model's table is a summary like those of models/summaries.yaml, made from what the model is: who chooses, among the
rows its `filter:` lets through, and the column it writes.

    tour_mode_choice       {from: tours, where: tour_category != 'atwork', share_of: tour_mode}
    workplace_location     {from: persons, where: is_worker, value: skim('DIST', 'MD', home_zone_id, workplace_zone_id), bins: [0, 1, ...]}
    mandatory_scheduling   {from: tours, where: tour_type == 'work', share_of: start}

A model that chooses a zone is shown by how far away it is, by the distance its utilities read, as a table with a row for each zone
says little. A model that writes several columns is shown by the first. One that writes to the row its choosers belong to is shown by
that column, for its choosers: joint_tour_participation counts the participants by how many go on their tour. The other steps and
models have no table, and `left_out` says why.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from ...spec import ChoiceModel
from ...spec_expressions import CONSTANT, Ref, split_period, unparse
from ..packages.declarations import Declarations
from ..steps.steps import ModelStep, find_kind
from ..tables import table_formulas as cexpr
from ..tables.summaries import Summary
from ..world.links import partitioned_entities, relations_of
from .value_names import Meanings

MILES = (0.0, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, float("inf"))  # the bins of a distance, whatever its unit


@dataclass(frozen=True)
class Panel:
    """One table of the dashboard."""

    name: str  # its name among the tables of a run: the summary's, or the model's label
    package: str
    summary: Summary
    step: str | None = None  # the label of the model it is made for; None for one of the project's summaries
    stage: str = ""
    text: dict[object, str] = field(default_factory=dict)  # a value of the column it shares out -> what it means
    groups: dict[object, str] = field(default_factory=dict)  # a value -> the nest it is in, for a nested logit

    @property
    def entity(self) -> str | None:
        """The table whose rows it counts; None for a Python summary."""
        return self.summary.table


@dataclass(frozen=True)
class Panels:
    shown: dict[str, Panel]  # name -> panel: the models in the order they run, then the project's summaries
    left_out: dict[str, str]  # the label of a model -> why it has no panel


def panels(decl: Declarations, packages: list[str], of_models: bool = True) -> Panels:
    """The panels of a run of these packages; without of_models, of its summaries only."""
    divided = partitioned_entities(decl)
    models = [(name, s) for name in packages for s in decl.packages[name].steps if isinstance(s, ModelStep)]
    taken = {s for name in packages for s in decl.packages[name].summaries}
    shown: dict[str, Panel] = {}
    left_out: dict[str, str] = {}
    if not of_models:  # no spec is read then, and there may be dozens
        models = []
    distance, meanings = _distance_of([s for _, s in models]), Meanings(decl, packages)
    for package, step in models:
        name = step.label if step.label not in taken else f"{package}.{step.label}"
        taken.add(name)
        try:
            shown[name] = _of_model(meanings, package, step, name, divided, distance)
        except _None as why:
            left_out[name] = str(why)
    for package in packages:
        for s in decl.packages[package].summaries.values():
            name = s.name if s.name not in shown else f"{package}.{s.name}"
            text = {} if s.share_of is None or s.table not in decl.entities else meanings.of(s.table, s.share_of)
            shown[name] = Panel(name, package, s, text=text)
    return Panels(shown, left_out)


class _None(Exception):
    """Why a model has no panel."""


def _of_model(
    meanings: Meanings, package: str, step: ModelStep, name: str, divided: frozenset[str], distance: str | None
) -> Panel:
    decl, model = meanings.decl, step.load()
    entity = getattr(model, "choosers", None) or getattr(model, "chooser", None)
    if entity not in divided:
        raise _None(f"its choosers ({entity}) belong to no household")
    if not isinstance(model, ChoiceModel) and "kind" not in step.options:
        raise _too_many(getattr(model, "alternatives", None) or "a table")
    where = _filter(decl, model, entity)
    link = decl.link(entity, step.options["link"]) if "link" in step.options else None
    if link is not None and isinstance(model, ChoiceModel) and model.od:
        value = _far(model, _Reads(decl, model, entity), link.name, distance)
        there = _all_of(where, f"{link.name} >= 0")
        summary = Summary(name, "bins", table=entity, where=there, value=value, bins=MILES)
        return Panel(name, package, summary, step.label, step.stage)
    if step.as_column:
        column = step.as_column[0]
    elif link is not None:
        if not meanings.lists(link.target):
            raise _too_many(link.target)
        column = link.name
    else:
        column = _first_written(decl, step, model, entity)
        if where is None:  # rows made after the model ran hold nothing here, and nothing equals nothing
            where = f"{column} == {column}"
    summary = Summary(name, "share_of", table=entity, where=where, share_of=column)
    return Panel(name, package, summary, step.label, step.stage, meanings.of(entity, column), _nests(model))


def _too_many(rows: str) -> _None:
    return _None(f"each choice is one of the rows of {rows}, and a table with a line for each of them says little")


def _filter(decl: Declarations, model: object, entity: str) -> str | None:
    """The rows the model chooses for, as a summary's `where:`."""
    condition = getattr(model, "filter", None)
    if condition is None:
        return None
    return _all_of(unparse(_Reads(decl, model, entity).table_of(condition.tree)))


def _all_of(*conditions: str | None) -> str | None:
    """The conditions as one, each part of them said once: a spec and its step often name the same rows."""
    parts: dict[str, ast.expr] = {}

    def add(tree: ast.expr) -> None:
        if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And):
            for each in tree.values:
                add(each)
        else:
            parts.setdefault(ast.unparse(tree), tree)

    for condition in conditions:
        if condition is not None:
            add(ast.parse(condition, mode="eval").body)
    if len(parts) < 2:
        return next(iter(parts), None)
    return ast.unparse(ast.BoolOp(ast.And(), list(parts.values())))


def _first_written(decl: Declarations, step: ModelStep, model: object, entity: str) -> str:
    """The first column that a model without as: or link: writes, one its `sequence:` keeps or its kind says it writes: of its choosers
    if it writes one, else of the row that a link of theirs leads to (tour.number_of_participants)."""
    sequence = getattr(model, "sequence", None)
    written = [(entity, str(c)) for c in (sequence.keep if sequence is not None else ())]
    if "kind" in step.options:
        touched = find_kind(step.options["kind"]).touches("writes", model, step.own_options(decl))
        written += [(table, column) for table, _, column in (t.partition(".") for t in touched) if column]
    leads = {link.target: f"{link.name}." for link in reversed(decl.one_links(entity))}
    for near in ([entity], leads):
        for table, column in written:
            if table in near and not _links(decl, table, column):
                return column if table == entity else leads[table] + column
    raise _None("its choices stay in the choice log: an as: in its step would make them a column")


def _links(decl: Declarations, table: str, name: str) -> bool:
    return f"{table}.{name}" in decl.links


def _nests(model: object) -> dict[object, str]:
    """alternative -> the nest at the top of the tree it is in, for a nested logit. A nest that holds every alternative tells none
    apart, so the nests in it count as the top."""
    nests = {n.name: n.members for n in getattr(model, "nests", ())}
    inside = {member for members in nests.values() for member in members}

    def leaves(name: str) -> list[str]:
        return [leaf for m in nests[name] for leaf in leaves(m)] if name in nests else [name]

    top = [name for name in nests if name not in inside]
    everything = {a.name for a in getattr(model, "alternatives", ())}
    while len(top) == 1 and set(leaves(top[0])) >= everything:
        top = [name for name in nests[top[0]] if name in nests]
    return {leaf: name for name in top for leaf in leaves(name)}


# --------------------------------------------------------------------------- a model's formulas as a table's
class _Reads:
    """Writes a formula of a model's spec (chooser.age, household.income) as one over the choosers' own table (age,
    household.income), which is what a summary's formulas are."""

    def __init__(self, decl: Declarations, model: object, entity: str) -> None:
        self.relations = relations_of(decl, entity)
        self.entity = entity
        prepare = getattr(model, "prepare", None)
        self.derived = {} if prepare is None else prepare.derived  # the columns the model makes for itself
        self.made = () if prepare is None else prepare.columns

    def table_of(self, tree: ast.AST, path: tuple[str, ...] = ()) -> ast.expr:
        return _Rewrite(self, path).visit(ast.fix_missing_locations(ast.parse(unparse(tree), mode="eval").body))

    def column(self, name: str, path: tuple[str, ...] = ()) -> ast.expr:
        """A column of the choosers: one of the table, or the formula of one the model makes."""
        if name in path:
            raise _None(f"its own column {name} is worked out from itself")
        if name in self.derived:
            return self.table_of(cexpr.parse(str(self.derived[name])), (*path, name))
        if name in self.made:
            raise _None(f"its own column {name} is not kept, so who chose cannot be told")
        return ast.Name(name, ast.Load())


class _Rewrite(ast.NodeTransformer):
    def __init__(self, reads: _Reads, path: tuple[str, ...]) -> None:
        self.reads, self.path = reads, path

    def visit_Name(self, node: ast.Name) -> ast.AST:
        return self.reads.column(node.id, self.path) if isinstance(node.ctx, ast.Load) else node

    def visit_Call(self, node: ast.Call) -> ast.AST:
        if isinstance(node.func, ast.Name) and node.func.id in cexpr.AGGREGATES:
            return node  # its names are of the rows that it counts, not of the choosers
        node.args = [self.visit(a) for a in node.args]  # the function's own name is not a column
        return node

    def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
        names = [node.attr]
        root: ast.AST = node.value
        while isinstance(root, ast.Attribute):
            names.insert(0, root.attr)
            root = root.value
        if not isinstance(root, ast.Name):
            raise _None(f"its filter reads {unparse(node)}")
        if root.id == CONSTANT:
            return node
        if root.id == "chooser":
            if len(names) == 1:
                return self.reads.column(names[0], self.path)
            return _dotted(names)
        if root.id in self.reads.relations:
            return _dotted([*self.reads.relations[root.id][1].split("."), *names])
        raise _None(f"its filter reads {unparse(node)}, which a saved run does not have")


def _dotted(names: list[str]) -> ast.expr:
    out: ast.expr = ast.Name(names[0], ast.Load())
    for n in names[1:]:
        out = ast.Attribute(out, n, ast.Load())
    return out


# --------------------------------------------------------------------------- how far a zone is
def _far(model: ChoiceModel, reads: _Reads, link: str, distance: str | None) -> str:
    """The distance from the model's origin to the zone it chose, as a summary's `value:`."""
    name = _distance_of([model]) or distance
    if name is None:
        raise _None("no model of the project reads a skim of distances, by which its zones could be shown")
    orig = model.od.get("orig")
    if not isinstance(orig, Ref):
        raise _None("its od: names no origin of the choosers")
    try:
        start = unparse(reads.table_of(ast.parse(str(orig), mode="eval").body))
    except _None as why:
        raise _None(f"its origin {orig} cannot be told: {why}") from None
    skim, pinned = split_period(name)
    period = pinned or model.od.get("period")
    return f"skim({skim!r}, {period if isinstance(period, str) else ANY!r}, {start}, {link})"


ANY = "MD"  # the period of a distance where the model reads each chooser's own; distances hardly change over the day


def _distance_of(models: list) -> str | None:
    """The first skim of distances that the models read, as they name it (DIST, or DIST__MD at one period)."""
    for m in models:
        model = m.load() if isinstance(m, ModelStep) else m
        if not isinstance(model, ChoiceModel) or not model.od:
            continue
        for a in model.alternatives:
            for term in a.terms:
                for ref in sorted(term.expr.refs, key=str):
                    if ref.ns == "od" and "DIST" in ref.name.upper():
                        return ref.name
    return None
