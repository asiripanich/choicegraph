"""What `choicegraph compare` prints of several runs, or of a segment: a column for the base, and one for each run's change.

First the totals, then the models and summaries of which most rows changed, each with the rows that changed most. A change
is in percent of the base, and that of a share in points (pts): from 12% to 13% is +1.0 pts. A ? marks a change that may be
chance, and a * one that has no range to tell. One run alone has its own value and the range of its change too.

Where runs stand beside more than one, as a policy in 2050 does beside 2050 and 2050 beside the base, each of these has a column of its
own, and the changes from it come after it:

                  base     2050   dearer_driving   |        2050   2050_dearer_driving
    total_vmt  2,444,653   +12.4%           -11.3%   |   2,747,142                 -7.7%

Every draw of a study has the same households and random numbers, so its ranges say how far its inputs can move a number, and
nothing of chance. Its project as it is has the range alone, and the input that moves it most; beside a scenario's change a ?
says that it goes up in some draws and down in others.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from ..yaml_lines import shown
from .compare import Comparison
from .compare_many import Compared
from .compare_results.results_screen import HOUSEHOLDS, SEEDS, STUDY, counts_a_level
from .compare_results.rows import BASE_SIDE, FEW, Shown
from .reporting.colour import bare, mark
from .reporting.text_format import left, right, said as said_line, signed
from .saved import seeds
from .saved.results import MANY, MEMORY, SECONDS, SKIPPED

WIDTH = 100  # of a line
ACROSS = 4  # runs in one table; more have a table for every four. A column of a study is as wide as two, with its range
RUN_SEEDS = "running both with --seeds 4"
PANELS = 6  # models and summaries whose rows are printed: those that changed most
ROWS = 8  # of one of them
LABEL = 48  # the widest a row's name gets
NAMES = {1: 24, 2: 16, 3: 16, 4: 12}  # and a run's, on one line, by how many are beside each other


@dataclass
class _Line:
    label: str
    row: Mapping = field(default_factory=dict)  # values and changes, as the board has them; {}: a heading, or a remark
    share: bool = False
    few: bool = False  # the heading of a panel of few rows


def lines(found: Compared, head: Sequence[str] | None = None) -> list[str]:
    """The header, the tables, and what is not in them, with marks (core.reporting.colour): green for more of it and red for
    less, and dim for a change that may be chance. head: a header for columns that are no runs, but parts of one (core.change_by_part_printout)."""
    said = found.view.said
    columns = [c["name"] for c in said["columns"]]
    chosen, rest = _choose(found)
    totals, like, panels = _totals(found), _like(found), {s.panel.name: s for s in found.view.shown}
    tables = _tables(said)
    bodies = []
    for groups in tables:
        names = [name for _, some in groups for name in some]
        moved = [p for p in chosen if any(any(_changes(row, names)) for row in p["alternatives"])]
        each = (_panel(p, like, *_of(panels[p["name"]], said["base"], groups)) for p in moved)
        bodies.append([*totals, *(line for lines_ in each for line in lines_)])
    printed = [line for body in bodies for line in body]
    parts = head is not None
    out = _head(found) if head is None else [*head]
    if not any(line.row for line in printed):
        same = f"{mark('good', 'nothing changed')}: every table is the same in all of them"
        return [*out, "", same, *_foot(found, rest, printed, parts)]
    own = {c["name"]: f"{c['name']}: the project as it is" for c in said["columns"] if _as_it_is(c)}
    drawn = [c["name"] for c in said["columns"] if c["kind"] == STUDY]
    for groups, body in zip(tables, bodies, strict=True):
        out.append("")
        if len(groups) == 1:
            ((base, some),) = groups
            of = [c["name"] for c in said["columns"] if c["beside"] == base]
            if len(of) > len(some):
                first = of.index(some[0]) + 1
                last = f"s {first} to {first + len(some) - 1}" if len(some) > 1 else f" {first}"
                out.append(mark("strong", f"{'column' if parts or drawn else 'run'}{last} of {len(of)}"))
        alone = len(columns) == 1 and not own
        out += _one(body, said["base"], columns[0]) if alone else _several(body, said["base"], groups, own, drawn)
    return [*out, "", *_foot(found, rest, printed, parts)]


Group = tuple[str, list[str]]  # a run that others stand beside, and these


def _groups(said: Mapping) -> list[Group]:
    """The runs by what they stand beside, the base first."""
    of: dict[str, list[str]] = {}
    for c in sorted(said["columns"], key=lambda c: c["beside"] != said["base"]):
        of.setdefault(c["beside"], []).append(c["name"])
    return list(of.items())


def _tables(said: Mapping) -> list[list[Group]]:
    """What stands in each table: all of it in one where that fits; else a table for each run that others stand beside, or for every
    ACROSS of these."""
    groups, wide = _groups(said), {c["name"]: 2 if c["kind"] == STUDY else 1 for c in said["columns"]}
    if sum(wide.values()) + len(groups) - 1 <= ACROSS:
        return [groups]
    out: list[list[Group]] = []
    for base, some in groups:
        room = 0
        for name in some:
            if room < wide[name]:
                out.append([(base, [])])
                room = ACROSS
            out[-1][0][1].append(name)
            room -= wide[name]
    return out


# --------------------------------------------------------------------------- what is chosen
def _as_it_is(column: Mapping) -> bool:
    """Whether a column is the project of a study as it is, which has a range and mostly no change."""
    return column["kind"] == STUDY and column["scenario"] is None


def _changes(row: Mapping, names: Collection[str]) -> list[float]:
    return [_size(c) for n, c in row["changes"].items() if n in names and c["change"] is not None]


def _size(c: Mapping) -> float:
    """How far a number moves: its change, or how far its range goes where there is none."""
    return abs(c["change"]) or max(abs(c["low"] or 0), abs(c["high"] or 0))


def _moved(panel: Mapping, names: Collection[str]) -> float:
    """About how many rows changed what they chose, in the run where most did: half of what the shares moved in all."""
    whole = sum(abs(row["values"][BASE_SIDE] or 0) for row in panel["alternatives"])
    each = dict.fromkeys(names, 0.0)
    for row in panel["alternatives"]:
        for name, c in row["changes"].items():
            if name in each:
                each[name] += 0 if c["change"] is None else _size(c)
    return max(each.values(), default=0.0) / (whole or 1.0) / 2 * (panel["rows"] or FEW)  # Python does not say how many


def _like(found: Compared) -> list[str]:
    """The columns that say what changed: not those of other people, which differ in everything, unless there is no other."""
    beside = found.view.beside
    all_ = [(c["name"], c["run"] in beside and beside[c["run"]].anyway) for c in found.view.said["columns"]]
    return [name for name, other in all_ if not other] or [name for name, _ in all_]


def _choose(found: Compared) -> tuple[list[dict], dict[str, list[str]]]:
    """The panels to print, the models before the project's summaries and of each those that changed most first, and the names
    of the others by why they are not."""
    rest: dict[str, list[str]] = {"same": [], "alone": [], "nobody": [], "more": []}
    names = {p["name"] for p in found.view.said["panels"]} - set(found.not_narrowed)
    like = _like(found)
    candidates, told = [], set()
    for s in found.view.shown:
        if s.panel.name not in names:
            continue
        panel = found.view.panels[s.panel.name]
        rows = panel["alternatives"]
        what = (panel["table"], tuple(panel["by"]), s.panel.summary.where, tuple(s.panel.summary.bins or ()))
        if not s.base or not s.columns:
            rest["alone"].append(panel["name"])
        elif all(x is None for row in rows for x in row["values"].values()):
            rest["nobody"].append(panel["name"])
        elif not any(any(_changes(row, row["changes"])) for row in rows):
            # a share of nobody is no number, so there is no change from it or to it
            empty = [run for run in rows[0]["values"] if all(row["values"][run] is None for row in rows)]
            if empty:
                rest["nobody"].append(f"{panel['name']} in {_and([run or found.view.said['base'] for run in empty])}")
            elif any(None in (each := set(row["values"].values())) and len(each) > 1 for row in rows):
                rest["more"].append(panel["name"])  # a group that nobody is in, in some of the runs
            else:
                rest["same"].append(panel["name"])
        elif panel["more"] or len(rows) > MANY or panel["by_zone"]:
            rest["more"].append(panel["name"])
        elif panel["by"] and what in told:
            rest["more"].append(panel["name"])  # a summary that counts what a model's table has already
        else:
            told.add(what)
            candidates.append(panel)
    candidates.sort(key=lambda p: -_moved(p, like))
    rest["more"] += [p["name"] for p in candidates[PANELS:]]
    return sorted(candidates[:PANELS], key=lambda p: p["step"] is None), rest


# --------------------------------------------------------------------------- the lines of the table
def _totals(found: Compared) -> list[_Line]:
    """What there is of everything: for everyone, roads, transit and the trips in the matrices; how many rows of each table a
    run has, where a run has another number: of the tables that a segment reaches or, for everyone, of those that a
    summary counts; then the project's summaries of one number."""
    said = found.view.said
    levels = {v["table"]: v for v in said["levels"]}
    counts = {s.panel.name: str(s.panel.summary.table) for s in found.view.shown if counts_a_level(s.panel, levels)}
    heads = [p for p in said["heads"] if p["name"] not in found.not_narrowed]
    there = {counts.get(p["name"]) for p in heads}  # where the levels do not have every run
    if found.segment is None:
        out = [_Line(name, row) for name, row in (found.region or region(found.each, said["base"])).items()]
        wanted = set(counts.values())
    else:
        out, wanted = [], {t for t, v in levels.items() if _reached(v)}
    rows = [(t, v) for t, v in levels.items() if t in wanted - there]
    rows += [(p["name"], row) for p in heads for row in p["alternatives"]]
    return out + [_Line(n, r) for n, r in rows if not (n in levels or n in counts) or any(_changes(r, r["changes"]))]


def _reached(level: Mapping) -> bool:
    return bool(level["filter"] or level["narrowed_by"])


def region(each: Mapping[str, Comparison], base: str) -> dict[str, dict]:
    """measure -> a row of the vehicle distance, the boardings, the trips in the matrices: what no segment reaches. Of one
    run what it cost too. base: the run that is called the base in a row, where some may stand beside another."""
    out: dict[str, dict] = {}
    for name, c in each.items():
        assert c.totals is not None and c.costs is not None
        own = {*c.summaries, *(c.costs["measure"] if len(each) > 1 else [SKIPPED])}
        for r in c.totals.iter_rows(named=True):
            if r["measure"] in own:
                continue
            row = out.setdefault(r["measure"], {"values": {BASE_SIDE: None}, "changes": {}})
            row["values"][_side(c.base.name, base)] = r["base"]
            low, high = r.get("low"), r.get("high")
            clear = low is not None and high is not None and (low > 0 or high < 0)
            row["values"][name] = r["scenario"]
            row["changes"][name] = {"change": r["change"], "low": low, "high": high, "clear": clear}
    return out


def _side(name: str, base: str) -> str:
    """What the values of a row call a run that others stand beside."""
    return BASE_SIDE if name == base else name


def _of(s: Shown, base: str, groups: Sequence[Group]) -> tuple[str, bool]:
    """How many rows a panel is of in the run that others stand beside, or in each of these where they differ; and whether they
    are few: ": 79 tours in base, 109 in 2050 (few)"."""
    each = {run: n for run, _ in groups if (n := s.rows_in(_side(run, base))) is not None}
    if not each:
        return "", False
    few, table = min(each.values()) < FEW, s.panel.summary.table
    if len(set(each.values())) == 1:
        said = f"{next(iter(each.values())):,} {table}"
    else:
        said = ", ".join(f"{n:,}{'' if k else f' {table}'} in {run}" for k, (run, n) in enumerate(each.items()))
    return f": {said}{' (few)' if few else ''}", few


def _panel(panel: Mapping, like: Collection[str], of: str, few: bool) -> Iterator[_Line]:
    """A model or a summary: its name, and the rows that changed most in the order they have there. Of a model with nests
    these come first, each with the alternatives in it that changed most. of, few: as `_of` has them."""
    share = panel["value"] == "share"
    by = (
        "distance" if panel["kind"] == "bins" and panel["step"] else ", ".join(panel["by"])
    )  # a model that chooses a zone
    value = "" if panel["value"] == panel["name"] else f" ({panel['value']})"
    yield _Line("")
    yield _Line(f"{panel['name']}{value}{of}{f' by {by}' if of and by else ''}", few=few)
    rows, nests = panel["alternatives"], panel["groups"]
    size = {k: max(_changes(row, like), default=0.0) for k, row in enumerate(rows)}
    order = sorted((k for k in size if size[k] > 0), key=lambda k: -size[k])
    if nests:
        names = [row["group"] for row in rows]
        inside = [k for k in order if names.count(names[k]) > 1][: ROWS // 2]
        for nest in nests:
            yield _Line(f"  {nest['label']}", nest, share)
            yield from (
                _Line(f"    {rows[k]['label']}", rows[k], share) for k in sorted(inside) if names[k] == nest["key"][-1]
            )
        left = len(rows) - len(inside) - sum(names.count(name) == 1 for name in names)
    else:
        kept = range(len(rows)) if len(rows) <= ROWS else sorted(order[:ROWS])
        yield from (_Line(f"  {rows[k]['label']}", rows[k], share) for k in kept)
        left = len(rows) - len(kept)
    if left > 0:
        one = "alternative" if panel["step"] else "row"
        yield _Line(f"  and {left} {one}{'' if left == 1 else 's'} that changed less")


# --------------------------------------------------------------------------- the columns
def _several(
    body: Sequence[_Line], base: str, groups: Sequence[Group], own: Mapping[str, str], drawn: Collection[str]
) -> list[str]:
    """What the runs stand beside, and each run's change from it. own: the projects of studies as they are, which have a range and
    what moves it most, and what each is called. drawn: the columns of studies."""

    def mark_of(line: _Line, name: str) -> str:
        found = _mark(line, name)
        return "  " if found == NONE and name in drawn else found

    runs = [name for _, some in groups for name in some]
    ranged = {name for name in drawn if name not in own}  # may go farther to one side, so the range has a column
    marks = any(
        mark_of(line, name).strip()
        for line in body
        if line.row
        for name in runs
        if name not in own and name not in ranged
    )
    most = NAMES[len(runs) + len(groups) - 1]

    def cells(line: _Line, name: str) -> list[str]:
        if name in own:
            return [_range(line, name), line.row["changes"].get(name, {}).get("moved_by") or mark("quiet", "-")]
        if name in ranged:
            return [_toned(line, name, _change(line, name)), mark("quiet", _range(line, name) + mark_of(line, name))]
        return [_toned(line, name, _change(line, name, True) + (mark_of(line, name) if marks else ""))]

    def heads(name: str) -> list[list[str]]:
        if name in own:
            return [_folded(own[name], most), ["moved most by"]]
        if name in ranged:
            return [_folded(name, most), ["range  "]]
        return [[x + "  " * marks for x in _folded(name, most)]]

    lined = [line for line in body if line.row]
    names: list[list[str]] = []
    table: list[list[str]] = [[] for _ in lined]
    for of, some in groups:
        names += [*([BAR] if names else []), _folded(of, most), *(head for name in some for head in heads(name))]
        for row, line in zip(table, lined, strict=True):
            value = _value(line.row["values"].get(_side(of, base)), line.share)
            row += [*(BAR if row else []), value, *(c for name in some for c in cells(line, name))]
    return _laid_out(body, names, table)


def _one(body: Sequence[_Line], base: str, name: str) -> list[str]:
    """The base, the run, its change and, over seeds or a study's draws, the range of the change."""
    ranged = any(line.row["changes"].get(name, {}).get("low") is not None for line in body if line.row)
    table = []
    for line in body:
        if line.row:
            values, change = line.row["values"], _change(line, name)
            by = line.row["changes"].get(name, {}).get("change")
            if not line.share and by and change.endswith("%"):
                change = f"{'+' if by > 0 else ''}{_number(by)} ({change})"
            cells = [_value(values[BASE_SIDE], line.share), _value(values.get(name), line.share)]
            cells.append(_toned(line, name, change))
            table.append([*cells, mark("quiet", _range(line, name) + _mark(line, name))] if ranged else cells)
    names = [_folded(base, NAMES[1]), _folded(name, NAMES[1]), ["change"], *([["range  "]] if ranged else [])]
    return _laid_out(body, names, table)


def _laid_out(body: Sequence[_Line], names: Sequence[list[str]], table: list[list[str]]) -> list[str]:
    """The lines of a table: the labels, and the cells under the names of their columns, each a line or more."""
    deep = max(map(len, names))
    names = [BAR * deep if name is BAR else [*[""] * (deep - len(name)), *name] for name in names]
    wide = [max(len(bare(x)) for x in (*names[i], *(cells[i] for cells in table))) for i in range(len(names))]
    room = min(LABEL, WIDTH - sum(w + 2 for w in wide))
    label = max((min(len(line.label), room) for line in body if line.row), default=0)
    out = [
        mark(
            "quiet", "  ".join([" " * label, *(name[k].rjust(w) for name, w in zip(names, wide, strict=True))]).rstrip()
        )
        for k in range(deep)
    ]
    cells = iter(table)
    for line in body:
        if not line.row:
            out.append(mark("quiet" if line.label.startswith("  ") else "strong", line.label))
            continue
        text = line.label if len(line.label) <= label else line.label[: label - 1] + "…"
        out.append(
            "  ".join([left(text, label), *(right(c, w) for c, w in zip(next(cells), wide, strict=True))]).rstrip()
        )
    return out


def _folded(name: str, most: int) -> list[str]:
    """A run's name on lines of so many letters, broken after its _, - or :."""
    out = [""]
    for part in re.findall(r"[^_\-:/ ]*[_\-:/ ]*", name) if len(name) > most else [name]:
        while part:
            if out[-1] and len(out[-1]) + len(part.rstrip()) > most:
                out.append("")
            out[-1], part = out[-1] + part[:most], part[most:]
    return [x.rstrip() for x in out]


# --------------------------------------------------------------------------- the cells
def _value(x: float | None, share: bool) -> str:
    if x is None:
        return "-"
    return _percent(x) if share else _number(x)


def _percent(x: float) -> str:
    return f"{x:.2%}" if 0 < abs(x) < 0.001 else f"{x:.1%}"


def _number(x: float) -> str:
    if x == int(x) and abs(x) < 1e15:
        return f"{int(x):,}"
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:.1f}" if abs(x) >= 100 else f"{x:.3g}"


def _points(x: float) -> str:
    said = f"{100 * x:+.2f}" if abs(x) < 0.0005 else f"{100 * x:+.1f}"
    return said if float(said) else said[1:]


def _change(line: _Line, name: str, reach: bool = False) -> str:
    """The change of a run: in points for a share, else in percent of what it is from; - where one of them has no value.
    reach: with how far its range goes to either side, where it goes as far to both, as the range of chance does."""
    change = line.row["changes"].get(name, {}).get("change")
    if change is None:
        return "-"
    if change == 0:
        return "0"
    was = _was(line, name)
    c = line.row["changes"][name]
    far = c["high"] - change if reach and c["low"] is not None and c["high"] is not None else 0.0
    if far <= 0 or abs(change - c["low"] - far) > 1e-6 * far:  # a study's draws may go farther to one side
        far = 0.0
    if line.share or was:
        size = 100 * far / (1.0 if line.share else was)
        more = f" ±{size:.{2 if size < 0.05 else 1}f}" if far else ""
    if line.share:
        return f"{_points(change)}{more} pts"
    return f"{_relative(change / was)}{more}" if was else f"{'+' if change > 0 else ''}{_number(change)}"


def _toned(line: _Line, name: str, shown: str) -> str:
    """The change as more or less of it; dim when it may be chance, or is none to speak of. What a run cost has no colour:
    less of it is good."""
    if line.label in (SECONDS, MEMORY):
        return shown
    change = line.row["changes"].get(name, {}).get("change")
    small = not change or not re.search("[1-9]", shown.partition("(")[2] or shown) or _mark(line, name) == MAY
    return mark("quiet", shown) if small else signed(shown, change)


def _was(line: _Line, name: str) -> float:
    """What a change is from: the base's number in the seeds that the run has too, or that of the study's own project."""
    was = line.row["values"][name] - line.row["changes"][name]["change"]
    return 0.0 if abs(was) < 1e-9 * abs(line.row["values"][name]) else abs(was)


def _relative(x: float) -> str:
    return f"{x:+.2%}" if abs(x) < 0.0005 else f"{x:+.1%}"


MAY, NONE = " ?", " *"  # the marks of a change that may be chance, and of one that has no range
NOBODY = "none changed"  # in place of a range without width
BAR = ["|"]  # the column between what stands beside one run and what stands beside the next


def _mark(line: _Line, name: str) -> str:
    c = line.row["changes"].get(name)
    if not c or line.label in (SECONDS, MEMORY):
        return "  "
    if c["low"] is None:
        return NONE if c["change"] else "  "
    return MAY if not c["clear"] and not c.get("nobody") and not c["low"] == c["high"] == 0 else "  "


def _range(line: _Line, name: str) -> str:
    c = line.row["changes"].get(name, {})
    if c.get("nobody"):
        return NOBODY
    if c.get("low") is None or c.get("high") is None or c["low"] == c["high"] == 0:
        return "-"
    if line.share:
        return f"{_points(c['low'])} to {_points(c['high'])} pts"
    if not (was := _was(line, name)):
        return f"{_number(c['low'])} to {_number(c['high'])}"
    return f"{_relative(c['low'] / was)} to {_relative(c['high'] / was)}"


# --------------------------------------------------------------------------- around the table
def _head(found: Compared) -> list[str]:
    said, segment = found.view.said, found.segment
    beside: dict[str, list[str]] = {base: [] for base, _ in _groups(said)}
    for name, b in found.view.beside.items():
        beside[b.base.name].append(name)
    first = "; ".join(f"{_and(names)} beside {base}" for base, names in beside.items() if names)  # none: in one study
    out = []
    if segment is not None:
        first += f", for {segment.name}{f' ({segment.description})' if segment.description else ''}"
        out += [f"  {table}: {text}" for table, text in segment.filters.items()]
        kept = [f"{v['kept']:,} of {v['rows']:,} {v['table']}" for v in said["levels"] if _reached(v)]
        if kept:
            out.append(f"  keeps {', '.join(kept)}")
        if any(_reached(v) and v["filter"] and not v["kept"] for v in said["levels"]):
            out.append("  nobody is in it: `choicegraph check` says whether something is wrong with its filters")
    out += [f"not shown: {name}: {why}" for why_not in ("refused", "cannot") for name, why in said[why_not].items()]
    if said["refused"]:
        out.append("(--anyway shows runs of other people; much of the change is then the sample or the random draws)")
    out += [f"note: {name}: {note}" for name, notes in found.view.notes.items() for note in notes]
    households = said["other_households"]["says"]
    out += [f"note: {households}"] if households else []
    rest = [said_line(line) if line.startswith("note: ") else line for text in out for line in wrapped(text)]
    return [*(mark("strong", line) for line in wrapped(first)), *rest]


def _foot(found: Compared, rest: Mapping[str, Sequence[str]], body: Sequence[_Line], parts: bool) -> list[str]:
    said = found.view.said
    runs = [c for c in said["columns"] if c["kind"] != STUDY]
    kinds = {c["name"]: (c["kind"], c["n"]) for c in said["columns"]}
    many = {n for kind, n in kinds.values() if kind == SEEDS and n > 1}
    of = "the base" if len(_groups(said)) == 1 else "the run that each stands beside"
    out = [f"changes are in percent of {of}; those of shares are in points (pts): 12% to 13% is +1.0 pts"]
    if many and max(many) >= seeds.FEWEST:
        n = str(max(many)) if len(many) == 1 else f"{min(many)} to {max(many)}"
        out.append(
            f"means over {n} seeds; ? marks a change that may be chance: its range has 0 in it. The range holds the average "
            "change of many more seeds 95 times in 100"
        )
    elif many:
        out.append(f"means over {max(many)} seeds")
    if any(c["range"] == HOUSEHOLDS for c in runs):
        out.append(
            "? marks a change that may be chance: its range has 0 in it. The range holds the average change of many runs, with "
            "other random numbers and other households like these, 95 times in 100 (worked out from how differently these "
            "households changed)"
        )
    if any(NOBODY in _range(line, c["name"]) for line in body if line.row for c in runs):
        out.append(
            f"{NOBODY}: no household changed what the row counts. None did in these runs, which does not say that none would"
        )
    if any(c["range"] for c in runs):
        lack = any(_mark(line, c["name"]) == NONE for line in body if line.row for c in runs)
        if lack and any(c["range"] == HOUSEHOLDS for c in runs):
            gives = "" if parts else f": {RUN_SEEDS} gives it one"
            out.append(f"* has no range, as the households alone can't tell it{gives}")
        out.append(
            "chance is all that these ranges hold, and not how sure the coefficients and the inputs are: choicegraph study "
            "makes the range of those"
        )
    for held, studies in _studies(said["columns"]).items():
        out.append(
            f"the range of {_and(studies)} is that of {held}: how far the inputs can move a number, and not chance, as every "
            "draw has the same households and random numbers"
        )
    if any(c["kind"] == STUDY and not _as_it_is(c) for c in said["columns"]):
        out.append("beside a scenario of a study, ? marks a change that goes up in some draws and down in others")
    if none := [] if parts else [c["name"] for c in runs if not c["range"]]:
        out.append(f"no range for {_and(none)}, so a small change may be chance: {RUN_SEEDS} gives one")
    if any(line.few for line in body):
        out.append(f"few: fewer than {FEW} rows, where a change is easily chance")
    more, same = len(rest["more"]), len(rest["same"])
    if more:
        out.append(f"{more} more table{'' if more == 1 else 's'} changed{f', and {same} did not' if same else ''}")
    elif same:
        out.append(f"{same} more table{'' if same == 1 else 's'} did not change")
    if rest["nobody"]:
        out.append(f"nobody is in the rows of {', '.join(rest['nobody'])}")
    if rest["alone"]:
        out.append(f"only one side has {', '.join(rest['alone'])}")
    if found.segment is not None:
        whole = ["trips in the matrices", "roads", "transit", "time and memory", *found.not_narrowed]
        out.append(f"a segment does not reach these, so they are not here: {', '.join(whole)}")
    if found.folders:
        out.append(f"every table is in {_places(found)}")
    return [mark("quiet", line) for text in out for line in wrapped(text)]


def _studies(columns: Sequence[Mapping]) -> dict[str, list[str]]:
    """What the ranges hold -> the studies whose ranges do: all 8 runs, or 9 in 10 of its 100."""
    out: dict[str, list[str]] = {}
    for c in columns:
        if c["kind"] == STUDY and c["range"] and c["run"] not in out.setdefault(c["range"], []):
            out[c["range"]].append(c["run"])
    return out


def _places(found: Compared) -> str:
    """The folders of the tables, as one when they are beside each other: runs/RUN/compare, for each RUN."""
    folders = list(found.folders.values())
    top = [b.run.folder for b in found.view.beside.values()]
    if len(folders) == 1 or len({folder.parent for folder in top}) > 1:
        return ", ".join(map(shown, folders))
    return f"{shown(top[0].parent / 'RUN' / folders[0].relative_to(top[0]))}, for each RUN of these"


def wrapped(text: str) -> list[str]:
    """A line of text as lines of the width that is printed."""
    start = " " * (len(text) - len(text.lstrip()))
    return textwrap.wrap(text, WIDTH, subsequent_indent=start + "  ", break_long_words=False, break_on_hyphens=False)


def _and(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
