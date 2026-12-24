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
from dataclasses import dataclass, field

import polars as pl

from . import spec as imp
from .constants import NamedTable, plain

CHILDREN = {"households": ("persons", "members"), "persons": ("tours", "tours")}  # table -> (child table, name)
PARENTS = {  # (table, parent table) -> the link that reaches the parent
    ("persons", "households"): "household",
    ("households", "zones"): "home_zone_id",
    ("persons", "zones"): "home_zone_id",
    ("tours", "persons"): "person",
    ("tours", "households"): "person.household",
    ("tours", "zones"): "destination",
    ("trips", "tours"): "tour",
    ("trips", "persons"): "person",
    ("trips", "households"): "person.household",
    ("joint_tour_participants", "persons"): "person",  # ActivitySim's `participants`: persons merged with the tour
    ("joint_tour_participants", "tours"): "tour",
    ("joint_tour_participants", "households"): "person.household",
}
ASIM_TABLE = {"land_use": "zones"}
TOUR_ALIASES = (
    "joint_tours",
    "non_mandatory_tours",
    "mandatory_tours",
    "atwork_subtours",
)  # the tours a model's chooser is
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


class _Annot(imp._Translate):
    """Translates one expression in the context of one table."""

    BLANK = ast.Constant(None)

    def __init__(self, table: str, state: "State", flags=None):
        super().__init__(state.constants, {}, {}, "", flags or {}, set())
        self.table, self.state = table, state

    # ---- names
    def _data(self, name: str, column: bool = False) -> ast.AST:
        if name in self.state.temps:
            return copy.deepcopy(self.state.temps[name])
        if not column and name in self.state.constants:
            v = self.state.constants[name]
            if isinstance(v, (list, tuple)):
                return ast.List([ast.Constant(x) for x in v], ast.Load())
            if isinstance(v, dict):
                raise imp.ImportError_(f"constant {name} is a mapping")
            if isinstance(v, imp.Named):
                return self._named(v)
            return ast.Constant(v)
        if self.state.has(self.table, name):
            return ast.Name(self.state.rename(self.table, name), ast.Load())
        if (reach := self._parent_column(name)) is not None:  # persons_merged: the household's columns
            return reach
        if self.state.discover(self.table, name):
            return ast.Name(self.state.rename(self.table, name), ast.Load())
        raise imp.ImportError_(f"unknown name {name}")

    def visit_Name(self, node):
        if node.id in ("True", "False"):
            return ast.Constant(node.id == "True")
        if node.id in ("df", "np", "pd", "persons", "households", "land_use", "tours"):
            raise imp.ImportError_(f"bare {node.id}")
        return self._data(node.id)

    def _has(self, name: str) -> bool:
        """A column made so far or one the table reaches (not an open table's file column nothing made)."""
        s = self.state
        return (
            name in s.temps or name in s.constants or s.has(self.table, name) or self._parent_column(name) is not None
        )

    def _table(self, node) -> str | None:
        if isinstance(node, ast.Name) and node.id in ("persons", "households", "land_use", "tours", "trips"):
            return ASIM_TABLE.get(node.id, node.id)
        if isinstance(node, ast.Name) and node.id == "participants":  # joint_tour_participation's chooser table
            return "joint_tour_participants"
        if isinstance(node, ast.Name) and (node.id == "df" or (node.id == "alt_tdd" and self.table == "tdd_alts")):
            return self.table  # the chooser table of a model's preprocessor (ARC names the alternatives alt_tdd)
        if isinstance(node, ast.Name) and node.id in TOUR_ALIASES and self.table == "tours":
            return "tours"
        if isinstance(node, ast.Name) and node.id == "accessibility":
            return "zones"
        return None

    def visit_Attribute(self, node):
        table = self._table(node.value)
        if table is not None:
            return self.column(table, node.attr)
        if isinstance(node.value, ast.Name) and node.value.id == "np":
            if node.attr in ("inf", "nan"):
                return ast.Constant(float("inf") if node.attr == "inf" else None)
            if node.attr == "pi":
                return ast.Constant(3.141592653589793)
        return super().visit_Attribute(node)

    def column(self, table: str, name: str) -> ast.AST:
        """`table.name` as written from this translator's table."""
        if name == "origin" and table == "tours" == self.table and self.state.skim_ends:  # a tour's start zone
            return ast.parse(self.state.skim_ends[0], mode="eval").body
        if name == "destination" and table == "tours" == self.table:  # a link, not a column
            return ast.Name("destination", ast.Load())
        if table == self.table:
            if name in self.state.temps:
                return copy.deepcopy(self.state.temps[name])
            if name == "home_zone_id" and table == "persons" and name not in self.state.columns.get(table, set()):
                self.state.implied.setdefault(table, {})[name] = "household.home_zone_id"
                self.state.columns.setdefault(table, set()).add(name)
            if not self.state.has(table, name):
                if (
                    reach := self._parent_column(name)
                ) is not None:  # tours_merged: the person's and household's columns
                    return reach
                if not self.state.discover(table, name):
                    raise imp.ImportError_(f"unknown column {table}.{name}")
            if table == "tours" and name == "composition":  # empty on tours that are not joint, as ActivitySim has it
                return ast.parse("where(tour_category == 'joint', composition, '')", mode="eval").body
            return ast.Name(self.state.rename(table, name), ast.Load())
        link = PARENTS.get((self.table, table))
        if link is None:
            raise imp.ImportError_(f"{table}.{name} from {self.table}")
        if not self.state.discover(table, name):
            raise imp.ImportError_(f"unknown column {table}.{name}")
        owner: ast.expr = ast.Name(link.split(".")[0], ast.Load())
        for part in link.split(".")[1:]:  # a link of a link: person.household
            owner = ast.Attribute(owner, part, ast.Load())
        return ast.Attribute(owner, self.state.rename(table, name), ast.Load())

    def _parent_column(self, name: str) -> ast.AST | None:
        """A column of a table this one links to (a tour's person, the person's household), as ActivitySim's
        merged choosers (tours_merged) hold it: person.age, person.household.auto_ownership."""
        if name in self.state.accessibility and self.table in ("tours", "trips"):  # the person's home zone's
            return ast.parse(f"person.household.home_zone_id.{name}", mode="eval").body
        for (child, parent), link in PARENTS.items():
            if child == self.table and parent != "zones" and name in self.state.columns.get(parent, set()):
                owner: ast.expr = ast.Name(link.split(".")[0], ast.Load())
                for part in link.split(".")[1:]:
                    owner = ast.Attribute(owner, part, ast.Load())
                return ast.Attribute(owner, self.state.rename(parent, name), ast.Load())
        return None

    def _in(self, table: str) -> "_Annot":
        return _Annot(table, self.state, self.flags)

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
                has = node.left.value in self.state.columns.get(table, set())
                return ast.Constant(has != isinstance(node.ops[0], ast.NotIn))
        nxt = self._next_tour_type(node)
        if nxt is not None:
            return nxt
        return super().visit_Compare(node)

    def _next_tour_type(self, node) -> ast.AST | None:
        return super()._next_tour_type(node) if self.table == "tours" else None

    # ---- calls
    def visit_Call(self, node):
        f = node.func
        text = ast.unparse(node)
        if isinstance(f, ast.Attribute) and f.attr == "astype":
            return imp._as_type(self.visit(f.value), node)
        if isinstance(f, ast.Attribute) and f.attr == "isin" and self._zones_where(node.args[0]) is not None:
            return self.in_zones(f.value, self._zones_where(node.args[0]))
        if isinstance(f, ast.Name) and f.id == "other_than":
            return self.other_than(node)
        if isinstance(f, ast.Name) and f.id in ("reindex", "reindex_i"):
            return self.reindex(node)
        if isinstance(f, ast.Name) and f.id == "setting":
            return super().visit_Call(node)
        if (
            isinstance(f, ast.Attribute)
            and f.attr == "reverse"
            and isinstance(f.value, ast.Name)
            and f.value.id in ("od_skims", "skims", "skim_od")
            and self.state.skim_ends
        ):  # od_skims.reverse(('SOV_TIME', 'MD')): the skim from the destination to the origin
            name, period = (
                (e.value for e in node.args[0].elts)
                if isinstance(node.args[0], ast.Tuple)
                else (node.args[0].value, PERIOD)
            )
            origin, destination = (ast.parse(e, mode="eval").body for e in self.state.skim_ends)
            return imp._call("skim", ast.Constant(name), ast.Constant(period), destination, origin)
        if isinstance(f, ast.Name) and f.id in self.state.lambdas:
            return self.counted(node, f.id)
        if isinstance(f, ast.Attribute) and f.attr == "lookup" and ast.unparse(f.value).endswith("skim_dict"):
            return self.skim(node)
        if isinstance(f, ast.Attribute) and f.attr in ("fillna",) and ".groupby(" in text:
            return self.visit(f.value)
        if isinstance(f, ast.Attribute) and f.attr == "reindex" and ".groupby(" in text:
            return self.visit(f.value)
        if isinstance(f, ast.Attribute) and f.attr in ("sum", "size") and isinstance(f.value, ast.Call):
            return self.grouped(node)
        if isinstance(f, ast.Attribute) and f.attr == "lognormal_for_df":
            return self.lognormal(node)
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "pd" and f.attr == "cut":
            return self.cut(node)
        if isinstance(f, ast.Attribute) and f.attr == "skim_time_period_label":
            return self.period_label(node)
        if isinstance(f, ast.Attribute) and f.attr == "map":
            return self.mapped(node)
        if isinstance(f, ast.Attribute) and f.attr == "where" and len(node.args) == 2:
            # series.where(cond, other): the series where cond holds, other elsewhere
            return imp._call("where", self.visit(node.args[0]), self.visit(f.value), self.visit(node.args[1]))
        if (
            isinstance(f, ast.Attribute)
            and isinstance(f.value, ast.Name)
            and f.value.id == "np"
            and f.attr in ("zeros", "ones")
            and node.args
            and ast.unparse(node.args[0]).startswith("len(")
        ):  # np.zeros(len(persons)): a column of one value, which the rows after it overlay with np.where
            return ast.Constant(0 if f.attr == "zeros" else 1)
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "np":
            if (
                f.attr in ("log1p", "log10", "fmin", "fmax", "int8", "int16", "int32", "int64", "float32", "float64")
                or f.attr in imp.NP_FUNCS
            ):
                return super().visit_Call(node)
            raise imp.ImportError_(f"np.{f.attr}")
        return super().visit_Call(node)

    @staticmethod
    def _zones_where(arg) -> ast.AST | None:
        """The condition of `land_use[cond].index.values`, the zones that hold it."""
        if (
            isinstance(arg, ast.Attribute)
            and arg.attr == "values"
            and isinstance(arg.value, ast.Attribute)
            and arg.value.attr == "index"
            and isinstance(arg.value.value, ast.Subscript)
            and isinstance(arg.value.value.value, ast.Name)
            and arg.value.value.value.id == "land_use"
        ):
            return arg.value.value.slice
        return None

    def in_zones(self, key, cond):
        """zone_column.isin(land_use[cond].index.values): whether the zone the column links to holds cond, read as
        a column of the zones the condition makes (made once)."""
        test = ast.unparse(self._in("zones").visit(cond))
        name = f"is_{_slug(test)}".lower()
        self.state.aggregates.setdefault("zones", {})[name] = test
        self.state.columns.setdefault("zones", set()).add(name)
        link = self.visit(key)
        if not isinstance(link, ast.Name):
            raise imp.ImportError_(f"isin of zones read by {ast.unparse(key)}")
        return ast.Attribute(link, name, ast.Load())

    def other_than(self, node):
        """other_than(persons.household_id, cond): is there another person in the household for whom cond holds."""
        key, cond = node.args
        if ast.unparse(key) not in ("persons.household_id", "df.household_id") or self.table != "persons":
            raise imp.ImportError_(f"other_than over {ast.unparse(key)}")
        test = self.visit(cond)
        name = self.state.aggregate("households", "n", test)
        parent = ast.Attribute(ast.Name("household", ast.Load()), name, ast.Load())
        return ast.Compare(ast.BinOp(parent, ast.Sub(), test), [ast.Gt()], [ast.Constant(0)])

    def reindex(self, node):
        src, key = node.args
        if self.table == "tours" and isinstance(src, ast.Call) and self._person_participants(src) is not None:
            return self._person_participants(src)
        if self.table in ("tours", "trips") and isinstance(src, ast.Call):
            return self.counted_for_owner(src)
        if self.table == "persons" and isinstance(src, ast.Call) and self._household_tours(src) is not None:
            return self._household_tours(src)
        if not isinstance(src, ast.Attribute):
            raise imp.ImportError_(f"reindex of {ast.unparse(src)}")
        table, col = self._table(src.value), src.attr
        if table == "tours" and col == "origin" and self.table == "trips" and self.state.skim_ends:
            return ast.parse(self.state.skim_ends[0], mode="eval").body  # where the tour starts: the wiring's origin
        if table is None or not isinstance(key, ast.Attribute):
            raise imp.ImportError_(f"reindex({ast.unparse(src)}, {ast.unparse(key)})")
        owner, link = self._table(key.value), key.attr
        if owner != self.table:
            raise imp.ImportError_(f"reindex key {ast.unparse(key)} is not this table's")
        link = self.state.aliases.get((owner, link), link)  # TAZ = home_zone_id: the link is the zone column
        link = {"household_id": "household", "person_id": "person", "tour_id": "tour"}.get(
            link, link
        )  # the link a key column names
        if (
            link == "origin" and self.table == "tours" and self.state.skim_ends
        ):  # the wiring's origin: a column of its zone
            col = self.state.rename(table, col)
            return ast.fix_missing_locations(_through(ast.parse(self.state.skim_ends[0], mode="eval").body, col))
        if not self.state.discover(table, col) and not (
            isinstance(src.value, ast.Name) and src.value.id == "accessibility" and col in self.state.accessibility
        ):
            raise imp.ImportError_(f"unknown column {table}.{col}")
        return ast.Attribute(ast.Name(link, ast.Load()), self.state.rename(table, col), ast.Load())

    def _person_participants(self, src) -> ast.AST | None:
        """reindex_i(joint_tour_participants.groupby('person_id').size(), joint_tours.person_id), and the same for
        _PARTICIPANTS[cond] (participants merged with their tour): a column of the person that counts the joint
        tours they go on, as the tour's person's column."""
        f = src.func
        if not (
            isinstance(f, ast.Attribute)
            and f.attr == "size"
            and isinstance(f.value, ast.Call)
            and isinstance(f.value.func, ast.Attribute)
            and f.value.func.attr == "groupby"
            and ast.unparse(f.value.args[0]) == "'person_id'"
        ):
            return None
        source = f.value.func.value
        cond = None
        if isinstance(source, ast.Subscript):
            cond, source = source.slice, source.value
        if not (
            isinstance(source, ast.Name)
            and (source.id == "joint_tour_participants" or source.id in self.state.participant_sets)
        ):
            return None

        class Plain(ast.NodeTransformer):  # _PARTICIPANTS.tour_type is the participant's tour's
            def visit_Name(self, node):
                return ast.Name("participants", ast.Load()) if node.id in self.names else node

            names = set(self.state.participant_sets)

        test = (
            self._in("joint_tour_participants").visit(Plain().visit(copy.deepcopy(cond))) if cond is not None else None
        )
        col = self.state.aggregate("persons", "n_joint", test, over="joint_tours")
        return ast.Attribute(ast.Name("person", ast.Load()), col, ast.Load())

    def _household_tours(self, src) -> ast.AST | None:
        """reindex(SET[cond].groupby('household_id').size(), persons.household_id): the household's count of the
        tours of SET (a _X = tours[cond] temp) that hold cond, as a household column (the sum of its persons' counts)."""
        f = src.func
        if not (
            isinstance(f, ast.Attribute)
            and f.attr == "size"
            and isinstance(f.value, ast.Call)
            and isinstance(f.value.func, ast.Attribute)
            and f.value.func.attr == "groupby"
            and ast.unparse(f.value.args[0]) == "'household_id'"
        ):
            return None
        source = f.value.func.value
        conds: list[ast.expr] = []
        if isinstance(source, ast.Subscript):
            conds.append(source.slice)
            source = source.value
        if not (isinstance(source, ast.Name) and source.id in self.state.subsets):
            return None
        conds.insert(0, self.state.subsets[source.id])

        class Plain(ast.NodeTransformer):  # SET.tour_type is tours.tour_type
            def visit_Name(self, node):
                return ast.Name("tours", ast.Load()) if node.id in self.names else node

            names = set(self.state.subsets)

        tours = self._in("tours")
        parts = [tours.visit(Plain().visit(copy.deepcopy(c))) for c in conds]
        cond = parts[0]
        for more in parts[1:]:
            cond = ast.BoolOp(ast.And(), [cond, more])
        col = self.state.aggregate("persons", "n", cond, over="tours")
        total = self.state.aggregate("households", "n", ast.Name(col, ast.Load()), fn="sum")
        return ast.Attribute(ast.Name("household", ast.Load()), total, ast.Load())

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
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                name, period = key.value, PERIOD
            elif (
                isinstance(key, ast.Tuple) and len(key.elts) == 2 and all(isinstance(e, ast.Constant) for e in key.elts)
            ):
                name, period = (e.value for e in key.elts)
            else:
                return super().visit_Subscript(node)
            origin, destination = (ast.parse(e, mode="eval").body for e in ends)
            return imp._call("skim", ast.Constant(name), ast.Constant(period), origin, destination)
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

    def _inline(self, tree: ast.AST) -> ast.AST:
        """tree with the columns this file made written out, for an expression that lives on another table."""
        defs = self.state.defs

        class Replace(ast.NodeTransformer):
            def visit_Name(self, node):
                return Replace().visit(copy.deepcopy(defs[node.id])) if node.id in defs else node

        return ast.fix_missing_locations(Replace().visit(copy.deepcopy(tree)))

    def period_label(self, node):
        """network_los.skim_time_period_label(hour): the period an hour ends in (3 < hour <= 5 is EA)."""
        if not self.state.periods:
            raise imp.ImportError_("network_los.yaml has no skim_time_periods")
        hour = self.visit(node.args[0])
        text = ast.unparse(hour)
        pairs = [(hi, repr(label)) for hi, label in self.state.periods]
        expr = pairs[-1][1]
        for hi, label in reversed(pairs[:-1]):
            expr = f"where({text} <= {hi}, {label}, {expr})"
        return ast.parse(expr, mode="eval").body

    def counted_for_owner(self, src):
        """What a tour's merged row holds of its household or person: a count of the household's persons
        (_HH_PERSON_COUNT(query, persons) by household_id) or of the person's tours (df[cond].groupby('person_id').size()),
        as a column of that household or person that the tour reads through its links."""
        f = src.func
        if isinstance(f, ast.Name) and f.id in self.state.lambdas:
            cond = self._in(self.state.lambdas[f.id]).visit(ast.parse(self.state.query_of(f.id, src), mode="eval").body)
            col = self.state.aggregate("households", "n", cond)
            return ast.Attribute(
                ast.Attribute(ast.Name("person", ast.Load()), "household", ast.Load()), col, ast.Load()
            )
        if (
            self.table == "tours"
            and isinstance(f, ast.Attribute)
            and f.attr == "size"
            and isinstance(f.value, ast.Call)
            and isinstance(f.value.func, ast.Attribute)
            and f.value.func.attr == "groupby"
            and ast.unparse(f.value.args[0]) in ("'person_id'", "'household_id'")
        ):
            by_household = ast.unparse(f.value.args[0]) == "'household_id'"
            source = f.value.func.value
            if isinstance(source, ast.Subscript):  # the count is a column of the person: no preprocessor column in it
                cond = self._inline(self.visit(source.slice))
                col = self.state.aggregate("persons", "n", cond, over="tours")
            elif isinstance(source, ast.Name) and source.id == "df":
                col = self.state.aggregate("persons", "n", ast.Constant(True), over="tours")
            else:
                raise imp.ImportError_(f"size of {ast.unparse(source)}")
            if by_household:  # a household's tours: the sum of its persons' counts
                total = self.state.aggregate("households", "n", ast.Name(col, ast.Load()), fn="sum")
                return ast.parse(f"person.household.{total}", mode="eval").body
            return ast.Attribute(ast.Name("person", ast.Load()), col, ast.Load())
        raise imp.ImportError_(f"reindex of {ast.unparse(src)}")

    def counted(self, node, name: str):
        """_PERSON_COUNT('16 <= age', persons, households) and _PERSON_TOUR_COUNT(query, persons, tours)."""
        child_table = self.state.lambdas[name]
        if child_table == "trips" and self.table == "tours":  # a tour's stops: its trips that match, less the one
            # that is not a stop (ARC's _STOP_COUNT: a tour with no match has none)
            cond = self._in("trips").visit(ast.parse(self.state.query_of(name, node), mode="eval").body)
            return imp._call(
                "max",
                ast.BinOp(imp._call("count", ast.Name("trips", ast.Load()), cond), ast.Sub(), ast.Constant(1)),
                ast.Constant(0),
            )
        if self.table in ("tours", "trips"):  # a household column, read through the person
            return self.counted_for_owner(node)
        text = self.state.query_of(name, node)
        sub = self._in(child_table)
        cond = sub.visit(ast.parse(text, mode="eval").body)
        return imp._call("count", ast.Name(CHILDREN[self.table][1], ast.Load()), cond)

    def grouped(self, node):
        """x.groupby(persons.household_id).sum() or tours[cond].groupby('person_id').size()."""
        f = node.func
        by = f.value
        if not (isinstance(by, ast.Call) and isinstance(by.func, ast.Attribute) and by.func.attr == "groupby"):
            raise imp.ImportError_(f"call {ast.unparse(node)}")
        child = CHILDREN.get(self.table)
        if child is None:
            raise imp.ImportError_(f"groupby from {self.table}")
        sub = self._in(child[0])
        source = by.func.value
        name = ast.Name(child[1], ast.Load())
        if (
            f.attr == "size"
            and isinstance(source_name(by.func.value), str)
            and source_name(by.func.value) == "joint_tour_participants"
        ):
            return imp._call("count", ast.Name("joint_tours", ast.Load()))
        if f.attr == "size":
            cond = None
            if isinstance(source, ast.Subscript):  # tours[cond]
                cond = sub.visit(source.slice)
            elif not (isinstance(source, ast.Name) and source.id in ("tours", "persons")):
                raise imp.ImportError_(f"size of {ast.unparse(source)}")
            return imp._call("count", name, cond) if cond is not None else imp._call("count", name)
        return imp._call("sum", name, sub.visit(source))

    def skim(self, node):
        a, b, which = node.args
        o, d = self.visit(a), self.visit(b)
        if isinstance(which, ast.Tuple):
            skim, period = (ast.Constant(e.value) for e in which.elts)
        else:
            skim, period = ast.Constant(which.value), ast.Constant(PERIOD)
        return imp._call("skim", skim, period, o, d)

    def lognormal(self, node):
        """rng.lognormal_for_df(df, mu=M, sigma=S): exp(M + S z), z a standard normal drawn once per row."""
        kw = {k.arg: k.value for k in node.keywords}
        stream = self.state.draw()
        mu, sigma = self.visit(kw["mu"]), self.visit(kw["sigma"])
        z = ast.Name(stream, ast.Load())
        return imp._call("exp", ast.BinOp(mu, ast.Add(), ast.BinOp(sigma, ast.Mult(), z)))

    def cut(self, node):
        kw = {k.arg: k.value for k in node.keywords}
        bins = [_value(b, self.state) for b in kw["bins"].elts]
        labels = [_value(b, self.state) for b in kw["labels"].elts]
        x = self.visit(node.args[0])
        return imp._cut(x, bins, labels, kw)

    def mapped(self, node):
        """x.map({k: v for k, v in setting('name').items()}) or x.map(CONSTANT)."""
        arg = node.args[0]
        mapping = None
        if isinstance(arg, ast.DictComp):
            it = arg.generators[0].iter  # setting('name').items() or NAME.items()
            inner = it.func.value
            if isinstance(inner, ast.Call) and getattr(inner.func, "id", "") == "setting":
                mapping = self.state.constants.get(f"setting:{inner.args[0].value}")
            elif isinstance(inner, ast.Name):
                mapping = self.state.constants.get(inner.id)
        elif isinstance(arg, ast.Name):
            mapping = self.state.constants.get(arg.id)
        if not isinstance(mapping, dict):
            raise imp.ImportError_(f"map over {ast.unparse(arg)}")
        x = self.visit(node.func.value)
        if isinstance(mapping, NamedTable) and (found := self._lookup(mapping, x)) is not None:
            return found
        return imp._mapped(x, mapping, self.BLANK)


def source_name(node) -> str | None:
    return node.id if isinstance(node, ast.Name) else None


def _value(node, state: "State"):
    """A literal (numbers, np.inf, constants by name) as a Python value."""
    if isinstance(node, ast.Name):
        return plain(state.constants[node.id])
    text = ast.unparse(node).replace("np.inf", "1e300")
    return ast.literal_eval(text)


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
    raise imp.ImportError_(f"query {ast.unparse(node)}")


@dataclass
class State:
    """What the rows of one annotate file share: columns known so far, temporaries, constants."""

    constants: dict
    columns: dict[str, set[str]]  # table -> column names (own and made so far)
    renames: dict[str, dict[str, str]] = field(default_factory=dict)  # table -> {input column: its _input name}
    temps: dict[str, ast.AST] = field(default_factory=dict)
    defs: dict[str, ast.AST] = field(default_factory=dict)  # the columns this file made, to read inside a count
    periods: list[tuple[int, str]] = field(default_factory=list)  # network_los skim periods: (last hour, label)
    accessibility: set[str] = field(default_factory=set)  # the zone columns the accessibility model makes
    skip: set[str] = field(default_factory=set)  # targets a python hook makes (wiring.yaml windows:), not translated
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
    draws: dict[str, str] = field(default_factory=dict)
    assigned: set[tuple[str, str]] = field(default_factory=set)
    implied: dict[str, dict[str, str]] = field(default_factory=dict)  # columns the expressions needed that are derived
    target: str = ""
    aliases: dict[tuple[str, str], str] = field(default_factory=dict)  # (table, column) that is another column as is
    open: set[str] = field(default_factory=set)  # input tables whose settings list no keep_columns: the file has more
    discovered: dict[str, list[str]] = field(default_factory=dict)  # the columns read from those: table -> names

    def has(self, table: str, name: str) -> bool:
        """Is `name` a column of the table."""
        return name in self.columns.get(table, set())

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
        return name

    def query_of(self, name: str, call: ast.Call) -> str:
        """The query a counting lambda runs for this call: its own template filled with the call's arguments
        (lambda ptype, activity, ...: persons.query('ptype == %s and ...' % (ptype, activity))), or the
        first argument when the lambda takes the query itself."""
        if name not in self.lambda_queries:
            return imp._pandas_precedence(_query_text(call.args[0], self))  # a query is pandas.eval's
        params, template = self.lambda_queries[name]
        values = {}
        for param, arg in zip(params, call.args, strict=False):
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
            raise imp.ImportError_(f"query of {name}({', '.join(ast.unparse(a) for a in call.args)})")
        return imp._pandas_precedence(str(left) % tuple(picked))

    def aggregate(self, table: str, prefix: str, test: ast.AST | None, over: str = "members", fn: str = "count") -> str:
        """A column of `table` that counts its children (`over`: a household's members, a person's tours)
        for whom `test` holds (made once)."""
        text = f"{fn}({over}, {ast.unparse(test)})" if test is not None else f"{fn}({over})"
        have = self.aggregates.setdefault(table, {})
        for col, expr in have.items():
            if expr == text:
                return col
        col = f"{prefix}_{_slug(ast.unparse(test))}" if test is not None else prefix
        while col in have:  # the name is a shortened slug: another condition may share it
            col += "_"
        have[col] = text
        return col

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


def _write_out(name: str, old: ast.AST, table: str, state: State, result: Annotated) -> None:
    """The rows that read `name` before the file gives it again, with what it was then written out."""

    def reads(tree: ast.AST) -> bool:
        return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(tree))

    for trees in (state.temps, state.defs):
        for key, tree in trees.items():
            if key != name and reads(tree):
                trees[key] = imp.inlined(copy.deepcopy(tree), name, old)
    parents = [parent for parent, (child, _) in CHILDREN.items() if child == table]  # what they count of this table
    for texts in (result.derived, *(state.aggregates.get(parent, {}) for parent in parents)):
        for key, text in texts.items():
            if key != name and reads(tree := ast.parse(text, mode="eval").body):
                texts[key] = ast.unparse(imp.inlined(tree, name, old))


def translate_file(csv: str, table: str, state: State, into: Annotated | None = None) -> Annotated:
    """What the rows of one annotate CSV make of `table`, in order; the columns are added to state too. into: what the
    table's files before this one gave, which this one's rows read, change and add to."""
    result = into if into is not None else Annotated()
    df = pl.read_csv(csv, infer_schema=False, comment_prefix=None, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    for r in df.iter_rows(named=True):
        desc = (r.get("Description") or "").strip()
        target = "_".join((r.get("Target") or "").split())  # a label may have spaces (ARC: "home is urban")
        expr = (r.get("Expression") or "").strip()
        if desc.startswith("#") or not target or not expr:
            continue
        if target in state.skip:  # the python hook of the step makes it
            continue
        result.rows += 1
        try:
            state.target = target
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
            subset = ast.parse(expr.replace("\n", " "), mode="eval").body
            if (
                target.startswith("_")
                and isinstance(subset, ast.Subscript)
                and isinstance(subset.value, ast.Name)
                and subset.value.id == "tours"
            ):  # a set of tours: what the counts of it read, on the tours' side
                state.subsets[target] = subset.slice
                continue
            if target.startswith("_") and expr.startswith("pd.merge(joint_tour_participants"):
                state.participant_sets.add(target)  # the participants with their tour's columns
                continue
            again = target in result.derived and not target.startswith("_")
            if again:  # x = f(x): the earlier definition is what the row reads
                state.temps[target] = ast.parse(result.derived[target], mode="eval").body
            try:
                tree = _Annot(table, state).visit(ast.parse(expr.replace("\n", " "), mode="eval").body)
            finally:
                if again:
                    state.temps.pop(target, None)
            tree = ast.fix_missing_locations(tree)
        except imp.UNREADABLE as exc:
            result.skipped.append((target, expr, str(exc)))
            continue
        if target.startswith("_"):
            state.temps[target] = tree
            continue
        if again:  # the rows so far read the earlier definition
            _write_out(target, ast.parse(result.derived[target], mode="eval").body, table, state, result)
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
