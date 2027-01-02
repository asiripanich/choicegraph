"""What an ActivitySim model's coefficients are worth.

A coefficients file gives each name a number. A model with a template has a number per segment (a tour's purpose) for
the coefficients the template lists: a cell is the number, or the name of the coefficient that has it, and a blank cell
is the coefficient's own name. A number of -999 or less is no taste: it says that the alternative is not available.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .configs import read_table
from .translate_expressions import ImportError_, attribute, call, isin

UNAVAILABLE = -999.0
HELD = {"t", "true", "1", "yes", "y"}  # a `constrain` cell of a coefficient that ActivitySim does not estimate


@dataclass
class Coefficients:
    values: dict[str, float] = field(default_factory=dict)
    template: dict[str, dict[str, str | float]] = field(default_factory=dict)  # name -> {segment: its cell}
    segment: str | None = None  # the column that has a row's segment: chooser.tour_purpose
    held: frozenset[str] = frozenset()  # those that ActivitySim does not estimate

    @classmethod
    def read(
        cls, csv: str | Path | None, template: str | Path | None = None, segment: str | None = None
    ) -> Coefficients:
        """From ActivitySim's files; a model may have only one of the two."""
        values, cells, held = {}, {}, set()
        for row in _rows(csv, "value"):
            name = row["coefficient_name"]
            try:
                values[name] = float(row["value"] or "")
            except ValueError:
                has = f"the value {row['value']!r}, which is not a number" if row["value"] else "no value"
                raise ImportError_(f"{Path(csv or '').name}: coefficient {name} has {has}") from None
            if (row.get("constrain") or "").lower() in HELD:
                held.add(row["coefficient_name"])
        for row in _rows(template):
            name = row.pop("coefficient_name")
            if any(row.values()):
                cells[name] = {seg: _number(cell or name) for seg, cell in row.items()}
        return cls(values, cells, segment, frozenset(held))

    def __contains__(self, name: str) -> bool:
        return name in self.values or name in self.template

    @property
    def segments(self) -> list[str]:
        """The segments that the template tells apart."""
        return sorted({seg for cells in self.template.values() for seg in cells})

    def by_segment(self, coefficient: str | float) -> bool:
        """Does it have a number per segment, or one number."""
        return coefficient in self.template

    def value(self, coefficient: str | float, segment: str | None = None) -> float:
        """The number of a coefficient, or of a cell that is a number itself. segment: needed for one by_segment."""
        if segment is not None and isinstance(coefficient, str) and coefficient in self.template:
            coefficient = self.template[coefficient][segment]
        return self.values[coefficient] if isinstance(coefficient, str) else float(coefficient)

    def source(self, coefficient: str | float, segment: str | None = None) -> tuple[str, bool]:
        """The name that a cell's number has in ActivitySim's file ("" for a number that is written in the cell), and
        whether ActivitySim holds it at that number, as it does one written in the cell."""
        if segment is not None and isinstance(coefficient, str) and coefficient in self.template:
            coefficient = self.template[coefficient][segment]
        return (coefficient, coefficient in self.held) if isinstance(coefficient, str) else ("", True)

    def unavailable(self, coefficient: str | float) -> tuple[str, ...] | None:
        """The segments where the number says that the alternative is not available; None: it always says so."""
        if isinstance(coefficient, str) and coefficient in self.template:
            cells = self.template[coefficient]
            low = tuple(sorted(seg for seg in cells if self.value(coefficient, seg) <= UNAVAILABLE))
            return None if len(low) == len(cells) else low
        return None if self.value(coefficient) <= UNAVAILABLE else ()

    def in_segments(self, segments: Iterable[str]) -> ast.expr:
        """Is a row in one of these segments."""
        assert self.segment is not None
        return isin(attribute(*self.segment.split(".", 1)), [ast.Constant(seg) for seg in segments])

    def expressions(self) -> dict[str, ast.expr]:
        """What an expression reads that names a coefficient: its number, for the row's segment if there is one each."""
        out: dict[str, ast.expr] = {name: ast.Constant(v) for name, v in self.values.items()}
        for name, cells in self.template.items():
            segments: dict[float, list[str]] = {}
            for seg in cells:
                segments.setdefault(self.value(name, seg), []).append(seg)
            *rest, (value, _) = sorted(segments.items(), key=lambda kv: len(kv[1]))  # the most common one is the else
            tree: ast.expr = ast.Constant(value)
            for value, those in reversed(rest):
                tree = call("where", self.in_segments(those), ast.Constant(value), tree)
            out[name] = tree
        return out


def _rows(csv: str | Path | None, *needs: str) -> list[dict[str, Any]]:
    """The rows of a coefficients file that name a coefficient."""
    if csv is None:
        return []
    df = read_table(csv, "coefficient_name", *needs)
    rows = [{column: cell and cell.strip() for column, cell in row.items()} for row in df.iter_rows(named=True)]
    return [row for row in rows if row["coefficient_name"]]


def _number(cell: str) -> str | float:
    try:
        return float(cell)
    except ValueError:
        return cell
