"""The steps the extension ships, for a package's `use: aequilibrae.assign`,
`use: aequilibrae.free_flow` and `use: aequilibrae.transit_assign` (see core.packages.extensions, "Extension steps")."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from choicegraph.extend import ExtensionStep, Library, SpecError, read_yaml

from . import driver_routes, roads, transit, trips_on_a_road, volumes_by_user, warm_start

AEQUILIBRAE = (
    Library("aequilibrae", "AequilibraE", "choicegraph[aequilibrae]", mac_first="brew install libomp"),
)  # it has no Mac wheels: a Mac compiles it


def _classes(opts: dict, find: Callable[[str], Path | None], where: str) -> dict:
    """The settings with `classes: file.yaml#key` replaced by what that file of the package holds."""
    classes = opts.get("classes")
    if not isinstance(classes, str):
        return opts
    file, _, key = classes.partition("#")
    path = find(file)
    if path is None or not key:
        raise SpecError(f"{where}: classes: {classes!r} should name file.yaml#key in the package")
    found = (read_yaml(path) or {}).get(key)
    if found is None:
        raise SpecError(f"{where}: classes: {file} has no {key}:")
    return {**opts, "classes": found}


def _settings(assigns: bool) -> Callable[[dict, Callable[[str], Path | None], str], dict]:
    """Check a step's settings: `assign` loads the matrices of an od_matrices step, `free_flow` none."""
    name = "assign" if assigns else "free_flow"

    def options(given: dict, find: Callable[[str], Path | None], where: str) -> dict:
        opts = _classes(dict(given), find, where)
        if isinstance(opts.get("transit"), dict):
            opts["transit"] = _classes(dict(opts["transit"]), find, f"{where} transit:")
        if assigns and "matrices" not in opts:
            raise SpecError(f"{where}: aequilibrae.assign needs matrices:, the od_matrices step it loads")
        if not assigns:
            extra = sorted({"matrices", "scale"} & set(opts))
            if extra:
                raise SpecError(f"{where}: aequilibrae.free_flow assigns no trips, so it takes no {', '.join(extra)}")
        return roads.check(f"{where} ({name})", opts)

    return options


def _users_settings(given: dict, find: Callable[[str], Path | None], where: str) -> dict:
    """The settings of the assignment whose volumes the step splits, and the matrices with by:."""
    opts = {k: v for k, v in _classes(dict(given), find, where).items() if k != "transit"}  # it skims nothing
    if "matrices" not in opts:
        raise SpecError(f"{where}: aequilibrae.road_users needs matrices:, the od_matrices step with by:")
    return roads.check(f"{where} (road_users)", opts)


def _transit_settings(given: dict, find: Callable[[str], Path | None], where: str) -> dict:
    return transit.check(f"{where} (transit_assign)", _classes(dict(given), find, where))


def _reads(opts: dict[str, Any]) -> list[str]:
    lines = ["transit_segments", "walk_links"] if "transit" in opts else []
    turns = ["turns"] if "turns" in opts else []
    return ["links", *turns, *lines] + ([f"od_matrices.{opts['matrices']}"] if "matrices" in opts else [])


def _writes(opts: dict[str, Any]) -> list[str]:
    """One skim for each name a class gives under skims:, in the classes' order, road classes first."""
    by_road = [skim for c in opts["classes"].values() for skim in c["skims"].values()]
    return [f"skims.{skim}" for skim in by_road + roads.transit_skim_names(opts)]


def _given_trips(opts: dict[str, Any]) -> list[str]:
    """The matrices of the skims whose vehicles the classes add, each once."""
    return list(dict.fromkeys(t for c in opts["classes"].values() for t in c["trips"]))


def _transit_reads(opts: dict[str, Any]) -> list[str]:
    return ["transit_segments", "walk_links", f"od_matrices.{opts['matrices']}"]


STEPS = {
    "assign": ExtensionStep(
        roads.assign_roads,
        _settings(True),
        _reads,
        _writes,
        "assign the road trips the loop summed to the roads and write the congested times as skims "
        "(and, with transit:, the transit skims on those roads)",
        skims=_given_trips,
        libraries=AEQUILIBRAE,
        follows=("links", warm_start.PATHS),
        follow=trips_on_a_road.on_a_road,
        ways=driver_routes.Ways,
        volumes="links.parquet",
    ),
    "free_flow": ExtensionStep(
        roads.assign_roads,
        _settings(False),
        _reads,
        _writes,
        "skims of the empty roads, so that every model reads skims of one network",
        libraries=AEQUILIBRAE,
    ),
    "road_users": ExtensionStep(
        volumes_by_user.road_users,
        _users_settings,
        _reads,
        lambda opts: [],
        "split the volume of each road by who makes the trips, from the paths of the last road assignment",
        skims=_given_trips,
        libraries=AEQUILIBRAE,
    ),
    "transit_assign": ExtensionStep(
        transit.assign_transit,
        _transit_settings,
        _transit_reads,
        lambda opts: [],
        "assign the transit trips to the lines and write each line's boardings and riders",
        libraries=AEQUILIBRAE,
        follows=("transit_segments", "transit.parquet"),
        follow=trips_on_a_road.on_lines,
    ),
}
