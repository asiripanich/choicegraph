"""`steps:` in project.yaml: change, take out, move or add a step of a package without copying its package.yaml.

    extends: activitysim/mtc
    steps:
      trip_scheduling:
        with: {max_iterations: 50}                 # the other settings stay
      school_location: {shadow_pricing: null}      # null takes a setting out: no shadow prices
      free_parking: null                           # take the step out of the run
      cdap: {after: free_parking_choice}           # move it; also before:, first_in: <stage>
      joint_tour_frequency_composition:            # a step the package has a file for and does not list: added
        after: cdap
      activitysim.work_from_home:                  # any other step says which step it is
        use: activitysim.work_from_home
        after: workplace_location

A step is named by its label, the name package.yaml lists it by and a saved run and `choicegraph graph` give
it; where several packages have a step of that name, or none yet, it is `<package>.<step>`. A change is merged into the step's settings (models/<step>.yaml, or package.yaml
where it writes the step out), key by key and mapping by mapping: a value replaces the step's, a mapping merges
into the step's mapping, a list replaces the whole list, and null deletes the key (JSON merge patch, RFC 7396), which
the step must have. `chunk_mb: null` alone is a value: the step takes all its rows at once.
The step is then read as if its own file had said so, with the same checks, and a file name means what it means
there. `shadow_pricing:` changes how the spec's shadow prices are found (method:, max_iterations: and the rest);
nothing else of a spec changes here (copy the file into the project for that). One that names a `method:` starts from that
method's own defaults, whatever the spec or a parent says of another (`afresh`); one without changes single settings.

Where a step runs: `null` takes it out; `after:` or `before:` another step of the same package puts it
there, in that step's stage, and `first_in:` puts it first in a stage of the package. A step moves only
within its package (the order of packages and stages is run: in project.yaml). A name the package does not
list adds a step: one it has models/<name>.yaml or an extension's model for needs only its place; any other says
which step it is (`use:`, `python:` or `model:`, as package.yaml would) and where it goes. Moves and adds apply
in the order steps: writes them, after package.yaml's own order.
`stage:` and `loop:` stay package.yaml's and run:'s: a change can't set them, and a change can't say
which step an existing one is.

Along `extends:` each project's changes apply after its parent's (`combine`): a child's place replaces
the parent's, and a child's change of a step a parent took out brings it back. A change that names no
step of the package and adds none is an error, which check reports. A saved run's config/ keeps
project.yaml with its `steps:` and the package files unchanged, so the run reads the same steps when it
opens. A scenario's file has `steps:` too, for shadow_pricing: alone, which goes over the project's (core.settings.extends.over).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..._closest_name import closest, near
from ...errors import SpecError
from ...yaml_lines import key_lines, placed, shown
from .run_order import label_in

if TYPE_CHECKING:
    from .declarations import StepDecl

KEY = "steps"  # the project.yaml key
PRICES = "shadow_pricing"  # the setting of a step that says how its spec's shadow prices are found
FIXED = ("stage", "loop")  # what a change can't set: a stage and a loop are package.yaml's and run:'s
PLACES = ("after", "before", "first_in")  # where a moved or added step goes
KINDS = ("use", "python", "model", "od_matrices")  # which step it is: what a change adds a step with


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


def label_of(step: str) -> str:
    """A step as `steps:` names it, without its package."""
    return label_in(step) or step


def afresh(prices: object) -> bool:
    """Whether a `shadow_pricing:` names its method, and so replaces what is below it: the settings there were for another."""
    return isinstance(prices, dict) and prices.get("method") is not None


def combine(below: dict, above: dict) -> dict:
    """The changes of a parent (`below`) and of the project that extends it (`above`), as one change for each
    step, so that applying it is applying the parent's and then the project's."""
    out = dict(below)
    for name, change in above.items():
        first = out.get(name)
        if isinstance(first, dict) and isinstance(change, dict) and set(change) & set(PLACES):
            first = {k: v for k, v in first.items() if k not in PLACES}  # the child's place replaces the parent's
        out[name] = _compose(first, change) if name in out else change
    return out


def _compose(first: object, then: object) -> object:
    if not isinstance(first, dict) or not isinstance(then, dict):
        return then
    out = dict(first)
    for key, value in then.items():
        if key == PRICES and afresh(value):
            out[key] = value
        elif value is not None and isinstance(out.get(key), dict) and isinstance(value, dict):
            out[key] = _compose(out[key], value)
        else:
            out[key] = value  # null stays null: it still deletes when the change is applied
    return out


@dataclass
class Names:
    """The names a package's steps go by: those it lists, and whether it has another one ready."""

    listed: list[str]
    ready: Callable[[str], bool]


@dataclass(frozen=True)
class Place:
    """Where settings of a step are written: the file, such as a project.yaml, the line of the step in it, the keys it
    has there, and the settings it gives a value (`with`, `max_iterations`)."""

    file: str
    line: int | None
    keys: frozenset[str]
    gives: frozenset[tuple] = frozenset()

    def __str__(self) -> str:
        return f"{shown(self.file)}:{self.line}" if self.line else shown(self.file)


def places(file: Path, raw: dict, full: dict, below: dict[str, list[Place]]) -> dict[str, list[Place]]:
    """The places of `below`, a parent's, with those of the project that extends it: by the full name of a step, the
    nearest project first. raw: its `steps:`; full: the same with full names."""
    lines = key_lines(file.read_text(encoding="utf-8"))
    out = dict(below)
    for written, (name, change) in zip(raw, full.items()):
        keys = frozenset(change) if isinstance(change, dict) else frozenset()
        gives = frozenset(_paths(change, null=False)) if isinstance(change, dict) else frozenset()
        here = Place(str(file), lines.get((KEY, str(written))), keys, gives)
        out[name] = [here, *(below.get(name, []) if keys else [])]  # null drops what the parents change (combine)
    return out


def also(at: Sequence[Place]) -> str:
    """The end of a message about a step with settings in several places: it starts with the nearest, and this is the
    others."""
    others = " and ".join(str(place) for place in at[1:])
    return f" ({others} give{'s' if len(at) == 2 else ''} it settings too)" if others else ""


def _wrong(text: str, at: Sequence[Place], keys: Collection[str] = ()) -> SpecError:
    """The error for a change of a step, at the nearest project.yaml that has one of these keys for it."""
    here = next((place for place in at if place.keys & set(keys)), at[0] if at else None)
    return SpecError(text) if here is None else placed(SpecError(text), here.file, here.line)


def full_names(raw: dict, names: Callable[[], dict[str, Names]], where: str = "project.yaml") -> dict:
    """`steps:` with each step written as <package>.<step>. A name alone is the step of the one package that lists
    it, else of the one that has it ready. names(): the names of each package, asked for only when one is needed."""
    if all("." in str(name) for name in raw):
        return raw
    have = names()
    out: dict = {}
    for name, change in raw.items():
        label = str(name)
        if "." not in label:
            owners = [p for p, n in have.items() if label in n.listed] or [p for p, n in have.items() if n.ready(label)]
            if len(owners) > 1:
                raise SpecError(
                    f"{where}: steps: {label}: packages {' and '.join(owners)} both have a step {label!r}; "
                    f"write {' or '.join(f'{p}.{label}' for p in owners)}"
                )
            if not owners and len(have) > 1:
                raise SpecError(
                    f"{where}: steps: {label}: no package of run: has a step {label!r}"
                    + closest(label, [s for n in have.values() for s in n.listed])
                    + f"; to add one, write its package too, such as {next(iter(have))}.{label}"
                )
            label = f"{(owners or list(have))[0]}.{label}"
        if label in out:
            raise SpecError(f"{where}: steps: {label} is there twice; keep one")
        out[label] = change
    return out


def parse(
    raw: object, packages: Iterable[str], where: str = "project.yaml", written: Mapping[str, list[Place]] | None = None
) -> dict[str, dict[str, dict | None]]:
    """`steps:` of project.yaml, checked: {package: {label: change}}, a change None taking the step out. written: the
    places of each step's change (`places`), for the errors."""
    if raw is None:
        return {}
    packages = list(packages)
    if not isinstance(raw, dict):
        raise SpecError(
            f"{where}: steps: maps a step to what changes in it, such as school_location: {{shadow_pricing: null}}"
        )
    out: dict[str, dict[str, dict | None]] = {}
    for name, change in raw.items():
        try:
            package, label = _step_of(str(name), change, packages, f"{where}: steps: {name}")
        except SpecError as exc:
            keys = change if isinstance(change, dict) else ()
            raise _wrong(str(exc), (written or {}).get(str(name), []), keys) from None
        out.setdefault(package, {})[label] = change
    return out


def _step_of(name: str, change: object, packages: list[str], here: str) -> tuple[str, str]:
    """The package and the label of a step that `steps:` names, once its change is checked."""
    package, _, label = name.partition(".")
    if not package or not label:
        raise SpecError(f"{here}: name the step as <package>.<step>, such as activitysim.school_location")
    if package not in packages:
        raise SpecError(
            f"{here}: run: names no package {package!r}"
            + closest(package, packages, f"; packages: {', '.join(packages)}")
        )
    if change is not None:
        _check(change, package, here)
    return package, label


def _check(change: object, package: str, here: str) -> None:
    if not isinstance(change, dict) or not change:
        raise SpecError(
            f"{here}: give what changes as a mapping, such as {{with: {{max_iterations: 50}}}}, "
            f"or null to take the step out"
        )
    if isinstance(change.get("with"), dict) and "shadow_pricing" in change["with"]:
        raise SpecError(f"{here}: with: shadow_pricing: is the step's own shadow_pricing: now, beside with:, not in it")
    fixed = sorted(set(change) & set(FIXED))
    if fixed:
        raise SpecError(
            f"{here}: a change can't set {', '.join(fixed)}; to run the step somewhere else, give after:, before: "
            f"or first_in: (a step moves within its package; run: in project.yaml orders packages and stages)"
        )
    places = [k for k in PLACES if k in change]
    if len(places) > 1:
        raise SpecError(f"{here}: give one place, not {' and '.join(places)}")
    for key in places:
        ref = change[key]
        other, _, rest = str(ref).partition(".")
        what = "stage" if key == "first_in" else "step"
        if not isinstance(ref, str) or not ref or ref.endswith("."):
            raise SpecError(f"{here}: {key}: names a {what} of package {package}")
        if rest and other != package:
            raise SpecError(
                f"{here}: {key}: {ref} is in package {other}; a step moves only within its package ({package}); "
                f"run: in project.yaml orders the packages"
            )
    if set(change) & set(KINDS) and not places:
        raise SpecError(
            f"{here}: a step this adds needs a place: after: or before: another step, or first_in: a stage, "
            f"such as after: <step>"
        )


@dataclass
class Item:
    """A step of a package's list: its label, its stage, the step as written, and where it was written: the key
    for messages, the file and line of its settings, and the package's folder its file names start from."""

    label: str
    stage: str
    raw: object
    where: str
    file: str | None = None  # None: project.yaml, for a step that steps: writes out
    line: int | None = None
    folder: str = ""
    added: bool = False  # by steps:
    step: StepDecl | None = None  # the step as read; None: steps: writes it out, and the caller reads it


def arrange(
    package: str,
    items: list[Item],
    changes: dict[str, dict | None],
    named: Callable[[str], Item | None] = lambda label: None,
    written: Mapping[str, list[Place]] | None = None,
) -> tuple[list[Item], dict[str, dict]]:
    """package.yaml's steps (`items`, in order) with steps: taking out, moving and adding steps, in the order
    steps: writes them. `named(label)` is the step of that name that the package has ready and does not list, or
    None. Returns the new list (the caller reads a step that steps: writes out, and checks it goes by its label)
    and the settings still to merge into the other steps. Changes that name no step and add none raise `unknown`.
    written: the places of each step's change (`places`), for the errors."""
    items, written = list(items), written or {}
    settings: dict[str, dict] = {}
    left: list[str] = []
    for label, change in changes.items():
        here = f"project.yaml: steps: {package}.{label}"
        at = next((i for i, it in enumerate(items) if it.label == label), None)
        if change is None:
            if at is None:
                left.append(label)
            else:
                del items[at]
            continue
        adds = set(change) & set(KINDS)
        if at is not None and adds:
            raise _wrong(
                f"{here}: package {package} has a step {label!r} already, and a change can't say which step it is "
                f"({', '.join(sorted(adds))}); take it out with null and add yours under another label",
                written.get(label, []),
                KINDS,
            )
        rest = {k: v for k, v in change.items() if k not in PLACES}
        place = next(((k, change[k]) for k in PLACES if k in change), None)
        if at is not None:
            item: Item | None = items.pop(at) if place else items[at]
        elif adds:  # the step as written, without its place
            item = Item(label, "", _merged({}, rest), here, added=True)
        else:
            item = named(label) if place else None
        if item is None:
            left.append(label)
            continue
        if rest and not adds:
            settings[label] = rest
        if place is not None:
            key, ref = place
            target = str(ref).removeprefix(f"{package}.")  # a label may have a dot of its own: od_matrices.trips
            if key == "first_in":
                to = next((i for i, it in enumerate(items) if it.stage == target), None)
                if to is None:
                    stages = list(dict.fromkeys(it.stage for it in items))
                    raise _wrong(
                        f"{here}: first_in: package {package} has no stage {target!r}"
                        + closest(target, stages, f"; its stages: {', '.join(stages)}"),
                        written.get(label, []),
                        PLACES,
                    )
                item.stage = target
            else:
                anchor = next((i for i, it in enumerate(items) if it.label == target), None)
                if anchor is None:
                    raise _wrong(
                        f"{here}: {key}: package {package} has no step {target!r} here"
                        + closest(target, [it.label for it in items])
                        + " (steps: moves and adds steps in the order it writes them)",
                        written.get(label, []),
                        PLACES,
                    )
                item.stage = items[anchor].stage
                to = anchor + 1 if key == "after" else anchor
            items.insert(to, item)
    if left:
        raise unknown(package, left, [it.label for it in items], written)
    return items, settings


def for_estimation(
    items: list[Item], changes: dict[str, dict | None], read: Iterable[str]
) -> tuple[dict[str, dict | None], list[str]]:
    """The changes that fit a survey project (core.estimation), whose package.yaml lists few of the steps its parent's
    `steps:` changes, and the steps of `read` (those whose models are read) to add to the list. A change of a step that
    is not there, or that puts one beside a step that is not, is left out; a step of `read` keeps its settings and
    is never taken out."""
    read, listed = list(read), [it.label for it in items]
    there, stages = {*listed, *read}, {it.stage for it in items}
    out: dict[str, dict | None] = {}
    added: set[str] = set()
    for label, change in changes.items():
        if change is None:
            if label in listed and label not in read:
                out[label] = None
            continue
        adds = bool(set(change) & set(KINDS))
        refs = {k: str(change[k]).rpartition(".")[2] for k in PLACES if k in change}
        fits = all(ref in (stages if k == "first_in" else {*listed, *added}) for k, ref in refs.items())
        if not fits:
            change = {k: v for k, v in change.items() if k not in PLACES}
            if adds and label in read and listed:
                change["after"] = listed[-1]
        if change and (label in there or (fits and refs)) and (not adds or set(change) & set(PLACES)):
            out[label] = change
            if refs and fits or adds:
                added.add(label)
    return out, [label for label in read if label not in listed and label not in added]


def kind_of(change: dict | None) -> str:
    """What a change does to its step, for check and config: takes out, adds, places (moves it, or adds it by its
    name) or changes."""
    if change is None:
        return "takes out"
    if set(change) & set(KINDS):
        return "adds"
    if set(change) & set(PLACES):
        return "places"
    return "changes"


def apply(step: object, change: dict, where: str = "", at: Sequence[Place] = ()) -> dict:
    """A step of package.yaml, as written (a mapping, or the bare text of a use: step), with `change` merged in. A null
    for a setting that neither the step nor a parent's change (at) has is refused: it is misspelt, or does nothing."""
    if not isinstance(step, dict):
        step = {"use": step}
    out = _merged(step, change)
    given = {path for place in at for path in place.gives}
    for path in _paths(change, null=True):
        held: object = step
        for key in path:
            names = held if isinstance(held, dict) else {}
            held = names.get(key, _NOTHING)
        if held is _NOTHING and path not in given and path not in _paths(out, null=True):
            raise SpecError(
                f"{where}{': '.join(map(str, path))}: null takes a setting out, and the step has no {path[-1]}:"
                f"{near(str(path[-1]), names)}"
            )
    return out


_NOTHING = object()


def _merged(step: dict, change: dict) -> dict:
    """merge, but that `chunk_mb: null` is a value, as in local.yaml: the step takes all its rows at once."""
    whole = "chunk_mb" in change and change["chunk_mb"] is None
    return {**merge(step, change), **({"chunk_mb": None} if whole else {})}  # type: ignore[dict-item]


def null_paths(change: dict) -> list[tuple]:
    """What a change takes out with null, each as its keys from the top."""
    return list(_paths(change, null=True))


def _paths(change: dict, null: bool) -> Iterator[tuple]:
    """The settings a change takes out (null), or those it gives: ("with", "max_iterations")."""
    for key, value in change.items():
        if isinstance(value, dict):
            yield from ((key, *rest) for rest in _paths(value, null))
        if (value is None) == null:
            yield (key,)


def unknown(
    package: str, left: Iterable[str], labels: list[str], written: Mapping[str, list[Place]] | None = None
) -> SpecError:
    """The error for changes that named no step of the package, each at the project.yaml that has it."""
    errors = [
        _wrong(
            f"project.yaml: steps: {package}.{label}: package {package} has no step {label!r}"
            + closest(label, labels, f"; its steps: {', '.join(labels)}"),
            (written or {}).get(label, []),
        )
        for label in left
    ]
    if len(errors) == 1:
        return errors[0]
    out = SpecError("\n".join(map(str, errors)))
    if (file := getattr(errors[0], "file", None)) is not None:  # each line has its own place in front
        out.file, out.line = file, getattr(errors[0], "line", None)  # type: ignore[attr-defined]
    return out
