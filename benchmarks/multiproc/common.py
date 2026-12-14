"""Shared pieces of the multiprocessing prototype: scaled MTC data, memory and step timing.

    python benchmarks/multiproc/common.py MTC_DATA OUT --households 4 --zones 10

writes a prototype_mtc data folder with every household copied 4 times and the 25 zones
tiled to 250 (a skim store beside it), so destination steps meet a realistic zone count."""

import argparse
import ctypes
import sys
import threading
import time
from pathlib import Path

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core import project as core_project
from choicegraph.core.project import Project, ProjectDecl

MTC = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"


def scale(data: Path, out: Path, hh_times: int, zone_times: int) -> None:
    from choicegraph.skimstore import SkimStore, SkimStoreWriter, convert_omx

    out.mkdir(parents=True, exist_ok=True)
    hh, per, lu = (
        pl.read_csv(data / f"{n}.csv", infer_schema_length=None) for n in ("households", "persons", "land_use")
    )
    Z = lu.height
    hstep, pstep = int(hh["HHID"].max()) + 1, int(per["PERID"].max()) + 1
    rng = np.random.default_rng(1)
    H, P = [], []
    for k in range(hh_times):
        shift = pl.Series(rng.integers(0, zone_times, hh.height) * Z)
        H.append(hh.with_columns(pl.col("HHID") + k * hstep, pl.col("TAZ") + shift))
        P.append(per.with_columns(pl.col("PERID") + k * pstep, pl.col("household_id") + k * hstep))
    pl.concat(H).write_csv(out / "households.csv")
    pl.concat(P).write_csv(out / "persons.csv")
    pl.concat([lu.with_columns(pl.col("TAZ") + k * Z) for k in range(zone_times)]).write_csv(out / "land_use.csv")
    small = out / "skims_25"
    if not (small / "manifest.json").exists():
        convert_omx(data / "skims.omx", small)
    src = SkimStore(small)
    jitter = 1 + 0.2 * rng.random((Z * zone_times, Z * zone_times))
    with SkimStoreWriter(out / "skims", np.arange(1, Z * zone_times + 1), overwrite=True) as w:
        for name, period in src._entries:
            w.add(
                name,
                period,
                np.tile(src.matrix(name, period), (zone_times, zone_times)) * (jitter if zone_times > 1 else 1),
            )


def open_mtc(
    data, *, chunk_mb=None, build=True, households=None, seed=0, steps=None, reasons=None, root=MTC
) -> Project:
    from dataclasses import replace

    decl = replace(ProjectDecl.load(root), seed=seed, chunk_mb=chunk_mb)
    opts = {"data_dir": str(data), "skim_store": str(Path(data) / "skims"), "households": households}
    if reasons:
        opts["log.reasons"] = reasons
    p = Project(decl, build=build, run_dir=Path(data) / "run", **opts)
    if steps is not None:  # stop after this many steps; the later ones stay declared, for the steps that name them
        pkg, whole, left = p.declarations.packages["activitysim"], p._run_step, [steps]

        def run(pk, step, year, mode):
            if pk is pkg:
                left[0] -= 1
                if left[0] < 0:
                    return None
            return whole(pk, step, year, mode)

        p._run_step = run
    return p


# ---------------------------------------------------------------- memory
class _Usage(ctypes.Structure):  # rusage_info_v2, libproc
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(f"f{i}", ctypes.c_uint64) for i in range(40)]


def footprint_mb() -> float:
    """This process's memory that the system cannot drop (macOS phys_footprint): clean
    pages of mapped skims are left out, so shared skims do not count per process."""
    if sys.platform == "darwin":
        u = _Usage()
        ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(__import__("os").getpid(), 2, ctypes.byref(u))
        return u.f7 / 2**20
    for line in open("/proc/self/status"):
        if line.startswith("RssAnon"):
            return int(line.split()[1]) / 1024
    return float("nan")


class Sampler(threading.Thread):
    def __init__(self, every=0.01):
        super().__init__(daemon=True)
        self.every, self.peak, self.on = every, 0.0, True

    def run(self):
        while self.on:
            self.peak = max(self.peak, footprint_mb())
            time.sleep(self.every)

    def reset(self) -> float:
        p, self.peak = self.peak, footprint_mb()
        return p


# ---------------------------------------------------------------- replacing run_named everywhere
def patch_run_named(new) -> None:
    from choicegraph.core import choice

    old = choice.run_named
    for m in list(sys.modules.values()):
        if getattr(m, "run_named", None) is old:
            m.run_named = new  # type: ignore[attr-defined]  # modules import it by name


def time_steps(rows: list, sampler: Sampler | None = None):
    """Record every step's seconds, its seconds inside run_named, and its memory peak."""
    from choicegraph.core import choice

    inner = {"t": 0.0, "n": 0, "depth": 0}
    real = choice.run_named

    def timed(*a, **k):
        inner["depth"] += 1
        t = time.perf_counter()
        try:
            return real(*a, **k)
        finally:
            inner["depth"] -= 1
            if not inner["depth"]:
                inner["t"] += time.perf_counter() - t
                inner["n"] += 1

    patch_run_named(timed)
    run = core_project.Project._run_step

    def step_(self, pkg, step, year, mode):
        inner["t"], inner["n"] = 0.0, 0
        before = footprint_mb()
        if sampler:
            sampler.reset()
        t = time.perf_counter()
        out = run(self, pkg, step, year, mode)
        rows.append(
            {
                "step": step.label,
                "kind": step.options.get("kind", step.kind),
                "s": time.perf_counter() - t,
                "in_run_named": inner["t"],
                "calls": inner["n"],
                "before_mb": before,
                "peak_mb": sampler.reset() if sampler else 0.0,
                "rows": 0 if out is None else len(out.keys),
            }
        )
        return out

    core_project.Project._run_step = step_


def choices(p: Project) -> pl.DataFrame:
    return p.log.frame.sort("model", "key", "option")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--households", type=int, default=1)
    ap.add_argument("--zones", type=int, default=1)
    a = ap.parse_args()
    scale(a.data, a.out, a.households, a.zones)
