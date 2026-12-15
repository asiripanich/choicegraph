"""A call on a model that chooses in rounds (a `sequence:` with a timetable): the step run again on scratch state.

A round sees what the rounds before it chose: the owners' time windows and the last choice of each
chain. So the rounds cannot be scored one by one from the tables; a call runs the step's own round
loop (core.rounds.run_rounds) on a copy of the windows and chains, and a tap (core.choice.Tap) hands
each round's bound model to the call, which reads utilities, probabilities or shares off it and lets it go.
The project's windows, chains, tables and choice log are never touched.

The step must have run, so that the log holds its choices. The year's windows then hold every step's
choices, so they are first set back to what the earlier steps of the year left (their logged choices put in an
empty timetable), and each round applies the logged choice in place of a draw. A call with other coefficients
then scores the run's own history, which is what calibrating one model needs. A project stopped before the step
(run_until) has no choices to replay and is refused; drawing the earlier rounds on scratch state was left out.

What is not replayed: the step's `keep:` columns (the tables are not written), and anything after the step.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

import numpy as np
import polars as pl

from ..data import DataError
from ..spec import ChoiceModel, SpecError
from ..spec import Sequence as SequenceSpec
from .choice import Tap, chunked, choosing, tapping
from .rounds import owner_link, run_rounds

if TYPE_CHECKING:
    from .call import ModelCall


def _seq(model: ChoiceModel) -> SequenceSpec:
    assert model.sequence is not None  # the call opens only models that choose in rounds
    return model.sequence


def replay(call: ModelCall, make: Callable[[Any], Any]) -> list:
    """make(bound) for each round's (or chunk's) bound model, in the order the rounds run."""
    from .project import StepContext  # here to avoid an import cycle

    p, model, step, year = call.project, call.spec, call.step, call.year
    ctx = StepContext(p, call.package, step, year, "micro")
    snap = p.world.snapshot(year)
    data, rows, _ = call._prepared
    if call._logged is None:
        raise DataError(
            f"{model.name}: a model that chooses in rounds is scored on the choices the run logged for the rounds "
            f"before, and this project has none for {year}. Run it past the step, or open a finished run with "
            f"choicegraph.load(folder); a call on a project stopped before the step is not supported"
        )
    timetables, chains = dict(p._timetables), dict(p._chains)
    seq = _seq(model)
    key = (year, owner_link(model, p.declarations).target, model.alternatives_from)
    if key in timetables and not seq.inside:
        timetables[key] = timetables[key].fork()  # scratch windows; the project's stay as they are
    chain_key = (year, model.choosers, seq.previous_by, model.alternatives_from)
    chains[chain_key] = dict(chains.get(chain_key, {}))
    data, tt, alts, members, last = p._round_setup(model, snap, data, ctx, timetables, chains)
    if tt is p._timetables.get(key):  # cannot happen (forked above); a guard for what shares state
        raise SpecError(f"{model.name}: a call would change the project's windows")
    logged = _logged(call)
    if not seq.inside:
        _rewind(call, tt, last, members, snap, ctx)
    out: list = []
    tap = Tap(see=lambda b: out.append(make(b)), logged=logged)
    mb = p.step_chunk_mb(step)
    with call._skims_as_read(), tapping(tap), choosing(p.decl.method), chunked(mb):
        run_rounds(
            call.compiled,
            data,
            rows,
            tt,
            alts,
            year=year,
            streams=p.streams,
            members=members,
            last=last,
        )
    return out


def _logged(call: ModelCall) -> pl.DataFrame:
    """key, option of the model's choices in this run and year."""
    p = call.project
    got = p.log.choices(call.spec.name, call.year).filter(pl.col("run") == p.run_id)
    return got.select("key", "option")


def _earlier(call: ModelCall, same: Callable[[ChoiceModel], bool]) -> list:
    """The models of steps that ran before this one in its year, in run order, for which `same` is true:
    [(model, logged choices)], those with choices in the log."""
    p, year = call.project, call.year
    found: list = []
    for y, name in p.run_order():
        if y != year:
            continue
        pkg = p.declarations.packages[name]
        for step in pkg.steps:
            if pkg is call.package and step is call.step:
                return found
            if step.kind != "model":
                continue
            model, _ = p.compiled(step)
            if isinstance(model, ChoiceModel) and model.sequence is not None and same(model):
                if model.name in p.log.models:
                    got = p.log.choices(model.name, year).filter(pl.col("run") == p.run_id)
                    if got.height:
                        found.append((model, got.select("key", "option")))
    return found


def _rewind(call: ModelCall, tt, last: dict, members, snap, ctx) -> None:
    """Set the windows and chains back to what the steps of the year before this one left."""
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
        table = ctx.table(m.choosers)
        id_col = p.declarations.entities[m.choosers].key
        owner = table.select(pl.col(id_col).alias("key"), pl.col(str(_seq(m).timetable)).alias("_owner"))
        joined = got.join(owner, on="key", how="left", maintain_order="left")
        pos = joined["option"].to_numpy()
        if other.many:
            links = snap.links(other.id).select(pl.col("source").alias("key"), pl.col("target").alias("_owner"))
            joined = got.join(links, on="key", how="inner", maintain_order="left")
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
        last.update(zip(joined["_chain"].to_list(), joined["option"].to_list()))
