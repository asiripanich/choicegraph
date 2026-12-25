"""Temporary: use choicegraph as a user would, on the slice of prototype_mtc, and say what the choices are."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CG = [str(Path(sys.executable).with_name("choicegraph"))]
failed = []


def cg(*args, code=0, show=6, **kw):
    """Run the command with its output redirected to a file, as `> out.txt 2>&1` does."""
    with open("out.txt", "wb") as f:
        done = subprocess.run([*CG, *map(str, args)], stdout=f, stderr=subprocess.STDOUT, **kw)
    text = Path("out.txt").read_bytes().decode("utf-8")  # fails when it is in another encoding
    good = done.returncode == code
    print(f"{'ok  ' if good else 'FAIL'} choicegraph {' '.join(map(str, args))} -> {done.returncode}")
    print("\n".join("     | " + line for line in (text.splitlines()[-show:] if good else text.splitlines())))
    if not good:
        failed.append(args)
    return text


def differences(a, b):
    """How the final tables of two runs differ, by column."""
    import polars as pl

    out, files = [], sorted(a.rglob("final_*.parquet"))
    for f in files:
        x, y = (pl.read_parquet(root / f.relative_to(a)) for root in (a, b))
        x, y = x.sort(x.columns[0]), y.sort(y.columns[0])
        if x.columns != y.columns or x.height != y.height:
            out.append(f"{f.stem}: {x.height} rows of {len(x.columns)} columns, and {y.height} of {len(y.columns)}")
            continue
        for c in x.columns:
            if not x[c].cast(pl.String).equals(y[c].cast(pl.String)):
                n = (x[c].cast(pl.String) != y[c].cast(pl.String)).sum()
                far = "" if not x[c].dtype.is_float() else f", at most {((x[c] - y[c]) / x[c]).abs().max():.2g} apart"
                out.append(f"{f.stem}.{c} ({x[c].dtype}): {n} of {x.height} rows{far}")
    return out or [f"none, in {len(files)} tables"]


work, *told = (Path(a).resolve() for a in sys.argv[1:])
work.mkdir(parents=True, exist_ok=True)
os.chdir(work)
cg("--version")
cg("new", "trial", "--from", "mtc")
for name in ("land_use.csv", "households.csv", "persons.csv", "skims.omx"):
    shutil.copy2(REPO / "tests/data/mtc" / name, work / "trial/inputs" / name)
cg("lint", "trial")
cg("graph", "trial", "-o", "g.html")
cg("graph", "trial")
cg("tables", "trial")
cg("config", "trial")
cg("run", "trial", show=12)
cg("run", "trial", "--workers", "2", "--name", "two", show=12)
cg("run", "trial", "--name", "two", "--workers", "2", "--checkpoint", "all", show=3, code=2)
cg("run", "trial", "--name", "part", "--until", "trip_mode_choice", show=4)
cg("run", "--from", "trial/runs/part", "--name", "rest", "--out", work / "trial/runs/rest", show=4)
(work / "trial/scenarios").mkdir(exist_ok=True)
(work / "trial/scenarios/dear.yaml").write_text("constants: {costPerMile: 40.0}\n")
cg("run", "trial", "--scenario", "dear", show=3)
cg("run", "trial", show=3)  # again: the first is set aside
cg("list", "trial", show=20)
cg("compare", "dear", "trial", show=12)
cg("status", "base", "trial")
cg("explain", "trial/runs/base", "auto_ownership", show=12)
cg("import", "activitysim", REPO / "tests/data/asim_configs/prototype_mtc", "made", show=12)
cg("lint", "made")
kept = work / "trial/runs"
print("one process and two blocks differ in:", differences(kept / "base/outputs", kept / "two/outputs"))
print("one process and a checkpoint and the rest differ in:", differences(kept / "base/outputs", kept / "rest/outputs"))
if told[1:]:
    print("this machine and Linux differ in:", *differences(kept / "base/outputs", told[1]), sep="\n    ")
print("steps", (work / "trial/runs/base/steps.csv").read_text(encoding="utf-8").splitlines()[-2:])
print("run.json", (work / "trial/runs/two/run.json").read_text(encoding="utf-8")[-60:])
shutil.copytree(work / "trial/runs/base/outputs", told[0], dirs_exist_ok=True)
sys.exit(f"failed: {failed}" if failed else 0)
