"""What a run holds in memory besides the world, the log and the skims, and how it is saved.

A step changes more than the world's rows: it makes columns that last the run (`attach`, `as:`, a sequence's `keep:`),
fills time windows, and leaves the last choice of each chain. Held keeps these for the steps after it. A run saved
after all of its steps does not need them, but a run saved before a step does, to call the model as it stood
or to carry on from there. They go in `state/` (with `world/` and `log/` in a finished run, core.world.run_folder_layout), and the
part that is small and not tables in run.json under "state":

    state/extra/<table>.parquet              columns python steps attached
    state/timetables.npz                     the windows, one set of arrays per timetable
    state/chains/<n>.parquet                 key, pos, chooser: the last choice of each chain, and who made it
    state/matrices/<name>.npz                what od_matrices steps summed (in a loop: its average), of a run that is not
                                             finished; a finished run's loops keep theirs in the log (demand.parquet)
    run.json state.upto                      the step the run stopped before (run_until), or null
    run.json state.given                     what the command set for the run over project.yaml (--option save.reasons, ...)
    run.json state.packages                  the packages the command named (--packages), or null: all of the project's
    state/skims/iter_NN/                     the skim versions the run wrote and still has, reopened from there
    run.json state.skim_versions             their folders, relative to the save's own
    run.json state.reads, state.steps        what the steps run so far read (core.saved.resume), checked on resume

A finished run with save: {state: false} has none of these files: its steps left the skim versions in state/skims, which
`drop` takes out with all else that only a loaded, explained or resumed run reads, and run.json lists nothing (`NOTHING`).

Not saved: what a loop's earlier iterations left (a checkpoint inside a loop cannot be carried on from) and random
streams (a draw depends only on the seed, the step and the chooser).

This module alone knows these files: a run in blocks puts its blocks' states together with `merge`.
"""

from __future__ import annotations

import contextlib
import shutil
import warnings
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...compact_columns import narrow_frame
from ...errors import DataError, SpecError
from ...machine.files import delete, in_use, once_gone
from ...time_windows import Timetable
from ..choices.choice_rounds import Chain
from ..packages.declarations import Declarations
from ..tables.join_parquet import is_empty, link_file, mixes, sort_of, stack_files, stack_scan
from ..tables.matrices import OdMatrices
from ..world.run_folder_layout import Layout
from . import resume, runs

if TYPE_CHECKING:
    from ..project import Project

Keys = Callable[[str], pl.Series | None]  # a table -> the keys of some of its rows; None: every row

# what run.json's state says of the files beside it when a run keeps its results only
NOTHING: dict[str, list] = {"extra": [], "timetables": [], "chains": [], "matrices": [], "skim_versions": []}

# in the run.json of a run in blocks that stopped as it was put together: the steps that wait for every
# block and have not run, and those whose files were still to be joined
NOT_RUN = "not_run"

_TIMETABLE_ARRAYS = ("owners", "alt_ids", "starts", "ends", "periods", "windows")


class Held:
    """The columns made for the run, the time windows and the chains.

    columns: attached by a python step, chosen by a model with `as:` or kept by one that chooses in rounds. They are
        joined to their table each time it is read (`onto`), and are not in the world.
    timetables: (owner entity, alternatives) -> the windows that scheduling models fill, in place.
    chains: (choosers, previous_by, alternatives) -> the last choice of each chain, changed in place."""

    def __init__(self, declarations: Declarations, chosen: Iterable[dict] = ()):
        """chosen: the columns `as:` made, as run.json lists them (`chosen`)."""
        self._declarations = declarations
        self._frames: dict[str, pl.DataFrame] = {}  # entity -> its key and columns, narrow
        self._chosen: dict[str, dict[str, tuple[str, str | None]]] = {}  # entity -> {column: (model, label)}
        for v in chosen:
            self._chosen.setdefault(v["entity"], {})[v["column"]] = (v["model"], v["label"])
        self.timetables: dict[tuple[str, str], Timetable] = {}
        self.chains: dict[tuple[str, str | None, str], Chain] = {}

    def _key(self, entity: str) -> str:
        return self._declarations.entities[entity].key

    # ---------------------------------------------------------------- columns
    def columns(self, entity: str) -> set[str]:
        """The names of the columns made for the entity's table."""
        frame = self._frames.get(entity)
        made = set() if frame is None else set(frame.columns) - {self._key(entity)}
        return made | set(self._chosen.get(entity, ()))

    def attach(self, entity: str, df: pl.DataFrame, keys: Keys, labels: bool = False) -> None:
        """The key and columns of df. The rows that df does not have keep what these columns held, as those of a stored
        column do, so several steps can each make a part of one. keys: gives the keys of the rows the table has now.
        labels: the column holds the labels of models' choices, before and now. Whole-number labels are text beside
        other labels, also in a block where one of the models has no chooser."""
        key = self._key(entity)
        if key not in df.columns:
            raise DataError(f"attach {entity}: needs the key column {key!r}")
        have = self._frames.get(entity)
        if have is not None:
            again = [c for c in have.columns if c in df.columns and c != key]
            if again:
                if labels:
                    text = [c for c in again if {sort_of(part.schema[c]) for part in (have, df)} == {"numbers", "text"}]
                    have, df = (part.with_columns(pl.col(text).cast(pl.String)) for part in (have, df))
                others = have.select(key, *again).join(df, on=key, how="anti")
                if any(sort_of(df.schema[c]) != sort_of(others.schema[c]) for c in again):
                    others = self._rows(entity, others, keys(entity))  # not those that have left the table since
                if clash := _clash(df, others):
                    raise DataError(f"{entity}.{clash}; give one of them another name")
                if others.height:
                    df = _stacked(df, others)
            df = have.drop(again).join(df, on=key, how="full", coalesce=True)
        self._frames[entity] = narrow_frame(df, {key})

    def attach_choice(
        self, entity: str, column: str, df: pl.DataFrame, model: str, label: str | None, keys: Keys
    ) -> None:
        """attach() for the column `as:` makes of a model's choices. label: the option a flag is True for, so that it is
        False, not null, in the rows the model did not choose for."""
        chosen = self._chosen.get(entity, {})
        labels = label is None and column in chosen and chosen[column][1] is None
        self._chosen[entity] = {**chosen, column: (model, label)}
        self.attach(entity, df, keys, labels)

    def clear(self, entity: str, keys: pl.Series, columns: Iterable[str]) -> None:
        """Empty these columns, those there are, in the rows with these keys."""
        have = self._frames.get(entity)
        if have is not None:
            hit = pl.col(self._key(entity)).is_in(keys.implode())
            self._frames[entity] = have.with_columns(
                pl.when(hit).then(None).otherwise(pl.col(c)).alias(c) for c in columns if c in have.columns
            )

    def only_rows_of(self, entity: str, keys: pl.Series) -> None:
        """Leave out the rows that are not among these keys, the table's."""
        if entity in self._frames:
            self._frames[entity] = self._rows(entity, self._frames[entity], keys)

    def onto(self, entity: str, df: pl.DataFrame, columns: frozenset[str] | None = None) -> pl.DataFrame:
        """df, rows of the entity, with the columns made for them: those asked for, or all."""
        key, have = self._key(entity), self._frames.get(entity)
        if have is not None:
            use = [c for c in have.columns if c != key and (columns is None or c in columns)]
            if use:
                df = df.drop(use, strict=False).join(have.select(key, *use), on=key, how="left", maintain_order="left")
        for column, (_, label) in self._chosen.get(entity, {}).items():
            if label is None or column not in df.columns:
                continue
            # a later step may have put text in its place, which no False belongs in
            if sort_of(df.schema[column]) in ("true/false", "numbers", "nulls"):
                df = df.with_columns(pl.col(column).fill_null(False))
        return df

    def stamp(self, entity: str) -> tuple:
        """The same objects as long as onto() gives the same."""
        return self._frames.get(entity), self._chosen.get(entity)

    # ---------------------------------------------------------------- copies
    def copy(self) -> Held:
        """A copy that steps can change and leave this one as it is. A frame is never changed in place, so only the
        windows and the chains take memory."""
        out = Held(self._declarations)
        out._frames, out._chosen = dict(self._frames), dict(self._chosen)
        out.timetables = {k: tt.fork() for k, tt in self.timetables.items()}
        out.chains = {k: chain.copy() for k, chain in self.chains.items()}
        return out

    def beside(self, other: Held, theirs: Collection[str]) -> Held:
        """These columns, but those of the tables `theirs` as another run has them; to be read only."""
        out = Held(self._declarations)
        for kept, into in ((self, lambda e: e not in theirs), (other, lambda e: e in theirs)):
            out._frames |= {e: df for e, df in kept._frames.items() if into(e)}
            out._chosen |= {e: columns for e, columns in kept._chosen.items() if into(e)}
        out.timetables, out.chains = other.timetables, other.chains
        return out

    def part(self, keys: Keys) -> Held:
        """The columns made for some rows of each entity: those whose keys `keys` gives (None: every row)."""
        out = Held(self._declarations)
        out._chosen = dict(self._chosen)
        for entity, frame in self._frames.items():
            out._frames[entity] = self._rows(entity, frame, keys(entity))
        return out

    def _rows(self, entity: str, frame: pl.DataFrame, keys: pl.Series | None) -> pl.DataFrame:
        key = self._key(entity)
        return frame if keys is None else frame.filter(pl.col(key).is_in(keys.cast(frame.schema[key]).implode()))

    # ---------------------------------------------------------------- files
    def chosen(self) -> list[dict]:
        """The columns `as:` made, as run.json lists them."""
        return [
            {"entity": e, "column": c, "model": m, "label": label}
            for e, columns in self._chosen.items()
            for c, (m, label) in columns.items()
        ]

    def write(self, state: Path) -> dict:
        """Write the files under `state` and return what run.json says of them."""
        for entity, df in self._frames.items():
            (state / "extra").mkdir(parents=True, exist_ok=True)
            df.write_parquet(state / "extra" / f"{entity}.parquet")
        # six arrays per timetable, in the order of _TIMETABLE_ARRAYS
        arrays = [np.asarray(getattr(tt, name)) for tt in self.timetables.values() for name in _TIMETABLE_ARRAYS]
        if arrays:
            state.mkdir(parents=True, exist_ok=True)
            np.savez(state / "timetables.npz", *arrays)
        for n, last in enumerate(self.chains.values()):
            (state / "chains").mkdir(parents=True, exist_ok=True)
            chain = pl.DataFrame({"key": last.keys, "pos": last.positions, "chooser": last.choosers})
            chain.write_parquet(state / "chains" / f"{n}.parquet")
        return {
            "extra": list(self._frames),
            "timetables": [list(key) for key in self.timetables],
            "chains": [list(key) for key in self.chains],
        }

    def read(
        self,
        saves: Sequence[tuple[Path, dict]],
        keep: Sequence[dict[str, np.ndarray]] = (),
        only: dict[str, set[str] | None] | None = None,
    ) -> None:
        """Take in the files write() made: of a saved run, or of the parts of one in blocks that this project holds, each
        its state folder with what write() returned. keep: for each of them the keys of the rows wanted, by table; every row
        of a table not in it. only: the tables wanted, and the columns of each besides its key (None: every column).
        A step may return early in a block where it has nothing to do, so a table of columns, a timetable or a chain is put
        together from the parts that have it, and one of a table that no part divides is the first's."""
        keep = keep or [{} for _ in saves]
        divided = frozenset().union(*keep)
        found: dict[str, list[tuple[Path, pl.Expr]]] = {}
        for (state, saved), keys in zip(saves, keep):
            for entity in saved["extra"]:
                if only is not None and entity not in only:
                    continue
                file, mine = state / "extra" / f"{entity}.parquet", pl.lit(True)
                if entity in divided:
                    mine = pl.col(self._key(entity)).is_in(pl.Series(keys.get(entity, []), dtype=pl.Int64).implode())
                elif entity in found:
                    continue
                found.setdefault(entity, []).append((file, mine))
        for entity, files in found.items():
            scan = stack_scan([file for file, _ in files], entity, fill=True, rows=[mine for _, mine in files])
            wanted = None if only is None else only[entity]
            if wanted is not None:
                scan = scan.select([c for c in scan.collect_schema().names() if c == self._key(entity) or c in wanted])
            self._frames[entity] = scan.collect()
        parts = [_windows_and_chains(state, saved, keys) for (state, saved), keys in zip(saves, keep)]
        self.timetables, self.chains = _joined(parts, divided)


Kept = tuple[dict[tuple[str, str], Timetable], dict[tuple[str, str | None, str], Chain]]


def _windows_and_chains(state: Path, saved: dict, keep: dict[str, np.ndarray]) -> Kept:
    """The timetables and the chains that one save holds, of these owners and choosers."""
    timetables: dict[tuple[str, str], Timetable] = {}
    chains: dict[tuple[str, str | None, str], Chain] = {}
    if saved["timetables"]:
        with np.load(state / "timetables.npz") as z:
            for n, (owner, alternatives) in enumerate(saved["timetables"]):
                got = {name: z[f"arr_{n * len(_TIMETABLE_ARRAYS) + k}"] for k, name in enumerate(_TIMETABLE_ARRAYS)}
                if owner in keep:  # the windows of these owners
                    mine = np.isin(got["owners"], keep[owner])
                    got["owners"], got["windows"] = got["owners"][mine], got["windows"][mine]
                timetables[owner, alternatives] = Timetable(**got)
    for n, (choosers, previous_by, alternatives) in enumerate(saved["chains"]):
        df = pl.read_parquet(state / "chains" / f"{n}.parquet")
        if "chooser" not in df.columns:  # choicegraph 0.2.0 saved it; only a run in blocks reads who chose
            df = df.with_columns(chooser=pl.lit(-1, pl.Int64))
        if choosers in keep:  # those that these rows began: a chain's own key is of whatever previous_by names
            df = df.filter(pl.col("chooser").is_in(pl.Series(keep[choosers]).implode()))
        chains[choosers, previous_by, alternatives] = Chain(*(df[c].to_numpy() for c in df.columns))
    return timetables, chains


def _joined(parts: Sequence[Kept], divided: Collection[str]) -> Kept:
    """The timetables and chains of several parts of a run as one. divided: the tables whose rows the parts share out;
    those of another table are the same in every part."""
    if len(parts) == 1:
        return parts[0]
    timetables: dict[tuple[str, str], list[Timetable]] = {}
    chains: dict[tuple[str, str | None, str], list[Chain]] = {}
    for held, begun in parts:
        for key, tt in held.items():
            timetables.setdefault(key, []).append(tt)
        for chained, last in begun.items():
            chains.setdefault(chained, []).append(last)
    out: Kept = ({}, {})
    for key, windows in timetables.items():
        windows = windows if key[0] in divided else windows[:1]
        out[0][key] = replace(
            windows[0],
            owners=np.concatenate([tt.owners for tt in windows]),
            windows=np.concatenate([tt.windows for tt in windows]),
        )
    for chained, lasts in chains.items():
        # an empty one says nothing of the type of the keys
        lasts = [c for c in (lasts if chained[0] in divided else lasts[:1]) if len(c)]
        out[1][chained] = Chain()
        if lasts:
            out[1][chained].update(
                *(np.concatenate([getattr(c, part) for c in lasts]) for part in ("keys", "positions", "choosers"))
            )
    return out


def _clash(df: pl.DataFrame, others: pl.DataFrame) -> str:
    """Which column of the new rows df and of the rows `others`, which hold it already, would mix two sorts of values,
    or ''."""
    return next((f"{c} {said}" for c in others.columns[1:] if (said := mixes(others[c], df[c]))), "")


def _stacked(df: pl.DataFrame, others: pl.DataFrame) -> pl.DataFrame:
    """The new rows df of some columns with the rows `others`, which hold the key and columns of df already. Text
    columns are stacked as plain text, as two models' labels have no type in common."""
    for c in others.columns[1:]:
        if is_empty(others[c]):
            others = others.with_columns(pl.lit(None, df.schema[c]).alias(c))
        elif is_empty(df[c]):
            df = df.with_columns(pl.lit(None, others.schema[c]).alias(c))
    parts = (part.with_columns(pl.selectors.enum().cast(pl.String)) for part in (df, others))
    return pl.concat(parts, how="diagonal_relaxed")


def write(project: Project, folder: Path, part: bool, kept: bool = True) -> dict:
    """Write the state files under folder/state and return what run.json keeps of it. part: this is a part of a run in
    blocks, whose skim versions stay in the run's folder (core.steps.block_processes.Carried lists them). kept: False for a run that
    keeps its results only, which writes none."""
    said = {
        **resume.record(project),
        **project._read_in,
        "given": project._given,
        **({"packages": project._packages_named} if project._packages_told else {}),
        "mode": project._mode,
        "upto": project._upto,
        "ran": list(project._ran),
        "skims": project.world.skim_catalog.digest(),
    }
    if not kept:
        return {**said, **NOTHING}
    versions = project.world.skim_catalog.version_records()
    matrices = {} if part or project._upto is None else project._matrices
    for name, summed in matrices.items():
        (folder / "state" / "matrices").mkdir(parents=True, exist_ok=True)
        summed.save(folder / "state" / "matrices" / f"{name}.npz")
    return {
        **said,
        **project._held.write(folder / "state"),
        "matrices": list(matrices),
        "skim_versions": rebase(versions if part else link_skims(versions, folder), folder, folder),
    }


def drop(folder: Path, by: Project | None = None) -> None:
    """Take out of a finished run what only a loaded, explained or resumed run reads: all of state/ but the shadow
    prices, which a later run starts from, and checkpoints, which are saved runs of their own. by: the project that saved
    the run, which may go on reading its skim versions there; where Windows would not let it, they go when it does."""
    here = Layout(folder)
    keep = [here.shadow, here.checkpoints]
    if by is not None and in_use(here.skims):
        keep.append(here.skims)
        once_gone(by, here.skims, partial(_drop_ours, runs.claim(folder), folder))
    for path in list(here.state.iterdir()) if here.state.is_dir() else ():
        if path not in keep:
            delete(path)
    if here.state.is_dir() and not any(here.state.iterdir()):
        here.state.rmdir()


def _drop_ours(still_there: Callable[[], None], folder: Path) -> None:
    """`drop`, if the run that was in the folder is still there (`runs.claim`)."""
    with contextlib.suppress(SpecError):
        still_there()
        drop(folder)


def views(metas: Iterable[dict]) -> list[dict]:
    """The columns `as:` made (`Held.chosen`), as the run.json of the parts of a run list them: one with no chooser of a
    model has no column of it."""
    out: dict[tuple[str, str], dict] = {}
    for view in (v for meta in metas for v in meta["views"]):
        out.setdefault((view["entity"], view["column"]), view)
    return list(out.values())


def merge(saves: list[Path], states: list[dict], out: Path, partitioned: frozenset[str]) -> dict:
    """Put the state files of a run in blocks together under out/state, and return what run.json says of them. saves,
    states: the folder of each block's save and what its run.json says; partitioned: the tables whose rows the blocks
    share out (every block holds the others whole)."""
    whole = Held(Declarations())
    extra: dict[str, list[Path]] = {}
    for folder, saved in zip(saves, states):
        for entity in saved["extra"]:
            extra.setdefault(entity, []).append(folder / "state" / "extra" / f"{entity}.parquet")
    parts = [_windows_and_chains(folder / "state", saved, {}) for folder, saved in zip(saves, states)]
    whole.timetables, whole.chains = _joined(parts, partitioned)
    named = whole.write(out / "state")
    for entity, files in extra.items():  # stacked as files, not held
        files = files if entity in partitioned else files[:1]
        stack_files(files, out / "state" / "extra" / f"{entity}.parquet", fill=True)
    versions = rebase(states[0]["skim_versions"], saves[0], out)  # every block has the same
    return {**states[0], **named, "extra": list(extra), "skim_versions": versions}


def link_skims(records: list[dict], folder: Path) -> list[dict]:
    """The records of these skim versions as `folder` keeps them: each version is under its state/skims, a link to the
    files its step wrote, which the run deletes once newer versions follow."""
    out = []
    for v in records:
        written, here = Path(v["folder"]), Layout(folder.resolve()).skims / Path(v["folder"]).name
        if written.is_dir() and written.resolve() != here.resolve():
            shutil.rmtree(here, ignore_errors=True)
            shutil.copytree(written, here, copy_function=link_file)
        out.append({**v, "folder": str(here)})
    return out


def rebase(records: list[dict], old: Path, new: Path) -> list[dict]:
    """Skim version records written for run folder `old`, written again for `new` (the parts of a run in
    blocks become one run in another folder): a version in `new` is relative to it, whatever its record says."""
    folders = [runs.absolute(v["folder"], old).resolve() for v in records]
    return [
        {**v, "folder": runs.relative_to(at, new) if new.resolve() in at.parents else str(at)}
        for v, at in zip(records, folders)
    ]


def read(
    project: Project,
    folder: Path,
    saved: dict,
    keep: Sequence[dict[str, np.ndarray]] = (),
    only: dict[str, set[str] | None] | None = None,
    versions: list[dict] | None = None,
    saves: Sequence[tuple[Path, dict]] = (),
) -> None:
    """Put the state that run.json and the files beside it hold back into a loaded project.
    saves: the folders the project was loaded from, each with the state of its run.json, when there are several, this one
    first (World.load). keep: of each, the keys of the rows a block of households holds, by table (core.world.block_rows): the
    state of other rows is left out.
    versions: the skim versions to lay over the skims, every one of which has to be there, instead of the ones the save
    lists, of which those that are gone are a warning (a run in blocks keeps its own list, which moves on after a save)."""
    project._held.read([(at / "state", said) for at, said in saves or [(folder, saved)]], keep, only)
    for name in saved.get("matrices", ()):
        project._matrices[name] = OdMatrices.load(folder / "state" / "matrices" / f"{name}.npz")
    if not project._team.alone and saved["skims"] not in (None, now := project.world.skim_catalog.digest()):
        raise DataError(
            f"the skim store changed while the run was going (it was {saved['skims']} and is now {now}), so the "
            "blocks would not all read the same skims; run it again"
        )
    if versions is not None:
        project.world.skim_catalog.set_versions(versions)
        return
    records = [{**v, "folder": str(runs.absolute(v["folder"], folder))} for v in saved["skim_versions"]]
    problems = project.world.skim_catalog.reopen(records)
    if problems:
        warnings.warn(
            f"{folder}: the skims this run wrote are not all there, so a model that read them will read the "
            "catalog's skims or older versions instead:\n  " + "\n  ".join(problems),
            stacklevel=3,
        )
