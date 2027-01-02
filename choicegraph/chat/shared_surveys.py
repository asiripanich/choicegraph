"""Which surveys the chat may see record by record, and why.

None, unless the person says so in project.yaml (`ai_chat: {share_surveys: [NAME]}`, core.settings.ai_chat), or every table of the
survey is one that its publisher lets anyone pass on. That second permission belongs to the files, not to the project, so that a
copy of an example with other tables in their place shares nothing: a table is known by the sha256 of its file. The tables of the
Brisbane example that `choicegraph fetch` brings are listed here; one built from its sources has `open-data.yaml` beside its tables
(examples/brisbane/build.py).
"""

from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .._yaml import load_yaml, model_file
from ..core.packages.declarations import Declarations
from ..core.settings import ai_chat
from ..core.settings.project_settings import ProjectDecl
from ..core.steps.steps import ModelStep
from ..core.tables import table_formulas as cexpr
from ..core.world.inputs import table_file
from ..errors import ChoicegraphError, SpecError

MARK = "open-data.yaml"  # beside the tables: credit: who made them and the licence, asks: , tables: {file: sha256}
MOST = 50  # records that one question gets
# a column, by its name, that says where somebody is or who, beside what the declarations say (`located`)
WHERE = re.compile(
    r"(^|_)(lat|lon|lng|latitude|longitude|xcoord|ycoord|address|postcode|suburb)(_|$)|^[xy]$|^escort_participants$",
    re.I,
)


@dataclass(frozen=True)
class Open:
    """A survey that anyone may pass on, as its publisher says."""

    credit: str
    asks: str
    tables: frozenset[str]  # the sha256 of each of its files


BRISBANE = Open(
    "the South East Queensland Travel Survey, (c) State of Queensland (Department of Transport and Main Roads), CC BY 4.0",
    "The survey is public and names nobody. Do not try to find out who answered it.",
    frozenset(
        {  # release brisbane-2 of choicegraph-data: households, persons, tours, trips, joint_tour_participants
            "88094a7759ef9f105a8966ecee0e5ce0137ab92cff5432beefca378f2faa7303",
            "f905b314ad538e42ccc4cb5e22f7dc9a2ca3eb3bde1ebbca743718b8781e49d1",
            "af7e13f6de1a455e66cf1b806896c860d56571ab51911f5496e004ae82ec299e",
            "e6181c13f11017c9d0638331136d441dfae130726cac601ecf2233691107703b",
            "971617dda23f106d9530051d3dcb315351d2b80b9ed593a177ce6c44a34739d3",
        }
    ),
)


class Shares:
    """What the person of a project shares with an AI chat. Asked each time, so that a change of project.yaml counts at once."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def why(self, survey: Path) -> str:
        """Why the chat may see the records of the survey in this folder, in words for the person; "" where it may not."""
        if survey.name in ai_chat.of(self.root).surveys:
            return f"The person shares them: project.yaml says {ai_chat.shares_survey(survey.name)}."
        found = self.open(survey)
        return "" if found is None else f"They are open data: {found.credit}. {found.asks}"

    def open(self, survey: Path) -> Open | None:
        """The open survey that the tables of this folder are, every one of them unchanged; None where one is another's."""
        try:
            files = own_tables(survey, self.root).values()
            if not all(files):
                return None
            there = [file for file in files if file is not None]
            sums = {_sha256(file) for file in there}
            marks = [BRISBANE, *filter(None, map(_mark, {file.parent for file in there}))]
        except (ChoicegraphError, OSError, ValueError):
            return None
        return next((m for m in marks if sums and sums <= m.tables), None)


def own_tables(survey: Path, root: Path) -> dict[str, Path | None]:
    """The survey's tables that are not the project's own, which hold what was observed, and the file of each; None for one that
    a function of the survey makes, as nothing says what it holds."""
    ours, theirs = ProjectDecl.load(root), ProjectDecl.load(survey)
    mine = {table_file(d, ours.root, ours.options).resolve() for d in ours.inputs.values() if d.file is not None}
    out: dict[str, Path | None] = {}
    for name, d in theirs.inputs.items():
        if d.file is None or d.python is not None:
            if name not in ours.inputs or ours.inputs[name] != d:
                out[name] = None
            continue
        file = table_file(d, theirs.root, theirs.options).resolve()
        if file not in mine and file.is_file():
            out[name] = file
    return out


def located(decl: Declarations) -> set[str]:
    """The names of the columns that hold an id or a zone, of whichever table: keys and links, what od: and skim() take for a
    place, and what a formula hands on from one of these, as `tour_origin: where(at_work, workplace_zone_id, home_zone_id)`
    does."""
    found = {link.name for link in decl.links.values()}
    found |= {
        decl.entities[e].key for link in decl.links.values() for e in (link.source, link.target) if e in decl.entities
    }
    formulas = [(name, text) for entity in decl.entities.values() for name, text in entity.derived.items()]
    texts = [text for _, text in formulas]
    steps = (s for package in decl.packages.values() for s in package.steps if isinstance(s, ModelStep))
    for step in steps:
        for part in model_file(Path(step.target))[:2]:
            for key, value in _entries(part):
                if key == "derived" and isinstance(value, dict):
                    formulas += [(str(n), str(text)) for n, text in value.items()]
                elif key == "od" and isinstance(value, dict):
                    found |= {str(v).rpartition(".")[2] for k, v in value.items() if "period" not in str(k)}
                elif isinstance(value, str):
                    texts.append(value)
    for text in texts:
        for call in ast.walk(_tree(text)) if "skim(" in text else ():
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "skim":
                found |= {n for end in call.args[2:] for n in _handed_on(end)[0]}
    handed = [(name, *_handed_on(_tree(str(text)))) for name, text in formulas]
    matrices: set[str] = set()  # those whose values are zones, such as the best station between two places
    while True:
        before = len(found), len(matrices)
        for name, columns, skims in handed:
            if name in found:
                found |= columns
                matrices |= skims
            elif columns & found or skims & matrices:
                found.add(name)
        if before == (len(found), len(matrices)):
            return found


def _entries(value: Any, key: object = "") -> Iterator[tuple[object, Any]]:
    """Every (key, value) of a model's file, at whatever depth."""
    yield key, value
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _entries(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _entries(v, key)


def _tree(text: str) -> ast.AST:
    """A formula's tree; an empty one for a text that is none, such as a description."""
    try:
        return cexpr.parse(text)
    except SpecError:
        return ast.Constant(None)


def _handed_on(tree: ast.AST) -> tuple[set[str], set[str]]:
    """The columns, and the skim matrices, whose own values a formula can give: not those that it only tests or counts with."""
    if isinstance(tree, ast.Name):
        return {tree.id}, set()
    if isinstance(tree, ast.Attribute):
        constant = isinstance(tree.value, ast.Name) and tree.value.id == "c"
        return (set() if constant else {tree.attr}), set()
    if not isinstance(tree, ast.Call) or not isinstance(tree.func, ast.Name):
        return set(), set()
    call = tree.func.id
    if call == "skim":
        matrix = tree.args[0]
        return set(), {str(matrix.value)} if isinstance(matrix, ast.Constant) else set()
    values = tree.args[1:] if call in ("where", "sum", "mean") else tree.args if call in ("min", "max") else []
    found = [_handed_on(value) for value in values]
    return {c for columns, _ in found for c in columns}, {m for _, skims in found for m in skims}


def _mark(folder: Path) -> Open | None:
    file = folder / MARK
    if not file.is_file():
        return None
    said = load_yaml(file.read_text(encoding="utf-8"))
    if not isinstance(said, dict) or not isinstance(said.get("tables"), dict) or not said.get("credit"):
        return None
    return Open(str(said["credit"]), str(said.get("asks") or ""), frozenset(map(str, said["tables"].values())))


def _sha256(file: Path) -> str:
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()
