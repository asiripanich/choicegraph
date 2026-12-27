"""map: of project.yaml: the file with the shape of each zone, for the maps of `choicegraph ui`. Nothing else reads it: no run
needs the file, and the block changes no result, so it makes no saved run stale.

    map:
      zones: inputs/zones.geojson     # a GeoJSON file: one shape for each zone
      id: zone_id                     # the property that holds the zone's number
      credit: "Zones: the Bureau"     # whose shapes they are, shown in the corner of the map

The path starts from the project folder, and a file of `inputs/` may also be in the folder that local.yaml calls inputs_dir.
A project that extends another writes only the keys that change, and shows the other's shapes while it has no file of its own at
that path. `id:` may be left out where the property has the name of the zones table's key, or the number is the feature's own
`id` (core.diary.shapes reads the file).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..._near import near
from ...errors import SpecError
from ..world.catalog import inputs_folder

KEY = "map"
_LOOK = 1_000_000  # characters of a file that lint looks at


@dataclass(frozen=True)
class ZoneMap:
    """The block, read."""

    places: tuple[Path, ...]  # where the file may be, the first choice first
    id: str | None = None  # the property that holds the zone's number
    credit: str = ""

    @property
    def file(self) -> Path:
        """Looked for each time, as the file may come while the app is open."""
        return next((path for path in self.places if path.is_file()), self.places[0])


def nearest(block: dict, folders: Sequence[Path]) -> dict:
    """The merged block with the path of the file of the first project that has it. folders: the project's own, then those of
    the projects that it extends."""
    zones = block.get("zones")
    if not isinstance(zones, str):
        return block
    path = Path(os.path.expanduser(zones))
    at = next((folder for folder in folders if (folder / path).is_file()), folders[0])
    if at == folders[0] or path.is_absolute():
        return block
    try:
        there = os.path.relpath(at / path, folders[0])
    except ValueError:  # another drive on Windows
        there = os.path.abspath(at / path)
    return {**block, "zones": Path(there).as_posix()}


def parse(raw: Mapping[str, str | None] | None, folders: Sequence[Path], options: dict) -> ZoneMap | None:
    """The block of the merged project.yaml, whose shape its schema checked. None: the project has none. folders: where its
    path may start, the project's own first."""
    given = {key: value for key, value in (raw or {}).items() if value is not None}
    if not given:
        return None
    if "zones" not in given:
        raise SpecError(f"{KEY}: needs zones:, the GeoJSON file with the shapes of the zones")
    path = Path(os.path.expanduser(given["zones"]))
    own, *others = (Path(folder) / path for folder in folders)
    moved = [inputs_folder(folders[0], options).joinpath(*path.parts[1:])] if path.parts[:1] == ("inputs",) else []
    return ZoneMap(tuple(dict.fromkeys([own, *moved, *others])), given.get("id"), given.get("credit", ""))


def lacks(file: str, name: str, has: Iterable[str]) -> str:
    """What to say of a file whose shapes have no property of this name, but these."""
    names = list(has)
    return f"{file} has no property {name!r}" + near(name, names, f"; its shapes have {_some(names)}" if names else "")


def unnamed(file: str, key: str, has: Iterable[str], holds: str | None = None) -> str:
    """The same where `id:` names none, and none is called as the key of the zones table. holds: the one that has the zones'
    numbers, where that is known."""
    names = list(has)
    said = f"{file} has no property {key!r}; its shapes have {_some(names) or 'none'}"
    return f"{said}. Say under {KEY}: which one holds the zone's number, {f'as id: {holds}' if holds else 'with id:'}"


def _some(names: Sequence[str]) -> str:
    return ", ".join(names[:12]) + (", ..." if len(names) > 12 else "")


def properties(file: Path) -> list[str] | None:
    """The names of the properties of the first shape, read from the start of the file. None: they are not seen there."""
    text = _start(file)
    first = re.compile(r'"properties"\s*:\s*(?=\{)').search(text, max(text.find('"features"'), 0))
    if first is None:
        return None
    try:
        return list(json.JSONDecoder().raw_decode(text, first.end())[0])
    except ValueError:  # it goes on after what was read
        return None


def numbered(file: Path) -> bool | None:
    """Whether the first shape has an `id` of its own, beside its properties. None: it is longer than what is read."""
    text = _start(file)
    first = re.compile(r'"features"\s*:\s*\[\s*(?=\{)').search(text)
    try:
        return None if first is None else json.JSONDecoder().raw_decode(text, first.end())[0].get("id") is not None
    except ValueError:
        return None


def _start(file: Path) -> str:
    with file.open(encoding="utf-8", errors="replace") as f:
        return f.read(_LOOK)
