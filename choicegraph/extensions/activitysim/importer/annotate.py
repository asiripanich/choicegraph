"""ActivitySim annotate CSVs (Description, Target, Expression) -> an entity's `derived:` columns.

An annotate file adds columns to one table with pandas expressions on `persons`, `households`
and `land_use`. choicegraph writes the same thing as a derived column of the entity: a column of
the same table is its bare name, a parent's column goes through the link (`household.income`,
`workplace_zone_id.area_type`), and what ActivitySim counts or sums over a household's persons
or a person's tours is `count(members, ...)`, `sum(members, ...)` and `count(tours, ...)`.

    other_than(persons.household_id, persons.ptype == 4)   household.n_non_worker - (ptype == 4) > 0
    _PERSON_COUNT('16 <= age', persons, households)        count(members, 16 <= age)
    x.groupby(persons.household_id).sum()...               sum(members, x)
    tours[tours.tour_type == 'work'].groupby(...).size()   count(tours, tour_type == 'work')
    reindex(land_use.area_type, persons.workplace_zone_id) workplace_zone_id.area_type
    skim_dict.lookup(a, b, ('SOV_TIME', 'MD'))              skim('SOV_TIME', 'MD', a, b)

A row it cannot convert is returned with the reason.
"""

from __future__ import annotations

import ast
import copy
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from .configs import expression_rows
from .constants import plain
from .periods import Periods
from .translate_expressions import (
    FLAG,
    NUMBER,
    UNREADABLE,
    ImportError_,
    Translator,
    _filled,
    _truncated,
    call,
    identifier,
    inlined,
    isin,
    may_be_blank,
    note_kind,
    numpy_call,
    parse,
    says,
    settled,
    skim_of,
    with_kind,
)
from .vehicles import Fleet, OneVehicle, blank_text

CHILDREN = {"households": ("persons", "members"), "persons": ("tours", "tours")}  # table -> (child table, name)
LINKS = {  # table -> the tables that ActivitySim merges onto it, nearest first, and the links that reach each
    "persons": {"households": "household"},
    "vehicles": {"households": "household"},
    "tours": {"persons": "person", "households": "person.household"},
    "trips": {"tours": "tour", "persons": "person", "households": "person.household"},
    "joint_tour_participants": {"persons": "person", "tours": "tour", "households": "person.household"},
}
# table -> the zone whose land_use columns a row of it reads
ZONE = {
    "households": "home_zone_id",
    "persons": "home_zone_id",
    "vehicles": "household.home_zone_id",
    "tours": "destination",
}
TOUR_ALIASES = (
    "joint_tours",
    "non_mandatory_tours",
    "mandatory_tours",
    "atwork_subtours",
)  # the tours a model's chooser is
# The tours of school escorting alone, which ActivitySim also keeps in a table of their own: the tours column that says so
ESCORT_TOURS, ESCORT_WAY = "school_escort_tours", "school_escort_direction"
# Columns that are a blank for some rows, beside those that an expression fills or tests for it (Configs.blanks)
MAY_BE_BLANK = {ESCORT_WAY, "school_esc_outbound", "school_esc_inbound", "workplace_zone_id", "school_zone_id"}
_BACK = {  # (a table, another) -> the link to the rows of the other that are a row's of the first
    ("households", "persons"): "members",
    ("households", "vehicles"): "vehicles",
    ("persons", "tours"): "tours",
    ("persons", "joint_tour_participants"): "joint_tours",
    ("tours", "trips"): "trips",
}
OWNERS = {"household_id": "households", "person_id": "persons", "tour_id": "tours"}  # a key column -> its table
_LINK_OF_KEY = {  # the link that a key column names
    "household_id": "household",
    "person_id": "person",
    "tour_id": "tour",
    "parent_tour_id": "parent_tour",
}
PERIOD = "MD"  # a skim read with no period: the store ignores the period of a skim without one


@dataclass
class Annotated:
    derived: dict[str, str] = field(default_factory=dict)  # target -> expression, in file order
    aggregates: dict[str, dict[str, str]] = field(default_factory=dict)  # table -> {column: expression}
    skipped: list[tuple[str, str, str]] = field(default_factory=list)  # (target, expression, reason)
    draws: dict[str, str] = field(default_factory=dict)  # a column drawn once per row -> its stream name
    implied: dict[str, str] = field(default_factory=dict)  # columns the expressions needed that the table has not
    remarks: list[tuple[str, str]] = field(default_factory=list)  # (target, what the report says of the row)
    kinds: dict[str, str] = field(default_factory=dict)  # what is known of the columns after the last row
    rows: int = 0

    @property
    def columns(self) -> dict[str, str]:
        """Every derived column the table gets, in the order they are written."""
        return {**self.implied, **self.derived}


class Annotator(Translator):
    """Translates the expressions of one table's file."""

    BLANK = ast.Constant(None)
    BARE = ("df", "np", "pd", "persons", "households", "land_use", "tours")

    def __init__(self, table: str, state: "State"):
        super().__init__(state.constants)
        self.table, self.state = table, state
        self.made, self.kinds = state.temps, state.kinds

    def visit(self, node):
        """What a node is worth. One on a household's vehicles is read whole (vehicles.py)."""
        zone = self.state.filled.get(node.id) if isinstance(node, ast.Name) else None
        if zone is not None:
            text = ast.unparse(zone)
            if not any(text in these for these in self.state.positive):
                raise ImportError_(f"{node.id} is read where {text} may be missing")
            return self.visit(zone)
        return self._of_vehicles(node) or super().visit(node)

    def _of_vehicles(self, node: ast.expr) -> ast.expr | None:
        fleet, state = self.state.fleet, self.state
        if fleet is None or not isinstance(node, ast.expr):
            return None
        if self.table == "vehicles":
            return fleet.of_row(node)
        if (one := fleet.one(node, state.vehicle_temps)) is not None:
            text = fleet.household_column(one, state.aggregates.setdefault("vehicles", {}))
            return _link(LINKS[self.table]["households"], state.add("households", state.target.strip("_"), text))
        return fleet.lookup(self, node)

    def blank(self, x: ast.expr) -> ast.expr:
        """x.isna(), also of a chosen vehicle's type, which is a text."""
        fleet = self.state.fleet
        return blank_text(x) if fleet is not None and fleet.is_text(self.written_out(x)) else super().blank(x)

    def visit_BinOp(self, node):
        tree, fleet = super().visit_BinOp(node), self.state.fleet
        match tree:  # what a chosen vehicle costs is a blank already for one from outside the household
            case ast.BoolOp(
                ast.Or(),
                [ast.Call(ast.Name("isnull"), [value]) as blank, ast.Compare(text, [ast.Eq()], [ast.Constant(other)])],
            ) if fleet is not None and other == fleet.other:
                columns = [ast.unparse(fleet.of_chosen(self.written_out(text), c, {})) for c in fleet.kept]
                return blank if ast.unparse(value) in columns else tree
        return tree

    # ---- names
    def _data(self, name: str, *, column: bool = False, code: bool = False) -> ast.expr:
        if not column and name in self.state.before and name not in self.made:  # a row of the file gave it
            return ast.Name(name, ast.Load())
        return super()._data(name, column=column, code=code)

    def own_column(self, name: str) -> ast.expr:
        if self.state.has(self.table, name):
            return ast.Name(self.state.rename(self.table, name), ast.Load())
        if (reach := self._parent_column(name)) is not None:  # persons_merged: the household's columns
            return reach
        if self.state.discover(self.table, name):
            return ast.Name(self.state.rename(self.table, name), ast.Load())
        raise ImportError_(f"unknown name {name}")

    def has_column(self, name: str) -> bool:
        """A column made before the file or one the table reaches (not an open table's file column nothing made)."""
        if name in self.state.before:
            return self.state.before[name] is not None
        if name in self.state.later.get(self.table, ()):
            return False
        return name in self.made or self.state.has(self.table, name) or self._parent_column(name) is not None

    def _table(self, node) -> str | None:
        if isinstance(node, ast.Name) and node.id in ("persons", "households", "vehicles", "tours", "trips"):
            return node.id
        if isinstance(node, ast.Name) and node.id == "participants":  # joint_tour_participation's chooser table
            return "joint_tour_participants"
        if isinstance(node, ast.Name) and (node.id == "df" or (node.id == "alt_tdd" and self.table == "tdd_alts")):
            return self.table  # the chooser table of a model's preprocessor (ARC names the alternatives alt_tdd)
        if isinstance(node, ast.Name) and node.id in TOUR_ALIASES and self.table == "tours":
            return "tours"
        if isinstance(node, ast.Name) and node.id in ("land_use", "accessibility"):
            return "zones"
        return None

    def visit_Attribute(self, node):
        table = self._table(node.value)
        if table is not None:
            return self.column(table, node.attr)
        if ast.unparse(node) in ("np.inf", "np.nan"):
            return ast.Constant(float("inf") if node.attr == "inf" else None)
        return super().visit_Attribute(node)

    def column(self, table: str, name: str) -> ast.expr:
        """`table.name` as written from this translator's table."""
        if name == "origin" and table == "tours" == self.table and self.state.skim_ends:  # a tour's start zone
            return ast.parse(self.state.skim_ends[0], mode="eval").body
        if name == "destination" and table == "tours" == self.table:  # a link, not a column
            return ast.Name("destination", ast.Load())
        if table == self.table:
            if name in self.state.before:
                return self.state.from_before(table, name)
            if name in self.made:
                return self.made[name]
            if name == "home_zone_id" and table == "persons" and name not in self.state.columns.get(table, set()):
                self.state.implied.setdefault(table, {})[name] = "household.home_zone_id"
                self.state.columns.setdefault(table, set()).add(name)
            if not self.state.has(table, name):
                if (
                    reach := self._parent_column(name)
                ) is not None:  # tours_merged: the person's and household's columns
                    return reach
                if not self.state.discover(table, name):
                    raise ImportError_(f"unknown column {table}.{name}")
            if table == "tours" and name == "composition":  # empty on tours that are not joint, as ActivitySim has it
                return ast.parse("where(tour_category == 'joint', composition, '')", mode="eval").body
            return ast.Name(self.state.rename(table, name), ast.Load())
        link = ZONE.get(self.table) if table == "zones" else LINKS.get(self.table, {}).get(table)
        if link is None:
            raise ImportError_(f"{table}.{name} from {self.table}")
        if not self.state.discover(table, name):
            raise ImportError_(f"unknown column {table}.{name}")
        return _link(link, self.state.rename(table, name))

    def _parent_column(self, name: str) -> ast.expr | None:
        """A column of a table this one links to (a tour's person, the person's household), as ActivitySim's
        merged choosers (tours_merged) hold it: person.age, person.household.auto_ownership."""
        if name in self.state.accessibility and self.table in ("tours", "trips"):  # the person's home zone's
            return _link("person.household.home_zone_id", name)
        for parent, link in LINKS.get(self.table, {}).items():
            if name in self.state.columns.get(parent, set()):
                return _link(link, self.state.rename(parent, name))
        if self.table == "vehicles" and self.state.has("zones", name):  # the land use of the home zone
            return _link(ZONE["vehicles"], self.state.rename("zones", name))
        return None

    def _in(self, table: str) -> "Annotator":
        return Annotator(table, self.state)

    def visit_Compare(self, node):
        """'tour_type' in df.columns, and 'x' in land_use: whether the table has the column, settled here."""
        if len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)) and isinstance(node.left, ast.Constant):
            right = node.comparators[0]
            table = (
                self._table(right.value)
                if isinstance(right, ast.Attribute) and right.attr == "columns"
                else self._table(right)
            )
            if table == self.table and node.left.value in self.state.sometimes and isinstance(node.ops[0], ast.In):
                return with_kind(ast.parse(self.state.sometimes[str(node.left.value)], mode="eval").body, FLAG)
            if table is not None:
                has = self.holds(table, str(node.left.value), merged=ast.unparse(right) == "df.columns")
                return ast.Constant(has != isinstance(node.ops[0], ast.NotIn))
        return super().visit_Compare(node)

    def holds(self, table: str, name: str, merged: bool) -> bool:
        """Does ActivitySim's table have this column when the file starts. merged: with those of the tables merged onto it."""
        if table == self.table and name in self.state.before:
            return self.state.before[name] is not None
        if name in self.state.later.get(table, ()):
            return False
        if self.state.has(table, name) or (merged and self._parent_column(name) is not None):
            return True
        if table in self.state.open:
            raise ImportError_(
                f"whether {table} has a column {name}: the settings do not list the table's columns (keep_columns)"
            )
        return False

    def next_tour_type(self, column: ast.expr, want: str) -> ast.expr:
        """Of a table with a row for each tour. ActivitySim lists a person's mandatory tours in order: after a tour of a
        type that has more comes one of that type, and after the last of its type one of the other."""
        other = {"work": "school", "school": "work"}.get(want)
        if self.table != "tours" or other is None:
            raise ImportError_("shift reads the next row of ActivitySim's table, which may be another person's")
        self.say(
            "`df.tour_type.shift(-1)` is the next row of ActivitySim's table, which after a person's last tour is another "
            "person's. The import reads the person's next mandatory tour, and nothing after the last: a row that asks for "
            "it must test that there is one (`(df.tour_num == 1) & (df.tour_count > 1)`)"
        )
        same = f"tour_type == '{want}' and tour_type_num < tour_type_count"
        after = f"tour_type == '{other}' and tour_num < tour_count and tour_type_num == tour_type_count"
        return ast.parse(f"({same}) or ({after})", mode="eval").body

    # ---- calls
    def _special(self, node: ast.Call) -> ast.expr | None:
        if (read := _read_of_groups(node)) is not None:
            return self._of_group(*read)
        match node:
            case ast.Call(ast.Attribute(ast.Name("np"), "where"), [test, value, other]):
                self.state.positive.append(_positive(test))
                try:
                    value = self.visit(value)
                finally:
                    self.state.positive.pop()
                return numpy_call("where", [self.visit(test), value, self.visit(other)], {})
            case ast.Call(
                ast.Attribute(ast.Attribute(rows, "index"), "isin"),
                [ast.Attribute(ast.Subscript(ast.Name(name), which), "index")],
            ) if name == ESCORT_TOURS and self._table(rows) == self.table == "tours":
                if ESCORT_WAY not in ast.unparse(which):
                    raise ImportError_(f"{name}[...] without its {ESCORT_WAY}")
                return self.visit(_as_table(which, [name], "tours"))
            case ast.Call(ast.Attribute(key, "isin"), [zones]) if (cond := _zones_where(zones)) is not None:
                return self.in_zones(key, cond)
            case ast.Call(ast.Name("reindex"), [source, key]):
                return self.reindex(source, key)
            case ast.Call(ast.Name("reindex_i"), [source, key]):  # a whole number, and 0 where there is no such row
                if not ast.unparse(source).startswith(("tours", "trips")):  # hours and numbers of tours are small
                    self.say(
                        "reindex_i is for small whole numbers: in ActivitySim a value over 127, or with a fraction, becomes "
                        "another number. The import keeps the value"
                    )
                out, always = self.reindex(source, key), ast.unparse(key).split(".")[-1] in OWNERS
                return _truncated(out if always else _filled(out, ast.Constant(0)))
            case ast.Call(ast.Attribute(ast.Name("od_skims" | "skims" | "skim_od"), "reverse")) if (
                self.state.skim_ends
            ):  # od_skims.reverse(('SOV_TIME', 'MD')): the skim from the destination to the origin
                origin, destination = (ast.parse(e, mode="eval").body for e in self.state.skim_ends)
                return _skim(node, destination, origin)
            case ast.Call(ast.Attribute(owner, "lookup"), [a, b, _]) if ast.unparse(owner).endswith("skim_dict"):
                return _skim(node, self.visit(a), self.visit(b))
            case ast.Call(ast.Attribute(_, "lognormal_for_df")):
                return self.lognormal(node)
            case ast.Call(ast.Attribute(_, "skim_time_period_label"), [hour]):
                return ast.parse(self.state.periods.expression(ast.unparse(self.visit(hour))), mode="eval").body
            case ast.Call(ast.Attribute(ast.Name("np"), "zeros" | "ones" as name), [ast.Call(ast.Name("len")), *_]):
                # np.zeros(len(persons)): a column of one value, which the rows after it overlay with np.where
                return ast.Constant(int(name == "ones"))
        return super()._special(node)

    def in_zones(self, key, cond):
        """zone_column.isin(land_use[cond].index.values): whether the zone the column links to holds cond, read as
        a column of the zones the condition makes (made once). No zone (-1, or a blank) is not one of them."""
        test = ast.unparse(self._in("zones").visit(cond))
        name = f"is_{_slug(test)}".lower()
        self.state.aggregates.setdefault("zones", {})[name] = test
        self.state.columns.setdefault("zones", set()).add(name)
        link = self.visit(key)
        if not isinstance(link, ast.Name):
            raise ImportError_(f"isin of zones read by {ast.unparse(key)}")
        return call("where", ast.Attribute(link, name, ast.Load()), ast.Constant(True), ast.Constant(False))

    def other_than(self, key, cond):
        """other_than(persons.household_id, cond): is there another person in the household for whom cond holds. A
        model's preprocessor and spec have the model's choosers alone: ActivitySim leaves the others out before it runs."""
        if ast.unparse(key) not in ("persons.household_id", "df.household_id") or self.table != "persons":
            raise ImportError_(f"other_than over {ast.unparse(key)}")
        test = settled(self.visit(cond), self.state.blanks)
        name = self.state.count_choosers(test)
        return ast.Compare(ast.BinOp(_link("household", name), ast.Sub(), test), [ast.Gt()], [ast.Constant(0)])

    def reindex(self, src, key):
        if self.table == "tours" and isinstance(key, ast.Attribute) and key.attr == "index":
            return self._of_escort_tours(src)
        match src, key:  # tours['tour_mode'] is tours.tour_mode
            case _, ast.Subscript(rows, ast.Constant(str(name))):
                return self.reindex(src, ast.Attribute(rows, name))
            case ast.Subscript(rows, ast.Constant(str(name))), _:
                return self.reindex(ast.Attribute(rows, name), key)
        if not isinstance(src, ast.Attribute):
            raise ImportError_(f"reindex of {ast.unparse(src)}")
        table, col = self._table(src.value), src.attr
        if table is None and (own := self._of_one_tour(src)) is not None:
            table, col = "persons", own
        if table == "tours" and col == "origin" and self.table == "trips" and self.state.skim_ends:
            return ast.parse(self.state.skim_ends[0], mode="eval").body  # where the tour starts: the wiring's origin
        if table is None or not isinstance(key, ast.Attribute):
            raise ImportError_(f"reindex({ast.unparse(src)}, {ast.unparse(key)})")
        owner, link = self._table(key.value), key.attr
        if owner != self.table:
            raise ImportError_(f"reindex key {ast.unparse(key)} is not this table's")
        if link in OWNERS:  # an id: its row is the one of the table that it numbers
            path = LINKS.get(self.table, {}).get(OWNERS[link])
            if table != OWNERS[link] or path is None or not self.state.discover(table, col):
                raise ImportError_(f"{ast.unparse(src)} read by {ast.unparse(key)}")
            if path != _LINK_OF_KEY[link]:  # a tour's household is its person's
                return _link(path, self.state.rename(table, col))
        link = self.state.aliases.get((owner, link), link)  # TAZ = home_zone_id: the link is the zone column
        link = _LINK_OF_KEY.get(link, link)
        if isinstance(alias := self.made.get(link), ast.Name):  # chauf_id1, a person: the link chauf1
            link = alias.id
        if table == self.table and col in self.state.before:
            col = self.state.of_other_row(table, col)
        if (
            link == "origin" and self.table == "tours" and self.state.skim_ends
        ):  # the wiring's origin: a column of its zone
            col = self.state.rename(table, col)
            return _through(ast.parse(self.state.skim_ends[0], mode="eval").body, col)
        if not self.state.discover(table, col) and not (
            isinstance(src.value, ast.Name) and src.value.id == "accessibility" and col in self.state.accessibility
        ):
            raise ImportError_(f"unknown column {table}.{col}")
        return ast.Attribute(ast.Name(link, ast.Load()), self.state.rename(table, col), ast.Load())

    def _of_escort_tours(self, src: ast.expr) -> ast.expr:
        """reindex(school_escort_tours.start, df.index): the start of a tour that is one of those, a blank for another."""
        match src:
            case ast.Attribute(ast.Name(name), column) if name == ESCORT_TOURS:
                ways: list[ast.expr] = [ast.Constant("outbound"), ast.Constant("inbound")]
                mine = isin(self.column("tours", ESCORT_WAY), ways)
                return call("where", mine, self.column("tours", column), ast.Constant(None))
        raise ImportError_(f"reindex of {ast.unparse(src)}")

    def _of_one_tour(self, src: ast.expr) -> str | None:
        """tours[cond].set_index('person_id').start: the persons column that holds the start of their tour for which cond
        holds, a blank for a person without one. It is one at most, or ActivitySim stops."""
        match src:
            case ast.Attribute(
                ast.Call(
                    ast.Attribute(ast.Subscript(ast.Name("tours"), cond), "set_index"), [ast.Constant("person_id")]
                ),
                column,
            ):
                pass
            case _:
                return None
        tours = self._in("tours")
        test, value = ast.unparse(tours.visit(cond)), ast.unparse(tours.column("tours", column))
        text = f"where(count(tours, {test}) > 0, sum(tours, where({test}, {value}, 0)), None)"
        given = [n.value for n in ast.walk(cond) if isinstance(n, ast.Constant)]  # 'mandatory' and 1: mandatory_tour1
        kinds, numbers = ([str(v) for v in given if isinstance(v, kind)] for kind in (str, int))
        name = self.state.add("persons", f"{'_'.join([*kinds, 'tour'])}{'_'.join(numbers)}_{column}", text)
        self.state.columns.setdefault("persons", set()).add(name)
        return name

    def _of_group(self, g: "_Groups", key: ast.expr | None, empty: ast.expr) -> ast.expr:
        """What a row reads of its group of rows of another table, or of its own: how many they are, or a sum or a mean of
        them. key: the column that names the group, None for the table whose rows the groups are of (a household reads
        its persons); empty: the value where there is no such row."""
        owner = OWNERS.get(g.by)
        rows, test = self._rows(g)
        if owner is None or rows is None:
            raise ImportError_(f"groups of {ast.unparse(g.source)} by {g.by}")
        path, empty = self._reaches(owner, key, g), self.visit(empty)
        if g.how == "size":
            out = self._count(owner, rows, test, path)
            some = out
        else:
            if (child := _BACK.get((owner, rows))) is None or test is not None:
                raise ImportError_(f"{g.how} of {ast.unparse(g.source)}")
            there = self if rows == self.table else self._in(rows)
            value = there.visit(g.source) if g.column is None else there.column(rows, g.column)
            value = self.written_out(value) if rows == self.table else value
            out = call(g.how, ast.Name(child), value)
            some = call("count", ast.Name(child))
            if path:
                name = self.state.target.strip("_") if g.how != "mean" else f"mean_{g.column}"
                out = _link(path, self.state.add(owner, name, ast.unparse(out)))
        if g.less:  # ARC's _STOP_COUNT: a tour's trips that match, less the one that is no stop
            if ast.unparse(empty) != "0":
                raise ImportError_(f"{ast.unparse(g.source)}: a count less {g.less} that is not 0 where there is none")
            return call("max", ast.BinOp(out, ast.Sub(), ast.Constant(g.less)), ast.Constant(0))
        if g.how == "mean":  # a blank already
            return out if ast.unparse(empty) == "None" else call("where", call("isnull", out), empty, out)
        always = rows == self.table and test is None  # the row itself is one of them
        if always or ast.unparse(empty) in ("0", "0.0"):
            return out
        if path and g.how != "size":
            raise ImportError_(f"{g.how} of {ast.unparse(g.source)}, {ast.unparse(empty)} where there is none")
        return call("where", ast.Compare(some, [ast.Gt()], [ast.Constant(0)]), out, empty)

    def _rows(self, g: "_Groups") -> tuple[str | None, ast.expr | None]:
        """The table whose rows are grouped and the condition that picks them, as that table writes it."""
        name, cond = g.name, g.cond
        tests: list[ast.expr | None] = []
        rows: str | None
        if name in self.state.participant_sets:  # its tour_type is the participant's tour's
            rows, cond = "joint_tour_participants", cond and _as_table(cond, [name], "participants")
        elif name in self.state.subsets:
            rows, tests = "tours", [self.state.subsets[name]]
            cond = cond and _as_table(cond, [name], "tours")
        elif name == "df" or name in TOUR_ALIASES:
            rows = self._table(ast.Name(name))
            if self.state.choosers:  # the model's choosers alone
                tests = [ast.parse(self.state.choosers, mode="eval").body]
        else:
            rows = name if name in ("persons", "tours", "trips", "vehicles", "joint_tour_participants") else None
        if rows is None:
            return None, None
        there = self if rows == self.table else self._in(rows)
        said = [settled(there.visit(test), self.state.blanks, test=True) for test in (*tests, cond) if test is not None]
        typed = re.search(r"\btour_(type|category)\b", " ".join(map(ast.unparse, said)))
        if rows == "tours" and self.state.maker and not typed:
            raise ImportError_(
                f"it is of all the tours that a person has by then, and {self.state.maker} makes more: test tour_category"
            )
        if rows == self.table:  # a column of the household or the person: no column of this file in it
            said = [self.written_out(test) for test in said]
        return rows, None if not said else said[0] if len(said) == 1 else ast.BoolOp(ast.And(), said)

    def _reaches(self, owner: str, key: ast.expr | None, g: "_Groups") -> str:
        """The links from a row to the one of `owner` that `key` names; none ('') for the row itself."""
        match key:
            case ast.Subscript(rows, ast.Constant(str(column))) | ast.Attribute(rows, column):
                of = self._table(rows)
            case _:
                of, column = owner if key is None else None, "index"
        mine = of == self.table
        path = "" if owner == self.table else LINKS.get(self.table, {}).get(owner)
        if of == owner and column == "index" and path is not None:
            return path  # households.index also where ActivitySim's rows are households and the model's its tours
        if mine and path and (owner, column) == ("households", "person_id"):
            self.say(
                "ActivitySim counts by household_id here, and then looks the count up by the person's id, which is another "
                "household's number. The import reads the count of the person's own household"
            )
        elif not mine or not path or OWNERS.get(column) != owner:
            raise ImportError_(f"groups by {g.by} read by {ast.unparse(key) if key is not None else 'nothing'}")
        return path

    def _count(self, owner: str, rows: str, test: ast.expr | None, path: str) -> ast.expr:
        """How many of the rows a row of `owner` has: in its own table a count, else a column of `owner` that a link gives."""
        if (owner, rows) == ("households", "tours"):  # the sum of its persons' counts
            of_person = self.state.aggregate("persons", "n", test, over="tours")
            if not path:
                return call("sum", ast.Name("members"), ast.Name(of_person))
            return _link(path, self._household_sum(of_person))
        if (child := _BACK.get((owner, rows))) is None:
            raise ImportError_(f"a count of {rows} for {owner}")
        if not path:
            return call("count", ast.Name(child), *([] if test is None else [test]))
        if self.table == "vehicles":  # named after the column that reads it
            text = f"count({child}{f', {ast.unparse(test)}' if test is not None else ''})"
            return _link(path, self.state.add(owner, self.state.target.strip("_"), text))
        prefix = "n_joint" if rows == "joint_tour_participants" else "n"
        return _link(path, self.state.aggregate(owner, prefix, test, over=child))

    def _household_sum(self, column: str) -> str:
        """The household column that adds up a count of its persons."""
        return self.state.aggregate("households", "n", ast.Name(column, ast.Load()), fn="sum")

    def visit_Subscript(self, node):
        """od_skims['DIST'] and od_skims[('SOV_TIME', 'MD')] in a prepare column: the value from the zones that
        wiring.yaml skim_ends names (a prepare column has no od pair of its own)."""
        v, key = node.value, node.slice
        if (
            isinstance(v, ast.Name)
            and isinstance(key, ast.Constant)
            and isinstance(key.value, str)
            and v.id in ("persons", "households", "land_use", "tours", "trips", "df")
        ):  # persons['age'] is persons.age
            return self.visit(ast.Attribute(v, key.value, ast.Load()))
        ends = self._skim_ends(v)
        if ends is not None:
            origin, destination = (ast.parse(e, mode="eval").body for e in ends)
            return _skim(node, origin, destination)
        return super().visit_Subscript(node)

    def _skim_ends(self, v: ast.AST) -> tuple[str, str] | None:
        """The zones a skim wrapper reads: od_skims the wiring's origin and destination, do_skims the same turned
        around, and a wrapper the wiring names (obib_skims: a tour's main leg)."""
        if not isinstance(v, ast.Name):
            return None
        if v.id in self.state.skim_pairs:
            return self.state.skim_pairs[v.id]
        if not self.state.skim_ends:
            return None
        if v.id in ("od_skims", "skims", "skim_od"):
            return self.state.skim_ends
        if v.id in ("do_skims", "skim_do"):
            return self.state.skim_ends[1], self.state.skim_ends[0]
        return None

    def written_out(self, tree: ast.expr) -> ast.expr:
        """tree with the columns this file made written out, for an expression that lives on another table."""
        defs = self.state.defs

        class Replace(ast.NodeTransformer):
            def visit_Name(self, node):
                return Replace().visit(copy.deepcopy(defs[node.id])) if node.id in defs else node

        return Replace().visit(copy.deepcopy(tree))

    def lognormal(self, node):
        """rng.lognormal_for_df(df, mu=M, sigma=S): exp(M + S z), z a standard normal drawn once per row."""
        kw = {k.arg: k.value for k in node.keywords}
        if ast.unparse(kw.get("scale", ast.Constant(False))) != "False":
            raise ImportError_("a lognormal draw with scale=, whose mu is the mean of the draws themselves")
        z = ast.Name(self.state.draw(), ast.Load())
        mu, sigma = self.visit(kw["mu"]), self.visit(kw["sigma"])
        return call("exp", ast.BinOp(mu, ast.Add(), ast.BinOp(sigma, ast.Mult(), z)))


def _positive(test: ast.expr) -> set[str]:
    """What is not missing where a test holds: x of `(x > 0) & ...`."""
    match test:
        case ast.BinOp(a, ast.BitAnd(), b):
            return _positive(a) | _positive(b)
        case ast.Compare(x, [ast.Gt()], [ast.Constant(0)]):
            return {ast.unparse(x)}
    return set()


def _zones_where(values: ast.expr) -> ast.expr | None:
    """The condition of `land_use[cond].index.values`, the zones that hold it."""
    match values:
        case ast.Attribute(ast.Attribute(ast.Subscript(ast.Name("land_use"), cond), "index"), "values"):
            return cond
    return None


def _skim(lookup: ast.Subscript | ast.Call, origin: ast.expr, destination: ast.expr) -> ast.expr:
    """skim('NAME', 'PERIOD', origin, destination): a lookup that names no period reads the model's own."""
    name, period = (*skim_of(lookup), PERIOD)[:2]
    return call("skim", ast.Constant(name), ast.Constant(period), origin, destination)


@dataclass
class _Groups:
    """x.groupby(key).size() or .sum(), or x.groupby(key)[column].sum() or .mean(), where x may be table[cond]."""

    source: ast.expr  # x
    name: str  # the table's name: persons for persons[cond] and for persons.age
    cond: ast.expr | None
    by: str  # the key column: person_id
    how: str  # size, sum or mean
    column: str | None = None
    less: int = 0  # taken off the size


def _groups(node: ast.expr) -> _Groups | None:
    column, less = None, 0
    match node:
        case ast.BinOp(size, ast.Sub(), ast.Constant(1)):
            node, less = size, 1
    match node:
        case ast.Call(ast.Attribute(ast.Subscript(groups, ast.Constant(str(name))), "sum" | "mean" as how)):
            column = name
        case ast.Call(ast.Attribute(groups, "size" | "sum" as how)):
            pass
        case _:
            return None
    match groups:
        case ast.Call(ast.Attribute(source, "groupby"), [by]) if not less or how == "size":
            pass
        case _:
            return None
    match by:
        case ast.Constant(str(key)):  # rows of a table by its column
            table, cond = (source.value, source.slice) if isinstance(source, ast.Subscript) else (source, None)
            if isinstance(table, ast.Name) and (column or how == "size"):
                return _Groups(source, table.id, cond, key, how, column, less)
        case ast.Attribute(ast.Name(table), key) if column is None:  # a value of each row by a column beside it
            return _Groups(source, table, None, key, how, None, less)
    return None


def _read_of_groups(node: ast.expr) -> tuple[_Groups, ast.expr | None, ast.expr] | None:
    """What reads a value of a group of rows, for each row of a table: groups.reindex(key), reindex(groups, key) or the
    groups by themselves, which have the rows of their own table, each with a .fillna(value). Returns the groups, the key,
    and the value where there is no group."""
    empty: ast.expr = ast.Constant(None)
    match node:
        case ast.Call(ast.Attribute(ast.Call() as inner, "fillna"), [empty]):
            node = inner
    key: ast.expr | None = None
    match node:
        case ast.Call(ast.Attribute(source, "reindex"), [key]) | ast.Call(ast.Name("reindex"), [source, key]):
            pass
        case ast.Call(ast.Name("reindex_i"), [source, key]):
            empty = ast.Constant(0)
        case _:
            source = node
    g = _groups(source)
    return None if g is None else (g, key, empty)


def _as_table(tree: ast.expr, names: Collection[str], table: str) -> ast.expr:
    """tree with each of these names (_JOINT_TOURS = tours[cond]) read as the table its rows are of."""
    tree = copy.deepcopy(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in names:
            node.id = table
    return tree


def _link(path: str, column: str) -> ast.expr:
    """A column read through a link, or a link of a link: person.household.income."""
    return ast.parse(f"{path}.{column}", mode="eval").body


class _Expanded(ast.NodeTransformer):
    """A row with each call of a function that the file gives (_PERSON_COUNT = lambda query, persons, households: ...)
    written out, and each persons.query('age > 5') as persons[persons.age > 5]."""

    def __init__(self, state: "State"):
        self.state = state

    def visit_Call(self, node):
        node = self.generic_visit(node)
        match node:
            case ast.Call(ast.Name(name), args) if name in self.state.lambdas:
                function = self.state.lambdas[name]
                names = [a.arg for a in function.args.args]
                if len(names) != len(args) or node.keywords:
                    raise ImportError_(f"{name} takes {', '.join(names)}: {ast.unparse(node)}")
                given = dict(zip(names, args, strict=True))
                return self.visit(_Filled(given).visit(copy.deepcopy(function.body)))
            case ast.Call(ast.Attribute(ast.Name(table) as rows, "query"), [query]):
                try:
                    text = self.text(query)
                except ImportError_:
                    return node  # in a function's own body, before it is called
                return ast.Subscript(rows, _Columns(table).visit(parse(str(text))), ast.Load())
        return node

    def text(self, node: ast.expr) -> Any:
        """The text of a query, or a value that goes into one: 'ptype == %s' % PTYPE_FULL."""
        match node:
            case ast.Constant(value):
                return value
            case ast.Name(name) if name in self.state.constants:
                return plain(self.state.constants[name])
            case ast.Tuple(parts):
                return tuple(map(self.text, parts))
            case ast.BinOp(ast.Constant(str(text)), ast.Mod(), values):
                return text % self.text(values)
            case ast.Call(ast.Attribute(ast.Constant(str(text)), "format"), values, []):
                return text.format(*map(self.text, values))
        raise ImportError_(f"query {ast.unparse(node)}")


class _Filled(ast.NodeTransformer):
    """A function's body with its arguments in place of the names of its parameters."""

    def __init__(self, given: dict[str, ast.expr]):
        self.given = given

    def visit_Name(self, node):
        return copy.deepcopy(self.given.get(node.id, node))


class _Columns(ast.NodeTransformer):
    """A query's condition: each name in it is a column of the table."""

    def __init__(self, table: str):
        self.table = table

    def visit_Name(self, node):
        return ast.Attribute(ast.Name(self.table, ast.Load()), node.id, ast.Load())


@dataclass
class State:
    """What the rows of one annotate file share: columns known so far, temporaries, constants."""

    constants: dict
    columns: dict[str, set[str]]  # table -> column names (own and made so far)
    renames: dict[str, dict[str, str]] = field(default_factory=dict)  # table -> {input column: its _input name}
    temps: dict[str, ast.expr] = field(default_factory=dict)
    all_defs: dict[str, dict[str, ast.expr]] = field(default_factory=dict)  # table -> the columns its files made
    defs: dict[str, ast.expr] = field(default_factory=dict)  # those of this file's table, to read inside a count
    periods: Periods = Periods()
    accessibility: set[str] = field(default_factory=set)  # the zone columns the accessibility model makes
    # targets that a python hook makes (wiring.yaml windows:) -> the expressions that say what it does
    skip: dict[str, list[str]] = field(default_factory=dict)
    choosers: str = ""  # a model's preprocessor or spec: the test that picks the model's choosers
    skim_ends: tuple[str, str] | None = None  # the zones od_skims[...] reads, as expressions: (origin, destination)
    skim_pairs: dict[str, tuple[str, str]] = field(
        default_factory=dict
    )  # a skim wrapper other than od_skims -> the zones it reads (obib_skims: a tour's main leg)
    lambdas: dict[str, ast.Lambda] = field(default_factory=dict)  # the functions that the file gives, by name
    participant_sets: set[str] = field(
        default_factory=set
    )  # _PARTICIPANTS = pd.merge(joint_tour_participants, tours...)
    subsets: dict[str, ast.expr] = field(default_factory=dict)  # _JOINT_TOURS = tours[cond]: temp -> cond on tours
    aggregates: dict[str, dict[str, str]] = field(default_factory=dict)
    taken: dict[str, dict[str, str]] = field(
        default_factory=dict
    )  # table -> {a column that another model needs: its text}
    kinds: dict[str, str] = field(default_factory=dict)  # a column's name -> what is known of its values (Translator)
    fleet: Fleet | None = None  # the vehicles, in a project that has them
    vehicle_temps: dict[str, OneVehicle] = field(default_factory=dict)  # temporaries that say something of one vehicle
    derived: dict[str, str] = field(default_factory=dict)  # the columns that the file has made so far
    # What the file has given so far -> what the table has under that name while the file runs: the column from before it,
    # which persons.x reads (ActivitySim gives the table its new columns after the last row); None: it has none
    before: dict[str, ast.expr | None] = field(default_factory=dict)
    later: dict[str, set[str]] = field(default_factory=dict)  # table -> the columns that it gets after the file starts
    again: bool = False  # a later model runs the file again, and the table has its columns by then
    sometimes: dict[str, str] = field(default_factory=dict)  # a column of the file's table -> the rows that have it
    files: dict[str, dict[str, str]] = field(default_factory=dict)  # table -> what its annotate files have made so far
    hides: bool = False  # the file's columns are a model's prepare:, where one hides the table's of the same name
    # _valid_zone = zone.fillna(the commonest zone): a zone to look a skim up with, where the zone itself is missing. It is
    # read as the zone, in np.where(zone > 0, the lookup, 0) alone: `positive` has what the tests around an expression say
    filled: dict[str, ast.expr] = field(default_factory=dict)
    positive: list[set[str]] = field(default_factory=list)
    blanks: set[str] = field(default_factory=lambda: set(MAY_BE_BLANK))  # the columns that may be a blank
    settle: bool = (
        False  # the file's columns are never a blank for a comparison with one (translate_expressions.settled)
    )
    draws: dict[str, str] = field(default_factory=dict)
    assigned: set[tuple[str, str]] = field(default_factory=set)
    implied: dict[str, dict[str, str]] = field(default_factory=dict)  # columns the expressions needed that are derived
    target: str = ""
    maker: str = ""  # a model after the file that makes more tours
    given: set[str] = field(default_factory=set)  # the table's columns that the models before the file read
    aliases: dict[tuple[str, str], str] = field(default_factory=dict)  # (table, column) that is another column as is
    open: set[str] = field(default_factory=set)  # input tables whose settings list no keep_columns: the file has more
    discovered: dict[str, list[str]] = field(default_factory=dict)  # the columns read from those: table -> names

    def has(self, table: str, name: str) -> bool:
        """Is `name` a column of the table."""
        columns = self.columns.get(table, set())
        return name in columns or identifier(name) in columns

    def discover(self, table: str, name: str) -> bool:
        """An input table the settings do not list columns for takes any column an expression reads (the data's
        own, which the run checks against the file)."""
        if self.has(table, name):
            return True
        if table in self.open and name.isidentifier() and not name.startswith("_"):
            self.columns.setdefault(table, set()).add(name)
            self.discovered.setdefault(table, []).append(name)
            return True
        return False

    def rename(self, table: str, name: str) -> str:
        """A column read before the file assigns it is the input's, renamed `<name>_input`."""
        if name in self.renames.get(table, {}) and (table, name) not in self.assigned:
            return self.renames[table][name]
        return identifier(name)

    def from_before(self, table: str, name: str) -> ast.expr:
        """The table's own column of a name that the file has given: persons.x after x = ..."""
        old = self.before[name]
        if old is None:
            raise ImportError_(
                f"{table}.{name} is the column from before this file, and there is none: a plain {name} reads what the file "
                "made"
            )
        if isinstance(old, ast.Name) and old.id == name:
            if not self.hides:
                raise ImportError_(f"{table}.{name} is read, and the project has one column of that name")
            old = self.before[name] = ast.Name(self.add(table, f"own_{name}", name), ast.Load())
        return copy.deepcopy(old)

    def of_other_row(self, table: str, column: str) -> str:
        """A name for the column that another row has under a name that the file has given: the one from before the file.
        When the file runs again it is what the file made the first time, so far: a tour of a person comes before the
        subtours that read it."""
        if not self.again:
            old = self.from_before(table, column)
            return old.id if isinstance(old, ast.Name) else self.add(table, f"own_{column}", ast.unparse(old))
        kept = f"own_{column}"
        self.implied.setdefault(table, {})[kept] = self.derived[column]
        self.columns.setdefault(table, set()).add(kept)
        self.defs[kept] = self.defs[column]
        self.defs[column] = ast.Name(kept, ast.Load())
        self.derived[column] = kept
        return kept

    def add(self, table: str, name: str, text: str) -> str:
        """Another table's column for an expression, called `name` if no other column is. Returns what it is called."""
        have, taken = self.aggregates.setdefault(table, {}), self.taken.get(table, {})
        while (
            have.get(name, text) != text
            or taken.get(name, text) != text
            or (name not in have and name in self.columns.get(table, ()))
        ):
            name += "_"
        have[name], tree = text, ast.parse(text, mode="eval").body
        note_kind(self.kinds, name, tree)
        if may_be_blank(tree, self.blanks):
            self.blanks.add(name)
        return name

    def aggregate(self, table: str, prefix: str, test: ast.AST | None, over: str = "members", fn: str = "count") -> str:
        """A column of `table` that counts its children (`over`: a household's members, a person's tours)
        for whom `test` holds (made once)."""
        text = f"{fn}({over}, {ast.unparse(test)})" if test is not None else f"{fn}({over})"
        have = self.aggregates.setdefault(table, {})
        for col, expr in have.items():
            if expr == text:
                return col
        col = f"{prefix}_{_slug(ast.unparse(test))}" if test is not None else prefix
        while col in have or self.taken.get(table, {}).get(col, text) != text:  # a shortened slug: others may share it
            col += "_"
        have[col] = text
        self.kinds[col] = NUMBER
        return col

    def count_choosers(self, test: ast.expr) -> str:
        """A households column that counts the members for whom `test` holds, of a model's file the choosers alone."""
        if self.choosers:
            test = ast.BoolOp(ast.And(), [test, ast.parse(self.choosers, mode="eval").body])
        return self.aggregate("households", "n", test)

    def draw(self) -> str:
        """A standard normal drawn once per household, named after the column that needs it."""
        name = f"{self.target}_draw"
        self.draws[name] = self.target
        return name


def _through(expr: ast.expr, col: str) -> ast.expr:
    """A column of the zone an expression gives: where(c, a, b) -> where(c, a.col, b.col)."""
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "where":
        return ast.Call(expr.func, [expr.args[0], _through(expr.args[1], col), _through(expr.args[2], col)], [])
    if ast.unparse(expr) == "person.home_zone_id":  # the person's household's zone: that is the link
        expr = ast.parse("person.household.home_zone_id", mode="eval").body
    return ast.Attribute(expr, col, ast.Load())


def _slug(text: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"\W+", "_", text)).strip("_")[:40]


def reads(tree: ast.AST | None, name: str) -> bool:
    """Does an expression read a column of its own table."""
    return tree is not None and any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(tree))


def write_out(name: str, old: ast.expr, table: str, state: State, result: Annotated) -> None:
    """The rows that read `name` before the file gives it again, with what it was then written out."""
    trees: dict[str, ast.expr | None]
    for trees in (state.temps, state.defs, state.before):  # type: ignore[assignment]
        for key, tree in trees.items():
            if key != name and tree is not None and reads(tree, name):
                trees[key] = inlined(tree, name, old)
    parents = [parent for parent, (child, _) in CHILDREN.items() if child == table]  # what they count of this table
    for texts in (result.derived, *(state.aggregates.get(parent, {}) for parent in parents)):
        for key, text in texts.items():
            if key != name and reads(whole := ast.parse(text, mode="eval").body, name):
                texts[key] = ast.unparse(inlined(whole, name, old))


def read_elsewhere(name: str, table: str, state: State) -> list[str]:
    """The columns of other tables that read this one's `name`, as the annotate files so far have made both."""
    out = []
    for other, texts in state.files.items():
        links = {path.rpartition(".")[2] for path in [LINKS.get(other, {}).get(table, "")]}
        children = {child for (_, of), child in _BACK.items() if of == table}
        for column, text in texts.items() if other != table else ():
            for node in ast.walk(ast.parse(text, mode="eval")):
                match node:
                    case ast.Attribute(link, attr) if attr == name and ast.unparse(link).split(".")[-1] in links:
                        out.append(f"{other}.{column}")
                    case ast.Call(ast.Name("count" | "sum" | "mean"), [ast.Name(child), *of]) if child in children:
                        if any(reads(part, name) for part in of):
                            out.append(f"{other}.{column}")
    return sorted(set(out))


def _given(name: str, tree: ast.expr, table: str, translator: Annotator, result: Annotated) -> ast.expr:
    """A row gives the table the column `name`: what the rows before it read under that name stays what it was. Returns
    tree, with the table's own column under another name where this one hides it."""
    state, first = translator.state, name not in translator.state.before
    if name in result.derived:
        old = ast.parse(result.derived[name], mode="eval").body
        if first and (others := read_elsewhere(name, table, state)):
            raise ImportError_(
                f"{', '.join(others)} read {name} as it is before this file, and would read this one: give it another "
                "name here and in what reads it after this file"
            )
        write_out(name, old, table, state, result)
        tree = inlined(tree, name, old)  # of a temporary that an earlier row made of it
        if first:
            state.before[name] = old
    elif first:
        there = state.has(table, name) and name not in state.later.get(table, ())
        state.before[name] = ast.Name(state.rename(table, name)) if there else translator._parent_column(name)
        if any(reads(one, name) for one in (tree, *state.temps.values(), *state.defs.values())):
            own = state.from_before(table, name)
            write_out(name, own, table, state, result)
            tree = inlined(tree, name, own)
    return tree


def translate_file(csv: str, table: str, state: State, into: Annotated | None = None) -> Annotated:
    """What the rows of one annotate CSV make of `table` (translate_rows)."""
    return translate_rows(expression_rows(csv), table, state, into)


def translate_rows(rows: list[tuple[str, str]], table: str, state: State, into: Annotated | None = None) -> Annotated:
    """What rows of (target, expression) make of `table`, in order; the columns are added to state too. into: what the
    table's files before this one gave, which this one's rows read, change and add to."""
    result = into if into is not None else Annotated()
    for temporary in [name for name in state.temps if name.startswith("_")]:
        del state.temps[temporary]  # another file's
    state.before, state.defs = {}, state.all_defs.setdefault(table, {})
    translator = Annotator(table, state)
    for target, expr in rows:
        if not expr or says(expr, state.skip.get(target, ())):
            continue
        result.rows += 1
        try:
            if target in state.skip:
                raise ImportError_(
                    f"the project makes {target} as `{state.skip[target][0]}`, and this row says otherwise"
                )
            state.target, translator.remarks = target, []
            state.derived = result.derived
            row = parse(expr, python=True)
            if isinstance(row, ast.Lambda):
                state.lambdas[target] = row
                continue
            row = _Expanded(state).visit(row)
            if (
                target.startswith("_")
                and isinstance(row, ast.Subscript)
                and isinstance(row.value, ast.Name)
                and row.value.id == "tours"
            ):  # a set of tours: what the counts of it read, on the tours' side
                state.subsets[target] = row.slice
                continue
            if target.startswith("_") and expr.startswith("pd.merge(joint_tour_participants"):
                state.participant_sets.add(target)  # the participants with their tour's columns
                continue
            match row:
                case ast.Call(ast.Attribute(zone, "fillna"), [ast.Subscript(ast.Call(ast.Attribute(_, "mode")))]):
                    state.filled[target] = zone
                    continue
            if state.fleet is not None and target.startswith("_"):
                if (one := state.fleet.one(row, state.vehicle_temps)) is not None:
                    state.vehicle_temps[target] = one
                    continue
            again = target in result.derived and not target.startswith("_")
            if again:  # x = f(x): the earlier definition is what the row reads
                state.temps[target] = ast.parse(result.derived[target], mode="eval").body
            try:
                tree = translator.read(row)
            finally:
                if again:
                    state.temps.pop(target, None)
        except UNREADABLE as exc:
            result.skipped.append((target, expr, str(exc)))
            continue
        result.remarks += [(target, remark) for remark in translator.remarks]
        if target.startswith("_"):
            state.temps[target] = tree
            continue
        tree = settled(tree, None if state.settle else state.blanks)
        if target in state.given and ast.unparse(tree) not in (target, result.derived.get(target)):
            why = f"{target} has a value before this file, and the models that run before it would read this one"
            result.skipped.append((target, expr, f"{why}: give it another name here and in the specs after it"))
            continue
        if isinstance(tree, ast.Name) and tree.id == target:
            continue  # x = df.x: the table has the column (ARC: home_zone_id = households.home_zone_id)
        try:
            tree = _given(target, tree, table, translator, result)
        except ImportError_ as exc:
            result.skipped.append((target, expr, str(exc)))
            continue
        (state.blanks.add if may_be_blank(tree, state.blanks) else state.blanks.discard)(target)
        text = ast.unparse(tree)
        if isinstance(tree, ast.Name) and tree.id.endswith("_zone_id"):
            state.aliases[(table, target)] = tree.id
        state.defs[target] = tree
        note_kind(state.kinds, target, tree)
        state.assigned.add((table, target))
        state.columns.setdefault(table, set()).add(target)
        result.derived[target] = text
    result.kinds = state.kinds
    result.aggregates, result.draws, result.implied = state.aggregates, state.draws, state.implied.get(table, {})
    return result
