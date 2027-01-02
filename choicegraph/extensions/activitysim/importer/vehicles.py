"""A household's vehicles in ActivitySim's expressions, and the choice of their types.

ActivitySim keeps a vehicle's type as one text, such as Car_3_Gas: the columns of vehicle_type_choice's
combinatorial_alts, joined by `_`. Its expressions take the text apart, or look up what the data says of that type.
choicegraph's vehicles have the columns themselves, so:

    df['already_owned_veh'].str.contains('Van', na=False)       body_type == 'Van'
    df['already_owned_veh'].str.len() > 0                       body_type != ''   (a type has been chosen)
    df.veh_num2.astype(str).str.split('_').str[1].fillna(0)     the age of the household's vehicle 2, 0 without one
    reindex(vehicles.groupby('vehicle_type')['Range'].mean(), df.veh_num2)                its Range
    reindex(vehicles.groupby('vehicle_type')['MPG'].mean(), df.vehicle_occup_1)           vehicle_occup_1_MPG

The last is a column that the step vehicle_allocation keeps of the vehicle it chooses (its with: keep:).
"""

from __future__ import annotations

import ast
import copy
import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import polars as pl

from .configs import Configs, read_numbers
from .translate_expressions import ImportError_, call, identifier, parse

if TYPE_CHECKING:
    from .annotate import Annotator

NOTHING = ast.Constant(None)


@dataclass
class OneVehicle:
    """What an expression says of the household's vehicle of one number."""

    number: int
    column: str | None = None  # the vehicles column it reads; None: the whole text
    codes: dict | None = None  # the number that stands for each value of the column
    missing: ast.expr | None = None  # the value for a household with fewer vehicles; None: a blank

    def told(self, **more: Any) -> OneVehicle:
        """What an expression says of it that does one thing more to the text: takes its column, then the column's code,
        then fills the blanks. In another order they do not mean the same."""
        order = ["column", "codes", "missing"]
        if any(getattr(self, name) is not None for name in order[min(map(order.index, more)) :]):
            raise ImportError_(f"{', '.join(more)} of a vehicle's text that has it already, or has a later one")
        return replace(self, **more)


@dataclass
class Fleet:
    """What the import knows of the texts that stand for a vehicle's type."""

    parts: dict[str, list]  # the columns that a text joins, in its order -> the values that each takes
    data: list[str]  # the other columns that a vehicle gets of its type
    texts: list[str]  # the vehicles columns that hold the text (wiring.yaml vehicles:, as the next three)
    numbered: str  # vehicle_allocation's choosers: veh_num1 is the type of the household's vehicle 1
    other: str  # the text of a vehicle from outside the household
    owned: str  # the households column of how many vehicles there are
    levels: list  # the occupancy levels that vehicle_allocation chooses a vehicle for
    chosen: list[str] = field(default_factory=list)  # tours columns that hold the type of a chosen vehicle
    defs: dict[str, ast.expr] = field(default_factory=dict)  # tours columns that an annotate file makes of those
    kept: list[str] = field(default_factory=list)  # the data columns that a model reads of a chosen vehicle

    def mentions(self, expr: str) -> bool:
        """Does an expression read a vehicle."""
        words = [r"vehicles\b", rf"{self.numbered}\d+\b", *map(re.escape, [*self.chosen, *self.defs])]
        return re.search(rf"(?<!\w)(?:{'|'.join(words)})", expr) is not None

    def learn(self, defs: dict[str, ast.expr]) -> None:
        """The columns that an annotate file of the tours has made, of which some hold the type of a chosen vehicle."""
        for column, tree in defs.items():
            if self.is_text(tree):
                self.defs[column] = tree

    @property
    def columns(self) -> dict[str, list[str]]:
        """What the models store on the vehicles and the tours."""
        chosen = [identifier(name) for name in self.chosen]
        return {
            "vehicles": [*self.parts, *self.data],
            "tours": [*chosen, *(f"{t}_{c}" for t in chosen for c in self.kept)],
        }

    def rows(self, rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """The rows of a preprocessor, each a target and its expression, that read a vehicle or a column of another such
        row."""
        mine: list[tuple[str, str]] = []
        for target, expr in rows:
            words = set(re.findall(r"\w+", expr)) | {target}
            if self.mentions(expr) or not words.isdisjoint(name for name, _ in mine):
                mine.append((target, expr))
        return mine

    # ---- the text of a vehicles row
    def _joined(self, node: ast.expr) -> bool:
        """Is it one of the vehicles' own texts: df['already_owned_veh']."""
        name = node.attr if isinstance(node, ast.Attribute) else getattr(getattr(node, "slice", None), "value", None)
        return name in self.texts

    def of_row(self, node: ast.expr) -> ast.expr | None:
        """A test of a vehicles row's own text."""
        match node:
            case ast.Compare(
                ast.Call(ast.Attribute(ast.Attribute(text, "str"), "len")), [ast.Gt()], [ast.Constant(0)]
            ) if self._joined(text):
                return ast.Compare(ast.Name(next(iter(self.parts))), [ast.NotEq()], [ast.Constant("")])
            case ast.Call(ast.Attribute(ast.Attribute(text, "str"), "contains"), [ast.Constant(str(word))], more) if (
                self._joined(text)
            ):
                if not word.isalnum() or any(ast.unparse(k.value) != "False" for k in more):  # na=False
                    raise ImportError_(f"a vehicle type that contains {word!r}")
                tests: list[ast.expr] = [
                    ast.Compare(ast.Name(column), [ast.Eq()], [ast.Constant(value)])
                    for column, values in self.parts.items()
                    for value in values
                    if word in str(value)
                ]
                return tests[0] if len(tests) == 1 else ast.BoolOp(ast.Or(), tests) if tests else ast.Constant(False)
        return None

    # ---- the household's vehicle of a number
    def missing(self) -> dict[str, ast.expr]:
        """When a chooser's veh_num<N> is a blank: the household has fewer vehicles."""
        numbers = range(1, 10)  # initialize_vehicles makes at most nine
        return {f"chooser.{self.numbered}{n}": parse(f"chooser.{self.owned} < {n}") for n in numbers}

    def one(self, node: ast.expr, temps: dict[str, OneVehicle]) -> OneVehicle | None:
        """What an expression on veh_num<N> says of the household's vehicle N; None: it is not on that. temps: what the
        file's temporaries (_str_age_1) say."""
        match node:
            case ast.Name(name) | ast.Attribute(ast.Name("df"), name):
                if name in temps:
                    return temps[name]
                number = re.fullmatch(rf"{self.numbered}(\d+)", name)
                return OneVehicle(int(number[1])) if number else None
            case ast.Subscript(
                ast.Attribute(ast.Call(ast.Attribute(ast.Attribute(x, "str"), "split"), [ast.Constant("_")]), "str"),
                ast.Constant(int(place)),
            ):
                one = self.one(x, temps)
                return one and one.told(column=list(self.parts)[place])
            case ast.Call(ast.Attribute(x, "astype")):
                return self.one(x, temps)  # to text, or a whole number that is one already
            case ast.Call(ast.Attribute(x, "map"), [ast.Dict() as codes]):
                one = self.one(x, temps)
                return one and one.told(codes=ast.literal_eval(codes))
            case ast.Call(ast.Attribute(x, "fillna"), [value]):
                one = self.one(x, temps)
                return one and one.told(missing=value)
            case ast.Call(ast.Name("reindex"), [means, key]) if column := self._mean(means):
                one = self.one(key, temps)
                return one and one.told(column=column)
        return None

    def _mean(self, node: ast.expr) -> str | None:
        """vehicles.groupby('vehicle_type')['Range'].mean(): Range, which every vehicle of a type has the same of."""
        match node:
            case ast.Call(
                ast.Attribute(
                    ast.Subscript(ast.Call(ast.Attribute(ast.Name("vehicles"), "groupby"), [ast.Constant(key)]), what),
                    "mean",
                )
            ) if key in self.texts:
                column = str(getattr(what, "value", ""))
                if column not in self.data:
                    raise ImportError_(
                        f"{ast.unparse(what)} is not a column that vehicle_type_choice puts on the vehicles"
                    )
                return column
        return None

    def household_column(self, one: OneVehicle, vehicles: dict[str, str]) -> str:
        """One vehicle's value as a column of the household. vehicles: the columns that the vehicles need for it."""
        if one.column is None:
            raise ImportError_("a vehicle's type as one text")
        gone = one.missing or NOTHING
        column, missing = one.column, ast.unparse(gone)
        if one.codes is not None:
            value: ast.expr = gone
            for text, code in reversed(one.codes.items()):
                value = call(
                    "where", ast.Compare(ast.Name(column), [ast.Eq()], [ast.Constant(text)]), ast.Constant(code), value
                )
            column = f"{column}_code"
            while vehicles.setdefault(column, ast.unparse(value)) != ast.unparse(value):
                column += "_"
        total = f"sum(vehicles, where(vehicle_num == {one.number}, {column}, 0))"
        return (
            total if missing == "0" else f"where(count(vehicles, vehicle_num == {one.number}) > 0, {total}, {missing})"
        )

    # ---- a vehicle that a model chose for a tour
    def is_text(self, tree: ast.expr) -> bool:
        """Is a translated expression the type of a chosen vehicle."""
        match tree:
            case ast.Name(name) | ast.Attribute(_, name):
                return name in self.defs or name in map(identifier, self.chosen)
            case ast.Constant(value):
                return value == self.other
            case ast.Call(ast.Name("where"), [_, a, b]):
                return self.is_text(a) or self.is_text(b)
        return False

    def of_chosen(self, tree: ast.expr, column: str, tours: dict[str, str]) -> ast.expr:
        """A data column of the vehicle that a text names; a blank for one from outside the household. tours: the columns
        that the tours need for it."""
        match tree:
            case ast.Name(name) | ast.Attribute(_, name):
                kept = f"{name}_{column}"
                if name in self.defs:
                    tours[kept] = ast.unparse(self.of_chosen(self.defs[name], column, tours))
                elif column not in self.kept:
                    self.kept.append(column)
                return ast.Name(kept) if isinstance(tree, ast.Name) else ast.Attribute(copy.deepcopy(tree.value), kept)
            case ast.Call(ast.Name("where"), [test, ast.Constant(self.other), text]) if ast.unparse(
                blank_text(text)
            ) in ast.unparse(test):
                return self.of_chosen(text, column, tours)  # another's only where the text is blank
            case ast.Call(ast.Name("where"), [test, a, b]):
                return call("where", test, self.of_chosen(a, column, tours), self.of_chosen(b, column, tours))
        return NOTHING

    def lookup(self, visitor: Annotator, node: ast.expr) -> ast.expr | None:
        """reindex(vehicles.groupby('vehicle_type')['MPG'].mean(), a chosen vehicle's text)."""
        match node:
            case ast.Call(ast.Name("reindex"), [means, key]) if column := self._mean(means):
                text = visitor.written_out(visitor.visit(key))
                if not self.is_text(text):
                    raise ImportError_(f"{ast.unparse(key)} is not a vehicle's type")
                return self.of_chosen(text, column, visitor.state.aggregates.setdefault("tours", {}))
        return None


def blank_text(tree: ast.expr) -> ast.expr:
    """Is a text missing. (isnull is of numbers.)"""
    return call("where", ast.Compare(tree, [ast.Eq()], [tree]), ast.Constant(False), ast.Constant(True))


def fleet(given: dict, types: dict, allocation: dict | None) -> Fleet:
    """given: wiring.yaml's vehicles:; types and allocation: the yaml of vehicle_type_choice and vehicle_allocation."""
    levels = [] if allocation is None else allocation.get("OCCUPANCY_LEVELS") or [1]
    return Fleet(
        parts=types.get("combinatorial_alts") or {},
        data=list(types.get("COLS_TO_INCLUDE_IN_VEHICLE_TABLE") or []),
        texts=given["texts"],
        numbered=given["numbered"],
        other=given["other"],
        owned=given["owned"],
        levels=levels,
        chosen=[f"{given['chosen']}_{level}" for level in levels],
    )


def type_choice(yml: dict, cfgs: Configs) -> tuple[dict, pl.DataFrame, dict[str, str]]:
    """What vehicle_type_choice's yaml says of its alternatives, a row for each type that the data file has among the
    combinations: the keys that wiring.yaml would give the model, the file's rows, and the columns made of them."""
    if yml.get("PROBS_SPEC") or yml.get("SIMULATION_TYPE") != "interaction_simulate":
        raise ImportError_("only SIMULATION_TYPE: interaction_simulate without PROBS_SPEC has a choicegraph step")
    file, parts = str(yml.get("VEHICLE_TYPE_DATA_FILE")), yml.get("combinatorial_alts") or {}
    path = cfgs.path(file)
    if path is None or list(parts) != ["body_type", "age", "fuel_type"]:
        raise ImportError_(
            "the types need VEHICLE_TYPE_DATA_FILE, and combinatorial_alts of body_type, age and fuel_type"
        )
    rows = read_numbers(path, "vehicle_year", "body_type", "fuel_type")
    age = 1 + pl.lit(int(yml["FLEET_YEAR"])) - pl.col("vehicle_year")
    rows = rows.filter(
        pl.col("body_type").is_in(parts["body_type"])
        & pl.col("fuel_type").is_in(parts["fuel_type"])
        & age.is_in(parts["age"])
    )
    kept = [*parts, *(yml.get("COLS_TO_INCLUDE_IN_VEHICLE_TABLE") or [])]
    wired = {
        "names": {c: f"alt.{c}" for c in [*rows.columns, "age"]},
        "alternatives_rename": {"alt": "vehicle_type"},
        "spec": {
            "alternatives_from": "vehicle_types",
            "files": {"vehicle_types": file},
            "sequence": {"rounds": "vehicle_num", "keep": kept},
        },
    }
    return wired, rows, {"age": f"1 + {yml['FLEET_YEAR']} - vehicle_year"}
