"""What a project holds in memory besides the world and the log, saved with a run.

A step changes more than the world's rows: python steps attach columns
(`_extra`), scheduling models fill time windows (`_timetables`) and the last choice of each
chain (`_chains`), and a loop's iterations write skim versions. A run saved after all of its
steps does not need them, but a run saved before a step does, to call the model as it stood
or to carry on from there. They go in `state/` (with `world/` and `log/` in a finished run, core.layout), and the part
that is small and not tables in run.json under "state":

    state/extra/<table>.parquet              columns python steps attached
    state/timetables.npz                     the windows, one set of arrays per timetable
    state/chains/<n>.parquet                 key, pos: the last choice of each chain
    run.json state.upto                      the step the run stopped before (run_until), or null
    run.json state.skim_versions             the skim versions written, reopened from their folders (relative to
                                             the run folder when they are inside the run's own folders)
    run.json state.reads, state.steps        what the steps run so far read (core.resume), checked on resume

Not saved: the loop's averaged matrices (a checkpoint inside a loop cannot be carried on from) and
random streams (a draw depends only on the seed, the step and the chooser).
"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ..errors import DataError
from ..timetable import Timetable
from . import resume, runs
from .rounds import Chain

if TYPE_CHECKING:
    from .project import Project

_TIMETABLE_ARRAYS = ("owners", "alt_ids", "starts", "ends", "periods", "windows")


def write(project: Project, folder: Path) -> dict:
    """Write the state files under folder/state and return what run.json keeps of it."""
    state = folder / "state"
    for old in (state / "extra", state / "chains"):  # an earlier save of this folder, replaced
        if old.exists():
            for f in old.glob("*.parquet"):
                f.unlink()
    extra = []
    for entity, df in project._extra.items():
        (state / "extra").mkdir(parents=True, exist_ok=True)
        df.write_parquet(state / "extra" / f"{entity}.parquet")
        extra.append(entity)
    timetables = []
    arrays: list[np.ndarray] = []  # six per timetable, in the order of _TIMETABLE_ARRAYS
    for key, tt in project._timetables.items():
        timetables.append(list(key))
        arrays += [np.asarray(getattr(tt, name)) for name in _TIMETABLE_ARRAYS]
    if arrays:
        state.mkdir(exist_ok=True)
        np.savez(state / "timetables.npz", *arrays)
    elif (state / "timetables.npz").exists():
        (state / "timetables.npz").unlink()
    chains = []
    for n, (key, last) in enumerate(project._chains.items()):
        (state / "chains").mkdir(parents=True, exist_ok=True)
        pl.DataFrame({"key": last.keys, "pos": last.positions}).write_parquet(state / "chains" / f"{n}.parquet")
        chains.append(list(key))
    return {
        **resume.record(project),
        "mode": project._mode,
        "upto": project._upto,
        "ran": list(project._ran),
        "extra": extra,
        "timetables": timetables,
        "chains": chains,
        "skims": project.world.skim_catalog.digest(),
        "skim_versions": _versions_in(project, folder),
    }


def _versions_in(project: Project, folder: Path) -> list[dict]:
    """The skim versions written so far, with each folder relative to the run folder when it lies in the
    run's own folder tree (project.run_dir), so that the run can be moved; else absolute."""
    inside = project.run_dir.resolve()
    out = []
    for v in project.world.skim_catalog.version_records():
        where = Path(v["folder"]).resolve()
        if project._temporary and inside in where.parents:  # save took it along, to the same place
            shown = str(where.relative_to(inside))
        else:
            shown = runs.relative_to(where, folder) if where == inside or inside in where.parents else str(where)
        out.append({**v, "folder": shown})
    return out


def rebase(records: list[dict], old: Path, new: Path) -> list[dict]:
    """Skim version records written for run folder `old`, written again for `new` (the parts of a run in
    blocks become one run in another folder)."""
    out = []
    for v in records:
        where = runs.absolute(v["folder"], old)
        shown = v["folder"] if Path(v["folder"]).is_absolute() else runs.relative_to(where, new)
        out.append({**v, "folder": shown})
    return out


def read(
    project: Project,
    folder: Path,
    meta: dict,
    keep: dict[str, np.ndarray] | None = None,
    only: dict[str, set[str] | None] | None = None,
    versions: list[dict] | None = None,
) -> None:
    """Put saved state back into a loaded project. Skim versions that are gone are a warning.
    keep: the keys of the rows a block of households holds, by table (core.share): the state of other
    rows is left out.
    versions: the skim versions to lay over the skims instead of the ones the save lists (a run in blocks keeps its
    own list, which the passes after the save have moved on from)."""
    state = folder / "state"
    saved = meta.get("state")
    if saved is None:  # a run saved before state was kept
        return
    upto = saved["upto"]
    project._upto = None if upto is None else (int(upto[0]), bool(upto[1]))
    project._ran = list(saved["ran"])
    project._made = resume.noted(saved)
    keep = keep or {}
    for entity in saved["extra"]:
        if only is not None and entity not in only:
            continue
        extra = pl.read_parquet(state / "extra" / f"{entity}.parquet")
        if only is not None and only[entity] is not None:
            key = project.declarations.entities[entity].key
            extra = extra.select([c for c in extra.columns if c == key or c in only[entity]])  # type: ignore[operator]
        if entity in keep:
            extra = extra.filter(
                pl.col(project.declarations.entities[entity].key).is_in(pl.Series(keep[entity]).implode())
            )
        project._extra[entity] = extra
    if saved["timetables"]:
        with np.load(state / "timetables.npz") as z:
            for n, key in enumerate(saved["timetables"]):
                got = {name: z[f"arr_{n * len(_TIMETABLE_ARRAYS) + k}"] for k, name in enumerate(_TIMETABLE_ARRAYS)}
                if key[0] in keep:  # the windows of this block's owners
                    mine = np.isin(got["owners"], keep[key[0]])
                    got["owners"], got["windows"] = got["owners"][mine], got["windows"][mine]
                project._timetables[key[0], key[1]] = Timetable(**got)
    for n, key in enumerate(saved["chains"]):
        df = pl.read_parquet(state / "chains" / f"{n}.parquet")
        if key[0] in keep:
            df = df.filter(pl.col("key").is_in(pl.Series(keep[key[0]]).implode()))
        project._chains[key[0], key[1], key[2]] = Chain(df["key"].to_numpy(), df["pos"].to_numpy())
    if not project._team.alone and saved["skims"] not in (None, now := project.world.skim_catalog.digest()):
        raise DataError(
            f"the skim store changed while the run was going (it was {saved['skims']} and is now {now}), so the "
            "blocks would not all read the same skims; run it again"
        )
    records = saved["skim_versions"] if versions is None else versions
    records = [{**v, "folder": str(runs.absolute(v["folder"], folder))} for v in records]
    problems = project.world.skim_catalog.reopen(records)
    if problems:
        warnings.warn(
            f"{folder}: the skims this run wrote are not all there, so a model that read them will read the "
            "catalog's skims or older versions instead:\n  " + "\n  ".join(problems),
            stacklevel=3,
        )
