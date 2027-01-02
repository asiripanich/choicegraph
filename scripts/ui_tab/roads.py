"""The example with road traffic: examples/mtc/loop without its transit lines, which need more memory than a tab has, and with its tables
as CSV, which an installed choicegraph reads too when somebody takes the project home. aequilibrae_wasm/ compiles what assigns the cars."""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
from pathlib import Path

import polars as pl

from choicegraph.core import new

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks" / "aequilibrae"))
import network

LOOP = Path(__file__).resolve().parents[2] / "examples" / "mtc" / "loop"

NAME = "bay-area-roads"
LISTED = ("San Francisco Bay Area, with road traffic", "The roads slow down as they fill. The traffic is made up.")


# ---------------------------------------------------------------------------- the project
README = """# The Bay Area, with road traffic

The MTC starter with ActivitySim's 25 zones of San Francisco and 5,000 homes, and AequilibraE, which puts the car trips on MTC's 2015
road network. The slower times go back to the models until the trips settle. **The traffic is made up**: the 5,000 homes would leave the
roads empty, so each car trip counts as 1,170 (`scale:` in `packages/aequilibrae/models/assign.yaml`). It says nothing about San Francisco.

It is the example https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop without its transit lines. To run it on a
computer: `pip install "choicegraph[aequilibrae]"`, then `choicegraph ui` in this folder.

The roads are those of the Metropolitan Transportation Commission (BayAreaMetro/TM1_2015_Base_Network), and the assignment is done by
AequilibraE (https://www.aequilibrae.com).
"""


def whole(start: Path, folder: Path) -> None:
    """The project `start` with every file of what it extends, as `choicegraph new --from` copies it: what a visitor downloads
    then has the whole model."""
    new.copy_whole(start, folder)
    settings = folder / "project.yaml"
    said = settings.read_text(encoding="utf-8")  # its first line speaks of the extends: that is gone
    settings.write_text(re.sub(r"\A# the project's project.yaml .*\n", "", said), encoding="utf-8")


def make(folder: Path, bay_area: Path, cache: Path) -> None:
    """The project, ready to run, with every file of the starter that the loop extends. bay_area: the first example, whose
    zones, homes, skims and shapes it has too."""
    with tempfile.TemporaryDirectory() as tmp:
        cut = Path(tmp) / NAME
        shutil.copytree(LOOP, cut, ignore=shutil.ignore_patterns("inputs", "runs", "studies", "transit_*.yaml", ".*"))
        _without_transit(cut)
        whole(cut, folder)
    (folder / "README.md").write_text(README, encoding="utf-8")
    shutil.copytree(bay_area / "inputs", folder / "inputs")
    network.write(network.fetch(cache, network.SOURCE, network.SHA256), folder / "inputs" / "network" / "links.parquet")
    for file in (folder / "inputs" / "network").glob("*.parquet"):
        table = pl.read_parquet(file)
        table.with_columns(pl.col(pl.Float64).round_sig_figs(8)).write_csv(file.with_suffix(".csv"))
        file.unlink()


def _without_transit(folder: Path) -> None:
    aequilibrae = folder / "packages" / "aequilibrae"
    cuts = {
        folder / "project.yaml": (
            (r"  - aequilibrae\.transit .*\n", ""),
            (r"  transit_segments: .*\n  walk_links: .*\n", ""),
            (r"^fetch:.*\n(?:  .*\n)+", ""),
            (r"nodes\.parquet", "nodes.csv"),
        ),
        aequilibrae / "package.yaml": (
            (r"  transit: \[.*\n", ""),
            (r", and riders to its transit lines", ""),
        ),
        aequilibrae / "entities.yaml": ((r"  transit_segments:\n(?:    .*\n)+", ""),),
        aequilibrae / "models" / "free_flow.yaml": ((r"  # and the walk to transit skims(?:.*\n)+", ""),),
        aequilibrae / "models" / "classes.yaml": ((r"\n# The walk to transit trips(?:.*\n)+", ""),),
    }
    for file, each in cuts.items():
        text = file.read_text(encoding="utf-8")
        for was, now in each:
            text, times = re.subn(was, now, text, flags=re.MULTILINE)
            if times != 1:
                raise SystemExit(f"{file.relative_to(folder)} of {LOOP} has {was!r} {times} times, not once")
        file.write_text(text, encoding="utf-8")
