"""A random sample of households from ActivitySim's full MTC example, as a project's data folder (Parquet files:
households, persons and land_use). examples/mtc/loop-region, benchmarks/kernels and scripts/data_pack.sh use it.

    python benchmarks/aequilibrae/region.py CACHE_DIR OUT --households 30000   # or `all` for every household

Downloads the files of ActivitySim's prototype_mtc_full example (all 1,454 zones, 2.8
million households, 1.0 GB) into CACHE_DIR unless they are there, and checks them against
the fingerprints in ActivitySim's own example_manifest.yaml. The sample is drawn with a
fixed seed, every household with the same chance, and renamed to the column names of the
25-zone example, which the starter project reads.
"""

import argparse
import os
import shutil
from pathlib import Path

import polars as pl
from network import fetch

SOURCE = "https://media.githubusercontent.com/media/activitysim/activitysim_resources/master/mtc_data_full"
SHA256 = {
    "skims.omx": "04bddb2dd6b829a2ce25a27369d3276143fa9a354989ebd30ed9bba92f8e9bfb",
    "households.csv": "77bb2870677ebb430f3d7a813528445b1aea6d66096b9c03ace7201b901a527c",
    "persons.csv": "9b7e1c9972d5f16e06cf5baf8d552935cb4c9745c4da1d5743f8a76a8f5f5655",
    "land_use.csv": "fac71207925a34c32b956632fe375814e42860624a99f88401c42317af0fc203",
}
HOUSEHOLDS = {"household_id": "HHID", "hhsize": "PERSONS", "num_workers": "workers", "auto_ownership": "VEHICL"}


def count_households(files: dict[str, Path]) -> int:
    return pl.read_csv(files["households.csv"], columns=["household_id"]).height


def sample(files: dict[str, Path], out: Path, households: int | None, seed: int = 0) -> tuple[int, int]:
    """Write the sample's data folder to `out`; return its households and people.

    `households` None keeps every household."""
    out.mkdir(parents=True, exist_ok=True)
    hh = pl.read_csv(files["households.csv"])
    if households is not None and households < hh.height:
        hh = hh.sample(households, seed=seed)
    hh = hh.sort("household_id")
    persons = pl.read_csv(files["persons.csv"]).filter(pl.col("household_id").is_in(hh["household_id"].implode()))
    hh.rename(HOUSEHOLDS).write_parquet(out / "households.parquet")
    persons.rename({"person_id": "PERID"}).write_parquet(out / "persons.parquet")
    pl.read_csv(files["land_use.csv"]).write_parquet(out / "land_use.parquet")
    skims = out / "skims.omx"
    skims.unlink(missing_ok=True)
    _same_file(files["skims.omx"].resolve(), skims)
    return hh.height, persons.height


def _same_file(there: Path, here: Path) -> None:
    """`here` as another name of the file `there`. Windows lets only an administrator, or a user in developer mode, make a
    symbolic link: then it is a hard link, or a copy when the two are on different drives."""
    for link in (os.symlink, os.link, shutil.copy2):
        try:
            link(there, here)
            return
        except OSError:
            if link is shutil.copy2:
                raise


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("cache", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--households", default="30000", help="a number, or `all` for every household")
    cli.add_argument("--seed", type=int, default=0)
    args = cli.parse_args()
    households = None if args.households == "all" else int(args.households)
    n_households, n_persons = sample(fetch(args.cache, SOURCE, SHA256), args.out, households, args.seed)
    print(f"{n_households:,} households with {n_persons:,} people")
