"""Memory held by a choicegraph run: what holds it, by holder, table and column.

    python benchmarks/memory/measure.py PROJECT DATA SKIMS HOUSEHOLDS OUT [--only=STEP,..] [--teardown]

Runs PROJECT as `choicegraph run` does (HOUSEHOLDS is a count, or "all"). After each step it
records the process's own memory as the progress table reports it, again after gc.collect()
and malloc_trim(0), and an inventory of every Polars column and NumPy array the project
holds, with each buffer counted once (by address). With --only the inventory is taken only
at the named steps and at the end. At the end it prints a DIGEST, a row hash of the
households, persons, tours and trips tables, which a storage change must leave as it was.

`held(project)` is the inventory in bytes by holder; tests/test_memory_held.py calls it.
"""

from __future__ import annotations

import argparse
import ctypes
import gc
import json
import logging
import mmap
import shutil
import sys
import tempfile
import time
import types
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from choicegraph.core.check.graph import describe
from choicegraph.core.project import Project
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.machine.memory import memory

NEWEST = pl.CompatLevel.newest()
SKIP_TYPES = (
    types.ModuleType,
    type,
    types.FunctionType,
    types.BuiltinFunctionType,
    types.MethodType,
    str,
    bytes,
    int,
    float,
    bool,
    type(None),
)

# Exported Arrow arrays are kept until the inventory ends. Freed, their addresses could be
# reused by the next column, which would then be counted as shared with the one before.
_ALIVE: list[Any] = []

# The holders a test or a README reports. The inventory's own names are on the left.
HOLDERS = {
    "world.rows": "stored rows",
    "world.links": "links",
    "world.derived": "derived cache",
    "snapshot.partial": "snapshot",
    "snapshot.tables": "snapshot",
    "snapshot.counted": "snapshot",
    "snapshot.indexes": "snapshot",
    "project.results": "results",
    "project.matrices": "matrices",
    "project.models": "models",  # compiled models: fixed per scenario, not per household
}


def column_buffers(s: pl.Series) -> list[tuple[int, int]]:
    """[(address, size)] of the Arrow buffers behind a Series."""
    try:
        arr = s.to_arrow(compat_level=NEWEST)
    except Exception:  # a type Arrow can't export: count its estimate under its own id
        return [(id(s), int(s.estimated_size()))]
    _ALIVE.append(arr)
    chunks = arr.chunks if hasattr(arr, "chunks") else [arr]
    return [(b.address, b.size) for c in chunks for b in c.buffers() if b is not None and b.size]


class Inventory:
    def __init__(self) -> None:
        self.seen_objects: set[int] = set()
        self.seen_buffers: dict[int, int] = {}  # address -> size already counted
        self.rows: list[dict[str, Any]] = []
        self.python_bytes: dict[str, int] = defaultdict(int)

    def frame(self, holder: str, name: str, df: pl.DataFrame) -> None:
        for col in df.columns:
            self.series(holder, name, col, df[col], df.height)

    def series(self, holder: str, table: str, col: str, s: pl.Series, n: int) -> None:
        new = shared = 0
        for addr, size in column_buffers(s):
            if addr in self.seen_buffers:
                shared += size
            else:
                self.seen_buffers[addr] = size
                new += size
        self.rows.append(
            {
                "holder": holder,
                "table": table,
                "column": col,
                "dtype": str(s.dtype),
                "rows": n,
                "bytes": new,
                "shared_bytes": shared,
                "est": int(s.estimated_size()),
                "nulls": int(s.null_count()),
            }
        )

    def array(self, holder: str, name: str, a: np.ndarray) -> None:
        base: Any = a
        while isinstance(getattr(base, "base", None), np.ndarray):
            base = base.base
        owner = getattr(base, "base", None)  # what gave a view its memory: np.frombuffer goes through a memoryview
        if isinstance(base, np.memmap) or isinstance(getattr(owner, "obj", owner), mmap.mmap):
            kind, size = "memmap", 0  # a mapped file is the system's, not the run's
        else:
            kind, size = "ndarray", int(base.nbytes)
        addr = base.__array_interface__["data"][0]
        new = shared = 0
        if addr in self.seen_buffers:
            shared = size
        else:
            self.seen_buffers[addr] = size
            new = size
        self.rows.append(
            {
                "holder": holder,
                "table": name,
                "column": kind,
                "dtype": str(a.dtype),
                "rows": int(a.shape[0]) if a.ndim else 1,
                "shape": list(a.shape),
                "bytes": new,
                "shared_bytes": shared,
                "est": int(a.nbytes),
            }
        )

    def walk(self, holder: str, name: str, obj: Any, depth: int = 0) -> None:
        if isinstance(obj, SKIP_TYPES) or id(obj) in self.seen_objects:
            return
        self.seen_objects.add(id(obj))
        if isinstance(obj, pl.DataFrame):
            self.frame(holder, name, obj)
            return
        if isinstance(obj, pl.Series):
            self.series(holder, name, obj.name, obj, obj.len())
            return
        if isinstance(obj, pl.LazyFrame):
            return
        if isinstance(obj, np.ndarray):
            self.array(holder, name, obj)
            return
        if depth > 12:
            return
        try:
            self.python_bytes[holder] += sys.getsizeof(obj)
        except Exception:
            pass
        if isinstance(obj, dict):
            small = len(obj) > 2000  # a big dict of scalars: count its items, do not name each
            for k, v in obj.items():
                if small and isinstance(v, (int, float, str)) and isinstance(k, (int, float, str, tuple)):
                    self.python_bytes[holder] += sys.getsizeof(k) + sys.getsizeof(v)
                    continue
                self.walk(holder, f"{name}[{str(k)[:60]}]" if depth < 3 else name, v, depth + 1)
                if not isinstance(k, SKIP_TYPES):
                    self.walk(holder, name, k, depth + 1)
            return
        if isinstance(obj, (list, tuple, set, frozenset)):
            if len(obj) > 5000 and all(isinstance(x, (int, float, str)) for x in list(obj)[:50]):
                self.python_bytes[holder] += sum(sys.getsizeof(x) for x in obj)
                return
            for i, v in enumerate(obj):
                self.walk(holder, f"{name}[{i}]" if depth < 3 and len(obj) < 50 else name, v, depth + 1)
            return
        if (type(obj).__module__ or "").startswith(("numba", "llvmlite", "threading", "logging", "pyarrow", "polars")):
            return
        d = getattr(obj, "__dict__", None)
        if isinstance(d, dict):
            for k, v in d.items():
                self.walk(holder, f"{name}.{k}" if depth < 3 else name, v, depth + 1)
        for slot in getattr(type(obj), "__slots__", ()) or ():
            if hasattr(obj, slot):
                self.walk(holder, f"{name}.{slot}" if depth < 3 else name, getattr(obj, slot), depth + 1)
        if callable(obj) and getattr(obj, "__closure__", None):
            for cell in obj.__closure__:
                try:
                    self.walk(holder, name, cell.cell_contents, depth + 1)
                except ValueError:  # an empty cell
                    pass


def inventory(project: Project) -> dict[str, Any]:
    """Every Polars column and NumPy array the project holds: {"rows": [...], "python_bytes": {...}}.

    The order matters, since a buffer is counted under the first holder that reaches it:
    stored rows first, then what shares their memory.
    """
    inv = Inventory()
    w = project.world
    for n, df in w._rows.items():
        inv.walk("world.rows", n, df)
    for n, df in w._links.items():
        inv.walk("world.links", n, df)
    for n, df in w._measures.items():
        inv.walk("world.measures", n, df)
    for (e, _), values in w._derived.items():
        inv.walk("world.derived", e, values)
    for snap in [w._snapshot] if w._snapshot is not None else []:
        for n, df in snap._partial.items():
            inv.walk("snapshot.partial", n, df)
        for n, df in snap._tables.items():
            inv.walk("snapshot.tables", n, df)
        inv.walk("snapshot.counted", "counted", snap._counted)
        for n, index in snap._indexes.items():
            inv.walk("snapshot.indexes", n, index)
    for e, df in project._held._frames.items():
        inv.walk("project.extra", e, df)
    for key, r in project.results.items():
        inv.walk("project.results", key, r)
    for key, m in project._matrices.items():
        inv.walk("project.matrices", key, m)
    inv.walk("project.timetables", "timetables", project._held.timetables)
    inv.walk("project.chains", "chains", project._held.chains)
    inv.walk("project.models", "models", project._models._compiled)
    inv.walk("project.log", "log", project.log)
    inv.walk("world.other", "world", w)
    inv.walk("project.other", "project", project)
    _ALIVE.clear()
    return {"rows": inv.rows, "python_bytes": dict(inv.python_bytes)}


def held(project: Project) -> dict[str, int]:
    """Bytes the project holds, by holder: stored rows, links, derived cache, snapshot, results, matrices, models, other."""
    out = dict.fromkeys(dict.fromkeys(HOLDERS.values()), 0)
    out["other"] = 0
    for r in inventory(project)["rows"]:
        out[HOLDERS.get(r["holder"], "other")] += r["bytes"]
    return out


def make_project(project_dir: str | Path, run_dir: str | Path, options: dict[str, Any]) -> Project:
    """The project as `choicegraph run` builds it, with no choice reasons logged. The run's check
    (describe) is made here, outside any step's time, as the command does before it runs."""
    project = Project(
        ProjectDecl.load(project_dir),
        None,
        run_id="run",
        run_dir=str(run_dir),
        options={"save.reasons": "none", **options},
    )
    project.graph = describe(project_dir)
    return project


def smaps() -> dict[str, int]:
    """The process's memory by kind, in bytes, from /proc (Linux)."""
    keep = ("Rss", "Pss_Anon", "Pss_File", "Pss_Shmem", "LazyFree", "Anonymous", "Swap")
    out = {}
    with open("/proc/self/smaps_rollup") as f:
        for line in f:
            k, _, v = line.partition(":")
            if k in keep:
                out[k] = int(v.split()[0]) * 1024
    return out


def digest(project: Project) -> dict[str, list[Any]]:
    """Height and row hash of the result tables the project has, in key order, with the columns sorted by name:
    the order of derived columns in a view depends on what the cache held, so the hash must not.
    Nor may it depend on a column's type: integers hash as Int64 and labels as text, so a
    run that stores columns narrower gives the same digest when its values are the same."""
    out = {}
    for name in ("households", "persons", "tours", "trips"):
        if name not in project.declarations.entities:
            continue
        t = project.view(name)
        t = t.sort(t.columns[0]).select(sorted(t.columns))
        t = t.with_columns(
            pl.col(c).cast(pl.Int64) if t[c].dtype.is_integer() else pl.col(c).cast(pl.String)
            for c, d in t.schema.items()
            if d.is_integer() or isinstance(d, pl.Enum | pl.Categorical)
        )
        out[name] = [t.height, str(t.select(pl.all().exclude(pl.Null)).hash_rows(seed=7).sum())]
    return out


def shares(project: Project) -> dict[str, dict[str, int]]:
    """Counts of tours and trips by purpose and mode, for comparing two runs that draw differently."""
    out: dict[str, dict[str, int]] = {}
    for table, columns in {"tours": ["tour_type", "tour_mode"], "trips": ["purpose", "trip_mode"]}.items():
        t = project.view(table)
        for c in columns:
            if c in t.columns:
                counts = t.group_by(c).len().sort(c)
                out[f"{table}.{c}"] = {str(k): int(n) for k, n in counts.iter_rows()}
    return out


def teardown(project: Project, out: Path) -> None:
    """Drop the holders one at a time and record what the process gives back."""
    libc = ctypes.CDLL("libc.so.6")

    def own() -> int | None:
        gc.collect()
        libc.malloc_trim(0)
        for _ in range(4):  # let the allocators give back what was freed
            time.sleep(3)
            pl.DataFrame({"a": np.arange(200_000)}).with_columns(pl.col("a") * 2)
        gc.collect()
        libc.malloc_trim(0)
        return memory().own

    w = project.world
    drops = [
        ("(before)", lambda: None),
        ("derived cache", w._derived.clear),
        ("snapshot", lambda: setattr(w, "_snapshot", None)),
        ("results", project.results.clear),
        ("links", w._links.clear),
        ("rows", w._rows.clear),
        ("extra", project._held._frames.clear),
        ("timetables", project._held.timetables.clear),
        ("chains", project._held.chains.clear),
        ("matrices", project._matrices.clear),
        ("compiled models", project._models._compiled.clear),
    ]
    torn: list[dict[str, Any]] = []
    for name, drop in drops:
        drop()
        torn.append({"dropped": name, "own": own(), **smaps()})
        print(f"  TEARDOWN after dropping {name}: own {(torn[-1]['own'] or 0) / 1e9:.3f}", flush=True)
    (out / "teardown.json").write_text(json.dumps(torn, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("data", help="the data folder (--inputs-dir)")
    ap.add_argument("skims", help="the folder that holds the skim store skims/ (--skims-dir)")
    ap.add_argument("households", help='a count, or "all"')
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", default="", help="inventory only at these steps (comma-separated) and at the end")
    ap.add_argument(
        "--teardown", action="store_true", help="drop the holders one at a time and record the process's memory"
    )
    args = ap.parse_args()
    only = {s for s in args.only.split(",") if s}
    args.out.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    libc = ctypes.CDLL("libc.so.6")
    options: dict[str, Any] = {"inputs_dir": args.data, "skims_dir": args.skims}
    if args.households != "all":
        options["sample"] = args.households
    project = make_project(args.project, args.out / "run", options)
    scratch = tempfile.mkdtemp(prefix="choicegraph-log-")
    project.log._stream_to(scratch)
    steps: list[dict[str, Any]] = []
    original = project._run_logged
    detail = open(args.out / "inventory.jsonl", "w")

    def record(name: str, seconds: float | None, last: bool = False) -> None:
        raw = memory()
        gc.collect()
        collected = memory()
        libc.malloc_trim(0)
        trimmed = memory()
        maps = smaps()
        row: dict[str, Any] = {
            "step": name,
            "seconds": seconds,
            "own_raw": raw.own,
            "own_gc": collected.own,
            "own_trim": trimmed.own,
            "peak": raw.peak,
            **maps,
        }
        text = f"  MEASURE {name}: own {(raw.own or 0) / 1e9:.2f} gc {(collected.own or 0) / 1e9:.2f} trim {(trimmed.own or 0) / 1e9:.2f}"
        text += f" anon {maps['Anonymous'] / 1e9:.2f} lazyfree {maps['LazyFree'] / 1e9:.2f}"
        if not only or name in only or last:
            t = time.perf_counter()
            inv = inventory(project)
            total = sum(r["bytes"] for r in inv["rows"])
            row |= {
                "inventory": total,
                "python": sum(inv["python_bytes"].values()),
                "inventory_seconds": round(time.perf_counter() - t, 2),
            }
            detail.write(json.dumps({"step": name, **inv}) + "\n")
            detail.flush()
            by: dict[str, int] = defaultdict(int)
            for r in inv["rows"]:
                by[r["holder"]] += r["bytes"]
            text += f" inventory {total / 1e9:.2f} python {sum(inv['python_bytes'].values()) / 1e9:.3f} "
            text += " ".join(f"{k}={v / 1e6:.0f}M" for k, v in sorted(by.items(), key=lambda x: -x[1])[:6])
            del inv
            gc.collect()
        steps.append(row)
        print(text, flush=True)

    def run_logged(pkg: Any, i: int, mode: str) -> Any:
        t = time.perf_counter()
        result = original(pkg, i, mode)
        seconds = time.perf_counter() - t
        keep = result
        del result
        record(pkg.steps[i].label, seconds)
        return keep

    project._run_logged = run_logged  # type: ignore[method-assign]  # a measuring wrapper, for this run only
    record("(loaded)", None)
    project.simulate(mode="micro")
    record("(end)", None, last=True)
    time.sleep(15)
    pl.DataFrame({"a": np.arange(1_000_000)}).with_columns(pl.col("a") * 2)  # lets the allocator give back what it can
    record("(end, 15 s later)", None, last=True)
    d = digest(project)
    print("  DIGEST", json.dumps(d), flush=True)
    (args.out / "digest.json").write_text(json.dumps(d))
    (args.out / "shares.json").write_text(json.dumps(shares(project)))
    (args.out / "steps.json").write_text(json.dumps(steps, indent=1))
    project.progress.frame().write_csv(args.out / "progress.csv")
    counts = {n: project.world.snapshot().raw(n).height for n in project.world._rows}
    (args.out / "counts.json").write_text(json.dumps(counts, indent=1))
    if args.teardown:
        teardown(project, args.out)
    shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
