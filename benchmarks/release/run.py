"""The release benchmark: the same runs, measured the same way, for every release. README: benchmarks/README.md.

    uv run python benchmarks/release/run.py v0.7.0                  # on the maintainer's Mac: the headline figures
    uv run python benchmarks/release/run.py v0.7.0 --four-cores     # on a 4-core Linux machine: the comparison on 4 cores
    uv run python benchmarks/release/run.py v0.7.0 --check          # is this the code that was measured?
    uv run python benchmarks/release/run.py COMMIT --unreleased     # of the next release, while it is in development

It times the whole Bay Area (MTC) and the whole of San Diego (SANDAG) with `choicegraph benchmark` from the release's own
code, with fixed settings, and writes one result file, docs/_benchmark.json, from which the pages and charts take their
numbers. A run that is done is kept: after a stop, the same command goes on.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RESULT = ROOT / "docs" / "_benchmark.json"
CODE = ["choicegraph", "pyproject.toml", "uv.lock"]  # what a run executes
REGIONS = {  # households: all of them, or the run is not the region's
    "bay_area": {"households": 2_875_192, "runs": 3},  # the middle one counts
    "san_diego": {"households": 1_276_883, "runs": 1},  # about two hours a run
}


@dataclass(frozen=True)
class Kind:
    """Changing a setting changes what the figures mean: the pages name them."""

    flags: tuple[str, ...]  # the same for both regions
    memory: dict[str, int]  # --memory, GB, by region
    platform: str


KINDS = {
    "laptop": Kind(("--cores", "8", "--workers", "8"), {"bay_area": 20, "san_diego": 32}, "darwin"),
    "four_cores": Kind(("--cores", "4"), {"bay_area": 14, "san_diego": 14}, "linux"),
}


def die(message: str) -> None:
    raise SystemExit(f"error: {message}")


def git(*args: str, check: bool = True) -> str:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, encoding="utf-8")
    if check and done.returncode:
        die(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip() if done.returncode == 0 else ""


def code_of(commit: str) -> str:
    """One hash of everything a run executes: two commits with the same one give the same figures."""
    return hashlib.sha256(git("ls-tree", commit, "--", *CODE).encode()).hexdigest()[:16]


def release_of(ref: str, trial: bool = False, unreleased: bool = False) -> tuple[str, str]:
    """(version, commit) of a ref that is a release, or is about to be one. With `unreleased`, of a commit on the way
    to the next release: its version is that release's with ".dev" after it, so that nothing takes it for a release's."""
    commit = git("rev-parse", "--verify", f"{ref}^{{commit}}")
    version = tomllib.loads(git("show", f"{commit}:pyproject.toml"))["project"]["version"]
    if trial:
        return version, commit
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        die(f"{ref} has version {version}, which is not a release")
    tag = git("rev-parse", "--verify", "--quiet", f"refs/tags/v{version}^{{commit}}", check=False)
    out_already = bool(tag) and code_of(tag) != code_of(commit)
    if unreleased:
        if not out_already:
            die(f"{ref} is {version} itself, not a version in development: leave out --unreleased")
        major, minor, _ = version.split(".")
        return f"{major}.{int(minor) + 1}.0.dev", commit
    if out_already:
        die(
            f"{version} is out and the code of {ref} differs from it: measure v{version}, or a ref with a new version, "
            f"or add --unreleased for figures of the next release in development"
        )
    return version, commit


def install(commit: str, work: Path) -> Path:
    """A checkout of the commit with its locked packages; returns it."""
    tree = work / "wt" / commit[:7]
    if not tree.is_dir():
        tree.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "--detach", str(tree), commit)
    if subprocess.run(["uv", "sync", "--frozen", "--no-dev", "-q"], cwd=tree).returncode:
        die("uv sync failed")
    return tree


def command(
    tree: Path, project: str, runs: int, flags: tuple[str, ...], inputs: Path, skims: Path, out: Path
) -> list[str]:
    python = tree / ".venv" / "bin" / "python"
    return [
        *(str(python), "-m", "choicegraph", "benchmark", project, "--runs", str(runs), *flags),
        *("--inputs-dir", str(inputs), "--skims-dir", str(skims), "--out", str(out)),
    ]


def merged(before: dict | None, version: str, commit: str, code: str, kind: str, found: dict) -> dict:
    """The result file with `kind` measured anew. What the file holds of other code goes: it is of another release."""
    same = before is not None and (before.get("version"), before.get("code")) == (version, code)
    kept = {name: before[name] for name in KINDS if same and name in before}
    return {"version": version, "commit": commit, "code": code, **kept, kind: found}


def measured(name: str, regions: dict[str, dict]) -> dict:
    """What `choicegraph benchmark` wrote for each region, as the result file holds it."""
    first = next(iter(regions.values()))
    return {
        "date": max(found["date"] for found in regions.values()),
        "machine": first["machine"],
        "python": first["python"],
        "flags": " ".join(KINDS[name].flags),
        "regions": {
            region: {
                "households": found["households"],
                "memory_limit_gb": KINDS[name].memory[region],
                **found["middle"],
                "runs": found["runs"],
            }
            for region, found in regions.items()
        },
    }


def check(ref: str) -> int:
    """Whether the code of `ref` is the code that docs/_benchmark.json was measured on."""
    found = json.loads(RESULT.read_text(encoding="utf-8"))
    version, commit = release_of(ref)
    if (version, code_of(commit)) == (found["version"], found["code"]):
        print(f"yes: {ref} is the code that was measured ({found['version']}, {found['commit'][:7]})")
        return 0
    print(f"no: {ref} is {version} with other code than the measured {found['version']}, {found['commit'][:7]}")
    return 1


def parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ref", help="the release: a tag like v0.7.0, or the commit that becomes it")
    ap.add_argument("--four-cores", action="store_true", help="the comparison on 4 cores, on a Linux machine")
    ap.add_argument("--check", action="store_true", help="only say whether this ref's code is what was measured")
    ap.add_argument(
        "--unreleased",
        action="store_true",
        help="a commit on the way to the next release: the pages call its figures that release's in development",
    )
    ap.add_argument("--work", default=os.environ.get("CHOICEGRAPH_BENCH_WORK", "~/choicegraph-bench"))
    ap.add_argument("--bay-area", help="the folder with region-full/ and skims/ (default: WORK/data)")
    ap.add_argument("--san-diego", help="the folder with fullin/ and skfull/ (default: WORK/sandag/work)")
    trial = ap.add_argument_group("trying the benchmark: the result stays in WORK and no page changes")
    trial.add_argument("--trial", action="store_true", help="any code, any machine, a sample of households")
    trial.add_argument("--regions", help="bay_area, san_diego or both with a comma")
    trial.add_argument("--bay-inputs", help="another folder of tables for the Bay Area, such as a sample")
    trial.add_argument("--sample", help="run only these households, as choicegraph run --sample")
    args = ap.parse_args(argv)
    if not args.trial and (args.regions or args.bay_inputs or args.sample):
        ap.error(
            "a release is measured whole and with fixed settings; --regions, --bay-inputs and --sample need --trial"
        )
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    git("fetch", "--quiet", "--tags", "origin", check=False)
    if args.check:
        return check(args.ref)
    name = "four_cores" if args.four_cores else "laptop"
    kind = KINDS[name]
    if not args.trial and sys.platform != kind.platform:
        die(f"the {name} figures are measured on {'macOS' if kind.platform == 'darwin' else 'Linux'}; or add --trial")
    version, commit = release_of(args.ref, args.trial, args.unreleased)
    work = Path(args.work).expanduser().resolve()
    bay = Path(args.bay_area or work / "data").expanduser().resolve()
    sandiego = Path(args.san_diego or work / "sandag" / "work").expanduser().resolve()
    data = {  # (tables, the folder that holds skims/)
        "bay_area": (Path(args.bay_inputs).expanduser().resolve() if args.bay_inputs else bay / "region-full", bay),
        "san_diego": (sandiego / "fullin", sandiego / "skfull"),
    }
    regions = args.regions.split(",") if args.regions else list(REGIONS)
    for region in regions:
        inputs, skims = data[region]
        if not (inputs.is_dir() and (skims / "skims").is_dir()):
            die(f"{region}: no {inputs} and {skims / 'skims'}; benchmarks/README.md says how to make them")
    tree = install(commit, work)
    out = work / "results" / f"release-{version}-{commit[:7]}-{name}{'-trial' if args.trial else ''}"
    out.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":  # the machine stays awake for as long as this process lives
        subprocess.Popen(["caffeinate", "-is", "-w", str(os.getpid())])
    env = {**os.environ, "CHOICEGRAPH_CACHE": str(work / "cache-release" / commit[:7])}
    found = {}
    for region in regions:
        if region == "bay_area":
            project = "choicegraph/extensions/activitysim/projects/mtc"
        else:  # a copy: the project of this script's checkout, on the extension of the release
            project = str(out / "sandag-project")
            shutil.copytree(HERE / "sandag", project, dirs_exist_ok=True)
        inputs, skims = data[region]
        flags = (*kind.flags, "--memory", str(kind.memory[region]))
        flags += ("--sample", args.sample) if args.sample else ()
        run = command(tree, project, REGIONS[region]["runs"], flags, inputs, skims, out / region)
        print(f"== {region}", flush=True)
        if subprocess.run(run, cwd=tree, env=env).returncode:
            die(f"{region} was not measured (see above). The same command goes on from the runs that are done")
        found[region] = json.loads((out / region / "benchmark.json").read_text(encoding="utf-8"))
        households = found[region]["households"]
        if not args.trial and households != REGIONS[region]["households"]:
            die(f"{region}: the runs had {households:,} households, not the region's {REGIONS[region]['households']:,}")

    before = json.loads(RESULT.read_text(encoding="utf-8")) if RESULT.exists() else None
    result = merged(None if args.trial else before, version, commit, code_of(commit), name, measured(name, found))
    text = json.dumps(result, indent=1) + "\n"
    (out / "release.json").write_text(text, encoding="utf-8")
    if args.trial:
        print(text)
        return 0
    RESULT.write_text(text, encoding="utf-8")
    return subprocess.run([sys.executable, str(HERE / "figures.py")], cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main())
