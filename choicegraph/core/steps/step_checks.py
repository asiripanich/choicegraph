"""What a step's settings, spec and code name, checked against what the project has.

`core.lint.graph.describe` makes a `StepChecks` for each step of a project and hands it to the step (core.steps.steps),
which draws its box and its edges with it and reports what does not fit. Nothing is run: a step's Python is read with
ast.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Collection, Container, Iterable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

import polars as pl

from ..._near import near
from ...engine import compile_model, load_coefficients
from ...errors import SpecError
from ...kernels.plan import NotPlanned
from ...kernels.utility_plan import GIVEN_NS
from ...spec import ChoiceModel
from ...spec_files import load_logsum_spec, load_sample_spec, load_via_spec
from ...spec_tree import SKIM_NS, ZONE_NS, Ref
from ...yaml_lines import shown
from ..choices.models import constants_of, overlay_constants
from ..packages.contract import LOG, LOG_IS_READ, Contract
from ..packages.decl import Declarations, PackageDecl, StepDecl
from ..packages.depends import ALL, Names, Touched, followed, label, measure_id, read_by, table_id
from ..packages.own_code import constants_read, leaves
from ..tables import expr as cexpr
from ..tables.matrices import OD_MATRICES
from ..world.links import relations_of

if TYPE_CHECKING:
    from ..lint.graph import SystemGraph

Step = TypeVar("Step")

_WRITES = {
    "attach": "attach",
    "update": "update",
    "add": "add",
    "add_rows": "add",
    "remove": "remove",
    "new_keys": "add",
}
_ANY_HAS = ("add", "remove", "update")  # what a list, a set or a mapping has too
_LINKS = {"link": "link", "unlink": "unlink"}
BAD_SPEC = (SpecError, OSError, KeyError, TypeError, ValueError)  # what a spec that does not load raises
MODELS = "@models"  # made[MODELS]: names of the models that run before a step
SETTINGS = "@with"  # one of Code.model_names: step.options, whatever the step's with: says
UNAVAILABLE_AT = -999.0  # a coefficient at or below this reads as ActivitySim's way to mark an alternative unavailable


@dataclass
class Code:
    """What a Python function does, as its source says."""

    found: bool = False
    writes: list[tuple[str, str]] = field(default_factory=list)  # (entity, verb)
    links: list[tuple[str, str]] = field(default_factory=list)  # (link, verb)
    publishes: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    skims: list[str] = field(default_factory=list)  # names passed to .matrix / .lookup
    skim_writes: list[str] = field(default_factory=list)  # names added to a step.write_skims() writer
    world_skims: bool = False  # touches world.skims, current_skims or skim_catalog
    strings: set[str] = field(default_factory=set)  # its texts, and those of what it names at the top of its file
    words: set[str] = field(default_factory=set)  # the names in those texts, docstrings aside, and of its attributes
    paths: set[str] = field(default_factory=set)  # what may be a link path in them: friend.age
    doc: str = ""
    params: list[str] = field(default_factory=list)  # the function's arguments
    log_reads: bool = False  # step.log
    every_model: bool = False  # goes through the choices of every model in the log
    log_records: bool = False  # step.record
    records_on_log: bool = False  # step.log.record, which there is not
    writes_files: bool = False  # step.outputs
    reports: bool = False  # step.report
    counts_keys: set[str] = field(default_factory=set)  # tables it asks step.world.new_keys for the next keys of
    runs_models: bool = False  # step.sandbox or step.other_step: the models of other steps
    model_names: set[str] | None = None  # those it runs, SETTINGS for what its with: names; None: it does not say which
    # of these, those it runs on the run's own tables, as step.other_step does and not a sandbox, whose rows are made up
    other_steps: set[str] | None = field(default_factory=set)
    counted: set[str] = field(default_factory=set)  # the rows that its texts count or sum: fans of "count(fans)"


def _with_named(tree: ast.Module, func: ast.FunctionDef) -> list[ast.AST]:
    """The code of a function and of what it names at the top of its file, constants and other functions, and of what those
    name."""
    top: dict[str, list[ast.AST]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            top.setdefault(node.name, []).append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for name in (n for target in targets for n in ast.walk(target)):
                if isinstance(name, ast.Name):
                    top.setdefault(name.id, []).append(node.value)
    parts: list[ast.AST] = [func]
    out: list[ast.AST] = []
    for part in parts:  # which grows
        for each in ast.walk(part):
            out.append(each)
            if isinstance(each, ast.Name):
                parts += top.pop(each.id, [])
    return out


def _words(values: Iterable[object]) -> set[str]:
    """The names in the texts among these values: friend and age of "friend.age > 30"."""
    return {word for v in values if isinstance(v, str) for word in re.findall(r"[^\W\d]\w*", v)}


def _paths(values: Iterable[object]) -> set[str]:
    """What may be a link path in the texts among these values, from each of its names on: driver.friend.age and friend.age
    of "driver.friend.age > 30"."""
    found = {path for v in values if isinstance(v, str) for path in re.findall(r"[^\W\d]\w*(?:\.[^\W\d]\w*)+", v)}
    return {path.split(".", k)[-1] for path in found for k in range(path.count("."))}


_COUNTED = re.compile(rf"\b(?:{'|'.join(sorted(cexpr.AGGREGATES))})\(\s*([^\W\d]\w*)\s*[,)]")


def _counted(values: Iterable[object]) -> set[str]:
    """What the texts among these values count or sum, as a formula does: fans of "count(fans) > 1"."""
    return {rows for v in values if isinstance(v, str) for rows in _COUNTED.findall(v)}


def _told(given: object, table: str, tables: Container[str]) -> list[object]:
    """The plain values of a step's settings, less those under the name of another table."""
    if isinstance(given, dict):
        return [x for k, v in given.items() if k == table or k not in tables for x in _told(v, table, tables)]
    return [x for v in given for x in _told(v, table, tables)] if isinstance(given, (list, tuple)) else [given]


Values = dict[str, list[ast.AST]]  # a name in a step's code -> what it may hold
# the methods that put a value into a list, a set or a dict
_PUT_IN = ("append", "add", "extend", "insert", "update", "setdefault")


def _set(target: ast.AST) -> list[str]:
    """The names that a value goes to: both of `a, b = ...`, and `d` of `d["x"] = ...`."""
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for each in target.elts for name in _set(each)]
    if isinstance(target, (ast.Subscript, ast.Starred)):
        return _set(target.value)
    return [target.id] if isinstance(target, ast.Name) else []


def _values(code: list[ast.AST], tree: ast.Module) -> Values:
    """What the names in a step's code may hold: what each is set to, there or at the top of the file, what a loop takes
    it from, what is put into it, and what a function of the file is given by that name."""
    out: Values = {}
    functions = {n.name: n.args for n in code if isinstance(n, ast.FunctionDef)}
    for n in [*tree.body, *code]:
        given: list[tuple[str | None, ast.AST]] = []
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and n.value is not None:
            for target in n.targets if isinstance(n, ast.Assign) else [n.target]:
                pairs = [(target, n.value)]
                if isinstance(target, ast.Tuple) and isinstance(n.value, ast.Tuple):  # a, b = step.log, 2
                    pairs = list(zip(target.elts, n.value.elts))
                given += [(name, value) for to, value in pairs for name in _set(to)]
        elif isinstance(n, ast.Call):
            args = n.func.args if isinstance(n.func, ast.Lambda) else functions.get(getattr(n.func, "id", ""))
            if args is not None:
                given += [*zip((a.arg for a in args.args), n.args), *((k.arg, k.value) for k in n.keywords)]
            elif isinstance(n.func, ast.Attribute) and n.func.attr in _PUT_IN:
                given += [(name, value) for name in _set(n.func.value) for value in n.args]
        elif isinstance(n, (ast.For, ast.comprehension)):
            given += [(name, n.iter) for name in _set(n.target)]
        elif isinstance(n, ast.arguments):
            given += zip((a.arg for a in n.args[::-1]), n.defaults[::-1])
            given += [(a.arg, value) for a, value in zip(n.kwonlyargs, n.kw_defaults) if value is not None]
        for name, value in given:
            if name is not None:
                out.setdefault(name, []).append(value)
    return out


def _behind(node: ast.AST, values: Values, under: Collection[str] = ()) -> list[ast.AST]:
    """An expression and, where it is a name, what the name may hold. under: methods and attributes that are looked
    under, x of x.cast(...)."""
    out, seen = [node], set[str]()
    for n in out:  # which grows
        if isinstance(n, ast.Name) and n.id not in seen:
            seen.add(n.id)
            out += values.get(n.id, [])
        at = n.func if isinstance(n, ast.Call) else n
        if isinstance(at, ast.Attribute) and at.attr in under:
            out.append(at.value)
    return out


# the parts of an expression that hold the texts it gives, and the functions and methods that give those they get
_PARTS: dict[type[ast.AST], tuple[str, ...]] = {
    **dict.fromkeys((ast.List, ast.Tuple, ast.Set), ("elts",)),
    **dict.fromkeys((ast.ListComp, ast.SetComp, ast.GeneratorExp), ("elt",)),
    **dict.fromkeys((ast.Subscript, ast.Starred), ("value",)),
    ast.Dict: ("keys", "values"),
    ast.IfExp: ("body", "orelse"),
    ast.BoolOp: ("values",),
}
_HAND_ON, _GIVE = ("list", "tuple", "set", "sorted", "enumerate"), ("items", "keys", "values", "get")


def _texts(node: ast.AST, values: Values) -> set[str] | None:
    """The texts that an expression may give, SETTINGS for step.options; None where the code does not say, as of a name
    that is put together."""
    out, seen, todo = set[str](), set[str](), [node]
    for n in todo:  # which grows
        if isinstance(n, ast.Constant):
            out |= {n.value} if isinstance(n.value, str) else set()
        elif isinstance(n, ast.Name) and n.id in values:
            todo += [] if n.id in seen else values[n.id]
            seen.add(n.id)
        elif isinstance(n, ast.Attribute) and n.attr == "options":
            out.add(SETTINGS)
        elif isinstance(n, ast.Call) and getattr(n.func, "id", "") in _HAND_ON:
            todo += n.args[:1]
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _GIVE:
            todo += [n.func.value, *n.args[1:]]  # the first argument of get is a key
        elif type(n) in _PARTS:
            for part in (getattr(n, name) for name in _PARTS[type(n)]):
                todo += [each for each in part if each is not None] if isinstance(part, list) else [part]
        else:
            return None
    return out


def _model_names(code: list[ast.AST], values: Values, by: Collection[str]) -> set[str] | None:
    """The names given to sandbox.model(...) and step.other_step(...), as `by` has them; None where the code does not say
    one."""
    called = {id(n.func): n for n in code if isinstance(n, ast.Call)}
    out = set[str]()
    for n in code:
        if isinstance(n, ast.Attribute) and n.attr in by:
            call = called.get(id(n))
            given = [*call.args[:1], *(k.value for k in call.keywords if k.arg == "name")] if call else []
            names = _texts(given[0], values) if given else None
            if not names:  # or only the None that an argument has when it is not given
                return None
            out |= names
    return out


def steps_named(
    said: Collection[str] | None, given: object, names: Iterable[tuple[Step, Collection[str]]]
) -> list[Step]:
    """Of these steps, each with its names, those that code runs which names these (`Code.model_names`): all where it does
    not say which. given: its with:."""
    every, known = list(names), set(said or ())
    known |= {str(v) for v in leaves(given)} if SETTINGS in known else set()
    return [step for step, its in every if not known.isdisjoint(its)] or [step for step, _ in every]


def _says(node: ast.AST, text: str, values: Values) -> bool:
    return any(isinstance(n, ast.Constant) and n.value == text for n in _behind(node, values))


def _log_names(values: Values) -> set[str]:
    """The names that hold the choice log: `log`, chosen = step.log, and the argument by which a function of the file gets
    it."""
    names = {"log"}
    while new := {name for name, given in values.items() if any(_is_log(v, names) for v in given)} - names:
        names |= new
    return names


def _is_log(node: ast.AST, names: set[str]) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "log" or isinstance(node, ast.Name) and node.id in names


def _put_together(given: Iterable[ast.AST]) -> bool:
    """f"{purpose}_location": the code does not say which model that is."""
    return any(isinstance(n, ast.JoinedStr) for value in given for n in ast.walk(value))


def _names_model(call: ast.Call | None, values: Values, first: bool = True) -> bool:
    """Whether a read of the log is given a model's name, as model= (or in ** of a mapping that has it) or as its first
    argument."""
    if call is None:
        return False
    given = [k.value for k in call.keywords if k.arg == "model"]
    for unpacked in (n for k in call.keywords if k.arg is None for n in _behind(k.value, values)):
        if isinstance(unpacked, ast.Dict):
            given += [v for k, v in zip(unpacked.keys, unpacked.values) if k is not None and _says(k, "model", values)]
    given += call.args[:1] if first else []
    none = any(isinstance(value, ast.Constant) and value.value is None for value in given)
    return bool(given) and not none and not _put_together(given)


# a column under one of these still has the names of the models
_SAME_TEXT = ("cast", "alias", "astype", "str", "fill_null", "strip_chars", "to_lowercase", "to_uppercase")
_QUERY = re.compile(r"""\bmodel["`]?\s*(==?|in\s*[(\[])\s*['"]""", re.IGNORECASE)  # where model = 'x', for pl.sql
_QUOTED = re.compile(r"""['"](\w+)['"]""")


def _is_model_column(node: ast.AST, values: Values) -> bool:
    """pl.col("model"), col(MODEL), pl.col.model or log["model"], also as another type or by a name of its own."""
    for n in _behind(node, values, _SAME_TEXT):
        if isinstance(n, ast.Attribute) and n.attr == "model":
            return True
        if isinstance(n, ast.Subscript) and _says(n.slice, "model", values):
            return True
        if isinstance(n, ast.Call) and "col" in (getattr(n.func, "attr", ""), getattr(n.func, "id", "")):
            return len(n.args) == 1 and _says(n.args[0], "model", values)
    return False


def _is_by_model(node: ast.AST, values: Values) -> bool:
    """A mapping from each model to its choices: log.partition_by("model", as_dict=True)."""
    return any(
        isinstance(n, ast.Call)
        and getattr(n.func, "attr", "") == "partition_by"
        and any(_says(by, "model", values) for by in n.args)
        and any(k.arg == "as_dict" for k in n.keywords)
        for n in _behind(node, values)
    )


def _picks(n: ast.AST, call: ast.Call | None, values: Values) -> bool:
    """Whether a piece of code picks some models out of the choices of all: their column `model` is this one or among
    these, filter(model=...), a query, or a look-up in what partition_by gives. call: the call of a method."""
    if isinstance(n, ast.Compare):
        sides = [n.left, *n.comparators]
        equal = all(isinstance(op, (ast.Eq, ast.In)) for op in n.ops)
        return equal and not _put_together(sides) and any(_is_model_column(side, values) for side in sides)
    if isinstance(n, ast.Constant):
        return isinstance(n.value, str) and _QUERY.search(n.value) is not None
    if isinstance(n, ast.Subscript):
        return _is_by_model(n.value, values) and _texts(n.slice, values) is not None
    if not isinstance(n, ast.Attribute) or call is None:
        return False
    if n.attr in ("eq", "eq_missing", "is_in"):
        return _is_model_column(n.value, values) and not _put_together(call.args)
    if n.attr == "get":
        return _is_by_model(n.value, values)
    return n.attr == "filter" and _names_model(call, values, first=False)


def _every_model(code: list[ast.AST], values: Values) -> bool:
    """Whether it reads the choices of every model in the log: it counts them all (step.log.count()), goes through
    step.log.models but to look one up (models["mode"], models.get("mode"), "mode" in models), or takes the choices with no
    model named (step.log.frame, step.log.choices()) and never picks some (`_picks`)."""
    names = _log_names(values)
    called = {id(n.func): n for n in code if isinstance(n, ast.Call)}
    one = [n.value for n in code if isinstance(n, ast.Subscript) or (isinstance(n, ast.Attribute) and n.attr == "get")]
    one += [each for n in code if isinstance(n, ast.Compare) for each in n.comparators]
    whole = picked = False
    for n in code:
        call = called.get(id(n))
        picked |= _picks(n, call, values)
        if not isinstance(n, ast.Attribute):
            continue
        if not _is_log(n.value, names):  # step.log.where(run=r).where(model=m)
            picked |= n.attr == "where" and _names_model(call, values, first=False)
        elif n.attr == "count" or (n.attr == "models" and n not in one):
            return True
        elif n.attr in ("frame", "reasons"):
            whole = True
        elif n.attr in ("choices", "reasons_for", "view", "where"):
            whole |= not _names_model(call, values)
    return whole and not picked


def read_code(pkg: PackageDecl, dotted: str) -> Code:
    """What a python step does, read from its source with ast (it is not run)."""
    mod, _, fn = dotted.rpartition(".")
    path = pkg.find(f"{mod}.py") if mod else None
    out = Code()
    if path is None:
        return out
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    except SyntaxError as exc:
        raise SpecError(f"{shown(path)}:{exc.lineno}: this is not Python: {exc.msg}") from None
    func = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fn), None)
    if func is None:
        return out
    out.found = True
    out.doc = (ast.get_docstring(func) or "").split("\n\n")[0].replace("\n", " ")
    out.params = [a.arg for a in func.args.args]
    code = _with_named(tree, func)
    out.strings = {n.value for n in code if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    out.strings |= {name for text in out.strings if _QUERY.search(text) for name in _QUOTED.findall(text)}
    values = _values(code, tree)
    docs = {id(n.value) for n in code if isinstance(n, ast.Expr)}  # a text that is a line of its own is a docstring
    texts = [n.value for n in code if isinstance(n, ast.Constant) and id(n) not in docs]
    out.words = _words(texts) | {n.attr for n in code if isinstance(n, ast.Attribute)}
    out.paths = _paths(texts)
    out.runs_models = any(isinstance(n, ast.Attribute) and n.attr in ("sandbox", "other_step") for n in code)
    out.model_names = _model_names(code, values, ("model", "other_step"))
    out.other_steps = _model_names(code, values, ("other_step",))
    out.counted = _counted(texts)
    writers = {  # names bound by `with step.write_skims() as w`
        item.optional_vars.id
        for node in ast.walk(func)
        if isinstance(node, ast.With)
        for item in node.items
        if isinstance(item.context_expr, ast.Call)
        and isinstance(item.context_expr.func, ast.Attribute)
        and item.context_expr.func.attr == "write_skims"
        and isinstance(item.optional_vars, ast.Name)
    }
    apart: set[str] = set()  # names bound to a sandbox, or to a part of one: made = step.sandbox().world

    def in_sandbox(node: ast.AST | None) -> bool:
        """Whether a chain such as sandbox.world.add(...) starts from a step.sandbox(): what it does is not done to the
        run."""
        while isinstance(node, (ast.Attribute, ast.Call)):
            if isinstance(node, ast.Attribute) and node.attr == "sandbox":
                return True
            node = node.value if isinstance(node, ast.Attribute) else node.func
        return isinstance(node, ast.Name) and node.id in apart

    bound = [  # name = value, name: type = value and (name := value)
        (name.id, node.value)
        for node in ast.walk(func)
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr))
        for name in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(name, ast.Name)
    ]
    # again until no name is new: the walk may meet world = sandbox.world before sandbox = step.sandbox()
    while found := {name for name, value in bound if in_sandbox(value)} - apart:
        apart |= found
    out.every_model = _every_model([n for n in code if not in_sandbox(n)], values)
    # np.log and jobs.log() are a logarithm, not step.log
    modules = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    called = {id(n.func) for n in ast.walk(func) if isinstance(n, ast.Call)}
    worlds: set[str] = set()  # names bound to the run's world: world = step.world

    def of_world(node: ast.AST | None) -> bool:
        """Whether an `add`, `remove` or `update` on this is one of a table: any list, set or mapping has them too."""
        if isinstance(node, ast.Attribute):
            return node.attr == "world"
        return isinstance(node, ast.Name) and (node.id == "world" or node.id in worlds)

    while found := {name for name, value in bound if of_world(value)} - worlds:
        worlds |= found
    for node in ast.walk(func):
        if in_sandbox(node):
            continue
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            out.log_reads |= node.attr == "log" and node.value.id not in modules and id(node) not in called
            of_step = node.value.id in out.params
            out.log_records |= of_step and node.attr == "record"
            out.writes_files |= of_step and node.attr == "outputs"
            out.reports |= of_step and node.attr == "report"
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute):
            out.records_on_log |= (node.value.attr, node.attr) == ("log", "record")
        if (
            isinstance(node, ast.Attribute)
            and node.attr in ("skims", "current_skims", "skim_catalog")
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "world"
        ):
            out.world_skims = True
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args):
            continue
        first = node.args[0]
        if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            continue
        verb, arg = node.func.attr, first.value
        if verb == "add" and isinstance(node.func.value, ast.Name) and node.func.value.id in writers:
            out.skim_writes.append(arg)
        elif verb in _WRITES and (verb not in _ANY_HAS or of_world(node.func.value)):
            out.writes.append((arg, _WRITES[verb]))
            if verb == "new_keys" and of_world(node.func.value):  # step.new_keys makes them from parent rows
                out.counts_keys.add(arg)
        elif verb in _LINKS:
            out.links.append((arg, _LINKS[verb]))
        elif verb == "publish":
            out.publishes.append(arg)
        elif verb in ("table", "view", "raw", "measure"):
            out.reads.append(arg)
        elif verb in ("matrix", "lookup"):
            out.skims.append(arg)
    return out


def these(what: str, names) -> str:
    """package a; packages a and b; steps a, b and 4 more."""
    names = list(dict.fromkeys(names))
    if len(names) == 1:
        return f"{what} {names[0]}"
    head, last = (names[:-1], names[-1]) if len(names) <= 3 else (names[:2], f"{len(names) - 2} more")
    return f"{what}s {', '.join(head)} and {last}"


def known(decl: Declarations, made: dict[str, set[str]], entity: str) -> set[str]:
    """The columns of a table: declared, or made by a step (`made`)."""
    e = decl.entities[entity]
    return (
        set(e.columns)
        | set(e.derived)
        | {link.name for link in decl.one_links(entity)}
        | made.get(entity, set())
        | made.get("*", set())
    )


def read_at(text: str, files) -> str:
    """`file:line` of the first line of the spec files that names `text` (chooser.age; od.TIME, also as od.TIME__MD),
    or '' when none does."""
    word = re.compile(rf"(?<![\w.]){re.escape(text)}(__\w+)?(?!\w)")
    for f in files:
        try:
            lines = Path(f).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for k, line in enumerate(lines, 1):
            if word.search(line.split(" #")[0]):
                return f"{shown(f)}:{k}"
    return ""


def _utilities_without_kernel(where: str, model: ChoiceModel) -> list[str]:
    """What to say, from the spec alone, of what a model over an alternatives table does not give its
    kernel: no plan at all (a run computes its utilities in NumPy and stops under kernels=require), or the
    expressions NumPy works out for the kernel (a sub-model's logsum, a timetable feature, a
    comparison of text), which a spec author may want to know are not compiled."""
    if not model.alternatives_from:
        return []
    from ...kernels.utility_plan import plan_utilities

    try:
        plan = plan_utilities(model)
    except NotPlanned as exc:
        return [f"{where} {model.name}: no utility kernel plan, so NumPy computes its utilities: {exc}"]
    if not plan.givens:
        return []
    return [f"{where} {model.name}: its kernel is given from NumPy: {', '.join(ast.unparse(t) for t in plan.givens)}"]


def _own(spec: ChoiceModel, given: set[str]) -> set[Ref]:
    """What the spec of a logsum reads, but for the chooser's columns that are given to it for each alternative."""
    return {ref for ref in spec.requires() if ref.ns != "chooser" or ref.name not in given}


@dataclass
class StepChecks:
    """One step of a project being described."""

    g: SystemGraph
    decl: Declarations
    pkg: PackageDecl
    i: int  # its place in the package
    touched: Touched  # what it reads and writes, filled in as it is described
    aliases: dict[str, str]  # a spec's short name for a table -> the table
    made: dict[str, set[str]]  # columns that steps make, by table ("*": any table), shared by the project's steps
    own: dict[str, set[str]] = field(default_factory=dict)  # columns the step has while it runs, for itself alone
    code: Code = field(default_factory=lambda: Code())  # its function, or its then: hook
    words: set[str] = field(default_factory=set)  # the names in its Python
    paths: set[str] = field(default_factory=set)  # what may be a link path in it
    formulas: set[tuple[str, str]] = field(default_factory=set)  # what its spec reads: (table, household.income)
    unseen: Names = field(default_factory=set)  # the columns that code which is not read here says it reads
    says: Contract | None = None  # what its model kind reads and writes

    @property
    def sid(self) -> str:
        return self.touched.step

    @property
    def step(self) -> StepDecl:
        return self.pkg.steps[self.i]

    @property
    def where(self) -> str:
        return f"{self.pkg.name}.steps[{self.i}]"

    @property
    def named(self) -> set[str]:
        """Every value in the step's with:, as text: what its settings may name."""
        return {str(v) for v in leaves(self.step.options.get("with"))}

    def known(self, table: str) -> set[str]:
        """The columns of a table: declared, or made by a step."""
        return known(self.decl, self.made, table) | self.own.get(table, set())

    def report(self, *problems: str) -> None:
        self.g.report(*problems)

    def _line(self, text: str) -> str:
        """`file:line: ` of the first line of the step's specs that names `text`, for the start of a message, or ''."""
        at = read_at(text, self.g.spec_files.get(self.sid, ()))
        return f"{at}: " if at else ""

    def box(self, kind: str, label: str, detail: list[str]) -> None:
        """The step's box in the graph; lines added to `detail` afterwards show in it too."""
        self.g.add(self.sid, kind, label, self.pkg.name, self.i + 1, detail)

    def read_code(self, function: str) -> None:
        """Read the step's function, before any step is described: the columns it attaches are there for the others."""
        try:
            self.code = read_code(self.pkg, function)
        except SpecError as exc:
            self.report(str(exc))
            return
        self._note_code(function)
        self.words |= self.code.words
        self.paths |= self.code.paths
        if not self.code.found:
            self.report(f"{self.where}: python function {function!r} not found in the package folder")
        for table, verb in self.code.writes:
            if verb == "attach":
                self.made.setdefault(table, set()).update(self.code.strings)

    def _note_code(self, function: str) -> None:
        """The constants that the Python file of a step's function reads."""
        path = self.pkg.find(f"{function.rpartition('.')[0]}.py")
        if path is not None:
            told = {str(v) for v in leaves(self.step.options)}
            self.g.constants_read |= constants_read(path, self.g.constants.names(), told)

    def note_constants(self, model) -> None:
        """What the model reads of constants.yaml, kept for the note about constants nothing reads. An unknown name in
        a formula (prepare:, filters) is a problem here; one in a spec is raised when it compiles, with the nearest name."""
        for name, formula in constants_of(model):
            self.g.constants_read.add(name)
            if formula and name not in self.g.constants:
                self.report(
                    f"{self.where}: {formula!r} reads c.{name}, which constants.yaml does not have{self.g.constants.near(name)}"
                )

    def draw_names(self) -> Contract:
        """Edges for what a python step or a then: hook names under reads: and writes:, and
        problems where its names don't fit the declarations or its code touches more."""
        c, problems = self.step.contract(self.decl, self.where)
        self.report(*problems)
        # a step that reads the choice log reads the models its code or its with: options name, or goes through them all
        s = self.code
        self.touched.any_table |= s.runs_models
        self.touch(c, None if s.every_model else (self.named | s.strings) & self.made.get(MODELS, set()))
        for name in sorted(c.reads):
            if name in self.decl.entities:
                self.g.edge(table_id(name), self.sid, "uses", "reads")
            elif name in self.decl.measures:
                self.g.edge(measure_id(name), self.sid, "reads", name.split(".")[-1])
            elif name.startswith(f"{OD_MATRICES}."):
                maker = next((n.id for n in self.g.nodes.values() if n.kind == "python" and n.label == name), None)
                if maker is not None:
                    self.g.edge(maker, self.sid, "uses", "matrices")
        for ent, cols in sorted(c.read_columns.items()):
            self.check_columns(c.where, ent, sorted(cols))
        self.draw_writes(c)

        # what the code touches (read with ast), against what the step names
        def miss(what: str) -> None:
            self.report(f"{c.where}: its code {what}, which is not under {'reads' if 'reads' in what else 'writes'}:")

        for ent, verb in dict.fromkeys(s.writes):
            if verb in ("add", "remove") and ent not in c.rows:
                miss(f"{'adds' if verb == 'add' else 'removes'} rows of {ent}")
            elif verb in ("update", "attach") and ent not in c.rows and ent not in c.columns:
                miss(f"writes columns of {ent}")
        for name, _verb in dict.fromkeys(s.links):
            if not c.may_link(name):
                miss(f"sets link {name}")
        for m in dict.fromkeys(s.publishes):
            if m not in c.measures:
                miss(f"publishes {m}")
        for name in dict.fromkeys(s.reads):
            if name not in c.reads:
                miss(f"reads {name}")
        for name in dict.fromkeys(s.skim_writes):
            if name not in c.skims:
                miss(f"writes skim {name} (skims.{name})")
        if s.records_on_log:
            self.report(f"{c.where}: {LOG_IS_READ}")
        elif s.log_reads and LOG not in c.reads:
            miss("reads the choice log (log)")
        if s.log_records and not c.log:
            miss("records choices (log)")
        return c

    def check_columns(self, where: str, table: str, columns: Iterable[str]) -> None:
        """A column that a step's settings name is declared, or made before the step."""
        known = self.known(table)
        for col in columns:
            if col not in known:
                self.report(f"{where}: reads {table}.{col}, which {table} does not declare and no earlier step makes")

    def draw_writes(self, c: Contract) -> list[str]:
        """Edges for what a step says it writes; the names it writes, a table's together, for the step's box."""
        held: dict[str, set[str]] = {ent: set(cols) for ent, cols in c.columns.items()}  # table -> columns and links
        for name in c.links:
            held.setdefault(self.decl.links[name].source, set()).add(self.decl.links[name].name)
        names = []
        for ent in sorted({*c.rows, *held}):
            what = [ALL] * (ent in c.rows) + sorted(held.get(ent, ()))
            self.g.edge(
                self.sid, table_id(ent), "writes", ", ".join("rows" if w == ALL else w for w in what), dashed=True
            )
            names.append(", ".join(label(ent, w) for w in what))
        for m in sorted(c.measures):
            self.g.edge(self.sid, measure_id(m), "publishes", "publishes")
        if c.skims:  # a skim version: the models after it read these
            self.g.draw_skims(self.sid, ", ".join(sorted(c.skims)), writes=True)
        return names

    def touch(self, c: Contract, models: set[str] | None = None) -> None:
        """Note what a step says it reads and writes. models: those whose choices it reads from the log (none: every
        one)."""
        if c is self.says or not self.code.found:  # a kind, or a step of an extension
            self.unseen |= {(table, column) for table, columns in c.read_columns.items() for column in columns}
        for name in c.reads:
            head, _, rest = name.partition(".")
            if name in self.decl.entities:
                self.touched.read(name, c.columns_read(name) or [ALL])
                for path in _paths(_told(self.step.options.get("with"), name, self.decl.entities)):
                    if self.decl.resolve_path(name, path, self.made):  # household.home_zone
                        self.touched.pointed |= read_by(self.decl, name, cexpr.parse(path))
            elif name in self.decl.measures:
                self.touched.read("measures", [name])
            elif head == OD_MATRICES:
                self.touched.read(OD_MATRICES, [rest])
            elif name == LOG:
                self.touched.read("log", models or [ALL])
        for ent in c.rows:
            self.touched.write(ent, [ALL])
        for ent, cols in c.columns.items():
            self.touched.write(ent, cols)
        for link_id in c.links:
            self.touched.write(self.decl.links[link_id].source, [self.decl.links[link_id].name])
        self.touched.write("measures", c.measures)
        self.touched.write("skims", c.skims)
        if c.log:
            self.touched.write("log", [ALL])

    def check_logsums(self, where: str, model: ChoiceModel, detail: list[str], seen=()) -> None:
        """Each logsum.<name> a spec reads names its spec under logsums:; that model computes utilities for
        the same choosers, so its chooser columns are checked on them too."""
        wanted = {r.name for r in model.requires() if r.ns == "logsum"}
        self.g.make_details.append(partial(_utilities_without_kernel, where, model))
        for name in sorted(wanted - set(model.logsums)):
            self.report(f"{where} {model.name}: reads logsum.{name}; name its spec under logsums:")
        for name in model.logsums:
            if name in seen:
                self.report(f"{where} {model.name}: logsums go round in a loop through {name}")
                continue
            try:
                sub = load_logsum_spec(model, name)
            except BAD_SPEC as exc:
                self.report(f"{where} {model.name}: logsums: {name}: {exc}")
                continue
            detail.append(f"logsum of {name}")
            self._check_compiles(sub, model.logsums[name], f"{where} {model.name}: logsums: {name}")
            self.g.constants_read |= {constant for constant, _ in constants_of(sub)}
            self.g.make_details.append(partial(self._logsum_without_kernel, where, model, name, sub))
            as_chooser = ChoiceModel(sub.name, model.choosers, sub.alternatives)
            dest = sub.od.get("dest")  # filled with each candidate destination
            given = set(model.logsum_inputs.get(name, {}))  # filled from each alternative's columns
            inputs = {
                r for r in model.logsum_inputs.get(name, {}).values() if isinstance(r, Ref)
            }  # the alternatives' columns it reads
            if inputs:
                self.check_refs(f"{where} {model.name} logsum_inputs", model, inputs)

            each = {dest} if model.alternatives_from else set()
            refs = _own(sub, given) - each
            if (lots := self._via_spec(where, sub)) is not None:
                refs.discard(sub.od["via"])  # drawn by the lots' model, for the same choosers and destinations
                as_lots = replace(lots, choosers=model.choosers)
                self.check_refs(f"{where} {model.name} logsum of {name}: logsum_via", as_lots, _own(lots, given) - each)
                detail.append(f"with a {lots.name} for each destination")
            self.check_refs(f"{where} {model.name} logsum", as_chooser, refs)
            if name not in wanted:
                self.report(f"{where} {model.name}: logsums: names {name}, but no utility reads logsum.{name}")
            self.check_logsums(where, sub, [], (*seen, model.name))

    def _via_spec(self, where: str, model: ChoiceModel) -> ChoiceModel | None:
        """The model that draws the via zone of a mode choice whose logsum is read, when it names one that loads."""
        if model.logsum_via is None:
            return None
        try:
            lots = load_via_spec(model)
        except BAD_SPEC as exc:
            self.report(f"{where} {model.name}: logsum_via: {exc}")
            return None
        self._check_compiles(lots, model.logsum_via, f"{where} {model.name}: logsum_via")
        self.g.constants_read |= {constant for constant, _ in constants_of(lots)}
        return lots

    def _check_compiles(self, sub: ChoiceModel, path: str | Path, where: str) -> None:
        """What a spec that another reads (its logsum, its sample) says and its coefficients lack, once for all readers.
        A spec that a step has as its own is left to that step."""
        if id(sub) in self.g.compiled:
            return
        self.g.compiled[id(sub)] = sub
        overlay_constants(sub, self.g.constants)
        try:
            compile_model(sub)
        except BAD_SPEC as exc:
            steps = [step for pkg in self.decl.packages.values() for step in pkg.steps]
            if Path(path).resolve() not in {Path(step.target).resolve() for step in steps}:
                self.report(f"{where}: {exc}")

    def note_unavailable_coefficients(self, model: ChoiceModel) -> None:
        """Warn, from the specs alone, about a coefficient the spec uses whose value is -999 or lower: such a term
        computes utilities for an alternative that can never win. availability: skips them instead, and
        makes a chooser with nothing available stop, where -999 terms pick one silently. A calibrated value that is
        meant to be that low stays as it is; the note only points."""
        if not model.coefficients:
            return
        try:
            table = load_coefficients(model.coefficients)
        except (*BAD_SPEC, pl.exceptions.PolarsError):
            return  # reported where the model is compiled
        used = model.parameter_names()
        low = table.filter(pl.col("name").is_in(used) & (pl.col("value") <= UNAVAILABLE_AT))
        if not low.height:
            return
        names = low["name"].unique(maintain_order=True).to_list()
        note = (
            f"{self.where} {model.name}: {these('coefficient', names)} {'is' if len(names) == 1 else 'are'} at or below "
            f"{UNAVAILABLE_AT:g} in {low.height} rows of {Path(model.coefficients).name}; if that marks an alternative "
            f"unavailable, write availability: for it instead (a calibrated value that low is fine)"
        )
        if note not in self.g.notes:
            self.g.notes.append(note)

    def note_unkept_schedule(self, model: ChoiceModel) -> None:
        """Say that nothing stores the times a scheduling model chooses, though its choosers have columns for them: the
        run goes well, and a later model reads them as blanks."""
        chooser, seq = self.decl.entities.get(model.choosers), model.sequence
        if chooser is None or seq is None or not seq.timetable or seq.keep:
            return
        if {"as", "kind", "then"} & set(self.step.options):  # these may store them in a way of their own
            return
        if model.alternatives_table is not None:
            chosen = model.alternatives_table.columns
        else:
            table = self.decl.entities.get(model.alternatives_from or "")
            chosen = list(table.attrs) if table else []
        lost = [c for c in chosen if c in chooser.attrs]
        if lost:
            self.g.notes.append(
                f"{self.where} {model.name}: only the choice log gets the {these('column', lost)} that it chooses, and "
                f"{model.choosers} does not; write keep: [{', '.join(lost)}] under sequence: to store them"
            )

    def _logsum_without_kernel(self, where: str, model: ChoiceModel, name: str, sub: ChoiceModel) -> list[str]:
        """What to say, from the specs alone, of a sub-model whose logsum a model reads and that has no
        kernel plan: a run then computes its utilities in NumPy, shows engine numpy in steps.csv with this
        reason, and stops under --option kernels=require."""
        from ...kernels.logsum_plan import plan_logsums

        planned = self.g.logsum_plans.get(id(sub))
        if planned is None or planned[0] is not sub:
            why = None
            try:
                plan_logsums(sub)
            except NotPlanned as exc:
                why = str(exc)
            planned = self.g.logsum_plans[id(sub)] = (sub, why)
        if planned[1] is None:
            return []
        return [
            f"{where} {model.name}: logsum.{name} has no kernel plan, so NumPy computes its utilities: {planned[1]}"
        ]

    def check_sample(self, model: ChoiceModel, detail: list[str]) -> None:
        """A sample model computes utilities for the same choosers, so its columns are checked on them too, unless it is
        the model itself with terms left out."""
        if not model.sample:
            return
        try:
            sub = load_sample_spec(model)
        except BAD_SPEC as exc:
            self.report(f"{self.where} {model.name}: sample: {exc}")
            return
        detail.append(f"draws {model.sample.size} {model.alternatives_from} from {model.sample.drawn_by}")
        if model.sample.spec is None:
            return
        self._check_compiles(sub, model.sample.spec, f"{self.where} {model.name}: sample")
        self.g.constants_read |= {constant for constant, _ in constants_of(sub)}
        self.check_refs(f"{self.where} {model.name} sample", sub, set(sub.requires()))
        self.check_logsums(self.where, sub, [], (model.name,))

    def check_prepare(self, model: ChoiceModel) -> set[tuple[str, str]]:
        """A prepare: block reads the chooser's columns, link paths and its own columns. What it reads of others."""
        chooser, prep = model.choosers, model.prepare
        assert prep is not None
        reads = Touched(self.sid, self.pkg.name)
        if chooser not in self.decl.entities:
            return reads.reads
        known = self.known(chooser)
        made = {**self.made, chooser: self.made.get(chooser, set()) | self.own.get(chooser, set())}
        for n, src in prep.derived.items():
            tree = cexpr.parse(src)
            mine = {(chooser, c) for c in prep.columns if c != n}  # n may redefine a column it reads
            reads.reads |= read_by(self.decl, chooser, tree) - mine
            self.formulas.add((chooser, src))
            reads.read("skims", [name for name, _ in cexpr.skims_used(tree)])
            self.report(
                *[f"{self.where} {model.name}: prepare {n} {p}" for p in self.decl.unknown_codes(chooser, tree)]
            )
            for name in sorted(cexpr.names(tree) - known):
                self.report(
                    f"{self.where} {model.name}: {self._line(name)}prepare {n} reads {name!r}, "
                    f"which {chooser} does not declare{near(name, known)}"
                )
            for path in sorted(cexpr.paths(tree)):
                if self.decl.resolve_path(chooser, path, made) is None:
                    self.report(f"{self.where} {model.name}: prepare {n}: link path {path!r} does not resolve")
        reads.read(chooser, set(prep.lookup.keys if prep.lookup else ()) - set(prep.columns))
        for col in prep.lookup.keys if prep.lookup else ():
            if col not in known:
                self.report(
                    f"{self.where} {model.name}: probabilities match on {col!r}, which {chooser} does not declare"
                )
        self.touched.any_table |= bool(prep.python)  # it is given whole tables
        if prep.python:
            self._note_code(prep.python)
            code = read_code(self.pkg, prep.python)
            self.words |= code.words
            self.paths |= code.paths
            if not code.found:
                self.report(
                    f"{self.where} {model.name}: prepare python function {prep.python!r} not found in the package folder"
                )
        return reads.reads

    def check_attrs(self, model: str, entity: str, names, role: str) -> None:
        self.touched.read(entity, names)
        known = self.known(entity)
        for n in sorted(names - known):
            self.report(
                f"{self.where} {model}: {self._line(n)}reads {role} attribute {n!r}, which {entity} does not "
                f"declare and no earlier step makes{near(n, known)}"
            )

    def check_filter(self, model: str, entity: str, keep: str) -> None:
        """What a filter of the choosers or the alternatives of a choice among entities reads through links."""
        tree = cexpr.parse(keep)
        self.touched.reads |= read_by(self.decl, entity, tree)
        self.formulas.add((entity, keep))
        made = {table: self.known(table) for table in self.decl.entities}
        for path in sorted(cexpr.paths(tree)):
            if self.decl.resolve_path(entity, path, made) is None:
                self.report(
                    f"{self.where} {model}: {self._line(path)}{entity}[{keep}]: link path {path!r} does not resolve"
                )

    def _tables_of(self, model: ChoiceModel, refs: Iterable[Ref]) -> dict[str, str | None]:
        """The table each namespace of refs stands for in a spec (None: no table): person.age -> persons;
        household.income from a vehicle, by the link vehicles.household (through any number of one-target links)."""
        own: dict[str, str | None] = {"chooser": model.choosers, "alt": model.alternatives_from}
        own |= dict.fromkeys(ZONE_NS, "zones")
        if model.choosers in self.decl.entities:  # as a run finds them: a link that is not there has no table
            others = {ns: table for ns, (table, _) in relations_of(self.decl, model.choosers).items()}
        else:
            others = self.aliases
        return {ns: own[ns] if ns in own else others.get(ns) for ns in {r.ns for r in refs}}

    def _no_link(self, chooser: str, ref: Ref) -> str:
        """What to say of hh.cars when no link from the choosers is called hh, with the links that have the column."""
        reached = relations_of(self.decl, chooser)
        have = sorted(ns for ns, (entity, _) in reached.items() if ref.name in self.known(entity))
        if have:
            links = f"; write {' or '.join(f'{ns}.{ref.name}' for ns in have)}"
        else:
            links = f"; they reach {', '.join(sorted(reached))}" if reached else ""
        return f"no link from {chooser} is called {ref.ns!r}{links}"

    def check_codes(self, where: str, model: ChoiceModel) -> None:
        """Comparisons in a spec with a value the column never holds (person.ptype == 9)."""
        refs = model.requires()
        tables = self._tables_of(model, refs)
        coded = {r for r in refs if self.decl.codes_of(tables[r.ns] or "", r.name)}
        exprs = [e for a in model.alternatives for e in (a.available, *(t.expr for t in a.terms))]
        exprs += [model.filter, *model.effective.values()]
        # by value_key, not by the text: an attribute it names can stand for another formula in each alternative
        for e in {e.value_key: e for e in exprs if e is not None and not coded.isdisjoint(e.refs)}.values():
            for node, value in cexpr.compared(e.tree):
                if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
                    continue
                entity = tables.get(node.value.id)
                for problem in self.decl.code_problem(entity or "", node.attr, value, ast.unparse(node)):
                    line = f"{where} {model.name}: {e.source!r} {problem}"
                    if line not in self.g.problems:
                        self.report(line)

    def links_read(self) -> tuple[Names, Names]:
        """The links a step goes by to other rows, once it is described, and those that its code or its settings only name,
        whose ids it may carry or look a row up by. It goes by those of its spec, of the formulas and the derived columns
        it reads, and of the paths in the texts of its Python and under with: (friend.age). The code of a kind or of an
        extension's step is not read here: it may read every derived column of a table that it reads whole."""
        t, tables, formulas, columns = self.touched, self.decl.entities, set(self.formulas), set[tuple[str, str]]()
        unseen, writes_rows = self.says is not None or not self.code.found, self.step.joins()
        given = {table: {name for at, name in t.reads if at == table} for table, _ in t.reads if table in tables}
        named: Names = set()
        for table in tables if t.any_table else given:
            told, names = _told(self.step.options.get("with"), table, tables), given.get(table, set())
            words, counted = self.words | _words(told), self.code.counted | _counted(told)
            formulas |= {(table, p) for p in self.paths | _paths(told) if self.decl.resolve_path(table, p, self.made)}
            for path in (name for name in names if "." in name):
                with suppress(SpecError):  # not one
                    cexpr.parse(path)
                    formulas.add((table, path))
            derived = tables[table].derived.keys()
            if ALL in names and unseen:
                names = names | derived
            if ALL in names or t.any_table:
                names = names | (derived & words)
            columns |= {(table, name) for name in names}
            if table not in given and table not in words:
                continue  # code that may read any table, and does not name this one
            for link in self.decl.links.values() if not writes_rows else ():
                at = (link.source, link.name)
                if link.source == table and (link.name in words or at in self.unseen):
                    named.add(at)
                elif link.target == table and link.back in counted:
                    named.add(at)
        links = followed(self.decl, formulas, columns)
        return links, named - links

    def check_refs(self, where: str, model: ChoiceModel, refs) -> None:
        tables = self._tables_of(model, refs)
        if model.choosers in self.decl.entities:
            ways = relations_of(self.decl, model.choosers)
            self.formulas |= {(model.choosers, f"{ways[r.ns][1]}.{r.name}") for r in refs if r.ns in ways}
        for r in sorted(refs, key=lambda r: (r.ns, r.name)):
            entity = tables[r.ns]
            if entity is None and r.ns in SKIM_NS:
                self.touched.read("skims", [r.skim])
            elif entity is None and r.ns not in ("alt", *GIVEN_NS) and model.choosers in self.decl.entities:
                self.report(
                    f"{where} {model.name}: {self._line(str(r))}reads {r}, but {self._no_link(model.choosers, r)}"
                )
            if entity is None or entity not in self.decl.entities:
                continue
            self.touched.read(entity, [r.name])
            known = self.known(entity)
            if r.name not in known:
                self.report(
                    f"{where} {model.name}: {self._line(str(r))}reads {r.ns}.{r.name}, "
                    f"which {entity} does not declare{near(r.name, known)}"
                )
        self.check_codes(where, model)
