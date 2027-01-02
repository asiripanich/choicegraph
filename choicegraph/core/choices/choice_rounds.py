"""Round-by-round choices for models with a `sequence:` block (scheduling).

A scheduling model picks one start-end alternative per tour. Tours are chosen in
rounds (first tours, then second tours), and each round sees what the rounds
before it chose in two ways:

* the owner's time windows (`tt.fits`, `tt.adjacent_before`, ...), which every
  choice fills, and
* `<col>_previous` columns on the chooser rows, filled from the last choice in
  the same chain (`previous_by`), for example `end_previous`.

A sequence without a timetable (a household's vehicles, one at a time) has no windows:
each round makes the choosers' prepare: columns again after the round before stored
its kept columns.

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

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from ...large_skims import gathering
from ...spec import ChoiceModel, Sequence as SequenceSpec
from ...time_windows import Timetable
from ..packages.declarations import HOUSEHOLDS
from ..world.choice_log import add_marks, round_mark
from ..world.links import partitioned_entities, reached
from .choice import ChoiceResult, combine, run_prepared, trip_ends
from .chunks import skims_held

if TYPE_CHECKING:
    from ..steps.step_context import StepContext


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
    """The last choice of each chain (previous_by key -> chosen position, and the key of the chooser that made it) as
    arrays sorted by the chain's key, not a Python dict of boxed numbers: a chain has a key for every household. The
    chooser says which block of a run in blocks the chain is in, since previous_by may be any column."""

    def __init__(self, keys=(), positions=(), choosers=()):
        self.keys = np.asarray(keys)
        self.positions = np.asarray(positions, dtype=np.int64)
        self.choosers = np.asarray(choosers, dtype=np.int64)

    def get(self, keys, default: int = 0) -> np.ndarray:
        """The last position of each key; default for a key with none."""
        keys = np.asarray(keys)
        out = np.full(len(keys), default, dtype=np.int64)
        if len(self.keys) and len(keys):
            at = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
            found = self.keys[at] == keys
            out[found] = self.positions[at[found]]
        return out

    def update(self, keys, positions, choosers) -> None:
        """Set these keys' positions, chosen by `choosers`; a key given twice keeps its last."""
        keys, positions = np.asarray(keys), np.asarray(positions, dtype=np.int64)
        if not len(keys):
            return
        both_keys = np.concatenate([self.keys, keys]) if len(self.keys) else keys
        both_pos = np.concatenate([self.positions, positions])
        both_by = np.concatenate([self.choosers, np.asarray(choosers, dtype=np.int64)])
        order = np.argsort(both_keys, kind="stable")
        sk, sp = both_keys[order], both_pos[order]
        last = np.r_[sk[1:] != sk[:-1], True]  # stable sort: the later write of a key comes last
        self.keys, self.positions, self.choosers = sk[last], sp[last], both_by[order][last]

    def clear(self) -> None:
        self.keys, self.positions, self.choosers = self.keys[:0], self.positions[:0], self.choosers[:0]

    def copy(self) -> "Chain":
        return Chain(self.keys.copy(), self.positions.copy(), self.choosers.copy())

    def __len__(self) -> int:
        return len(self.keys)

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Chain)
            and np.array_equal(self.keys, other.keys)
            and np.array_equal(self.positions, other.positions)
            and np.array_equal(self.choosers, other.choosers)
        )


def choose(ctx: StepContext, model: ChoiceModel, compiled, rows: pl.DataFrame | None = None) -> ChoiceResult:
    """The choices of a model with a `sequence:`, made round by round. What the rounds after a choice read of it is the
    project's, so the steps after this one read it too: the windows and chains it fills and the columns it keeps.
    rows: the choosers, without the model's prepare: columns (default: the step's table)."""
    seq = _sequence(model)
    return (_on_windows if seq.timetable else _on_the_table)(ctx, model, compiled, rows)


def sharing(ctx: StepContext, model: ChoiceModel, rows: pl.DataFrame, asked: pl.Series) -> pl.DataFrame:
    """The choosers among `rows` whose choices the rounds of the `asked` ones (their keys) read, with these: those that
    share the owner of the windows or the chain with one of them, or without a timetable those of the same households.
    All of them where that is not known, as for a python function of prepare:, which may look at every row."""
    if model.prepare is not None and model.prepare.python:
        return rows
    seq = _sequence(model)
    key = pl.col(ctx.project.declarations.entities[model.choosers].key)
    is_asked = key.is_in(asked.implode())
    if seq.timetable is None:
        home = _homes(ctx, model)
        return rows if home is None else rows.filter(is_asked | key.is_in(_beside(home, asked).implode()))
    members, chain = _members(ctx, model), str(seq.previous_by)
    whose = [chain] if members is not None else list(dict.fromkeys([chain, str(seq.timetable)]))
    have = rows if set(whose) <= set(rows.columns) else ctx.prepare(model, rows).columns(whose)
    mine = have.filter(is_asked)
    near = have.filter(pl.any_horizontal(pl.col(c).is_in(mine[c].drop_nulls().implode()) for c in whose))
    beside = near.get_column(key.meta.output_name())
    if members is not None:
        beside = pl.concat([beside, _beside(members, asked)])
    return rows.filter(is_asked | key.is_in(beside.implode()))


def _beside(whose: pl.DataFrame, asked: pl.Series) -> pl.Series:
    """The keys that share an owner with one of the asked ones, of (key, owner) rows."""
    owners = whose.filter(pl.col("key").is_in(asked.implode()))["owner"].drop_nulls()
    return whose.filter(pl.col("owner").is_in(owners.implode()))["key"]


def _homes(ctx: StepContext, model: ChoiceModel) -> pl.DataFrame | None:
    """(key, owner) rows: the household of each chooser. None when the choosers belong to none, or when the model reads
    something of a zone, say, that is worked out from what it keeps, where households meet."""
    decl = ctx.project.declarations
    kept = {(model.choosers, c) for c in _sequence(model).keep}
    if not ctx.project._step_reads.follows(ctx.step, kept) <= partitioned_entities(decl):
        return None
    homes = reached(ctx.project.world, model.choosers, HOUSEHOLDS)
    return None if homes is None else pl.DataFrame({"key": homes[0], "owner": homes[1]})


def rewind(
    ctx: StepContext,
    model: ChoiceModel,
    before: Iterable[ChoiceModel | pl.DataFrame],
    chose: Callable[[ChoiceModel], pl.DataFrame | None] | None = None,
) -> None:
    """Set what choose() reads back to what it was when the model's step ran: the windows and chains hold the choices of
    the models `before` it, and the columns the model keeps are empty. chose(model): the key and the option of each of
    its choices, in the order they were made, None for a model that made none; the ones the run logged when left out.
    A step of another kind that wrote windows stands among the models with those it left (ChoiceLog._windows_of).
    This changes what the project holds, so it is for a copy (Project._scratch)."""
    seq = _sequence(model)
    log, run = ctx.project.log, ctx.project.run_id
    if seq.timetable is None:
        logged = log.choices(model.name, run=run, columns=["key"])["key"]
        _empty(ctx, model, logged)
        return
    if chose is None:
        chose = lambda m: log.choices(m.name, run=run, columns=["key", "option"]) if m.name in log.models else None
    decl = ctx.project.declarations
    chain, windows = _chain(ctx, model), _windows_key(model, decl)
    chain.clear()
    if windows is not None:
        tt = _windows(ctx, model)
        tt.windows[:] = 0
    for m in before:
        if isinstance(m, pl.DataFrame):
            if windows is not None:
                left = m.filter(of=windows[0], alternatives=windows[1]).filter(pl.col("key").is_in(tt.owners))
                if left.height:
                    tt.set_windows(left["key"].to_numpy(), np.stack(left["window"].to_list()))
            continue
        filled = windows is not None and _windows_key(m, decl) == windows
        continued = _chain_key(m) == _chain_key(model)
        if not (filled or continued):
            continue
        made = chose(m)
        if made is None or not made.height:
            continue
        table = ctx.table(m.choosers)
        key = pl.col(decl.entities[m.choosers].key).alias("key")
        if filled:
            whose = _members(ctx, m)
            if whose is None:
                owner = pl.col(str(_sequence(m).timetable)).alias("owner")
                fills = made.join(table.select(key, owner), on="key", how="left", maintain_order="left")
            else:  # a joint tour may have no members
                fills = made.join(whose, on="key", how="inner", maintain_order="left")
            _mark(tt, fills["owner"].to_numpy(), fills["option"].to_numpy())
        if continued:
            by = str(seq.previous_by)
            if by not in table.columns:
                raise SpecError(
                    f"{model.name}: its chain column {by!r} is not a column of {m.choosers}, "
                    f"so the chains before it cannot be rebuilt from the log"
                )
            # in the order made: the last one stands
            links = made.join(table.select(key, pl.col(by).alias("chain")), on="key", how="left", maintain_order="left")
            chain.update(*(links[c].to_numpy() for c in ("chain", "option", "key")))


def unkeep(ctx: StepContext, later: Iterable[ChoiceModel]) -> list[str]:
    """Empty what these models kept on the choosers they logged (the hours of a tour), for a model that ran before them
    and reads them. The columns emptied. For a copy, as `rewind`."""
    log, run, out = ctx.project.log, ctx.project.run_id, []
    for m in later:
        if _sequence(m).keep and m.name in log.models:
            _empty(ctx, m, log.choices(m.name, run=run, columns=["key"])["key"])
            out += [f"{m.choosers}.{c}" for c in _sequence(m).keep]
    return out


def _sequence(model: ChoiceModel) -> SequenceSpec:
    assert model.sequence is not None  # only a model that chooses in rounds comes here
    return model.sequence


# ---------------------------------------------------------------- what the rounds share with other steps
def _windows_key(model: ChoiceModel, decl) -> tuple[str, str] | None:
    """(the entity that owns the windows, the alternatives): the models with the same key read and fill the same
    windows. None when no other model does: those inside a span (inside:), and a sequence without a timetable."""
    seq = _sequence(model)
    return None if seq.inside or not seq.timetable else (owner_link(model, decl).target, str(model.alternatives_from))


def _chain_key(model: ChoiceModel) -> tuple[str, str | None, str]:
    """(choosers, previous_by, alternatives): the models with the same key continue the same chains."""
    return model.choosers, _sequence(model).previous_by, str(model.alternatives_from)


def _windows(ctx: StepContext, model: ChoiceModel) -> Timetable:
    """The windows the model's rounds read and fill: the project's, empty the first time a model asks for them, or
    the model's own when only the owner's span is free (inside:)."""
    seq, decl, world = _sequence(model), ctx.project.declarations, ctx.project.world
    owner = owner_link(model, decl).target
    own_key = decl.entities[owner].key
    alts, alt_id = alternatives(ctx, model)
    if seq.inside:
        return inside_timetable(alts, alt_id, ctx.table(owner), own_key, seq.inside, model.name)
    owners = world.snapshot().columns(owner, set())[own_key].to_numpy()
    key = (owner, str(model.alternatives_from))
    return timetable_for(ctx.project._held.timetables, key, alts, alt_id, owners, model.name)


def _chain(ctx: StepContext, model: ChoiceModel) -> Chain:
    """The last choice of each of the model's chains, which the models before it on them began."""
    return ctx.project._held.chains.setdefault(_chain_key(model), Chain())


def _members(ctx: StepContext, model: ChoiceModel) -> pl.DataFrame | None:
    """(key, owner) rows of a timetable link to many rows: a joint tour and each of its participants. None for a link
    to one row, which is a column of the choosers."""
    link = owner_link(model, ctx.project.declarations)
    if not link.many:
        return None
    links = ctx.project.world.snapshot().links(link.id)
    return links.select(pl.col("source").alias("key"), pl.col("target").alias("owner"))


def alternatives(ctx: StepContext, model: ChoiceModel) -> tuple[pl.DataFrame, str]:
    """The alternatives' table and its id column: one the project declares, or the spec's own (grid:)."""
    entity = model.alternatives_entity
    if entity is not None:
        return ctx.table(entity), ctx.project.declarations.entities[entity].key
    assert model.alternatives_table is not None and model.alternatives_from is not None
    return model.alternatives_table, model.alternatives_from


# ---------------------------------------------------------------- the two forms
class Windowed:
    """What the rounds of a model over windows read and fill: the owners' windows and the chains, which the models
    before it on them left. With a timetable link to many rows a chooser reads the union of the members' windows, and
    its choice fills every member's."""

    def __init__(self, ctx: StepContext, model: ChoiceModel):
        self.model, self.seq = model, _sequence(model)
        self.tt, self.members, self.last = _windows(ctx, model), _members(ctx, model), _chain(ctx, model)
        self.alts, _ = alternatives(ctx, model)
        self.key = ctx.project.declarations.entities[model.choosers].key
        self.chain, self.owner = str(self.seq.previous_by), str(self.seq.timetable)
        # the chooser columns the rounds read
        self.read = list(dict.fromkeys([self.chain, self.owner] if self.members is None else [self.chain]))
        self._carry = {c: self.alts[c].to_numpy() for c in self.seq.carry}

    def carried(self, choosers: pl.DataFrame) -> pl.DataFrame:
        """The choosers with their `<carry>_previous` columns."""
        for col in self.read:
            if col not in choosers.columns:
                raise SpecError(
                    f"{self.model.name}: sequence reads chooser column {col!r}, which {self.model.choosers} lacks"
                )
        prev = self.last.get(choosers[self.chain].to_numpy())  # ActivitySim: first alternative
        return choosers.with_columns(**{f"{c}_previous": pl.Series(v[prev]) for c, v in self._carry.items()})

    def seen(self, choosers: pl.DataFrame) -> tuple[Timetable, str]:
        """(the windows these choosers read, the column of theirs that says whose), as a data context has them."""
        if self.members is None:
            return self.tt, self.owner
        ids = choosers[self.key]
        m = self.members.filter(pl.col("key").is_in(ids.implode()))
        return self.tt.union(ids.to_numpy(), m["key"].to_numpy(), m["owner"].to_numpy(), self.tt), self.key

    def fill(self, chosen: pl.DataFrame, positions: np.ndarray, survey: bool = False) -> None:
        """Take what a round chose: rows with the key and the columns of `read`, and the place of each one's choice
        among the alternatives. survey: the choices are what people said they did, so one owner may have two tours of
        one round."""
        owners, at = None, positions
        if self.members is None:
            owners = chosen[self.owner].to_numpy()
        else:
            took = chosen.select(pl.col(self.key).alias("key"), _pos=pl.Series(positions))
            fill = self.members.join(took, on="key", how="inner")
            owners, at = fill["owner"].to_numpy(), fill["_pos"].to_numpy()
        (_mark if survey else Timetable.assign)(self.tt, owners, at)
        self.last.update(chosen[self.chain].to_numpy(), positions, chosen[self.key].to_numpy())


def _mark(tt: Timetable, owners: np.ndarray, positions: np.ndarray) -> None:
    """Fill the owners' windows with choices of several rounds at once, where assign() takes one for each owner."""
    np.bitwise_or.at(tt.windows, tt.rows(owners), tt.fp[positions])


def _on_windows(ctx: StepContext, model: ChoiceModel, compiled, rows: pl.DataFrame | None) -> ChoiceResult:
    """Rounds that read and fill the owners' windows and the chains.

    A round takes its rows, and each chunk of them is given its `<carry>_previous` columns and its prepare: columns,
    so nothing the size of the whole table is prepared; the windows a chunk reads are set on its own context."""
    prep, seq = ctx.prepare(model, rows), _sequence(model)
    rows = prep.rows
    w = Windowed(ctx, model)
    if seq.rounds not in rows.columns:
        raise SpecError(f"{model.name}: sequence reads chooser column {seq.rounds!r}, which {model.choosers} lacks")
    prepared = set(model.prepare.columns) if model.prepare is not None else set()
    clash = [c for c in seq.previous_columns if c in rows.columns or c in prepared]
    if clash:
        raise SpecError(f"{model.name}: sequence fills {clash}, which {model.choosers} already has")

    def round_chunk(part: pl.DataFrame):
        choosers, data = prep.ready(part, after=w.carried)
        data.timetables = {**data.timetables, "tt": w.seen(choosers)}
        return choosers, data

    _numbered(model, compiled, rows, round_chunk)
    parts: list[ChoiceResult] = []
    marks = []
    numbers = sorted(rows[seq.rounds].drop_nulls().unique().to_list())

    def every() -> Iterable[pl.DataFrame]:
        """Every round's rows, in the order that their trips are asked for."""
        for r in numbers:
            yield from rows.filter(pl.col(seq.rounds) == r).iter_slices(20_000)

    with gathering(trip_ends(compiled, every, round_chunk), skims_held()):
        for r in numbers:
            df = rows.filter(pl.col(seq.rounds) == r)
            res = run_prepared(compiled, round_chunk, df, streams=ctx.streams, kind="micro", keep=w.read)
            if len(res.keys) == 0:
                continue
            assert res.kept is not None  # the key and `read`, as the choices have them; not held after the round
            w.fill(res.kept, res.options)
            res.kept = None
            parts.append(res)
            marks.append(round_mark(res.keys, r))
    result = combine(parts, model, labels=[str(a) for a in w.tt.alt_ids])
    result.rounds, result.read = add_marks(marks), _read(ctx, model, rows, result)
    if seq.keep and len(result.keys):  # the chosen times, on the chooser rows
        ctx.keep_columns(model, result.keys, {c: w.alts[c].to_numpy()[result.options] for c in seq.keep})
    return result


def _numbered(model: ChoiceModel, compiled, rows: pl.DataFrame, ready: Callable) -> None:
    """Every chooser that the model's filter: keeps has the number of its round: without one it would make no choice, and
    nothing would say so. ready: makes some of the rows ready for the model."""
    column = _sequence(model).rounds
    kept = 0
    for part in rows.filter(pl.col(column).is_null()).iter_slices(100_000):
        choosers, data = ready(part)
        kept += int(compiled.keeps(data, choosers).sum())
    if kept:
        raise DataError(
            f"{model.name}: {column} is empty for {kept:,} {'row' if kept == 1 else 'rows'} of {model.choosers} that would "
            f"choose, and `sequence:` reads from it which round each is in. Give {'it' if kept == 1 else 'them'} a number, or leave "
            f"{'it' if kept == 1 else 'them'} out with `filter: not isnull(chooser.{column})`"
        )


def _on_the_table(ctx: StepContext, model: ChoiceModel, compiled, rows: pl.DataFrame | None) -> ChoiceResult:
    """Rounds without a timetable: each prepares its choosers from the table as the round before left it, with the
    columns that one kept."""
    chooser, seq = model.choosers, _sequence(model)
    key = ctx.project.declarations.entities[chooser].key

    def now() -> pl.DataFrame:
        table = ctx.table(chooser)
        return table if rows is None else table.join(rows.select(key), on=key, how="semi", maintain_order="left")

    first = now()
    if seq.rounds not in first.columns:
        raise SpecError(f"{model.name}: sequence reads chooser column {seq.rounds!r}, which {chooser} lacks")
    _numbered(model, compiled, first, lambda part: ctx.prepare(model, part).ready())
    values = sorted(first[seq.rounds].drop_nulls().unique().to_list())
    read = first.select(key, *_written_again(ctx, model, first))
    del first
    parts, marks = [], []
    for r in values:  # a round's rows are cut out of the table, and only they are prepared
        res = ctx.run(model, compiled, now().filter(pl.col(seq.rounds) == r))
        if len(res.keys) == 0:
            continue
        if seq.keep:
            alts, alt_id = alternatives(ctx, model)
            got = (
                pl.DataFrame({alt_id: res.options})
                .with_columns(pl.col(alt_id).cast(alts[alt_id].dtype))
                .join(alts.select(alt_id, *seq.keep), on=alt_id, how="left", maintain_order="left")
            )
            ctx.keep_columns(model, res.keys, {c: got[c] for c in seq.keep})
        parts.append(res)
        marks.append(round_mark(res.keys, r))
    # nobody is in a round, as in a small block: a run on no rows, whose result says what the alternatives are
    result = combine(parts or [ctx.run(model, compiled, now().clear())], model)
    result.rounds, result.read = add_marks(marks), _read(ctx, model, read, result)
    return result


def _written_again(ctx: StepContext, model: ChoiceModel, rows: pl.DataFrame) -> list[str]:
    """The columns of the choosers that the model reads and that a later step writes again, but for those it writes itself:
    the round of each chooser first."""
    seq, entity = _sequence(model), ctx.project.declarations.entities[model.choosers]
    found = ctx.project._step_reads.written_again(ctx.step, model.choosers)
    names = {seq.rounds} if found is None else found - set(seq.keep)
    own = {entity.key, *entity.derived, *(link.name for link in ctx.project.declarations.one_links(model.choosers))}
    return sorted((c for c in names - own if c in rows.columns), key=lambda c: (c != seq.rounds, c))


def _read(ctx: StepContext, model: ChoiceModel, rows: pl.DataFrame, result: ChoiceResult) -> pl.DataFrame | None:
    """These columns of those that chose, for the log: a call on the finished run puts them back (core.steps.call_with_rounds)."""
    key = ctx.project.declarations.entities[model.choosers].key
    names = _written_again(ctx, model, rows)
    if not names:
        return None
    return rows.select(key, *names).filter(pl.col(key).is_in(pl.Series(result.keys).implode()))


def _empty(ctx: StepContext, model: ChoiceModel, keys: pl.Series) -> None:
    """Empty the columns the model keeps in these rows of its choosers."""
    p, keep = ctx.project, _sequence(model).keep
    e = p.declarations.entities[model.choosers]
    stored = [c for c in keep if c in e.attrs]
    if stored:
        now = p.view(model.choosers)
        rows = now.filter(pl.col(e.key).is_in(keys.implode())).select(
            e.key, *(pl.lit(None, dtype=now.schema[c]).alias(c) for c in stored)
        )
        if rows.height:
            p.world.update(model.choosers, rows)
    p._held.clear(model.choosers, keys, [c for c in keep if c not in e.attrs])
