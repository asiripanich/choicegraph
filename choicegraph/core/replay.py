"""A call on a model that chooses in rounds (a `sequence:`): the step run again on scratch state.

A round sees what the rounds before it chose: the owners' time windows and the last choice of each
chain. So the rounds cannot have their utilities computed one by one from the tables; a call runs the step's own round
loop (core.rounds.run_rounds) on a copy of the windows and chains, and a tap (core.choice.Tap) hands
each round's bound model to the call, which reads utilities, probabilities or shares off it and lets it go.
The project's windows, chains, tables and choice log are never touched.

The step must have run, so that the log holds its choices. The windows then hold every step's
choices, so they are first set back to what the earlier steps left (their logged choices put in an
empty timetable), and each round applies the logged choice in place of a draw. A call with other coefficients
then computes utilities for the run's own history, which is what calibrating one model needs. A project stopped before the step
(run_until) has no choices to replay and is refused; drawing the earlier rounds on scratch state was left out.

A `sequence:` without a timetable (vehicle type) keeps what each round chose on the chooser rows, which the
next round's prepare: reads. The call sets the kept columns of the logged choosers back to empty on scratch
tables, then runs the step's own rounds, each applying its logged choice and keeping it for the next. A kept
column the input data held before the step is put back empty too, not as it was.

What is not replayed: the step's `keep:` columns (the tables are not written), and anything after the step.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

import numpy as np
import polars as pl

from ..errors import DataError, SpecError
from ..spec import ChoiceModel
from ..spec import Sequence as SequenceSpec
from .choice import Tap, chunked, choosing, tapping
from .rounds import Chain, owner_link, run_rounds
from .steps import ModelStep

if TYPE_CHECKING:
    from .call import ModelCall


def _seq(model: ChoiceModel) -> SequenceSpec:
    assert model.sequence is not None  # the call opens only models that choose in rounds
    return model.sequence


def replay(call: ModelCall, make: Callable[[Any], Any]) -> list:
    """make(bound) for each round's (or chunk's) bound model, in the order the rounds run."""
    from .step_context import StepContext

    p, model, step = call.project, call.spec, call.step
    ctx = StepContext(p, call.package, step, "micro")
    snap = p.world.snapshot()
    _, rows, _ = call._prepared
    if call._logged is None:
        raise DataError(
            f"{model.name}: a model that chooses in rounds has its utilities computed on the choices the run logged for the rounds "
            f"before, and this project has none. Run it past the step, or open a finished run with "
            f"choicegraph.load(folder); a call on a project stopped before the step is not supported"
        )
    seq = _seq(model)
    if seq.timetable is None:
        return _replay_plain(call, ctx, make)
    timetables, chains = dict(p._timetables), dict(p._chains)
    key = (owner_link(model, p.declarations).target, model.alternatives_from)
    if key in timetables and not seq.inside:
        timetables[key] = timetables[key].fork()  # scratch windows; the project's stay as they are
    chain_key = (model.choosers, seq.previous_by, model.alternatives_from)
    chains[chain_key] = chains[chain_key].copy() if chain_key in chains else Chain()
    tt, alts, members, last = p._round_setup(model, snap, ctx, timetables, chains)
    if tt is p._timetables.get(key):  # cannot happen (forked above); a guard for what shares state
        raise SpecError(f"{model.name}: a call would change the project's windows")
    logged = _logged(call)
    if not seq.inside:
        _rewind(call, tt, last, members, snap, ctx)
    out: list = []
    tap = Tap(see=lambda b: out.append(make(b)), logged=logged)
    mb = p._step_chunk_mb(step)
    with call._skims_as_read(), tapping(tap), choosing(p.decl.method), chunked(mb):
        entity = (
            model.alternatives_from
            if model.alternatives_table is None and model.alternatives_from in p.declarations.entities
            else None
        )
        prep = ctx.prepare(model, rows)
        run_rounds(
            call.compiled,
            prep.for_rounds(entity),
            prep.rows,
            tt,
            alts,
            streams=p.streams,
            id_col=p.declarations.entities[model.choosers].key,
            members=members,
            last=last,
        )
    return out


def _replay_plain(call: ModelCall, ctx, make: Callable[[Any], Any]) -> list:
    """The rounds of a sequence without a timetable, on tables put back after."""
    p, model = call.project, call.spec
    seq = _seq(model)
    out: list = []
    tap = Tap(see=lambda b: out.append(make(b)), logged=_logged(call))
    mb = p._step_chunk_mb(call.step)
    with p._scratch(), call._skims_as_read(), tapping(tap), choosing(p.decl.method), chunked(mb):
        _unkeep(call, seq.keep)
        p._run_plain_rounds(model, call.compiled, ctx)
    return out


def _unkeep(call: ModelCall, keep) -> None:
    """Empty the kept columns of the rows the step chose for, so a round's prepare: sees only the rounds before it."""
    p, model = call.project, call.spec
    e = p.declarations.entities[model.choosers]
    keys = _logged(call)["key"]
    now = p.view(model.choosers)
    stored = [c for c in keep if c in e.attrs]
    if stored:
        alive = now.filter(pl.col(e.key).is_in(keys.implode())).select(e.key)
        empty = alive.with_columns(*(pl.lit(None, dtype=now.schema[c]).alias(c) for c in stored))
        if empty.height:
            p.world.update(model.choosers, empty)
    have = p._extra.get(model.choosers)
    rest = [c for c in keep if c not in e.attrs and have is not None and c in have.columns]
    if have is not None and rest:
        hit = pl.col(e.key).is_in(keys.implode())
        cols = (pl.when(hit).then(None).otherwise(pl.col(c)).alias(c) for c in rest)
        p._extra[model.choosers] = have.with_columns(*cols)


def _logged(call: ModelCall) -> pl.DataFrame:
    """key, option of the model's choices in this run."""
    p = call.project
    got = p.log.choices(call.spec.name).filter(pl.col("run") == p.run_id)
    return got.select("key", "option")


def _earlier(call: ModelCall, same: Callable[[ChoiceModel], bool]) -> list:
    """The models of steps that ran before this one, in run order, for which `same` is true:
    [(model, logged choices)], those with choices in the log."""
    p = call.project
    found: list = []
    for name, i in p.plan.steps:
        pkg = p.declarations.packages[name]
        step = pkg.steps[i]
        if pkg is call.package and step is call.step:
            return found
        if not isinstance(step, ModelStep):
            continue
        model, _ = p._compiled(step)
        if isinstance(model, ChoiceModel) and model.sequence is not None and same(model):
            if model.name in p.log.models:
                got = p.log.choices(model.name).filter(pl.col("run") == p.run_id)
                if got.height:
                    found.append((model, got.select("key", "option")))
    return found


def _rewind(call: ModelCall, tt, last: Chain, members, snap, ctx) -> None:
    """Set the windows and chains back to what the steps before this one left."""
    p, model = call.project, call.spec
    seq = _seq(model)
    link = owner_link(model, p.declarations)
    tt.windows[:] = 0
    last.clear()

    def windows_of(m: ChoiceModel) -> bool:
        s = _seq(m)
        other = p.declarations.link(m.choosers, s.timetable) if s.timetable else None
        return (
            not s.inside
            and other is not None
            and other.target == link.target
            and m.alternatives_from == model.alternatives_from
        )

    for m, got in _earlier(call, windows_of):
        other = owner_link(m, p.declarations)
        if other.many:  # a joint tour's participants: a table of links, not a column of the tours
            links = snap.links(other.id).select(pl.col("source").alias("key"), pl.col("target").alias("_owner"))
            joined = got.join(links, on="key", how="inner", maintain_order="left")
        else:
            id_col = p.declarations.entities[m.choosers].key
            owner = pl.col(str(_seq(m).timetable)).alias("_owner")
            owners = ctx.table(m.choosers).select(pl.col(id_col).alias("key"), owner)
            joined = got.join(owners, on="key", how="left", maintain_order="left")
        pos = joined["option"].to_numpy()
        np.bitwise_or.at(tt.windows, tt.rows(joined["_owner"].to_numpy()), tt.fp[pos])

    def chain_of(m: ChoiceModel) -> bool:
        s = _seq(m)
        return (m.choosers, s.previous_by, m.alternatives_from) == (
            model.choosers,
            seq.previous_by,
            model.alternatives_from,
        )

    for m, got in _earlier(call, chain_of):
        table = ctx.table(m.choosers)
        id_col = p.declarations.entities[m.choosers].key
        if _seq(m).previous_by not in table.columns:
            raise SpecError(
                f"{model.name}: its chain column {_seq(m).previous_by!r} is not a column of {m.choosers}, "
                f"so the chains before it cannot be rebuilt from the log"
            )
        by = table.select(pl.col(id_col).alias("key"), pl.col(str(_seq(m).previous_by)).alias("_chain"))
        joined = got.join(by, on="key", how="left", maintain_order="left")  # in logged order: the last one stands
        last.update(joined["_chain"].to_numpy(), joined["option"].to_numpy())
