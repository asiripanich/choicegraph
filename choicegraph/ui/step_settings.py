"""The settings of a step as rows, each with a control for what it takes and a sentence on what it does (settings.row_of).

    settings_of(ws, loaded, package, step)  ->  {"groups": [{"title", "says", "rows"}], "tables", "fixed", "add", "goes_to"}
    set_row(ws, step, file, {"at", "value"})    one of them, set to what was typed or picked

A row's `at` names it: where it is written, and its key there.

    ("spec", "sample", "size")           the model's file, or the project's copy of it
    ("shadow_pricing", "method")         how the prices are found: steps: of project.yaml
    ("with", "max_iterations")           with: of the step, in its own file or in steps: of project.yaml
    ("step", "blocks")                   a setting that every step takes, in the same places

What a key takes and does is said by schema.py for the keys of a model and a step, and by words.yaml for `with:`, whose
keys belong to the kind of model or to the step. A setting that maps names to more settings is a table (step_description.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import schema
from .._yaml import SOLVE_KEYS, load_yaml
from ..benefit_units import UNITS
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import EditError, change, own_change
from ..core.packages.extensions import installed
from ..errors import SpecError
from .plain_names import plain_name, words_for
from .settings import GONE, row_of, text_of, typed, value_at

if TYPE_CHECKING:
    from ..core.packages.declarations import PackageDecl, StepDecl
    from .project_view import Workspace, _Loaded

PROJECT, STEPS, PRICES, WORTH = "project.yaml", "steps", "shadow_pricing", "benefits"
OPTION = "group_option"  # of a joint choice: what all choose at once
EXPECTED = "expected"  # the core's way to find shadow prices, and what holds there without a key
FOUND = {EXPECTED: {"name": "Expected demand", "says": "", "standard": {"max_iterations": 200, "damping": 1, "tolerance": 0.005}}}  # fmt: skip
FEW = 7  # a mapping of this many plain values or fewer is a row for each, a longer one a table
# keys of a spec that have a place of their own in the app: the other tabs of the step, and the groups below
ELSEWHERE = frozenset(
    "utilities utility interactions alternatives sets nests availability available attributes keys "
    "filter od probabilities group_option sample shadow_pricing sequence prepare benefits".split()
)
RARE = frozenset(  # what one hardly ever changes: behind "Show the others" until it is set
    "model unit alternatives_from files skim_sets coefficients labels logsum_inputs logsum_via logsums description "
    "group member member_alternatives member_model overflow_model".split()
)
NAMED = {  # what a key of a spec takes and does, where schema.py says it for editors and not for the page
    "model": ("Name", "What the choice log and the results call it."),
    "alternatives_from": ("Table of the alternatives", "Each of its rows is an alternative."),
    "files": ("Tables from files", "Files beside the model that its formulas read, {name: file}."),
    "skim_sets": ("Skims by alternative", "The skim that od[alt] and do[alt] read, {alternative: SKIM}."),
    "coefficients": ("File of the coefficients", "The CSV with the model's coefficients."),
    "chooser": ("Who chooses", "The table whose rows each choose, with a condition where only some of them do."),
    "not_imported": (
        "Not imported",
        "What the ActivitySim import could not convert. Take a name out once you have written it.",
    ),
    "labels": ("Names of the terms", "What explain calls them, {label: [the names it takes]}."),
}
KIND_WORDS = {"mnl": "Multinomial logit", "nested_logit": "Nested logit"}
BALANCE_WORDS = {"match": "Shares to match", "ceiling": "Room, not to pass"}
METHOD_WORDS = {"replacement": "One after another", "poisson": "Each by itself"}


@dataclass
class _Row:
    """One setting: where it is, what its key takes, and what the page shows."""

    at: tuple[str, ...]
    takes: dict
    json: dict
    below: Any = GONE  # what the project has it from
    standard: Any = GONE  # what holds where nobody says it


@dataclass
class _Group:
    title: str
    says: str
    rows: list[_Row]


@dataclass
class _Step:
    """A step with what its settings are read from."""

    ws: "Workspace"
    loaded: "_Loaded"
    package: str
    step: "StepDecl"
    pkg: "PackageDecl" = field(init=False)
    said: dict = field(init=False)  # the words for its with:

    def __post_init__(self) -> None:
        self.pkg = self.loaded.declarations.packages[self.package]
        self.said = {}
        kind, use = str(self.step.options.get("kind") or ""), str(self.step.options.get("use") or "")
        # a project of its own may use an extension's kind without extending a starter: the kind's words hold then too
        home = installed().get(kind.partition(".")[0])
        for words in (*([words_for([home])] if home else []), self.loaded.words):
            for name in (kind, use, use.rpartition(".")[2], self.step.label):
                self.said |= words.settings.get(name, {})

    @property
    def matrices(self) -> bool:
        return self.loaded.kind(self.step) == "matrices"

    @property
    def id(self) -> str:
        return f"{self.package}.{self.step.label}"

    def source(self, path: Path) -> str:
        """The project that a file is of, as a row says where its value comes from."""
        return "" if self.ws.owned(path) else self.ws._shown(path).partition(":")[0]


# ---------------------------------------------------------------------- the rows
def settings_of(ws: "Workspace", loaded: "_Loaded", package: str, step: "StepDecl") -> dict:
    """The settings of a step, as the page shows them."""
    if not step.file:
        return {"groups": [], "tables": [], "fixed": [], "add": False, "goes_to": None}
    s = _Step(ws, loaded, package, step)
    groups = _groups(s)
    tables, fixed, goes_to = _tables(s)
    return {
        "groups": [{"title": g.title, "says": g.says, "rows": [r.json for r in g.rows]} for g in groups],
        "tables": tables,
        "fixed": fixed,
        "add": not s.matrices and not (step.has_spec and "kind" not in step.options and "use" not in step.options),
        "goes_to": goes_to,
    }


def _groups(s: _Step) -> list[_Group]:
    out: list[_Group] = []
    if s.step.has_spec:
        raw = _held(Path(s.step.target))
        sample, prices = _sample(s), _shadow(s)
        out += [*([sample] if "sample" in raw else []), *([prices] if PRICES in raw else []), _rounds(s), *_with(s)]
        out += [*([] if "sample" in raw else [sample]), *([] if PRICES in raw else [prices])]
        model, own = _model(s), []
        for group in (_option_of_all(s), _worth(s)):
            if group.title == model.title:
                model.rows += group.rows
            else:
                own.append(group)
        out += [*own, model]
    else:
        out += _with(s)
    return [g for g in (*out, _step(s)) if g.rows]


def _row(s: _Step, at: tuple[str, ...], takes: dict, file: str, path: tuple, now: Any, below: Any, source: str, **more: Any) -> _Row:  # fmt: skip
    """now: what holds, below: what the project has it from; GONE where nobody says it. A `standard` in `more` is then
    what the key's absence means."""
    standard = more.pop("standard", takes.get("default", GONE))
    under, source = (standard, "") if below is GONE else (below, source)
    written = now if now is not GONE and now != below else GONE
    says = more.pop("says", takes.get("description", ""))
    if path[:2] == (STEPS, s.id):  # the page is of the step
        more = {"key": ".".join(map(str, path[2:])), **more}
    row = row_of(file, path, takes, written=written, below=under, source=source, says=_sentence(says), **more)
    if now is GONE and below is not GONE:  # the project takes out what it has it from
        row |= {"written": True, "value": None, "text": "", "from": "taken out here"}
    if row["written"]:
        row["rare"] = False
    return _Row(at, takes, row | {"at": list(at)}, below, standard)


def _sentence(text: str) -> str:
    said = str(text).strip()
    return said if not said else said[0].upper() + said[1:] + ("" if said[-1] in ".!?" else ".")


# ------------------------------------------------------------ of the model's file
@dataclass
class _Spec:
    path: Path
    raw: dict
    base: dict | None  # the starter's, where the project has a copy; None: it is the project's own
    takes: dict  # the schema of each key


def _spec(s: _Step) -> _Spec:
    from ..core.packages.extensions import spec_types
    from .project_coefficients import starter_of

    path = Path(s.step.target)
    raw = _held(path)
    owned = s.ws.owned(path)
    starter = starter_of(s.ws, s.pkg, path) if owned else path
    base = None if starter is None else raw if starter == path else _held(starter)
    kind = spec_types().get(str(raw.get("type")))
    body = kind.SCHEMA if kind else schema.ENTITY_SPEC if "chooser" in raw else schema.CHOICE_SPEC
    return _Spec(path, raw, base, body["properties"])


def _held(path: Path) -> dict:
    raw = load_yaml(plain(read(path)))
    return raw if isinstance(raw, dict) else {}


def _of_spec(s: _Step, spec: _Spec, path: tuple[str, ...], **more: Any) -> _Row:
    takes: dict = {"properties": spec.takes}
    for key in path:
        takes = (takes.get("properties") or {}).get(key, {})
    below = GONE if spec.base is None else value_at(spec.base, path)
    return _row(s, ("spec", *path), takes, s.ws._shown(spec.path), path, value_at(spec.raw, path), below, _starter(s, spec.path), **more)  # fmt: skip


def _starter(s: _Step, path: Path) -> str:
    """The project whose file the one at path is, or stands in for."""
    from .project_coefficients import starter_of

    found = starter_of(s.ws, s.pkg, path) if s.ws.owned(path) else path
    return s.source(found) if found else ""


def _many(s: _Step, table: str) -> str:
    """The rows of a table, in words."""
    said = s.loaded.words.names.get(table)
    return said[0].lower() + said[1:] if said else table.replace("_", " ")


def _one(s: _Step, table: str) -> str:
    """One row of a table: person, of persons."""
    said = _many(s, table)
    return re.sub(r"s(?= (of|to) |$)", "", said, count=1)


def _choices(takes: dict, words: dict[str, str]) -> dict:
    choices = [[v, words.get(str(v), plain_name(str(v)))] for v in takes["enum"]]
    return {"kind": "buttons" if len(choices) < 5 else "list", "choices": choices}


def _sample(s: _Step) -> _Group:
    """Which alternatives are sampled for each chooser, of a model that chooses among the rows of a table."""
    spec = _spec(s)
    table, unit = spec.raw.get("alternatives_from"), str(spec.raw.get("unit") or "")
    if "sample" not in spec.takes or not isinstance(table, str) or table not in s.loaded.declarations.entities:
        return _Group("", "", [])
    many, one = _many(s, table), _one(s, unit) if unit else "chooser"
    size = value_at(spec.raw, ("sample", "size"))
    theirs = GONE if spec.base is None else value_at(spec.base, ("sample", "size"))
    ways = {
        "kind": "ways",
        "way": "all" if size is GONE else "some",
        "choices": [["all", f"All {many}", None], ["some", "A sample", 30 if theirs is GONE else theirs]],
        "text": "" if size is GONE else str(size),
        **({} if size is GONE else {"box": {"kind": "number", "unit": many, "whole": True, "min": 1}}),
    }
    says = f"Drawn at random for each {one}, the likely ones more often. More is closer to all {many}, and slower."
    rows = [
        _of_spec(
            s, spec, ("sample", "size"), name=f"{many.capitalize()} sampled for each {one}", says=says, control=ways
        )
    ]
    if size is not GONE:
        coefficients = sorted(_coefficient_names(s, spec))
        takes = spec.takes["sample"]["properties"]
        rows += [
            _of_spec(
                s, spec, ("sample", "cap_at_available"), name="Fewer, where fewer are available",
                says=f"Where only a few {many} are available, it draws only that often. As ActivitySim.",
            ),
            _of_spec(
                s, spec, ("sample", "method"), control=_choices(takes["method"], METHOD_WORDS), standard="replacement",
                says="Each by itself: a {} stays in or out whatever else changes, so scenarios compare better.".format(_one(s, table)),
            ),
            _of_spec(
                s, spec, ("sample", "leave_out"),
                says="The draw does without the terms of these coefficients. They still count in the choice.", rare=True,
            ),
            _of_spec(s, spec, ("sample", "correction"), rare=True),
            _of_spec(
                s, spec, ("sample", "spec"), control={"kind": "list", "free": True, "choices": _models(s)}, rare=True,
                says="Another model that makes the draw, in place of this one without its logsums.",
            ),
        ]  # fmt: skip
        named = next(r for r in rows if r.at[-1] == "leave_out")
        _as_names(named, value_at(spec.raw, named.at[1:]), choices=coefficients)
    return _Group(f"Which {many}", "", rows)


def _as_names(row: _Row, value: Any, **more: Any) -> None:
    """The row with names to add and take out, for a key that takes one or a list of them."""
    below = row.standard if row.below is GONE else row.below
    row.json |= {
        "control": {"kind": "names", **more},
        "value": [str(v) for v in _listed(value)],
        "below": [str(v) for v in _listed(below)],
    }


def _listed(value: Any) -> list:
    return [] if value is GONE or value is None else [value] if isinstance(value, str) else list(value)


def _coefficient_names(s: _Step, spec: _Spec) -> set[str]:
    from .._yaml import with_names
    from ..spec_files import named_file

    name = with_names(spec.raw, spec.path).get("coefficients")
    if not isinstance(name, str):
        return set()
    path = named_file(spec.path, name, tuple(s.pkg.roots))
    lines = plain(read(path)).splitlines()[1:] if path.exists() else []
    return {n for line in lines if (n := line.split(",", 1)[0].strip()) and not n.startswith("#")}


def _models(s: _Step) -> list[str]:
    """The spec files of the package."""
    return sorted(
        {p.name for r in s.pkg.roots for p in (Path(r) / "models").glob("*.yaml") if p != Path(s.step.target)}
    )


def _rounds(s: _Step) -> _Group:
    """A sequence: choices one after another, and the time windows they fill."""
    spec = _spec(s)
    held = value_at(spec.raw, ("sequence",))
    if held is GONE:
        return _Group("", "", [])
    rows = []
    for key, takes in spec.takes["sequence"]["properties"].items():
        value = value_at(spec.raw, ("sequence", key))
        row = _of_spec(s, spec, ("sequence", key), rare=value is GONE)
        if takes.get("anyOf"):  # a name, or a list of names
            _as_names(row, value)
        rows.append(row)
    one = _one(s, str(spec.raw.get("unit") or "chooser"))
    if isinstance(held, dict) and "timetable" in held:
        return _Group("Time windows", f"Each {one} is scheduled around those before it.", rows)
    return _Group("One after another", f"Each {one} knows what was chosen before it.", rows)


def _shadow(s: _Step) -> _Group:
    """Shadow prices: what they fit, which the spec says, and how they are found, which steps: can change."""
    spec = _spec(s)
    destination = isinstance(spec.raw.get("alternatives_from"), str) and spec.raw["alternatives_from"] in s.loaded.declarations.entities  # fmt: skip
    if PRICES not in spec.takes or not (destination or PRICES in spec.raw or "chooser" in spec.raw):
        return _Group("", "", [])
    one = _one(s, str(spec.raw["alternatives_from"])) if destination else "alternative"
    many = _many(s, str(spec.raw.get("unit") or "choosers"))
    block = [
        _of_spec(s, spec, (PRICES, key), rare=key != "supply" and value_at(spec.raw, (PRICES, key)) is GONE)
        for key in spec.takes[PRICES]["properties"]
        if key not in SOLVE_KEYS
    ]
    for row in block:
        key = row.at[-1]
        if key == "supply":
            row.json |= {
                "name": f"{one.capitalize()} capacity",
                "says": f"A formula of what each has room for, such as {'dest' if destination else 'option'}.jobs.",
                "control": {"kind": "text", "wide": True, "empty": "a formula"},
                "text": " ".join(row.json["text"].split()),
            }
        elif key == "segment":
            row.json["control"] = {"kind": "text", "wide": True}
        elif key == "balance":
            row.json["control"] = _choices(row.takes, BALANCE_WORDS)
    title = "Shadow prices"
    if PRICES not in spec.raw:
        if "sequence" in spec.raw:  # one after another, by time or by number, not for a place among many
            return _Group("", "", [])
        block[0].json |= {"says": f"{block[0].json['says']} Give one to keep any from getting too many.", "rare": True}
        return _Group(title, "", block[:1])
    if not destination:  # the block alone makes it fit
        return _Group(title, f"No {one} gets more {many} than it has room for.", block)
    given, on_file, _ = s.ws._prices(s.loaded, s.package, s.step)
    now = s.step.options.get(PRICES)
    source = _starter(s, spec.path)
    switch = _row(
        s, (PRICES,), schema.BOOL, PROJECT, (STEPS, s.id, PRICES), bool(now), bool(given), source,
        name="Shadow pricing", key="", exact=True, says=f"No {one} gets more {many} than it has room for: the step repeats until they fit.",
        control={"kind": "switch", "on": "On", "off": "Off"},
    )  # fmt: skip
    if not now:
        return _Group(title, "", [switch, *block])
    ways = _ways_to_find(s)
    method = str(now.get("method") or EXPECTED)
    how = [
        _row(
            s, (PRICES, "method"), schema._SOLVE["method"], PROJECT, (STEPS, s.id, PRICES, "method"), method,
            (given or {}).get("method", GONE), source, says=ways.get(method, {}).get("says") or "The prices are worked out from the probabilities alone, before anyone chooses.",
            control={"kind": "buttons", "choices": [[m, w["name"]] for m, w in ways.items()]},
        )
    ]  # fmt: skip
    standard = ways.get(method, {}).get("standard") or {}
    theirs = given if given and str(given.get("method") or EXPECTED) == method else {}  # settings are of one method
    for key in dict.fromkeys([*standard, *(k for k in now if k != "method")]):
        below = theirs.get(key, GONE)
        how.append(
            _row(
                s, (PRICES, key), schema._SOLVE.get(key, {}), PROJECT, (STEPS, s.id, PRICES, key), now.get(key, GONE), below, source,
                standard=GONE if standard.get(key) is None else standard[key],
                rare=key not in now and key not in ("max_iterations", "tolerance", "percent_tolerance"),
            )
        )  # fmt: skip
        if "percent" in key or key == "fail_threshold":
            how[-1].json["control"] = {"kind": "number", "unit": "%"}
    return _Group(title, "", [switch, *block, *how])


def price_ways(ws: "Workspace", loaded: "_Loaded", package: str, step: "StepDecl") -> dict[str, dict]:
    """The methods that a scenario can pick for a step's shadow prices, {name, says, standard} each; {} for a step with
    none, as one that chooses no place among many or whose spec has no shadow_pricing: block."""
    if not step.has_spec or PRICES not in _held(Path(step.target)):
        return {}
    s = _Step(ws, loaded, package, step)
    of = _spec(s).raw.get("alternatives_from")
    return _ways_to_find(s) if isinstance(of, str) and of in loaded.declarations.entities else {}


def _ways_to_find(s: _Step) -> dict[str, dict]:
    """The methods that the step's kind has for shadow prices, the core's first: {name, says, standard}."""
    theirs = s.said.get(PRICES)
    return {**FOUND, **(theirs if isinstance(theirs, dict) else {})}


def _model(s: _Step) -> _Group:
    """What else the model's file says: the keys that no other part of the page has."""
    spec = _spec(s)
    rows = []
    for key, takes in spec.takes.items():
        if key in ELSEWHERE:
            continue
        value = value_at(spec.raw, (key,))
        if key == "type" and len(takes.get("enum") or ()) == 1:
            continue
        if key == "logsums" and isinstance(value, dict) and value:
            rows += [
                _of_spec(
                    s, spec, (key, str(k)), name=f"Logsum of {plain_name(str(k)).lower()}", key=f"{key}.{k}",
                    says=f"The model that logsum.{k} in the formulas is of.",
                    control={"kind": "list", "free": True, "choices": _models(s)},
                )
                for k in value
            ]  # fmt: skip
            continue
        if key in ("alternatives_from", "not_imported") and value is GONE:
            continue
        name, says = NAMED.get(key, (None, None))
        standard: dict[str, Any] = {"standard": {"type": "mnl", "allow_zero_probs": False}.get(key, GONE)}
        row = _of_spec(s, spec, (key,), rare=key in RARE and (value is GONE or key != "logsums"), **standard)
        row.json |= {k: v for k, v in (("name", name), ("says", says)) if v}
        if key == "type":
            row.json |= {"control": _choices(takes, KIND_WORDS)}
            row.json["says"] = (
                "In a nested logit, alternatives in one nest compete more with each other. The Nests tab has them."
            )
        elif key == "allow_zero_probs":
            row.json |= {
                "control": {"kind": "switch", "on": "Those make no choice", "off": "The run stops"},
            }
            row.json["says"] = "What happens to one with no alternative available."
        elif key == "reasons":
            row.json |= _reasons(value)
        elif key == "unit" or key == "alternatives_from" and isinstance(value, str):
            row.json["control"] = {"kind": "list", "free": True, "choices": sorted(s.loaded.declarations.entities)}
        elif key == "member_alternatives" or key == "not_imported":
            _as_names(row, value)
        elif key == "coefficients":
            row.json["control"] = {"kind": "text", "empty": f"{Path(s.step.target).stem}.csv"}
        rows.append(row)
    for key in ("python", "adds"):
        if "prepare" in spec.takes and value_at(spec.raw, ("prepare", key)) is not GONE:
            says = {"python": "module.function, which makes columns before the step runs.", "adds": "The columns that it makes."}[key]  # fmt: skip
            row = _of_spec(s, spec, ("prepare", key), says=says, name={"python": "Your code before it", "adds": "What that adds"}[key])  # fmt: skip
            if key == "adds":
                _as_names(row, value_at(spec.raw, ("prepare", key)))
            rows.append(row)
    if value_at(spec.raw, ("probabilities", "match")) is not GONE:
        path = ("probabilities", "between")
        rows.append(
            _of_spec(
                s, spec, path, name="Rows that hold for a range", rare=value_at(spec.raw, path) is GONE,
                says="A row of the table of shares holds from one of these columns to the other.",
                control={"kind": "yaml", "empty": "{start: [start_from, start_to]}"},
            )
        )  # fmt: skip
    return _Group("The model", "", rows)


def _option_of_all(s: _Step) -> _Group:
    """What a household chooses at once beside what each of its members does: a tour together."""
    spec = _spec(s)
    takes = (spec.takes.get(OPTION) or {}).get("properties")
    if not takes:
        return _Group("", "", [])
    given = value_at(spec.raw, (OPTION,)) is not GONE
    controls = {
        "member_model": {"kind": "list", "free": True, "choices": _models(s)},
        "terms": {"kind": "yaml", "empty": "[{when: \"n('M') == 0\", coef: name}]"},
    }
    if not given:  # its name alone is no option, so it is given whole
        whole = {"kind": "yaml", "empty": "{label: J, requires: n('M') >= 2, member_model: joint_tour.yaml}"}
        return _Group("The model", "", [_of_spec(s, spec, (OPTION,), rare=True, control=whole)])
    rows = [
        _of_spec(s, spec, (OPTION, key), **({"control": controls[key]} if key in controls else {})) for key in takes
    ]
    return _Group("A choice of all together", "Beside what each one does.", rows)


def _worth(s: _Step) -> _Group:
    """What a dollar and a minute are worth to the choosers, of which Results makes who gains. Only a model that says it has a
    group of it; in another it is one of the rarer rows of the model."""
    spec = _spec(s)
    if WORTH not in spec.takes:
        return _Group("", "", [])
    if value_at(spec.raw, (WORTH,)) is GONE:  # it is added whole, as half of it says nothing
        says = "What a dollar and a minute are to a chooser, such as {minutes: -p.b_time, check: {minutes: {TIME: 1}}}. Results then says who gains from a scenario."
        return _Group("The model", "", [_of_spec(s, spec, (WORTH,), says=says, rare=True, control={"kind": "yaml", "empty": "not said"})])  # fmt: skip
    rows = []
    for key in spec.takes[WORTH]["properties"]:
        for unit in UNITS if key == "check" else ("",):
            path = (WORTH, key, unit) if unit else (WORTH, key)
            row = _of_spec(s, spec, path, rare=value_at(spec.raw, path) is GONE)
            if unit:
                row.json |= {
                    "name": f"Skims to check the {'dollar' if unit == 'money' else 'minute'} with",
                    "says": f"How {'many dollars' if unit == 'money' else 'many minutes'} one of the skim is, such as "
                    f"{'{TOLL: 0.01} for cents' if unit == 'money' else '{TIME: 1}'}.",
                }
            if unit or key in UNITS:
                row.json["control"] = {"kind": "yaml"}
            rows.append(row)
    return _Group("Who gains", "What a dollar and a minute are worth to a chooser. Results makes of it who gains from a scenario.", rows)  # fmt: skip


def _reasons(value: Any) -> dict:
    """Whose reasons the choice log keeps, as a control: one of a few words, a share, or a list of households."""
    share = isinstance(value, str) and value.strip().endswith("%")
    if value is GONE:
        way, text, box = "run", "", None
    elif share:
        way, text, box = "share", value.strip()[:-1].strip(), {"kind": "number", "unit": "%", "wrap": ["", "%"]}
    elif isinstance(value, dict):
        from ..core.editing.step_edits import flow

        way, text, box = "these", flow(value), {"kind": "yaml"}
    else:
        way, text, box = "all" if value in ("all", True) else "none", "", None
    choices = [
        ["run", "As the run", None], ["none", "None", "none"], ["all", "Everyone", "all"], ["share", "A share", "1%"],
        ["these", "These", None, {"kind": "yaml", "empty": "{households: [12, 15]}"}],
    ]  # fmt: skip
    return {
        "says": "Only for the few models that Explain can't work out again: which people's reasons a run keeps. More take more room.",
        "control": {"kind": "ways", "way": way, "choices": choices, "text": text, **({"box": box} if box else {})},
    }


# ------------------------------------------------------------ with: of the step
def _with(s: _Step) -> list[_Group]:
    """The step's own settings. A setting that maps names to plain values is a group of its own; one that maps them to
    more is a table (_tables)."""
    if s.matrices:
        return []
    written, given, file, path = _with_places(s)
    said = s.said
    filled = {} if s.step.has_spec else dict(s.step.options.get("with") or {})  # what the extension fills in
    rest = _rest_of(s)
    own = _Group("Its own settings", "", [])
    out = [own]
    names = [k for k in dict.fromkeys([*given, *written, *filled]) if k != rest]
    names += [k for k, w in said.items() if k not in names and _offered(w) and _takes_it(s, k)]
    for key in names:
        now, below = written.get(key, GONE), given.get(key, GONE)
        value = now if now is not GONE else below if below is not GONE else filled.get(key, GONE)
        if _is_table(value):
            continue
        if isinstance(value, dict) and value:
            word = _words_of(said, key)
            group = _Group(word["name"], word["says"], [])
            more = [k.removeprefix(f"{key}.") for k, w in said.items() if k.startswith(f"{key}.") and _offered(w)]
            for inner, v in {**value, **{k: GONE for k in more if k not in value}}.items():
                at = (key, str(inner))
                under = value_at(below, (str(inner),)) if isinstance(below, dict) else GONE
                there = value_at(now, (str(inner),)) if isinstance(now, dict) else GONE
                group.rows.append(_of_with(s, at, there, under, v, file(key), path(key, inner)))
            out.append(group)
        else:
            own.rows.append(_of_with(s, (key,), now, below, filled.get(key, GONE), file(key), path(key)))
    return out


def _offered(word: Any) -> bool:
    """Whether words.yaml says enough of a setting to show it where nobody gives it."""
    if not isinstance(word, dict):
        return False
    return "standard" in word and not isinstance(word["standard"], dict) or "takes" in word


def _takes_it(s: _Step, key: str) -> bool:
    """Whether a setting that nobody gives is one of the step itself, and not of a mapping in it (pnr.modes), nor one
    that the extension sets."""
    fixed = s.step.options.get("with") or {}
    return "." not in key and (key not in fixed or not s.step.has_spec)


def _with_places(s: _Step) -> tuple[dict, dict, Any, Any]:
    """(with: as the project has it, as it has it from its starter, the file of a key, the path of a key there)."""
    from .project_coefficients import starter_of

    written, given, own = s.ws._with(s.loaded, s.package, s.step)
    mine = s.ws._own_file(s.loaded, s.package, s.step)
    if mine is not None and not mine[1]:  # in the step's own file: next to the starter's of that name
        starter = starter_of(s.ws, s.pkg, mine[0])
        given = (_held(starter).get("with") or {}) if starter else {}
    elif mine is not None:
        given = {}
    here = own.get("with") or {}

    def file(key: str) -> str:
        return PROJECT if mine is None or key in here else s.ws._shown(mine[0])

    def path(*at: str) -> tuple:
        if mine is None or at[0] in here:
            return (STEPS, s.id, "with", *at)
        return ("with", *at) if not mine[1] else (*mine[1], "with", *at)

    return written, given, file, path


def _of_with(s: _Step, at: tuple[str, ...], now: Any, below: Any, filled: Any, file: str, path: tuple) -> _Row:
    word = _words_of(s.said, *at)
    alone = now is GONE and below is GONE  # else what the step is run with is what they say
    standard = filled if alone and filled is not GONE else word.get("standard", GONE)
    value = next((v for v in (now, below, standard) if v is not GONE), GONE)
    takes = _taken(value, word)
    source = _starter(s, Path(str(s.step.file))) if below is not GONE else ""
    row = _row(s, ("with", *at), takes, file, path, now, below, source, name=word["name"], says=word["says"], standard=standard, key=".".join(at))  # fmt: skip
    row.json["control"] |= {k: word[k] for k in ("unit", "empty") if word.get(k)}
    if "choices" in word:
        row.json["control"] = {"kind": "buttons", "choices": [[c, str(c)] for c in word["choices"]]}
    elif takes.get("type") == "array":
        _as_names(row, value)
    if "of" in word and row.json["control"]["kind"] in ("text", "names"):
        columns = _columns(s, word["of"])
        kind = {"kind": "list", "free": True} if row.json["control"]["kind"] == "text" else {"kind": "names"}
        row.json["control"] = {**kind, "choices": columns}
    return row


def _words_of(said: dict, *at: str) -> dict:
    """What words.yaml says of a setting; of one in a mapping, under both names (pnr.modes) or its own."""
    key = at[-1]
    word = said.get(".".join(at), said.get(key))
    word = dict(word) if isinstance(word, dict) and not isinstance(word.get("standard"), dict) else {"says": word or ""}
    return {"name": plain_name(key) if key.isidentifier() else key, "says": "", **word}


_BY_WORD: dict[str, dict] = {
    "text": schema.STR,
    "number": schema.NUM,
    "names": {"type": "array", "items": schema.STR},
    "yes or no": schema.BOOL,
}


def _taken(value: Any, word: dict) -> dict[str, Any]:
    """The schema of a setting, from its words, else from what it is."""
    if "takes" in word:
        return _BY_WORD[word["takes"]]
    if isinstance(value, bool):
        return schema.BOOL
    if isinstance(value, (int, float)):
        return schema.NUM
    if isinstance(value, str):
        return schema.STR
    if isinstance(value, list) and value and not any(isinstance(v, (list, dict)) for v in value):
        numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
        return {"type": "array", "items": schema.NUM if numbers else schema.STR}
    return {}


def _columns(s: _Step, table: str) -> list[str]:
    entity = s.loaded.declarations.entities.get(table)
    return sorted({*entity.columns, *entity.derived}) if entity else []


def _is_table(value: Any) -> bool:
    """Whether a setting is a table of its own: a mapping of mappings, one with a name and a number in a cell, or a long
    one."""
    if not isinstance(value, dict) or not value:
        return False
    inner = list(value.values())
    return len(inner) > FEW or any(isinstance(v, dict) or _pair(v) for v in inner)


def _pair(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and isinstance(value[1], (int, float)) and isinstance(value[0], str)  # fmt: skip


def _rest_of(s: _Step) -> str:
    """The setting that the rest of the step's own file is (write_tables' tables); "" for none."""
    from ..core.packages.extensions import find_step

    found = find_step(s.step.options["use"]) if "use" in s.step.options else None
    return found.rest if found is not None and s.step.folder else ""


def _tables(s: _Step) -> tuple[list[dict], list[dict], str]:
    """(the settings that are tables, those that the extension sets for its model, the file that a change goes to)."""
    from .project_coefficients import starter_of
    from .step_description import file_tables, groups_of, matrix_groups

    step = s.step
    file = Path(str(step.file))
    raw, base, rest = {}, None, _rest_of(s)
    if s.matrices or rest:
        raw = _held(file)
        starter = starter_of(s.ws, s.pkg, file) if s.ws.owned(file) else None
        base = _held(starter) if starter else None
    if s.matrices:
        shown = s.ws._shown(file)
        return (matrix_groups(raw, s.said, shown, base) if step.folder else []), [], shown
    written, given, place, _ = _with_places(s)
    mine = s.ws._own_file(s.loaded, s.package, step)
    goes_to = s.ws._shown(mine[0]) if mine else PROJECT
    filled = step.options.get("with") or {}
    rows = [
        {"key": k, "now": written.get(k, given.get(k)), "starter": given.get(k, written.get(k)), "filled": False}
        for k in dict.fromkeys([*given, *written])
        if k != rest and _is_table(written.get(k, given.get(k)))
    ]
    others = [k for k in filled if k not in written and k not in given]
    if not step.has_spec:
        rows += [{"key": k, "now": filled[k], "starter": filled[k], "filled": True} for k in others if _is_table(filled[k])]  # fmt: skip
    tables = groups_of(rows, s.said, goes_to)
    if rest and rest in written:
        tables += file_tables(raw, s.ws._shown(file), base)
    fixed = [{"key": k, "now": filled[k], "starter": filled[k], "filled": True, "fixed": True} for k in others]
    return tables, groups_of(fixed, s.said, goes_to) if step.has_spec else [], goes_to


# ------------------------------------------------------------ what every step takes
def _step(s: _Step) -> _Group:
    from ..core.packages.extensions import kinds

    step = s.step
    rows = [] if s.matrices and not step.folder else _blocks(s)
    use, plain_model = step.options.get("use"), step.has_spec and not step.options.get("use")
    if step.has_spec:
        rows.append(_memory(s))
    keys = [("as", True), ("link", True), ("then", True), ("kind", True)] if plain_model else []
    if not s.matrices:
        if not step.has_spec and not use:
            keys = [("python", False)] if _its(s, "python") is not GONE else []
            keys += [("reads", False), ("writes", False), ("skims", False)]
        elif plain_model and "then" in step.options:
            keys += [("reads", True), ("writes", True)]
        # a step that takes them from another; the project's own file of a model is not one that it takes
        its_own = _step_place(s, "spec") == (Path(s.step.target), ("spec",))
        others = [key for key in ("spec", "like") if _its(s, key) is not GONE]
        keys += [(key, True) for key in others if key != "spec" or not its_own]
        for key, rare in keys:
            takes = schema.STEP_SETTINGS[key]
            row = _of_step(s, key, takes, rare=rare and key not in step.options)
            if key in ("reads", "writes", "skims"):
                _as_names(row, step.options.get(key, []))
            elif key == "as":
                row.json["control"] = _column_of(s, step.options.get("as"))
            elif key == "kind":
                row.json["control"] = {"kind": "list", "free": True, "choices": kinds()}
            rows.append(row)
        said = "" if _its(s, "description") is not GONE else str(step.options.get("description") or "")
        rows.append(
            _of_step(
                s, "description", schema.STEP_SETTINGS["description"], says="Shown at the top of this page and in the graph.",
                **({"standard": " ".join(said.split())} if said else {}), control={"kind": "text", "wide": True, "empty": "in a sentence"},
            )
        )  # fmt: skip
    return _Group("The step", "", rows)


def _column_of(s: _Step, now: Any) -> dict:
    """as: of a step, as a control: a column of the step's name, one of another name, or true for one of the options."""
    way = "own" if now is None else "flag" if isinstance(now, dict) else "name"
    label = s.step.label
    choices = [
        ["own", f"{label}", None],
        ["name", "Another name", None, {"kind": "text", "empty": "a name"}],
        ["flag", "Yes or no", None, {"kind": "yaml", "empty": "{column: option}"}],
    ]
    box = {"box": {"kind": "yaml" if way == "flag" else "text"}} if way != "own" else {}
    return {"kind": "ways", "way": way, "choices": choices, "text": text_of(now) if way != "own" else "", **box}  # fmt: skip


def _its(s: _Step, key: str) -> Any:
    """What the files say of a key of the step, with steps: of every project on top; GONE for nothing."""
    return _step_values(s, key)[0]


def starter_value(ws: "Workspace", loaded: "_Loaded", package: str, step: "StepDecl", key: str) -> Any:
    """What the project has a key of a step from, before its own steps: changes it; GONE where nobody says it."""
    theirs = ws._parent_changes(loaded, package).get(step.label) or {}
    return _over(ws._item(loaded, package, step).get(key, GONE), theirs, key)


def _over(below: Any, changed: dict, key: str) -> Any:
    if key not in changed:
        return below
    return changed[key] if changed[key] is not None or key == "chunk_mb" else GONE


def _step_values(s: _Step, key: str) -> tuple[Any, Any]:
    """(what holds of a key of the step, what the project has it from)."""
    from .project_coefficients import starter_of

    mine = s.loaded.decl.step_changes.get(s.package, {}).get(s.step.label) or {}
    now = _over(s.ws._item(s.loaded, s.package, s.step).get(key, GONE), mine, key)
    own = s.ws._own_file(s.loaded, s.package, s.step)
    if own is None:
        return now, starter_value(s.ws, s.loaded, s.package, s.step, key)
    starter = starter_of(s.ws, s.pkg, own[0]) if not own[1] else None
    return now, _held(starter).get(key, GONE) if starter else GONE


def _step_place(s: _Step, key: str) -> tuple[Path, tuple] | None:
    """(the project's own file that says a key of the step, its path there); None: steps: of project.yaml."""
    mine = s.ws._own_file(s.loaded, s.package, s.step)
    if mine is None or key in (s.ws._own_changes(s.loaded).get(s.id) or {}):
        return None
    file, at = mine
    if at and not isinstance(value_at(_held(file), at), dict):  # `- activitysim.cdap`, which has no keys
        return None
    return file, (*at, key)


def _of_step(s: _Step, key: str, takes: dict, **more: Any) -> _Row:
    now, below = _step_values(s, key)
    place = _step_place(s, key)
    file, path = (PROJECT, (STEPS, s.id, key)) if place is None else (s.ws._shown(place[0]), place[1])
    return _row(s, ("step", key), takes, file, path, now, below, _starter(s, Path(str(s.step.file))), **more)


def _blocks(s: _Step) -> list[_Row]:
    now, _ = _step_values(s, "blocks")
    why = _why_together(s)
    says = "For a run that is cut into blocks of households."
    if why and now is GONE:
        control: dict = {"kind": "said", "text": "All households together"}
        says += f" This step takes them together by itself: {why}."
    else:
        way = "run" if now is GONE else "one" if now == 1 else "own"
        control = {
            "kind": "ways",
            "way": way,
            "choices": [["run", "As the run", None], ["one", "All together", 1], ["own", "Its own", 4]],
            "text": "" if now is GONE else str(now),
            **({"box": {"kind": "number", "unit": "blocks", "whole": True, "min": 2}} if way == "own" else {}),
        }
    return [_of_step(s, "blocks", schema.BLOCKS, says=says, control=control)]


def _why_together(s: _Step) -> str:
    """Why households meet in the step; "" when they do not, or when that cannot be told."""
    from ..core.world.links import partitioned_entities

    decl = s.loaded.declarations
    try:
        why = s.step.meets(decl, partitioned_entities(decl)).why
    except (SpecError, OSError):
        return ""
    return "they compete for the same places" if why == "shadow pricing" else why


def _memory(s: _Step) -> _Row:
    now, _ = _step_values(s, "chunk_mb")
    way = "run" if now is GONE else "all" if now is None else "own"
    control = {
        "kind": "ways",
        "way": way,
        "choices": [["run", "As the run", None], ["own", "Its own", 256], ["all", "No limit", "null"]],
        "text": "" if way != "own" else str(now),
        **({"box": {"kind": "number", "unit": "MB"}} if way == "own" else {}),
    }
    says = "Lower it when this step runs out of memory. A run takes 512 MB unless it says another."
    return _of_step(s, "chunk_mb", schema.CHUNK_MB, says=says, control=control)


# ---------------------------------------------------------------------- one of them, changed
def set_row(ws: "Workspace", step_id: str, _file: str, args: dict) -> dict:
    """One setting of a step set to a value: {at, value}. A value that is text is what was typed, read as its key takes
    it; "" gives back what the project has it from, and null takes the key out."""
    at = tuple(str(k) for k in args.get("at") or ())
    with ws._at_once():
        loaded, package, _, _, step = ws._find(step_id)
        s = _Step(ws, loaded, package, step)
        row = next((r for g in _groups(s) for r in g.rows if r.at == at), None)
        if row is None:
            raise EditError(f"{step_id} has no setting {'.'.join(at[1:]) or 'of that name'}")
        value = _meant(args.get("value"), row)
        if value == row.standard and row.below is GONE and not _had(s, row):
            value = GONE  # what holds without the key
        wrong = [] if value is GONE else schema._problems(value, row.takes, ())
        if wrong:  # before it is written: a reader of the file may take its shape for granted
            raise EditError(f"{row.json['name']}: {wrong[0]}")
        out = {"spec": _set_spec, PRICES: _set_prices, "with": _set_with, "step": _set_step}[at[0]](s, row, value)
        return out or {"step": ws.step(step_id), "changes": ws.changes()}


def _had(s: _Step, row: _Row) -> bool:
    """Whether the file gave the key before the app wrote in it."""
    original = s.ws.session.original(s.ws.root / row.json["file"])
    return original is not None and value_at(load_yaml(plain(original)), tuple(row.json["path"])) is not GONE


def _meant(value: Any, row: _Row) -> Any:
    """The value for the file; GONE to take the key out."""
    takes = row.takes
    if isinstance(value, str):
        value = typed(value, takes)
        if value is GONE:
            return row.below
        return GONE if value is None and row.at != ("step", "chunk_mb") else value
    if value is None:
        return GONE
    if isinstance(value, list) and takes.get("type") == "array" and takes["items"] is schema.NUM:
        value = [typed(str(v), schema.NUM) for v in value]
    if isinstance(value, list) and takes is schema.NAMES and len(value) == 1 and isinstance(row.below, str):
        value = value[0]
    return value if value != [] else GONE


def _set_spec(s: _Step, row: _Row, value: Any) -> None:
    from ..core.editing.step_edits import set_value
    from .settings import with_key

    path: tuple[str, ...] = row.at[1:]
    if path == ("sample", "size") and value is GONE:  # nobody samples: nothing of it is left
        path = ("sample",)
    if path in ((PRICES, "supply"), (OPTION, "label")) and value is GONE:
        path = path[:1]
    spec, (top, *inner) = _spec(s), path
    came = (spec.base or {}).get(top)
    if inner and value is not GONE and top not in spec.raw and isinstance(came, dict):
        path, value = (top,), {**came, inner[0]: value}  # with the rest of it as it came

    def edit(text: str) -> str:
        if value is None:
            return with_key(text, path, None)
        return set_value(text, path, None if value is GONE else value)

    s.ws._write([own_change(Path(s.step.target), edit, s.pkg, s.ws.root)])


def _set_with(s: _Step, row: _Row, value: Any) -> dict:
    from ..core.editing.step_edits import flow

    key, *inner = row.at[1:]
    text = "" if value is GONE or value is None else flow(value)
    return s.ws.step_edit(s.id, "set_setting", {"key": key, "path": inner, "value": text})


def _set_prices(s: _Step, row: _Row, value: Any) -> dict:
    """How shadow prices are found. Off is `shadow_pricing: null`. Another method starts from its own defaults, and the
    starter's method from the starter's; of the settings before, those that the user set stay where it takes them."""
    from ..core.editing.step_edits import flow

    given = s.ws._prices(s.loaded, s.package, s.step)[0]
    now = s.step.options.get(PRICES) or {}
    if row.at == (PRICES,):
        if not value or value is GONE:
            return s.ws.step_edit(s.id, "unset_setting", {"key": PRICES})
        whole = given or {"method": EXPECTED}
    elif row.at[1] == "method":
        value = EXPECTED if value is GONE else value
        ways, before = _ways_to_find(s), str(now.get("method") or EXPECTED)
        takes = (ways.get(value) or {}).get("standard") or {}
        theirs = given if given and str(given.get("method") or EXPECTED) == before else None
        started = theirs or (ways.get(before) or {}).get("standard") or {}
        own = {k: v for k, v in now.items() if k in takes and v != started.get(k)}
        whole = (given if given and given.get("method") == value else {"method": value}) | own
    else:
        whole = {k: v for k, v in now.items() if k != row.at[1]} | ({} if value is GONE else {row.at[1]: value})
    if whole == given:
        return s.ws.step_edit(s.id, "restore_setting", {"key": PRICES})
    return s.ws.step_edit(s.id, "set_setting", {"key": PRICES, "value": flow(whole)})


def _set_step(s: _Step, row: _Row, value: Any) -> dict | None:
    """A key of the step itself: in the project's own file of the step, else in steps: of project.yaml."""
    from ..core.editing.step_edits import set_value
    from .settings import with_key, without_key

    key = row.at[1]
    place = _step_place(s, key)
    if place is None:
        own = s.ws._own_changes(s.loaded).get(s.id) or {}
        entry = {k: v for k, v in own.items() if k != key}
        if value is GONE and row.below is not GONE and key != "chunk_mb":
            entry[key] = None  # out, though the starter has it
        elif value is not GONE and value != row.below:
            entry[key] = value
        return s.ws.step_edit(s.id, "set_entry", {"entry": entry})
    file, path = place

    def edit(text: str) -> str:
        if len(path) == 1 and value is not None:
            return set_value(text, path, None if value is GONE else value)
        return without_key(text, path) if value is GONE else with_key(text, path, value)

    s.ws._write([change(file, edit)])
    return None
