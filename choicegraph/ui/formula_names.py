"""Every name that a formula of a model can read, for the list that opens while one is written, and how each name shows
in a formula: in a word or two, coloured by whose data it is.

A name is a place and a column, `household.income`. A model has few places: its choosers (`chooser.`), the rows they are
linked to (`household.`), the zones that od: names (`orig.`, `dest.`), the skims between those (`od.`, `do.`) and the table
that its options are rows of (`alt.`). The answer says where each leads, what may be typed for it (`hh.` where a household
chooses; the file keeps the long form), and every column of its table, once for all places of one table. Beside them stand
the names that the spec makes itself (prepared columns, attributes, logsums), the constants and the functions. A formula
of prepare: is on the choosers: their own columns have no place before them, and a linked row's is the path of links to it.

`mark` says how the names that a spec reads already show. The words are those of words.yaml: `pills:` for a column, `whose:`
for a table. A name without them shows as it is written, tidied, so nothing depends on the file.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any, TypeAlias

from ..core.editing.files import plain, read
from ..core.editing.spec_parts import ATTRIBUTES, PREPARE, alternatives_of, covers, sets_of
from ..core.packages.run_order import label_in
from ..core.packages.step_dependencies import stored
from ..core.tables import constants
from ..core.tables.table_formulas import AGGREGATES
from ..errors import SpecError
from ..spec_expressions import ALT, LEGS, SKIM_NS, ZONE_NS
from ..time_windows import FEATURES
from .plain_names import Words, plain_name
from .settings import note_at
from .step_description import meaning

if TYPE_CHECKING:
    from ..core.editing.spec_parts import Meaning, Names, Part
    from .project_view import Workspace, _Loaded

ZONES = "zones"
SKIMS, CONSTANTS, HERE = "skims", "constants", ""  # whose data a name is, where that is no table's
FIXED = "fixed"  # nobody's: a time of day that the spec says itself
_KEPT = {  # these look the same in every project
    ZONES: {"word": "zone", "icon": "pin", "tint": "zone"},
    SKIMS: {"word": "travel", "icon": "pins", "tint": "travel"},
    CONSTANTS: {"word": "constant", "icon": "lock", "tint": "constant"},
    HERE: {"word": "worked out here", "icon": "spark", "tint": "here"},
    FIXED: {"word": "time of day", "icon": "clock", "tint": "here"},
}
TINTS = 6  # as many tables have a colour of their own: those of whose: first, then as entities.yaml lists them
_WAYS = {  # a leg -> (what it is, what tells it from the other legs that a formula reads)
    "od": ("the way there", "there"),
    "do": ("the way back", "back"),
    "od_back": ("the way there, in the period of the way back", "there, in the period back"),
    "do_out": ("the way back, in the period of the way there", "back, in the period there"),
    "dp": ("on to the main destination", "onward"),
    "ov": ("to the zone on the way", "to the stop"),
    "vd": ("on from the zone on the way", "from the stop"),
    "dv": ("back to the zone on the way", "back to the stop"),
    "vo": ("back from the zone on the way", "back from the stop"),
}
FUNCTIONS = {  # a function -> (how it is written, what it is for)
    "min": ("min(a, b)", "The smaller of two: holds an amount down"),
    "max": ("max(a, b)", "The larger of two: lets an amount start later"),
    "clip": ("clip(x, low, high)", "An amount kept between two values"),
    "where": ("where(condition, then, else)", "One value where it holds, another where not"),
    "log": ("log(x)", "The natural logarithm"),
    "log1p": ("log1p(x)", "The logarithm of 1 + x, which is fine at 0"),
    "exp": ("exp(x)", "e to the power of x"),
    "sqrt": ("sqrt(x)", "The square root"),
    "abs": ("abs(x)", "An amount without its sign"),
    "isnull": ("isnull(x)", "Whether it is empty"),
    "boxcox": ("boxcox(x, lambda)", "The Box-Cox transform: x at 1, its logarithm at 0"),
    "sin": ("sin(x)", "The sine"),
    "cos": ("cos(x)", "The cosine"),
    "left": ("left(text, n)", "The first n letters of a text"),
    "to_number": ("to_number(text)", "The number that a text is"),
    "count": ("count(rows, condition)", "How many of the rows that belong to it"),
    "sum": ("sum(rows, amount)", "An amount added up over the rows that belong to it"),
    "mean": ("mean(rows, amount)", "The average over the rows that belong to it"),
    "any": ("any(rows, condition)", "Whether it holds for one of the rows that belong to it"),
    "skim": ("skim('NAME', 'PERIOD', from, to)", "Travel between two zones in one period"),
}
IN_PREPARE = ("left", "to_number", *sorted(AGGREGATES), "skim")  # those that no term, attribute or condition can use
_PATH = re.compile(r"(?!(?:True|False|None)$)[A-Za-z_]\w*(\.\w+)*")
_FAR = 6  # how often a column that is another one by a new name is followed
# where a formula stands: the entry of prepare: that it is, the table whose column it is, or None among the terms (as yes_no)
_Where: TypeAlias = "Part | str | None"


@dataclass
class Place:
    """What stands before the dot of a name: the table it leads to, and what may be typed for it."""

    name: str  # as the file has it: chooser, household, orig, od. In prepare: a path of links, "" for the choosers' own
    table: str  # whose columns it has; HERE for what the spec makes itself
    typed: list[str]  # all that is taken for it, the one to show first
    says: str
    near: bool  # offered before anything is typed: the first of those that lead to its table
    which: str = ""  # what tells its columns from the same ones of another place: at home, there
    way: tuple[str, ...] = ()  # the links from the choosers to it, as table.link
    over: dict[str, str] = field(default_factory=dict)  # a column -> what the words say of it at this place


def names_of(ws: "Workspace", step_id: str, file: str | None) -> dict:
    """The answer to GET names: all that a formula of this step's spec can read."""
    loaded = ws._loaded()
    opened = ws.opened(loaded, step_id, file)
    if opened is None:
        raise SpecError(f"{step_id} has no spec {file or ''}".rstrip())
    words = Vocabulary(opened.names, loaded.words, [t.text for t in opened.view.terms])
    skims, periods = skims_of(loaded)
    out = words.json(_Filled(loaded, step_id, words.names.chooser), skims, _constants(ws, loaded))
    said = [*words.words.codes.get("period", {})]  # the order of the day, where words.yaml lists the periods
    periods.sort(key=lambda p: said.index(p) if p in said else len(said))
    return {**out, "periods": [{"name": p, "word": words.period(p)} for p in periods]}


class _Filled:
    """What the columns hold when a step runs."""

    def __init__(self, loaded: "_Loaded", step_id: str, chooser: str | None) -> None:
        self.order = list(loaded.ids)
        before = {*self.order[: self.order.index(step_id)]}
        package, index = loaded.ids[step_id]
        graph, writers, self.declared = loaded.graph, loaded.writers(), loaded.declarations
        # what the inputs have, also of a column that a later step writes again
        had = {n.name for n in graph.needs}
        # what a step reads up to this one is there: the step that makes the rows of a table (tours) fills some of their columns
        touched = [t.step for t in graph.touched]
        here = touched.index(node) + 1 if (node := f"s:{package}:{index}") in touched else 0
        had |= {f"{t}.{c}" for t, c in stored(self.declared, {r for t in graph.touched[:here] for r in t.reads})}
        # `table.column` or `table rows` -> the steps that first write it, where none of them runs before this one
        self.later = {c: by for c, by in writers.items() if before.isdisjoint(by) and c not in had}
        given = {*loaded.decl.inputs, *(n.entity for n in graph.needs), chooser}  # the tables that have rows by then
        self.empty = {t for t in self.declared.entities if f"{t} rows" in self.later and t not in given}
        self.made: dict[str, list[str]] = {}  # a table -> what the steps before this one write in it
        for name, by in writers.items():
            table, dot, column = name.partition(".")
            if dot and not before.isdisjoint(by):
                self.made.setdefault(table, []).append(column)

    def waits(self, table: str, *columns: str) -> list[str]:
        """The later steps without which these columns are empty, or what they are worked out from, as they run."""
        out: dict[str, None] = {}
        for t, c in stored(self.declared, {(table, c) for c in columns}):
            out |= dict.fromkeys(self.later.get(f"{t}.{c}", ()))
            if t in self.empty:
                out |= dict.fromkeys(self.later[f"{t} rows"])
        return [label_in(step) for step in sorted(out, key=self.order.index)]


def skims_of(loaded: "_Loaded") -> tuple[list[str], list[str]]:
    """The skims that this machine has, and those that the steps read, as a project without its data has the names of these;
    and the periods that the skims here are of."""
    from ..core.world.skim_catalog import held_periods, store_folders
    from ..skimstore import ALL, is_store

    decl = loaded.decl
    held = held_periods(s for s in store_folders(decl.skims, decl.root, decl.options) if is_store(s))
    read_by = {name for t in loaded.graph.touched for table, name in t.reads if table == SKIMS}
    return sorted({*held} | read_by), sorted({p for some in held.values() for p in some} - {ALL})


def _constants(ws: "Workspace", loaded: "_Loaded") -> list[dict]:
    """Every constant with its value and the comment beside it, of the nearest file that has one."""
    files = [ws.root / constants.FILE, *(x.folder / constants.FILE for x in loaded.decl.chain[1:])]
    texts = [plain(read(p)) for p in files if p.is_file()]
    return [
        _short(name=n, value=v, says=next((note for t in texts if (note := note_at(t, (n,)))), ""))
        for n, v in sorted(loaded.decl.constants.values.items())
    ]


class Vocabulary:
    """The names that one spec can read, and the words they show in."""

    def __init__(self, names: "Names", words: Words, terms: Sequence[str]) -> None:
        self.names, self.words, self.terms = names, words, terms
        self.entities, self.raw = names.declared.entities, names.raw
        self.read = {_head(key) for key in names.found}  # the places that the spec reads already

    # ------------------------------------------------------------------ whose data a name is
    @cached_property
    def whose(self) -> dict[str, dict]:
        """Each table, and what is no table's: the word for one row of it, a short form that may be typed for that, its picture
        and the colour of its names."""
        out: dict[str, dict] = dict(_KEPT)
        linked, n = {link.source for link in self.names.declared.links.values()}, 0
        for table in dict.fromkeys([*self.words.whose, *self.entities]):
            if table not in self.entities:
                continue
            said, alias = self.words.whose.get(table) or {}, self.entities[table].alias
            look = {"word": str(said.get("word") or alias or tidy(_one(table))), "short": str(said.get("short") or "")}
            look["icon"] = str(said.get("icon") or "table")
            if table in _KEPT:
                out[table] = {**look, **_KEPT[table], "word": look["word"]}
            elif said or table in linked:
                n += 1
                out[table] = {**look, "tint": str(n) if n <= TINTS else "here"}
            else:  # a table that only lists what can be chosen, or looked up
                out[table] = {**look, "word": "option", "tint": "option"}
        options = self.options
        if options and options not in out:  # entities.yaml does not declare it yet
            out[options] = {"word": "option", "short": "", "icon": "table", "tint": "option"}
        return out

    @property
    def options(self) -> str | None:
        """The table that the alternatives are rows of. A spec may write them out instead, as a grid of numbers."""
        table = self.raw.get("alternatives_from")
        return table if isinstance(table, str) else None

    def owner(self, found: "Meaning", far: int = 0) -> str:
        """The table whose data a name is: of a column its own, or that of the column it is by a new name; of a formula the one
        table that it reads. HERE when it reads several."""
        if found.kind in ("level of service", "logsum"):
            return SKIMS
        if found.kind == "constant":
            return CONSTANTS
        if found.kind == "fixed":
            return ZONES if found.label == ALT else FIXED
        if found.kind == "alternative's column":
            return self.options or HERE
        if found.column is not None:
            other = self._other(found) if far < _FAR else None
            return self.owner(other, far + 1) if other is not None else found.column[0]
        if found.kind == "timetable" or far >= _FAR:
            return HERE
        held = {self.owner(m, far + 1) for m in self._reads(found)} - {CONSTANTS}
        return held.pop() if len(held) == 1 else HERE

    def _reads(self, found: "Meaning") -> Iterable["Meaning"]:
        """What the names in the formulas behind a name mean."""
        names = self.names
        for part in (names.parts[i] for i in found.parts):
            inside = names.counted(part.tokens, names.home) if part.section == PREPARE else {}
            if inside:  # how many of its rows there are is the choosers' own
                yield names.column_at("", names.home, [""], "")
            yield from (
                names.found[t.ref] for i, t in enumerate(part.tokens) if i not in inside and t.ref in names.found
            )
        for t in found.formula if found.column is None else ():  # of another spec, on the choosers
            if t.kind in ("name", "data"):
                yield names.column_at(t.text, names.home, _path(t.text), "")

    def _other(self, found: "Meaning") -> "Meaning | None":
        """The column that a name is by a new name: a person's `income` whose formula is household.income, or a prepared
        column whose formula is a column of another table."""
        text, table = self._path_of(found), found.column[0] if found.column else self.names.home
        other = self.names.column_at(text, table, _path(text), "") if text else None
        return other if other is not None and other.column is not None and other.column != found.column else None

    def _path_of(self, found: "Meaning") -> str:
        """The name that is all of a column's formula, "" for a formula that works something out."""
        text = "".join(t.text for t in found.formula)
        if found.column is None and len(found.parts) == 1 and self.names.parts[found.parts[0]].section == PREPARE:
            text = self.names.parts[found.parts[0]].text
        return text if _PATH.fullmatch(text) else ""

    def _source(self, found: "Meaning") -> "Meaning":
        """The column that a name is by other names, however often it changed its name, or itself."""
        for _ in range(_FAR):
            other = self._other(found)
            if other is None:
                break
            found = other
        return found

    # ------------------------------------------------------------------ the words of a name
    def mark(self) -> None:
        """Say how each name that the spec reads shows in its formulas."""
        which = {p.name: p.which for p in self.places()}
        for key, found in self.names.found.items():
            found.whose = self.owner(found)
            found.word = _and(self.word(key, found), which.get(_head(key), "") if "." in key else "")
            if column := self._source(found).column:
                found.codes = self.codes(*column)
            elif found.parts or found.formula:
                found.codes = self._gives(ast_of(key), None)[1]

    def word(self, key: str, found: "Meaning", far: int = 0) -> str:
        """A name in a word or two."""
        if found.kind == "fixed":
            return "each alternative" if found.label == ALT else self.period(found.label)
        last, pills = key.rpartition(".")[2], self.words.pills
        table = found.column[0] if found.column else self.owner(found) if key.startswith("alt.") else ""
        said = pills.get(key) or pills.get(f"{table}.{last}") or pills.get(last)
        other = self._other(found) if far < _FAR else None
        of = other.column if other is not None else None
        if said is None and found.column and (link := self.names.declared.link(table, last)) and link.target == ZONES:
            said = f"{self._called(table, last)} zone"
        if other is None or of is None or said and of[1] != last:
            return str(said) if said else tidy(last)
        # a column that the spec takes from another row says which one: the density_index of the home zone
        way = self._way(self.names.home, _path(self._path_of(found))[:-1]) if found.column is None else ()
        place = next((p for p in self.prepared if way and p.way == way), None)
        return _and(str(said or self.word(".".join(of), other, far + 1)), place.which if place else "")

    def period(self, name: str) -> str:
        """A time of day by its name: MD is Midday where words.yaml says so."""
        return str(self.words.codes.get("period", {}).get(name, name))

    def _word_of(self, name: str) -> str:
        found = self.names.about(name)
        return self.word(name, found) if found is not None else tidy(name)

    def _called(self, table: str, link: str) -> str:
        """What a link is called without what says that it is one: home_zone_id is home."""
        said, known = None, self.words
        for words in (known.pills, known.names):
            said = said or words.get(f"{table}.{link}") or words.get(link)
        return tidy(str(said or re.sub(r"(?<=\w)(_zone)?(_id)?$", "", link)))

    # ------------------------------------------------------------------ the places
    def places(self) -> list[Place]:
        """Where the names of the terms, the attributes and the availability are from, the nearest first."""
        raw, mine = self.raw, self.names.chooser
        od: dict = raw["od"] if isinstance(raw.get("od"), dict) else {}
        out: list[Place] = []
        if mine in self.entities:
            out.append(
                Place("chooser", str(mine), [*self._forms(str(mine)), "chooser"], self._chooses(str(mine)), True)
            )
        # an extension's own kind of model, such as accessibility, may go to each zone without a word of it in the spec
        every = raw.get("alternatives_from") == ZONES or bool(raw.get("use") and self.read & {"dest", "od", "do"})
        ends = [r for r in ZONE_NS if od.get(r) is not None or r == "dest" and every]
        near = self.read & {*ends}
        for role in ends if ZONES in self.entities else ():
            word, says = ("", "each zone to choose from") if od.get(role) in (None, "alt") else self._end(str(od[role]))
            which = {"orig": f"at {word}", "dest": "there", "via": "on the way"}[role]
            typed = [word, role] if role == "orig" and word.isidentifier() else [role]
            # with one zone in sight, nothing has to tell it from others
            out.append(Place(role, ZONES, typed, says, True, "" if near <= {role} else which))
        known = {*ends, *(["primary"] if od.get("primary") else [])}
        legs = [leg for leg in SKIM_NS if {*LEGS[leg][:2]} <= known]
        for leg in legs:
            says, which = _WAYS[leg]
            alone = leg == "od" and not {*legs} & self.read - {leg}
            out.append(Place(leg, SKIMS, [leg], says, leg in ("od", "do") or leg in self.read, "" if alone else which))
        options = self.options
        if options in self.entities and options != ZONES:
            out.append(Place("alt", options, ["alt"], "the alternative", True))
        if isinstance(raw.get("logsums"), dict):
            out.append(Place("logsum", HERE, ["logsum"], "the logsum of another choice", True))
        if isinstance(raw.get("sequence"), dict) and raw["sequence"].get("timetable"):
            out.append(Place("tt", HERE, ["tt"], "the time still free in the day", True))
        out += self._linked(mine, {p.table for p in out})
        for p in out:
            p.over = {k.partition(".")[2]: v for k, v in self.words.data.items() if k.startswith(f"{p.name}.")}
        return _told_apart(out)

    @cached_property
    def prepared(self) -> list[Place]:
        """The same for a formula of prepare:, which is worked out for the choosers before any option is in sight."""
        mine = self.names.home
        if mine not in self.entities:
            return []
        own = Place("", str(mine), self._forms(str(mine)), self._chooses(str(mine)), True)
        return _told_apart([own, *self._linked(mine, {str(mine)}, paths=True)])

    def _chooses(self, table: str) -> str:
        return f"the {self.whose[table]['word']} that chooses"

    def _forms(self, table: str) -> list[str]:
        """What may be typed for a row of a table: hh, household."""
        look = self.whose[table]
        return [w for w in (look["short"], look["word"]) if w.isidentifier() and look["tint"] != "option"]

    def _linked(self, mine: str | None, had: set[str], paths: bool = False) -> list[Place]:
        """The rows that the choosers are linked to, the nearest first. had: the tables that have a nearer place. paths: named by
        the path of links, as prepare: writes them."""
        out: list[Place] = []
        far = self.names.relations(str(mine)) if mine in self.entities else {}
        ways = {name: self._way(str(mine), path.split(".")) for name, (_, path) in far.items()}
        nearest: dict[str, set[tuple[str, ...]]] = {}  # a table -> the shortest ways to its rows
        for name, (table, _) in far.items():
            so_far = nearest.setdefault(table, set())
            if not so_far or len(ways[name]) == len(next(iter(so_far))):
                so_far.add(ways[name])
        for name, (table, path) in far.items():
            way = ways[name]
            # a household is not the household of its first child, nor is `person` that child, or `school` where it learns
            links = self.names.declared.links
            by = any(nearest[links[way[i - 1]].target] != {way[:i]} for i in range(1, len(way)))
            alias = name in self._forms(str(mine)) or name == self.entities[table].alias and len(nearest[table]) > 1
            if alias or by and name not in self.read:
                continue
            same = next((p for p in out if p.way == way), None)
            if same is not None:  # another name for the same row: the alias of its table
                same.typed = [*dict.fromkeys([*same.typed, name])]
                if not paths and name in self.read and same.name not in self.read:  # as the spec writes it already
                    same.name = name
                continue
            holds, link = way[-1].split(".") if way else (str(mine), name)
            called, zone = self._called(holds, link), table == ZONES
            first, only = table not in had, nearest[table] == {way}
            forms = self._forms(table) if first and only and not zone else [called] if zone else []
            says = self.words.columns.get(way[-1] if way else "") or f"the {called} of the {self.whose[holds]['word']}"
            near = first and self.whose[table]["tint"] != "option" or name in self.read
            which = f"at {called}" if zone else "" if first and only else called
            typed = [*(f for f in forms if f.isidentifier()), name, *([path] if paths else [])]
            out.append(Place(path if paths else name, table, typed, says, near, which, way))
            had = had | {table}
        return out

    def _way(self, table: str | None, path: Sequence[str]) -> tuple[str, ...]:
        """The links that a path of names follows from a table, as table.link."""
        out: tuple[str, ...] = ()
        for name in path:
            link = self.names.declared.link(str(table), name)
            if link is not None:
                out, table = (*out, f"{table}.{name}"), link.target
                continue
            found = self.names.relations(str(table)).get(name) if table in self.entities else None
            if found is None or found[1] == name:
                break
            out, table = (*out, *self._way(table, found[1].split("."))), found[0]
        return out

    def _end(self, said: str) -> tuple[str, str]:
        """(a word for the zone that od: gives, what it is): chooser.home_zone_id is (home, the home zone)."""
        about = self.names.about(said)
        column = self._source(about).column if about is not None else None
        last = said.rpartition(".")[2]
        called = self._called(*column) if column else tidy(last) if last.isidentifier() else "origin"
        says = self.words.columns.get(".".join(column)) if column else ""
        if called == "origin":
            return "the start", says or "the zone it starts from"
        return called, says or f"the {called} zone"

    # ------------------------------------------------------------------ the whole list
    def json(self, filled: _Filled, skims: list[str], constants: list[dict]) -> dict:
        def reached(place: Place) -> bool:
            return not any(filled.waits(*link.split(".")) for link in place.way)

        places = [p for p in self.places() if (p.table != SKIMS or skims) and reached(p)]
        prepared, rows = [p for p in self.prepared if reached(p)], self._rows()
        tables = {p.table for p in (*places, *prepared)} | {r["table"] for r in rows}
        columns = {t: self._columns(t, filled) for t in sorted(tables & {*self.entities})}
        if SKIMS in tables:
            columns[SKIMS] = [_short(name=s, word=self._skim(s), holds="number") for s in skims]
        shown = [t for t in self.whose if t in tables | {SKIMS, CONSTANTS, HERE, FIXED}]
        return {
            "whose": {t: self.whose[t] for t in shown},
            "columns": columns,
            "places": [_said(p) for p in places],
            "prepared": {"places": [_said(p) for p in prepared], "rows": rows},
            "own": self._own(),
            "each": self._each(skims),
            "constants": [{**c, "word": self._word_of(f"c.{c['name']}")} for c in constants],
            "keys": [str(k) for k in self.raw["keys"]] if isinstance(self.raw.get("keys"), dict) else [],
            "functions": [_short(name=n, sign=s, says=w, prepare=n in IN_PREPARE) for n, (s, w) in FUNCTIONS.items()],
        }

    def _rows(self) -> list[dict]:
        """The rows that a formula of prepare: can count: what it calls them, their table, and what they are."""
        home, out = self.names.home, []
        for link in self.names.declared.links.values() if home in self.entities else ():
            name, table = (link.name, link.target) if link.many and link.source == home else (link.back, link.source)
            if name and table in self.entities and (link.many or link.target == home):
                word = self.whose[str(home)]["word"]
                out.append({"name": name, "table": table, "says": f"the {tidy(table)} of the {word}"})
        return out

    def _columns(self, table: str, filled: _Filled) -> list[dict]:
        entity, out = self.entities[table], []
        for column in dict.fromkeys([*entity.columns, *entity.derived, *filled.made.get(table, [])]):
            found = self.names.column_at(f"{table}.{column}", table, [column], "")
            held = entity.attrs.get(column)
            out.append(
                _short(
                    name=column,
                    word=self.word(f"{table}.{column}", found),
                    says=meaning(self.names.declared, self.words, table, column),
                    holds=self.holds(table, column),
                    unit=(held.unit or "") if held else "",
                    codes=self.codes(*(self._source(found).column or (table, column))),
                    made=str(entity.derived.get(column, "")),
                    late=filled.waits(table, column),
                )
            )
        return out

    def _own(self) -> list[dict]:
        """The names that the spec makes itself: prepared columns, attributes, logsums, and the time still free."""
        names, raw, out = self.names, self.raw, []
        mine = [p.name for p in names.parts if p.section == PREPARE and not p.name.endswith(":")]
        columns = [*mine, *names.adds, *names.previous] if names.given is None else [*names.given]
        logsums, sequence = raw.get("logsums"), raw.get("sequence")
        for name in dict.fromkeys(
            [
                *(f"chooser.{c}" for c in columns),
                *(p.name for p in names.parts if p.section == ATTRIBUTES),
                *(f"logsum.{n}" for n in (logsums if isinstance(logsums, dict) else ())),
                *(f"tt.{f}" for f in (FEATURES if isinstance(sequence, dict) and sequence.get("timetable") else ())),
            ]
        ):
            found = names.about(name)
            if found is None:
                continue
            source = self._source(found)
            holds, codes = self._gives(ast_of(name), None)
            if source.column:
                holds, codes = self.holds(*source.column), self.codes(*source.column)
            formulas = [names.parts[i].text for i in found.parts]
            made = formulas[0] if len(formulas) == 1 else "".join(t.text for t in found.formula)
            says = self.words.data.get(name) or (FEATURES.get(name[3:], "") if name.startswith("tt.") else "")
            if not says and source.column:
                says = meaning(names.declared, self.words, *source.column)
            out.append(
                _short(
                    name=name,
                    word=found.word or self.word(name, found),
                    whose=self.owner(found),
                    says=says,
                    holds=holds,
                    codes=codes,
                    made=made,
                    several=len(formulas) > 1,
                    same=self._same(made) if source.column else "",
                )
            )
        return out

    def _same(self, text: str) -> str:
        """The name by which a term reads the column that a prepared column is by a new name: household.income."""
        *path, column = _path(text)
        way = self._way(self.names.home, path)
        place = next((p for p in self.places() if p.way == way and (p.way or p.name == "chooser")), None)
        return f"{place.name}.{column}" if place else ""

    def _each(self, skims: list[str]) -> list[dict]:
        """What `od[alt].` can read inside `for alt in`: the ends of the names of the skims that the options have. Those of an
        option begin with its name, or with what skim_sets: says."""
        sets, options = self.raw.get("skim_sets"), alternatives_of(self.raw)
        starts, alone = set(), set(options)
        for under, says in sets.items() if isinstance(sets, dict) else ():
            starts |= {str(v) for v in says.values()} if isinstance(says, dict) else {str(says)}
            alone -= {*covers(str(under), options, sets_of(self.raw))}
        starts |= alone
        ends = {s[len(p) + 1 :] for s in skims for p in starts if s.startswith(f"{p}_")}
        return [_short(name=e, word=self._skim(e), holds="number") for e in sorted(ends)]

    # ------------------------------------------------------------------ what a column holds
    def holds(self, table: str, column: str) -> str:
        """yes (yes or no), code, count (of things, so few values), text, id (which row) or number."""
        entity = self.entities[table]
        held, formula = entity.attrs.get(column), entity.derived.get(column)
        if column == entity.key or f"{table}.{column}" in self.names.declared.links:
            return "id"
        found = self._source(self.names.column_at(column, table, [column], ""))
        if found.column and found.column != (table, column):
            return self.holds(*found.column)
        if said := self._said(table, column):
            return "count" if _only_numbers(said) else "code"
        if formula:
            return self._gives(ast_of(formula), table)[0]
        if self._compared.get((table, column)):
            return "text"
        if held is None or held.type in (None, "float"):
            return "number"
        if held.type == "bool" or held.type == "int" and (held.min, held.max) == (0, 1):
            return "yes"
        if held.type == "str":
            return "text"
        return "count" if held.min in (0, 1) and held.max is None and table != ZONES else "number"

    def _gives(self, node: ast.AST | None, where: "_Where") -> tuple[str, dict[str, str]]:
        """What a formula gives, as `holds` says it, and its values where it can only be one of a few texts."""
        if node is None or isinstance(node, ast.Constant) and not isinstance(node.value, str):
            return "number", {}
        if self.names.yes_no(node, where):
            return "yes", {}
        texts = self._texts(node, where)
        if texts is not None:
            return ("code" if texts else "text"), texts
        return ("count" if where != ZONES and self._counts(node, where) else "number"), {}

    def _texts(self, node: ast.AST, where: "_Where", far: int = 0) -> dict[str, str] | None:
        """The texts that a formula can give, as where(start <= 9, 'AM', 'PM') does; None for one that gives something else."""
        match node:
            case ast.Constant(value=str(said)):
                return {repr(said): self.words.name(said)} if said else {}
            case ast.Call(func=ast.Name(id="where"), args=[_, then, other]):
                some = [self._texts(n, where, far) for n in (then, other)]
                return {k: v for texts in some for k, v in (texts or {}).items()} if None not in some else None
        found, inside = self._behind(node, where) if far < _FAR else (None, [])
        if found is None or not found.column:
            some = [self._texts(n, at, far + 1) for n, at in inside]
            return some[0] if len(some) == 1 else None
        column = self._source(found).column or found.column
        codes = self.codes(*column)
        return codes if any(k.startswith("'") for k in codes) or self._holds_text(*column) else None

    def _behind(self, node: ast.AST, where: "_Where") -> "tuple[Meaning | None, list[tuple[ast.AST, _Where]]]":
        """What a name in a formula means, and the formulas behind it with where each stands."""
        text = ast.unparse(node)
        if not _PATH.fullmatch(text):
            return None, []
        names = self.names
        found = names.column_at(text, where, _path(text), "") if isinstance(where, str) else names.about(text, where)
        if found is None:
            return None, []
        parts = [names.parts[i] for i in found.parts]
        inside: list[tuple[str, _Where]] = [(p.text, p if p.section == PREPARE else None) for p in parts]
        if found.formula:
            inside.append(("".join(t.text for t in found.formula), found.column[0] if found.column else names.home))
        return found, [(tree, at) for said, at in inside if (tree := ast_of(said)) is not None]

    def _counts(self, node: ast.AST, where: "_Where", far: int = 0) -> bool:
        """Whether a formula counts things: a count of rows, or counts added, taken off and kept within limits."""
        parts: list[ast.expr] = []
        match node:
            case ast.Call(func=ast.Name(id="count")):
                return True
            case (
                ast.Call(func=ast.Name(id="clip" | "min" | "max"), args=parts)
                | ast.Call(func=ast.Name(id="where"), args=[_, *parts])
            ):
                pass
            case ast.BinOp(left=left, op=ast.Add() | ast.Sub(), right=right):
                parts = [left, right]
        if some := [n for n in parts if not isinstance(n, ast.Constant)]:
            return all(self._counts(n, where, far) for n in some)
        found, inside = self._behind(node, where) if far < _FAR else (None, [])
        if found is None:
            return False
        if not inside and found.column and found.column[0] in self.entities:
            return self.holds(*found.column) == "count"
        return len(inside) == 1 and self._counts(*inside[0], far + 1)

    def _holds_text(self, table: str, column: str) -> bool:
        held = self.entities[table].attrs.get(column) if table in self.entities else None
        return held is not None and held.type == "str" or (table, column) in self._compared

    @cached_property
    def _compared(self) -> dict[tuple[str, str], dict[str, str]]:
        """The texts that the formulas of this spec and of entities.yaml compare a column with, for a column that no entities.yaml
        says the values of, such as a tour's purpose."""
        names = self.names
        out: dict[tuple[str, str], dict[str, str]] = {}
        written: list[tuple[object, _Where]] = [(f, t) for t, e in self.entities.items() for f in e.derived.values()]
        written += [(p.text, p if p.section == PREPARE else None) for p in names.parts if p.tokens]
        written += [(t, None) for t in self.terms]
        for formula, where in written:
            for node in ast.walk(tree) if "'" in str(formula) and (tree := ast_of(formula)) else ():
                if not isinstance(node, ast.Compare):
                    continue
                said = [c for n in node.comparators for c in ast.walk(n) if isinstance(c, ast.Constant)]
                texts = {repr(c.value): self.words.name(c.value) for c in said if isinstance(c.value, str) and c.value}
                found = self._behind(node.left, where)[0] if texts else None
                column = self._source(found).column if found else None
                if column is not None:
                    out.setdefault(column, {}).update(texts)
        return out

    def codes(self, table: str, column: str) -> dict[str, str]:
        """The values that a column can have, as a formula writes them -> what each means."""
        said = self._said(table, column)
        return {} if _only_numbers(said) else said

    def _said(self, table: str, column: str) -> dict[str, str]:
        entity = self.entities.get(table)
        held = entity.attrs.get(column) if entity else None
        said: dict[Any, Any] = dict(held.codes) if held is not None and held.codes else {}
        if not said and entity is not None:
            said = dict(self.words.codes.get(column, {}))
        if not said and entity is not None and column in entity.derived:
            return self._texts(ast_of(entity.derived[column]) or ast.Constant(0), table) or {}
        if not said and (held is None or held.type in (None, "str")):
            return self._compared.get((table, column), {})
        text = held.type == "str" if held is not None and held.type else not all(str(k).isdigit() for k in said)
        return {f"'{k}'" if text else str(k): str(v or self.words.name(str(k), column)) for k, v in said.items()}

    def _skim(self, name: str) -> str:
        base, _, period = name.partition("__")
        pills = self.words.pills
        return _and(str(pills.get(name) or pills.get(base) or tidy(base)), period)


def _only_numbers(codes: dict[str, str]) -> bool:
    """Whether the words of a column's values say no more than the numbers do (`2 cars`): how many there are, and no code."""
    return sum(v.partition(" ")[0] == k for k, v in codes.items()) > 1


def ast_of(formula: object) -> ast.AST | None:
    """A formula's tree, None for one that does not read (check says so) and for no formula."""
    try:
        return ast.parse(str(formula or "").strip(), mode="eval").body
    except SyntaxError:
        return None


def tidy(name: str) -> str:
    """A name as words within a sentence: `num_age_0_4` is num age 0 4, and SOV_TIME stays in capitals."""
    said = plain_name(name)
    first = said.partition(" ")[0]
    return said if len(first) > 1 and first.isupper() else said[:1].lower() + said[1:]


def _one(table: str) -> str:
    """One row of a table, by its name: `households` is household."""
    return re.sub(r"ies$", "y", table) if table.endswith("ies") else re.sub(r"(?<=[^s])s$", "", table)


def _head(name: str) -> str:
    """What stands before the dot of a name: `od` of od.DIST and of od[alt].TOTIVT."""
    return re.split(r"[.\[]", name, maxsplit=1)[0]


def _path(text: str) -> list[str]:
    return [n for n in text.split(".") if n != "chooser"]


def _and(word: str, which: str) -> str:
    return f"{word}, {which}" if which else word


def _told_apart(places: list[Place]) -> list[Place]:
    """The places with each form that may be typed at one of them only: at the one that the file names so, else the first."""
    mine = {p.name: p for p in places}
    for i, p in enumerate(places):
        taken = {t for q in places[:i] for t in q.typed}
        forms = [t for t in dict.fromkeys(p.typed) if t not in taken and mine.get(t, p) is p]
        p.typed = forms or [p.name]
    return places


def _said(place: Place) -> dict:
    return _short(**{k: v for k, v in asdict(place).items() if k != "way"})


def _short(**row: Any) -> dict:
    """What there is to say of a name, without what is empty."""
    return {k: v for k, v in row.items() if v or k in ("name", "word", "table", "value")}
