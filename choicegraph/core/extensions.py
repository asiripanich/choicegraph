"""Finding packages: a project's own folder, or an installed extension.

An extension is a package (package.yaml, entities.yaml, models, python
steps) that ships inside an installed Python distribution. Each one is
registered under the entry point group ``choicegraph.packages``; the value
is an importable module whose folder holds the package:

    [project.entry-points."choicegraph.packages"]
    activitysim = "choicegraph.extensions.activitysim"

choicegraph registers its own built-in extensions the same way, so an
outside extension is found exactly like a built-in one.

A project names packages in project.yaml as before. For each name the
search path is:

    <project>/packages/<name>/     the project's own files (optional)
    the installed extension        (optional)

and every file is looked up in that order, so a project can replace any
file of an extension (a spec, its coefficients, the step list in
package.yaml) by putting a file with the same relative path in its own
folder, the way ActivitySim stacks config folders. A name with neither is
an error.

Model kinds
-----------
An extension can also supply model kinds: library code that runs a model step
whose spec the project owns, for choices YAML alone cannot run (sampled
destination choice with size terms, choices that make rows). The extension
module lists them in ``KINDS``, each a ``Kind``::

    KINDS = {"location": Kind(run=location, plain=True)}

and a project's step names one as ``<extension>.<kind>``::

    - model: models/workplace_location.yaml
      kind: activitysim.location
      with: {shadow_pricing: {method: simulation}}   # the kind's own options

A kind's ``run(step, model, compiled)`` gets the step context, the parsed spec and
the compiled model, and returns the ChoiceResult that the project logs (and applies
``as:``, ``link:`` and ``then:`` to) like any model's.

A kind that chooses nothing (zone accessibility, say) writes its columns with
``step.attach`` and returns None; the step then logs nothing. It is declared with
``chooses=False``, and says which columns it writes, for lint and the graph, with
``writes(model, options)``, which returns ``{entity: [column, ...]}``.

Extension models
----------------
An extension defines its models in ``models.yaml`` beside its package.yaml: what
each model is, who chooses, where the choice goes and which kind runs it::

    models:
      auto_ownership:
        description: Number of cars each household owns.
        choosers: households
        as: auto_ownership

A project's step uses one by name and gives the spec, which the project owns::

    - use: activitysim.auto_ownership
      spec: models/auto_ownership.yaml

The step then runs as a model step with the extension's ``as:``, ``link:``,
``kind:`` and ``with:``; the project may add ``with:`` options the extension
leaves open (a file of its own, say) but not change the extension's.

A model whose choosers are only some rows of the table says which with ``filter:``,
an expression in the spec grammar, joined to the spec's own filter with ``and``.
Such a model is logged under its own name, not the spec's, so two models can share
one spec, as ActivitySim's tour mode choice and at-work subtour mode choice share
tour_mode_choice.yaml::

      atwork_subtour_mode_choice:
        choosers: tours
        filter: chooser.tour_category == 'atwork'
        as: tour_mode
"""

from __future__ import annotations

import importlib
import importlib.metadata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .._yaml import load_yaml
from ..spec import SpecError

GROUP = "choicegraph.packages"
_BUILTIN = Path(__file__).resolve().parent.parent / "extensions"


Touches = Callable[[Any, dict[str, Any]], dict[str, list[str]]]


@dataclass(frozen=True)
class Kind:
    """A model kind: code that runs a model step whose spec the project owns.

    `run(step, model, compiled)` returns the ChoiceResult to log, or None for a kind
    that only writes columns (then `chooses` is False). `writes(model, options)` and
    `reads(model, options)` name what the kind touches besides its spec and its choice,
    as `{entity: [column or link, ...]}` (`"*"` for new rows), given the parsed spec and
    the step's `with:` options; lint, the graph and key numbering use them. `plain` says
    the kind makes one plain choice per chooser, so `cg.model` may score it alone."""

    run: Callable[..., Any]
    writes: Touches | None = None
    reads: Touches | None = None
    chooses: bool = True
    plain: bool = False

    def touches(self, side: str, model: Any, options: dict[str, Any]) -> dict[str, list[str]]:
        """What the kind says it `reads` or `writes` for this model and these options, or {}
        when it says nothing. A kind that fails, or answers in the wrong shape, is a spec
        error naming the kind, never silence."""
        says = getattr(self, side)
        if says is None:
            return {}
        what = f"{side}() of kind {getattr(self.run, '__name__', self.run)!r}"
        try:
            found = says(model, options)
        except SpecError:
            raise
        except Exception as exc:  # a kind is the extension's code: report whatever it raised
            raise SpecError(f"{what} failed: {type(exc).__name__}: {exc}") from exc
        ok = isinstance(found, dict) and all(
            isinstance(k, str) and isinstance(v, (list, tuple)) and all(isinstance(c, str) for c in v)
            for k, v in found.items()
        )
        if not ok:
            raise SpecError(f"{what} returned {found!r}; it returns {{entity: [column, ...]}}")
        return {k: list(v) for k, v in found.items()}


def installed() -> dict[str, Path]:
    """name -> folder of every installed extension."""
    found: dict[str, Path] = {}
    for ep in importlib.metadata.entry_points(group=GROUP):
        if ep.name in found:
            continue
        try:
            mod = importlib.import_module(ep.value.split(":")[0])
        except ImportError as exc:
            raise SpecError(f"extension {ep.name!r}: cannot import {ep.value!r}: {exc}") from None
        if mod.__file__ is None:
            raise SpecError(f"extension {ep.name!r}: {ep.value!r} is not a module with a file")
        found[ep.name] = Path(mod.__file__).resolve().parent
    # a source checkout that was never installed has no entry points yet
    if _BUILTIN.is_dir():
        for p in sorted(_BUILTIN.iterdir()):
            if (p / "package.yaml").exists() and p.name not in found:
                found[p.name] = p
    return found


def modules() -> dict[str, str]:
    """name -> importable module of every installed extension (entry points, then built-ins)."""
    found: dict[str, str] = {}
    for ep in importlib.metadata.entry_points(group=GROUP):
        found.setdefault(ep.name, ep.value.split(":")[0])
    if _BUILTIN.is_dir():
        for p in sorted(_BUILTIN.iterdir()):
            if (p / "__init__.py").exists() and p.name not in found:
                found[p.name] = f"choicegraph.extensions.{p.name}"
    return found


def find_kind(name: str) -> Kind:
    """The model kind named `<extension>.<kind>`."""
    ext, _, kind = str(name).partition(".")
    if not ext or not kind:
        raise SpecError(f"kind {name!r}: write <extension>.<kind>, for example activitysim.location")
    mods = modules()
    if ext not in mods:
        raise SpecError(f"kind {name!r}: no installed extension {ext!r} (installed: {sorted(mods)})")
    try:
        mod = importlib.import_module(mods[ext])
    except ImportError as exc:
        raise SpecError(f"kind {name!r}: cannot import {mods[ext]!r}: {exc}") from None
    kinds = getattr(mod, "KINDS", {}) or {}
    if kind not in kinds:
        raise SpecError(f"kind {name!r}: extension {ext} has no kind {kind!r} (kinds: {sorted(kinds)})")
    found = kinds[kind]
    if not isinstance(found, Kind):
        raise SpecError(f"kind {name!r}: KINDS[{kind!r}] of {mods[ext]} is a {type(found).__name__}, not a Kind")
    return found


_MODEL_KEYS = {"description", "choosers", "filter", "as", "link", "kind", "with"}


def extension_model(name: str) -> dict:
    """The definition of an extension's model named `<extension>.<model>`, with its
    kind written in full (<extension>.<kind>)."""
    ext, _, model = str(name).partition(".")
    if not ext or not model:
        raise SpecError(f"use {name!r}: write <extension>.<model>, for example activitysim.auto_ownership")
    folder = installed().get(ext)
    if folder is None:
        raise SpecError(f"use {name!r}: no installed extension {ext!r} (installed: {sorted(installed())})")
    path = folder / "models.yaml"
    models = (load_yaml(path.read_text()) or {}).get("models") or {} if path.exists() else {}
    if model not in models:
        raise SpecError(f"use {name!r}: extension {ext} has no model {model!r} (models: {sorted(models)})")
    body = models[model]
    where = f"{ext}/models.yaml: {model}"
    if not isinstance(body, dict) or "choosers" not in body:
        raise SpecError(f"{where}: needs a mapping with at least choosers:")
    unknown = set(body) - _MODEL_KEYS
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; use {sorted(_MODEL_KEYS)}")
    if "filter" in body and not isinstance(body["filter"], str):
        raise SpecError(f"{where}: filter: is an expression on the choosers, e.g. chooser.tour_category == 'atwork'")
    if "with" in body and ("kind" not in body or not isinstance(body["with"], dict)):
        raise SpecError(f"{where}: with: is a mapping of the kind's options, so it needs kind:")
    out = dict(body)
    if "kind" in out:
        if "." in str(out["kind"]):
            raise SpecError(f"{where}: kind: names one of this extension's kinds, without {ext}.")
        out["kind"] = f"{ext}.{out['kind']}"
    return out


def package_roots(project_root: str | Path, name: str) -> list[Path]:
    """The folders a package's files are looked up in, first match wins."""
    roots = []
    local = Path(project_root) / "packages" / name
    if local.is_dir():
        roots.append(local)
    ext = installed().get(name)
    if ext is not None:
        roots.append(ext)
    if not roots:
        raise SpecError(
            f"package {name!r}: no folder packages/{name} in the project and no installed "
            f"extension of that name (installed: {sorted(installed())})"
        )
    if not any((r / "package.yaml").exists() for r in roots):
        raise SpecError(f"package {name!r}: no package.yaml in {', '.join(str(r) for r in roots)}")
    return roots
