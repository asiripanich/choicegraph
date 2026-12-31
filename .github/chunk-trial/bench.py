"""Trial only (not for main): is chunk_mb 256 the best size on this machine?

    python bench.py DATA SKIMS WORK [--rounds 8] [--small-rounds 6]

The sizes run in turn, in an order that rotates each round, after a warm-up run for the kernels. Two kinds of run:
"large" is every household of DATA (in blocks, as a run does by itself), "small" is a sample of 25,000 (one piece).
Each run prints one RUN line of times, chunks, memory and whether its choices equal the first run's. No data is kept
but times and hashes.
"""

import argparse
import contextlib
import io
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

import hashes
import numpy as np
import polars as pl

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SIZES = [128, 256, 512, 1024]


def sh(*command):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)


def machine():
    print("MACHINE", platform.platform(), os.cpu_count(), "logical cores", flush=True)
    if sys.platform == "darwin":
        print(sh("sysctl", "hw.memsize", "machdep.cpu.brand_string", "hw.physicalcpu", "hw.l1dcachesize",
                 "hw.l2cachesize", "hw.l3cachesize", "hw.perflevel0.physicalcpu", "hw.perflevel0.l2cachesize",
                 "hw.perflevel1.physicalcpu", "hw.perflevel1.l2cachesize"))
    elif sys.platform == "win32":
        print(sh("powershell", "-c", "Get-CimInstance Win32_Processor | Format-List Name,NumberOfCores,"
                 "NumberOfLogicalProcessors,L2CacheSize,L3CacheSize; (Get-CimInstance Win32_ComputerSystem)."
                 "TotalPhysicalMemory"))
    else:
        print(sh("lscpu"))
        print(sh("free", "-b"))
    sys.stdout.flush()


def results(run: Path, work: Path) -> dict:
    with contextlib.redirect_stdout(io.StringIO()):
        hashes.make(run, str(work / "hash.npz"))
    with np.load(work / "hash.npz") as f:
        return {k: f[k] for k in f.files}


def differs(a: dict, b: dict) -> list:
    out = sorted(set(a) ^ set(b))
    for name in sorted(set(a) & set(b)):
        x, y = a[name], b[name]
        if name.endswith("|sum"):
            same = abs(x[0] - y[0]) <= 1e-9 * max(1.0, abs(x[0])) and x[1] == y[1]
        else:
            same = x.shape == y.shape and bool((x == y).all())
        if not same:
            out.append(name)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("skims")
    ap.add_argument("work")
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--small-rounds", type=int, default=6)
    args = ap.parse_args()
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    project = work / "chunk-project"
    subprocess.run([sys.executable, ROOT / "benchmarks/kernels/region_project.py", project, "shadow"], check=True)

    def set_size(mb):
        (project / "local.yaml").write_text(
            f"inputs_dir: {Path(args.data).resolve().as_posix()}\n"
            f"skims_dir: {Path(args.skims).resolve().as_posix()}\nchunk_mb: {mb}\n", encoding="utf-8")

    cg = [sys.executable, "-m", "choicegraph"]
    env = {**os.environ, "PYTHONUTF8": "1"}
    machine()
    set_size(256)
    subprocess.run([*cg, "compile", str(project)], check=True, env=env)

    first: dict = {}

    def run(kind, extra, mb, round_):
        set_size(mb)
        began = time.perf_counter()
        done = subprocess.run([*cg, "run", str(project), "--name", kind, *extra], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=env)
        wall = time.perf_counter() - began
        if done.returncode:
            print(done.stdout[-6000:], done.stderr[-6000:])
            print("FAILED", kind, mb, round_, done.returncode, flush=True)
            return
        folder = project / "runs" / kind
        log = (folder / "run.log").read_text(encoding="utf-8")
        peak = re.search(r"the peak, ([\d.]+) GB", log)
        plan = re.search(r"^memory:.*$", log, re.M)
        steps = pl.read_csv(folder / "steps.csv", infer_schema_length=None)
        peak_gb = float(peak[1]) if peak else float(steps["peak_gb"].max())
        now = results(folder, work)
        wrong = differs(first.setdefault(kind, now), now)
        by_step = {r["name"]: [round(r["seconds"], 3), r["chunks"]] for r in steps.iter_rows(named=True)}
        print("RUN", json.dumps({"kind": kind, "mb": mb, "round": round_, "wall": round(wall, 2), "peak_gb": peak_gb,
                                 "differs": wrong[:8], "plan": plan[0] if plan and round_ < 1 else None,
                                 "steps": by_step}, separators=(",", ":")), flush=True)

    for kind, extra, rounds in (("large", [], args.rounds), ("small", ["--sample", "25000"], args.small_rounds)):
        run(kind, extra, 256, -1)  # the warm-up: not counted
        for r in range(rounds):
            shift = r % len(SIZES)
            order = SIZES[shift:] + SIZES[:shift]
            if (r // len(SIZES)) % 2:
                order = order[::-1]
            for mb in order:
                run(kind, extra, mb, r)


if __name__ == "__main__":
    main()
