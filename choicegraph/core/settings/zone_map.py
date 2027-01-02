"""map: of project.yaml: the file with the shape of each zone and the one with the points of the road and transit network, for
the maps of `choicegraph ui`. Nothing else reads them: no run needs the files, and the block changes no result, so it makes no
saved run stale.

    map:
      zones: inputs/zones.geojson     # one shape for each zone, in any of the formats of zone_files.py
      id: zone_id                     # the property that holds the zone's number
      credit: "Zones: the Bureau"     # whose shapes they are, shown in the corner of the map
      layer: zones                    # of a GeoPackage with several
      of: TAZ                         # the shapes are of larger zones: the column of the zones table with the number of each zone's
      nodes: inputs/network/nodes.csv # node, and lon and lat or x and y: where the ends of the links are (core.explain.network_nodes)

A path starts from the project folder, and a file of `inputs/` may also be in the folder that local.yaml calls inputs_dir.
A project that extends another writes only the keys that change, and shows the other's shapes while it has no file of its own at
that path. `id:` may be left out where the property has the name of the zones table's key, or the number is the feature's own
`id` (core.explain.zone_shapes reads the file).
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..._closest_name import near
from ...errors import SpecError
from ..world.skim_catalog import inputs_folder
from .zone_files import LAYER

KEY = "map"
NODES = "nodes"
FILES = ("zones", NODES)  # the keys that name a file


@dataclass(frozen=True)
class ZoneMap:
    """The block, read."""

    places: tuple[Path, ...]  # where the file of the zones may be, the first choice first; (): none is named
    id: str | None = None  # the property that holds the zone's number
    credit: str = ""
    layer: str | None = None  # of a GeoPackage
    of: str | None = (
        None  # the column of the zones table with the larger zone that each is in, when the shapes are of those
    )
    node_places: tuple[Path, ...] = ()  # where the file of the network's nodes may be

    @property
    def file(self) -> Path:
        return _there(self.places)

    @property
    def nodes(self) -> Path | None:
        return _there(self.node_places) if self.node_places else None


def _there(places: Sequence[Path]) -> Path:
    """Looked for each time, as the file may come while the app is open."""
    return next((path for path in places if path.is_file()), places[0])


def nearest(block: dict, folders: Sequence[Path]) -> dict:
    """The merged block with the path of each file as the first project has it that has the file. folders: the project's own,
    then those of the projects that it extends."""
    return {**block, **{key: _nearest(block[key], folders) for key in FILES if isinstance(block.get(key), str)}}


def _nearest(named: str, folders: Sequence[Path]) -> str:
    path = Path(os.path.expanduser(named))
    at = next((folder for folder in folders if (folder / path).is_file()), folders[0])
    if at == folders[0] or path.is_absolute():
        return named
    try:
        there = os.path.relpath(at / path, folders[0])
    except ValueError:  # another drive on Windows
        there = os.path.abspath(at / path)
    return Path(there).as_posix()


def parse(raw: Mapping[str, str | None] | None, folders: Sequence[Path], options: dict) -> ZoneMap | None:
    """The block of the merged project.yaml, whose shape its schema checked. None: the project has none. folders: where its
    path may start, the project's own first."""
    given = {key: value for key, value in (raw or {}).items() if value is not None}
    if not given:
        return None
    if not given.keys() & set(FILES) or ("zones" not in given and given.keys() - {NODES}):
        raise SpecError(f"{KEY}: needs zones:, the file with the shapes of the zones")
    zones, nodes = (_places(given[key], folders, options) if key in given else () for key in FILES)
    return ZoneMap(zones, given.get("id"), given.get("credit", ""), given.get(LAYER), given.get("of"), nodes)


def _places(named: str, folders: Sequence[Path], options: dict) -> tuple[Path, ...]:
    path = Path(os.path.expanduser(named))
    own, *others = (Path(folder) / path for folder in folders)
    moved = [inputs_folder(folders[0], options).joinpath(*path.parts[1:])] if path.parts[:1] == ("inputs",) else []
    return tuple(dict.fromkeys([own, *moved, *others]))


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
