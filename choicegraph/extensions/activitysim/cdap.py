"""The cdap kind: ActivitySim's coordinated daily activity pattern.

The project's spec is a `type: activitysim.joint` model (members choose M, N or H together).
CDAP only models the interactions of the first max_members members of each
household, so this kind first ranks the members as ActivitySim's assign_cdap_rank
does, into the column the spec names under `order:`:

1. up to 2 workers, by person type (full time before part time);
2. up to 3 children, by person type;
3. a random max_members of the household, of whom those not already picked;
4. then everyone else; within each group the youngest first.

The step's `with:` names the person types, as ActivitySim's PERSON_TYPE_MAP:

    # models/cdap.yaml
    with: {workers: [1, 2], children: [6, 7, 8]}

ActivitySim's joint tour option (ADD_JOINT_TOUR_UTILITY) is the spec's group_option:
patterns where at least two members are out (MMJ, MNJ ...) also come with a J, and the
household's pick is stored as households.has_joint_tour (1 or 0), as ActivitySim does.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import NOT_OBSERVED, Kind, LeftOut, SpecError, blank_keys, key_texts, never, row_chunks

from . import settings
from .joint_choice import _member_bytes, run_joint
from .tour_and_stop_generation import numbers

_KEYS = ("workers", "children")
OPTION_COLUMN = "has_joint_tour"  # ActivitySim's households column for the J pick


def options(model, given, decl) -> dict:
    settings.takes(given, _KEYS, "the person types, {workers: [1, 2], children: [6, 7, 8]}", needs=_KEYS)
    for key in _KEYS:
        types = given[key]
        if not isinstance(types, list) or not all(isinstance(t, int) and not isinstance(t, bool) for t in types):
            raise SpecError(f"with: {key}: lists person types by their numbers, such as [1, 2], not {types!r}")
    return given


def cdap(step, model, compiled):
    members, data = _ranked(step, model)
    result = run_joint(model, compiled, data, members, streams=step.streams, kind=step.mode)
    if model.spec.option is not None:
        _store_option(step, model, result.groups, f"{model.name} (kind activitysim.cdap)")
    return result


def marginals(step, model, compiled) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """(each member's key, its probability of each alternative, the alternatives): what the household's joint
    choice gives each member, the members ranked as the step ranks them. A calibration works out a summary of the
    members' own choices from these (core.calibration.calibrate); nothing is drawn or written."""
    members, data = _ranked(step, model)
    sp = model.spec
    members = members.filter(pl.col(sp.group).is_not_null())
    parts = [
        compiled.bind(data, part).member_probabilities()
        for part in row_chunks(members.sort(sp.group), _member_bytes(compiled), together=sp.group)
    ]
    labels = list(sp.member_alternatives)
    if not parts:
        return np.empty(0, np.int64), np.empty((0, len(labels))), labels
    got = pl.concat(parts)
    return got[sp.member].to_numpy().astype(np.int64), got.select(labels).to_numpy().astype(float), labels


def again(step, model, compiled, keys):
    """Each member's own model with what the rest of the household says of its patterns, of these members' households."""
    sp = model.spec
    members, data = _ranked(step, model)
    if keys is not None:
        asked = members.filter(pl.col(sp.member).is_in(keys.implode()))[sp.group]
        members = members.filter(pl.col(sp.group).is_in(asked.implode()))
    if members.height:
        for part in row_chunks(members.sort(sp.group), _member_bytes(compiled), together=sp.group):
            yield from compiled.bind(data, part).one_by_one()


def group(model, decl) -> str:
    """The table whose rows choose: households."""
    link = decl.link(model.choosers, model.spec.group)
    if link is None:
        raise SpecError(
            f"{model.name}: group: {model.spec.group} is no link of {model.choosers}, so no table has its rows"
        )
    return link.target


def together(step, model, compiled, observed):
    """The households of a survey with the patterns their members can take together and the one they took, for
    `choicegraph estimate` (Party in choicegraph.extend). The members past max_members, who choose by the overflow model,
    have no part in it."""
    sp, key = model.spec, step.key(model.choosers)
    members, data = _ranked(step, model)
    members = members.join(observed.rename({"key": key, "observed": "_took"}), on=key, how="left")
    inside = members.filter(pl.col(sp.order) <= sp.max_members)
    lacks = {
        f"{model.choosers}.{c}": inside[c].is_null().to_numpy() for c in dict.fromkeys((sp.member_type, "age"))
    } | blank_keys(compiled.member, data.with_choosers(model.choosers, inside, key), inside, model.choosers)
    out = inside[sp.group][:0]
    for why, of in (
        (NOT_OBSERVED, inside["_took"].is_null().to_numpy()),
        *((f"{c} is empty", r) for c, r in lacks.items()),
    ):
        lost = inside.filter(pl.Series(of) & ~pl.col(sp.group).is_in(out.implode()))[sp.group].unique().sort()
        if len(lost):
            yield LeftOut(lost.to_numpy(), why if why == NOT_OBSERVED else f"of a member, {why}")
            out = out.append(lost)
    members = members.filter(~pl.col(sp.group).is_in(out.implode())).sort(sp.group)
    if not members.height:
        return
    option = None
    if sp.option is not None:
        table = group(model, step.declarations)
        homes = step.table(table)
        if OPTION_COLUMN not in homes.columns:
            raise SpecError(
                f"{model.name}: the survey must say in {table}.{OPTION_COLUMN} who had a joint tour (1 or 0)"
            )
        option = dict(homes.select(step.key(table), pl.col(OPTION_COLUMN).cast(pl.Int64)).iter_rows())
    names = {a: i for i, a in enumerate(sp.member_alternatives)}
    # each group's combinations, and what each coefficient of an interaction multiplies in them
    per = _member_bytes(compiled) * (1 + len({r.coef for r in sp.interactions}) // 4)
    for part in row_chunks(members, per, together=sp.group):
        bound = compiled.bind(data, part, survey=True)
        took = key_texts(bound.modelled["_took"]).replace_strict(names, default=-1, return_dtype=pl.Int64).to_numpy()
        for s, c in bound.classes.items():
            digits = took[c["rows"]]
            chosen = digits @ (len(names) ** np.arange(s - 1, -1, -1))  # as itertools.product counts them
            if option is not None:
                with_it = np.array([option.get(g) if option.get(g) is not None else -1 for g in c["groups"].tolist()])
                chosen = np.where(with_it < 0, -1, chosen + (with_it > 0) * len(names) ** s)
            yield bound.party(s, np.where((digits < 0).any(axis=1), -1, chosen))


def _ranked(step, model):
    """(the members, ranked into the column order: names, as ActivitySim's assign_cdap_rank does; the data
    context they compute utilities in)."""
    where = f"{model.name} (kind activitysim.cdap)"
    opts = step.options
    sp = model.spec
    if not (sp.order and sp.member_type and sp.max_members):
        raise SpecError(
            f"{where}: the joint spec needs order: (the rank column this kind fills), member_type: and max_members:"
        )
    members = step.table(model.choosers)
    for col in (sp.group, sp.member_type, "age"):
        if col not in members.columns:
            raise SpecError(f"{where}: ranking members reads {model.choosers}.{col}, which is missing")
    members = members.filter(pl.col(sp.group).is_not_null())
    key = step.key(model.choosers)
    # cdap_rank breaks a tie (equal age and type) by position, so fix the position by key:
    # the same households then rank the same whatever order their persons were read in.
    members = members.sort(key)
    u = step.streams.step(f"{sp.name}.rank").uniform(members[key].to_numpy())[:, 0]
    rank = cdap_rank(
        members[sp.group].to_numpy(),
        members[sp.member_type].to_numpy(),
        members["age"].to_numpy(),
        u,
        opts["workers"],
        opts["children"],
        sp.max_members,
    )
    members = members.with_columns(pl.Series(sp.order, rank))
    return members, step.snapshot.context(model.choosers, choosers=members, table=step.table)


def _store_option(step, model, groups, where: str) -> None:
    decl = step.declarations
    link = decl.link(model.choosers, model.spec.group)
    if link is None or link.target != "households":
        raise SpecError(f"{where}: group_option stores households.{OPTION_COLUMN}, so group: is the household link")
    key = decl.entities["households"].key
    if groups is None:  # nobody chose, as in a small block
        groups = pl.DataFrame(schema={model.spec.group: pl.Int64, "option": pl.Int64})
    out = groups.select(
        pl.col(model.spec.group).cast(pl.Int64).alias(key), pl.col("option").cast(pl.Int64).alias(OPTION_COLUMN)
    )
    if OPTION_COLUMN in decl.entities["households"].attrs:
        step.world.update("households", out)
    else:
        step.attach("households", out)


def writes(model, options) -> list[str]:
    """households.has_joint_tour, when the spec has ActivitySim's joint tour option."""
    makes = getattr(getattr(model, "spec", None), "option", None)
    return [f"households.{OPTION_COLUMN}"] if makes else []


def reads(model, options) -> list[str]:
    """The columns that rank the members: their household, person type and age."""
    sp = getattr(model, "spec", None)
    if sp is None or not (sp.group and sp.member_type):
        return []
    return [f"{model.choosers}.{c}" for c in (sp.group, sp.member_type, "age")]


KIND = Kind(
    run=cdap,
    options=options,
    writes=writes,
    reads=reads,
    meets=never,
    marginals=marginals,
    again=again,
    together=together,
    group=group,
)


def cdap_rank(group, ptype, age, u, workers, children, max_members: int) -> np.ndarray:
    """Each member's 1-based rank within its group, as ActivitySim's assign_cdap_rank."""
    n = len(group)
    pos = np.arange(n)
    cat = np.full(n, 9)

    def first(mask, by, k):  # the first k of each group in `mask`, ordered by `by`
        idx = pos[mask]
        idx = idx[np.lexsort((idx, by[idx], group[idx]))]
        return idx[numbers(_sizes(group[idx])) <= k]

    cat[first(np.isin(ptype, workers), ptype, 2)] = 1
    cat[first(np.isin(ptype, children), ptype, 3)] = 2
    picked = first(np.ones(n, bool), u, max_members)
    cat[picked[cat[picked] == 9]] = 3
    order = np.lexsort((pos, age, cat, group))
    rank = np.empty(n, np.int64)
    rank[order] = numbers(_sizes(group[order]))
    return rank


def _sizes(group: np.ndarray) -> np.ndarray:
    """The rows of each group, where the rows of a group are next to each other."""
    start = np.r_[0, np.flatnonzero(group[1:] != group[:-1]) + 1]
    return np.diff(np.r_[start, len(group)])
