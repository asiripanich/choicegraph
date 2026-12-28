"""What if: a change of the project's constants and skims, drafted at the top of the Scenarios screen, checked, and made a
scenario once the person says so. Nothing is written before that.

    offered(ws)              the changes that are ready to pick, and every thing that a change can be of
    checked(ws, draft)       what a draft would change and write, and what is wrong with it; nothing is written
    draft_scenario(ws, ...)  the edit (workspace.OPS) that writes it, as a new file of scenarios/; dry: only `checked`

A draft is {name, description, question, changes: [{of, by}]}. `of` is a thing: constants/costPerMile, constants/fares (every
number of the table), constants/fares[bus], or skims/*_FAR, a pattern of skim names. `by` is +50% or -20% of what the project
has, or a number: what the constant is then, or what the skims are read times. So a draft can hold numbers alone: no formula, no
file and no other key. Its things and its ready changes are named by `skims:` and `what_if:` of words.yaml (words.py):

    skims:   {"*_FAR|*_FARE": Transit fares}
    what_if: {free_transit: {says: Transit is free, skims: {"*_FAR|*_FARE": 0}, constants: {costPerMile: +50%}}}

Of a pattern of words.yaml only the parts that fit a skim of this project count, so one line does for several regions.
"""

from __future__ import annotations

import math
import re
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .._near import closest
from ..core.settings import scenarios
from ..core.world.catalog import Scaling, _fits
from ..errors import ChoicegraphError
from . import scenario_sheet, settings
from .edits import Change, EditError
from .files import read
from .scenario_sheet import CONSTANTS, SKIMS, _split
from .settings import text_of
from .words import plain_name

if TYPE_CHECKING:
    from .workspace import Workspace, _Loaded

MARK = "# Asked: "  # the comment on top of a scenario that a question led to
MOST = 40  # changes of one draft
_PART = re.compile(r"([+-]\d+(?:\.\d+)?) ?%")


@dataclass(frozen=True)
class Thing:
    """What a change can be of: a constant, or the skims that a pattern fits."""

    id: str
    says: str  # what it is, in a few words
    note: str  # its unit, or its name in the files
    base: str  # what the project has; "" for skims that are read as they are
    rows: dict[str, float] = field(
        default_factory=dict
    )  # the rows of the Scenarios sheet that it is -> their number now
    skims: int = 0  # how many skims it is

    @property
    def said(self) -> dict:
        part, _, name = self.id.partition("/")
        about = {"id": self.id, "part": part, "name": name, "says": self.says, "note": self.note}
        return {**about, "base": self.base, "skims": self.skims}


class Things:
    """The constants and the skims of a project."""

    def __init__(self, ws: "Workspace", loaded: "_Loaded") -> None:
        self.ws, self.loaded = ws, loaded
        self.project = scenario_sheet.Project(ws, loaded)

    @cached_property
    def constants(self) -> dict[str, dict[str, float]]:
        """A constant -> its number by the name of its row: one, or one for each key of a table."""
        out: dict[str, dict[str, float]] = {}
        for name, row in self.project.constants.items():
            value = row["value"]
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                out.setdefault(_split(name)[0], {})[name] = float(value)
        return out

    @cached_property
    def made(self) -> set[str]:
        """The skims that a step of the run writes, which no scenario can scale."""
        return {name for t in self.loaded.graph.touched for where, name in t.writes if where == SKIMS}

    @cached_property
    def skims(self) -> list[str]:
        """The skims that a scenario can scale; none while they are not made."""
        return [name for name in self.project.skims if name not in self.made]

    @cached_property
    def known(self) -> dict[str, str]:
        """The patterns of words.yaml that fit skims of this project, with what they are."""
        found = ((self.pruned(pattern), says) for pattern, says in self.loaded.words.skims.items())
        return {pattern: str(says) for pattern, says in found if pattern}

    def pruned(self, pattern: str) -> str:
        """The parts of a pattern of words.yaml that fit a skim here; "" when none does, or a step writes one."""
        if _fits(pattern, self.made):
            return ""
        return "|".join(part for part in pattern.split("|") if _fits(part, self.skims))

    def __iter__(self) -> Iterator[Thing]:
        """Everything that has words of its own: the constants, and the skims that words.yaml names."""
        yield from (self.of(f"{CONSTANTS}/{name}") for name in self.constants)
        yield from (self.of(f"{SKIMS}/{pattern}") for pattern in self.known)

    def of(self, id: str) -> Thing:
        """A thing by its id."""
        part, _, name = id.partition("/")
        if part == CONSTANTS:
            return self._constant(id, name)
        if part == SKIMS:
            return self._skims(id, name.strip())
        raise EditError(f"{id!r} is no constant and no skim: a change is of constants/NAME or skims/PATTERN")

    def _constant(self, id: str, name: str) -> Thing:
        bare, key = _split(name)
        rows = self.constants.get(bare, {})
        if key is not None:
            rows = {k: v for k, v in rows.items() if k == name}
        if not rows:
            have = dict.fromkeys([*self.constants, *(row for its in self.constants.values() for row in its)])
            raise EditError(f"the project has no constant {name}{closest(name, have)}")
        first = self.project.constants[next(iter(self.constants[bare]))]
        note = str(first["note"] or first["about"] or "")
        numbers = list(rows.values())
        base = text_of(_short(numbers[0])) if len(numbers) == 1 else scenario_sheet._span(numbers)
        return Thing(
            id,
            plain_name(bare) + (f", {key}" if key else ""),
            note,
            base,
            {f"{CONSTANTS}/{k}": v for k, v in rows.items()},
        )

    def _skims(self, id: str, pattern: str) -> Thing:
        if not self.skims and not self.made:
            raise EditError("the skims are not made here yet: the first run makes them")
        if found := _fits(pattern, self.made):
            raise EditError(f"{found[0]} is worked out by a step of the run, so a scenario can't change it")
        lost = [part for part in pattern.split("|") if not _fits(part, self.skims)]
        if lost or not pattern:
            raise EditError(
                f"no skim is named {lost[0] if lost else ''}{closest((lost or [''])[0].replace('*', ''), self.skims)}"
            )
        fits = _fits(pattern, self.skims)
        scaling = self.project.decl.scaling
        now = scaling.within(fits) if scaling is not None else {}
        numbers = {now.get(name, 1.0) for name in fits}
        if len(numbers) > 1:
            raise EditError(f"the project reads some of the skims {pattern} times a number already, and others not")
        [number] = numbers
        parts = [self.known.get(part, "") for part in pattern.split("|")]
        both = " and ".join(p if k == 0 else p[:1].lower() + p[1:] for k, p in enumerate(parts)) if all(parts) else ""
        says, note = self.known.get(pattern) or both, pattern
        if not says:  # some of the skims that words.yaml names, or others
            around = {known: _fits(known, self.skims) for known in self.known}
            part_of = [known for known, its in around.items() if set(fits) <= set(its)]
            closely = min(part_of, key=lambda known: len(around[known]), default="")
            says, note = f"{self.known[closely]} ({pattern})" if closely else pattern, ""
        base = "" if number == 1 else f"times {text_of(_short(number))}"
        return Thing(id, says, note, base, {f"{SKIMS}/{pattern}": number}, len(fits))

    def no_service(self, thing: Thing) -> str:
        """Where a formula takes one of these skims at 0 to mean that there is no way to go: `od.WLK_LOC_WLK_TOTIVT > 0`. A
        time of nothing would then take a mode away, and not make it quick."""
        names = "|".join(map(re.escape, _fits(thing.id.partition("/")[2], self.skims)))
        asks = re.compile(rf"\.({names})\b[^\n]*?> ?0(?![.\d])")
        for path in self.loaded.files(self.ws):
            if path.suffix != ".yaml" or not path.is_file():
                continue
            for n, line in enumerate(read(path).splitlines(), 1):
                if not line.lstrip().startswith("#") and (found := asks.search(line)):
                    return f"{found[1]} of 0 means that there is no service ({path.name}:{n})"
        return ""


def _short(x: float) -> float | int:
    """A number as a person writes it: six digits, and no .0"""
    x = float(f"{x:.6g}")
    return int(x) if x.is_integer() else x


@dataclass(frozen=True)
class _Amount:
    """How a change changes: by a share of what there is, or to a number."""

    share: float | None  # +50% is 1.5
    number: float | None

    def of(self, now: float) -> float:
        return now * self.share if self.share is not None else float(self.number or 0)


def _amount(given: object) -> _Amount:
    text = str(given if given is not None else "").strip().replace("\u2212", "-")
    if found := _PART.fullmatch(text):
        share = 1 + float(found[1]) / 100
        if share < 0:
            raise EditError(f"{text} would leave less than nothing")
        return _Amount(share, None)
    try:
        number = float(text)
    except ValueError:
        number = math.nan
    if not math.isfinite(number) or isinstance(given, bool):
        raise EditError(
            f"a change is a number, or a share such as +50% or -20%, not {text!r}"
            if text
            else "say how much it changes"
        )
    return _Amount(None, number)


def offered(ws: "Workspace") -> dict:
    """The ready changes that fit this project, and all that a change can be of."""
    loaded = ws._loaded()
    things = Things(ws, loaded)
    ready = []
    for name, said in loaded.words.what_if.items():
        if not isinstance(said, dict):  # null: a project that leaves out what its starter offers
            continue
        changes = []
        for part in (CONSTANTS, SKIMS):
            for of, by in (said.get(part) or {}).items():
                known = things.pruned(of) if part == SKIMS else of if of in things.constants else ""
                changes.append({"of": f"{part}/{known}" if known else "", "by": text_of(by)})
        if changes and all(c["of"] for c in changes):
            ready.append(
                {"name": _unused(loaded, name), "says": str(said.get("says") or plain_name(name)), "changes": changes}
            )
    return {
        "ready": ready,
        "things": [t.said for t in things],
        "skims": things.skims,
        "no_skims": bool(loaded.decl.skims) and not things.project.skims,  # they are made by the first run
    }


# ---------------------------------------------------------------------- one draft
def _said(thing: Thing, by: _Amount) -> dict:
    """A change in words: {was, now, said}."""
    after = [_short(by.of(v)) for v in thing.rows.values()]
    now = text_of(after[0]) if len(after) == 1 else scenario_sheet._span([float(x) for x in after])
    if by.share is not None:
        more = round((by.share - 1) * 100, 4)
        said = f"{abs(_short(more))}% {'more' if more > 0 else 'less'}" if more else "as it is"
        said = "zero" if by.share == 0 else said
    elif thing.id.startswith(f"{SKIMS}/"):
        said = "zero" if by.number == 0 else f"times {now}"
    else:
        said = f"{now}"
    if thing.id.startswith(f"{SKIMS}/"):
        return {"was": thing.base, "now": "", "said": said}
    return {"was": thing.base, "now": now, "said": said}


def checked(ws: "Workspace", draft: Mapping, lint: bool = False) -> dict:
    """What a draft would do: each change with what it is of, was and becomes, or what is wrong with it; the file it would
    write; and a scenario that says the same already. lint: the project with it is read as `choicegraph lint` reads it."""
    loaded = ws._loaded()
    things = Things(ws, loaded)
    given = [c for c in draft.get("changes") or [] if isinstance(c, Mapping)]
    if len(given) > MOST:
        raise EditError(f"a draft has at most {MOST} changes")
    changes, rows, problems = [], dict[str, float](), []
    for change in given:
        of, by = str(change.get("of") or ""), change.get("by")
        its: dict[str, Any] = {"of": of, "by": text_of(by), "thing": None, "wrong": ""}
        try:
            thing = things.of(of)
            its["thing"] = thing.said
            amount = _amount(by)
            after = {row: float(_short(amount.of(now))) for row, now in thing.rows.items()}
            its |= _said(thing, amount)
            _refused(thing, amount, after, rows)
            if thing.skims and not any(after.values()) and (why := things.no_service(thing)):
                raise EditError(f"{why}: take a small share in place of 0, such as -95%")
            rows |= after
        except EditError as exc:
            its["wrong"] = str(exc)
            problems.append(str(exc))
        changes.append(its)
    if not problems and (twice := _twice(things, rows)):
        problems.append(twice)
    description = " ".join(str(draft.get("description") or "").split()) or _describes(changes)
    name = str(draft.get("name") or "").strip() or _unused(loaded, _name_for(description))
    out: dict[str, Any] = {
        "name": name,
        "description": description,
        "question": " ".join(str(draft.get("question") or "").split()),
        "changes": changes,
        "problems": problems,
        "same": None,
        "file": f"{scenarios.FOLDER}/{name}.yaml",
        "text": "",
    }
    try:
        scenario_sheet._free(ws, name)
    except EditError as exc:
        out["wrong_name"] = str(exc)
    if problems or not changes:
        return out
    out["same"] = _same(ws, rows)
    out["text"] = _text(things, out, rows)
    if lint and (found := _lint(ws, loaded, out["text"])):
        problems += found
    return out


def _refused(thing: Thing, by: _Amount, after: dict[str, float], rows: Mapping[str, float]) -> None:
    if twice := next((row for row in after if row in rows), None):
        raise EditError(f"{twice.partition('/')[2]} is changed twice")
    if by.share is not None and by.share != 1 and not any(thing.rows.values()):
        raise EditError(f"{thing.id.partition('/')[2]} is 0 in the project, and a share of 0 is 0: give a number")
    if all(after[row] == now for row, now in thing.rows.items()):
        raise EditError(f"{thing.id.partition('/')[2]} is that already")
    if thing.skims and any(x < 0 for x in after.values()):
        raise EditError("a time, a distance or a fare is not less than nothing")


def _twice(things: Things, rows: Mapping[str, float]) -> str:
    """Why skims: times: with these patterns would not be read, with those of the project beside them."""
    ours = {row.partition("/")[2]: x for row, x in rows.items() if row.startswith(f"{SKIMS}/")}
    if not ours:
        return ""
    scaling = things.project.decl.scaling
    found = Scaling({**(scaling.factors if scaling is not None else {}), **ours}, "").problems(things.skims)
    return found[0].removeprefix(": skims: times: ") if found else ""


def _describes(changes: list[dict]) -> str:
    return ", ".join(f"{c['thing']['says']}: {c['said']}" for c in changes if not c["wrong"])


def _name_for(words: str) -> str:
    """A name of a scenario from what it says: transit_fares_zero."""
    said = re.sub(r"[^a-z0-9]+", "_", words.lower().replace("%", " percent")).strip("_")
    return "_".join(said.split("_")[:6]) or "scenario"


def _unused(loaded: "_Loaded", name: str) -> str:
    """The name, or name_2, name_3 ... where a scenario has it."""
    taken = scenarios.names(loaded.decl.chain)
    n, free = 2, name
    while free in taken:
        n, free = n + 1, f"{name}_{n}"
    return free


def _same(ws: "Workspace", rows: Mapping[str, float]) -> str | None:
    """A scenario that changes exactly these things of the project to these numbers."""
    for column in scenario_sheet._columns(ws):
        if column.extends:  # it changes what another scenario changes, too
            continue
        cells = column.cells()
        try:
            if cells.keys() == rows.keys() and all(float(cells[r].text) == x for r, x in rows.items()):
                return column.name
        except ValueError:
            continue
    return None


def _text(things: Things, out: Mapping, rows: Mapping[str, float]) -> str:
    """The scenario's file."""
    text = settings.with_key("", ("description",), out["description"])
    for row, number in rows.items():
        text = scenario_sheet._with_cell(text, things.project, row, None, text_of(_short(number)))
    return (f"{MARK}{out['question']}\n" if out["question"] else "") + text


def _lint(ws: "Workspace", loaded: "_Loaded", text: str) -> list[str]:
    """What lint says of the project with this scenario that it does not say without it."""
    from ..core.lint.graph import describe

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "draft.yaml"
        path.write_text(text, encoding="utf-8")
        try:
            found = [str(p) for p in describe(ws.root, flow=ws.flow, scenario=path).problems]
        except (ChoicegraphError, OSError, KeyError, ValueError, TypeError) as exc:
            found = [str(exc)]
    had = set(map(str, loaded.graph.problems))
    return [p.replace(str(path), "the draft") for p in found if p not in had]


def draft_scenario(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """Make a draft a scenario of the project. dry: only say what it would do."""
    if args.get("dry"):
        return checked(ws, args)
    with ws._at_once():
        draft = checked(ws, args)
        if not draft["changes"]:
            raise EditError("the draft changes nothing yet")
        if draft["problems"]:
            raise EditError(draft["problems"][0])
        name = scenario_sheet._free(ws, draft["name"])
        path = settings.file_in(ws, f"{scenarios.FOLDER}/{name}.yaml")
        return scenario_sheet._done(ws, [Change(path, None, draft["text"])], name=name)


def question_of(text: str) -> str:
    """The question that led to a scenario, from its file."""
    line = text.partition("\n")[0]
    return line.removeprefix(MARK).strip() if line.startswith(MARK) else ""
