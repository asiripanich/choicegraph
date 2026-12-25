"""ActivitySim's school escorting -> the steps that choicegraph has for it.

ActivitySim's one model is three choices, each with a spec and a preprocessor in school_escorting.yaml: how the children
of a household go to school (outbound), how they come home (inbound), and the way out again, knowing the way home
(outbound_cond). `stages` gives each as a model of its own. What ActivitySim's python does before, between and after them,
and in later models, are steps that the extension ships: wiring.yaml says where (school_escorting:).

The preprocessors are a hundred rows that build on each other, and most of their names are temporaries (_dist_school1_...),
so `as_columns` keeps those as columns: written out, each would hold all the ones before it.
"""

from __future__ import annotations

import ast
import re
from collections import Counter

from choicegraph.extensions.activitysim.escorting import WHO as WHO_IS_ESCORTED

from .configs import Configs
from .tables import Tables
from .translator import ImportError_, inlined

STAGES = ("outbound", "inbound", "outbound_cond")  # ActivitySim's names, in its order
WHO = {f"{role}_id{i}": f"{role}{i}" for role, n in (("child", 3), ("chauf", 2)) for i in range(1, n + 1)}
# The choice of each way -> the persons column that wiring.yaml has school_escort_tours order the children of a car by
ORDERED_BY = {"school_escorting_outbound": "time_home_to_school", "school_escorting_inbound": "time_home_to_school_pm"}
_IS_NAME = re.compile(r"[A-Za-z_]\w*")


def stages(yml: dict, cfgs: Configs, wired: dict) -> list[tuple[str, dict, dict]]:
    """(the extension's model, its yaml, what wiring.yaml says of it) for each choice. wired: wiring.yaml's
    school_escorting:."""
    alts = str(yml.get("ALTS"))
    path = cfgs.path(alts)
    if path is None:
        raise ImportError_(f"{alts} is not in the configs folders")
    columns = [c.strip() for c in path.read_text(encoding="utf-8").splitlines()[0].split(",")]
    out = []
    before: dict[str, str] = {}
    for stage in STAGES:
        given = {
            **{k: v for k, v in yml.items() if k in ("CONSTANTS", "LOGIT_TYPE")},
            "SPEC": yml.get(f"{stage.upper()}_SPEC", f"school_escorting_{stage}.csv"),  # ActivitySim's default names
            "COEFFICIENTS": yml.get(f"{stage.upper()}_COEFFICIENTS", f"school_escorting_coefficients_{stage}.csv"),
            "preprocessor": yml.get(f"preprocessor_{stage}"),
        }
        over = {
            "escorting": dict(before),
            "alternative_columns": alts,
            "names": {name: f"chooser.{link}" for name, link in WHO.items()},
            "spec": {"alternatives_from": "escort_alts", "files": {"escort_alts": alts}},
            **(wired.get(stage) or {}),
        }
        out.append((f"school_escorting_{stage}", given, over))
        # ActivitySim puts the alternative chosen at a stage on the households, for the stages after it
        before |= {f"{column}_{stage}": f"school_escorting_{stage}.{column}" for column in columns}
    return out


def participants(yml: dict) -> dict[str, float]:
    """The with: of the step that finds who is escorted and by whom: the numbers of the yaml that are not its own."""
    return {key: yml[key.upper()] for key, usual in WHO_IS_ESCORTED.items() if yml.get(key.upper(), usual) != usual}


def as_columns(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The rows with their temporaries as columns, _dist as dist, and a name that is given more than once as one column
    for each time (dist_1, dist_2, then dist). A row that only gives a column another name is left out."""
    times = Counter(target for target, _ in rows)
    plain = {target: target.lstrip("_") for target in times}
    shared = Counter(plain.values())
    seen: Counter[str] = Counter()
    now: dict[str, str] = {}
    out = []
    for target, expr in rows:
        expr = re.sub(r"(?<![\w.'\"])[A-Za-z_]\w*", lambda m: now.get(m[0], m[0]), expr)
        seen[target] += 1
        last = seen[target] == times[target]
        if _IS_NAME.fullmatch(expr) and (target.startswith("_") or not last):
            now[target] = expr
            continue
        # a zone that is only filled in for the skims (Annotator.filled) stays a temporary
        name = target if ".mode()" in expr or shared[plain[target]] > 1 else plain[target]
        now[target] = name if last else f"{name}_{seen[target]}"
        out.append((now[target], expr))
    return out


def wrapped(columns: dict[str, str], tours: dict[str, str]) -> tuple[dict[str, str], str]:
    """ActivitySim keeps the hours of a tour in one byte (int8), and an hour times the minutes in it overflows: 8 * 60 is
    -32. pandas turns the hours into floats where one of the choosers has no such tour, which is so for every child but
    the first: each household that chooses has a child 1 with a school tour. Returns the columns with child 1's hours in
    minutes as ActivitySim has them, and what the report says of it. tours: the persons columns of a tour's hours."""
    first = {c for c, text in columns.items() if text.startswith("child1.") and text[len("child1.") :] in tours}
    changed = []

    class Wrap(ast.NodeTransformer):
        def visit_BinOp(self, node: ast.BinOp) -> ast.expr:
            self.generic_visit(node)
            if isinstance(node.op, ast.Mult) and isinstance(node.left, ast.Name) and node.left.id in first:
                changed.append(ast.unparse(node))
                return ast.parse(f"({changed[-1]} + 128) % 256 - 128", mode="eval").body
            return node

    out = {c: ast.unparse(Wrap().visit(ast.parse(text, mode="eval").body)) for c, text in columns.items()}
    if not changed:
        return columns, ""
    return out, (
        f"`{changed[0]}` overflows in ActivitySim, which keeps a tour's hours in one byte: 8 * 60 reads as -32. It decides "
        "whether a household can make a second trip to a school. The import keeps it, so that the project chooses what "
        f"ActivitySim does. To mend it, write `{changed[0]}` for `({changed[0]} + 128) % 256 - 128` in the three "
        "models' prepare:"
    )


def child_order(columns: dict[str, str]) -> str:
    """What ActivitySim orders the children of a car by, time_home_to_school1 .. 3 of a stage's preprocessor: what the
    first says of child 1, said of a person."""
    name = "time_home_to_school1"
    if name not in columns:
        raise ImportError_(f"the preprocessor makes no {name}, which orders the children in a car")
    tree = ast.parse(columns[name], mode="eval").body
    for column, text in reversed(columns.items()):
        tree = inlined(tree, column, ast.parse(text, mode="eval").body)
    text = re.sub(r"\bchild1\.", "", ast.unparse(tree))
    if re.search(r"\b(child|chauf)\d", text):
        raise ImportError_(f"{name} reads more than its child: {text}")
    return text


def order_column(name: str, columns: dict[str, str], tables: Tables) -> None:
    """Give the persons the column that school_escort_tours orders them by on the way of these columns."""
    tables.need("persons", {name: child_order(columns)})
    if "home_zone_id" not in tables.all_columns("persons"):
        tables.need("persons", {"home_zone_id": "household.home_zone_id"})
