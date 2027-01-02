"""A package's files, read into what they declare: `load_package(folders)` gives a `PackageDecl`.

A package is a folder with a package.yaml, which lists its steps in the order they run, by stage
and by name (and optionally an entities.yaml that holds its entity and link declarations):

    reads: [travel.logsum]
    steps:
      firms: [firm_location, update_vacancy]

    # models/firm_location.yaml: the step's settings, then its spec
    link: building
    model: firm_location
    ...

    # models/update_vacancy.yaml: a step with no spec has its settings only
    python: steps.update_vacancy
    reads: [buildings.floorspace]
    writes: [buildings.vacant]

    # entities.yaml
    entities:
      buildings:
        key: bldg_id
        attrs: {floorspace: {type: float, min: 0}, use: }   # or just [floorspace, use]
        derived: {zone: parcel.zone_id}
        links: {parcel: {to: parcels}}
      firms:
        key: firm_id
        attrs: [sector, employees]
        weight: true
        links: {building: {to: buildings}}

A link is declared under the entity that holds it.

Callers need none of this: how a name listed in package.yaml becomes a step (its file, the extension's model or step of
that name, the spec), what each type of step takes, what project.yaml's `steps:` changes (core.packages.step_changes)
and the file and line of whatever is wrong.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any

from ..._yaml import SOLVE_KEYS, STEP_KEYS, model_file, read_yaml
from ...errors import SpecError
from ...schema import expect
from ...yaml_lines import at_file, key_lines, placed, shown
from ..packages import step_changes
from ..packages.declarations import MeasureDecl, PackageDecl, StepDecl, blocks, chunk_mb
from ..packages.entity_files import read_entities
from ..packages.extensions import ask, extension_model, find_step, installed, offers, package_roots
from ..packages.run_order import STAGE_ID, check_labels
from ..tables import matrices
from ..tables.matrices import OD_MATRICES
from ..tables.summaries import Summary, merge_files as merge_summaries, parse_summaries
from ..tables.targets import parse_targets
from .steps import MatricesStep, ModelStep, PythonStep, ShippedStep

MODELS = "models/"  # the folder of a package's specs and of the files of the steps it lists by name
_AS_WRITTEN = object()  # project.yaml's steps: says nothing of the step's shadow prices


def load_package(
    roots: str | Path | list,
    changes: dict[str, dict | None] | None = None,
    places: dict[str, list[step_changes.Place]] | None = None,
    estimated: tuple[str, ...] | None = None,
    runs: bool = True,
    own: Path | None = None,
) -> PackageDecl:
    """A package from one folder, or from several where the first folder that
    has a file wins (a project's files over an installed extension). A spec error
    names the file and line it points at. changes: {step label: change} from project.yaml's
    steps: (core.packages.step_changes), which take steps out, move and add them and change their settings
    before they are read. places: {step label: where each project.yaml changes it, nearest first}.
    estimated: the steps an estimation reads (core.estimation), added after the last step where package.yaml does
    not list them, as the project it extends has them; changes of steps that are then not there are left out.
    runs: False for a package whose other steps the estimation does not run: it has those of `estimated` alone.
    own: the project's own folder of the package; a summary in a file outside it is a parent's (inherited)."""
    roots = [Path(r) for r in (roots if isinstance(roots, (list, tuple)) else [roots])]
    path = next((r / "package.yaml" for r in roots if (r / "package.yaml").exists()), None)
    if path is None:
        raise SpecError(f"{roots[0]}: no package.yaml")
    # entities.yaml is not looked up first-wins like the other files: every folder's file is united
    # (core/packages/entity_files.py), so a project adds its region's columns without repeating the extension's file
    entity_files = [r / "entities.yaml" for r in roots if (r / "entities.yaml").exists()]
    with at_file(path, *entity_files):
        return _load_package(roots, path, entity_files, dict(changes or {}), places or {}, estimated, runs, own)


def _load_package(
    roots: list[Path],
    path: Path,
    entity_files: list[Path],
    changes: dict[str, dict | None],
    places: dict[str, list[step_changes.Place]],
    estimated: tuple[str, ...] | None,
    runs: bool,
    own_folder: Path | None = None,
) -> PackageDecl:
    text = path.read_text(encoding="utf-8")
    raw = read_yaml(path, text, "package") or {}
    name = raw.get("package") or path.parent.name
    pkg = PackageDecl(name, roots, *read_entities(raw, entity_files, name), steps=[])
    pkg.steps = _steps(pkg, raw.get("steps"), key_lines(text), changes, places, estimated, runs)
    for m, body in (raw.get("publishes") or {}).items():
        pkg.publishes[m] = MeasureDecl(name, m, body["key"], _as_list(body.get("by")))
    stray = pkg.find("summaries.yaml")
    if stray is not None:  # it would be read by nothing
        raise SpecError(f"{stray}: summaries.yaml belongs in the package's models/: move it to models/summaries.yaml")
    if files := summary_files(roots):
        with at_file(*files):
            pkg.summaries, merged, origins = read_summaries(files, name)
            pkg.targets = parse_targets(merged["targets"], pkg.summaries, pkg.find, f"{name}/models/summaries.yaml")
    else:
        origins = {}

    def mine(path: Path) -> bool:
        return own_folder is None or path.resolve().is_relative_to(own_folder.resolve())

    pkg.inherited = frozenset(n for (k, n), at in origins.items() if k == "summaries" and not mine(at[-1]))
    pkg.inherited_targets = frozenset(n for (k, n), at in origins.items() if k == "targets" and not mine(at[-1]))
    pkg.redefined = frozenset(
        n for (k, n), at in origins.items() if k == "summaries" and mine(at[-1]) and not all(map(mine, at))
    )
    pkg.reads = _as_list(raw.get("reads"))
    pkg.description = raw.get("description", "")
    return pkg


def own_summaries(folders: Sequence[Path], packages: Iterable[str]) -> dict[tuple[str, str], Summary]:
    """(package, name) -> the summaries that a project's own files say, not those of the projects it extends. folders: the project,
    then those. A file that does not read has none: `check` says what is wrong with it."""
    out: dict[tuple[str, str], Summary] = {}
    for package in packages:
        own = Path(folders[0]) / "packages" / package / "models" / "summaries.yaml"
        if own.is_file():
            try:
                files = summary_files(package_roots(folders, package))
                found, _, origins = read_summaries(files, package)
            except (SpecError, OSError):
                continue
            out |= {(package, n): s for n, s in found.items() if origins["summaries", n][-1] == own}
    return out


def summary_files(roots: Sequence[Path]) -> list[Path]:
    """The models/summaries.yaml of every folder of a package that has one, nearest first."""
    return [f for r in roots if (f := r / "models" / "summaries.yaml").exists()]


def read_summaries(files: Sequence[Path], package: str) -> tuple[dict[str, Summary], dict, dict]:
    """The summaries of a package by name, its files merged (a project adds a summary or a target to the extension's), what the
    files hold together, and (key, name) -> the files that have the entry, the one that counts last."""
    origins: dict = {}
    merged = merge_summaries([(f, read_yaml(f, kind="summaries") or {}) for f in files], origins)
    return parse_summaries(merged, f"{package}/models/summaries.yaml"), merged, origins


def _steps(
    pkg: PackageDecl,
    raw: object,
    lines: dict[tuple, int],
    changes: dict[str, dict | None],
    places: dict[str, list[step_changes.Place]],
    estimated: tuple[str, ...] | None = None,
    runs: bool = True,
) -> list[StepDecl]:
    """The package's steps in the order they run: those its package.yaml lists (raw), with project.yaml's steps:
    (changes) taking steps out, moving and adding them, then changing their settings. estimated, runs: see
    load_package."""
    file = str(pkg.find("package.yaml"))
    items: list[step_changes.Item] = []
    stage = pkg.name
    for where, s, stage, line in _staged(raw, pkg.name, lines):
        if isinstance(s, str) and "." not in s:
            items.append(_by_name(pkg, s, where, stage))
        else:
            step = _read_step(pkg, s, where)
            items.append(step_changes.Item(step.label, stage, s, where, file, line, step=step))

    def ready(label: str) -> step_changes.Item | None:
        """The step project.yaml's steps: adds by its name alone; None when the package has nothing of that name."""
        label = label.removeprefix(f"{OD_MATRICES}.")
        if pkg.find(f"{MODELS}{label}.yaml") is None and not offers(pkg.name, label):
            return None
        return _by_name(pkg, label, f"project.yaml: steps: {pkg.name}.{label}", added=True)

    if estimated is not None:
        changes, more = step_changes.for_estimation(items, changes, estimated)
        items += [_inherited(pkg, label, stage) for label in more]
    items, settings = step_changes.arrange(pkg.name, items, changes, ready, places)
    if not runs:
        items = [item for item in items if item.label in (estimated or ())]
    steps = []
    for item in items:
        at = places.get(item.label, [])
        try:
            st = _step(pkg, item, settings.get(item.label), places.get(item.label, []))
        except SpecError as exc:  # the package's own steps have been read already, so a change is at fault
            at = [place for place in at if place.keys - {*step_changes.PLACES, "description"}] or at
            at = [place for place in at if any(f"{key}: " in str(exc) for key in place.keys)] or at
            if not at or getattr(exc, "file", None):
                raise
            raise placed(exc, at[0].file, at[0].line, step_changes.also(at)) from exc
        st.changed = tuple(place for place in at if place.keys & {"with", "shadow_pricing"})
        if st.changed and item.file and isinstance(item.raw, dict) and "with" in item.raw:  # or the package's is wrong
            st.changed += (step_changes.Place(item.file, item.line, frozenset(item.raw)),)
        st.file, st.line = item.file, item.line
        if item.file is None:  # steps: writes it out
            wrote = next((place for place in at if place.keys & set(step_changes.KINDS)), None)
            st.file, st.line = (wrote.file, wrote.line) if wrote else (None, None)
        st.stage = item.stage
        steps.append(st)
    _check_read(pkg, steps)
    check_labels(pkg.name, steps)
    return steps


def _inherited(pkg: PackageDecl, label: str, stage: str) -> step_changes.Item:
    """A step the survey project does not list, as the package.yaml of a project it extends has it."""
    own = pkg.find("package.yaml")
    for file in (root / "package.yaml" for root in pkg.roots):
        if file == own or not file.exists():
            continue
        text = file.read_text(encoding="utf-8")
        for where, s, _, line in _listed((read_yaml(file, text) or {}).get("steps"), pkg.name, key_lines(text)):
            if isinstance(s, str) and "." not in s:
                if s == label:
                    return _by_name(pkg, label, where, stage)
                continue
            if isinstance(s, dict):
                s = {k: v for k, v in s.items() if k != "stage"}
            step = _read_step(pkg, s, where)
            if step.label == label:
                return step_changes.Item(label, stage, s, where, str(file), line, step=step)
    return _by_name(pkg, label, f"{pkg.name}.{label}", stage)


def _step(pkg: PackageDecl, item: step_changes.Item, change: dict | None, at: Sequence[step_changes.Place]) -> StepDecl:
    """The step of an item, read as project.yaml's steps: changes its settings. at: where they are written."""
    st = item.step or _read_step(pkg, item.raw, item.where, item.folder)
    if st.label != item.label:
        raise SpecError(f"{item.where}: the step it adds goes by {st.label!r}; name it {pkg.name}.{st.label}")
    if change is None:
        return st
    change = dict(change)
    solve = change.pop(step_changes.PRICES, _AS_WRITTEN)
    by = Path(at[0].file).name if at else "project.yaml"  # or a scenario's file
    where = item.where if item.added else f"{item.where} (with {by} steps: {pkg.name}.{item.label})"
    if isinstance(change.get("spec"), str):  # a file name, from the step's own folder as its with: has them
        change["spec"] = item.folder + change["spec"]
    return _read_step(pkg, step_changes.apply(item.raw, change, f"{where}: ", at), where, item.folder, solve)


def _by_name(pkg: PackageDecl, label: str, where: str, stage: str = "", *, added: bool = False) -> step_changes.Item:
    """The step a list names, as the step it stands for."""
    s, file, line = _named_step(label, pkg.name, where, pkg.find)
    step = _read_step(pkg, s, where, MODELS)
    got = step.label
    if got not in (label, f"{OD_MATRICES}.{label}"):
        raise SpecError(
            f"{where}: the step listed as {label!r} is the step {got!r} (a model step goes by its spec's file "
            f"name, a python step by its function's); list it as {got}, with its settings in models/{got}.yaml"
        )
    file = file or pkg.find("package.yaml")
    return step_changes.Item(got, stage, s, where, str(file), line, MODELS, added, step)


def _read_step(pkg: PackageDecl, s: object, where: str, folder: str = "", solve: object = _AS_WRITTEN) -> StepDecl:
    """A step as written (a mapping) checked and read. folder: where its file names start from in the package.
    solve: what project.yaml's steps: changes in how the spec's shadow prices are found (None: no shadow prices)."""

    def beside(rel: str) -> Path | None:
        return pkg.find(f"{folder}{rel}")

    if isinstance(s, str):
        s = {"use": s}  # the bare form of a use: step, `- activitysim.school_location`
    if not isinstance(s, dict) or len({"model", "python", "use", OD_MATRICES} & set(s)) != 1:
        raise SpecError(f"{where}: each step needs exactly one of 'model', 'python', 'use', or 'od_matrices'")
    if "blocks" in s:  # every step takes it, whatever it is
        asked = blocks(s["blocks"], where)
        step = _read_step(pkg, {k: v for k, v in s.items() if k != "blocks"}, where, folder, solve)
        step.options["blocks"] = asked
        return step
    if "use" in s:
        s = _use_step(s, where, pkg.find, beside)
    if "model" in s:
        found = pkg.find(s["model"])
        if found is None:
            raise SpecError(f"{where}: model spec {s['model']!r} not found")
        prices = _solve(found, solve, where)
        settings = _settings(s, "model", where)
        if prices:
            settings["shadow_pricing"] = prices
        return ModelStep(pkg.name, str(found.resolve()), settings, folder=folder, folders=tuple(pkg.roots))
    if solve is not _AS_WRITTEN:
        raise SpecError(f"{where}: shadow_pricing: is for a model step")
    if OD_MATRICES in s:
        name, settings = matrices.settings(s, where, beside)
        return MatricesStep(pkg.name, name, settings, folder=folder)
    made = ShippedStep if "use" in s else PythonStep
    return made(pkg.name, s["python"], _settings(s, "python", where), folder=folder, folders=tuple(pkg.roots))


def _settings(s: dict, kind: str, where: str) -> dict:
    """The settings of a step of this kind (model or python), checked: which keys it takes, and what they hold."""
    unknown = set(s) - {
        kind,
        "as",
        "link",
        "then",
        "description",
        "skims",
        "kind",
        "with",
        "use",
        "choosers",
        "filter",
        "reads",
        "writes",
        "chunk_mb",
    }
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
    if "filter" in s and "use" not in s:
        raise SpecError(f"{where}: filter: belongs in the model's spec")
    if "choosers" in s and "use" not in s:
        raise SpecError(f"{where}: choosers: the model's spec says who chooses, with unit:")
    for k in ("kind", "as", "link", "then", "chunk_mb"):
        if k in s and kind != "model":
            raise SpecError(f"{where}: {k}: is for model steps")
    if isinstance(s.get("as"), dict) and len(s["as"]) != 1:
        raise SpecError(
            f"{where}: as: makes one column of the choice, by its name or as {{column: alternative}}, and this names "
            f"{', '.join(map(str, s['as'])) or 'none'}"
        )
    if "chunk_mb" in s:
        s = {**s, "chunk_mb": chunk_mb(s["chunk_mb"], where)}
    if "with" in s and not isinstance(s["with"], dict):
        raise SpecError(f"{where}: with: must be a mapping of the step's options")
    if "shadow_pricing" in (s.get("with") or {}):
        raise SpecError(
            f"{where}: with: shadow_pricing: how the prices are found goes in the spec's shadow_pricing: block, "
            f"beside supply: (shadow_pricing: {{method: simulation, supply: dest.jobs}}); to change it in "
            f"project.yaml, give the step shadow_pricing: there"
        )
    if s.get("with") and kind == "model" and "kind" not in s:
        raise SpecError(f"{where}: with: gives a kind's options; name the kind with kind:")
    if "skims" in s:
        if kind != "python":
            raise SpecError(
                f"{where}: skims: is for python steps; a model names its skims with od./do. terms in its spec"
            )
        s = {**s, "skims": [str(x) for x in _as_list(s["skims"])]}
    if kind == "python" or "then" in s:
        what = "a python step" if kind == "python" else "a then: hook"
        for k in ("reads", "writes"):
            if k not in s:
                raise SpecError(
                    f"{where}: {what} names what it touches under reads: and writes: "
                    f"(tables, table.column, links, measures, log); {k}: is missing"
                )
            s = {**s, k: [str(x) for x in _as_list(s[k])]}
    elif "reads" in s or "writes" in s:
        raise SpecError(
            f"{where}: reads: and writes: are for python steps and then: hooks; a model's spec says what it reads"
        )
    return {k: v for k, v in s.items() if k != kind}


def _staged(raw: object, package: str, lines: dict[tuple, int]) -> Iterator[tuple[str, object, str, int | None]]:
    """Each entry of steps:, in order, with the stage it runs in: (where, the entry, its stage, its line)."""
    stage = None  # of the entry before
    seen: set[str] = set()
    for where, s, listed, line in _listed(raw, package, lines):
        if isinstance(s, dict) and "loop" in s:
            raise SpecError(
                f"{where}: loop: is not part of a package; put it in project.yaml, under run:, "
                f"over the packages and stages it repeats (docs/models/loops.md)"
            )
        starts = isinstance(s, dict) and "stage" in s
        if starts and listed is not None:
            raise SpecError(f"{where}: the step is under the stage {listed!r} already; take stage: out")
        if starts:
            new = s["stage"]
            s = {k: v for k, v in s.items() if k != "stage"}
        else:  # steps before the first stage: go by the package's name
            new = listed if listed is not None else stage or package
        if starts or new != stage:
            if not isinstance(new, str) or not STAGE_ID.match(new):
                raise SpecError(
                    f"{where}: a stage's name is made of lowercase letters, digits and underscores, "
                    f"such as long_term; got {new!r}"
                )
            if new in seen:
                raise SpecError(f"{where}: two stages are named {new!r}; a stage's steps follow one another")
            seen.add(new)
            stage = new
        yield where, s, new, line


def _listed(raw: object, name: str, lines: dict[tuple, int]):
    """Each entry of steps:, in order: (where, the entry, its stage when steps: is by stage, its line). steps: is
    a mapping of each stage to the list of its steps, or one list in which stage: starts a stage."""
    if raw is None:
        return
    if isinstance(raw, dict):
        for stage, items in raw.items():
            if not isinstance(items, list) or not items:
                raise SpecError(f"{name}.steps.{stage}: a stage is a list of its steps, in the order they run")
            for j, s in enumerate(items):
                yield f"{name}.steps.{stage}[{j}]", s, stage, lines.get(("steps", str(stage), j))
    elif isinstance(raw, list):
        for i, s in enumerate(raw):
            yield f"{name}.steps[{i}]", s, None, lines.get(("steps", i))
    else:
        raise SpecError(f"{name}.steps: is a mapping of each stage to the list of its steps, or a list of steps")


def step_names(package: str, roots: list[Path]) -> step_changes.Names:
    """The names of a package's steps, for project.yaml's steps:."""
    path = next(r / "package.yaml" for r in roots if (r / "package.yaml").exists())
    with at_file(path):
        listed = [s for _, s, _, _ in _listed((read_yaml(path, kind="package") or {}).get("steps"), package, {})]
    if not all(
        isinstance(s, str) and "." not in s for s in listed
    ):  # written out: a step's name comes from its settings
        listed = [s.label for s in load_package(roots).steps]
    return step_changes.Names(
        listed, lambda name: any((r / MODELS / f"{name}.yaml").exists() for r in roots) or offers(package, name)
    )


def _solve(path: Path, change: object, where: str) -> dict:
    """How a model step finds its spec's shadow prices: the method and its settings, which the spec's shadow_pricing:
    block holds beside what the prices fit, with project.yaml's change merged in. Empty: the step has none to find
    (a choice among entities then takes the core's defaults)."""
    _, spec, solve = model_file(path)
    block = spec.get("shadow_pricing")
    if change is not _AS_WRITTEN:
        if not isinstance(block, dict):
            raise SpecError(f"{where}: shadow_pricing: {path.name} has no shadow_pricing: block to change")
        if change is None:
            if "alternatives_from" not in spec:  # a choice among entities: the block alone makes it fit its supply
                raise SpecError(
                    f"{where}: shadow_pricing: null is for a model with alternatives_from:; to let this one overfill, "
                    f"give the project its own copy of {MODELS}{path.name} without the block"
                )
            return {}
        if not isinstance(change, dict):
            raise SpecError(f"{where}: shadow_pricing: is a mapping of its settings, or null for no shadow prices")
        unknown = sorted(set(change) - set(SOLVE_KEYS))
        if unknown:
            raise SpecError(
                f"{where}: shadow_pricing: steps: changes how the prices are found ({', '.join(SOLVE_KEYS)}), "
                f"not {', '.join(unknown)}; for that, give the project its own copy of {MODELS}{path.name}"
            )
        solve = step_changes.merge({} if step_changes.afresh(change) else solve, change)  # type: ignore[assignment]
    if solve and "method" not in solve and "alternatives_from" in spec:
        raise SpecError(
            f"{where}: shadow_pricing: {', '.join(sorted(solve))} need method: (expected, or with the "
            f"activitysim.location kind ctramp, daysim or simulation); shadow_pricing: null in project.yaml's steps: "
            f"runs the step without shadow prices"
        )
    return dict(solve)


def _named_step(label: str, package: str, where: str, find) -> tuple[dict, Path | None, int | None]:
    """A step listed by its name alone, as the step it stands for, with the file and line that hold its settings.
    models/<name>.yaml holds the settings as top-level keys, beside the model's spec. What the step is, in this order:
    what the file says (use:, python: or od_matrices:); the model or step of that name in the extension the package is
    named after; the spec the file holds."""
    rel = f"{MODELS}{label}.yaml"
    path = find(rel)
    text = path.read_text(encoding="utf-8") if path is not None else ""
    if path is not None:
        expect(path, text, "step")
    settings, spec, _ = model_file(path) if path is not None else ({}, {}, {})
    s = dict(settings)
    says = [k for k in ("use", "python", OD_MATRICES) if k in s]
    if len(says) > 1:
        raise SpecError(f"{where}: {rel}: a step is one of {' or '.join(f'{k}:' for k in says)}, not both")
    if "like" in s:
        s["with"] = _with_like(s.pop("like"), s.get("with"), (label,), where, find)
    ours = package if package in installed() else None  # the extension the package is named after
    if not says:
        if offers(package, label):
            s["use"] = f"{package}.{label}"
        elif spec:
            if "spec" in s:
                raise SpecError(f"{where}: {rel} holds a spec, so spec: has nothing to name")
            s["model"] = rel
        else:
            raise SpecError(
                f"{where}: {label!r}: "
                + (f"there is no {rel}" if path is None else f"{rel} does not say what the step is")
                + (f", and the extension {ours} has no model or step of that name" if ours else "")
                + f"; {rel} holds the model's spec, or says python: <module>.<function>, use: <extension>.<step> "
                f"or od_matrices:"
            )
    if "use" in s:
        if "." not in str(s["use"]):
            if ours is None:
                raise SpecError(
                    f"{where}: {rel}: use: {s['use']}: write <extension>.<model>, for example activitysim.accessibility"
                )
            s["use"] = f"{ours}.{s['use']}"
        step = find_step(s["use"])
        if step is None:  # one of the extension's models
            if spec and "spec" in s:
                raise SpecError(f"{where}: {rel} holds a spec and names another with spec:; keep one")
            if spec or "spec" in s:
                s["spec"] = rel if spec else f"{MODELS}{s['spec']}"
            spec = {}
        elif spec and step.rest:  # the rest of the file is one of the step's settings
            if step.rest in (s.get("with") or {}):
                raise SpecError(f"{where}: {rel} holds the {step.rest} and gives them under with: too; keep one")
            s["with"] = {**(s.get("with") or {}), step.rest: spec}
            spec = {}
    elif "model" in s:
        spec = {}
    elif OD_MATRICES in s and isinstance(s[OD_MATRICES], dict):
        s[OD_MATRICES] = {
            "name": label,
            **({"classes": spec["classes"]} if "classes" in spec else {}),
            **s[OD_MATRICES],
        }
        spec = {k: v for k, v in spec.items() if k != "classes"}
    if spec:  # a file with no spec holds nothing but settings
        raise SpecError(f"{where}: {rel}: unknown keys {sorted(map(str, spec))}; {_takes(s)}")
    if path is None:
        return s, None, None
    lines = key_lines(text) if settings else {}
    return s, path, min((lines.get((k,), 1) for k in settings), default=1)


def _takes(s: dict) -> str:
    what = "a python step" if "python" in s else "an od_matrices step" if OD_MATRICES in s else f"the step {s['use']}"
    return f"{what} has no spec, so its file holds {', '.join(f'{k}:' for k in STEP_KEYS)} only"


def _with_like(other: object, mine: object, seen: tuple[str, ...], where: str, find) -> dict:
    """with: of the step named by like:, with this step's own with: merged in (null takes a setting out)."""
    if other in seen:
        raise SpecError(f"{where}: like: {' -> '.join([*seen, str(other)])} goes round in a circle")
    path = find(f"{MODELS}{other}.yaml")
    if path is None:
        raise SpecError(f"{where}: like: {other}: there is no {MODELS}{other}.yaml in the package")
    theirs = model_file(path)[0]
    start = theirs.get("with")
    if "like" in theirs:
        start = _with_like(theirs["like"], start, (*seen, str(other)), where, find)
    if not isinstance(start, dict):
        raise SpecError(f"{where}: like: {other}: {MODELS}{other}.yaml has no with: to start from")
    return step_changes.merge(start, mine or {})  # type: ignore[return-value]


def _check_read(pkg: PackageDecl, steps: list[StepDecl]) -> None:
    """A step written out in package.yaml has its settings there: settings in its models/ file would be read by nothing."""
    own = {Path(st.file).resolve() for st in steps if st.folder and st.file}  # listed by name: read from their files
    for st in steps:
        if st.folder:  # the spec it shares may hold the settings of another step, which this package need not run
            continue
        for path in (Path(st.target) if isinstance(st, ModelStep) else None, pkg.find(f"{MODELS}{st.label}.yaml")):
            if path is None or path.resolve() in own:
                continue
            unread = sorted(model_file(path)[0])
            if unread:
                raise SpecError(
                    f"{pkg.name}: {st.label}: nothing reads {', '.join(f'{k}:' for k in unread)} in {shown(path)}, since "
                    f"package.yaml writes the step out; list the step by its name alone, {path.stem}, or move them there"
                )


def _extension_step(s: dict, where: str, find, ext_step) -> dict:
    """A step an extension ships (`use: aequilibrae.assign`), as the python step it stands for: its
    target is the name used, its reads: and writes: come from its settings, and a run calls the
    extension's code, not a function of the package."""
    unknown = set(s) - {"use", "description", "with"}
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; {s['use']} takes with: and description:")
    extra = s.get("with") or {}
    if not isinstance(extra, dict):
        raise SpecError(f"{where}: with: must be a mapping of the step's settings")

    def said(hook: str, *given: Any) -> Any:
        try:
            return ask(f"{hook}() of the step {s['use']}", getattr(ext_step, hook), *given)
        except SpecError as exc:
            if exc.__cause__ is None:  # one that the extension raised itself, for a wrong setting
                raise
            raise SpecError(f"{where}: {exc}") from exc.__cause__

    options = said("options", extra, find, where)
    step = {
        "python": str(s["use"]),
        "use": str(s["use"]),
        "description": s.get("description") or ext_step.description,
        "reads": said("reads", options),
        "writes": said("writes", options),
        "with": options,
    }
    if ext_step.skims is not None:
        step["skims"] = [str(x) for x in said("skims", options)]
    return step


def _use_step(s: dict, where: str, find, beside) -> dict:
    """A step that uses an extension's model, as the model step it stands for: the
    project's spec with the extension's choosers, as:, link:, kind: and with:. Without
    spec:, the spec is models/<model>.yaml of the package, or the one the extension says the
    model shares. find looks a file up in the package, beside from the folder of the step's file."""
    ext_step = find_step(s["use"])
    if ext_step is not None:
        return _extension_step(s, where, beside, ext_step)
    unknown = set(s) - {"use", "spec", "description", "with", "chunk_mb"}
    if unknown:
        raise SpecError(
            f"{where}: unknown keys {sorted(unknown)}; a use: step takes spec:, with:, "
            f"description: and chunk_mb:, and the extension's model says the rest"
        )
    try:
        model = extension_model(s["use"])
    except SpecError as exc:
        raise SpecError(f"{where}: {exc}") from None
    spec = s.get("spec")
    if spec is None:
        spec = f"{MODELS}{str(s['use']).partition('.')[2]}.yaml"
        if find(spec) is None and "spec" in model:
            spec = f"{MODELS}{model['spec']}.yaml"
        if find(spec) is None:
            raise SpecError(
                f"{where}: use: {s['use']} has no spec: and no default {spec}; name the spec file with spec:"
            )
    step = {"model": spec, "use": str(s["use"]), "choosers": model["choosers"]}
    step.update({k: model[k] for k in ("as", "link", "kind", "filter") if k in model})
    step["description"] = s.get("description") or model.get("description", "")
    if "chunk_mb" in s:
        step["chunk_mb"] = s["chunk_mb"]
    extra = s.get("with") or {}
    if not isinstance(extra, dict):
        raise SpecError(f"{where}: with: must be a mapping of the kind's options")
    if extra and "kind" not in model:
        raise SpecError(f"{where}: with: gives a kind's options, and {s['use']} has no kind")
    clash = sorted(set(extra) & set(model.get("with") or {}))
    if clash:
        raise SpecError(f"{where}: with: {clash} are set by {s['use']} in the extension")
    if "kind" in model:
        step["with"] = {**(model.get("with") or {}), **extra}
    return step


def _as_list(v) -> list:
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)
