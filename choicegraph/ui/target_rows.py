"""The CSV of a calibration's target, as the app reads and changes it: a row for each value of the summary's columns, with
`target` and, where someone gave them, `tolerance`, `n`, `count`, `use` and `note` (core/tables/targets.py).

An edit changes the cells it is about. The other cells stay as they are written, and so do comments, blank lines and
the order of the rows. A row without a target is no row: it goes.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..core.editing.files import plain, read
from ..core.editing.spec_edits import EditError, _line, _rows, _with_column, _written

TARGET = "target"
MORE = ("tolerance", "n", "count", "use", "note")  # the columns a row may have besides its groups and its target
Key = Sequence[str]


@dataclass(frozen=True)
class Row:
    line: int  # of the file, from 0
    cells: dict[str, str]

    def key(self, groups: Sequence[str]) -> list[str]:
        return [self.cells.get(g, "") for g in groups]


@dataclass(frozen=True)
class Rows:
    lines: list[str]
    header: list[str]
    rows: list[Row]

    @classmethod
    def of(cls, text: str) -> "Rows":
        lines, top, header = _rows(text)
        header = [h.strip() for h in header]
        rows = []
        for n in range(top + 1, len(lines)):
            if lines[n].strip() and not lines[n].lstrip().startswith("#"):
                cells = [c.strip() for c in next(csv.reader([lines[n].rstrip("\r\n")]))]
                rows.append(Row(n, dict(zip(header, cells))))
        return cls(lines, header, rows)

    @classmethod
    def read(cls, path: Path) -> "Rows":
        return cls.of(plain(read(path)))

    @classmethod
    def empty(cls, groups: Sequence[str]) -> "Rows":
        return cls([], [*groups, TARGET], [])

    @property
    def groups(self) -> list[str]:
        """The columns that name a row, as the file has them."""
        return [h for h in self.header if h != TARGET and h not in MORE]


def new(groups: Sequence[str], rows: Sequence[tuple[Key, Mapping[str, str]]]) -> str:
    """The text of a new CSV with these rows; a column that none of them has a value for is left out."""
    more = [c for c in MORE if any(cells.get(c) for _, cells in rows)]
    out = [_line([*groups, TARGET, *more], "\n")]
    out += [_line([*key, *(cells.get(c, "") for c in (TARGET, *more))], "\n") for key, cells in rows]
    return "".join(out)


def changed(text: str, groups: Sequence[str], key: Key, cells: Mapping[str, str]) -> str:
    """The text with these cells of the row that `key` names set, the row put in at the end when it is not there. A row whose
    target is taken out goes, with all it has."""
    found = Rows.of(text)
    lines, header = [*found.lines], found.header
    row = next((r for r in found.rows if r.key(groups) == [*key]), None)
    if row is None:
        if not cells.get(TARGET):
            raise EditError("give the row a target first")
        return _with_row(lines, header, dict(zip(groups, key)), cells)
    if TARGET in cells and not cells[TARGET]:
        del lines[row.line]
        return "".join(lines)
    top = lines.index(next(s for s in lines if s.strip() and not s.lstrip().startswith("#")))
    for column, value in cells.items():
        if column not in header:
            if not value:
                continue
            lines, header = _with_column(lines, top, header, column)
        end = "\n" if lines[row.line].endswith("\n") else ""
        written = _written(lines[row.line], len(header))
        written[header.index(column)] = _line([value], "") if value else ""
        lines[row.line] = ",".join(written) + end
    return "".join(lines)


def _with_row(lines: list[str], header: list[str], key: Mapping[str, str], cells: Mapping[str, str]) -> str:
    top = next((n for n, s in enumerate(lines) if s.strip() and not s.lstrip().startswith("#")), None)
    if top is None:
        raise EditError("the target's CSV has no header")
    for column in cells:
        if column not in header and cells[column]:
            lines, header = _with_column(lines, top, header, column)
    if not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    every = {**key, **cells}
    return "".join(lines) + _line([every.get(h, "") for h in header], "\n")
