"""What an import did, and every row it could not convert: import_report.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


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


@dataclass
class Report:
    models: list[ModelLine] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def not_imported(self) -> list[str]:
        """Models whose step has no spec yet, or no step at all."""
        return [m.model for m in self.models if m.note.startswith(("not imported", "no choicegraph step"))]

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
        if self.notes:
            out += ["", "## Notes", ""] + [f"- {n}" for n in self.notes]
        if self.rows:
            out += [
                "",
                "## Rows not converted",
                "",
                "A step with rows here carries `not_imported:` in its spec, so `choicegraph lint` fails until you",
                "write these as terms (or derived variables) and delete the key.",
                "",
                "| model | file | label | expression | reason |",
                "|---|---|---|---|---|",
            ]
            for r in self.rows:
                out.append(f"| {r.model} | {r.file} | {_cell(r.label)} | `{_cell(r.expression)}` | {_cell(r.reason)} |")
        return "\n".join(out) + "\n"

    def write(self, folder: Path) -> Path:
        path = folder / "import_report.md"
        path.write_text(self.markdown())
        return path


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").replace("`", "'").split())
