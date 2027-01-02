"""Finding packages: a project's own folder, or an installed extension.

An extension is a package (package.yaml, entities.yaml, models, python
steps) that ships inside an installed Python distribution. Each one is
registered under the entry point group ``choicegraph.packages``; the value
is an importable module whose folder holds the package:

    [project.entry-points."choicegraph.packages"]
    activitysim = "choicegraph.extensions.activitysim"

The extensions that ship with choicegraph need no entry point: they are found
in the package's own ``extensions`` folder, installed or not. An outside
extension is looked up in the same way once its entry point is installed.

A project names packages in project.yaml as before. For each name the
search path is:

    <project>/packages/<name>/     the project's own files (optional)
    <parent>/packages/<name>/      each project it extends, nearest first (core.settings.extends)
    the installed extension        (optional)

and every file is looked up in that order, so a project can replace any
file of a parent or an extension (a spec, its coefficients, the step list in
package.yaml) by putting a file with the same relative path in its own
folder. `check` and a run's first lines list every file a project replaces
(core.settings.extends.report). A name with none of them is an error.

Model kinds
-----------
An extension can also supply model kinds: library code that runs a model step
whose spec the project owns, for choices YAML alone cannot run (sampled
destination choice with size terms, choices that make rows). The extension
module lists them in ``KINDS``, each a ``Kind``::

    KINDS = {"location": Kind(run=location, plain=True, meets=meets)}

and a model's file names one as ``<extension>.<kind>``, at its top::

    kind: av.target_share
    with: {target: 0.1, constant: coef_av}   # the kind's own options, which its options() checks
    model: av_ownership

A kind's ``run(step, model, compiled)`` gets the step context, the parsed spec and
the compiled model, and returns the ChoiceResult that the project logs (and applies
``as:``, ``link:`` and ``then:`` to) like any model's.

A kind that chooses nothing (zone accessibility, say) writes its columns with
``step.attach`` and returns None; the step then logs nothing. It is declared with
``chooses=False``, and says which columns it writes, for check and the graph, with
``writes(model, options)``, which returns what a step lists under writes: (``["zones.access"]``).

Spec types
----------
An extension can also define a type of spec the core cannot run: a model whose
alternatives are made, not listed (a household's daily activity pattern). The module lists
the classes in ``SPEC_TYPES`` (see ``core.choices.models.ExtensionModel``)::

    SPEC_TYPES = {"joint": JointModel}

and a spec names one with ``type: <extension>.<type>``. Such a model runs through a model
kind, which the step names with ``kind:``.

Extension steps
---------------
An extension can also supply whole steps that need no spec: code with its own settings, as
road assignment has. The module lists them in ``STEPS``, each an ``ExtensionStep``::

    STEPS = {"assign": ExtensionStep(run=assign, options=..., reads=..., writes=...)}

and a package named after the extension lists one by name, with its settings under ``with:`` in
``models/<step>.yaml``; in another package the file names it, ``use: <extension>.<step>``, too::

    use: aequilibrae.assign
    with: {periods: {AM: 4}, links: {...}, classes: classes.yaml#classes}

`options(with, find, where)` checks the settings and loads the files they name (`find` looks a
file up in the package), `reads(options)` and `writes(options)` say what the step touches,
as a python step's reads: and writes: do, and `skims(options)` the skims it reads, as its skims: does. The step then runs as a python step. A step that writes
a file for each block's households gives `join` too (see ExtensionStep).

Extension models
----------------
An extension defines its models in ``models.yaml`` beside its package.yaml: what
each model is, who chooses, where the choice goes and which kind runs it::

    models:
      auto_ownership:
        description: Number of cars each household owns.
        choosers: households
        as: auto_ownership

A project's package named after the extension lists one by name and gives the spec, ``models/<model>.yaml``,
which the project owns::

    steps:
      long_term: [auto_ownership]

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

import copy
import functools
import importlib
import importlib.metadata
import importlib.util
import sys
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

from ..._closest_name import near
from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import at_file

if TYPE_CHECKING:
    from ..choices.models import ExtensionModel
    from .declarations import Declarations

GROUP = "choicegraph.packages"
_BUILTIN = Path(__file__).resolve().parents[2] / "extensions"


Touches = Callable[[Any, dict[str, Any]], list[str]]
Why = Callable[[Any, dict[str, Any]], str | None]


def never(model: Any, options: dict[str, Any]) -> None:
    """`Kind(meets=never)`: what one household chooses in the step depends on no other household's choice in it."""
    return


@dataclass(frozen=True)
class Kind:
    """A model kind: code that runs a model step whose spec the project owns.

    `run(step, model, compiled)` returns the ChoiceResult to log, or None for a kind
    that only writes columns (then `chooses` is False).

    `options(model, given, decl)` checks the step's settings and returns them complete, the kind's defaults filled in;
    everything else in the kind is given what it returns (`run` as `step.options`). `model` is the parsed spec, `given`
    the step's `with:` and, when the step finds shadow prices, how as `shadow_pricing`, and `decl` what the project
    declares (`decl.link("tours", "person")`). It raises SpecError for a setting the kind cannot take, in words that
    start at the setting ("with: takes ..."): check reports it, and a run stops with it before the step does anything.
    A kind without `options` takes no settings.

    `writes(model, options)` and `reads(model, options)` list what the kind touches besides its spec and its choice, as a
    python step's writes: and reads: do (`["trips", "tours.stops"]`: `trips` for new rows of it); check, the graph
    and key numbering use them. Check reports a column in `reads` that a setting names and no table has. `plain` says the
    kind makes one plain choice per chooser, so `cg.model` may compute utilities for it alone.

    `on_survey(step, model, observed)` is for a kind that chooses in rounds only because a choice settles what the next
    row reads (where a stop ends, the next one starts). A survey holds all of that, so each row is one plain choice and
    `choicegraph estimate` computes its utilities alone. The hook writes to the world what a row held before its choice,
    where the survey has the choice in its place; what it writes is undone after the model. observed: the columns of the
    choosers with what each took. `fills(model, options)` lists, as `writes` does, what the hook works out from what
    everybody took (whether a car was left for a tour): a survey need not hold it for this model and those after it.

    `together(step, model, compiled, observed)` is for a kind whose rows choose as one (a household's members): it
    yields, for a survey, the groups of each size with the combinations of what their members can take, as `Party`s, and
    those that cannot be fitted, as `LeftOut`s (choicegraph.extend); `choicegraph estimate` fits the first. observed: `key` and `observed`, what each row was seen to
    take in the column the step writes; None for a step with no `as:`, whose kind reads who was seen where from the
    survey's own rows. `group(model, decl)` names the table with a row for each group.

    `seen(step, model)` is for a kind that runs a plain model several times for each row, each time with other values in
    columns of the prepared row (a tour's vehicle, for each number of people in it). It returns, from a survey, a row for
    each choice that was seen: `key`, the chooser's; `observed`, the name of the alternative it took, null when that is
    not known; and the columns the kind sets. `choicegraph estimate` fits each as one plain choice. `seen_in(model,
    options)` names the columns of the choosers in which the survey may hold those choices.

    `call_inputs(call, shadow)` is for a plain kind that adds terms to the project's spec when it
    runs (shadow prices): it returns the extra keyword arguments `cg.model` binds the
    model with, `{"shadow": ShadowPrices}`, or {} for none. `shadow` is what the caller passed:
    "run" (the prices the run settled on), None (none) or the prices themselves. A kind with
    a hook has its utilities computed alone like a plain one.

    The next three let `cg.model` and `choicegraph explain` compute the utilities of a kind that is not plain. They
    work on a copy of the tables, which is dropped after. Each is only for what the kind needs:

    `before(step, model, compiled)` puts the tables back as the step found them, where the step itself changes what
    its model reads (a trip goes to the end of its leg until its stop is chosen), and returns the names of the columns
    it put back (`trips.destination`). Without `again`, the model is then one plain choice.

    `logged(model, options)` is for a kind that runs its model several times for each chooser: the names the choice log has
    them by, each with the columns of the prepared row that the kind sets for it (`{"vehicle_allocation_2": {"occup":
    2.0}}`). Each is then a model of its own to `cg.model`.

    `again(step, model, compiled, keys)` is for a choice that is no plain bind of the spec: it yields bound models that hold
    the choosers `keys` (None: all), and may hold others. A choice that is part of a larger one (a person's day, from the
    household's) is the chooser's own model `within` a `Larger` (choicegraph.extend), which adds what the rest of it
    says of each alternative.
    A spec that is no ChoiceModel gives as `member` the one that a chooser's own utilities come from.

    `meets(model, options)` says whether households meet inside the step (they share a target, a capacity or a
    price), so that a run in blocks (core.parallel.blocks) must run it on every household together: it returns the
    reason (a short text, "shadow pricing") or None. Every kind says it, with `meets=never`
    when they never do: a kind that left it out would run block by block, and choose wrongly if they did meet.
    `summed` says that `run` adds up what they meet over with `step.team`, so that several processes can run the step
    together, each on its share of the households; without it, or when the choosers have no households (firms), the
    step, and those before it, run in one process.

    `micro` says why the kind needs one choice for each chooser ("each stop starts where the one before ended"), or is a
    function of the model and the options that does ("" when it doesn't): a fractional run is refused before it starts.

    A plain kind that makes new rows from its choice (tours from a tour frequency) may say how, so that a calibration
    can work out a summary of those rows from the choice's probabilities: `made(model, options)` gives the table the
    rows go to, their link to the choosers, the columns the step gives them and a frame of the rows it can make
    (or None), and `remake(step, model, choosers, options, labels)` adds the rows the step makes for these chooser
    rows at these choices (as `run` logs them), random extras drawn as the run draws them, and returns their keys.

    `chooses_again(model, options)` is for a plain kind that has some of its choosers choose again once all have chosen:
    it says which ("the tours that find no car at home"), or None. The run then ends with other choices than the
    probabilities of its model give, so a calibration goes by what the run ends with.

    A kind whose choosers choose together (the members of a household) may give each chooser's own probabilities,
    so that a calibration can work out a summary of the choosers' own choices: `marginals(step, model, compiled)`
    returns (the choosers' keys, their probability of each alternative, the alternatives). Its compiled model then
    says which coefficients it reads: `coefficient_table`, `coefficients_path`, `models()` and `with_rows`."""

    run: Callable[..., Any]
    options: Callable[[Any, dict[str, Any], Declarations], dict[str, Any]] | None = None
    writes: Touches | None = None
    reads: Touches | None = None
    chooses: bool = True
    plain: bool = False
    on_survey: Callable[..., None] | None = None
    fills: Touches | None = None
    together: Callable[..., Any] | None = None
    group: Callable[..., str] | None = None
    seen: Callable[..., Any] | None = None
    seen_in: Callable[..., list[str]] | None = None
    call_inputs: Callable[..., dict[str, Any]] | None = None
    before: Callable[..., list[str]] | None = None
    logged: Callable[..., dict[str, dict[str, Any]]] | None = None
    again: Callable[..., Any] | None = None
    meets: Why | None = None
    summed: bool = False
    micro: str | Callable[[Any, dict[str, Any]], str] = ""
    made: Callable[..., tuple[str, str, set[str], Any]] | None = None
    remake: Callable[..., Any] | None = None
    chooses_again: Why | None = None
    marginals: Callable[..., tuple[Any, Any, list[str]]] | None = None

    def __post_init__(self) -> None:
        if self.meets is None:
            raise SpecError(
                f"kind {self._name!r}: say whether households meet inside the step, which a run in blocks must know: "
                "Kind(meets=never) when no household's choice depends on another's in it, or a function that returns "
                'why they meet ("shadow pricing")'
            )

    @property
    def _name(self) -> str:
        return str(getattr(self.run, "__name__", self.run))

    @property
    def called(self) -> bool:
        """Whether `cg.model` can compute the utilities of the kind's model alone."""
        return self.plain or any((self.before, self.logged, self.again))

    def _ask(self, hook: str, *given: Any) -> Any:
        """What the kind's function `hook` answers."""
        return ask(f"{hook}() of kind {self._name!r}", getattr(self, hook), *given)

    def settings(self, model: Any, given: dict[str, Any], decl: Declarations) -> dict[str, Any]:
        """The settings `given` to a step, checked and complete (`options`)."""
        if self.options is None:
            if given:
                raise SpecError(f"takes no with:; unknown: {', '.join(map(str, given))}")
            return {}
        found = self._ask("options", model, given, decl)
        if not isinstance(found, dict):
            raise SpecError(f"options() of kind {self._name!r} returned {found!r}; it returns the settings, a dict")
        return found

    def why_meet(self, model: Any, options: dict[str, Any]) -> str:
        """Why households meet inside the step with this model and these settings ("" when they do not)."""
        return self._said("meets", "the reason households meet", model, options)

    def who_again(self, model: Any, options: dict[str, Any]) -> str:
        """Which of the choosers choose again once all have, with this model and these settings ("" when none do)."""
        return self._said("chooses_again", "which choosers choose again", model, options) if self.chooses_again else ""

    def _said(self, hook: str, what: str, model: Any, options: dict[str, Any]) -> str:
        """The words that a function of the kind answers with, "" for None."""
        said = self._ask(hook, model, options)
        if said is not None and not isinstance(said, str):
            raise SpecError(f"{hook}() of kind {self._name!r} returned {said!r}; it returns {what}, or None")
        return said or ""

    def why_micro(self, model: Any, options: dict[str, Any]) -> str:
        """Why the kind needs one choice for each chooser with this model and these settings ("" when it doesn't)."""
        return self.micro if isinstance(self.micro, str) else str(self._ask("micro", model, options) or "")

    def touches(self, side: str, model: Any, options: dict[str, Any]) -> list[str]:
        """What the kind says it `reads`, `writes` or `fills` for this model and these settings, [] when it says nothing."""
        if getattr(self, side) is None:
            return []
        found = self._ask(side, model, options)
        if not isinstance(found, (list, tuple)) or not all(isinstance(name, str) for name in found):
            raise SpecError(
                f"{side}() of kind {self._name!r} returned {found!r}; it returns a list of names, as {side}: does "
                "(tours.stops)"
            )
        return list(found)


@dataclass(frozen=True)
class Library:
    """A Python package that a step needs and that does not come with its extension. When a run's step needs one that is
    not installed, check, the run and the app say so before the run, with the command (core.check.missing_files)."""

    module: str  # what the step imports: aequilibrae
    name: str  # as a message says it: AequilibraE
    requirement: str  # as pip takes it: choicegraph[aequilibrae]
    mac_first: str = ""  # a command that a Mac needs before it


@dataclass(frozen=True)
class ExtensionStep:
    """A step an extension ships: `run(step)` takes the step context. `options(with, find, where)`
    returns the step's checked settings, with the files they name loaded (`find(rel)` looks a
    file up in the package, None when it has none); `reads(options)` and `writes(options)` return
    what a python step lists under reads: and writes:, from those settings.

    A step that writes files (to `step.outputs`) for the households it runs on (the tables of a run) gives `join`: a
    run in blocks then runs the step in every block, on that block's households, and the combine phase calls
    `join(options, saves, folder, partitioned, package)` with the blocks' save folders in block order, the run's
    folder, the tables that blocks divide and the name of the package the step is in, so the blocks' files become the run's. `check(options, decl,
    known)` returns what check reports about the names in the settings (known(table): the columns the table has).
    `skims(options)` names the skims the step reads through `step.skims`, as a python step's skims: does.
    `meets(options)` says why households meet inside the step ("a mean of all vehicles"), or None, as a Kind's does: a
    run in blocks runs any other step once in each block, on that block's households alone. `summed` is a Kind's too.
    `runs_models`: it runs the models of other steps in a sandbox, those its with: names or any of them, which read
    columns that `reads` does not name.
    `micro` says why the step needs one choice for each chooser, so that a fractional run is refused before it starts.
    `rest` names the setting that models/<step>.yaml holds below the step's other settings (write_tables' tables).
    `libraries` are the Python packages it needs beside those of its extension (`Library`).
    An assignment says after a run which trips use a part of the network: `follows` is the table with its rows (links) and
    the output that it needs for this. `follow(step, measure, ids, period, demand)` gives, for each class of the matrices
    `demand` (its `matrices:` as the saved trips add up, that period alone) that is on the rows `ids`, a zones x zones
    array of how many times a trip uses them, and what to multiply trips by so that they come to `measure` (volume, load,
    boardings) of the run. `ways(step)` gives what finds the rows that trips go along, for the app's map: its `split(class, period, origin,
    destination)` lists the ways of those who go from the one zone to the other, the most used first, each as the keys of its rows and the
    share that took it. `volumes` is the output that says how many vehicles are on each link: link_id, period, volume, which a
    calibration sets beside traffic counts (core.tables.road_counts). Such a step names its periods in its setting `periods`."""

    run: Callable[[Any], None]
    options: Callable[[dict[str, Any], Callable[[str], Path | None], str], dict[str, Any]]
    reads: Callable[[dict[str, Any]], list[str]]
    writes: Callable[[dict[str, Any]], list[str]]
    description: str = ""
    join: Callable[..., None] | None = None
    check: Callable[..., list[str]] | None = None
    skims: Callable[[dict[str, Any]], list[str]] | None = None
    rest: str = ""
    meets: Callable[[dict[str, Any]], str | None] | None = None
    summed: bool = False
    runs_models: bool = False
    libraries: tuple[Library, ...] = ()
    micro: str = ""
    follows: tuple[str, str] = ("", "")
    follow: Callable[..., dict[str, tuple[Any, float]]] | None = None
    ways: Callable[[Any], Any] | None = None
    volumes: str = ""


def _entry_points() -> tuple[importlib.metadata.EntryPoint, ...]:
    return _entry_points_on(tuple(sys.path))


@functools.lru_cache(maxsize=4)
def _entry_points_on(path: tuple[str, ...]) -> tuple[importlib.metadata.EntryPoint, ...]:
    """Read once for each search path: finding them opens a file of every installed distribution, and a project asks for
    each of its steps."""
    return tuple(importlib.metadata.entry_points(group=GROUP))


def installed() -> dict[str, Path]:
    """name -> folder of every installed extension. None of them is imported here: one that no longer works must not stop
    a project that does not use it (`_module`)."""
    return dict(_installed(tuple(sys.path), _entry_points(), _BUILTIN))


@functools.lru_cache(maxsize=4)  # a project asks for each of its steps, several times
def _installed(
    path: tuple[str, ...], entry_points: tuple[importlib.metadata.EntryPoint, ...], builtin: Path
) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for ep in entry_points:
        if ep.name in found:
            continue
        try:
            spec = importlib.util.find_spec(ep.value.split(":")[0])
        except Exception:  # its parent package was imported to look, and may do anything
            spec = None
        if spec is not None and spec.origin is not None:
            found[ep.name] = Path(spec.origin).resolve().parent
    # the extensions that ship with choicegraph have no entry points
    if builtin.is_dir():
        for p in sorted(builtin.iterdir()):
            if (p / "package.yaml").exists() and p.name not in found:
                found[p.name] = p
    return found


def modules() -> dict[str, str]:
    """name -> importable module of every installed extension (entry points, then built-ins)."""
    return dict(_modules(_entry_points(), _BUILTIN))


@functools.lru_cache(maxsize=4)
def _modules(entry_points: tuple[importlib.metadata.EntryPoint, ...], builtin: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for ep in entry_points:
        found.setdefault(ep.name, ep.value.split(":")[0])
    if builtin.is_dir():
        for p in sorted(builtin.iterdir()):
            if (p / "__init__.py").exists() and p.name not in found:
                found[p.name] = f"choicegraph.extensions.{p.name}"
    return found


def starters() -> dict[str, Path]:
    """`extension/starter` -> project folder, for every starter of every installed extension."""
    return {
        f"{name}/{p.name}": p
        for name, path in installed().items()
        for p in sorted((path / "projects").glob("*"))
        if (p / "project.yaml").is_file()
    }


def _module(name: str) -> ModuleType:
    """The module of the installed extension `name`, which a project names."""
    module = modules()[name]
    try:
        return importlib.import_module(module)
    except Exception as exc:
        raise SpecError(f"extension {name!r}: cannot import {module!r}: {type(exc).__name__}: {exc}") from exc


def _extension_attr(what: str, name: str, attr: str, example: str) -> tuple[str, dict]:
    """The extension named in `<extension>.<name>` and the dict of its module's `attr`."""
    ext, _, part = str(name).partition(".")
    if not ext or not part:
        raise SpecError(f"{what} {name!r}: write <extension>.<{what}>, for example {example}")
    mods = modules()
    if ext not in mods:
        raise SpecError(f"{what} {name!r}: no installed extension {ext!r} (installed: {sorted(mods)})")
    return part, getattr(_module(ext), attr, {}) or {}


def ask(what: str, function: Callable[..., Any], *given: Any) -> Any:
    """What a function of an extension answers. One that fails is a spec error that says so (what: its name) and where: it
    is the extension's code, and may raise anything."""
    try:
        return function(*given)
    except SpecError:
        raise
    except Exception as exc:
        at = traceback.extract_tb(exc.__traceback__)[-1]
        place = f" ({Path(at.filename).name}:{at.lineno})" if exc.__traceback__ is not None else ""
        raise SpecError(f"{what} failed: {type(exc).__name__}: {exc}{place}") from exc


def find_kind(name: str) -> Kind:
    """The Kind of a model kind named `<extension>.<kind>`."""
    kind, kinds = _extension_attr("kind", name, "KINDS", "activitysim.location")
    if kind not in kinds:
        raise SpecError(
            f"kind {name!r}: extension {name.partition('.')[0]} has no kind {kind!r} (kinds: {sorted(kinds)})"
        )
    found = kinds[kind]
    if not isinstance(found, Kind):
        raise SpecError(
            f"kind {name!r}: KINDS[{kind!r}] of extension {name.partition('.')[0]} is a {type(found).__name__}, not a Kind"
        )
    return found


def kinds() -> list[str]:
    """`<extension>.<kind>` of every model kind of every installed extension."""
    return sorted(f"{ext}.{kind}" for ext in modules() for kind in getattr(_module(ext), "KINDS", None) or {})


def find_step(name: str) -> ExtensionStep | None:
    """The step named `<extension>.<step>` in an installed extension's STEPS, or None when the
    extension (or its STEPS) has no such name: the name may be one of its models."""
    ext, _, part = str(name).partition(".")
    if not part or ext not in modules():
        return None
    found = (getattr(_module(ext), "STEPS", None) or {}).get(part)
    if found is not None and not isinstance(found, ExtensionStep):
        raise SpecError(
            f"use {name!r}: STEPS[{part!r}] of extension {ext} is a {type(found).__name__}, not an ExtensionStep"
        )
    return found


def step_names(ext: str) -> list[str]:
    """The names of the steps an installed extension ships."""
    if ext not in modules():
        return []
    return sorted(getattr(_module(ext), "STEPS", None) or {})


def find_spec_type(name: str) -> type[ExtensionModel]:
    """The model class of a spec type named `<extension>.<type>` (`type:` in the spec)."""
    kind, types = _extension_attr("type", name, "SPEC_TYPES", "activitysim.joint")
    if kind not in types:
        raise SpecError(
            f"type {name!r}: extension {name.partition('.')[0]} has no spec type {kind!r} (types: {sorted(types)})"
        )
    return types[kind]


def spec_types(only: str | None = None) -> dict[str, type[ExtensionModel]]:
    """`<extension>.<type>` -> model class, of every installed extension that has spec types, or of one alone."""
    out: dict[str, type[ExtensionModel]] = {}
    for ext in modules():
        if only not in (None, ext):
            continue
        for kind, cls in (getattr(_module(ext), "SPEC_TYPES", None) or {}).items():
            out[f"{ext}.{kind}"] = cls
    return out


def offers(ext: str, name: str) -> bool:
    """Whether `ext` is an installed extension with a model or a step of this name."""
    folder = installed().get(ext)
    if folder is None:
        return False
    if find_step(f"{ext}.{name}") is not None:
        return True
    return name in _models_of(folder)


def _models_of(folder: Path) -> dict[str, Any]:
    """The models of an extension's models.yaml, parsed once for as long as the file stays as it is. Not to be changed."""
    path = folder / "models.yaml"
    if not path.exists():
        return {}
    stat = path.stat()
    return _models_in(path, (stat.st_mtime_ns, stat.st_size))


@functools.lru_cache(maxsize=32)
def _models_in(path: Path, stamp: tuple[int, int]) -> dict[str, Any]:
    with at_file(path):
        raw = read_yaml(path, kind="extension_models") or {}
        if unknown := [k for k in raw if k != "models"]:
            raise SpecError(
                f"unknown key {unknown[0]!r}{near(unknown[0], ['models'])}; it holds the models under models:"
            )
        return raw.get("models") or {}


_MODEL_KEYS = {"spec", "description", "choosers", "filter", "as", "link", "kind", "with"}


def extension_model(name: str) -> dict:
    """The definition of an extension's model named `<extension>.<model>`, with its
    kind written in full (<extension>.<kind>)."""
    ext, _, model = str(name).partition(".")
    if not ext or not model:
        raise SpecError(f"use {name!r}: write <extension>.<model>, for example activitysim.auto_ownership")
    folder = installed().get(ext)
    if folder is None:
        raise SpecError(f"use {name!r}: no installed extension {ext!r} (installed: {sorted(installed())})")
    models = _models_of(folder)
    if model not in models:
        raise SpecError(
            f"use {name!r}: extension {ext} has no model or step {model!r}"
            + near(model, [*models, *step_names(ext)], f" (models: {sorted(models)}, steps: {step_names(ext)})")
        )
    body = models[model]
    where = f"{ext}/models.yaml: {model}"
    unknown = set(body) - _MODEL_KEYS
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; use {sorted(_MODEL_KEYS)}")
    if "with" in body and "kind" not in body:
        raise SpecError(f"{where}: with: is a mapping of the kind's options, so it needs kind:")
    out = copy.deepcopy(body)
    if "kind" in out:
        if "." in str(out["kind"]):
            raise SpecError(f"{where}: kind: names one of this extension's kinds, without {ext}.")
        out["kind"] = f"{ext}.{out['kind']}"
    return out


def package_roots(project_folders: str | Path | Sequence[str | Path], name: str) -> list[Path]:
    """The folders a package's files are looked up in, first match wins: `packages/<name>` of
    the project, then of each parent it extends (core.settings.extends), then the installed extension."""
    folders = [project_folders] if isinstance(project_folders, (str, Path)) else list(project_folders)
    roots = [p for f in folders if (p := Path(f) / "packages" / name).is_dir()]
    ext = installed().get(name)
    if ext is not None:
        roots.append(ext)
    if not roots:
        moved = (
            f"; the mtc and sandag starters' region columns are now in the activitysim package "
            f"(packages/activitysim/entities.yaml): take {name!r} out of run:, and move a copy of your own "
            f"packages/{name}/entities.yaml to packages/activitysim/entities.yaml"
            if name in ("mtc", "sandag")
            else ""
        )
        known = {*installed(), *(p.name for f in folders for p in (Path(f) / "packages").glob("*/"))}
        raise SpecError(
            f"package {name!r}: no folder packages/{name} in the project or a project it extends, and no "
            f"installed extension of that name (installed: {sorted(installed())}){near(name, known)}{moved}"
        )
    if not any((r / "package.yaml").exists() for r in roots):
        raise SpecError(f"package {name!r}: no package.yaml in {', '.join(str(r) for r in roots)}")
    return roots
