"""The steps the extension ships, for a package's `use: aequilibrae.assign`,
`use: aequilibrae.free_flow` and `use: aequilibrae.transit_assign` (see core.extensions, "Extension steps")."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from choicegraph._yaml import load_yaml
from choicegraph.core.extensions import ExtensionStep
from choicegraph.spec import SpecError

from .roads import _check, assign_roads, transit_skim_names
from .transit import assign_transit
from .transit import check as _check_transit


def _classes(opts: dict, find: Callable[[str], Path | None], where: str) -> dict:
    """The settings with `classes: file.yaml#key` replaced by what that file of the package holds."""
    classes = opts.get("classes")
    if not isinstance(classes, str):
        return opts
    file, _, key = classes.partition("#")
    path = find(file)
    if path is None or not key:
        raise SpecError(f"{where}: classes: {classes!r} should name file.yaml#key in the package")
    found = (load_yaml(path.read_text()) or {}).get(key)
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
        _check(f"{where} ({name})", opts)
        return opts

    return options


def _transit_settings(given: dict, find: Callable[[str], Path | None], where: str) -> dict:
    opts = _classes(dict(given), find, where)
    _check_transit(f"{where} (transit_assign)", opts)
    return opts


def _reads(opts: dict[str, Any]) -> list[str]:
    transit = ["transit_segments", "walk_links"] if "transit" in opts else []
    return ["links", *transit] + ([f"od_matrices.{opts['matrices']}"] if "matrices" in opts else [])


def _writes(opts: dict[str, Any]) -> list[str]:
    """One skim for each name a class gives under skims:, in the classes' order, road classes first."""
    roads = [skim for c in opts["classes"].values() for skim in c["skims"].values()]
    return [f"skims.{skim}" for skim in roads + transit_skim_names(opts)]


def _transit_reads(opts: dict[str, Any]) -> list[str]:
    return ["transit_segments", "walk_links", f"od_matrices.{opts['matrices']}"]


STEPS = {
    "assign": ExtensionStep(
        assign_roads,
        _settings(True),
        _reads,
        _writes,
        "assign the road trips the loop summed to the roads and write the congested times as skims "
        "(and, with transit:, the transit skims on those roads)",
    ),
    "free_flow": ExtensionStep(
        assign_roads,
        _settings(False),
        _reads,
        _writes,
        "skims of the empty roads, so that every model reads skims of one network",
    ),
    "transit_assign": ExtensionStep(
        assign_transit,
        _transit_settings,
        _transit_reads,
        lambda opts: [],
        "assign the transit trips to the lines and write each line's boardings and riders",
    ),
}
