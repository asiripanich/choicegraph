"""Round-by-round choices for models with a `sequence:` block (scheduling).

A scheduling model picks one start-end alternative per tour. Tours are chosen in
rounds (first tours, then second tours), and each round sees what the rounds
before it chose in two ways:

* the owner's time windows (`tt.fits`, `tt.adjacent_before`, ...), which every
  choice fills, and
* `<col>_previous` columns on the chooser rows, filled from the last choice in
  the same chain (`previous_by`), for example `end_previous`.

The windows belong to the project for the year, one timetable per owner entity
and alternatives table, so later scheduling steps in the same year (joint, then
non-mandatory tours) see the windows earlier steps filled, as in ActivitySim.

Every round is drawn with the model's own random stream, keyed by chooser, and
the rounds are logged together as one record of the model.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from ..spec import SpecError
from ..timetable import Timetable
from .choice import ChoiceResult, run_named


def owner_entity(model, decl) -> str:
    """The entity whose windows a sequence model reads: the target of its `timetable:` link."""
    seq = model.sequence
    link = decl.links.get(seq.timetable)
    if link is None or link.source != model.choosers:
        raise SpecError(f"{model.name}: sequence.timetable must name a link from {model.choosers} "
                        f"(for example person); {seq.timetable!r} is not one")
    return link.target


def timetable_for(store: dict, key: tuple, alts: pl.DataFrame, id_col: str, owners: np.ndarray,
                  model: str) -> Timetable:
    """The year's timetable for (year, owner entity, alternatives table), made empty on first use."""
    for col in ("start", "end"):
        if col not in alts.columns:
            raise SpecError(f"{model}: a sequence model's alternatives need start and end columns")
    tt = store.get(key)
    if tt is None:
        tt = store[key] = Timetable.from_alternatives(alts, owners, id_col=id_col)
    elif (len(tt.alt_ids) != alts.height or (tt.alt_ids != alts[id_col].to_numpy()).any()
          or (tt.starts != alts["start"].to_numpy()).any() or (tt.ends != alts["end"].to_numpy()).any()):
        raise SpecError(f"{model}: its alternatives differ from those of an earlier step that filled "
                        f"the same {key[1]} windows; use one alternatives table for both")
    return tt


def run_rounds(compiled, data, choosers: pl.DataFrame, tt: Timetable, alts: pl.DataFrame, *, year: int,
               streams, explain: bool = True) -> ChoiceResult:
    """Choose round by round, filling `tt` and the `<carry>_previous` columns as it goes."""
    spec = compiled.spec
    seq = spec.sequence
    for col in {seq.rounds, seq.timetable, seq.previous_by}:
        if col not in choosers.columns:
            raise SpecError(f"{spec.name}: sequence reads chooser column {col!r}, which {spec.choosers} lacks")
    clash = [c for c in seq.previous_columns if c in choosers.columns]
    if clash:
        raise SpecError(f"{spec.name}: sequence fills {clash}, which {spec.choosers} already has")
    carry = {c: alts[c].to_numpy() for c in seq.carry}
    data.timetables = {**data.timetables, "tt": (tt, seq.timetable)}
    last: dict = {}                                    # previous_by key -> chosen position
    parts: list[ChoiceResult] = []
    for r in sorted(choosers[seq.rounds].drop_nulls().unique().to_list()):
        df = choosers.filter(pl.col(seq.rounds) == r)
        chains = df[seq.previous_by].to_list()
        prev = np.array([last.get(k, 0) for k in chains], dtype=np.int64)   # ActivitySim: first alternative
        df = df.with_columns(**{f"{c}_previous": pl.Series(v[prev]) for c, v in carry.items()})
        res = run_named(compiled, data, df, year=year, streams=streams, kind="micro", explain=explain)
        if len(res.keys) == 0:
            continue
        chosen = df.join(pl.DataFrame({"_k": res.keys, "_pos": res.options}),
                         left_on=data.id_column(spec.choosers), right_on="_k", how="inner")
        tt.assign(chosen[seq.timetable].to_numpy(), chosen["_pos"].to_numpy())
        last.update(zip(chosen[seq.previous_by].to_list(), chosen["_pos"].to_list()))
        parts.append(res)
    if not parts:
        none = np.array([], dtype=np.int64)
        return ChoiceResult(spec.name, spec.choosers, none, none, none.astype(float), none.astype(float),
                            none.astype(float), "micro", labels=[str(a) for a in tt.alt_ids])
    first = parts[0]
    cat = lambda name: np.concatenate([getattr(p, name) for p in parts])
    reasons = None
    if explain and all(p.reasons is not None for p in parts):
        reasons = pl.concat([p.reasons for p in parts])
    return ChoiceResult(first.model, first.chooser, cat("keys"), cat("options"), cat("prob"), cat("logsum"),
                        cat("weight"), "micro", labels=first.labels, alternatives=first.alternatives,
                        reasons=reasons)
