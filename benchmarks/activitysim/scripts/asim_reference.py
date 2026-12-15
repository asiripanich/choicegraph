"""ActivitySim reference runs for parity checks: the example's own models, up to one.

    python benchmarks/activitysim/scripts/asim_reference.py EXAMPLE OUT --upto cdap_simulate \
        --seeds 1 2 [--configs configs_extended/configs configs] [--tables households persons tours] \
        [--python /home/user/asimenv/bin/python] [--jobs 2] [--skip MODEL ...] [--eet]

Each seed k runs in OUT/runK with rng_base_seed k * 390451572 (spread apart, since
neighbouring seeds give correlated runs), taken modulo 2**32 - 1 because ActivitySim
refuses larger seeds (from seed 12 on), and every household, keeping the example's
models list up to and including --upto, then write_tables. A run that already has
its final_ tables is skipped, so the runs are made once and kept. ActivitySim 1.6.0's
school escorting uses numpy's removed np.NaN, so each run sets it back before starting.

--eet sets use_explicit_error_terms: True, ActivitySim's explicit error terms (1.6.0 on):
the reference for choicegraph's method: eet. Give such runs an OUT of their own.
"""

from __future__ import annotations

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml


# ActivitySim's own entry point, with numpy's np.NaN (gone in numpy 2) put back
_START = (
    "import sys, numpy; numpy.NaN = numpy.nan; "
    "from activitysim.cli.main import main; sys.argv[0] = 'activitysim'; sys.exit(main())"
)


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("example", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--upto", required=True)
    a.add_argument("--seeds", type=int, nargs="+", required=True)
    a.add_argument("--configs", nargs="+", default=["configs"])
    a.add_argument("--tables", nargs="+", default=["households", "persons"])
    a.add_argument("--python", default="/home/user/asimenv/bin/python", help="the python ActivitySim is installed in")
    a.add_argument("--jobs", type=int, default=2)
    a.add_argument("--skip", nargs="*", default=[], help="models to leave out")
    a.add_argument("--eet", action="store_true", help="run with explicit error terms")
    o = a.parse_args(argv)
    ex = o.example.resolve()
    models = None
    for c in o.configs:  # the first settings.yaml with a models list wins
        s = yaml.safe_load((ex / c / "settings.yaml").read_text()) or {}
        if "models" in s:
            models = s["models"]
            break
    if not models or o.upto not in models:
        raise SystemExit(f"{o.upto} is not in the example's models list")
    keep = [
        m
        for m in models[: models.index(o.upto) + 1]
        if m not in ("input_checker", "initialize_proto_population", "compute_disaggregate_accessibility", *o.skip)
    ]

    def run(k: int) -> str:
        d = o.out.resolve() / f"run{k}"
        if all((d / f"final_{t}.csv").exists() for t in o.tables):
            return f"run{k}: kept"
        (d / "cfg").mkdir(parents=True, exist_ok=True)
        (d / "cfg" / "settings.yaml").write_text(
            yaml.safe_dump(
                {
                    "inherit_settings": True,
                    "rng_base_seed": (k * 390451572) % (2**32 - 1),
                    "households_sample_size": 0,
                    "models": keep + ["write_tables"],
                    **({"use_explicit_error_terms": True} if o.eet else {}),
                    "output_tables": {"h5_store": False, "action": "include", "prefix": "final_", "tables": o.tables},
                }
            )
        )
        cmd = [o.python, "-c", _START, "run", "-c", str(d / "cfg")]
        for c in o.configs:
            cmd += ["-c", c]
        cmd += ["-o", str(d), "-d", "data"]
        r = subprocess.run(cmd, cwd=ex, capture_output=True, text=True)
        (d / "run.log").write_text(r.stdout + r.stderr)
        return f"run{k}: {'ok' if r.returncode == 0 else f'FAILED, see {d}/run.log'}"

    with ThreadPoolExecutor(o.jobs) as pool:
        for line in pool.map(run, o.seeds):
            print(line)


if __name__ == "__main__":
    main()
