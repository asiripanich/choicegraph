"""Get one of ActivitySim's models from its source, as a choicegraph project that is ready to run.

    python examples/activitysim/build.py NAME WORK
    choicegraph run WORK/NAME --sample 2000
    python examples/activitysim/build.py NAME WORK --larger
    choicegraph run WORK/NAME-larger --sample 100000

NAME is mtc, mtc-extended, arc, mwcog, psrc, semcog or sandag. The model of each region and its data (a small part of the
region) come from ActivitySim's own files, downloaded once into WORK/cache: 55 MB for the first six together, 330 MB for
sandag. SANDAG's model ships with choicegraph as a starter, so only its data is downloaded; the others go through
`choicegraph import activitysim`. --larger takes the data of more of the region, from hundreds of thousands of households, which
ActivitySim keeps apart (larger.yaml says where); SANDAG's is too large to be here. A folder of this example named after the model, such as arc/, goes over the project: the
scenarios that the docs try. Its model/ is not copied: that is the model to read, which model_files.py writes from the same
import.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tarfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import zone_maps  # beside this file

from choicegraph.cli import main as choicegraph

HERE = Path(__file__).resolve().parent
BENCH = HERE.parents[1] / "benchmarks" / "aequilibrae"


@dataclass(frozen=True)
class Model:
    title: str
    place: str
    called: str  # ActivitySim's name for it
    configs: tuple[str, ...] = ()  # its configs folders in ActivitySim's examples, the first one first; none: a starter
    data: str = ""


MTC = "prototype_mtc/configs"
MODELS = {
    "mtc": Model("MTC", "San Francisco", "prototype_mtc", (MTC,), "prototype_mtc/data"),
    "mtc-extended": Model(
        "MTC extended",
        "San Francisco",
        "prototype_mtc_extended",
        ("prototype_mtc_extended/configs", MTC),
        "prototype_mtc/data",
    ),
    "arc": Model("ARC", "Atlanta", "prototype_arc", ("prototype_arc/configs",), "prototype_arc/data"),
    "mwcog": Model("MWCOG", "Washington, DC", "prototype_mwcog", ("prototype_mwcog/configs",), "prototype_mwcog/data"),
    "psrc": Model("PSRC", "Seattle", "placeholder_psrc", ("placeholder_psrc/configs",), "placeholder_psrc/data"),
    "semcog": Model(
        "SEMCOG", "Southeast Michigan", "production_semcog", ("production_semcog/configs",), "production_semcog/data"
    ),
    "sandag": Model("SANDAG", "San Diego", "sandag-abm3-example"),
}

SOURCE = "https://files.pythonhosted.org/packages/1f/fd/10fd984b47954174cd054376832108b27ccb74f1bbd3b0f78d4dd1fc7779"
ARCHIVE = "activitysim-1.6.0.tar.gz"
ARCHIVE_SHA256 = {ARCHIVE: "2603316524940e1ef32f6f9aec641b4a8df885ac070b263e2d242d4a846f782f"}
EXAMPLES = "activitysim-1.6.0/activitysim/examples"
LARGER = yaml.safe_load((HERE / "larger.yaml").read_text(encoding="utf-8"))
LARGER["mtc-extended"] = LARGER["mtc"]

SANDAG = "https://raw.githubusercontent.com/ActivitySim/sandag-abm3-example/68b23d4/data"
SANDAG_SHA256 = {
    "households.csv": "686caca44052447b878d3283239ea54684866a43fdc0a1079fe5e2b6bcc20382",
    "land_use.csv": "7a3064cbfec7858dc62460824d55d373cd1c6962ea77142965d77133136bad6e",
    "maz.csv": "9bfdf45bc0740ead70dc0c6ed826f50346babd60930026b175fcfc19db611826",
    "maz_maz_bike.csv": "28db44bcd98c5654f40b3053e5093381aea9c3d3c11da953b9903b10867b37bf",
    "maz_maz_walk.csv": "c7e7a1e945d6ba1979235bbd677d83c6a4aaa190c5571b63c8cb7622438e74bb",
    "persons.csv": "872850eb40f84eb6b6413db5554c40beb6901a84a5205f2299a254b301d34771",
    "taz.csv": "513ea81a5b7092e87d8db9a3152e4a84d953d74eb3696ecd37f55644ec61b8af",
    "traffic_skims_AM.omx": "705de02b3b4ebb638875f58c72a81672d2f7ce0a23cc6d52dd1ea512ec641ed9",
    "traffic_skims_EA.omx": "18b0db026026b4b41c5fa33b42168912ea22209e5453fa2801eeaa54732de33c",
    "traffic_skims_EV.omx": "9c135060bd62d444be38d385dbb5d8586ea5ccb30f659be98d4eb5b62a1f3186",
    "traffic_skims_MD.omx": "56632ee4222dbf1d74448c2e4d3d4a5aaf19f67c707750a66c1d67a985aec82d",
    "traffic_skims_PM.omx": "c46489fca6b031db9685ae2a49a0ba492a9aec6305d31e35ca5198c1eee267c9",
    "transit_skims_AM.omx": "1f9943ad37b225cfc9614bd42cf959e2d35ca4d1665c973245bea8c99773f8ae",
    "transit_skims_EA.omx": "b9aec0434a4c46246aed6f77d69c34a464fb24710d6a3dd93bde60bfc37448df",
    "transit_skims_EV.omx": "5f450486812a7082f42f9834741388405704ed7994c6deb8f02a6c4d6cd76ea3",
    "transit_skims_MD.omx": "cc296b00d7e4834cccd1698b3b86e7c4d1a5d5aeabbe08514d21688661553b48",
    "transit_skims_PM.omx": "18964dce895d9c2153dc493efc416c3c459177b85f4ba0113f3fa1f4ae3633fe",
}


def make_project(name: str, project: Path, examples: Path, larger: dict[str, Path] | None = None) -> None:
    """The project of model `name`: a copy of the starter, or the import of its folder in ActivitySim's `examples`, with its data,
    or with the files of `larger` in its place."""
    model = MODELS[name]
    if project.exists():
        raise SystemExit(f"{project} is there already: delete it, or name another WORK")
    if not model.configs:
        argv = ["new", str(project), "--from", name]
    else:
        first, *more = (str(examples / folder) for folder in model.configs)
        argv = ["import", "activitysim", first, str(project), "--name", name]
        argv += [a for folder in more for a in ("--configs-dir", folder)]
    if choicegraph(argv):
        raise SystemExit(f"choicegraph {argv[0]} stopped")
    if larger is not None:
        _use_larger(project, LARGER[name], larger)
    elif model.configs:
        shutil.copytree(
            examples / model.data, project / "inputs", dirs_exist_ok=True, ignore=shutil.ignore_patterns(".*")
        )
    if (HERE / name).is_dir():
        shutil.copytree(HERE / name, project, dirs_exist_ok=True, ignore=_model_folder)


def _model_folder(folder: str, names: list[str]) -> list[str]:
    """What copytree leaves out of a model's folder here: its model/, to read."""
    return ["model"] if Path(folder).parent == HERE else []


def activitysim_examples(cache: Path, to: Path, names: Iterable[str]) -> Path:
    """The examples folder of ActivitySim's source package, downloaded into `cache`, with what the models `names` need of it
    unpacked into `to`."""
    sys.path.insert(0, str(BENCH))
    from network import fetch

    archive = fetch(cache, SOURCE, ARCHIVE_SHA256)[ARCHIVE]
    wanted = tuple(f"{EXAMPLES}/{f}/" for name in names for f in (*MODELS[name].configs, MODELS[name].data))
    with tarfile.open(archive) as tar:
        tar.extractall(to, [m for m in tar if m.name.startswith(wanted)], filter="data")
    return to / EXAMPLES


def _use_larger(project: Path, wants: dict[str, Any], files: dict[str, Path]) -> None:
    """`files` as the project's inputs, and in project.yaml the edits that larger.yaml lists for them."""
    (project / "inputs").mkdir(exist_ok=True)
    for name, file in files.items():
        _link(file, project / "inputs" / name)
    settings = project / "project.yaml"
    said = settings.read_text(encoding="utf-8")
    for old, new in wants.get("edits", {}).items():
        if said.count(old) != 1:
            raise SystemExit(f"{settings} should have {old.strip()!r} once: larger.yaml is out of date with the import")
        said = said.replace(old, new)
    settings.write_text(said, encoding="utf-8")


def _link(file: Path, to: Path) -> None:
    """The same file under a second name, since these take gigabytes; a copy where the disk can't do that."""
    try:
        os.link(file, to)
    except OSError:
        shutil.copyfile(file, to)


def _mwcog_skims(cache: Path, files: dict[str, Path]) -> Path:
    """One skims.omx for the seven files of MWCOG's larger data, which it links to. Each file but the first repeats a matrix of the
    one before it, and choicegraph refuses files that hold the same matrix."""
    import h5py

    out = cache / "skims.omx"
    with h5py.File(out, "w") as one:
        for name in (name for name in files if name.endswith(".omx")):
            with h5py.File(files[name]) as part:
                for matrix in part["data"]:
                    if f"data/{matrix}" not in one:
                        one[f"data/{matrix}"] = h5py.ExternalLink(name, f"/data/{matrix}")
    return out


def _semcog_skims(cache: Path, files: dict[str, Path]) -> Path:
    """The two matrices that SEMCOG's model reads and its larger data lacks. COUNTY is the county of the destination, as in the
    small data. DIST, a distance of its own there, is taken from the distance by car at night, which is close to it."""
    import h5py
    import numpy as np
    import polars as pl

    out = cache / "skims_added.omx"
    with h5py.File(files["skims_offpeak.omx"]) as skims:
        distance = skims["data/SOV_DIST__EA"][:]
    zones = pl.read_csv(files["land_use.csv"], columns=["TAZ", "COUNTY"]).unique("TAZ")
    county = np.zeros(len(distance), distance.dtype)
    county[zones["TAZ"].to_numpy() - 1] = zones["COUNTY"].to_numpy()
    with h5py.File(out, "w") as added:
        added.attrs["OMX_VERSION"], added.attrs["SHAPE"] = np.bytes_(b"0.2"), np.array(distance.shape, "int32")
        for name, matrix in {"DIST": distance, "COUNTY": np.broadcast_to(county, distance.shape)}.items():
            added.create_dataset(f"data/{name}", data=matrix, compression="gzip", compression_opts=1)
    return out


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("name", choices=MODELS, help="which model")
    cli.add_argument("work", type=Path, help="the folder to build in: the project goes to WORK/NAME")
    cli.add_argument("--cache", type=Path, help="where the downloads go and stay (default WORK/cache)")
    cli.add_argument(
        "--larger",
        action="store_true",
        help="with the data of more of the region: the project goes to WORK/NAME-larger",
    )
    args = cli.parse_args()
    if args.larger and args.name not in LARGER:
        cli.error(f"--larger is not for {args.name}")
    work = args.work.resolve()
    cache = (args.cache or work / "cache").resolve()
    model, project = MODELS[args.name], work / (f"{args.name}-larger" if args.larger else args.name)
    sys.path.insert(0, str(BENCH))
    from network import fetch

    if model.configs:
        examples = activitysim_examples(cache, cache, [args.name])
        larger = None
        if args.larger:
            wants = LARGER[args.name]
            larger = fetch(cache / wants["called"], wants["source"], wants["sha256"])
            if args.name == "mwcog":
                larger["skims.omx"] = _mwcog_skims(cache / wants["called"], larger)
            if args.name == "semcog":
                larger["skims_added.omx"] = _semcog_skims(cache / wants["called"], larger)
        make_project(args.name, project, examples, larger)
        zone_maps.add(args.name, project, cache, larger=args.larger)
    else:
        files = fetch(cache / args.name, SANDAG, SANDAG_SHA256)
        make_project(args.name, project, cache)
        for name, file in files.items():
            shutil.copyfile(file, project / "inputs" / name)
    print(f"run it:  choicegraph run {project} --sample {100_000 if args.larger else 2000}")


if __name__ == "__main__":
    main()
