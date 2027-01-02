"""The spec of a joint choice (`type: activitysim.joint`): what its YAML says, checked. joint_choice.py says how it
chooses.

Spec (YAML), `type: activitysim.joint` (run by the `activitysim.cdap` kind):

    model: cdap
    type: activitysim.joint
    group: household_id          # member column with the group key
    member: person_id            # member id column
    order: cdap_rank             # members sorted by this within a group
    member_type: ptype           # member column used by interaction rules
    member_alternatives: [M, N, H]
    max_members: 5
    max_cardinality: 3
    member_model: cdap_indiv     # spec name (compiled model passed to compile_joint)
    overflow_model: cdap_extra   # optional
    coefficients: cdap.csv
    interactions:
      - {alt: H, types: [1, 1], coef: coef_H_11}
      - {alt: M, all_members: 3, coef: coef_M_xxx}
    interactions_min_group: 2    # groups smaller than this get member terms only
    constraint: "n('participate') > 1"

* `group_option` (optional) is a yes/no the group takes together with its combination
  (ActivitySim's CDAP joint tour option): every combination also comes with the option,
  labelled with `label` added (MMJ), where `requires` holds. Those alternatives add a
  second member model's utility, member by member (`member_model`, same member
  alternatives; a term on every alternative of one member is a group term), and each
  `terms` coefficient (from the member model's coefficients file, if it has one) where
  its count expression holds:

    group_option:
      label: J
      requires: "n('M') + n('N') >= 2"
      member_model: cdap_joint_tour.yaml
      terms:
        - {when: "n('M', member.adult) + n('N', member.adult) == 0", coef: coef_adults_home}
      skip_all_members: true   # ActivitySim adds all_members interactions to MMM, not MMMJ

Coefficients at or below -999 make the alternatives they touch unavailable
(the importer's convention for ActivitySim's -999 terms).
"""

from __future__ import annotations

import ast
from dataclasses import InitVar, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from choicegraph.extend import (
    BOOL,
    INT,
    STR,
    SpecError,
    apply_numpy,
    described,
    key_text,
    named_file,
    obj,
    read_spec_yaml,
)

TYPE = "activitysim.joint"


# ---------------------------------------------------------------- count expressions
_NODES = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.Call,
    ast.Name,
    ast.Attribute,
    ast.Constant,
    ast.Load,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
)


@dataclass(frozen=True)
class CountExpression:
    """A rule over a combination of member alternatives, written with counts: n('M') is how many members have M,
    n('M', member.adult) how many of those are adults, and group.<col> a column that a group's members share.
    `where` starts the message about an expression that is none of these."""

    text: str
    alternatives: tuple[str, ...]
    where: InitVar[str]
    _tree: ast.expr = field(init=False, repr=False, compare=False)

    def __post_init__(self, where: str) -> None:
        try:
            tree = ast.parse(self.text, mode="eval")
        except SyntaxError as exc:
            raise SpecError(f"{where}.constraint: {exc}") from None
        placed = set()  # the names and attributes that a node above them has checked
        for node in ast.walk(tree):  # a node comes before those inside it
            wrong = None
            if not isinstance(node, _NODES):
                wrong = f"{type(node).__name__} is not allowed"
            elif isinstance(node, ast.Call):
                func, first = node.func, node.args[0] if node.args else None
                if not (isinstance(func, ast.Name) and func.id in ("n", "where")):
                    wrong = "only n(alt[, member.col]) and where() can be called"
                elif func.id == "n":
                    known = isinstance(first, ast.Constant) and str(first.value) in self.alternatives
                    if not known or len(node.args) > 2 or not all(isinstance(a, ast.Attribute) for a in node.args[1:]):
                        wrong = "n() takes a member alternative and an optional member.<col>"
                    placed |= {id(a) for a in node.args[1:]}
                placed.add(id(func))
            elif isinstance(node, ast.Attribute):
                if not (isinstance(node.value, ast.Name) and node.value.id in ("member", "group")):
                    wrong = "data must be member.<col> or group.<col>"
                elif node.value.id == "member" and id(node) not in placed:
                    wrong = "member.<col> only inside n()"
                placed.add(id(node.value))
            elif isinstance(node, ast.Name) and id(node) not in placed:
                wrong = f"unknown name {node.id!r}"
            if wrong:
                raise SpecError(f"{where}.constraint: {wrong}")
        object.__setattr__(self, "_tree", tree.body)

    def __str__(self) -> str:
        return self.text

    @property
    def reads(self) -> set[str]:
        """The member columns it reads, as member.<col> or group.<col>."""
        return {node.attr for node in ast.walk(self._tree) if isinstance(node, ast.Attribute)}

    def holds(self, combinations: np.ndarray, members: pl.DataFrame, rows: np.ndarray) -> np.ndarray:
        """Where it holds, (groups, combinations). combinations: the place of each member's alternative among the
        alternatives (combinations, members of a group); rows: the rows of `members` that are each group's (groups,
        members of a group)."""
        shape = (len(rows), len(combinations))

        def value(node):
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.Attribute):  # of the group: its first member's
                return members[node.attr].gather(rows[:, 0]).to_numpy()[:, None]
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "n":
                args: list[Any] = node.args  # a member alternative and maybe member.<col>: __post_init__ checked them
                chosen = np.equal(combinations, self.alternatives.index(str(args[0].value)))
                if len(args) == 1:
                    return np.broadcast_to(chosen.sum(axis=1)[None, :], shape)
                flag = members[args[1].attr].to_numpy()[rows].astype(float)
                return flag @ chosen.T.astype(float)
            return apply_numpy(node, value)  # the operators every evaluator shares: expressions.py

        return np.broadcast_to(np.asarray(value(self._tree), dtype=bool), shape)


@dataclass(frozen=True)
class Interaction:
    alt: str
    types: tuple[str, ...] | None  # sorted member types; None = all-members rule
    size: int  # number of members in the interaction
    coef: str

    def __str__(self) -> str:
        who = f"all {self.size} members" if self.types is None else "+".join(self.types)
        return f"{self.alt}[{who}] * {self.coef}"


@dataclass(frozen=True)
class GroupOption:
    label: str
    requires: CountExpression | None = None
    member_model: str | None = None
    terms: tuple[tuple[CountExpression, str], ...] = ()  # (when, coef)
    skip_all_members: bool = False  # all_members interactions leave the option's alternatives out


@dataclass(frozen=True)
class JointSpec:
    name: str
    group: str
    member: str
    member_alternatives: tuple[str, ...]
    member_model: str
    order: str | None = None
    member_type: str | None = None
    max_members: int | None = None
    max_cardinality: int = 3
    interactions: tuple[Interaction, ...] = ()
    interactions_min_group: int = 1
    overflow_model: str | None = None
    constraint: CountExpression | None = None
    coefficients: str | None = None
    option: GroupOption | None = None

    def parameter_names(self) -> set[str]:
        return {r.coef for r in self.interactions} | {c for _, c in (self.option.terms if self.option else ())}

    def expression_reads(self) -> set[str]:
        """The member columns the count expressions read, in the constraint and in the group option's requires and
        terms."""
        rules = [self.constraint]
        if self.option is not None:
            rules += [self.option.requires, *(when for when, _ in self.option.terms)]
        return set().union(*(rule.reads for rule in rules if rule is not None))


# ---------------------------------------------------------------- spec
def parse_joint_spec(raw: dict) -> JointSpec:
    where = raw.get("model", "joint")
    if raw.get("type") != TYPE:
        raise SpecError(f"{where}: a joint spec needs type: {TYPE}")
    for key in ("group", "member", "member_alternatives", "member_model"):
        if not raw.get(key):
            raise SpecError(f"{where}: {key} is required")
    alts = tuple(str(a) for a in raw["member_alternatives"])
    if len(set(alts)) != len(alts):
        raise SpecError(f"{where}: member alternatives are listed more than once")
    maxcard = int(raw.get("max_cardinality", 3))
    rules = []
    for i, r in enumerate(raw.get("interactions") or []):
        w = f"{where}.interactions[{i}]"
        alt, coef = str(r.get("alt")), r.get("coef")
        if alt not in alts:
            raise SpecError(f"{w}: unknown member alternative {alt!r}")
        if not coef:
            raise SpecError(f"{w}: coef is required")
        coef = str(coef)[2:] if str(coef).startswith("p.") else str(coef)
        if "all_members" in r:
            if "types" in r:
                raise SpecError(f"{w}: give types or all_members, not both")
            rules.append(Interaction(alt, None, int(r["all_members"]), coef))
            continue
        types = tuple(sorted(map(key_text, r["types"])))
        if not 1 <= len(types) <= maxcard:
            raise SpecError(f"{w}: an interaction has 1 to max_cardinality ({maxcard}) members, got {len(types)}")
        rules.append(Interaction(alt, types, len(types), coef))
    if rules and any(r.types is not None for r in rules) and not raw.get("member_type"):
        raise SpecError(f"{where}: interactions by member type need member_type")
    seen = set()
    for r in rules:
        ident = (r.alt, r.types, r.size)
        if ident in seen:
            raise SpecError(f"{where}: interaction {r} is given twice")
        seen.add(ident)
    constraint = CountExpression(raw["constraint"], alts, where) if raw.get("constraint") else None
    option = _parse_option(raw.get("group_option"), alts, where)
    return JointSpec(
        name=where,
        group=raw["group"],
        member=raw["member"],
        member_alternatives=alts,
        member_model=raw["member_model"],
        order=raw.get("order"),
        member_type=raw.get("member_type"),
        max_members=raw.get("max_members"),
        max_cardinality=maxcard,
        interactions=tuple(rules),
        interactions_min_group=int(raw.get("interactions_min_group", 1)),
        overflow_model=raw.get("overflow_model"),
        constraint=constraint,
        coefficients=raw.get("coefficients"),
        option=option,
    )


def _parse_option(raw, alts, where: str) -> GroupOption | None:
    if raw is None:
        return None
    w = f"{where}.group_option"
    if (
        not isinstance(raw, dict)
        or not raw.get("label")
        or set(raw) - {"label", "requires", "member_model", "terms", "skip_all_members"}
    ):
        raise SpecError(f"{w}: takes label (required), requires, member_model, terms and skip_all_members")
    requires = CountExpression(str(raw["requires"]), alts, f"{w}.requires") if raw.get("requires") else None
    terms = []
    for i, t in enumerate(raw.get("terms") or []):
        if not isinstance(t, dict) or set(t) != {"when", "coef"}:
            raise SpecError(f"{w}.terms[{i}]: each term is {{when: <count expression>, coef: <name>}}")
        when, coef = CountExpression(str(t["when"]), alts, f"{w}.terms[{i}]"), str(t["coef"])
        terms.append((when, coef[2:] if coef.startswith("p.") else coef))
    if not raw.get("member_model") and not terms:
        raise SpecError(f"{w}: needs member_model or terms, or the option adds nothing")
    skip = raw.get("skip_all_members", False)
    if not isinstance(skip, bool):
        raise SpecError(f"{w}.skip_all_members: true or false")
    return GroupOption(str(raw["label"]), requires, raw.get("member_model"), tuple(terms), skip)


def load_joint_spec(path: str | Path, folders: tuple[Path, ...] = ()) -> JointSpec:
    path = Path(path)
    spec = parse_joint_spec(read_spec_yaml(path))
    if spec.coefficients:
        object.__setattr__(spec, "coefficients", str(named_file(path, spec.coefficients, folders)))
    return spec


# ---------------------------------------------------------------- the schema
SCHEMA = obj(
    {
        "model": STR,
        "type": {"enum": [TYPE]},
        "group": described(STR, "the link that puts people in one group, such as household", "Who choose together"),
        "member": described(STR, "the key column of one of the group", "One of them"),
        "member_alternatives": described(
            {"type": "array", "items": {"type": ["string", "integer"]}}, "what each member can do", "What each can do"
        ),
        "member_model": described(STR, "the spec file beside this one", "The model of one member"),
        "order": described(
            STR, "a column that says who of the group comes first; the first ones count one by one", "Who comes first"
        ),
        "member_type": described(STR, "the column whose values types: of the interactions name", "Type of a member"),
        "max_members": described(INT, "members after these choose alone", "Members who choose together"),
        "max_cardinality": described(
            {**INT, "default": 3}, "the most members that one interaction is about", "Members in one interaction"
        ),
        "interactions": {
            "title": "What they gain by doing the same",
            "description": "a term for members who choose alike, each {alt, coef, types or all_members}",
            "type": "array",
            "items": obj(
                {"alt": {"type": ["string", "integer"]}, "coef": STR, "types": {"type": "array"}, "all_members": INT}
            ),
        },
        "interactions_min_group": described(
            {**INT, "default": 1}, "smaller groups have no interactions", "Smallest group with interactions"
        ),
        "overflow_model": described(STR, "the spec file for the members after those", "The model of the others"),
        "constraint": described(
            STR,
            "a formula of the counts of each choice; only patterns where it is true are available",
            "Patterns allowed",
        ),
        "group_option": obj(
            {
                "label": described(STR, "what the option is called where the choices are written", "Its name"),
                "requires": described(
                    STR,
                    "a formula of the counts of each choice: the option is there where it is true",
                    "Where it is there",
                ),
                "member_model": described(
                    STR, "the spec file whose utility each member adds to it", "The model of what each one adds"
                ),
                "terms": described(
                    {"type": "array", "items": obj({"when": STR, "coef": STR}, ("when", "coef"))},
                    "what the whole group adds: a number (coef) where a formula of the counts (when) is true",
                    "What the group adds",
                ),
                "skip_all_members": described(
                    {**BOOL, "default": False},
                    "the interactions of all members are left out where the option is taken, as in ActivitySim",
                    "Leave out what a whole group gains",
                ),
            },
            ("label",),
            "one thing more that the whole group chooses, such as a joint tour",
        ),
        "coefficients": STR,
    },
    ("type", "group", "member", "member_alternatives", "member_model"),
    "one alternative for every member of a group at once (type: activitysim.joint)",
)
