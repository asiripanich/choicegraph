"""What an import did, and every row it could not convert: import_report.md."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .constants import Summary
from .spec import Unavailable


@dataclass
class Row:
    model: str
    file: str
    label: str
    expression: str
    reason: str


@dataclass
class ModelLine:
    model: str  # ActivitySim's name
    step: str  # choicegraph's step, or ''
    rows: int
    unconverted: int
    note: str = ""
    with_: dict = field(default_factory=dict)  # keys the run-order step gets from the configs (not in the report)


@dataclass
class Report:
    models: list[ModelLine] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)  # what the run writes at its end, and what it leaves out
    unavailable: list[tuple[str, str, Unavailable]] = field(default_factory=list)  # (model, file, what was -999)
    constants: Summary = field(default_factory=Summary)  # the named constants made, renamed and inlined

    @property
    def not_imported(self) -> list[str]:
        """Models whose step has no spec yet, or no step at all."""
        return [m.model for m in self.models if m.note.startswith(("not imported", "no choicegraph step"))]

    def remark(self, file: str, remarks: Iterable[tuple[str, str]]) -> None:
        """What there is to say of the rows of one file, once for all the rows (their labels) that it is said of."""
        rows: dict[str, list[str]] = {}
        for label, remark in remarks:
            rows.setdefault(remark, []).append(label)
        self.notes += [f"{file}, {', '.join(labels)}: {remark}" for remark, labels in rows.items()]

    @property
    def unfinished(self) -> bool:
        """Has the project rows that the user must write, which its files name under not_imported:."""
        return bool(self.rows) or any(m.step and m.note.startswith("not imported") for m in self.models)

    @property
    def clean(self) -> bool:
        return not self.rows and not self.not_imported

    def add_rows(self, model: str, file: str, skipped: list) -> None:
        self.rows += [Row(model, file, str(label), str(expr), str(why)) for label, expr, why in skipped]

    def markdown(self) -> str:
        done = sum(m.rows - m.unconverted for m in self.models)
        total = sum(m.rows for m in self.models)
        out = ["# ActivitySim import report", ""]
        out.append(
            f"{done} of {total} spec and preprocessor rows converted ({len(self.rows)} not); "
            f"{len(self.not_imported)} models not imported."
        )
        out += [
            "",
            "## Models",
            "",
            "| ActivitySim model | choicegraph step | rows | not converted | note |",
            "|---|---|---|---|---|",
        ]
        for m in self.models:
            out.append(f"| {m.model} | {m.step or '-'} | {m.rows} | {m.unconverted} | {m.note} |")
        if self.outputs:
            out += ["", "## What a run writes", "", "The last steps of `package.yaml`, made from the configs:", ""]
            out += [f"- {n}" for n in self.outputs]
        out += self.constants.markdown()
        if self.notes:
            out += ["", "## Notes", ""] + [f"- {n}" for n in dict.fromkeys(self.notes)]
        if self.unavailable:
            out += [
                "",
                "## Unavailable (-999) made availability",
                "",
                "ActivitySim marks a choice unavailable with -999. Each row below became an `availability:` rule, so the",
                "-999 is no longer a term. A coefficient that is -999 only in the segments listed makes the choice",
                "unavailable there. If a -999 here is a value you calibrate (SANDAG's coef_av_target_share), put the",
                "term back as a coefficient.",
                "",
                "| model | file | row | alternative | coefficient or value | segments |",
                "|---|---|---|---|---|---|",
            ]
            for model, file, u in self.unavailable:
                where = ", ".join(map(str, u.segments)) if u.segments else "all"
                out.append(
                    f"| {model} | {file} | {_cell(u.label)} | {u.alternative} | {_cell(u.coefficient)} | {where} |"
                )
        if self.rows:
            out += [
                "",
                "## Rows not converted",
                "",
                "Each is named under `not_imported:`: in the step's spec, or on the table in `entities.yaml` for a row of an",
                "annotate file. `choicegraph lint` and a run fail until you write them (as terms, or as derived columns) and",
                "delete the key.",
                "",
                "| model | file | label | expression | reason |",
                "|---|---|---|---|---|",
            ]
            for r in self.rows:
                out.append(f"| {r.model} | {r.file} | {_cell(r.label)} | `{_cell(r.expression)}` | {_cell(r.reason)} |")
        return "\n".join(out) + "\n"

    def write(self, folder: Path) -> Path:
        path = folder / "import_report.md"
        path.write_text(self.markdown(), encoding="utf-8")
        return path


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").replace("`", "'").split())
