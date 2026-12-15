"""Capture the output that docs/quickstart.md shows, from a real run of examples/mtc_loop.

    python docs/capture_mtc_loop.py MTC_DATA LINKS OUT_DIR

MTC_DATA is the data folder of `activitysim create -e prototype_mtc`, and LINKS the
road network made by benchmarks/aequilibrae/network.py. The docs build can't do this
itself, because it needs the data, the download and about two minutes, so the output is
kept in docs/mtc_loop_output/ and made again with this script when the example changes.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

HOUSEHOLD = 72220  # the one whose reasons project.yaml keeps
ROOT = Path(__file__).resolve().parents[1]
LOOPS = 'cg.load("runs/mtc_loop").log.loops.select("iteration", "demand_change", "trips", "skim_change", "gap", "converged")'


def main(data: Path, links: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:

        def shell(name: str, shown: str, argv: list[str]) -> str:
            done = subprocess.run(argv, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if done.returncode:
                raise RuntimeError(f"{shown} failed:\n{done.stdout}")
            text = "\n".join(
                line for line in done.stdout.splitlines() if "Warning" not in line and not line.startswith("  return ")
            )
            (out / f"{name}.txt").write_text(
                (shown + "\n" + text.replace(f"{ROOT}/", "").replace(f"{tmp}/", "")).rstrip() + "\n"
            )
            return done.stdout

        def command(name: str, *args: str, shown: str | None = None) -> None:
            real = [str(ROOT / a) if a.startswith("examples/") else a for a in args]
            shell(
                name,
                "$ choicegraph " + " ".join(shown.split() if shown else args),
                [sys.executable, "-m", "choicegraph", *real],
            )

        project = "examples/mtc_loop"
        command("lint", "lint", project)
        command(
            "run",
            "run", project, "--option", f"data_dir={data}", "--option", f"links={links}", "--out", "runs/mtc_loop",
            shown=f"run {project} --option data_dir=/tmp/asim/prototype_mtc/data --option links=network/links.parquet --out runs/mtc_loop",
        )  # fmt: skip
        lines = (out / "run.txt").read_text().splitlines()
        first = next(i for i, line in enumerate(lines) if line.startswith("  pass 1 done")) + 1
        last = max(i for i, line in enumerate(lines) if ", pass " in line)
        (out / "run-short.txt").write_text("\n".join([*lines[:first], "  ...", *lines[last:]]) + "\n")
        (out / "run.txt").unlink()
        shell("loops", f">>> import choicegraph as cg\n>>> {LOOPS}", [sys.executable, "-c", f"import choicegraph as cg; print({LOOPS})"])  # fmt: skip
        command("explain-shares", "explain", "runs/mtc_loop", "tour_mode_choice", "--shares")
        command("explain-household", "explain", "runs/mtc_loop", "tour_mode_choice", "--where", f"household={HOUSEHOLD}", "--top", "3")  # fmt: skip
        summary = (Path(tmp) / "runs" / "mtc_loop" / "summaries" / "trips_by_mode_count.csv").read_text()
        (out / "summary.txt").write_text("$ cat runs/mtc_loop/summaries/trips_by_mode_count.csv\n" + summary)


if __name__ == "__main__":
    main(*(Path(a).resolve() for a in sys.argv[1:4]))
