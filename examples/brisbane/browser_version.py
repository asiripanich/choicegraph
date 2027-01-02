"""Cut the whole Brisbane down to what a browser tab can take, with every zone (docs/in-your-browser.md).

    uv run --extra aequilibrae python examples/brisbane/browser_version.py OUT.tar.gz [--inputs FOLDER] [--survey FOLDER]

It needs what build.py made, or what the release of the data has: brisbane-run.tar.gz unpacked in --inputs, and the tables of
brisbane-survey.tar.gz in --survey. OUT has the files of a project, where the project has them, and README.md, which credits their sources:

    inputs/          the 2,121 zones, 20,000 of the 1.5 million homes of the region with their people, and the travel times to 0.1 of a minute
                     or kilometre: skims.packed, a tenth of the store of which skims/ has the rest (scripts/ui_tab/packed_skims.py)
    survey/inputs/   5,000 homes of the travel survey, with their people, tours and trips

There is no model in it: scripts/ui_tab/build.py puts these next to the models of calibrated/. small_brisbane.py makes the other one, of whole
suburbs. The same inputs give the same file, byte for byte.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import h5py
import numpy as np
import polars as pl
from small_brisbane import AS_THEY_ARE, HERE, of, pack, sample, survey_tables

from choicegraph.omx import convert_omx, write_omx

sys.path.insert(0, str(HERE.parents[1] / "scripts" / "ui_tab"))
import packed_skims  # found on the path set above

HOMES, ANSWERED = 20_000, 5_000
MADE = "2026-12-29T00:00:00+00:00"  # what the store says of itself, in place of the time at which this ran
ABOUT = """# Brisbane with all its zones, for a browser tab

The data of the Brisbane example of choicegraph (https://github.com/asiripanich/choicegraph) for its app in a browser tab: its 2,121 zones, and
20,000 of its 1.5 million homes. `examples/brisbane/browser_version.py` made it, so **everything here was changed** from what its publishers have. The homes of
`inputs/` are made up: homes of the survey, repeated until they add up to the census. Those of `survey/` answered the survey, and have no
address nearer than their zone. Do not use any of it for a forecast or a decision.

| Made from | Publisher | Licence |
| --- | --- | --- |
| South East Queensland Travel Survey, 2017 to 2026: `survey/`, `inputs/households.csv`, `persons.csv` and the four tables of shares | (c) State of Queensland (Department of Transport and Main Roads) | CC BY 4.0 |
| Census of 2021 and its areas, people in 2025: homes, `inputs/zones.csv`, `zones.geojson` | Australian Bureau of Statistics; Queensland Government Statistician's Office; areas from absmapsdata | CC BY 4.0 |
| Jobs by suburb: `inputs/zones.csv` | Brisbane City Council | CC BY 4.0 |
| Timetable: transit times in `inputs/skims.packed` | (c) State of Queensland (Department of Transport and Main Roads), Translink | CC BY 4.0 |
| Roads and paths: times by car, on foot and to a stop in `inputs/skims.packed` | (c) OpenStreetMap contributors, through the Overture Maps Foundation | ODbL 1.0 |
| Schools, shops and other places: counts in `inputs/zones.csv` | Overture Maps Foundation, overturemaps.org | CDLA Permissive 2.0 |

`inputs/skims.packed` is offered under the ODbL 1.0 too. The licences: https://creativecommons.org/licenses/by/4.0/,
https://opendatacommons.org/licenses/odbl/1-0/ and https://cdla.dev/permissive-2-0/
"""


def times(source: Path, out: Path) -> None:
    """The packed store of the travel times, rounded."""

    def rounded(f: h5py.File) -> Iterator[tuple[str, np.ndarray]]:
        for name in f["data"]:
            yield name, np.round(f["data"][name][()], 1).astype(np.float32)

    omx, store = out / "skims.omx", out / "skims"
    with h5py.File(source) as f:
        write_omx(omx, f["lookup/zone_id"][()], rounded(f), mapping="zone_id")
    convert_omx(omx, store)
    omx.unlink()
    packed_skims.pack(store, packed_skims.beside(store))
    said = store / "manifest.json"
    manifest = {
        **json.loads(said.read_text(encoding="utf-8")),
        "created": MADE,
        "source": {"omx": [], "mapping": "zone_id"},
    }
    said.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    for path in store.iterdir():
        if path.name not in ("manifest.json", "zones.npy"):
            path.unlink()


def run_inputs(source: Path, out: Path) -> None:
    pl.read_parquet(source / "zones.parquet").write_csv(out / "zones.csv")
    chosen = sample(pl.read_parquet(source / "households.parquet"), HOMES)
    chosen.write_csv(out / "households.csv")
    of(pl.read_parquet(source / "persons.parquet"), chosen, "household_id").write_csv(out / "persons.csv")
    for name in (*(f"{table}.csv" for table in (*AS_THEY_ARE, "school_times")), "zones.geojson"):
        shutil.copyfile(source / name, out / name)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument("out", type=Path, help="the file to write, such as brisbane-web.tar.gz")
    ap.add_argument("--inputs", type=Path, default=HERE / "project/inputs", help="the zones, homes and travel times")
    ap.add_argument("--survey", type=Path, default=HERE / "survey/inputs", help="the tables of the travel survey")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="web-brisbane-") as name:
        folder = Path(name)
        inputs, survey = folder / "inputs", folder / "survey" / "inputs"
        for part in (inputs, survey):
            part.mkdir(parents=True)
        (inputs / "README.md").write_text(ABOUT, encoding="utf-8")
        run_inputs(args.inputs, inputs)
        times(args.inputs / "skims.omx", inputs)
        survey_tables(args.survey, survey, None, ANSWERED)
        pack(folder, args.out)
    print(f"{args.out}: {args.out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
