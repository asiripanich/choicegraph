"""`extends:` in project.yaml: a project that names one parent and holds only what it changes.

    extends: activitysim/mtc        # <extension>/<starter>: a project under an installed extension's projects/
    extends: ../base_project        # or a path to a project folder, from this project's folder

The parent may extend another; the chain runs from the project up to the root parent and a
cycle is an error. Three things are looked up through the chain, nothing else:

- project.yaml. A key the child sets replaces the parent's whole, except five, of which it writes only what changes:
  `options:`, `fetch:` and `map:`, which merge by name, and `inputs:` (core.world.inputs.changed) and `steps:`, the
  changes to single steps of the packages (core.packages.step_changes), which merge key by key inside an entry too, and
  where null takes a key or a whole entry out. A new table comes after the parent's, which is the order tables load in.
- `coefficients:`, the coefficient rows a project changes (core.settings.coefficient_rows), of which a parent's apply first.
- Package files. `package_roots` (core.packages.extensions) looks a file up in the project's
  `packages/<name>/`, then each parent's, then the installed extension, first match wins. The
  exception is `entities.yaml`: every folder's file is used and each adds to the ones below it
  (core.packages.entity_files), so a project adds and changes columns of the extension's tables without repeating them.

Nothing is replaced silently: `report` lists the files a project replaces and adds (and the columns its
entities.yaml adds), and a file
identical to the one it replaces is a note. A saved run's config/ holds the resolved
project.yaml and every resolved package file (`core.saved.runs.write_config`), so a run never needs
the parent again.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from ..._closest_name import closest
from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import at_file
from ..packages import entity_files, extensions, step_changes
from ..packages.declarations import DEFAULT_CHUNK_MB
from ..packages.run_order import label_in, package_of, packages_of, parse_flows
from ..steps.package_files import step_names
from ..tables import constants
from ..world.inputs import changed
from ..world.skim_catalog import take_scaling
from . import ai_chat, coefficient_rows, fetch, groups, local, scenario_specs, zone_map
from .options import FLAGS

if TYPE_CHECKING:
    from .scenarios import Scenario

KEY = "extends"
INPUTS = "inputs"
MERGED = ("options", fetch.KEY, zone_map.KEY)  # these merge by name; every other but inputs: and steps: replaces whole
# what a project is called, and is, and who may read of its households, holds for no project that extends it
ITS_OWN = ("name", "description", ai_chat.KEY)
OWN = "project.yaml"  # how a project's own project.yaml is named in messages


@dataclass(frozen=True)
class Layer:
    """One project of the chain: its folder, and how messages name it (project.yaml for the
    project itself, else the `extends:` text that reached it)."""

    folder: Path
    label: str = OWN


@dataclass
class Resolved:
    """The project.yaml of a project and its parents, merged."""

    chain: list[Layer]  # the project first, then its parent, and so on
    raw: dict  # the merged project.yaml, without extends:
    origins: dict[str, str] = field(
        default_factory=dict
    )  # "seed", "options.links", "inputs.zones" -> label of the layer
    rows: coefficient_rows.Rows = field(default_factory=list)  # coefficients: of the whole chain (not in raw)
    # "<package>.<step>" -> where steps: of each project changes it, nearest first
    step_places: dict[str, list[step_changes.Place]] = field(default_factory=dict)
    step_names: Callable[[], dict[str, step_changes.Names]] = dict  # of each package of run:, read when first asked for


def parent_folder(ref: object, folder: Path) -> Path:
    """The project folder `extends: ref` names, from the project at `folder`."""
    if not isinstance(ref, str) or not ref.strip():
        raise SpecError(f"{folder / OWN}: extends: names one parent, such as activitysim/mtc or ../base (got {ref!r})")
    ref = ref.strip()
    as_path = (folder / ref).expanduser()
    if (as_path / OWN).is_file():
        return as_path
    starters = extensions.starters()
    if ref in starters:
        return starters[ref]
    raise SpecError(
        f"{folder / OWN}: extends: {ref!r} is no project folder (no {as_path / OWN}) and no starter of an "
        f"installed extension (starters: {', '.join(sorted(starters)) or 'none'})"
    )


def _read(folder: Path) -> dict:
    path = folder / OWN
    if not path.exists():
        raise SpecError(f"{folder}: no project.yaml")
    raw = read_yaml(path, kind="project") or {}
    if not isinstance(raw, dict):
        raise SpecError(f"{path}: project.yaml is a mapping of keys, such as extends: and run:")
    return raw


def chain_of(folder: str | Path) -> tuple[list[Layer], list[dict]]:
    """The project at `folder` and its parents, each with the project.yaml it wrote."""
    layers: list[Layer] = []
    raws: list[dict] = []
    seen: dict[Path, str] = {}
    here, label = Path(folder), OWN
    while True:
        key = here.resolve()
        if key in seen:
            names = " -> ".join([*seen.values(), key.name])
            raise SpecError(f"extends: the projects extend each other in a circle: {names}")
        seen[key] = here.resolve().name
        raw = _read(here)
        layers.append(Layer(here, label))
        raws.append(raw)
        if KEY not in raw:
            return layers, raws
        ref = raw[KEY]
        here, label = parent_folder(ref, here), str(ref).strip()


def resolve(folder: str | Path) -> Resolved:
    """project.yaml of the project at `folder`, merged over its parents'."""
    layers, raws = chain_of(folder)
    merged: dict = {}
    origins: dict[str, str] = {}
    changes: list[tuple[Layer, dict]] = []  # steps: of each project, the root parent's first
    rows: coefficient_rows.Rows = []
    for layer, raw in zip(reversed(layers), reversed(raws)):
        for key, value in raw.items():
            if key == KEY or (key in ITS_OWN and layer is not layers[0]):
                continue
            if key == coefficient_rows.KEY:
                rows = coefficient_rows.combine(rows, value, layer)
                origins.update({f"{key}.{'.'.join(at)}": layer.label for at in _changed(value)})
            elif key == step_changes.KEY and isinstance(value, dict):
                changes.append((layer, value))
            elif key == INPUTS and isinstance(value, dict):
                with at_file(layer.folder / OWN):
                    merged[key] = changed(merged.get(key), value)
                origins.update({f"{key}.{table}": layer.label for table in value})
            elif key in MERGED and isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = {**merged[key], **value}
                origins.update({f"{key}.{k}": layer.label for k in value})
            else:
                merged[key] = value
                for stale in [o for o in origins if o.startswith(f"{key}.")]:
                    del origins[stale]  # a replaced block takes its entries' origins with it
                if key in MERGED and isinstance(value, dict):
                    origins.update({f"{key}.{k}": layer.label for k in value})
                else:
                    origins[key] = layer.label
    if isinstance(merged.get(zone_map.KEY), dict):
        merged[zone_map.KEY] = zone_map.nearest(merged[zone_map.KEY], [layer.folder for layer in layers])
    names = functools.cache(lambda: _step_names(layers, merged.get("run")))  # read only when a name needs it
    places: dict[str, list[step_changes.Place]] = {}
    for layer, raw in changes:  # after run:, which says whose steps they are
        with at_file(layer.folder / OWN):  # a parent's mistake is said at the parent's file
            value = step_changes.full_names(raw, names)
        merged[step_changes.KEY] = step_changes.combine(merged.get(step_changes.KEY) or {}, value)
        places = step_changes.places(layer.folder / OWN, raw, value, places)
        origins.update({f"{step_changes.KEY}.{k}": layer.label for k in value})
    return Resolved(layers, merged, origins, rows, places, names)


class StepsOver(NamedTuple):
    """What `steps:` of the files of a scenario make of the project's (`over`)."""

    changes: dict  # the project's with the scenario's over them, as `steps:` of one project.yaml would have them
    places: dict[str, list[step_changes.Place]]
    own: dict  # what the scenario changes by itself, its files as one, each step by its full name


def over(resolved: Resolved, layers: Sequence[Scenario]) -> StepsOver:
    """`steps:` of the project, and of the files of a scenario over them, the farthest first."""
    below = resolved.raw.get(step_changes.KEY) or {}
    out = StepsOver(below, resolved.step_places, {})
    for layer in layers:
        if not layer.steps:
            continue
        with at_file(layer.file):
            value = step_changes.full_names(layer.steps, resolved.step_names, layer.label)
            for written, (step, change) in zip(layer.steps, value.items()):
                _for_a_step(resolved, below, out.own, step, change, f"{layer.label}: {step_changes.KEY}: {written}")
        places = step_changes.places(layer.file, layer.steps, value, out.places)
        out = StepsOver(step_changes.combine(out.changes, value), places, step_changes.combine(out.own, value))
    return out


def _for_a_step(resolved: Resolved, project: dict, before: dict, step: str, change: dict, where: str) -> None:
    """Refuse what a scenario says of a step that the run has not, or that an earlier file of it leaves without a method.
    project: what project.yaml changes; before: what the scenarios do that this one starts from."""
    package, label = package_of(step), label_in(step)
    have = resolved.step_names().get(package)
    listed = [] if have is None else have.listed
    added = [label_in(name) for name, its in project.items() if its and name.startswith(f"{package}.")]
    if (label not in listed and label not in added) or project.get(step, {}) is None:
        raise SpecError(f"{where}: the run has no such step{closest(label, listed)}")
    below = before.get(step) or {}
    if step_changes.PRICES in below and below[step_changes.PRICES] is None:
        now = change[step_changes.PRICES]
        if now is not None and not step_changes.afresh(now):
            raise SpecError(
                f"{where}: {step_changes.PRICES}: the scenario that this one starts from finds no shadow prices here, so "
                "name the method: that finds them"
            )


def _step_names(layers: list[Layer], run: object) -> dict[str, step_changes.Names]:
    """The names of the steps of each package of run:."""
    folders = [layer.folder for layer in layers]
    return {p: step_names(p, extensions.package_roots(folders, p)) for p in packages_of(parse_flows(run))}


# --------------------------------------------------------------------------- looking up files
def find(chain: list[Layer], rel: str | Path) -> Path | None:
    """A file of the project (an adapter, say), from the first project of the chain that has it."""
    for layer in chain:
        if (layer.folder / rel).exists():
            return layer.folder / rel
    return None


def package_files(root: Path) -> list[Path]:
    """Every file of a package folder, relative to it (no caches)."""
    return sorted(
        p.relative_to(root)
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    )


# --------------------------------------------------------------------------- saying what is replaced
def report(chain: list[Layer], packages: list[str], changes: dict[str, dict] | None = None) -> list[str]:
    """What the project at the head of the chain does to the files below it: its parents' and
    the installed extension's. One line for the chain, one per package that has replaced or added
    files or whose steps project.yaml's steps: adds, moves, takes out or changes (`changes`,
    {package: {label: change}}), and a note
    for a file identical to the one it replaces. Empty for a project that extends nothing and replaces nothing."""
    lines: list[str] = []
    notes: list[str] = []
    if len(chain) > 1:
        lines.append("extends " + " -> ".join(layer.label for layer in chain[1:]))
    installed = extensions.installed()
    for name in packages:
        mine = (changes or {}).get(name)
        changed = [f"steps: {_steps_changed(mine)}"] if mine else []
        own = chain[0].folder / "packages" / name
        if not own.is_dir():
            if changed:
                lines.append(f"packages/{name}: " + "; ".join(changed))
            continue
        below: list[tuple[str, Path]] = [
            (layer.label, layer.folder / "packages" / name)
            for layer in chain[1:]
            if (layer.folder / "packages" / name).is_dir()
        ]
        if name in installed:
            below.append((f"{name} extension", installed[name]))
        replaced: dict[str, list[str]] = {}
        added: list[str] = []
        united: list[str] = []
        for rel in package_files(own):
            hit = next(((label, root) for label, root in below if (root / rel).is_file()), None)
            if hit is None:
                added.append(rel.as_posix())
                continue
            if str(rel) == "entities.yaml":  # not replaced: it says what is new or other than in the ones below
                theirs = [root / rel for _, root in below if (root / rel).is_file()]
                united += _columns_said(own / rel, theirs, f"{hit[0]}'s tables")
            else:
                replaced.setdefault(hit[0], []).append(rel.as_posix())
            if (own / rel).read_bytes() == (hit[1] / rel).read_bytes():
                notes.append(f"packages/{name}/{rel.as_posix()} is the same as {hit[0]}'s; delete it")
        parts = [
            f"replaces {len(files)} file{'s' if len(files) != 1 else ''} of {label}: {_shown(files)}"
            for label, files in replaced.items()
        ] + united
        if added and len(chain) > 1:
            parts.append(f"adds {len(added)} file{'s' if len(added) != 1 else ''}: {_shown(added)}")
        parts += changed
        if parts:
            lines.append(f"packages/{name}: " + "; ".join(parts))
    return lines + [f"note: {n}" for n in notes]


def over_own_files(
    folder: Path,
    files: dict[str, dict[str, str | None]],
    changes: dict[str, dict],
    places: dict[str, list[step_changes.Place]],
) -> list[str]:
    """A note when `steps:` in the project.yaml of `folder` goes over its own package.yaml or its own file of a step: these
    show something else than what runs. files: {package: {a step that runs: the file it is written in}}."""
    here, own, first = folder.resolve(), [], None
    for name, some in changes.items():
        over = {}
        for label, change in some.items():
            at = next((place for place in places.get(f"{name}.{label}", ()) if place.file == str(folder / OWN)), None)
            kind, listed = step_changes.kind_of(change), folder / "packages" / name / "package.yaml"
            file = Path(files.get(name, {}).get(label) or "") if kind == "changes" else listed
            if at is not None and kind != "adds" and file.is_file() and file.resolve().is_relative_to(here):
                over[label], first = change, first or at
        own += [_steps_changed(over)] * bool(over)
    return [f"{first}: {step_changes.KEY}: goes over the project's own files: {'; '.join(own)}"] if own else []


def _steps_changed(changes: dict[str, dict | None]) -> str:
    """`takes out free_parking; changes cdap, trip_scheduling`."""
    by_kind: dict[str, list[str]] = {}
    for label, change in changes.items():
        by_kind.setdefault(step_changes.kind_of(change), []).append(label)
    kinds = (kind for kind in ("adds", "places", "takes out", "changes") if kind in by_kind)
    return "; ".join(f"{kind} {_shown(by_kind[kind])}" for kind in kinds)


def _columns_said(path: Path, below: list[Path], of: str) -> list[str]:
    """What an entities.yaml adds to the ones below, and what it changes, by table: `adds columns to mtc's tables:
    zones +37 (DISTRICT, SD, ... and 33 more)`, `changes columns of mtc's tables: persons 1 (age)`."""
    mine = (read_yaml(path) or {}).get("entities") or {}
    theirs = [entity_files.columns((read_yaml(p) or {}).get("entities") or {}) for p in below]
    adds, changes = [], []
    for table, names in entity_files.columns(mine).items():
        there = {name for file in theirs for name in file.get(table, ())}
        new = [name for name in names if name not in there]
        other = [name for name in names if name in there and entity_files.says(mine[table], name)]
        adds += [f"{table} +{len(new)} ({_shown(new, 4)})"] * bool(new)
        changes += [f"{table} {len(other)} ({_shown(other, 4)})"] * bool(other)
    out = [f"adds columns to {of}: {', '.join(adds)}"] * bool(adds)
    out += [f"changes columns of {of}: {', '.join(changes)}"] * bool(changes)
    return out or [f"says more of {of}"]


def _shown(files: list[str], most: int = 6) -> str:
    return ", ".join(files[:most]) + (f" and {len(files) - most} more" if len(files) > most else "")


# --------------------------------------------------------------------------- choicegraph config
_DEFAULTS = {
    "seed": 0,
    "method": "eet",
    "memory": "available memory less 10%",
    "cores": "every core",
    "chunk_mb": int(DEFAULT_CHUNK_MB),
}


def _value(value: object, width: int = 60) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= width else text[: width - 1] + "…"


def _changed(given: dict) -> Iterator[tuple[str, ...]]:
    """What one coefficients: says: (model,) where it names a CSV for it, and (model, name) for a value."""
    for model, entry in given.items():
        for what in entry if isinstance(entry, dict) else [coefficient_rows.FILE] if entry is not None else []:
            yield (str(model),) if what == coefficient_rows.FILE else (str(model), str(what))


def _coefficients(rows: coefficient_rows.Rows, origins: dict[str, str] | str) -> list[tuple[str, str, str]]:
    """(key, value, where it came from) of what coefficients: changes: the CSVs of a model as one, and each value written
    in a settings file. origins: by the key, or the same for all."""

    def by(key: str) -> str:
        return origins if isinstance(origins, str) else origins.get(key, OWN)

    out = []
    for model, changes in coefficient_rows.by_model(rows).items():
        key, found = f"{coefficient_rows.KEY}.{model}", coefficient_rows.of_csvs(changes)
        if found is not None:
            out.append((key, f"{found[0]} from {found[1]}", by(key)))
        values = dict(named.value for named in changes if named.value is not None)  # the nearest project's
        out += [(f"{key}.{what}", _value(value), by(f"{key}.{what}")) for what, value in values.items()]
    return out


BY_DEFAULT = "(default)"  # where a value came from that no file sets
KEYS_NAMED = 4  # keys of an entry that are named of those that another file gave


def config_rows(decl, overrides: dict | None = None) -> list[tuple[str, str, str]]:
    """(key, value, where it came from) for everything the project's project.yaml resolves to: each top-level key,
    each option, each inputs: entry, each step change (steps:) and each key of map: on its own row, and each constant of constants.yaml (constants.<name>). An option's source is project.yaml, a project it extends,
    local.yaml, or --option (`overrides`)."""
    resolved = resolve(decl.config)
    scenarios = decl.scenario.layers if decl.scenario is not None else ()
    given = [(layer.label, raw.get(INPUTS)) for layer, raw in zip(*chain_of(decl.config))]
    for scenario in scenarios:
        given.insert(0, (scenario.label, scenario.inputs))
        resolved.raw[INPUTS] = changed(resolved.raw.get(INPUTS), scenario.inputs)
    step_by: dict[str, str] = {}
    before = resolved.raw.get(step_changes.KEY) or {}
    for i, scenario in enumerate(scenarios):
        after = over(resolved, scenarios[: i + 1]).changes
        step_by |= {step: scenario.label for step in after if step not in before or after[step] != before[step]}
        before = after
    if step_by:
        resolved.raw[step_changes.KEY] = before
        resolved.origins.update({f"{step_changes.KEY}.{step}": by for step, by in step_by.items()})
    if any(s.skims is not None or s.scaling is not None for s in scenarios):
        resolved.raw.setdefault("skims", None)
    rows: list[tuple[str, str, str]] = []
    for key, value in resolved.raw.items():
        if key == "options" and isinstance(value, dict):
            for name in [n for n in {**value, **decl.options} if n not in FLAGS]:
                rows.append(
                    (
                        f"options.{name}",
                        _value((overrides or {}).get(name, decl.options.get(name))),
                        _origin(decl, overrides, name),
                    )
                )
        elif key == INPUTS and isinstance(value, dict):
            rows += [
                (f"{key}.{table}", _value(entry), _given_by(given, table, entry)) for table, entry in value.items()
            ]
        elif key == "skims":
            rows += _skims(value, resolved.origins.get(key, OWN), scenarios)
        elif key in (fetch.KEY, step_changes.KEY, zone_map.KEY) and isinstance(value, dict):
            rows += [
                (f"{key}.{name}", _value(entry), resolved.origins.get(f"{key}.{name}", OWN))
                for name, entry in value.items()
            ]
        else:
            rows.append((key, _value(value), resolved.origins.get(key, OWN)))
    rows += _coefficients(resolved.rows, resolved.origins)
    below = constants.load(decl.chain) if scenarios else decl.constants
    for name, value in decl.constants.values.items():  # of the chain's constants.yaml: c.name
        origin = below.origins.get(name, OWN)
        said = [(s.label, s.constants) for s in reversed(scenarios)]
        said.append((constants.FILE if origin == OWN else origin, below.values))
        rows.append((f"constants.{name}", _value(value), _given_by(said, name, value)))
    for name in FLAGS:  # sample: of project.yaml, and what local.yaml or a flag says instead
        value = (overrides or {}).get(name, decl.options.get(name))
        if value is not None:
            key = name if name == "sample" else f"{name} (folder)"
            source = f"--{name}" if name in (overrides or {}) else decl.option_sources.get(name, OWN)
            rows = [r for r in rows if r[0] != key] + [(key, _value(value), source)]
    for name, value in (overrides or {}).items():
        if name not in decl.options and name not in FLAGS:
            rows.append((f"options.{name}", _value(value), "--option"))
    for scenario in scenarios:  # the coefficient rows it changes
        own = {f"{coefficient_rows.KEY}.{named.model}.{named.value[0]}" for named in scenario.rows if named.value}
        rows = [r for r in rows if r[0] not in own] + _coefficients(scenario.rows, scenario.label)
        for rel in scenario.specs.files if scenario.specs is not None else ():  # the nearest scenario's of each file
            key = f"{scenario_specs.KEY}.{rel}"
            rows = [r for r in rows if r[0] != key] + [(key, f"{scenario.specs.name}/{rel}", scenario.label)]
    rows += [(key, _value(value), by) for key, value, by in groups.rows(scenarios)]
    rows += [(k, _value(v), local.FILE) for k, v in local.read(decl.config).given.items()]  # how this machine runs it
    present = {r[0] for r in rows}
    rows += [(k, _value(v), BY_DEFAULT) for k, v in _DEFAULTS.items() if k not in present]
    return rows


def _skims(value: object, origin: str, scenarios) -> list[tuple[str, str, str]]:
    """The stores that skims: names, and each number of its times:, by the file that says it last."""
    said: dict[str, tuple[object, str]] = {}
    files = [(origin, *take_scaling(value, origin)), *((s.label, s.skims, s.scaling) for s in scenarios)]
    for label, stores, scaling in files:
        if stores is not None:  # they are read as they are, not times the numbers of the files below
            said = {"skims": (stores, label)}
        if scaling is not None:
            said |= {f"skims.times.{pattern}": (factor, label) for pattern, factor in scaling.factors.items()}
    return [(key, _value(shown), label) for key, (shown, label) in said.items()]


def _given_by(given: list[tuple[str, dict | None]], name: str, entry: object) -> str:
    """The file that changed an entry last, of inputs: or a constant, and those that gave the keys it left as they were.
    given: what each file says of all of them, the nearest first."""
    gave = [(label, own[name]) for label, own in given if own and own.get(name) is not None]
    last = gave[0][0]
    others: dict[str, list[str]] = {}
    for key in entry if isinstance(entry, dict) else ():
        by = next(label for label, own in gave if key in (map(str, own) if isinstance(own, dict) else ("file",)))
        if by != last:
            others.setdefault(by, []).append(f"{key}:")
    many = {label: f" and {len(keys) - KEYS_NAMED} more" * (len(keys) > KEYS_NAMED) for label, keys in others.items()}
    return "; ".join([last, *(f"{', '.join(keys[:KEYS_NAMED])}{many[by]} {by}" for by, keys in others.items())])


def _origin(decl, overrides: dict | None, name: str) -> str:
    if overrides and name in overrides:
        return "--option"
    return decl.option_sources.get(name, OWN)
