"""Groups: what a scenario changes for a part of the people alone.

    # scenarios/free_over_65.yaml
    groups:
      over_65:                                 # a segment of segments.yaml
        skims: {times: {"*_FAR": 0}}           # the skims that these people read times a number
        constants: {costPerMile: 9}            # and the constants that have another value for them

A group reads its number in place of everybody's: with fares times 1.2 for all and times 0.5 for the group, the group pays
half of the project's fares. Who is in two groups that change the same thing has the number of the first. A group is of people,
or of whole households, by what is known of them before the run: a column that a step of the run makes can't say who is in it.

Nothing is copied. `apply` declares a derived column for each thing that a group changes: persons have their number, and each
table that leads to a person (tours, trips) that of its person, and the specs and formulas over these rows read it
(choicegraph.group_values). What is worked out for a zone, or for a household where the group is of some of its members, has
no person to ask, and reads everybody's number; `check` says which steps do.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from ..._closest_name import near
from ...errors import SpecError
from ...group_values import Key, OwnColumn, OwnNumbers
from ..packages.declarations import HOUSEHOLDS, PERSONS, Declarations
from ..reporting.text_format import and_
from ..tables.table_formulas import constants_read, parse as parse_formula
from ..world.links import household_links, link_path, partitioned_entities
from ..world.skim_catalog import Scaling, may_meet, stands_for, take_scaling

if TYPE_CHECKING:
    from ..packages.step_dependencies import Touched
    from .project_settings import ProjectDecl
    from .scenarios import Scenario
    from .segments import Segment

KEY = "groups"
LONGEST = 40  # letters of a column's name
CONSTANTS, SKIMS, TIMES = "constants", "skims", "times"
# keys of a scenario that a group may not have, and why
NOT_OF_A_GROUP = {
    "coefficients": "what people think of cost and time is for a term of the spec, as p.name[person.group]",
    "inputs": "a table is the same for everybody",
    "options": "an option is the same for everybody",
    "extends": "it goes with the whole scenario",
}


@dataclass(frozen=True)
class Group:
    """What a scenario changes for one segment, in its file and in those that it starts from."""

    name: str  # the segment's
    at: str  # the file and line, for messages
    constants: dict[str, float] = field(default_factory=dict)
    scaling: Scaling | None = None  # the numbers of its skims, those of the files below under them

    def over(self, below: Group | None) -> Group:
        """This one, of the nearer file, over that of a file it starts from."""
        if below is None:
            return self
        scaling = below.scaling if self.scaling is None else replace(self.scaling, below=below.scaling)
        return Group(self.name, self.at, {**below.constants, **self.constants}, scaling)

    @property
    def patterns(self) -> tuple[str, ...]:
        """The patterns of its skims, the nearest file's first."""
        return _patterns(self.scaling)

    def factor(self, pattern: str) -> float:
        assert self.scaling is not None
        return self.scaling.patterns[pattern]


def _patterns(scaling: Scaling | None) -> tuple[str, ...]:
    layers = reversed(scaling.layers) if scaling is not None else ()
    return tuple(dict.fromkeys(pattern for layer in layers for pattern in layer.factors))


@dataclass(frozen=True)
class Note:
    """What to know of a thing that groups change."""

    groups: tuple[str, ...]  # those that change it
    what: str  # c.NAME of a constant, or a pattern of skims
    said: str
    at: str  # the file and line of the first of the groups

    def __str__(self) -> str:
        return f"{self.at}: {self.what}: {self.said}"


# --------------------------------------------------------------------------- the file
def parse(raw: object, where: str, lines: Mapping[tuple, int]) -> dict[str, Group]:
    """`groups:` as a scenario's file has it. lines: that of each key of the file."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: {KEY}: maps a segment of segments.yaml to what changes for these people")
    out = {}
    for name, body in raw.items():
        at = f"{where}:{lines.get((KEY, name), 1)}: {KEY}: {name}"
        if not isinstance(body, dict) or not body:
            raise SpecError(
                f'{at}: holds {CONSTANTS}: and {SKIMS}: {{{TIMES}: }}, as {{{SKIMS}: {{{TIMES}: {{"*_FAR": 0}}}}}}'
            )
        for key in body:
            if key in NOT_OF_A_GROUP:
                raise SpecError(f"{at}: {key}: can't change for a group: {NOT_OF_A_GROUP[key]}")
            if key not in (CONSTANTS, SKIMS):
                raise SpecError(
                    f"{at}: no key {key!r}{near(key, (CONSTANTS, SKIMS), f'; a group has {CONSTANTS}: and {SKIMS}:')}"
                )
        constants = body.get(CONSTANTS) or {}
        if not isinstance(constants, dict):
            raise SpecError(f"{at}: {CONSTANTS}: is a mapping, not {constants!r}")
        for constant, value in constants.items():
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise SpecError(f"{at}: {CONSTANTS}: {constant}: is one number for a group, not {value!r}")
        line = lines.get((KEY, name, SKIMS, TIMES), lines.get((KEY, name), 1))
        stores, scaling = take_scaling(body.get(SKIMS), f"{where}:{line}: {KEY}: {name}")
        if stores is not None:
            raise SpecError(
                f'{at}: {SKIMS}: holds {TIMES}: alone for a group, as {{{TIMES}: {{"*_FAR": 0}}}}: all read one store'
            )
        out[str(name)] = Group(str(name), at, {str(k): v for k, v in constants.items()}, scaling)
    return out


def laid_over(own: Mapping[str, Group], below: Mapping[str, Group]) -> dict[str, Group]:
    """The groups of a scenario over those of one that it starts from: its own first, as they stand in its file."""
    mine = {name: group.over(below.get(name)) for name, group in own.items()}
    return mine | {name: group for name, group in below.items() if name not in own}


def rows(layers: Iterable[Scenario]) -> list[tuple[str, float, str]]:
    """(what, its number, the file that says it last) of each thing that the groups change, for `choicegraph config`. layers:
    a scenario and those that it starts from, the farthest first."""
    said: dict[str, tuple[float, str]] = {}
    for layer in layers:
        for group in layer.groups.values():
            times = {} if group.scaling is None else group.scaling.factors
            said |= {f"{KEY}.{group.name}.{CONSTANTS}.{name}": (x, layer.label) for name, x in group.constants.items()}
            said |= {f"{KEY}.{group.name}.{SKIMS}.{TIMES}.{pattern}": (x, layer.label) for pattern, x in times.items()}
    return [(key, number, label) for key, (number, label) in said.items()]


def written(groups: Mapping[str, Group], names: Collection[str] | None) -> dict[str, dict]:
    """`groups:` of one file that says what these do. names: the skims there are, None when nobody can say yet."""
    out = {}
    for group in groups.values():
        times = {} if group.scaling is None else group.scaling.in_one(names)
        out[group.name] = {
            **({CONSTANTS: dict(group.constants)} if group.constants else {}),
            **({SKIMS: {TIMES: times}} if times else {}),
        }
    return {name: body for name, body in out.items() if body}


# --------------------------------------------------------------------------- the columns
def apply(decl: Declarations, project: ProjectDecl) -> None:
    """Declare the columns that hold each person's numbers, and have the steps read them."""
    groups = list(project.scenario.groups.values()) if project.scenario is not None else []
    if not groups or set(decl.packages) != set(project.packages):  # some packages alone may lack the people
        return
    made = _Columns(decl, project, groups, _segments(decl, project, groups))
    for entity in decl.entities.values():
        reader = made.own.of(entity.name)
        if reader is not None:
            entity.derived = {name: reader.formula(text) for name, text in entity.derived.items()}
    for table, columns in made.derived.items():
        decl.entities[table].derived.update(columns)
        decl.entities[table].of_groups |= columns.keys()
    for package in decl.packages.values():
        for step in package.steps:
            step.own = made.own
    decl.own = made.own


def _segments(decl: Declarations, project: ProjectDecl, groups: list[Group]) -> dict[str, Segment]:
    """The segment of each group, which filters people or households."""
    from . import segments  # here to avoid an import cycle

    have, out = segments.read(project.chain), {}
    for group in groups:
        if group.name not in have:
            some = f"; it has {', '.join(have)}" if have else ""
            hint = near(group.name, have, some)
            raise SpecError(f"{group.at}: {segments.FILE} of the project has no segment {group.name!r}{hint}")
        segment = out[group.name] = have[group.name]
        for table in segment.filters:
            if table not in (PERSONS, HOUSEHOLDS):
                raise SpecError(
                    f"{group.at}: the segment has a filter over {table}, and a group is of people or of households: give "
                    f"it one over {PERSONS} or {HOUSEHOLDS} alone"
                )
            if table not in decl.entities:
                raise SpecError(f"{group.at}: the segment has a filter over {table}, which the project does not have")
    return out


class _Columns:
    """The columns of the groups in one project."""

    def __init__(self, decl: Declarations, project: ProjectDecl, groups: list[Group], segments: dict[str, Segment]):
        self.decl, self.groups, self.segments = decl, groups, segments
        self.divided = sorted(partitioned_entities(decl))
        self.taken = {n for e in decl.entities.values() for n in (*e.columns, *e.derived)} | {
            x.name for x in decl.links.values()
        }
        self.derived: dict[str, dict[str, str]] = {}  # table -> column -> its formula
        self.members: dict[tuple[str, str], str] = {}  # (table, group) -> the column that says who is in it
        everybody = _patterns(project.scaling)
        self.now = project.scaling.patterns if project.scaling is not None else {}
        constants, skims = [], []
        for name in dict.fromkeys(name for group in groups for name in group.constants):
            value = project.constants.values.get(name)
            by = next(g for g in groups if name in g.constants)
            if value is None:
                raise SpecError(f"{by.at}: constants: no constant {name!r}{project.constants.near(name)}")
            if isinstance(value, dict):
                raise SpecError(
                    f"{by.at}: constants: c.{name} is a table by code, and a group changes one number alone"
                )
            if isinstance(value, list):
                raise SpecError(f"{by.at}: constants: c.{name} is a list, and a group changes one number alone")
            numbers = {g.name: float(g.constants[name]) for g in groups if name in g.constants}
            constants.append((name, self._column(name, numbers, f"c.{name}")))
        patterns = (*(g.patterns for g in groups), everybody)
        for key in _keys(patterns):
            called = "_".join(re.findall(r"[^\W_]+", " ".join(dict.fromkeys(key[:-1]))))  # FAR of *_FAR
            skims.append((key, self._column(called, self._factors(key), "1")))
        rows = {link.name for link in decl.links.values() if link.many and link.target in self.divided}
        rows |= {link.back for link in decl.links.values() if link.back and link.source in self.divided}
        self.own = OwnNumbers(tuple(constants), tuple(skims), patterns, frozenset(rows))

    def _factors(self, key: Key) -> dict[str, float]:
        """What the people of each group read these skims times, over what everybody does: the store has done that already."""
        now, out = self.now.get(key[-1], 1.0), {}
        for group, pattern in zip(self.groups, key):
            if not pattern:
                continue
            factor = group.factor(pattern)
            if factor and not now:
                raise SpecError(
                    f"{group.at}: skims: times: {pattern!r}: everybody reads these skims times 0, so a group can't have them "
                    f"times {factor:g}: leave everybody's as they are, and give the 0 to a segment of the others"
                )
            out[group.name] = factor / now if now else 1.0
        return out

    def _column(self, called: str, numbers: dict[str, float], everybody: str) -> OwnColumn:
        """Declare a column with the number of each person, or of each household where the groups are of whole ones."""
        name = self._name(f"own_{called}"[:LONGEST])
        whole = all(set(self.segments[g].filters) == {HOUSEHOLDS} for g in numbers)
        holder = HOUSEHOLDS if whole else PERSONS
        formula = everybody
        for group, number in reversed(numbers.items()):
            formula = f"where({self._member(holder, group)}, {number!r}, {formula})"
        leads = self._leads(holder)
        for table in self.divided:
            said = formula if table == holder else everybody
            for link in reversed(leads.get(table, [])):
                said = f"where(isnull({link}), {said}, {link}.{name})"
            self.derived.setdefault(table, {})[name] = said
        return OwnColumn(name, frozenset({holder, *leads}))

    def _leads(self, holder: str) -> dict[str, list[str]]:
        """The tables whose rows are of one person, or of one household, with the links that lead there: those straight to it,
        else to a table that leads there. A household is of several persons, and so is a car: they have everybody's number."""
        links = household_links(self.decl)
        over = {link.target for link in link_path(self.decl, holder, HOUSEHOLDS) or []}
        out: dict[str, list[str]] = {}
        for table, its in links.items():
            straight = [link.name for link in its if link.target == holder]
            mine = straight or [link.name for link in its if link.target in out]
            if mine and table != holder and table not in over:
                out[table] = mine
        return out

    def _member(self, table: str, group: str) -> str:
        """The column of a table that says who is in a group."""
        if (table, group) not in self.members:
            filters = self.segments[group].filters
            said = [f"({filters[table]})"] if table in filters else []
            if table == PERSONS and HOUSEHOLDS in filters:
                way = [link.name for link in link_path(self.decl, PERSONS, HOUSEHOLDS) or []]
                said.append(".".join([*way, self._member(HOUSEHOLDS, group)]))
            name = self.members[table, group] = self._name(re.sub(r"\W", "_", f"in_{group}"))
            self.derived.setdefault(table, {})[name] = " and ".join(said)
        return self.members[table, group]

    def _name(self, name: str) -> str:
        """The name, or one like it that no column has."""
        out, n = name, 2
        while out in self.taken:
            out, n = f"{name}_{n}", n + 1
        self.taken.add(out)
        return out


def _keys(patterns: tuple[tuple[str, ...], ...]) -> list[Key]:
    """Every way in which a skim may get its numbers: the pattern that fits it of each group and of everybody, "" for none,
    as far as the texts of the patterns tell. What no skim is called makes a column that nothing reads."""
    out: list[Key] = [()]
    for each in patterns:
        out = [(*key, p) for key in out for p in (*each, "") if all(not k or not p or may_meet(k, p) for k in key)]
    return [key for key in out if any(key[:-1]) and not _nearer(key, patterns)]


def _nearer(key: Key, patterns: tuple[tuple[str, ...], ...]) -> bool:
    """Whether a skim that all these patterns fit has a nearer one: of over_65, *_FAR stands for all of WLK_*_FAR."""
    fits = [p for p in key if p]
    for given, each in zip(key, patterns):
        before = each[: each.index(given)] if given else each
        if any(stands_for([p], one) for p in before for one in fits):
            return True
    return False


# --------------------------------------------------------------------------- what check says
def wrong_segments(decl: Declarations, project: ProjectDecl, made: Mapping[str, set[str]]) -> dict[str, str]:
    """What is wrong with the segments of the groups: each problem of segments.yaml -> the same at the scenario's line. A run
    that keeps no tables lets the first pass, and can't do without a group. made: the columns that steps make, by table."""
    from . import segments  # here to avoid an import cycle

    if decl.own is None or project.scenario is None:
        return {}
    groups = list(project.scenario.groups.values())
    its = _segments(decl, project, groups)
    return {p: f"{group.at}: {p}" for group in groups for p in segments.problems(its[group.name], decl, made)}


def check(
    decl: Declarations, project: ProjectDecl, steps: Collection[Touched], label: Callable[[Touched], str]
) -> tuple[list[str], list[Note]]:
    """What is wrong with the groups, and what to know of them: the changes that nothing reads for a person, and the steps
    that go on with everybody's number. steps: what each step of the run reads and writes."""
    from ..packages.step_dependencies import stored  # here to avoid an import cycle

    assert decl.own is not None and project.scenario is not None
    own, groups = decl.own, list(project.scenario.groups.values())
    reads = {id(t): stored(decl, t.reads) for t in steps}
    problems = _known_before(decl, project, groups, steps, label)
    notes = []
    theirs: dict[str, set[str]] = {}  # what a group changes -> the steps that read each person's number
    everybody: dict[str, dict[str, None]] = {}  # and those that read everybody's, in the run's order
    for t in steps:
        names = {name for _, name in reads[id(t)]}
        constants = t.constants | {n for table, column in reads[id(t)] for n in _constants_in(decl, table, column)}
        for name, column in own.constants:
            what = f"c.{name}"
            if column.name in names:
                theirs.setdefault(what, set()).add(label(t))
            elif name in constants:
                everybody.setdefault(what, {})[label(t)] = None
        for key, column in own.skims:
            its = {name for table, name in reads[id(t)] if table == SKIMS and own.key(name) == key}
            for what in {p for p in key[:-1] if p} if its else ():
                if column.name in names:
                    theirs.setdefault(what, set()).add(label(t))
                else:
                    everybody.setdefault(what, {})[label(t)] = None
    changed = {g.name: (*(f"c.{name}" for name in g.constants), *g.patterns) for g in groups}
    for group in groups:
        for what in changed[group.name]:
            if what not in theirs:
                said = "no step of the run reads it for a person, so it changes nothing"
                notes.append(Note((group.name,), what, said, group.at))
    for what, labels in everybody.items():
        if what in theirs:
            others = [name for name in labels if name not in theirs[what]]
            by = [g for g in groups if what in changed[g.name]]
            if others:
                one = len(others) == 1
                said = (
                    f"{and_(others)} read{'s' * one} everybody's number, as {'it is' if one else 'they are'} about a "
                    "zone or a whole household and not about one person"
                )
                notes.append(Note(tuple(g.name for g in by), what, said, by[0].at))
    return problems, notes


def _constants_in(decl: Declarations, table: str, column: str) -> set[str]:
    """The constants that a derived column reads, for everybody."""
    entity = decl.entities.get(table)
    if entity is None or column not in entity.derived or column in entity.of_groups:
        return set()
    return constants_read(parse_formula(entity.derived[column]))


def _known_before(
    decl: Declarations, project: ProjectDecl, groups: list[Group], steps: Collection[Touched], label: Callable
) -> list[str]:
    """The groups whose segment reads what a step of the run makes, and which nobody could then say who is in."""
    return [
        f"{group.at}: who is in the group must be known before the run, and the segment reads {column}, which the step "
        f"{label(step)} makes"
        for group, segment in zip(groups, _segments(decl, project, groups).values())
        for column, step in made_in_the_run(decl, steps, segment)
    ]


def made_in_the_run(decl: Declarations, steps: Collection[Touched], segment: Segment) -> list[tuple[str, Touched]]:
    """What a segment reads that a step makes, TABLE.COLUMN, with that step: nobody knows before the run who is in it."""
    from ..packages.step_dependencies import read_by, stored

    makers = {pair: t for t in reversed(list(steps)) for pair in t.writes}
    read = [stored(decl, read_by(decl, table, parse_formula(text))) for table, text in segment.filters.items()]
    return [(".".join(pair), makers[pair]) for its in read for pair in sorted(its) if pair in makers]
