"""Temporary: the README's example on all 5,000 households, here and as Linux chose."""

import os
import shutil
import subprocess
import sys
from pathlib import Path


def differences(a, b):
    import polars as pl

    out, files = [], sorted(a.rglob("final_*.parquet"))
    for f in files:
        x, y = (pl.read_parquet(root / f.relative_to(a)) for root in (a, b))
        x, y = x.sort(x.columns[0]), y.sort(y.columns[0])
        if x.columns != y.columns or x.height != y.height:
            out.append(f"{f.stem}: {x.height} rows and {y.height}")
            continue
        for c in x.columns:
            if not x[c].cast(pl.String).equals(y[c].cast(pl.String)):
                n = (x[c].cast(pl.String) != y[c].cast(pl.String)).sum()
                far = "" if not x[c].dtype.is_float() else f", at most {((x[c] - y[c]) / x[c]).abs().max():.2g} apart"
                out.append(f"{f.stem}.{c} ({x[c].dtype}): {n} of {x.height} rows{far}")
    return out or [f"none, in {len(files)} tables"]


project, out, *ref = (Path(a).resolve() for a in sys.argv[1:])
cg = [str(Path(sys.executable).with_name("choicegraph"))]
os.chdir(project)
for args in (
    ["run", ".", "--name", "one"],
    ["run", ".", "--name", "four", "--workers", "4"],
    ["run", ".", "--memory", "3", "--name", "three"],
):
    done = subprocess.run([*cg, *args], capture_output=True, encoding="utf-8")
    print("->", done.returncode, " ".join(args))
    said = (done.stdout + done.stderr).splitlines()
    print(
        "\n".join(
            "     | " + line
            for line in said
            if done.returncode or line[:4] in ("memo", "done", "peak", "bloc", "slow", "runn")
        )
    )
subprocess.run([*cg, "list", "."])
print("one process and 4 blocks differ in:", differences(project / "runs/one/outputs", project / "runs/four/outputs"))
print(
    "one process and --memory 3 differ in:", differences(project / "runs/one/outputs", project / "runs/three/outputs")
)
if ref:
    print("this machine and Linux differ in:", *differences(project / "runs/one/outputs", ref[0]), sep="\n    ")
shutil.copytree(project / "runs/one/outputs", out, dirs_exist_ok=True)
