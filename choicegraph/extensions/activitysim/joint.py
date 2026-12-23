"""Joint choices over the members of a group.

A *joint* model chooses one alternative for every member of a group at once
(a household's daily activity pattern, the set of household members who go on
a joint tour). Its alternatives are generated, not listed: they are all
combinations of the member alternatives for a group of that size, so a
household of 3 choosing from M/N/H has 27 joint alternatives.

    U(group, (a_1 .. a_s)) =  sum_i  u_i(a_i)                          member terms
                            + sum_{S, rule}  beta_rule * 1[types(S) = rule.types
                                                         and a_j = rule.alt for j in S]
                                                                       interaction terms
                            + sum_{rule: all members}  beta_rule * 1[a_j = rule.alt for all j]

* member terms  u_i(a) come from an ordinary member-level choicegraph model
  (`member_model`), so they are written, imported, explained and estimated
  like any other spec;
* interaction terms are declared as data: for subsets S of 1..`max_cardinality`
  members whose (sorted) member types equal `types`, a coefficient applies to
  every joint alternative in which all of S take `alt`. A rule with
  `all_members: k` applies to groups of exactly k modelled members when all of
  them take `alt`;
* `max_members` caps how many members enter the joint choice (members sorted by
  `order`); the others are "overflow" members and get their alternative from a
  separate member-level model (`overflow_model`), independently;
* `constraint` (optional) removes joint alternatives that break a rule over the
  combination, written with counts: n('participate'), n('participate',
  member.adult), group.composition. A Monte Carlo "draw members independently,
  repeat until the combination is valid" scheme is the same distribution as a
  choice among the valid joint alternatives with U = sum of member utilities,
  which is what this computes exactly.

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
import itertools
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extend import (
    BOOL,
    INT,
    METHOD,
    STR,
    WORKING_COPIES,
    ChoiceModel,
    ChoiceResult,
    CompiledModel,
    DataContext,
    DataError,
    ExtensionModel,
    RandomStreams,
    SpecError,
    StepStream,
    alt_keys,
    apply_numpy,
    as_coef_table,
    check_bind,
    compile_model,
    described,
    load_spec,
    named_file,
    logsumexp,
    obj,
    pick,
    pick_with_errors,
    read_spec_yaml,
    row_chunks,
)

TYPE = "activitysim.joint"
UNAVAILABLE = -999.0
MAX_JOINT_ALTERNATIVES = 1 << 16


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
    requires: str | None = None
    member_model: str | None = None
    terms: tuple[tuple[str, str], ...] = ()  # (when, coef)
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
    constraint: str | None = None
    coefficients: str | None = None
    option: GroupOption | None = None

    def parameter_names(self) -> set[str]:
        return {r.coef for r in self.interactions} | {c for _, c in (self.option.terms if self.option else ())}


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
        types = tuple(sorted(str(t) for t in r["types"]))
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
    constraint = raw.get("constraint")
    if constraint:
        _check_constraint(constraint, alts, where)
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
    if raw.get("requires"):
        _check_constraint(str(raw["requires"]), alts, f"{w}.requires")
    terms = []
    for i, t in enumerate(raw.get("terms") or []):
        if not isinstance(t, dict) or set(t) != {"when", "coef"}:
            raise SpecError(f"{w}.terms[{i}]: each term is {{when: <count expression>, coef: <name>}}")
        _check_constraint(str(t["when"]), alts, f"{w}.terms[{i}]")
        coef = str(t["coef"])
        terms.append((str(t["when"]), coef[2:] if coef.startswith("p.") else coef))
    if not raw.get("member_model") and not terms:
        raise SpecError(f"{w}: needs member_model or terms, or the option adds nothing")
    skip = raw.get("skip_all_members", False)
    if not isinstance(skip, bool):
        raise SpecError(f"{w}.skip_all_members: true or false")
    return GroupOption(str(raw["label"]), raw.get("requires"), raw.get("member_model"), tuple(terms), skip)


def load_joint_spec(path: str | Path, folders: tuple[Path, ...] = ()) -> JointSpec:
    path = Path(path)
    spec = parse_joint_spec(read_spec_yaml(path))
    if spec.coefficients:
        object.__setattr__(spec, "coefficients", str(named_file(path, spec.coefficients, folders)))
    return spec


# ---------------------------------------------------------------- the model on the core
SCHEMA = obj(
    {
        "model": STR,
        "type": {"enum": [TYPE]},
        "group": STR,
        "member": STR,
        "member_alternatives": {"type": "array", "items": {"type": ["string", "integer"]}},
        "member_model": described(STR, "the spec file beside this one"),
        "order": {},
        "member_type": STR,
        "max_members": INT,
        "max_cardinality": INT,
        "interactions": {
            "type": "array",
            "items": obj(
                {"alt": {"type": ["string", "integer"]}, "coef": STR, "types": {"type": "array"}, "all_members": INT}
            ),
        },
        "interactions_min_group": INT,
        "overflow_model": STR,
        "constraint": STR,
        "group_option": obj(
            {
                "label": STR,
                "requires": STR,
                "member_model": STR,
                "terms": {"type": "array", "items": obj({"when": STR, "coef": STR}, ("when", "coef"))},
                "skip_all_members": BOOL,
            },
            ("label",),
        ),
        "coefficients": STR,
    },
    ("model", "type", "group", "member", "member_alternatives", "member_model"),
    "one alternative for every member of a group at once (type: activitysim.joint)",
)


class JointModel(ExtensionModel):
    """A `type: activitysim.joint` spec: one alternative for every member of a group at once.
    Its member, overflow and group option models are spec files beside it."""

    SCHEMA = SCHEMA

    def __init__(
        self,
        spec: JointSpec,
        member: ChoiceModel,
        overflow: ChoiceModel | None = None,
        option: ChoiceModel | None = None,
    ):
        self.spec, self.member, self.overflow, self.option = spec, member, overflow, option

    @property
    def name(self) -> str:  # type: ignore[override]  # a property here, a plain attribute on the base class
        return self.spec.name

    @property
    def choosers(self) -> str:  # type: ignore[override]  # likewise
        return self.member.choosers

    @classmethod
    def load(cls, path: Path, folders: tuple[Path, ...] = ()) -> JointModel:
        spec = load_joint_spec(path, folders)

        def part(ref, key):
            file = named_file(path, ref, folders)
            if file.suffix not in (".yaml", ".yml") or not file.exists():
                raise SpecError(
                    f"{spec.name}: {key} names a spec file beside {path.name}, "
                    f"e.g. {key}: cdap_indiv.yaml; {ref!r} is not one"
                )
            return load_spec(file, folders=folders)

        member = part(spec.member_model, "member_model")
        overflow = part(spec.overflow_model, "overflow_model") if spec.overflow_model else None
        option_ref = spec.option.member_model if spec.option else None
        option = part(option_ref, "group_option.member_model") if option_ref else None
        for key, other in (("overflow_model", overflow), ("group_option.member_model", option)):
            if other is not None and other.choosers != member.choosers:
                raise SpecError(f"{spec.name}: {key} chooses for {other.choosers}, member_model for {member.choosers}")
        return cls(spec, member, overflow, option)

    def parts(self) -> list[ChoiceModel]:
        """The member, overflow and group option models."""
        return [self.member, *(m for m in (self.overflow, self.option) if m is not None)]

    def specs(self) -> list:
        return [self.spec, *self.parts()]

    def compile(self) -> CompiledJoint:
        return compile_joint(
            self.spec,
            compile_model(self.member),
            overflow=compile_model(self.overflow) if self.overflow else None,
            option=compile_model(self.option) if self.option else None,
        )

    def filled_by_kind(self) -> set[str]:
        """The kind ranks the members into the column `order:` names."""
        return {self.spec.order} if self.spec.order else set()

    def check(self, known: set[str] | None, key: str | None) -> tuple[list[str], list[str], set[str]]:
        sp = self.spec
        detail = [f"{self.choosers} choose {', '.join(sp.member_alternatives)} together by {sp.group} (joint)"]
        problems: list[str] = []
        if known is not None:
            if sp.group not in known:
                problems.append(f"group {sp.group!r} is not a link or column of {self.choosers}")
            if sp.member != key:
                problems.append(f"member {sp.member!r} should be {self.choosers}'s key {key!r}")
            for col in (sp.order, sp.member_type):
                if col and col not in known | self.filled_by_kind():
                    problems.append(f"reads {self.choosers}.{col}, which {self.choosers} does not declare")
            for col in sorted(self.expression_reads() - self.filled_by_kind()):
                if col not in known:
                    problems.append(f"reads {self.choosers}.{col}, which {self.choosers} does not declare")
        return detail, problems, {c for c in (sp.group, sp.member_type, sp.order) if c} | self.expression_reads()

    def expression_reads(self) -> set[str]:
        """The member columns the count expressions read: member.<col> and group.<col> in
        the constraint and in the group option's requires and terms."""
        sp, op = self.spec, self.spec.option
        sources = [sp.constraint, *((op.requires, *(w for w, _ in op.terms)) if op else ())]
        return {
            node.attr
            for src in sources
            if src
            for node in ast.walk(ast.parse(src, mode="eval"))
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
        }


def run_joint(
    model: JointModel, compiled, ctx, members: pl.DataFrame, *, streams: RandomStreams, kind: str = "micro"
) -> ChoiceResult:
    """Every group's members choose together; one logged row per member, keyed by member,
    with the member's marginal probability of its alternative and the group's logsum."""
    sp = model.spec
    if kind != "micro":
        raise SpecError(
            f"{sp.name}: type: activitysim.joint draws one combination per group, so it runs in micro mode only"
        )
    for col in (sp.group, sp.member):
        if col not in members.columns:
            raise SpecError(f"{sp.name}: joint choice reads {model.choosers}.{col}, which is missing")
    members = members.filter(pl.col(sp.group).is_not_null())
    labels = list(sp.member_alternatives)
    if not members.height:
        none = np.array([], dtype=np.int64)
        return ChoiceResult(
            sp.name,
            model.choosers,
            none,
            none,
            none.astype(float),
            none.astype(float),
            none.astype(float),
            kind,
            labels=labels,
        )
    eet = METHOD.get() == "eet"
    stream = streams.step(sp.name)
    parts = [
        _joint_part(sp, compiled.bind(ctx, part), part, stream, eet)
        for part in row_chunks(members.sort(sp.group), _member_bytes(compiled), together=sp.group)
    ]
    return ChoiceResult(
        sp.name,
        model.choosers,
        np.concatenate([p[0] for p in parts]),
        np.concatenate([p[1] for p in parts]),
        np.concatenate([p[2] for p in parts]),
        np.concatenate([p[3] for p in parts]),
        np.concatenate([p[4] for p in parts]),
        kind,
        labels=labels,
        groups=pl.concat([p[5] for p in parts]),
        margin=np.concatenate([p[6] for p in parts]) if eet else None,
    )


def _member_bytes(compiled: CompiledJoint) -> int:
    """What one member costs in a chunk: a group's utilities are one row of A^members joint
    alternatives (a few working copies), shared by its members, plus a little for each member.
    Draws are keyed on the group, so where the chunks are cut changes no choice."""
    sp = compiled.spec
    A, m = len(sp.member_alternatives), sp.max_members or 1
    return 8 * (WORKING_COPIES * max(A, A**m // m) + 64)


def _joint_part(sp, bound, members: pl.DataFrame, stream, eet: bool) -> tuple:
    """One chunk of whole groups chosen: the member arrays of the result and the groups' frame."""
    chosen, groups = bound.choose(stream, METHOD.get())
    P = bound.member_probabilities()
    t = (
        chosen.select(sp.member, sp.group, pl.col(sp.name).alias("_member_alt"), *(["margin"] if eet else []))
        .join(P, on=[sp.group, sp.member])
        .join(bound.logsums(), on=sp.group, how="left")
        .join(members.select(sp.member, *(["weight"] if "weight" in members.columns else [])), on=sp.member)
    )
    labels = list(sp.member_alternatives)
    option = t["_member_alt"].replace_strict({a: i for i, a in enumerate(labels)}, return_dtype=pl.Int64).to_numpy()
    prob = t.select(pl.coalesce([pl.when(pl.col("_member_alt") == a).then(pl.col(a)) for a in labels]))
    w = t["weight"].to_numpy().astype(float) if "weight" in t.columns else np.ones(t.height)
    return (
        t[sp.member].to_numpy().astype(np.int64),
        option,
        prob.to_series().to_numpy().astype(float),
        t["logsum"].fill_null(0.0).to_numpy(),
        w,
        groups,
        t["margin"].to_numpy() if eet else None,
    )


# ---------------------------------------------------------------- constraint expressions
_C_NODES = (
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


def _check_constraint(src: str, alts, where: str) -> None:
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        raise SpecError(f"{where}.constraint: {exc}") from None
    for node in ast.walk(tree):
        if not isinstance(node, _C_NODES):
            raise SpecError(f"{where}.constraint: {type(node).__name__} is not allowed")
        if isinstance(node, ast.Call):
            if not (isinstance(node.func, ast.Name) and node.func.id in ("n", "where")):
                raise SpecError(f"{where}.constraint: only n(alt[, member.col]) and where() can be called")
            if node.func.id == "n":
                a = node.args[0] if node.args else None
                if not (isinstance(a, ast.Constant) and str(a.value) in alts) or len(node.args) > 2:
                    raise SpecError(f"{where}.constraint: n() takes a member alternative and an optional member.<col>")
        if isinstance(node, ast.Attribute) and not (
            isinstance(node.value, ast.Name) and node.value.id in ("member", "group")
        ):
            raise SpecError(f"{where}.constraint: data must be member.<col> or group.<col>")
        if isinstance(node, ast.Name) and node.id not in ("n", "where", "member", "group"):
            raise SpecError(f"{where}.constraint: unknown name {node.id!r}")


# ---------------------------------------------------------------- compile / bind
@dataclass
class CompiledJoint:
    spec: JointSpec
    member: CompiledModel
    coefficients: dict
    overflow: CompiledModel | None = None
    option: CompiledModel | None = None

    def bind(self, ctx: DataContext, members: pl.DataFrame) -> "BoundJoint":
        check_bind(self.spec.name)
        return BoundJoint(self, ctx, members)

    # what a calibration reads and changes (core.calibrate, core.project.with_rows)
    @property
    def coefficient_table(self) -> pl.DataFrame:
        """The cells a calibration may move: the member model's coefficients (its file holds the interactions too)."""
        return self.member.coefficients

    @property
    def coefficients_path(self) -> str | None:
        return self.member.spec.coefficients

    def models(self) -> list[CompiledModel]:
        """The member, overflow and group option models."""
        return [m for m in (self.member, self.overflow, self.option) if m is not None]

    def with_rows(self, model_rows, file_rows) -> "CompiledJoint":
        """This model with coefficient rows changed: model_rows(model) is each part model with its file's rows
        changed, file_rows(path) the changed rows of a file (name, index, value) or None; an interaction's
        or the group option's coefficient takes its plain row."""
        member = model_rows(self.member)
        overflow = model_rows(self.overflow) if self.overflow is not None else None
        option = model_rows(self.option) if self.option is not None else None
        values = dict(self.coefficients)
        for path in {p for p in (self.spec.coefficients, *(m.spec.coefficients for m in self.models())) if p}:
            hit = file_rows(path)
            if hit is None:
                continue
            for name, index, value in hit.select("name", "index", "value").iter_rows():
                if name in values and (index or "") in ("", "*"):  # a plain row: no keys, no alternative
                    values[name] = float(value)
        return replace(self, coefficients=values, member=member, overflow=overflow, option=option)


def compile_joint(
    spec: JointSpec,
    member: CompiledModel,
    coefficients=None,
    overflow: CompiledModel | None = None,
    option: CompiledModel | None = None,
) -> CompiledJoint:
    if tuple(map(str, member.spec.alternative_names)) != spec.member_alternatives:
        raise SpecError(
            f"{spec.name}: member model alternatives {member.spec.alternative_names} "
            f"differ from member_alternatives {spec.member_alternatives}"
        )
    if overflow is not None and tuple(map(str, overflow.spec.alternative_names)) != spec.member_alternatives:
        raise SpecError(f"{spec.name}: overflow model alternatives differ from member_alternatives")
    if (option is not None) != bool(spec.option and spec.option.member_model):
        raise SpecError(f"{spec.name}: group_option.member_model and the compiled option model go together")
    if option is not None and tuple(map(str, option.spec.alternative_names)) != spec.member_alternatives:
        raise SpecError(f"{spec.name}: group_option member model alternatives differ from member_alternatives")
    if spec.max_members and len(spec.member_alternatives) ** spec.max_members > MAX_JOINT_ALTERNATIVES:
        raise SpecError(
            f"{spec.name}: {len(spec.member_alternatives)}^{spec.max_members} joint alternatives is too many"
        )
    values = {}
    needed = spec.parameter_names()
    if option is not None and spec.option is not None:  # the option's terms read its member model's file
        have_option = _plain_values(option.coefficients)
        for _, coef in spec.option.terms:
            if coef not in have_option:
                raise SpecError(
                    f"{spec.name}: group_option term {coef} is missing from {option.spec.name}'s coefficients"
                )
            values[coef] = have_option[coef]
        needed = needed - set(values)
    if needed:
        src = coefficients if coefficients is not None else spec.coefficients
        if src is None:
            raise SpecError(f"{spec.name}: interactions and group_option terms need a coefficients file")
        table = as_coef_table(src)
        have = _plain_values(table)
        missing = sorted(needed - set(have))
        if missing:
            raise SpecError(f"{spec.name}: coefficients missing from file: {missing}")
        values |= {n: have[n] for n in needed}
    return CompiledJoint(spec, member, values, overflow, option)


def _plain_values(table) -> dict[str, float]:
    """The coefficients read without keys or alternative columns, by name."""
    return {n: v for n, idx, v, column in table.iter_rows() if idx in ("", "*") and not column}


class BoundJoint:
    """A joint model bound to a member table (one row per member, any order).

    Members are sorted by group then `order`; the first `max_members` of each
    group are modelled jointly, the rest are overflow members. Results come per
    group size class: groups whose modelled members number s share the 3^s
    alternative set.
    """

    def __init__(self, compiled: CompiledJoint, ctx: DataContext, members: pl.DataFrame):
        sp = compiled.spec
        self.compiled, self.spec, self.ctx = compiled, sp, ctx
        keys = [sp.group] + ([sp.order] if sp.order else []) + [sp.member]
        m = members.sort(keys)
        pos = m.select(pl.int_range(pl.len()).over(sp.group).alias("_pos"))["_pos"].to_numpy()
        modelled = pos < sp.max_members if sp.max_members else np.ones(m.height, bool)
        self.members = m.with_columns(pl.Series("_pos", pos), pl.Series("_modelled", modelled))
        self.modelled = self.members.filter(pl.col("_modelled"))
        self.overflow_members = self.members.filter(~pl.col("_modelled"))
        if self.overflow_members.height and compiled.overflow is None:
            raise DataError(
                f"{sp.name}: {self.overflow_members.height} members beyond max_members and no overflow_model"
            )
        self.A = len(sp.member_alternatives)
        # member utilities (n_modelled x A), -inf where unavailable
        ids = {**ctx.ids}
        mctx = ctx.with_table(
            compiled.member.spec.choosers, self.modelled, ids.get(compiled.member.spec.choosers, sp.member)
        )
        self._member_bound = compiled.member.bind(mctx, self.modelled, apply_filter=False)
        self.member_utilities = self._member_bound.utilities()
        self.option_utilities = None  # (n_modelled x A): the group option's member terms
        if compiled.option is not None:
            octx = ctx.with_table(
                compiled.option.spec.choosers, self.modelled, ids.get(compiled.option.spec.choosers, sp.member)
            )
            self.option_utilities = compiled.option.bind(octx, self.modelled, apply_filter=False).utilities()
        # groups by size class
        g = self.modelled[sp.group].to_numpy()
        starts = np.flatnonzero(np.r_[True, g[1:] != g[:-1]])
        sizes = np.diff(np.r_[starts, len(g)])
        self.classes: dict[int, dict] = {}
        for s in sorted(set(sizes.tolist())):
            sel = sizes == s
            rows = starts[sel][:, None] + np.arange(s)[None, :]  # member row positions
            alts = np.array(list(itertools.product(range(self.A), repeat=s)), dtype=np.int8).reshape(-1, s)
            option = np.zeros(len(alts), bool)
            if sp.option is not None:  # every combination again, with the option taken
                alts, option = np.vstack([alts, alts]), np.r_[option, ~option]
            self.classes[s] = {"groups": g[starts[sel]], "rows": rows, "alts": alts, "option": option}
        self._U: dict[int, np.ndarray] = {}

    # ---- utilities ----------------------------------------------------------
    def alternative_labels(self, s: int) -> list[str]:
        names, c = self.spec.member_alternatives, self.classes[s]
        sep = "" if all(len(a) == 1 for a in names) else ","
        label = self.spec.option.label if self.spec.option else ""
        return [sep.join(names[i] for i in row) + (label if opt else "") for row, opt in zip(c["alts"], c["option"])]

    def _member_part(self, s: int, utilities: np.ndarray | None = None) -> np.ndarray:
        c = self.classes[s]
        Um = (self.member_utilities if utilities is None else utilities)[c["rows"]]  # (G, s, A)
        U = np.zeros((len(c["groups"]), len(c["alts"])))
        for i in range(s):
            U += Um[:, i, :][:, c["alts"][:, i]]
        return U

    def _interaction_terms(self, s: int):
        """Yield (rule, group mask, alternative mask) for every interaction that applies in class s."""
        sp, c = self.spec, self.classes[s]
        if s < sp.interactions_min_group or not sp.interactions:
            return
        alt_ix = {a: i for i, a in enumerate(sp.member_alternatives)}
        by_key: dict[tuple, list[Interaction]] = {}
        for r in sp.interactions:
            if r.types is not None:
                by_key.setdefault(r.types, []).append(r)
        if sp.member_type:
            T = self.modelled[sp.member_type].cast(pl.String).to_numpy()[c["rows"]]  # (G, s)
        for k in range(1, min(s, sp.max_cardinality) + 1):
            for S in itertools.combinations(range(s), k):
                keys = np.sort(T[:, list(S)], axis=1)
                joined = np.array(["\x1f".join(row) for row in keys]) if len(keys) else np.array([], dtype=str)
                for key in set(joined.tolist()):
                    rules = by_key.get(tuple(key.split("\x1f")))
                    if not rules:
                        continue
                    gmask = joined == key
                    for r in rules:
                        amask = (c["alts"][:, list(S)] == alt_ix[r.alt]).all(axis=1)
                        yield r, S, gmask, amask
        for r in sp.interactions:
            if r.types is None and r.size == s:
                amask = (c["alts"] == alt_ix[r.alt]).all(axis=1)
                if sp.option is not None and sp.option.skip_all_members:
                    amask &= ~c["option"]
                yield r, tuple(range(s)), np.ones(len(c["groups"]), bool), amask

    def utilities(self, s: int) -> np.ndarray:
        """Joint utilities for size class s, shape (groups, A^s); -inf = unavailable."""
        if s in self._U:
            return self._U[s]
        U = self._member_part(s)
        avail = np.ones_like(U, dtype=bool)
        for r, _S, gmask, amask in self._interaction_terms(s):
            beta = self.compiled.coefficients[r.coef]
            if beta <= UNAVAILABLE:
                avail[np.ix_(gmask, amask)] = False
            else:
                U[np.ix_(gmask, amask)] += beta
        if self.spec.constraint:
            avail &= self._constraint(s)
        op = self.spec.option
        if op is not None:
            opt = self.classes[s]["option"]
            if self.option_utilities is not None:
                U[:, opt] += self._member_part(s, self.option_utilities)[:, opt]
            for when, coef in op.terms:
                beta = self.compiled.coefficients[coef]
                hit = self._constraint(s, when) & opt[None, :]
                if beta <= UNAVAILABLE:
                    avail &= ~hit
                else:
                    U += np.where(hit, beta, 0.0)
            if op.requires:
                avail &= ~opt[None, :] | self._constraint(s, op.requires)
        if np.isnan(U.sum()) and (blank := avail & np.isnan(U)).any():  # (-inf and +inf also sum to NaN)
            raise DataError(
                f"{self.spec.name}: {int(blank.any(axis=1).sum())} groups have blank utilities (NaN), "
                f"e.g. {self.classes[s]['groups'][blank.any(axis=1)][:5].tolist()}"
            )
        U = np.where(avail & np.isfinite(U), U, -np.inf)
        stranded = ~np.isfinite(U).any(axis=1)
        if stranded.any():
            raise DataError(
                f"{self.spec.name}: {int(stranded.sum())} groups have no available joint "
                f"alternative, e.g. {self.classes[s]['groups'][stranded][:5].tolist()}"
            )
        self._U[s] = U
        return U

    def _constraint(self, s: int, src: str | None = None) -> np.ndarray:
        """Where a count expression (the spec's constraint, or src) holds: (groups, alternatives)."""
        c, sp = self.classes[s], self.spec
        alt_ix = {a: i for i, a in enumerate(sp.member_alternatives)}
        first = self.modelled[c["rows"][:, 0]] if len(c["groups"]) else self.modelled.head(0)

        def ev(node):
            if isinstance(node, ast.Expression):
                return ev(node.body)
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.Attribute):
                if node.value.id == "group":
                    return first[node.attr].to_numpy()[:, None]
                raise SpecError(f"{sp.name}.constraint: member.<col> only inside n()")
            if isinstance(node, ast.Call) and node.func.id == "n":  # the count of members who chose an alternative
                chosen = c["alts"] == alt_ix[str(node.args[0].value)]  # (J, s)
                if len(node.args) == 1:
                    return np.broadcast_to(chosen.sum(axis=1)[None, :], (len(c["groups"]), len(c["alts"])))
                col = node.args[1].attr
                flag = self.modelled[col].to_numpy()[c["rows"]].astype(float)  # (G, s)
                return flag @ chosen.T.astype(float)
            if isinstance(node, ast.Call | ast.BoolOp | ast.UnaryOp | ast.BinOp | ast.Compare):
                return apply_numpy(node, ev)  # the operators every evaluator shares: expressions.py
            raise SpecError(f"{sp.name}.constraint: unsupported {type(node).__name__}")

        src = src or sp.constraint
        assert src is not None
        res = ev(ast.parse(src, mode="eval"))
        return np.broadcast_to(np.asarray(res, dtype=bool), (len(c["groups"]), len(c["alts"])))

    # ---- outputs ------------------------------------------------------------
    def probabilities(self, s: int) -> np.ndarray:
        U = self.utilities(s)
        return np.exp(U - logsumexp(U)[:, None])

    def logsums(self) -> pl.DataFrame:
        """Logsum of the joint choice per group."""
        frames = [
            pl.DataFrame({self.spec.group: c["groups"], "logsum": logsumexp(self.utilities(s))})
            for s, c in self.classes.items()
        ]
        return pl.concat(frames).sort(self.spec.group)

    def member_probabilities(self) -> pl.DataFrame:
        """Marginal probability of each member alternative per member (expected values for
        fractional runs). Overflow members get their overflow model probabilities."""
        sp = self.spec
        out = np.zeros((self.modelled.height, self.A))
        for s, c in self.classes.items():
            P = self.probabilities(s)
            for i in range(s):
                for a in range(self.A):
                    out[c["rows"][:, i], a] = P[:, c["alts"][:, i] == a].sum(axis=1)
        frames = [
            self.modelled.select(sp.group, sp.member).with_columns(
                **{a: out[:, j] for j, a in enumerate(sp.member_alternatives)}
            )
        ]
        if self.overflow_members.height:
            Po = self._overflow_bound().probabilities()
            frames.append(
                self.overflow_members.select(sp.group, sp.member).with_columns(
                    **{a: Po[:, j] for j, a in enumerate(sp.member_alternatives)}
                )
            )
        return pl.concat(frames).sort(sp.group, sp.member)

    def _overflow_bound(self):
        ov = self.compiled.overflow
        octx = self.ctx.with_table(
            ov.spec.choosers, self.overflow_members, self.ctx.ids.get(ov.spec.choosers, self.spec.member)
        )
        return ov.bind(octx, self.overflow_members, apply_filter=False)

    def choose(self, streams: RandomStreams | StepStream, method: str = "eet") -> tuple[pl.DataFrame, pl.DataFrame]:
        """Each group's joint choice. Returns (members: member id, group, alternative,
        position, modelled) and (groups: group id, joint alternative label). Draws are keyed
        on the group id (joint choice) and the member id (overflow members).

        method "eet" chooses with explicit error terms: the group takes the combination with
        the highest utility plus error, the error keyed by the group and the combination's
        label (its members' alternatives in rank order), an overflow member's by the member
        and the alternative's name. Both tables then carry `margin`, how far ahead of the
        runner-up the choice came (a member's is its group's, or its own in the overflow)."""
        if method not in ("monte_carlo", "eet"):
            raise ValueError(f"unknown method {method!r}")
        sp = self.spec
        stream = streams.step(sp.name) if isinstance(streams, RandomStreams) else streams
        names = np.asarray(sp.member_alternatives, dtype=object)
        member_choice = np.empty(self.modelled.height, dtype=object)
        member_margin = np.full(self.modelled.height, np.nan)
        groups: list[np.ndarray] = []
        labels: list[str] = []
        taken: list[np.ndarray] = []
        margins: list[np.ndarray] = []
        for s, c in self.classes.items():
            if method == "eet":
                keys = alt_keys(np.asarray(self.alternative_labels(s), dtype=object))
                idx, ahead = pick_with_errors(self.utilities(s), c["groups"], keys, stream)
                margins.append(ahead)
                member_margin[c["rows"]] = ahead[:, None]
            else:
                idx = pick(self.probabilities(s), stream.uniform(c["groups"])[:, 0])
            chosen = c["alts"][idx]  # (G, s)
            for i in range(s):
                member_choice[c["rows"][:, i]] = names[chosen[:, i]]
            groups.append(c["groups"])
            taken.append(c["option"][idx])
            lab = self.alternative_labels(s)
            labels.extend(lab[j] for j in idx)
        eet = [pl.Series("margin", member_margin)] if method == "eet" else []
        out = [
            self.modelled.select(sp.group, sp.member, "_pos").with_columns(
                pl.Series(sp.name, member_choice.astype(str)), pl.lit(True).alias("modelled"), *eet
            )
        ]
        if self.overflow_members.height:
            ostream = StepStream(stream.key ^ np.uint64(0x5BD1E995))
            if method == "eet":
                picked, ahead = self._overflow_bound().pick_with_errors(ostream)
                eet = [pl.Series("margin", ahead)]
            else:
                u = ostream.uniform(self.overflow_members[sp.member].to_numpy())[:, 0]
                picked = pick(self._overflow_bound().probabilities(), u)
            out.append(
                self.overflow_members.select(sp.group, sp.member, "_pos").with_columns(
                    pl.Series(sp.name, names[picked].astype(str)), pl.lit(False).alias("modelled"), *eet
                )
            )
        members = pl.concat(out).rename({"_pos": "position"}).sort(sp.group, "position")
        gtab = pl.DataFrame(
            {
                sp.group: np.concatenate(groups) if groups else np.array([]),
                "pattern": labels,
                "option": np.concatenate(taken) if taken else np.array([], bool),
                **({"margin": np.concatenate(margins) if margins else np.array([])} if method == "eet" else {}),
            }
        ).sort(sp.group)
        return members, gtab

    def explain(self, group_id) -> pl.DataFrame:
        """Term-by-term utility of every joint alternative for one group."""
        sp = self.spec
        for s, c in self.classes.items():
            hit = np.flatnonzero(c["groups"] == group_id)
            if len(hit):
                g = int(hit[0])
                break
        else:
            raise DataError(f"{sp.name}: group {group_id} not bound")
        labels = self.alternative_labels(s)
        rows = []
        Um = self.member_utilities[c["rows"][g]]
        mids = self.modelled[sp.member].to_numpy()[c["rows"][g]]
        for i in range(s):
            for j, lab in enumerate(labels):
                rows.append(
                    (
                        lab,
                        f"member {mids[i]} ({sp.member_alternatives[c['alts'][j, i]]})",
                        float(Um[i, c["alts"][j, i]]),
                    )
                )
        for r, S, gmask, amask in self._interaction_terms(s):
            if gmask[g]:
                beta = self.compiled.coefficients[r.coef]
                who = ",".join(str(mids[i]) for i in S)
                for jj in np.flatnonzero(amask):
                    rows.append((labels[jj], f"{r} on members {who}", beta))
        op = self.spec.option
        if op is not None:
            opt = np.flatnonzero(c["option"])
            if self.option_utilities is not None:
                Uo = self.option_utilities[c["rows"][g]]
                for i in range(s):
                    for k in opt:
                        a = sp.member_alternatives[c["alts"][k, i]]
                        rows.append((labels[k], f"{op.label}: member {mids[i]} ({a})", float(Uo[i, c["alts"][k, i]])))
            for when, coef in op.terms:
                hit = self._constraint(s, when)[g]
                for k in opt[hit[opt]]:
                    rows.append((labels[k], f"{op.label}: {when} * {coef}", self.compiled.coefficients[coef]))
        U, P = self.utilities(s)[g], self.probabilities(s)[g]
        for j, lab in enumerate(labels):
            rows.append((lab, "= utility", float(U[j])))
            rows.append((lab, "= probability", float(P[j])))
        return pl.DataFrame(rows, schema=["alternative", "term", "value"], orient="row")
