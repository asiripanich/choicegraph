"""The pages of settings that the app shows, each a few groups of rows (settings.py has the row, and writes what is typed).

    page(ws, "constants")  ->  {"page", "title", "says", "file", "groups": [{"title", "says", "rows", "add"}]}

    data         the files of the tables and their columns (data_page.py)
    skims        the skims (data_page.py)
    maps         the shapes of the zones and the network, which the maps draw (data_page.py)
    constants    every constant that the formulas read, and the options that the project's own code reads
    tables/NAME  a table and what each of its columns holds (tables.py)
    simulation   how a choice is drawn: the method, the seed, someone with no available alternative
    size         how many households a run takes, and the memory and cores that this computer gives it
    ai           what an AI chat may read beyond totals, under the steps that connect one (connect_to_ai.py)
    keep         what a run keeps beside its results: `save:` of project.yaml

A page has what belongs together, whichever file it is in: a row of local.yaml says that it is for this computer only.

`add` is what a group can get more of: the file, the path that a new name goes under, and what the boxes ask for. A
setting that takes several forms (all, 1000, 10%, a list) is of the kind `ways`: a button for each form, and the box of the
one that it has. A value that is none of them, written by hand, has no button pressed and a box of its YAML.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.choices.reasons import parse_reasons
from ..core.choices.skip_households import parse_skip_limit
from ..core.editing.files import plain, read
from ..core.packages.declarations import DEFAULT_CHUNK_MB, HOUSEHOLDS
from ..core.settings import ai_chat, local
from ..core.settings.options import named
from ..core.settings.save import AUTO, parse_checkpoints, parse_passes
from ..core.tables import constants
from ..core.world.run_tables import parse_sample
from ..errors import ChoicegraphError, SpecError
from ..machine import cores
from . import data_page, settings_changed, tables
from .change_history import ORDER, _raw
from .settings import GONE, STANDARD, held, is_whole, kind_of, note_at, row_of, schema_at, text_of, value_at

if TYPE_CHECKING:
    from .project_view import Workspace, _Loaded

_CONSTANT = re.compile(r"(?<![\w.])c\.([A-Za-z_]\w*)")  # c.costPerMile, in a formula
PROJECT = "project.yaml"


def page(ws: "Workspace", name: str) -> dict:
    """One page of settings, as the files are now."""
    if name.partition("/")[0] == "tables":
        return {"page": name, **tables.page(ws, ws._loaded(), name.partition("/")[2])}
    if name not in PAGES:
        raise SpecError(f"no page of settings {name!r}; there are {', '.join(PAGES)}")
    return {"page": name, **PAGES[name](ws, ws._loaded())}


def _group(rows: list[dict], title: str = "", says: str = "", add: dict | None = None) -> dict:
    return {"title": title, "says": says, "rows": rows, "add": add}


# ---------------------------------------------------------------------- Constants
def _constants(ws: "Workspace", loaded: "_Loaded") -> dict:
    """Every constant that the formulas can read: a number, or a row for each number of a table."""
    file, path = constants.FILE, ws.root / constants.FILE
    texts = [plain(read(p)) for layer in loaded.decl.chain[1:] if (p := layer.folder / file).is_file()]
    own_text = plain(read(path)) if path.is_file() else ""
    own, below = held(own_text), settings_changed.parents(loaded)
    origins = constants.load(loaded.decl.chain[1:]).origins
    readers = _readers(ws, loaded)
    rows = []
    for name, value in settings_changed.over(below, own).items():
        keys = [(name, str(k)) for k in value] if isinstance(value, dict) else [(name,)]
        about = next((note for text in texts if (note := note_at(text, (name,)))), "")  # as the starter says it
        for n, at in enumerate(keys):
            written, under = value_at(own, at), value_at(below, at)
            rows.append(
                row_of(
                    file, at, schema_at("constants", at), written=written, below=under, source=origins.get(name, ""),
                    name=name if len(at) == 1 else f"{name}[{at[1]}]", key="", says="", mono=True, first=n == 0,
                    control={"kind": "yaml" if isinstance(value, list) else "number"},
                    note=note_at(own_text, at), about=about if n == 0 else "", own=under is GONE,
                    used=readers.get(name, []) if n == 0 else None,
                )
            )  # fmt: skip
    add = {
        "what": "constant",
        "file": file,
        "path": [],
        "name": "name",
        "value": "number or list",
        "note": "unit and meaning",
        "example": "A list is words or numbers with commas: WALK, BIKE",
    }
    return {
        "title": "Constants and options",
        "says": "Values that the formulas and the project's own code read by name.",
        "groups": [
            _group(rows, "Constants", "Read by the formulas, as c.costPerMile", add),
            _options(ws, loaded),
        ],
    }


def _readers(ws: "Workspace", loaded: "_Loaded") -> dict[str, list[str]]:
    """A constant -> the steps whose files read it, in the order of the run, and `table NAME` for a formula of a table."""
    out: dict[str, set[str]] = {}
    for path, steps in loaded.files(ws).items():
        if path.suffix == ".yaml" and steps[0] != ORDER:
            for name in _named_in(_raw(path)):
                out.setdefault(name, set()).update(steps)
    for table, entity in loaded.declarations.entities.items():
        for name in _named_in([*entity.derived.values(), *(check.that for check in entity.checks)]):
            out.setdefault(name, set()).add(f"table {table}")
    place = {sid: k for k, sid in enumerate(loaded.ids)}
    return {name: sorted(who, key=lambda w: (place.get(w, len(place)), w)) for name, who in out.items()}


def _named_in(value: Any) -> Iterator[str]:
    """The constants that the formulas of a file name, wherever in it but in what describes something."""
    if isinstance(value, dict):
        for key, v in value.items():
            yield from _named_in(v) if key != "description" else ()
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _named_in(v)
    elif isinstance(value, str):
        yield from _CONSTANT.findall(value)


# ---------------------------------------------------------------------- the keys of a file
@dataclass(frozen=True)
class _File:
    """A settings file as a page reads it: what it says, and what holds without it."""

    rel: str
    text: str
    own: dict
    below: dict  # of the projects that it extends, or of the project for local.yaml
    source: Callable[[str], str]  # a key of below, with its dots -> where it is from

    def holds(self, *path: str) -> Any:
        return next(v for v in (value_at(raw, path) for raw in (self.own, self._under(path)[0])) if v is not GONE)

    def _under(self, path: Sequence[str]) -> tuple[dict, bool]:
        """What says the value of a key where the file does not, and whether that is `below` and not the standard."""
        theirs = value_at(self.below, path) is not GONE and not (path[0] in self.own and is_whole(self.below, path))
        return (self.below, True) if theirs else (STANDARD[kind_of(self.rel)], False)

    def row(self, *path: str, **more: Any) -> dict:
        raw, theirs = self._under(path)
        source = self.source(".".join(path)) if theirs else ""
        return row_of(
            self.rel, path, schema_at(kind_of(self.rel), path), written=value_at(self.own, path),
            below=value_at(raw, path), source=source, **{"note": note_at(self.text, path), **more},
        )  # fmt: skip


def _own(path: Path) -> tuple[str, dict]:
    text = plain(read(path)) if path.is_file() else ""
    return text, held(text)


def _project(ws: "Workspace", loaded: "_Loaded") -> _File:
    origins = loaded.decl.origins
    said = lambda key: origins.get(key) or origins.get(key.partition(".")[0]) or ""
    return _File(PROJECT, *_own(ws.root / PROJECT), loaded.below(), said)


def _local(ws: "Workspace", loaded: "_Loaded") -> _File:
    """local.yaml, over what the project says of the households and of its own options."""
    project = _project(ws, loaded)
    options = {**project.below.get("options", {}), **(project.own.get("options") or {})}
    below = {"sample": project.holds("sample"), "options": options}
    return _File(local.FILE, *_own(ws.root / local.FILE), below, lambda _key: "as the project says")


# ---------------------------------------------------------------------- a setting with several forms
METHODS = {"eet": "Explicit error terms", "monte_carlo": "Monte Carlo draws"}


def _ways(value: object, choices: list[Any], read_it: Callable[[Any], tuple[str, object, dict | None]]) -> dict:
    """The control of a setting with several forms. choices: [name, word, its first value] of each, and in place of a
    first value null and the box that asks for one. read_it: a value -> its form, what its box says, and the box."""
    try:
        way, text, box = read_it(value)
    except (ChoicegraphError, ValueError):  # written by hand, and wrong
        way, text, box = "", text_of(value), {"kind": "yaml"}
    return {"kind": "ways", "way": way, "choices": choices, "text": text, "box": box}


def _ids(before: str, after: str, empty: str) -> dict:
    """The box of household ids: numbers get what stands before and after them in the file, anything else goes as typed."""
    return {"kind": "ids", "wrap": [before, after], "empty": empty}


SHARE = {"kind": "number", "unit": "%", "wrap": ["", "%"]}
THESE = _ids("[", "]", "12, 15 or ids.csv")
REASONS_OF = _ids(f"{{{HOUSEHOLDS}: [", "]}", "1001, 1002")


def _sample(value: object) -> dict:
    """Which households run: all, a number, a share, ids, or a file of them."""
    choices = [
        ["all", "All", "all"],
        ["number", "A number", 1000],
        ["share", "A share", "10%"],
        ["ids", "These", None, THESE],
    ]

    def read_it(v: Any) -> tuple[str, object, dict | None]:
        if isinstance(v, str) and v.endswith((".csv", ".parquet")):
            return "ids", v, THESE
        found = parse_sample(v, "sample")
        if found is None:
            return "all", "", None
        if isinstance(found, tuple):
            return "ids", ", ".join(map(str, found)), THESE
        if isinstance(found, float):
            return "share", _percent(v), SHARE
        return "number", str(found), {"kind": "number", "unit": "households"}

    return _ways(value, choices, read_it)


def _percent(value: object) -> str:
    return str(value).strip().rstrip("%").strip()


def _skipped(value: object) -> dict:
    """How many households a run may leave out: none, a number, a share."""
    choices = [
        ["none", "Stop the run", "none"],
        ["number", "Leave out up to", 10],
        ["share", "Up to a share", "0.01%"],
    ]

    def read_it(v: Any) -> tuple[str, object, dict | None]:
        found = parse_skip_limit(v, "")
        if found.count is not None:
            return "number", str(found.count), {"kind": "number", "unit": "households"}
        return ("share", _percent(v), SHARE) if found.on else ("none", "", None)

    return _ways(value, choices, read_it)


def _reasons(value: object) -> dict:
    """Whose reasons a run keeps: nobody's, a share of the households, some, everybody's."""
    choices = [
        ["none", "Nobody's", "none"],
        ["share", "A share", "1%"],
        ["ids", "These", None, REASONS_OF],
        ["all", "Everybody's", "all"],
    ]

    def read_it(v: Any) -> tuple[str, object, dict | None]:
        found = parse_reasons(v, "")
        if found.mode == "ids":
            of_households = found.ids.keys() == {HOUSEHOLDS}
            ids = ", ".join(map(str, found.ids[HOUSEHOLDS])) if of_households else text_of(v)
            return "ids", ids, REASONS_OF if of_households else {"kind": "yaml"}
        return ("share", _percent(v), SHARE) if found.mode == "sample" else (found.mode, "", None)

    return _ways(value, choices, read_it)


def _checkpoints(value: object, steps: list[str]) -> dict:
    """After which steps a run saves a place to carry on from: as the scenarios need them, none, each stage's last, every one
    and keep the last, every one, some."""
    these = {"kind": "names", "choices": steps}
    choices = [
        [AUTO, "Automatic", AUTO],
        ["none", "None", "none"],
        ["stages", "Each stage", "stages"],
        ["latest", "The latest step", {"steps": "all", "keep": "latest"}],
        ["all", "Every step", "all"],
        ["steps", "These", None, these],
    ]

    def read_it(v: Any) -> tuple[str, object, dict | None]:
        found = parse_checkpoints(v, "save: checkpoints:")
        if found.names:
            return ("steps", list(found.names), these) if found.keep == "all" else ("", text_of(v), {"kind": "yaml"})
        return ("latest" if found.on and found.keep == "latest" else str(found.steps)), "", None

    return _ways(value, choices, read_it)


def _passes(value: object) -> dict:
    """Which passes of a loop a run keeps: none, every one, the last few, these."""
    these = _ids("[", "]", "1, 2")
    last = {"kind": "number", "unit": "passes", "wrap": ["{last: ", "}"]}
    choices = [
        ["none", "None", "none"],
        ["all", "Every pass", "all"],
        ["last", "The last", {"last": 3}],
        ["these", "These", None, these],
    ]

    def read_it(v: Any) -> tuple[str, object, dict | None]:
        found = parse_passes(v, "save: passes:")
        if found.last is not None:
            return "last", str(found.last), last
        if found.numbers:
            return "these", ", ".join(map(str, found.numbers)), these
        return ("all" if found.every else "none"), "", None

    return _ways(value, choices, read_it)


# ---------------------------------------------------------------------- Choice simulation, and the project's own options
def _simulation(ws: "Workspace", loaded: "_Loaded") -> dict:
    project = _project(ws, loaded)
    methods = [list(way) for way in METHODS.items()]
    luck = (
        "Each person keeps the same random draws from pass to pass, so a loop settles in fewer passes."
        if project.holds("method") == "eet"
        else "One draw against the probabilities, as ActivitySim does. A loop needs more passes."
    )
    draws = [
        project.row("method", control={"kind": "buttons", "choices": methods}, says=luck),
        project.row(
            "seed",
            says="The same seed makes the same choices again. Another one shows how much of a result is random variation.",
        ),
    ]
    nothing = project.row(
        "skip_failed_households",
        control=_skipped(project.holds("skip_failed_households")),
        says="What to do with a household where somebody has no available alternative. Those left out are listed in the results.",
    )
    return {
        "title": "Choice simulation",
        "says": "How each choice is drawn from its utilities.",
        "groups": [_group(draws, "Random draws"), _group([nothing], "When no alternative is available")],
    }


def _over(here: dict, *path: str) -> str:
    """What is said beside a setting of the project that local.yaml has another value for."""
    value = value_at(here, path)
    return "" if value in (GONE, None) else f"This computer takes {text_of(value)} instead, as set below."


def _options(ws: "Workspace", loaded: "_Loaded") -> dict:
    """A row for each of the project's options, a switch, a number or a text as its value is, and under it the one for
    what this computer takes instead."""
    project, here = _project(ws, loaded), _local(ws, loaded)
    below = project.below.get("options") or {}
    texts = [plain(read(layer.folder / PROJECT)) for layer in loaded.decl.chain[1:]]
    rows = []
    for name in {**below, **(project.own.get("options") or {})}:
        at = ("options", str(name))
        tables = [f"the file of {t}" for t, entry in loaded.decl.inputs.items() if str(name) in _braces(entry)]
        about = next((note for text in texts if (note := note_at(text, at))), "")
        rows += [
            project.row(
                *at, name=str(name), key="", mono=True, says="", about=about, own=name not in below,
                control=_control_like(project.holds(*at)), used=tables or None, warn=_over(here.own, *at),
            ),
            here.row(
                *at, name=f"{name} here", key="", mono=True, says="", first=False,
                control=_control_like(here.below["options"][name]),
            ),
        ]  # fmt: skip
    add = {
        "what": "option",
        "file": PROJECT,
        "path": ["options"],
        "name": "name",
        "value": "value",
        "note": "what it is",
    }
    return _group(rows, "Options", "Read by the project's Python, and as {name} in the file of a table", add)


def _braces(entry: Any) -> set[str]:
    """The options that an entry of inputs: names in braces."""
    return named([entry.file, entry.args]) if entry.file or entry.args else set()


def _control_like(value: object) -> dict:
    """The control of a key that takes anything, by the value that it has."""
    if isinstance(value, bool):
        return {"kind": "switch", "on": "Yes", "off": "No"}
    if isinstance(value, (int, float)):
        return {"kind": "number"}
    return {"kind": "text", "wide": True} if isinstance(value, str) else {"kind": "yaml"}


def _keep(ws: "Workspace", loaded: "_Loaded") -> dict:
    project = _project(ws, loaded)
    reasons, state = _reasons(project.holds("save", "reasons")), project.holds("save", "state")
    few = "For the few models that cannot be asked again, such as travellers choosing among the airports in a table."
    why = {
        "none": "Most models need none: why someone chose is worked out again from the tables above.",
        "all": f"{few} About five rows for each choice.",
    }
    kept = {"kind": "switch", "on": "Kept", "off": "Not kept"}
    unfit = project.holds("save", "margin") is True and project.holds("method") != "eet"
    explain = [
        project.row(
            "save",
            "state",
            control=kept,
            says="Needed for the Explain tab, for choicegraph explain, and to carry a run on. Most of the disk goes here."
            if state
            else "Only the results stay. The run cannot be explained or carried on.",
        ),
        project.row(
            "save",
            "reasons",
            control=reasons,
            says=why.get(reasons["way"], few),
        ),
        project.row(
            "save",
            "margin",
            control=kept,
            says="How far ahead of the second best each choice was. Only with explicit error terms.",
            warn="It needs explicit error terms, on Choice simulation." if unfit else "",
        ),
    ]
    go_on = [
        project.row(
            "save",
            "checkpoints",
            control=_checkpoints(project.holds("save", "checkpoints"), _to_carry_on_from(loaded)),
            says="Lets a run start from the middle of another one, for some disk space. Automatic: after each stage, in the runs "
            "that scenarios start from.",
        ),
        project.row(
            "save",
            "passes",
            control=_passes(project.holds("save", "passes")),
            says="To see why a loop does not settle: the tables, choices and road times of each pass, in the run's folder."
            if loaded.graph.plan.loops
            else "This project has no loop, so it has no passes to keep.",
        ),
    ]
    runs = folder(ws, loaded, "runs_dir", "runs/, in the project", "Runs can take many GB.")
    return {
        "title": "Saved outputs",
        "says": "What a run saves beside its results, and where.",
        "groups": [
            _group(explain, "To explain choices"),
            _group(go_on, "To continue or check a run"),
            _group([runs], "Folder"),
        ],
    }


def _to_carry_on_from(loaded: "_Loaded") -> list[str]:
    """The steps that a run can save a checkpoint after: those in no loop, but for the last."""
    plan, ids = loaded.graph.plan, list(loaded.ids)
    looped = {k for lp in plan.loops for k in range(lp.first, lp.last + 1)}
    return [sid for k, sid in enumerate(ids[:-1]) if k not in looped]


def _size(ws: "Workspace", loaded: "_Loaded") -> dict:
    project, here = _project(ws, loaded), _local(ws, loaded)
    chunks = [["mb", "At most", int(DEFAULT_CHUNK_MB)], ["none", "No limit", "null"]]
    power = [
        here.row(
            "memory",
            control={"kind": "text", "empty": "automatic", "unit": "GB, or a share such as 80%"},
            says="Empty: what is free when a run starts, less 10%. The households are run in blocks that fit it.",
        ),
        here.row(
            "cores",
            control={"kind": "number", "empty": f"all {cores.machine()}"},
            says="A run divides the households so that each core has work. Fewer leaves the rest to other programs.",
        ),
        here.row(
            "max_workers",
            control={"kind": "number", "empty": "by the cores"},
            says="Run choicegraph tune in a terminal to find it for this computer. Small runs take fewer.",
        ),
        here.row(
            "chunk_mb",
            control=_ways(
                here.holds("chunk_mb"),
                chunks,
                lambda v: ("none", "", None) if v is None else ("mb", text_of(v), {"kind": "number", "unit": "MB"}),
            ),
            says="Less memory for a model, at some cost in time.",
        ),
        here.row("heartbeat", control={"kind": "number", "unit": "seconds"}, says="0 for never."),
    ]
    sample = _sample(here.holds("sample"))
    says = f"As the project says ({text_of(here.below['sample'])})"
    sample["choices"] = [["project", says, ""], *sample["choices"]]
    sample |= {} if "sample" in here.own else {"way": "project", "box": None}
    households = [
        project.row(
            "sample",
            control=_sample(project.holds("sample")),
            says="A few are enough to try a change. Take all of them for a result.",
            warn=_over(here.own, "sample"),
        ),
        here.row(
            "sample",
            name="Households here",
            control=sample,
            says="A laptop can run 1,000 households while the server runs them all.",
        ),
    ]
    return {
        "title": "Run size and speed",
        "says": "How many households a run takes, and what this computer gives it.",
        "groups": [
            _group(households, "Households", "One run can differ: say so on the Run tab"),
            _group(power, "Memory and cores"),
        ],
    }


def _ai(ws: "Workspace", loaded: "_Loaded") -> dict:
    from ..chat.connect import name_of  # here: the chat needs the app itself
    from ..chat.household_in_words import shared
    from ..chat.shared_surveys import MOST, Shares
    from .estimation_setup import surveys

    always = (
        f"Results for 20 or more households or persons, the names and values of the settings, and the project's name."
    )
    file, shares = _project(ws, loaded), Shares(ws.root)
    share = file.row(
        ai_chat.KEY,
        ai_chat.SIMULATED,
        control={"kind": "switch", "on": "Shared", "off": "Not shared"},
        says="The household that you have open in Explain, once there is a run: its people, trips, places and choices. For this project alone, and every assistant.",
        warn=shared(ws.root)[1],
    )
    rows, have = [share], {s["name"]: (ws.root / s["path"]).resolve() for s in surveys(ws, loaded)}
    named = ai_chat.of(ws.root).surveys
    opened = {name: found.credit for name, its in have.items() if name not in named and (found := shares.open(its))}
    if have or named:
        unknown = [name for name in named if name not in have]
        rows.append(
            file.row(
                ai_chat.KEY,
                ai_chat.SURVEYS,
                control={"kind": "names", "choices": [name for name in have if name not in opened]},
                says=f"Up to {MOST} records for a question, without ids or zones, to look for mistakes in them. Read the survey's agreement first. "
                + " ".join(
                    f"{name} is shared already, as it is open data: {credit}." for name, credit in opened.items()
                ),
                warn=f"No survey is called {', '.join(unknown)}, so nothing of it is shared." if unknown else "",
            )
        )
    return {
        "title": "Connect to AI",
        "says": "Connect an AI assistant once, for all your projects. It runs your models and answers with the results.",
        "groups": [
            _group(rows, f"What the AI may read of {name_of(ws.root)}", "It goes to the company behind your assistant")
        ],
        "always": always,
    }


def folder(ws: "Workspace", loaded: "_Loaded", key: str, empty: str, says: str) -> dict:
    """The row of a folder that this computer has elsewhere."""
    here = _local(ws, loaded)
    warn = _no_folder(ws.root, here.own.get(key)) if key != "runs_dir" else ""  # a run makes that one
    return here.row(key, control={"kind": "text", "wide": True, "empty": empty}, says=says, warn=warn)


def _no_folder(root: Path, said: object) -> str:
    """What is said of a folder that is not there."""
    if not isinstance(said, str) or (root / Path(said).expanduser()).is_dir():
        return ""
    return "There is no such folder on this computer."


PAGES: dict[str, Callable[["Workspace", "_Loaded"], dict]] = {
    "data": data_page.page,
    "skims": data_page.skims_page,
    "maps": data_page.maps_page,
    "constants": _constants,
    "simulation": _simulation,
    "size": _size,
    "keep": _keep,
    "ai": _ai,
}
