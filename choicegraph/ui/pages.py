"""The pages of settings that the app shows, each a few groups of rows (settings.py has the row, and writes what is typed).

    page(ws, "constants")  ->  {"page", "title", "says", "file", "groups": [{"title", "says", "rows", "add"}]}

`add` is what a group can get more of: the file, the path that a new name goes under, and what the boxes ask for.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

from ..core.tables import constants
from ..errors import SpecError
from . import settings_changed
from .files import plain, read
from .history import ORDER, _raw
from .settings import GONE, held, note_at, row_of, schema_at, value_at

if TYPE_CHECKING:
    from .workspace import Workspace, _Loaded

_CONSTANT = re.compile(r"(?<![\w.])c\.([A-Za-z_]\w*)")  # c.costPerMile, in a formula


def page(ws: "Workspace", name: str) -> dict:
    """One page of settings, as the files are now."""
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
                    control={"kind": "number"},
                    note=note_at(own_text, at), about=about if n == 0 else "", own=under is GONE,
                    used=readers.get(name, []) if n == 0 else None,
                )
            )  # fmt: skip
    add = {"what": "constant", "file": file, "path": [], "name": "name", "value": "number", "note": "unit and meaning"}
    return {
        "title": "Constants",
        "says": "Numbers that the formulas read by name, as c.costPerMile.",
        "file": file,
        "groups": [_group(rows, add=add)],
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


PAGES: dict[str, Callable[["Workspace", "_Loaded"], dict]] = {"constants": _constants}
