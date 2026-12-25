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

from .configs import expression_rows
from .constants import plain
from .periods import Periods
from .translator import (
    UNREADABLE,
    ImportError_,
    Translator,
    call,
    identifier,
    inlined,
    isin,
    numpy_call,
    parse,
    settled,
    skim_of,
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
MAY_BE_BLANK = {ESCORT_WAY, "school_esc_outbound", "school_esc_inbound"}  # texts of some tours, compared in expressions
_BACK = {"persons": "members", "vehicles": "vehicles"}  # a table -> its rows of a household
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
        self.made = state.temps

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
            return fleet.of_row(node) or self._of_household(node)
        if (one := fleet.one(node, state.vehicle_temps)) is not None:
            text = fleet.household_column(one, state.aggregates.setdefault("vehicles", {}))
            return _link(LINKS[self.table]["households"], state.add("households", state.target.strip("_"), text))
        return fleet.lookup(self, node)

    def _of_household(self, node: ast.expr) -> ast.expr | None:
        """persons.groupby('household_id')['distance_to_work'].sum().reindex(df.household_id).fillna(0), and the .mean(),
        and df[cond].groupby('household_id').size() of this table's rows: a column of the household."""
        blank: ast.expr | None = None
        match node:
            case ast.Call(ast.Attribute(ast.Call(ast.Attribute(_, "reindex")) as inner, "fillna"), [blank]):
                node = inner
        match node:
            case ast.Call(ast.Attribute(source, "reindex"), [key]) if ast.unparse(key) == "df.household_id":
                g = _groups(source)
            case _:
                return None
        rows = {"df": self.table, "persons": "persons", "vehicles": "vehicles"}.get(g.name or "") if g else None
        if g is None or rows is None or g.by != "'household_id'" or self.state.choosers:
            return None  # a model's preprocessor has its choosers alone
        there = self._in(rows)
        test = there.visit(g.cond) if g.cond is not None else None
        value = there.column(rows, g.column) if g.column else None
        if g.how == "size":
            text = f"count({_BACK[rows]}{f', {ast.unparse(test)}' if test is not None else ''})"
        elif value is None or test is not None:
            raise ImportError_(f"{g.how} of {ast.unparse(g.source)}")
        else:
            text = f"{g.how}({_BACK[rows]}, {ast.unparse(value)})"
        name = self.state.target if g.how != "mean" else f"mean_{g.column}"
        out = _link(LINKS[self.table]["households"], self.state.add("households", name, text))
        return call("where", call("isnull", out), blank, out) if g.how == "mean" and blank is not None else out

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
    def own_column(self, name: str) -> ast.expr:
        if self.state.has(self.table, name):
            return ast.Name(self.state.rename(self.table, name), ast.Load())
        if (reach := self._parent_column(name)) is not None:  # persons_merged: the household's columns
            return reach
        if self.state.discover(self.table, name):
            return ast.Name(self.state.rename(self.table, name), ast.Load())
        raise ImportError_(f"unknown name {name}")

    def has_column(self, name: str) -> bool:
        """A column made so far or one the table reaches (not an open table's file column nothing made)."""
        return (
            name in self.made
            or name in self.constants
            or self.state.has(self.table, name)
            or self._parent_column(name) is not None
        )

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
            if table is not None:
                has = self.state.has(table, str(node.left.value))
                return ast.Constant(has != isinstance(node.ops[0], ast.NotIn))
        nxt = self.next_tour_type(node)
        if nxt is not None:
            return nxt
        return super().visit_Compare(node)

    def next_tour_type(self, node) -> ast.AST | None:
        return super().next_tour_type(node) if self.table == "tours" else None

    # ---- calls
    def _special(self, node: ast.Call) -> ast.expr | None:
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
            case ast.Call(ast.Name("reindex" | "reindex_i"), [source, key]):
                return self.reindex(source, key)
            case ast.Call(ast.Name(name)) if name in self.state.lambdas:
                return self.counted(node, name)
            case ast.Call(ast.Attribute(ast.Name("od_skims" | "skims" | "skim_od"), "reverse")) if (
                self.state.skim_ends
            ):  # od_skims.reverse(('SOV_TIME', 'MD')): the skim from the destination to the origin
                origin, destination = (ast.parse(e, mode="eval").body for e in self.state.skim_ends)
                return _skim(node, destination, origin)
            case ast.Call(ast.Attribute(owner, "lookup"), [a, b, _]) if ast.unparse(owner).endswith("skim_dict"):
                return _skim(node, self.visit(a), self.visit(b))
            case ast.Call(ast.Attribute(counts, "fillna" | "reindex")) if ".groupby(" in ast.unparse(node):
                return self.visit(counts)
            case ast.Call(ast.Attribute(ast.Call(), "sum" | "size")):
                return self.grouped(node)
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
        test = self.visit(cond)
        name = self.state.count_choosers(test)
        return ast.Compare(ast.BinOp(_link("household", name), ast.Sub(), test), [ast.Gt()], [ast.Constant(0)])

    def reindex(self, src, key):
        if self.table == "tours" and (count := self._person_participants(src)) is not None:
            return count
        if self.table in ("tours", "trips") and isinstance(src, ast.Call):
            return self.counted_for_owner(src)
        if self.table == "persons" and (count := self._household_tours(src)) is not None:
            return count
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
        link = self.state.aliases.get((owner, link), link)  # TAZ = home_zone_id: the link is the zone column
        link = _LINK_OF_KEY.get(link, link)
        if isinstance(alias := self.made.get(link), ast.Name):  # chauf_id1, a person: the link chauf1
            link = alias.id
        if table == self.table and col in self.state.derived:
            # another row's column as the file has made it so far, which has to keep a name when the file goes on
            col = self.state.keep_so_far(table, col)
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

    def _person_participants(self, src) -> ast.AST | None:
        """reindex_i(joint_tour_participants.groupby('person_id').size(), joint_tours.person_id), and the same for
        _PARTICIPANTS[cond] (participants merged with their tour): a column of the person that counts the joint
        tours they go on, as the tour's person's column."""
        sets = self.state.participant_sets
        g = _groups(src)
        if g is None or (g.how, g.by) != ("size", "'person_id'") or g.name not in {"joint_tour_participants", *sets}:
            return None
        test = None
        if g.cond is not None:  # _PARTICIPANTS.tour_type is the participant's tour's
            test = self._in("joint_tour_participants").visit(_as_table(g.cond, sets, "participants"))
        return _link("person", self.state.aggregate("persons", "n_joint", test, over="joint_tours"))

    def _household_tours(self, src) -> ast.AST | None:
        """reindex(SET[cond].groupby('household_id').size(), persons.household_id): the household's count of the
        tours of SET (a _X = tours[cond] temp) that hold cond, as a household column (the sum of its persons' counts)."""
        sets = self.state.subsets
        g = _groups(src)
        if g is None or (g.how, g.by) != ("size", "'household_id'") or g.name not in sets:
            return None
        tours = self._in("tours")
        cond = tours.visit(_as_table(sets[g.name], sets, "tours"))
        if g.cond is not None:
            cond = ast.BoolOp(ast.And(), [cond, tours.visit(_as_table(g.cond, sets, "tours"))])
        return _link("household", self._household_sum(self.state.aggregate("persons", "n", cond, over="tours")))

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

    def counted_for_owner(self, src):
        """What a tour's merged row holds of its household or person: a count of the household's persons
        (_HH_PERSON_COUNT(query, persons) by household_id) or of the person's tours (df[cond].groupby('person_id').size()),
        as a column of that household or person that the tour reads through its links."""
        f = src.func
        if isinstance(f, ast.Name) and f.id in self.state.lambdas:
            cond = self._in(self.state.lambdas[f.id]).visit(self.state.query_of(f.id, src))
            return _link("person.household", self.state.aggregate("households", "n", cond))
        g = _groups(src)
        if self.table != "tours" or g is None or g.how != "size" or g.by not in ("'person_id'", "'household_id'"):
            raise ImportError_(f"reindex of {ast.unparse(src)}")
        if g.cond is not None:  # the count is a column of the person: no preprocessor column in it
            cond = self.written_out(self.visit(g.cond))
        elif g.name == "df":
            cond = ast.Constant(True)
        else:
            raise ImportError_(f"size of {ast.unparse(g.source)}")
        col = self.state.aggregate("persons", "n", cond, over="tours")
        return _link("person", col) if g.by == "'person_id'" else _link("person.household", self._household_sum(col))

    def counted(self, node, name: str):
        """_PERSON_COUNT('16 <= age', persons, households) and _PERSON_TOUR_COUNT(query, persons, tours)."""
        child_table = self.state.lambdas[name]
        if child_table == "trips" and self.table == "tours":  # a tour's stops: its trips that match, less the one
            # that is not a stop (ARC's _STOP_COUNT: a tour with no match has none)
            cond = self._in("trips").visit(self.state.query_of(name, node))
            return call(
                "max",
                ast.BinOp(call("count", ast.Name("trips", ast.Load()), cond), ast.Sub(), ast.Constant(1)),
                ast.Constant(0),
            )
        if self.table in ("tours", "trips"):  # a household column, read through the person
            return self.counted_for_owner(node)
        cond = self._in(child_table).visit(self.state.query_of(name, node))
        return call("count", ast.Name(CHILDREN[self.table][1], ast.Load()), cond)

    def grouped(self, node):
        """x.groupby(persons.household_id).sum() or tours[cond].groupby('person_id').size()."""
        g = _groups(node)
        if g is None:
            raise ImportError_(f"call {ast.unparse(node)}")
        child = CHILDREN.get(self.table)
        if child is None:
            raise ImportError_(f"groupby from {self.table}")
        sub = self._in(child[0])
        name = ast.Name(child[1], ast.Load())
        if g.how == "sum":
            return call("sum", name, sub.visit(g.source))
        if g.cond is not None:
            return call("count", name, sub.visit(g.cond))
        if g.name == "joint_tour_participants":
            return call("count", ast.Name("joint_tours", ast.Load()))
        if g.name not in ("tours", "persons"):
            raise ImportError_(f"size of {ast.unparse(g.source)}")
        return call("count", name)

    def lognormal(self, node):
        """rng.lognormal_for_df(df, mu=M, sigma=S): exp(M + S z), z a standard normal drawn once per row."""
        kw = {k.arg: k.value for k in node.keywords}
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
    name: str | None  # the table's name, when x is a table or a table[cond]
    cond: ast.expr | None
    by: str  # the key's text: 'person_id' in its quotes, persons.household_id
    how: str  # size, sum or mean
    column: str | None = None


def _groups(node: ast.expr) -> _Groups | None:
    column = None
    match node:
        case ast.Call(ast.Attribute(ast.Subscript(groups, ast.Constant(str(name))), "sum" | "mean" as how)):
            column = name
        case ast.Call(ast.Attribute(groups, "size" | "sum" as how)):
            pass
        case _:
            return None
    match groups:
        case ast.Call(ast.Attribute(source, "groupby"), [key, *_]):
            table, cond = (source.value, source.slice) if isinstance(source, ast.Subscript) else (source, None)
            rows = table.id if isinstance(table, ast.Name) else None
            return _Groups(source, rows, cond, ast.unparse(key), how, column)
    return None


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


def _lambda_template(lam: ast.Lambda, params: list[str]) -> ast.BinOp | None:
    """The `'ptype == %s' % (ptype, activity)` of a lambda that fills its own query from its arguments."""
    for node in ast.walk(lam.body):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "query":
            q = node.args[0]
            if (
                isinstance(q, ast.BinOp)
                and isinstance(q.op, ast.Mod)
                and isinstance(q.left, ast.Constant)
                and (
                    isinstance(q.right, ast.Name)
                    and q.right.id in params
                    or isinstance(q.right, ast.Tuple)
                    and all(isinstance(e, ast.Name) and e.id in params for e in q.right.elts)
                )
            ):
                return q
    return None


def _query_text(node, state: "State") -> str:
    """The query string of _PERSON_COUNT('...') or _PERSON_TOUR_COUNT('tour_type==%s' % _Q('work'))."""
    if isinstance(node, ast.Constant):
        return str(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
        arg = node.right
        if isinstance(arg, ast.Call) and getattr(arg.func, "id", "") == "_Q" and isinstance(arg.args[0], ast.Constant):
            word = str(arg.args[0].value)
            return str(node.left.value) % f"'{word}'"
        if isinstance(arg, ast.Name) and arg.id in state.constants:  # 'ptype == %s' % PEMPLOY_FULL
            return str(node.left.value) % state.constants[arg.id]
    raise ImportError_(f"query {ast.unparse(node)}")


@dataclass
class State:
    """What the rows of one annotate file share: columns known so far, temporaries, constants."""

    constants: dict
    columns: dict[str, set[str]]  # table -> column names (own and made so far)
    renames: dict[str, dict[str, str]] = field(default_factory=dict)  # table -> {input column: its _input name}
    temps: dict[str, ast.expr] = field(default_factory=dict)
    defs: dict[str, ast.expr] = field(default_factory=dict)  # the columns this file made, to read inside a count
    periods: Periods = Periods()
    accessibility: set[str] = field(default_factory=set)  # the zone columns the accessibility model makes
    skip: set[str] = field(default_factory=set)  # targets a python hook makes (wiring.yaml windows:), not translated
    choosers: str = ""  # a model's preprocessor or spec: the test that picks the model's choosers
    skim_ends: tuple[str, str] | None = None  # the zones od_skims[...] reads, as expressions: (origin, destination)
    skim_pairs: dict[str, tuple[str, str]] = field(
        default_factory=dict
    )  # a skim wrapper other than od_skims -> the zones it reads (obib_skims: a tour's main leg)
    lambdas: dict[str, str] = field(default_factory=dict)  # lambda temp -> the child table it counts
    lambda_queries: dict[str, tuple[list[str], ast.BinOp]] = field(
        default_factory=dict
    )  # lambda -> (params, its query)
    participant_sets: set[str] = field(
        default_factory=set
    )  # _PARTICIPANTS = pd.merge(joint_tour_participants, tours...)
    subsets: dict[str, ast.expr] = field(default_factory=dict)  # _JOINT_TOURS = tours[cond]: temp -> cond on tours
    aggregates: dict[str, dict[str, str]] = field(default_factory=dict)
    taken: dict[str, dict[str, str]] = field(
        default_factory=dict
    )  # table -> {a column that another model needs: its text}
    fleet: Fleet | None = None  # the vehicles, in a project that has them
    vehicle_temps: dict[str, OneVehicle] = field(default_factory=dict)  # temporaries that say something of one vehicle
    derived: dict[str, str] = field(default_factory=dict)  # the columns that the file has made so far
    # _valid_zone = zone.fillna(the commonest zone): a zone to look a skim up with, where the zone itself is missing. It is
    # read as the zone, in np.where(zone > 0, the lookup, 0) alone: `positive` has what the tests around an expression say
    filled: dict[str, ast.expr] = field(default_factory=dict)
    positive: list[set[str]] = field(default_factory=list)
    settle: bool = False  # the file's columns are never a blank for a comparison with one (translator.settled)
    draws: dict[str, str] = field(default_factory=dict)
    assigned: set[tuple[str, str]] = field(default_factory=set)
    implied: dict[str, dict[str, str]] = field(default_factory=dict)  # columns the expressions needed that are derived
    target: str = ""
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

    def keep_so_far(self, table: str, column: str) -> str:
        """A name for what the file has made of a column so far."""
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
        have[name] = text
        return name

    def query_of(self, name: str, node: ast.Call) -> ast.expr:
        """The query a counting lambda runs for this call: its own template filled with the call's arguments
        (lambda ptype, activity, ...: persons.query('ptype == %s and ...' % (ptype, activity))), or the
        first argument when the lambda takes the query itself."""
        if name not in self.lambda_queries:
            return parse(_query_text(node.args[0], self))
        params, template = self.lambda_queries[name]
        values = {}
        for param, arg in zip(params, node.args, strict=False):
            if isinstance(arg, ast.Constant):
                values[param] = arg.value
            elif isinstance(arg, ast.Name) and arg.id in self.constants:
                values[param] = plain(self.constants[arg.id])
            else:
                values[param] = None
        left = template.left.value if isinstance(template.left, ast.Constant) else ""
        right = template.right
        names = [ast.unparse(e) for e in right.elts] if isinstance(right, ast.Tuple) else [ast.unparse(right)]
        picked = [values.get(n) for n in names]
        if any(v is None for v in picked):
            raise ImportError_(f"query of {name}({', '.join(ast.unparse(a) for a in node.args)})")
        return parse(str(left) % tuple(picked))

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


def _write_out(name: str, old: ast.expr, table: str, state: State, result: Annotated) -> None:
    """The rows that read `name` before the file gives it again, with what it was then written out."""

    def reads(tree: ast.AST) -> bool:
        return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(tree))

    for trees in (state.temps, state.defs):
        for key, tree in trees.items():
            if key != name and reads(tree):
                trees[key] = inlined(tree, name, old)
    parents = [parent for parent, (child, _) in CHILDREN.items() if child == table]  # what they count of this table
    for texts in (result.derived, *(state.aggregates.get(parent, {}) for parent in parents)):
        for key, text in texts.items():
            if key != name and reads(tree := ast.parse(text, mode="eval").body):
                texts[key] = ast.unparse(inlined(tree, name, old))


def translate_file(csv: str, table: str, state: State, into: Annotated | None = None) -> Annotated:
    """What the rows of one annotate CSV make of `table` (translate_rows)."""
    return translate_rows(expression_rows(csv), table, state, into)


def translate_rows(rows: list[tuple[str, str]], table: str, state: State, into: Annotated | None = None) -> Annotated:
    """What rows of (target, expression) make of `table`, in order; the columns are added to state too. into: what the
    table's files before this one gave, which this one's rows read, change and add to."""
    result = into if into is not None else Annotated()
    translator = Annotator(table, state)
    for target, expr in rows:
        if not expr or target in state.skip:  # skip: the python hook of the step makes it
            continue
        result.rows += 1
        try:
            state.target = target
            state.derived = result.derived
            if expr.startswith("lambda"):
                lam = ast.parse(expr, mode="eval").body
                args = [a.arg for a in lam.args.args] if isinstance(lam, ast.Lambda) else []
                template = _lambda_template(lam, args) if isinstance(lam, ast.Lambda) else None
                if template is not None:
                    state.lambda_queries[target] = (args, template)
                if target.startswith("_PERSON_COUNT") or ("persons" in args and "households" in args):
                    state.lambdas[target] = "persons"
                elif (
                    "trips" in args and "tours" in args
                ):  # lambda exp, trips, tours: trips.query(exp).groupby('tour_id')
                    state.lambdas[target] = "trips"
                elif "tours" in args:
                    state.lambdas[target] = "tours"
                elif "persons" in args:  # lambda exp, persons: persons.query(exp).groupby('household_id').size()
                    state.lambdas[target] = "persons"
                continue
            row = ast.parse(expr.replace("\n", " "), mode="eval").body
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
                tree = translator.visit(row)
            finally:
                if again:
                    state.temps.pop(target, None)
        except UNREADABLE as exc:
            result.skipped.append((target, expr, str(exc)))
            continue
        if target.startswith("_"):
            state.temps[target] = tree
            continue
        if again:  # the rows so far read the earlier definition
            _write_out(target, ast.parse(result.derived[target], mode="eval").body, table, state, result)
        if state.settle or any(isinstance(n, ast.Name) and n.id in MAY_BE_BLANK for n in ast.walk(tree)):
            tree = settled(tree)
        text = ast.unparse(tree)
        if isinstance(tree, ast.Name) and tree.id.endswith("_zone_id"):
            state.aliases[(table, target)] = tree.id
        if isinstance(tree, ast.Name) and tree.id == target:
            continue  # x = df.x: the table has the column (ARC: home_zone_id = households.home_zone_id)
        state.defs[target] = tree
        state.assigned.add((table, target))
        state.columns.setdefault(table, set()).add(target)
        result.derived[target] = text
    result.aggregates, result.draws, result.implied = state.aggregates, state.draws, state.implied.get(table, {})
    return result
