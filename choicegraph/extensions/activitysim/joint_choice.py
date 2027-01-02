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

joint_spec.py describes the spec (YAML, `type: activitysim.joint`), which the `activitysim.cdap` kind runs.
"""

from __future__ import annotations

import functools
import itertools
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extend import (
    METHOD,
    TAP,
    WORKING_COPIES,
    BoundModel,
    ChoiceModel,
    ChoiceResult,
    CompiledModel,
    DataContext,
    DataError,
    ExtensionModel,
    Larger,
    Party,
    RandomStreams,
    SpecError,
    StepStream,
    alt_keys,
    as_coef_table,
    check_bind,
    combine,
    compile_model,
    error_terms,
    key_texts,
    load_spec,
    logsumexp,
    named_file,
    pick,
    pick_with_errors,
    row_chunks,
)

from .joint_spec import SCHEMA, CountExpression, JointSpec, load_joint_spec

UNAVAILABLE = -999.0
THE_REST = "the rest of the household"  # what one_by_one() calls the part that is not a member's own
MAX_JOINT_ALTERNATIVES = 1 << 16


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
        self.spec, self.overflow, self.option = spec, overflow, option
        self.member: ChoiceModel = member

    @property
    def name(self) -> str:  # type: ignore[override]  # a property here, a plain attribute on the base class
        return self.spec.name

    @property
    def choosers(self) -> str:  # type: ignore[override]  # likewise
        return self.member.choosers

    @property
    def coefficients(self) -> str | None:  # type: ignore[override]  # likewise
        return self.member.coefficients  # whose file holds the interactions too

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
            for col in sorted(sp.expression_reads() - self.filled_by_kind()):
                if col not in known:
                    problems.append(f"reads {self.choosers}.{col}, which {self.choosers} does not declare")
        return detail, problems, {c for c in (sp.group, sp.member_type, sp.order) if c} | sp.expression_reads()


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
    stream = streams.step(sp.name)
    chunks = row_chunks(members.sort(sp.group), _member_bytes(compiled), together=sp.group) if members.height else []
    parts = [_joint_part(model, compiled.bind(ctx, part), part, stream) for part in chunks]
    return combine(parts, model, labels=list(sp.member_alternatives))


def _member_bytes(compiled: CompiledJoint) -> int:
    """What one member costs in a chunk: a group's utilities are one row of A^members joint
    alternatives (a few working copies), shared by its members, plus a little for each member.
    Draws are keyed on the group, so where the chunks are cut changes no choice."""
    sp = compiled.spec
    A, m = len(sp.member_alternatives), sp.max_members or 1
    return 8 * (WORKING_COPIES * max(A, A**m // m) + 64)


def _joint_part(model: JointModel, bound, members: pl.DataFrame, stream) -> ChoiceResult:
    """One chunk of whole groups chosen."""
    sp, eet = model.spec, METHOD.get() == "eet"
    if (tap := TAP.get()) is not None and tap.see is not None:
        tap.see(bound)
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
    return ChoiceResult(
        sp.name,
        model.choosers,
        t[sp.member].to_numpy().astype(np.int64),
        option,
        prob.to_series().to_numpy().astype(float),
        t["logsum"].fill_null(0.0).to_numpy(),
        w,
        "micro",
        labels=labels,
        groups=groups,
        margin=t["margin"].to_numpy() if eet else None,
    )


# ---------------------------------------------------------------- compile / bind
@dataclass
class CompiledJoint:
    spec: JointSpec
    member: CompiledModel
    coefficients: dict
    overflow: CompiledModel | None = None
    option: CompiledModel | None = None

    def bind(self, ctx: DataContext, members: pl.DataFrame, survey: bool = False) -> "BoundJoint":
        """survey: for a fit, which reads the members' terms and leaves out the groups that would stop a run: those
        with a blank utility or with no combination open to them."""
        check_bind(self.spec.name)
        return BoundJoint(self, ctx, members, survey)

    # what a calibration reads and changes (core.calibration.calibrate, core.project.with_rows)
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
        table = as_coef_table(src, spec.name)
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

    def __init__(self, compiled: CompiledJoint, ctx: DataContext, members: pl.DataFrame, survey: bool = False):
        sp = compiled.spec
        self.survey = survey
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
        mctx = ctx.with_choosers(
            compiled.member.spec.choosers, self.modelled, ids.get(compiled.member.spec.choosers, sp.member)
        )
        self._member_bound = compiled.member.bind(
            mctx, self.modelled, apply_filter=False, skip_stranded=survey, past_blanks=survey
        )
        self.member_utilities = self._member_bound.utilities()
        self.option_utilities = None  # (n_modelled x A): the group option's member terms
        if compiled.option is not None:
            octx = ctx.with_choosers(
                compiled.option.spec.choosers, self.modelled, ids.get(compiled.option.spec.choosers, sp.member)
            )
            self.option_utilities = compiled.option.bind(
                octx, self.modelled, apply_filter=False, skip_stranded=survey, past_blanks=survey
            ).utilities()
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
        """For each set of members of class s that has interactions, yield (the members' positions; the number of
        the rule that applies when they all take an alternative, -1 for none: (groups, alternatives); the joint
        alternatives where they all take it: (alternatives, joint alternatives))."""
        sp, c = self.spec, self.classes[s]
        if s < sp.interactions_min_group or not sp.interactions:
            return
        alt = [sp.member_alternatives.index(r.alt) for r in sp.interactions]
        typed = {i: r.types for i, r in enumerate(sp.interactions) if r.types is not None}
        whole = {alt[i]: i for i, r in enumerate(sp.interactions) if r.types is None and r.size == s}

        def all_take(S) -> np.ndarray:
            return np.array([(c["alts"][:, list(S)] == a).all(axis=1) for a in range(self.A)])

        if typed:
            assert sp.member_type is not None  # parse_joint_spec checked it
            types = key_texts(self.modelled[sp.member_type].gather(c["rows"].ravel()))
            if types.null_count():
                raise DataError(f"{sp.name}: {types.null_count()} members have no {sp.member_type}")
            # a type is its place among those the rules name, or after them; a set of types, in order, is one number
            place = {t: i for i, t in enumerate(sorted({t for names in typed.values() for t in names}))}
            T = types.replace_strict(place, default=len(place), return_dtype=pl.Int64).to_numpy().reshape(-1, s)
            for k in sorted({len(names) for names in typed.values() if len(names) <= s}):
                base = (len(place) + 1,) * k
                rules = {
                    (int(np.ravel_multi_index([place[t] for t in names], base)), alt[i]): i
                    for i, names in typed.items()
                    if len(names) == k
                }
                for S in itertools.combinations(range(s), k):
                    sets = np.ravel_multi_index(np.sort(T[:, list(S)], axis=1).T, base)
                    found, at = np.unique(sets, return_inverse=True)
                    rule = np.array([[rules.get((n, a), -1) for a in range(self.A)] for n in found.tolist()])
                    yield S, rule[at], all_take(S)
        if whole:
            takes = all_take(range(s))
            if sp.option is not None and sp.option.skip_all_members:
                takes &= ~c["option"]
            yield tuple(range(s)), np.tile([whole.get(a, -1) for a in range(self.A)], (len(c["groups"]), 1)), takes

    def utilities(self, s: int) -> np.ndarray:
        """Joint utilities for size class s, shape (groups, A^s); -inf = unavailable."""
        if s in self._U:
            return self._U[s]
        U = self._member_part(s)
        avail = np.ones_like(U, dtype=bool)
        betas = np.array([*(self.compiled.coefficients[r.coef] for r in self.spec.interactions), 0.0])  # last: no rule
        for _S, rule, takes in self._interaction_terms(s):
            for a in range(self.A):
                beta = betas[rule[:, a], None]
                closed = beta <= UNAVAILABLE
                U[:, takes[a]] += np.where(closed, 0.0, beta)
                if closed.any():
                    avail[:, takes[a]] &= ~closed
        if self.spec.constraint:
            avail &= self._holds(s, self.spec.constraint)
        op = self.spec.option
        if op is not None:
            opt = self.classes[s]["option"]
            if self.option_utilities is not None:
                U[:, opt] += self._member_part(s, self.option_utilities)[:, opt]
            for when, coef in op.terms:
                beta = self.compiled.coefficients[coef]
                hit = self._holds(s, when) & opt[None, :]
                if beta <= UNAVAILABLE:
                    avail &= ~hit
                else:
                    U += np.where(hit, beta, 0.0)
            if op.requires:
                avail &= ~opt[None, :] | self._holds(s, op.requires)
        if self.survey:
            self._U[s] = np.where(avail & ~np.isposinf(U), U, -np.inf)
            return self._U[s]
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

    def terms(self, s: int) -> tuple[dict[str, np.ndarray], np.ndarray]:
        """What the utilities of size class s have beside the members' own, (groups, combinations): what each
        coefficient of the member model's file multiplies, by its name, and the sum of the rest."""
        c, rules = self.classes[s], self.spec.interactions
        shape = (len(c["groups"]), len(c["alts"]))
        found: dict[str, np.ndarray] = {}
        fixed = np.zeros(shape)
        files = [Path(p).resolve() for p in (self.spec.coefficients, self.compiled.member.spec.coefficients) if p]
        mine = len(files) == 2 and files[0] == files[1]
        for _S, rule, takes in self._interaction_terms(s):
            for a in range(self.A):
                for i in np.unique(rule[:, a][rule[:, a] >= 0]).tolist():
                    where = np.outer(rule[:, a] == i, takes[a])
                    if mine:
                        found.setdefault(rules[i].coef, np.zeros(shape))[where] += 1
                    else:
                        fixed[where] += self.compiled.coefficients[rules[i].coef]
        op = self.spec.option
        if op is not None:
            opt = c["option"]
            if self.option_utilities is not None:
                fixed[:, opt] += self._member_part(s, self.option_utilities)[:, opt]
            for when, coef in op.terms:
                fixed += np.where(self._holds(s, when) & opt[None, :], self.compiled.coefficients[coef], 0.0)
        return found, fixed

    def party(self, s: int, chosen: np.ndarray) -> Party:
        """Size class s for a fit. chosen: the combination each of its groups took, -1 for none of them."""
        c = self.classes[s]
        terms, fixed = self.terms(s)
        return Party(
            c["groups"], c["rows"], self._member_bound, c["alts"], self.alternative_labels(s), self.utilities(s), chosen,
            terms, fixed,
        )  # fmt: skip

    def _holds(self, s: int, rule: CountExpression) -> np.ndarray:
        """Where a count expression of the spec holds: (groups, alternatives)."""
        c = self.classes[s]
        return rule.holds(c["alts"], self.modelled, c["rows"])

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

    def one_by_one(self) -> Iterator[BoundModel]:
        """The members' own models, with what the rest of the group adds to each alternative: the logsum of the combinations
        in which the member takes it, over the member's own utility. The probabilities are then those of
        member_probabilities(), and the draws those of the joint choice: a member takes the alternative of the
        combination that is best with its error, so an alternative is worth the best combination it is in."""
        if self.modelled.height:
            rest = np.full(self.member_utilities.shape, -np.inf)
            for s, i, a, has in self._takers():
                whole, rows = logsumexp(self.utilities(s)[:, has]), self.classes[s]["rows"][:, i]
                open_ = np.isfinite(whole)
                rest[rows[open_], a] = whole[open_] - self.member_utilities[rows[open_], a]
            yield self._member_bound.within(Larger(THE_REST, rest, functools.partial(self._errors_of, rest)))
        if self.overflow_members.height:
            alone = self._overflow_bound()
            yield alone.within(Larger(errors=lambda stream: alone.errors(stream.apart())))

    def _takers(self) -> Iterator[tuple[int, int, int, np.ndarray]]:
        """(size class, member's position, alternative, the combinations in which that member takes it)."""
        for s, c in self.classes.items():
            for i in range(s):
                for a in range(self.A):
                    yield s, i, a, c["alts"][:, i] == a

    def _errors_of(self, rest: np.ndarray, stream: StepStream) -> np.ndarray:
        """How far the best combination with its error is above the logsum of the combinations, for each alternative of
        each member: what one draw for each of them would have to be to give the same choice."""
        total = {}
        for s, c in self.classes.items():
            keys = alt_keys(np.asarray(self.alternative_labels(s), dtype=object))
            total[s] = self.utilities(s) + error_terms(c["groups"], keys, stream)
        out = np.zeros(rest.shape)
        for s, i, a, has in self._takers():
            rows = self.classes[s]["rows"][:, i]
            open_ = np.isfinite(rest[rows, a])
            best = total[s][:, has].max(axis=1)[open_]
            rows = rows[open_]
            out[rows, a] = best - rest[rows, a] - self.member_utilities[rows, a]
        return out

    def _overflow_bound(self):
        ov = self.compiled.overflow
        assert ov is not None  # __init__ refuses overflow members without a model for them
        octx = self.ctx.with_choosers(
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
            ostream = stream.apart()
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
        for S, rule, takes in self._interaction_terms(s):
            who = ",".join(str(mids[i]) for i in S)
            for n, a in sorted((n, a) for a, n in enumerate(rule[g].tolist()) if n >= 0):  # in the spec's order
                r = sp.interactions[n]
                for jj in np.flatnonzero(takes[a]):
                    rows.append((labels[jj], f"{r} on members {who}", self.compiled.coefficients[r.coef]))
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
                hit = self._holds(s, when)[g]
                for k in opt[hit[opt]]:
                    rows.append((labels[k], f"{op.label}: {when} * {coef}", self.compiled.coefficients[coef]))
        U, P = self.utilities(s)[g], self.probabilities(s)[g]
        for j, lab in enumerate(labels):
            rows.append((lab, "= utility", float(U[j])))
            rows.append((lab, "= probability", float(P[j])))
        return pl.DataFrame(rows, schema=["alternative", "term", "value"], orient="row")
