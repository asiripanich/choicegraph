"""ActivitySim's own examples as projects of the page in a tab: what examples/activitysim/build.py makes of each, cut to a size for a tab.

    data      a part of the homes, always the same ones, and only the files that the model reads
    skims     the store alone, which a run would make first, as it is smaller than the files it is made from
    map       San Francisco has the shapes of the Bay Area example, and Washington a point for each zone, from its own table. The data
              of the others don't say where their zones are

SANDAG's is not here, since its skims alone would be a download of 180 MB, nor plain MTC, which myregion is.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import sys
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType

import numpy as np
import polars as pl
import yaml

from choicegraph.core.settings.zone_files import System, to_degrees
from choicegraph.omx import convert_omx
from choicegraph.twozone import write_two_zone_store

SOURCE = Path(__file__).resolve().parents[2] / "examples" / "activitysim"
GROUP = "ActivitySim's examples"
HOMES = {
    "mtc-extended": 5000,
    "arc": 2000,
    "mwcog": 2000,
    "psrc": 2000,
    "semcog": 2000,
}  # some 20 to 80 s for a run in a tab
PLACES = {  # the name in the list, and what the bar calls it
    "mtc-extended": ("San Francisco, with vehicles", "the middle of San Francisco"),
    "arc": ("Atlanta", "Atlanta"),
    "mwcog": ("Washington, DC", "Washington"),
    "psrc": ("Seattle", "the Seattle region"),
    "semcog": ("Southeast Michigan", "Southeast Michigan"),
}
EXAMPLES = {
    name: (listed, f"A small part of {place}, with {HOMES[name]:,} homes: the results say nothing about the region.")
    for name, (listed, place) in PLACES.items()
}
MARYLAND = System(metres=1200 / 3937, said="EPSG:2248")  # the flat map of MWCOG's TAZXCRD and TAZYCRD, in feet
SMALL_ZONES = re.compile(r"^    python: adapters\.py:write_skims\n    args:\n(?:      .*\n)+", re.MULTILINE)
README = """# {title}, from ActivitySim's {called}

The model of [ActivitySim](https://github.com/ActivitySim/activitysim) 1.6.0's example, as `choicegraph import activitysim` converts it
(`import_report.md` says what became of each part), and its data, a small part of the region with {homes:,} of its homes. **The results
say nothing about the region.** The model and the data are under ActivitySim's licence, in `LICENSE-ActivitySim.txt`.

The whole example: https://cg.amarin.dev/dev/activitysim-models/{name}.html
"""


def _builder() -> ModuleType:
    """examples/activitysim/build.py, which has the name of the script beside this one."""
    name = "activitysim_example_build"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, SOURCE / "build.py")
        assert spec is not None and spec.loader is not None
        sys.modules[name] = module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return sys.modules[name]


def source(cache: Path, to: Path) -> Path:
    """ActivitySim's examples, unpacked into `to`. Its source package, 55 MB, is fetched into `cache` when it is not there."""
    return _builder().activitysim_examples(cache, to, HOMES)


def make(name: str, folder: Path, examples: Path, shapes: Iterable[Path] = ()) -> None:
    """The project of a model from ActivitySim's `examples`, ready to run. shapes: the files of the Bay Area's zones."""
    builder = _builder()
    builder.make_project(name, folder, examples)
    settings, inputs = folder / "project.yaml", folder / "inputs"
    text = settings.read_text(encoding="utf-8").replace(f"{examples}/", "")
    text = _once(
        text,
        "method: monte_carlo\n",
        "method: eet  # keeps the draw of each option: what would have changed a choice\n",
    )
    tables = yaml.safe_load(text)["inputs"]
    _cut(inputs, tables, HOMES[name])
    omx = sorted(inputs.glob("skims*.omx"))
    if "adapters.py" in text:
        _two_zone_store(inputs, tables["zones"], omx)
        text, times = SMALL_ZONES.subn("", text)
        if times != 1:
            raise SystemExit(f"{settings} has no lines for write_skims as this script knows them: change SMALL_ZONES")
        (folder / "adapters.py").unlink()
    else:
        convert_omx(omx, inputs / "skims")
    if name == "mtc-extended":
        shapes = list(shapes)
        for file in shapes:
            shutil.copy(file, inputs)
        (shp,) = (file.name for file in shapes if file.suffix == ".shp")
        text += (
            f'\nmap:\n  zones: inputs/{shp}\n  id: TAZ1454\n  credit: "Zones: Metropolitan Transportation Commission"\n'
        )
    if name == "mwcog":
        # its models can leave the sixth person of a home nothing to choose, and ActivitySim passes over such a home too
        text += "\nskip_failed_households: 1%\n"
        _on_the_earth(inputs / f"{tables['zones']['file']}.csv")
    settings.write_text(text, encoding="utf-8")
    kept = {f"{table['file']}.csv" for table in tables.values()} | {Path(file).name for file in shapes}
    for file in inputs.iterdir():
        if file.is_file() and file.name not in kept:
            file.unlink()
    shutil.copy(SOURCE / "LICENSE-ActivitySim.txt", folder)
    model = builder.MODELS[name]
    said = README.format(title=model.title, called=model.called, homes=HOMES[name], name=name)
    (folder / "README.md").write_text(said, encoding="utf-8")


def _once(text: str, was: str, now: str) -> str:
    if text.count(was) != 1:
        raise SystemExit(f"project.yaml should have {was.strip()!r} once: the import writes something else now")
    return text.replace(was, now)


def _cut(inputs: Path, tables: dict[str, dict], many: int) -> None:
    """Keep `many` homes that have people, the same ones each time, and their people. Columns that pandas numbered go."""
    files = [inputs / f"{tables[name]['file']}.csv" for name in ("households", "persons")]
    homes, people = (pl.read_csv(file, infer_schema_length=None) for file in files)
    named = [next((was for was, now in tables[t].get("rename", {}).items() if now == "household_id"), "household_id") for t in ("households", "persons")]  # fmt: skip
    ids = homes.join(people, left_on=named[0], right_on=named[1], how="semi")[named[0]].to_numpy()
    kept = np.random.default_rng(0).choice(ids, min(many, len(ids)), replace=False)
    for file, table, key in zip(files, (homes, people), named, strict=True):
        table = table.filter(np.isin(table[key].to_numpy(), kept))
        table.select(column for column in table.columns if not column.startswith("Unnamed")).write_csv(file)


def _two_zone_store(inputs: Path, zones: dict, omx: list[Path]) -> None:
    """What the project's adapters.py makes at its first run."""
    wants = zones["args"]
    key = next((was for was, now in zones.get("rename", {}).items() if now == "zone_id"), "zone_id")
    table = pl.read_csv(inputs / f"{zones['file']}.csv", columns=[key, "TAZ"])
    pairs = {inputs / file: names for file, names in wants["pair_skims"].items()}
    small, large = table[key].to_numpy(), table["TAZ"].to_numpy()
    write_two_zone_store(inputs / "skims", small, large, omx, pairs, ignore=wants["ignore_skims"])


def _on_the_earth(zones: Path) -> None:
    """Add the lon and lat of each zone to MWCOG's table, for the maps. Without pyproj there are none."""
    table = pl.read_csv(zones, infer_schema_length=None)
    found = to_degrees(MARYLAND, table["TAZXCRD"].to_numpy(), table["TAZYCRD"].to_numpy())
    if isinstance(found, str):
        print(f"Washington gets no map: {found}", file=sys.stderr)
        return
    table.with_columns(lon=found[0].round(6), lat=found[1].round(6)).write_csv(zones)
