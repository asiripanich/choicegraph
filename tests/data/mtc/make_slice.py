"""Cut the MTC test slice from ActivitySim's prototype_mtc data.

    python tests/data/mtc/make_slice.py DATA_DIR [HOUSEHOLDS]

DATA_DIR holds land_use.csv, households.csv, persons.csv and skims.omx (ActivitySim's
prototype_mtc/data folder). The slice keeps all 25 zones, a seeded random sample of households
(200 by default) with their persons, and the skims as float32 (the skim store converts to float32
anyway). Writes beside this script. See README.md.
"""

import sys
from pathlib import Path

import h5py
import polars as pl

OUT = Path(__file__).parent


def main(data: Path, n: int = 200) -> None:
    pl.read_csv(data / "land_use.csv").write_csv(OUT / "land_use.csv")
    hh = pl.read_csv(data / "households.csv").sample(n, seed=0).sort("HHID")
    hh.write_csv(OUT / "households.csv")
    persons = pl.read_csv(data / "persons.csv").filter(pl.col("household_id").is_in(hh["HHID"].implode()))
    persons.write_csv(OUT / "persons.csv")
    with h5py.File(data / "skims.omx") as src, h5py.File(OUT / "skims.omx", "w") as dst:
        dst.attrs.update(src.attrs)
        for group in src:
            g = dst.create_group(group)
            g.attrs.update(src[group].attrs)
            for name, ds in src[group].items():
                values = ds[()]
                if values.dtype == "float64":
                    values = values.astype("float32")
                new = g.create_dataset(name, data=values, compression="gzip", compression_opts=9, shuffle=True)
                new.attrs.update(ds.attrs)
    print(f"{len(hh)} households, {len(persons)} persons, {(OUT / 'skims.omx').stat().st_size / 1e6:.2f} MB of skims")


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 200)
