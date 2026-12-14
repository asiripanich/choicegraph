"""Two ways to run a model step's chunks side by side, in place of run_named's loop.

threads    a thread pool in this process: workers see the parent's tables and skims.
processes  a pool of spawned workers that live as long as the run. Each opens the project
           (specs, coefficients, skim store) once. A task names the step's compiled model and
           the tables of its data context, written once per call as Arrow files that every
           worker maps; only the chosen rows come back.

Both cut the choosers into consecutive slices and put the results back in order, so the
choice log is the one a whole run writes."""

import contextvars
import multiprocessing as mp
import os
import pickle
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.core import choice
from choicegraph.core.reasons import SCOPE

from common import Sampler, patch_run_named

MIN_ROWS = 500  # below this a step runs whole
real = choice.run_named
stats = {"split": 0.0, "whole": 0.0, "ship": 0.0, "ship_mb": 0.0, "calls": 0, "workers_mb": 0.0}


def _slices(n, w):
    cuts = [i * n // w for i in range(w + 1)]
    return [(a, b - a) for a, b in zip(cuts, cuts[1:]) if b > a]


def use_threads(workers: int) -> None:
    pool = ThreadPoolExecutor(workers)

    def run_named(compiled, ctx, choosers, **kw):
        t = time.perf_counter()
        if choosers.height < MIN_ROWS or kw.get("redraw") is not None:
            out = real(compiled, ctx, choosers, **kw)
            stats["whole"] += time.perf_counter() - t
            return out
        jobs = [
            pool.submit(contextvars.copy_context().run, real, compiled, ctx, choosers.slice(a, n), **kw)
            for a, n in _slices(choosers.height, workers)
        ]
        out = choice._concat_results([j.result() for j in jobs])
        stats["split"] += time.perf_counter() - t
        stats["calls"] += 1
        return out

    patch_run_named(run_named)


# ---------------------------------------------------------------- processes
_W: dict = {}


def _start(skim_folder, numba_threads):
    from choicegraph.skimstore import SkimStore

    _W.update(skims=SkimStore(skim_folder), models={}, tables={}, sampler=Sampler())
    _W["sampler"].start()


class _Keep:
    """The reasons scope, settled by the parent: the keys that get reasons (None: all)."""

    def __init__(self, keys):
        self.keys = keys

    def keep(self, entity, ids):
        return None if self.keys is None else np.isin(np.asarray(ids, np.int64), self.keys)


def _table(path):
    if path not in _W["tables"]:
        if len(_W["tables"]) > 64:
            _W["tables"].clear()
        _W["tables"][path] = pl.scan_ipc(path).collect()
    return _W["tables"][path]


def _work(task):
    from choicegraph.data import DataContext

    model_path, paths, meta, cpath, a, n, kw, keep = task
    if model_path not in _W["models"]:
        _W["models"][model_path] = pickle.loads(Path(model_path).read_bytes())
    ids, rel, zones, timetables = pickle.loads(meta)
    ctx = DataContext({k: _table(p) for k, p in paths.items()}, ids, rel, _W["skims"], zones, timetables=timetables)
    token = SCOPE.set(_Keep(keep))
    try:
        out = real(_W["models"][model_path], ctx, _table(cpath).slice(a, n), **kw)
    finally:
        SCOPE.reset(token)
    return out, os.getpid(), _W["sampler"].peak


def use_processes(workers: int, skim_folder) -> dict:
    """Start the pool; returns what starting cost."""
    os.environ["POLARS_MAX_THREADS"] = os.environ["NUMBA_NUM_THREADS"] = "1"  # read by the children as they import
    t = time.perf_counter()
    pool = mp.get_context("spawn").Pool(workers, _start, (str(skim_folder), 1))
    pool.map(_warm, range(workers * 4))
    started = time.perf_counter() - t
    folder = Path(tempfile.mkdtemp(prefix="cg-ship-"))
    models: dict = {}
    sent: dict = {}  # id(frame) -> (frame, path): a table unchanged since it was sent is not sent again
    count = [0]
    peaks: dict = {}

    def ship(df):
        have = sent.get(id(df))
        if have is not None and have[0] is df:
            return have[1]
        count[0] += 1
        path = str(folder / f"t{count[0]}.arrow")
        df.write_ipc(path, compression="uncompressed")
        stats["ship_mb"] += os.path.getsize(path) / 2**20
        sent[id(df)] = (df, path)
        return path

    def run_named(compiled, ctx, choosers, **kw):
        t = time.perf_counter()
        if choosers.height < MIN_ROWS or kw.get("redraw") is not None:
            out = real(compiled, ctx, choosers, **kw)
            stats["whole"] += time.perf_counter() - t
            return out
        if id(compiled) not in models:
            count[0] += 1
            path = folder / f"m{count[0]}.pkl"
            path.write_bytes(pickle.dumps(compiled, protocol=5))
            models[id(compiled)] = (compiled, str(path))
        chooser = compiled.spec.choosers
        paths = {k: ship(v) for k, v in ctx.tables.items() if k != chooser or v is not choosers}
        cpath = ship(choosers)
        paths.setdefault(chooser, cpath)
        scope = SCOPE.get()
        keep = None
        if scope is not None:
            ids = choosers[ctx.id_column(chooser)].to_numpy()
            mask = scope.keep(chooser, ids)
            keep = None if mask is None else ids[mask]
        meta = pickle.dumps((ctx.ids, ctx.relations, ctx.zones, ctx.timetables), protocol=5)
        stats["ship"] += time.perf_counter() - t
        tasks = [
            (models[id(compiled)][1], paths, meta, cpath, a, n, kw, keep) for a, n in _slices(choosers.height, workers)
        ]
        got = pool.map(_work, tasks, chunksize=1)
        for _, pid, mb in got:
            peaks[pid] = max(peaks.get(pid, 0.0), mb)
        stats["workers_mb"] = sum(peaks.values())  # each worker's own peak, added up
        out = choice._concat_results([g[0] for g in got])
        stats["split"] += time.perf_counter() - t
        stats["calls"] += 1
        return out

    patch_run_named(run_named)
    return {"started": started, "pool": pool}


def _warm(_):
    import choicegraph.engine  # noqa: F401

    time.sleep(0.05)
