"""Round-by-round choices for models with a `sequence:` block (scheduling).

A scheduling model picks one start-end alternative per tour. Tours are chosen in
rounds (first tours, then second tours), and each round sees what the rounds
before it chose in two ways:

* the owner's time windows (`tt.fits`, `tt.adjacent_before`, ...), which every
  choice fills, and
* `<col>_previous` columns on the chooser rows, filled from the last choice in
  the same chain (`previous_by`), for example `end_previous`.

A sequence without a timetable (a household's vehicles, one at a time) is run by
the project instead: each round makes the choosers' prepare: columns again after
the round before stored its kept columns, so no windows are involved.

The windows belong to the project, one timetable per owner entity
and alternatives table, so later scheduling steps (joint, then
non-mandatory tours) see the windows earlier steps filled, as in ActivitySim.
A joint tour's timetable link goes to its participants: it reads the union of
their windows and fills all of them. An at-work subtour's goes to its parent
tour, with `inside:` naming the parent's start and end, so only that span is free.

Every round is drawn with the model's own random stream, keyed by chooser, and
the rounds are logged together as one record of the model.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from ..spec import SpecError
from ..timetable import Timetable
from .choice import ChoiceResult, run_prepared


def owner_link(model, decl):
    """The link whose target owns the windows a sequence model reads (person, participants, parent_tour)."""
    seq = model.sequence
    link = decl.link(model.choosers, seq.timetable)
    if link is None:
        raise SpecError(
            f"{model.name}: sequence.timetable must name a link from {model.choosers} "
            f"(for example person); {seq.timetable!r} is not one"
        )
    if link.many and seq.previous_by == seq.timetable:
        raise SpecError(
            f"{model.name}: sequence.timetable {seq.timetable} links to many rows, so name the "
            f"chooser column whose last choice fills <col>_previous with previous_by: (e.g. household)"
        )
    if link.many and seq.inside:
        raise SpecError(f"{model.name}: sequence.inside needs a timetable link to one row")
    return link


def inside_timetable(
    alts: pl.DataFrame, id_col: str, owners: pl.DataFrame, owner_key: str, span, model: str
) -> Timetable:
    """Windows where only each owner's own span (its start..end columns) is free."""
    tt = Timetable.from_alternatives(alts, owners[owner_key].to_numpy(), id_col=id_col)
    missing = [c for c in span if c not in owners.columns]
    if missing:
        raise SpecError(
            f"{model}: sequence.inside reads {missing}, which the timetable owner lacks "
            f"(write them with keep: in the step that schedules the owner)"
        )
    have = owners.filter(pl.col(span[0]).is_not_null() & pl.col(span[1]).is_not_null())
    if have.height:
        pos = have.select(
            pl.col(span[0]).cast(pl.Int64).alias("start"), pl.col(span[1]).cast(pl.Int64).alias("end")
        ).join(
            alts.select("start", "end").with_row_index("_pos"), on=["start", "end"], how="left", maintain_order="left"
        )["_pos"]
        if pos.null_count():
            raise SpecError(f"{model}: {pos.null_count()} owners have a span that is not an alternative")
        tt.mask_outside(have[owner_key].to_numpy(), pos.to_numpy())
    return tt


def timetable_for(
    store: dict, key: tuple, alts: pl.DataFrame, id_col: str, owners: np.ndarray, model: str
) -> Timetable:
    """The timetable for (owner entity, alternatives table), made empty on first use."""
    for col in ("start", "end"):
        if col not in alts.columns:
            raise SpecError(f"{model}: a sequence model's alternatives need start and end columns")
    tt = store.get(key)
    if tt is None:
        tt = store[key] = Timetable.from_alternatives(alts, owners, id_col=id_col)
    elif (
        len(tt.alt_ids) != alts.height
        or (tt.alt_ids != alts[id_col].to_numpy()).any()
        or (tt.starts != alts["start"].to_numpy()).any()
        or (tt.ends != alts["end"].to_numpy()).any()
    ):
        raise SpecError(
            f"{model}: its alternatives differ from those of an earlier step that filled "
            f"the same {key[1]} windows; use one alternatives table for both"
        )
    return tt


class Chain:
    """The last choice of each chain (previous_by key -> chosen position) as two sorted arrays,
    not a Python dict of boxed numbers: a chain has a key for every household."""

    def __init__(self, keys=(), positions=()):
        self.keys = np.asarray(keys)
        self.positions = np.asarray(positions, dtype=np.int64)

    def get(self, keys, default: int = 0) -> np.ndarray:
        """The last position of each key; default for a key with none."""
        keys = np.asarray(keys)
        out = np.full(len(keys), default, dtype=np.int64)
        if len(self.keys) and len(keys):
            at = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
            found = self.keys[at] == keys
            out[found] = self.positions[at[found]]
        return out

    def update(self, keys, positions) -> None:
        """Set these keys' positions; a key given twice keeps its last."""
        keys, positions = np.asarray(keys), np.asarray(positions, dtype=np.int64)
        if not len(keys):
            return
        both_keys = np.concatenate([self.keys, keys]) if len(self.keys) else keys
        both_pos = np.concatenate([self.positions, positions])
        order = np.argsort(both_keys, kind="stable")
        sk, sp = both_keys[order], both_pos[order]
        last = np.r_[sk[1:] != sk[:-1], True]  # stable sort: the later write of a key comes last
        self.keys, self.positions = sk[last], sp[last]

    def clear(self) -> None:
        self.keys, self.positions = self.keys[:0], self.positions[:0]

    def copy(self) -> "Chain":
        return Chain(self.keys.copy(), self.positions.copy())

    def __len__(self) -> int:
        return len(self.keys)

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Chain)
            and np.array_equal(self.keys, other.keys)
            and np.array_equal(self.positions, other.positions)
        )


def run_rounds(
    compiled,
    prepare,
    rows: pl.DataFrame,
    tt: Timetable,
    alts: pl.DataFrame,
    *,
    streams,
    id_col: str,
    members: pl.DataFrame | None = None,
    last: Chain | None = None,
) -> ChoiceResult:
    """Choose round by round, filling `tt` and the `<carry>_previous` columns as it goes.

    rows: the chooser rows as the table has them, without the model's prepare: columns. A round takes its
    rows, and each chunk of them is given its `<carry>_previous` columns and its prepare: columns (prepare(rows)
    -> (prepared choosers, data context), core.choice.run_prepared's), so nothing the size of the whole table
    is prepared; the windows a chunk reads are set on its own context.
    members: (owner, member) rows when the timetable link goes to many rows: each round
    reads the union of the members' windows and the choice fills every member's.
    last: previous_by key -> chosen position, kept by the caller so that later steps on
    the same chains continue them (a work step, then a school step); filled as it goes."""
    spec = compiled.spec
    seq = spec.sequence
    if seq.rounds not in rows.columns:
        raise SpecError(f"{spec.name}: sequence reads chooser column {seq.rounds!r}, which {spec.choosers} lacks")
    prepared = set(spec.prepare.columns) if spec.prepare is not None else set()
    clash = [c for c in seq.previous_columns if c in rows.columns or c in prepared]
    if clash:
        raise SpecError(f"{spec.name}: sequence fills {clash}, which {spec.choosers} already has")
    carry = {c: alts[c].to_numpy() for c in seq.carry}
    if members is None:
        windows = {"tt": (tt, seq.timetable)}
    last = Chain() if last is None else last  # previous_by key -> chosen position
    read = list(
        dict.fromkeys([seq.previous_by] + ([seq.timetable] if members is None else []))
    )  # columns the rounds read
    parts: list[ChoiceResult] = []
    for r in sorted(rows[seq.rounds].drop_nulls().unique().to_list()):
        df = rows.filter(pl.col(seq.rounds) == r)

        def add_carry(choosers: pl.DataFrame) -> pl.DataFrame:
            for col in read:
                if col not in choosers.columns:
                    raise SpecError(f"{spec.name}: sequence reads chooser column {col!r}, which {spec.choosers} lacks")
            prev = last.get(choosers[seq.previous_by].to_numpy())  # ActivitySim: first alternative
            return choosers.with_columns(**{f"{c}_previous": pl.Series(v[prev]) for c, v in carry.items()})

        def round_chunk(part: pl.DataFrame):
            choosers, ctx = prepare(part, add_carry)
            if members is not None:  # the union of the participants' windows
                ids = choosers[id_col]
                m = members.filter(pl.col("owner").is_in(ids.implode()))
                group = tt.union(ids.to_numpy(), m["owner"].to_numpy(), m["member"].to_numpy(), tt)
                ctx.timetables = {**ctx.timetables, "tt": (group, id_col)}
            else:
                ctx.timetables = {**ctx.timetables, **windows}
            return choosers, ctx

        res = run_prepared(compiled, round_chunk, df, streams=streams, kind="micro", keep=read)
        if len(res.keys) == 0:
            continue
        chosen = res.kept.with_columns(_pos=pl.Series(res.options))  # the key and `read`, as the choices have them
        if members is None:
            tt.assign(chosen[seq.timetable].to_numpy(), chosen["_pos"].to_numpy())
        else:
            m = members.filter(pl.col("owner").is_in(df[id_col].implode()))
            fill = m.join(chosen.select(pl.col(id_col).alias("owner"), "_pos"), on="owner", how="inner")
            tt.assign(fill["member"].to_numpy(), fill["_pos"].to_numpy())
        last.update(chosen[seq.previous_by].to_numpy(), chosen["_pos"].to_numpy())
        parts.append(res)
    return combine(parts, spec, labels=[str(a) for a in tt.alt_ids])


def combine(parts: list[ChoiceResult], spec, labels=None, alternatives=None) -> ChoiceResult:
    """The rounds' results as one record of the model (no rounds: an empty one)."""
    if not parts:
        none = np.array([], dtype=np.int64)
        return ChoiceResult(
            spec.name,
            spec.choosers,
            none,
            none,
            none.astype(float),
            none.astype(float),
            none.astype(float),
            "micro",
            labels=labels,
            alternatives=alternatives,
        )
    first = parts[0]
    cat = lambda name: np.concatenate([getattr(p, name) for p in parts])
    reasons = None
    if all(p.reasons is not None for p in parts):
        reasons = pl.concat([p.reasons for p in parts if p.reasons is not None])
    return ChoiceResult(
        first.model,
        first.chooser,
        cat("keys"),
        cat("options"),
        cat("prob"),
        cat("logsum"),
        cat("weight"),
        "micro",
        labels=first.labels,
        alternatives=first.alternatives,
        reasons=reasons,
        margin=cat("margin") if all(p.margin is not None for p in parts) else None,
    )
