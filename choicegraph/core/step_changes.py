"""`steps:` in project.yaml: change one step of a package without copying its package.yaml.

    extends: activitysim/mtc
    steps:
      activitysim.school_location:                 # <package>.<step label>
        with: {shadow_pricing: null}               # null takes a setting out
      activitysim.trip_scheduling:
        with: {max_iterations: 50}                 # the other settings stay

A step is named by its package and its label, the name a saved run and `choicegraph graph` give it
(a model's spec file without .yaml, a python step's function, an extension step's name). The change
is merged into the step as package.yaml writes it, key by key and mapping by mapping: a value
replaces the step's, a mapping merges into the step's mapping, a list replaces the whole list, and
null deletes the key (JSON merge patch, RFC 7396). The step is then read as if package.yaml had said
so, with the same checks. A change can't say which step it is (`use:`, `python:`, `model:`) or move
it to another stage: that is a new step list, so a project writes its own package.yaml for it.

Along `extends:` each project's changes apply after its parent's (`combine`). A change that names
no step of the package is an error, which lint reports. A saved run's config/ keeps project.yaml
with its `steps:` and the package files unchanged, so the run reads the same steps when it opens.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable

from ..spec import SpecError

KEY = "steps"  # the project.yaml key
FIXED = ("use", "python", "model", "stage", "loop")  # what a change can't change: which step it is, and where


def merge(target: object, change: object) -> object:
    """`target` with `change` merged in, as JSON merge patch does: a mapping merges key by key, null deletes
    the key, anything else (a list, a number, a text) replaces."""
    if not isinstance(change, dict):
        return change
    out = dict(target) if isinstance(target, dict) else {}
    for key, value in change.items():
        if value is None:
            out.pop(key, None)
        else:
            out[key] = merge(out.get(key), value)
    return out


def combine(below: dict, above: dict) -> dict:
    """The changes of a parent (`below`) and of the project that extends it (`above`), as one change for each
    step, so that applying it is applying the parent's and then the project's."""
    out = dict(below)
    for name, change in above.items():
        out[name] = _compose(out[name], change) if name in out else change
    return out


def _compose(first: object, then: object) -> object:
    if not isinstance(first, dict) or not isinstance(then, dict):
        return then
    out = dict(first)
    for key, value in then.items():
        if value is not None and isinstance(out.get(key), dict) and isinstance(value, dict):
            out[key] = _compose(out[key], value)
        else:
            out[key] = value  # null stays null: it still deletes when the change is applied
    return out


def parse(raw: object, packages: Iterable[str], where: str = "project.yaml") -> dict[str, dict[str, dict]]:
    """`steps:` of project.yaml, checked: {package: {label: change}}."""
    if raw is None:
        return {}
    packages = list(packages)
    if not isinstance(raw, dict):
        raise SpecError(
            f"{where}: steps: maps <package>.<step> to what changes in that step, such as "
            f"activitysim.school_location: {{with: {{shadow_pricing: null}}}}"
        )
    out: dict[str, dict[str, dict]] = {}
    for name, change in raw.items():
        package, _, label = str(name).partition(".")
        here = f"{where}: steps: {name}"
        if not package or not label:
            raise SpecError(f"{here}: name the step as <package>.<step>, such as activitysim.school_location")
        if package not in packages:
            near = difflib.get_close_matches(package, packages, n=3)
            raise SpecError(
                f"{here}: {package!r} is not under packages:"
                + (f"; closest: {', '.join(near)}" if near else f"; packages: {', '.join(packages)}")
            )
        if not isinstance(change, dict) or not change:
            raise SpecError(f"{here}: give what changes as a mapping, such as {{with: {{max_iterations: 50}}}}")
        fixed = sorted(set(change) & set(FIXED))
        if fixed:
            raise SpecError(
                f"{here}: a change can't set {', '.join(fixed)}: it changes a step's settings, not which step it is "
                f"or its stage; for another step list, write the project's own packages/{package}/package.yaml"
            )
        out.setdefault(package, {})[label] = change
    return out


def apply(step: object, change: dict) -> object:
    """A step of package.yaml, as written (a mapping, or the bare text of a use: step), with `change` merged in."""
    if isinstance(step, str):
        step = {"use": step}
    return merge(step, change)


def unknown(package: str, left: Iterable[str], labels: list[str]) -> SpecError:
    """The error for changes that named no step of the package."""
    lines = []
    for label in left:
        near = difflib.get_close_matches(label, labels, n=3)
        lines.append(
            f"project.yaml: steps: {package}.{label}: package {package} has no step {label!r}"
            + (f"; closest: {', '.join(near)}" if near else f"; its steps: {', '.join(labels)}")
        )
    return SpecError("\n".join(lines))
