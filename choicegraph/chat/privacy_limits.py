"""What an AI chat is not told, and why: the limits of `choicegraph mcp` on telling of single households, people or places.

An answer of a chat goes to the company behind the AI assistant, so it is of many: no group, row or number of fewer than FEW, no
group that is picked by an id or a zone, no smallest or largest value, and no folder of this computer. What is refused or left out
says why, and asks the AI to tell the person. These limits keep the answers to totals. They are not a guarantee of privacy: the
totals of two groups that differ by a few can still be taken from each other.

Whatever else gives a chat numbers of a project is to go by these too. A survey that the person shares is the one thing that
they do not hold (chat.shared_surveys).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from ..core.compare_results.row_kinds import About
from ..core.compare_results.rows import HANDFUL as FEW
from ..core.packages.declarations import HOUSEHOLDS, PERSONS, Declarations
from ..core.settings import segments
from ..core.tables import table_formulas as cexpr
from ..core.world.links import partitioned_entities
from ..errors import SpecError
from ..ui.plain_names import plain_name

if TYPE_CHECKING:
    from ..ui.compare_results import Dashboard

__all__ = ["FEW", "Withheld", "answer", "columns", "group", "no_paths"]

PLACES = re.compile(r"zone|\btaz|_taz|maz\b|(^|[._])id$", re.IGNORECASE)  # a column, by its name, of places or of ids
APP = "The person can see it in the app on their own computer (open_app), which has no such limit."
APP_YOU = 'To see it, say "open it in the app": the app on your computer has no such limit.'
TELL = "Tell the person that choicegraph would not show this, and why. Do not try another group, table or sample to get at it."
LEFT_OUT = f"Some rows are not shown, to protect privacy: fewer than {FEW} are behind each of them."


BY = "A group of the chat goes by what is known of people and households, such as age or income."
ZONES = "A group that goes by a district of the zones, the person can write in segments.yaml."
ZONES_YOU = "A group that goes by a district of the zones, you can write in segments.yaml."
OF_ZONE = "which is of a zone"


class Withheld(SpecError):
    """What the chat is not told. why: what would be told of, in words for the person; instead: what they can do."""

    def __init__(self, why: str, instead: str = APP) -> None:
        self.why, self.instead = why, instead
        super().__init__(f"Not shown, to protect privacy: {why}. {instead} {TELL}")

    def card(self) -> str:
        """The same for the person who reads it in the chart: what would be told of, and what they can do."""
        return f"{self.why[0].upper()}{self.why[1:]}. {self.instead.replace(APP, APP_YOU).replace(ZONES, ZONES_YOU)}"


# --------------------------------------------------------------------------- who a group is of
def columns(decl: Declarations, name: str, segment: segments.Segment, strict: bool = False) -> None:
    """Refuse a group that reads an id or a zone: it picks single households, people or zones, also where it holds many (all but
    one zone, taken from everyone, is that zone). strict: a group that the chat itself names, which reads no column of the zones
    either, as a value of one can be one zone's own."""
    divided = partitioned_entities(decl)
    places = About.of(decl)
    for table, text in segment.filters.items():
        tree = cexpr.parse(text)
        for column in sorted(cexpr.names(tree) | cexpr.paths(tree)):
            what = _picks(decl, divided, places, table, column, strict)
            if what:
                other = ZONES if what == OF_ZONE else APP
                raise Withheld(f"the group {name} goes by {column}, {what}", f"{BY} {other}")


def _picks(decl, divided, places: About, table: str, column: str, strict: bool) -> str:
    """What the column picks out, in words, or "" for one that a group may go by."""
    if table not in decl.entities or decl.resolve_path(table, column) is None:
        # a column that a step makes, which entities.yaml does not declare: by its name
        return "which is an id or a zone by its name" if PLACES.search(column) else ""
    if places.place(table, column) is not None:
        return "which holds a zone"
    links, (of, last) = _way(decl, table, column)
    link = decl.link(of, last)
    if last == decl.entities[of].key or (link is not None and not link.many and link.target in divided):
        return "which is an id"
    if strict and any(passed not in divided for passed, _ in (*links, (of, last))):
        return OF_ZONE
    if of in divided and PLACES.search(last):
        return "which is an id or a zone by its name"
    return ""


def _way(decl: Declarations, table: str, column: str) -> tuple[list[tuple[str, str]], tuple[str, str]]:
    """The links that lead to the values of a column, and the column that holds them (core.result_tables.value_names.way)."""
    from ..core.result_tables.value_names import way

    *links, last = way(decl, table, column)
    return links, last


def _size(dashboard: "Dashboard", run: str, name: str, filters: Mapping[str, str]) -> None:
    """Refuse a group that holds a few households or persons in the run, or all but a few of them."""
    rows = dashboard.board.of_table(run, HOUSEHOLDS, lambda index: index.rows(index.masks(dict(filters))))
    for table in dict.fromkeys((HOUSEHOLDS, PERSONS, *filters)):
        if table not in rows:
            continue
        kept, total = rows[table]
        what = plain_name(table).lower()
        if kept < FEW:
            raise Withheld(f"the group {name} holds fewer than {FEW} {what}", f"A larger group can be shown. {APP}")
        if 0 < total - kept < FEW:
            raise Withheld(
                f"all but fewer than {FEW} {what} are in the group {name}, so its numbers, beside everyone's, would tell of those few"
            )


def group(dashboard: "Dashboard", name: str, segment: segments.Segment, strict: bool = False) -> None:
    """Refuse a group that the chat is about to name or to change something for. Its size is that in the newest run of the project
    as it is; where there is none yet, it is looked at when an answer is of it (`answer`)."""
    columns(dashboard.workspace._loaded().declarations, name, segment, strict)
    plain = [
        r
        for r in dashboard.board.runs()
        if r["kind"] in ("run", "seeds") and not r["study"] and not r["scenario"] and r["filters"]
    ]
    if plain:
        _size(dashboard, max(plain, key=lambda r: str(r["ended"] or ""))["name"], name, segment.filters)


def answer(dashboard: "Dashboard", have: Mapping[str, Mapping], names: Iterable[str], segment: str = "") -> None:
    """Refuse an answer that would be of a few: of a run of fewer than FEW households, of a scenario that changes something for a
    group that can't be told of, or of such a group as its segment. names: the runs that the answer is of; have: the runs that have
    results, by name (results._finished)."""
    from . import project_summary  # which asks `columns` of each segment

    ws = dashboard.workspace
    asked = [*dict.fromkeys(filter(None, names))]
    groups = {run: [*(have[run]["groups"]), *([segment] if segment else [])] for run in asked}
    for run in asked:
        households = (project_summary.run_of(ws, run.partition("/")[0]) or {}).get("households")
        if households is not None and households < FEW:
            raise Withheld(
                f"the run {run} holds fewer than {FEW} households",
                f"A run of more households can be shown. {APP}",
            )
    if not any(groups.values()):
        return
    loaded = ws._loaded()
    written = segments.read(loaded.decl.chain)
    for run, names_of in groups.items():
        for name in dict.fromkeys(names_of):
            if name not in written:
                if name == segment:
                    continue  # the caller says which there are
                raise Withheld(
                    f"the run {run} changes something for the group {name} alone, which segments.yaml does not have any more, "
                    "so nobody can tell how many it holds"
                )
            columns(loaded.declarations, name, written[name])
            if not have[run]["filters"]:
                raise Withheld(f"the run {run} keeps no tables, so the group {name} can't be counted")
            _size(dashboard, run, name, written[name].filters)


# --------------------------------------------------------------------------- folders of this computer
_ROOT = r"(?:[A-Za-z]:[\\/]|\\\\|~[\\/]|(?:\.\.[\\/])+)"
_QUOTED = re.compile(rf"""(['"])((?:{_ROOT}|/)[^'"\n]*?)\1""")
_BARE = re.compile(
    rf"""(?<![\w.:/\\*\]-])(?:{_ROOT}|/(?=[^\s/'"]+/))"""  # where an absolute path, or one that goes up, starts
    r"""(?:[^\\/\n'":]*[\\/]+)*"""  # its folders
    r"""(?:[^\\/\n'":]*\.\w{1,8}(?!\w)|[^\\/\s'":,;()]*)"""  # and its last name: of a file, or a folder
)


def _last(path: str) -> str:
    name = re.split(r"[\\/]+", path.rstrip("\\/"))[-1]
    return name if "." in name.strip(".") else "a folder of this computer"


def no_paths(text: str) -> str:
    """The text with each path cut to the name of its file: the folders of a computer name people, clients and projects."""
    text = _QUOTED.sub(lambda m: f"{m[1]}{_last(m[2])}{m[1]}", text)
    return _BARE.sub(lambda m: _last(m[0]), text)
