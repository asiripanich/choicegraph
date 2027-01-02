"""An edit of a model's utility that an AI assistant proposes, which waits on the model's page until the person decides.

    propose    from the chat: one change more of the open proposal, or the first of a new one. It is checked, and nothing is written
    shown      the proposal as its card on the page has it (static/proposed-edit.js), and as the chat is told of it
    decide     from the card alone: save it to the project, try it in a new scenario, or discard it

A change is of one term, by its number: the terms of the utility count from 1, and those that are switched off count on after them,
as `coefficients` of the chat lists them. The numbers are those of the project as it is, so they hold while several changes wait.

The check is that of a scenario with the edited files as its `specs:`, in a folder of its own outside the project: what
`choicegraph check` finds there, and not in the project as it is, refuses the change. So it reads what a run would read, and no file of
the project is touched. An edit that the person types is less strict: it is written, and the page shows what is wrong with it.

The proposal is in the memory of the app alone and goes with it. Each change keeps the text of its term as the chat read it, so what
was changed in the meantime is never written over.
"""

from __future__ import annotations

import csv
import io
import re
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .._closest_name import near
from .._yaml import to_yaml
from ..core.editing import change_log
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import EditError, _number, _split_comment, edit_lines, edit_terms, own_change
from ..core.editing.spec_reader import NOTE, Row
from ..core.settings import scenarios
from ..errors import ChoicegraphError, SpecError
from ..spec_expressions import one_line
from . import model_numbers
from .scenario_sheet import _free
from .settings_folders import Texts

if TYPE_CHECKING:
    from .project_view import Workspace, _Loaded, _Opened

CHANGE, ADD, OFF, ON = "change", "add", "switch_off", "switch_on"
DO = (CHANGE, ADD, OFF, ON)
OPEN, SAVED, TRIED, DISCARDED = "open", "saved", "tried", "discarded"
MOST = 12  # changes of one proposal: more than a person reads on a card
WHY, LABEL = 200, 80  # characters
_COEFFICIENT = re.compile(r"\bp\.([A-Za-z_]\w*)\s*(?:\[([^\]]*)\])?")
_NAME = re.compile(r"(?<![\w.])([A-Za-z_]\w*(?:\.\w+)*)")
_TEXT = re.compile(r"'[^']*'|\"[^\"]*\"")
_OF_THE_CHOOSER = {"chooser", "c", "person", "household", "hh", "tour", "trip"}


@dataclass(frozen=True)
class Edit:
    """One change. place: of the term among those that are on and off, in the order of the file; -1 for a new one."""

    do: str
    number: int
    place: int
    was: str
    now: str
    label: str  # what the AI calls it, which is written beside it; "": what it is called now stays
    called: str = ""  # what the page calls it now
    rows: list[dict[str, str]] = field(default_factory=list)  # of a coefficient that is new
    starts: list[dict[str, str]] = field(
        default_factory=list
    )  # {name, alternative, value}: what the card shows of them
    alike: bool = False  # the term is the same for every alternative


@dataclass
class Proposal:
    number: int
    step: str
    file: str  # the spec that the step's page has open
    edits: list[Edit]
    why: str
    assistant: str
    state: str = OPEN
    scenario: str = ""
    checked: str = ""  # the signature of the project's files when it was last checked


class Proposed:
    """The proposal of one project: one at a time."""

    def __init__(self, ws: "Workspace") -> None:
        self.ws = ws
        self.now: Proposal | None = None
        self.turn = 0  # one more with each change of it, so that the page knows when to ask again

    # ---------------------------------------------------------------- from the chat
    def propose(self, asked: Mapping[str, Any]) -> dict:
        """{step, do, term, formula, start, label, why, assistant, listed: the terms as the chat was told of them}. `refused`: why
        there is no such change; else the proposal as `shown` has it."""
        try:
            return self._propose(asked)
        except ChoicegraphError as exc:
            return {"refused": str(exc)}

    def _propose(self, asked: Mapping[str, Any]) -> dict:
        ws, step = self.ws, str(asked.get("step") or "")
        with ws._at_once():
            loaded, before = ws._loaded(), self.now if self.now and self.now.state == OPEN else None
            if before is not None and before.step != step:
                raise SpecError(
                    f"a proposal for {_label(before.step)} waits in the app, and one waits at a time: ask the person to save or "
                    "discard it first"
                )
            opened = _opened(ws, loaded, step)
            edit = _edit(opened, asked)
            names = {n: called for n, _, called, _ in terms_of(ws, step)[0]}
            edit = replace(edit, called=names.get(edit.number, ""))
            edits = [e for e in before.edits if not _same(e, edit)] if before else []
            edits.append(edit)
            if len(edits) > MOST:
                raise SpecError(f"{MOST} changes wait already: ask the person to decide on those first")
            whole = Proposal(
                before.number if before else self.turn + 1,
                step,
                opened.file.name,
                edits,
                _both(before.why if before else "", _words(asked.get("why"), WHY)),
                _words(asked.get("assistant"), 40),
            )
            self._check(loaded, opened, whole)
            self.now = whole
            self.turn += 1
            return self.shown()

    # ---------------------------------------------------------------- the card
    def shown(self) -> dict:
        """The proposal; {"number": 0} where there is none."""
        it, ws = self.now, self.ws
        if it is None:
            return {"number": 0}
        out: dict[str, Any] = {
            "number": it.number, "turn": self.turn, "step": it.step, "model": _label(it.step), "file": it.file, "state": it.state,
            "why": it.why, "assistant": it.assistant, "scenario": it.scenario, "stale": "", "shared": [], "name": "",
            "edits": [
                {"do": e.do, "term": e.number, "was": e.was, "now": e.now, "label": e.label or e.called, "starts": e.starts, "alike": e.alike}
                for e in it.edits
            ],
        }  # fmt: skip
        if it.state != OPEN:
            return out
        try:
            loaded = ws._loaded()
            opened = _opened(ws, loaded, it.step)
            _edited(plain(read(opened.file)), it.edits)
            out["shared"] = _also_read_by(loaded, opened.file, it.step)
            out["name"] = _free_name(ws, loaded, it)
        except ChoicegraphError as exc:
            out["stale"] = str(exc)
        return out

    def decide(self, said: Mapping[str, Any]) -> dict:
        """{number, turn: those of the card that was read, act: save, try or discard, name: of the scenario, starts: {"CHANGE/START":
        the value that the person typed}}."""
        ws, it = self.ws, self.now
        with ws._at_once():
            if it is None or it.state != OPEN or (said.get("number"), said.get("turn")) != (it.number, self.turn):
                raise EditError("the proposal changed since the page read it; it has been read again")
            act = said.get("act")
            if act == "discard":
                it.state = DISCARDED
            elif act in ("save", "try"):
                its = replace(it, edits=_with_starts(it.edits, said.get("starts") or {}))
                loaded = ws._loaded()
                opened = _opened(ws, loaded, it.step)
                if it.checked != ws._files_signature():
                    self._check(loaded, opened, its)
                if act == "save":
                    self._save(loaded, opened, its)
                    it = replace(its, state=SAVED)
                else:
                    name = _free(ws, said.get("name"))
                    self._try(loaded, opened, its, name)
                    it = replace(its, state=TRIED, scenario=name)
            else:
                raise EditError(f"a proposal is saved, tried or discarded, not {act!r}")
            self.now = it
            self.turn += 1
            return {**self.shown(), "changes": ws.changes()}

    # ---------------------------------------------------------------- writing
    def _log(self, it: Proposal) -> Any:
        return change_log.written(self.ws.root, change_log.CHAT, it.why, {"assistant": it.assistant})

    def _save(self, loaded: "_Loaded", opened: "_Opened", it: Proposal) -> None:
        ws = self.ws
        pkg, spec, csv_ = ws._spec_of(it.step, it.file)
        made = [own_change(spec, lambda text: _edited(text, it.edits), pkg, ws.root)]
        if rows := _rows(it.edits):
            made += model_numbers.plan(ws, loaded, _label(it.step), (pkg, spec, csv_), "add_rows", {"rows": rows})
        with self._log(it), ws.session.edit_of(ws._page(it.step, it.file)):  # which Undo takes back whole
            ws._write(made)

    def _try(self, loaded: "_Loaded", opened: "_Opened", it: Proposal, name: str) -> None:
        ws, texts = self.ws, Texts()
        says = f"{it.why.rstrip('.')}. {_in_words(it)}".removeprefix(". ")
        for rel, text in _scenario(ws, loaded, opened, it, name, says).items():
            path = ws.root / scenarios.FOLDER / rel
            if path.exists():
                raise EditError(f"there is a file {scenarios.FOLDER}/{rel} already: give the scenario another name")
            texts.put(path, text)
        with self._log(it):
            ws._write_if_it_loads(texts.changes, ws.session.write)

    def _check(self, loaded: "_Loaded", opened: "_Opened", it: Proposal) -> None:
        """Refuse what the project would not run with."""
        from ..core.check.graph import describe

        name, ws = "proposed_edit", self.ws
        signature = ws._files_signature()
        with tempfile.TemporaryDirectory() as made:
            folder = Path(made).resolve()
            for rel, text in _scenario(ws, loaded, opened, it, name, "a proposed edit").items():
                (folder / rel).parent.mkdir(parents=True, exist_ok=True)
                (folder / rel).write_text(text, encoding="utf-8")
            try:
                found = describe(ws.root, flow=loaded.decl.flow, scenario=folder / f"{name}.yaml").problems
            except ChoicegraphError as exc:
                raise SpecError(_said(str(exc))) from None
        had = {_said(str(p)) for p in loaded.graph.problems}
        # the same of each step that reads the spec is said once
        new = {p.rpartition(": ")[2].partition(", which")[0]: p for p in (_said(str(q)) for q in found) if p not in had}
        if new:
            raise SpecError("\n".join(list(new.values())[:3]))
        it.checked = signature


# --------------------------------------------------------------------------- what a change is
def terms_of(ws: "Workspace", step: str) -> tuple[list[tuple[int, str, str, bool]], list[str]]:
    """The terms of a model's utility as the chat is told of them, each (number, text, what it is called, whether it is on), and its
    alternatives. Nothing where the model has no such list."""
    its = ws.step(step).get("model")
    if not its or its["key"] is None or its["problem"]:
        return [], []
    labels = (its["sheet"] or {}).get("labels") or []
    on = [(i + 1, t["text"], labels[i] if i < len(labels) else t["comment"], True) for i, t in enumerate(its["terms"])]
    off = [(len(on) + i + 1, t["text"], t["comment"], False) for i, t in enumerate(its["off"])]
    return [*on, *off], list(its["alternatives"])


def _opened(ws: "Workspace", loaded: "_Loaded", step: str) -> "_Opened":
    opened = ws.opened(loaded, step, None)
    if opened is None or opened.view.key is None or opened.view.problem:
        raise SpecError(f"{_label(step)} has no list of utility terms that can be changed here")
    return opened


def _edit(opened: "_Opened", asked: Mapping[str, Any]) -> Edit:
    do, label = str(asked.get("do") or ""), _words(asked.get("label"), LABEL).lstrip("# ")
    if do not in DO:
        raise SpecError(f"do is {', '.join(DO)}, not {do!r}")
    view = opened.view
    number, listed = int(asked.get("term") or 0), [str(t) for t in asked.get("listed") or []]
    have = [t.text for t in (*view.terms, *view.off)]
    if listed and [one_line(t) for t in listed] != [one_line(t) for t in have]:
        raise SpecError("the terms have changed since coefficients listed them: ask coefficients again")
    formula = one_line(_split_comment(str(asked.get("formula") or "").strip().removeprefix("- "))[0])
    was, place = "", -1
    if do == ADD:
        number = 0  # small models give one; a new term goes last, whatever it is
    else:
        if not 1 <= number <= len(have):
            raise SpecError(f"term is the number of one of the {len(have)} terms that coefficients lists, not {number}")
        on = number <= len(view.terms)
        if do == ON and on or do != ON and not on:
            raise SpecError(f"term {number} is {'on already' if on else 'switched off: switch_on it first'}")
        term = (*view.terms, *view.off)[number - 1]
        was = term.text
        order = sorted((*view.terms, *view.off), key=lambda t: t.lines)
        place = next(i for i, t in enumerate(order) if t is term)
    if do in (OFF, ON):
        if formula and formula != one_line(was):
            raise SpecError(f"{do} leaves the formula as it is: leave formula out, or do is change")
        return Edit(do, number, place, was, "" if do == OFF else was, label)
    if not formula:
        like = f", written as term 1 is: {one_line(have[0])}" if have else ""
        raise SpecError(
            f"formula is missing. It is the whole new term{like}"
            + (
                ". Give its coefficient a name that the model does not have, and its value in start"
                if do == ADD
                else ""
            )
        )
    if do == CHANGE and formula == one_line(was):
        raise SpecError(f"term {number} says that already")
    formula, start = _by_alternative(opened, formula, str(asked.get("start") or "").strip())
    rows, starts = _new_rows(opened, formula, start, f"{label} {asked.get('why') or ''}")
    return Edit(do, number, place, was, formula, label, rows=rows, starts=starts, alike=_alike(opened, formula))


def _by_alternative(opened: "_Opened", formula: str, start: str) -> tuple[str, str]:
    """A new coefficient for one alternative, as small models write it, in the way of a spec: p.new[walk] * x, or
    p.new[alt] * x * (alt == 'walk'), with start -0.5, is p.new[alt] * x with start walk=-0.5."""
    have, codes = {r.name for r in opened.view.rows}, {a.lower(): a for a in opened.view.alternatives}
    new = [m for m in _COEFFICIENT.finditer(formula) if m[1] not in have and m[2]]
    if len(new) != 1 or not _BARE.fullmatch(start) or re.search(r"[+]|\s-\s", formula):
        return formula, start
    keys = [k.strip() for k in new[0][2].split(",")]
    if codes.keys() & {k.strip("'\"").lower() for k in keys}:
        named = [k for k in keys if k.strip("'\"").lower() in codes]
        text = (
            formula[: new[0].start(2)] + ", ".join("alt" if k in named else k for k in keys) + formula[new[0].end(2) :]
        )
    elif "alt" in keys and (test := _OF_ALTERNATIVES.search(formula)):
        named = [m[1] for m in _ONE_ALTERNATIVE.finditer(test[0])]
        text = formula[: test.start()] + formula[test.end() :]
        if test[0].lstrip().startswith("and") and re.search(r"\bor\b", text):
            return formula, start
    else:
        return formula, start
    of = [codes.get(k.strip("'\"").lower(), "") for k in named]
    return (text, ", ".join(f"{a}={start}" for a in of)) if all(of) and "alt ==" not in text else (formula, start)


_BARE = re.compile(r"[-+]?[\d.]+(?:[eE][-+]?\d+)?")
_ONE_ALTERNATIVE = re.compile(r"\balt\s*==\s*(['\"]?\w+['\"]?)")
_OF_ALTERNATIVES = re.compile(
    rf"\s*(?:\*|\band\b)\s*(?:\(\s*{_ONE_ALTERNATIVE.pattern}(?:\s+or\s+{_ONE_ALTERNATIVE.pattern})*\s*\)|{_ONE_ALTERNATIVE.pattern})"
)


def _new_rows(
    opened: "_Opened", formula: str, start: str, says: str
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """The rows of a coefficient that the formula names and the model does not have, and the values that it starts at."""
    view = opened.view
    have = {r.name for r in view.rows}
    reads = {m[1]: [k.strip() for k in (m[2] or "").split(",") if k.strip()] for m in _coefficients_in(formula)}
    new = [name for name in reads if name not in have]
    if not new:
        if start:
            raise SpecError(
                "start is for a coefficient that is new, and the model has every one of this formula. The value of one that is "
                "there is changed in a scenario, with write_scenario"
            )
        return [], []
    alternatives = view.alternatives
    name, value = new[0], start if _BARE.fullmatch(start) else "-0.5"
    told = [re.split(r"[\W_]+", text.lower()) for text in (f"{name} {says}", start)]
    named = [a for words in told for a in alternatives if a.lower() in words]
    meant = (named or alternatives or [""])[0]
    sample = f"{meant}={value}" if meant else value
    by_alternative = "alt" in reads[name]
    if len(new) > 1:
        raise SpecError(f"one new coefficient in a term, and this has {len(new)}: {', '.join(new)}")
    if not start:
        raise SpecError(
            f"the model has no coefficient {name}{near(name, have)} If it is meant to be new, give start, the value that it "
            f"begins with: {sample if by_alternative else '-0.5'}".replace("  ", " ")
        )
    if view.coefficients_path is None:
        raise SpecError("this model has no file of coefficients, so a new one can't be added here")
    given: dict[str, str] = {}
    for part in filter(None, (p.strip() for p in re.split(r"[,;]", start))):
        left, equals, value = part.rpartition("=")
        code = left.strip(" []'\"")
        if by_alternative and not equals:
            raise SpecError(
                f"{name}[alt] has a value for each alternative, and the same for all would change no choice. Call propose_edit again with "
                f'start="{sample}", naming the alternatives that are meant; the others get 0. Keep p.{name}[alt] in the formula, with no test of alt. '
                f"The alternatives are {', '.join(alternatives)}"
            )
        if by_alternative:
            code = next((a for a in alternatives if a.lower() == code.lower()), code)
            if code not in alternatives:
                raise SpecError(
                    f"no alternative {code!r}{near(code, alternatives)} They are {', '.join(alternatives)}. Write start as {sample}"
                )
        given[code if by_alternative else ""] = _number(value)
    if not by_alternative and len(given) != 1:
        raise SpecError(f"{name} has one value: {sample.rpartition('=')[2]}")
    columns = [c for c in view.columns if c != "value"] or list(alternatives)
    cells = {**dict.fromkeys(columns, "0"), **given} if by_alternative else {"value": given[""]}
    keys = [k for k in reads[name] if k != "alt"]
    index = _index_like(opened, keys) if keys else [""]
    rows = [{"name": name, **({"index": i} if i else {}), **cells} for i in index]
    return rows, [{"name": name, "alternative": code, "value": value} for code, value in given.items()]


def _index_like(opened: "_Opened", keys: Sequence[str]) -> list[str]:
    """The index of each row of a new coefficient that is read by these keys: those that another one read by the same keys has."""
    view = opened.view
    for t in view.terms:
        for m in _coefficients_in(t.text):
            if [k.strip() for k in (m[2] or "").split(",") if k.strip() not in ("", "alt")] == list(keys):
                if its := [r.index for r in view.rows if r.name == m[1] and r.index]:
                    return its
    return ["*"]


def _coefficients_in(formula: str) -> Iterator[re.Match]:
    return _COEFFICIENT.finditer(_TEXT.sub("''", formula))


def _alike(opened: "_Opened", formula: str) -> bool:
    """Whether a term is sure to be the same for every alternative, so that it changes no choice."""
    view = opened.view
    attributes = [p for p in view.parts if p.section == "attributes"]

    def differs(text: str, seen: frozenset[str] = frozenset()) -> bool:
        text = _TEXT.sub("''", text)
        if re.search(r"\[[^\]]*\balt\b[^\]]*\]|\balt\b", text):
            return True
        for name in _NAME.findall(text):
            head, dot, _ = name.partition(".")
            if head == "p" or name in seen:
                continue
            if its := [p for p in attributes if p.name == name]:
                if any(p.under or differs(p.text, seen | {name}) for p in its):
                    return True
            elif dot and view.alternatives_from and head not in _OF_THE_CHOOSER:  # such as the place that may be chosen
                return True
            elif not dot and view.alternatives_from and name not in _WORDS:
                return True
        return False

    return not differs(formula)


_WORDS = {"and", "or", "not", "in", "if", "else", "True", "False", "min", "max", "where", "clip", "log", "exp", "abs"}


def _same(one: Edit, other: Edit) -> bool:
    """Whether a change takes the place of one that waits: of the same term, or a new term told better."""
    if other.do != ADD:
        return one.place == other.place
    names = {r["name"] for r in other.rows}
    return one.do == ADD and (one.now == other.now or bool(names & {r["name"] for r in one.rows}))


def _with_starts(edits: Sequence[Edit], typed: Mapping[str, Any]) -> list[Edit]:
    """The changes with the values that the person typed in place of the AI's."""
    out = []
    for i, e in enumerate(edits):
        starts, rows = [dict(s) for s in e.starts], [dict(r) for r in e.rows]
        for k, s in enumerate(starts):
            if (value := typed.get(f"{i}/{k}")) is None:
                continue
            try:
                s["value"] = _number(str(value)) or _number("none")
            except EditError:
                raise EditError(
                    f"{str(value).strip() or 'A blank'!r} is not a number".replace("'A blank'", "A blank")
                ) from None
            for r in rows:
                if r["name"] == s["name"]:
                    r[s["alternative"] or "value"] = s["value"]
        out.append(replace(e, starts=starts, rows=rows))
    return out


# --------------------------------------------------------------------------- the files with the changes made
def _also_read_by(loaded: "_Loaded", spec: Path, step: str) -> list[str]:
    """The other models that a change of this spec changes: those of the same terms, and those that read its logsums."""
    from ..core.packages.step_dependencies import node_id

    reads = loaded.graph.spec_files
    return [
        _label(sid)
        for sid, (package, index) in loaded.ids.items()
        if sid != step and any(f.resolve() == spec.resolve() for f in reads.get(node_id(package, index), ()))
    ]


def _in_words(it: Proposal) -> str:
    """What the changes are, for the scenario that has them."""
    out = []
    for e in it.edits:
        its = f"term {e.number}{f' ({e.called})' if e.called else ''}"
        start = ", ".join(f"{s['alternative']} {s['value']}".strip() for s in e.starts)
        said = {CHANGE: f"{its} is now {e.now}", ADD: f"new term {e.now}", OFF: f"{its} is off", ON: f"{its} is on"}[
            e.do
        ]
        out.append(said + (f", starting at {start}" if start else ""))
    return f"{_label(it.step)}: {'; '.join(out)}"


def _edited(text: str, edits: Sequence[Edit]) -> str:
    """The text of a spec with them made. Refused where a term is no longer what it was."""
    for e in (e for e in edits if e.do == CHANGE):
        text = edit_terms(text, "set_term", _at(text, e), e.now, e.was, e.label or None)
    for e in (e for e in edits if e.do in (OFF, ON)):
        text = edit_lines(text, e.do, [{"index": _at(text, e), "expect": e.was}])
    for e in (e for e in edits if e.do == ADD):
        text = edit_terms(text, "add_term", None, e.now, None, e.label or None)
    return text


def _at(text: str, e: Edit) -> int:
    """Where a term is among those that are on, or off. Changing and switching terms keeps the order of all of them."""
    from ..core.editing.spec_edits import _lines_of

    lines, on = _lines_of(text), e.do != ON
    if e.place >= len(lines) or lines[e.place].on != on or lines[e.place].text != e.was:
        raise EditError("the terms of this model have changed since the AI read them, so this can't be saved")
    return sum(x.on == on for x in lines[: e.place])


def _rows(edits: Sequence[Edit]) -> list[dict[str, str]]:
    return [r for e in edits for r in e.rows]


def _scenario(
    ws: "Workspace", loaded: "_Loaded", opened: "_Opened", it: Proposal, name: str, says: str
) -> dict[str, str]:
    """The files of a scenario that is the project with these changes, by their paths in the folder of scenarios."""
    pkg, spec, csv_ = ws._spec_of(it.step, it.file)
    texts = {spec: _edited(plain(read(spec)), it.edits)}
    if rows := _rows(it.edits):
        # A scenario's copy of a CSV is read whole, so it has what the project's `coefficients:` changes in it
        from ..core.editing.spec_edits import edit_rows

        if csv_ is None:
            raise EditError("the model has no file of coefficients, so a new one can't be added")
        table = pkg.relative(csv_)
        text = _csv_of(*model_numbers.rows_of(ws, loaded, pkg, csv_)) if table in pkg.changed else plain(read(csv_))
        for row in rows:
            text = edit_rows(text, "add_rows", None, None, row)
        texts[csv_] = text
    out = {f"{name}/{pkg.name}/{pkg.relative(path).as_posix()}": text for path, text in texts.items()}
    return {f"{name}.yaml": to_yaml({"description": says, "specs": name}), **out}


def _csv_of(columns: Sequence[str], rows: Sequence[Row]) -> str:
    out = io.StringIO()
    write = csv.writer(out, lineterminator="\n")
    write.writerow(["name", "index", *columns, NOTE])
    write.writerows([r.name, r.index, *(r.values.get(c, "") for c in columns), r.note] for r in rows)
    return out.getvalue()


def _free_name(ws: "Workspace", loaded: "_Loaded", it: Proposal) -> str:
    """A name for the scenario that it is tried in."""
    have, usual = set(scenarios.names(loaded.decl.chain)), f"{_label(it.step)}_edit"
    folder = ws.root / scenarios.FOLDER
    names = (usual if n == 1 else f"{usual}_{n}" for n in range(1, 1000))
    return next(n for n in names if n not in have and not (folder / n).exists())


# --------------------------------------------------------------------------- words
def _said(problem: str) -> str:
    """A problem of check without where its file is: that is a copy which is gone by then, and its lines are not the project's."""
    text = re.sub(r"(?:[^\s:'\"]*[\\/])?([\w.-]+\.(?:yaml|csv))(?::\d+)*", r"\1", problem)
    return " ".join(text.split())


def _words(given: object, most: int) -> str:
    """One line of plain text, cut where it is long."""
    text = " ".join(str(given or "").split())
    return text if len(text) <= most else f"{text[: most - 1].rstrip()}…"


def _both(one: str, other: str) -> str:
    """What was asked for with the changes that wait, and with one more: said once where it is the same."""
    return one or other if not other or other in one else other if one in other else _words(f"{one}; {other}", WHY)


def _label(step: str) -> str:
    return step.partition(".")[2]
