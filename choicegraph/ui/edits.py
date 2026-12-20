"""The edits the app makes to a model's files, each a change of a few lines that leaves every other line as it was.

    set_term     replace term i of the utilities with new text
    add_term     put a new term after term i (or at the end)
    delete_term  take term i out
    set_cell     change one cell of a coefficient row (value, or an alternative's column)
    add_row      add a coefficient row at the end of the CSV
    delete_row   take a coefficient row out

A term is the lines from its `- ` to the line before the next item (`model.py`); a new term is written as
`- text` at the list's indent, or as a `>-` block when the text would not read back as itself. A row is one line
of the CSV, rewritten with the csv module. After every edit the file is read back: the list or the rows must be
exactly what the edit meant, else nothing is written.

A file the project does not own (it comes from a project it extends, or from the extension) is first copied to
the same place in the project's own package folder, where the file overlay finds it first: a coefficient edit
copies only the CSV, a term edit only the spec. From then on the starter's later changes to that file no longer
reach the project, and "What this writes" says the file was copied.

`Session` keeps, for each file it has written, what the file held before its first edit, so the app can show every
change since it started as -/+ lines, undo the last edit, and put every file back.
"""

from __future__ import annotations

import csv
import difflib
import io
import math
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..spec import SpecError, split_terms
from .model import NOTE, TERM_KEYS, _term_spans


class EditError(SpecError):
    """An edit that cannot be made: the page shows the message and nothing is written."""


@dataclass
class Change:
    path: Path
    before: str | None  # None: the file did not exist (a copy the edit made)
    after: str
    copied_from: Path | None = None


@dataclass
class Session:
    """The edits of one app session: what each file held before the first edit, and the undo stack."""

    originals: dict[Path, tuple[str | None, Path | None]] = field(default_factory=dict)  # path -> (text, copied from)
    undo: list[list[tuple[Path, str | None]]] = field(default_factory=list)
    made: dict[Path, list[Path]] = field(default_factory=dict)  # a copy -> the folders made for it, deepest first

    def write(self, changes: list[Change]) -> None:
        step = []
        for c in changes:
            if c.path not in self.originals:
                self.originals[c.path] = (c.before, c.copied_from)
            step.append((c.path, c.before))
            missing = [d for d in c.path.parents if not d.exists()]
            if missing:
                self.made[c.path] = missing
            c.path.parent.mkdir(parents=True, exist_ok=True)
            c.path.write_text(c.after, encoding="utf-8")
        self.undo.append(step)

    def _put_back(self, path: Path, before: str | None) -> None:
        if before is not None:
            path.write_text(before, encoding="utf-8")
            return
        path.unlink(missing_ok=True)  # a copy this session made, and the folders made for it
        for folder in self.made.pop(path, []):
            try:
                folder.rmdir()
            except OSError:  # something else is in it now
                break

    def undo_last(self) -> list[Path]:
        if not self.undo:
            return []
        step = self.undo.pop()
        for path, before in reversed(step):
            self._put_back(path, before)
        return [p for p, _ in step]

    def undo_all(self) -> list[Path]:
        for path, (before, _) in self.originals.items():
            self._put_back(path, before)
        done = list(self.originals)
        self.originals.clear()
        self.undo.clear()
        return done

    def changes(self, shown) -> list[dict]:
        """Every file written since the session started, as the lines that changed. shown(path) names a file."""
        out = []
        for path, (before, copied) in self.originals.items():
            now = path.read_text(encoding="utf-8") if path.exists() else None
            if now == before:
                continue
            out.append(
                {
                    "file": shown(path),
                    "copied_from": None if copied is None else shown(copied),
                    "lines": diff_lines(before if before is not None else _source(copied), now or ""),
                    "gone": now is None,
                }
            )
        return out


def _source(copied: Path | None) -> str:
    """What a copy started as: the file it was copied from, so the diff shows only what the edit changed."""
    return copied.read_text(encoding="utf-8") if copied is not None and copied.exists() else ""


def diff_lines(before: str, after: str) -> list[dict]:
    """The lines that changed, each {sign: - or +, line: its line in the file, text}."""
    out = []
    a, b = before.splitlines(), after.splitlines()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        out += [{"sign": "-", "line": i + 1, "text": a[i]} for i in range(i1, i2)]
        out += [{"sign": "+", "line": j + 1, "text": b[j]} for j in range(j1, j2)]
    return out


# ---------------------------------------------------------------------- terms
def _terms_of(text: str) -> tuple[str, list]:
    raw = yaml.safe_load(text) or {}
    key = next((k for k in TERM_KEYS if isinstance(raw.get(k), list)), None)
    if key is None:
        raise EditError("the spec has no utilities: list to edit")
    return key, list(raw[key])


def _check_term(text: str) -> str:
    words = " ".join(str(text).split())
    if not words:
        raise EditError("a term cannot be empty")
    depth = 0
    for ch in words:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if depth < 0:
            raise EditError(f"the brackets of {words!r} close before they open")
    if depth:
        raise EditError(f"the brackets of {words!r} do not close")
    parts = split_terms(words)
    if len(parts) > 1:
        raise EditError(f"one term per item: this holds {len(parts)} ({'; '.join(parts)}); add each as its own term")
    return words


def _item(indent: str, text: str) -> list[str]:
    """A list item holding text, at the indent of the list's dashes: `- text`, or a `>-` block when plain YAML would
    read the text as something else."""
    try:
        plain = yaml.safe_load(f"- {text}") == [text]
    except yaml.YAMLError:
        plain = False
    if plain:
        return [f"{indent}- {text}"]
    return [f"{indent}- >-", f"{indent}  {text}"]


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def edit_terms(text: str, op: str, index: int | None, new: str | None, expect: str | None) -> str:
    """The spec's text with one term edit made. expect: the term's text as the page read it (refused if it changed)."""
    key, items = _terms_of(text)
    lines = text.splitlines(keepends=True)
    spans = _term_spans(text, key, len(items))
    if index is not None and not 0 <= index < len(items):
        raise EditError(f"the spec has no term {index + 1}")
    if expect is not None and index is not None and " ".join(str(items[index]).split()) != expect:
        raise EditError("the spec changed since the page read it; it has been read again")
    want = list(items)
    if op == "set_term":
        assert index is not None and new is not None
        words = _check_term(new)
        first, last = spans[index]
        body = [s + "\n" for s in _item(_indent(lines[first - 1]), words)]
        lines[first - 1 : last] = body
        want[index] = words
    elif op == "add_term":
        assert new is not None
        words = _check_term(new)
        at = spans[index][1] if index is not None else spans[-1][1] if spans else None
        if at is None:
            raise EditError("the utilities list is empty; add the first term by hand")
        ref = lines[spans[index if index is not None else -1][0] - 1]
        if lines and not lines[at - 1].endswith("\n"):
            lines[at - 1] += "\n"
        lines[at:at] = [s + "\n" for s in _item(_indent(ref), words)]
        want.insert((index + 1) if index is not None else len(want), words)
    elif op == "delete_term":
        assert index is not None
        if len(items) == 1:
            raise EditError("a model needs at least one term; add another before taking this one out")
        first, last = spans[index]
        del lines[first - 1 : last]
        del want[index]
    else:
        raise EditError(f"no term edit {op}")
    out = "".join(lines)
    if out.endswith("\n") and not text.endswith("\n"):
        out = out[:-1]
    got = _terms_of(out)[1]
    if [" ".join(str(t).split()) for t in got] != [" ".join(str(t).split()) for t in want]:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out


# ---------------------------------------------------------------------- rows
def _rows(text: str) -> tuple[list[str], list[str]]:
    lines = text.splitlines(keepends=True)
    header = next(csv.reader([lines[0]])) if lines else []
    return lines, header


def _line(cells: list[str], end: str) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow(cells)
    return buf.getvalue() + end


def _number(value: str) -> str:
    value = value.strip()
    if value == "":
        return ""
    try:
        x = float(value)
    except ValueError:
        raise EditError(f"{value!r} is not a number; a cell holds a number or is blank") from None
    if not math.isfinite(x):
        raise EditError(f"{value!r} is not a finite number")
    return value


def _with_column(lines: list[str], header: list[str], column: str) -> tuple[list[str], list[str]]:
    """Every line with a blank cell for a column the CSV lacks, before note (or at the end)."""
    at = header.index(NOTE) if NOTE in header else len(header)
    out = []
    for n, line in enumerate(lines):
        end = "\n" if line.endswith("\n") else ""
        if n > 0 and (not line.strip() or line.lstrip().startswith("#")):
            out.append(line)
            continue
        cells = next(csv.reader([line.rstrip("\r\n")]))
        cells += [""] * (len(header) - len(cells))
        cells.insert(at, column if n == 0 else "")
        out.append(_line(cells, end))
    return out, [*header[:at], column, *header[at:]]


def _key(cells: dict[str, str]) -> str:
    name, index = cells.get("name", ""), cells.get("index", "")
    return f"{name}/{index}" if index else name


def edit_rows(text: str, op: str, line: int | None, expect: str | None, values: dict[str, str]) -> str:
    """The CSV's text with one row edit made. line: the row's line (from 1); expect: its key (name or name/index) as
    the page read it. values: the cells to set (set_cell, add_row)."""
    lines, header = _rows(text)
    if "name" not in header:
        raise EditError("the coefficients CSV has no name column")
    end = "\n"
    if line is not None:
        if not 2 <= line <= len(lines):
            raise EditError(f"the CSV has no row on line {line}")
        cells = next(csv.reader([lines[line - 1].rstrip("\r\n")]))
        got = dict(zip(header, cells))
        if expect is not None and _key(got) != expect:
            raise EditError("the CSV changed since the page read it; it has been read again")
        end = "\n" if lines[line - 1].endswith("\n") else ""
    if op == "delete_row":
        assert line is not None
        del lines[line - 1]
    elif op in ("set_cell", "add_row"):
        for column in values:
            if column in ("name", "index", NOTE):
                continue
            if column not in header:
                lines, header = _with_column(lines, header, column)
        clean = {
            c: (v.strip() if c in ("name", "index", NOTE) else _number(v)) for c, v in values.items() if c in header
        }
        if op == "set_cell":
            assert line is not None
            if set(clean) & {"name", "index"}:
                raise EditError("change a row's values here; to rename it, add a new row and take this one out")
            cells = next(csv.reader([lines[line - 1].rstrip("\r\n")]))
            cells += [""] * (len(header) - len(cells))
            for c, v in clean.items():
                cells[header.index(c)] = v
            lines[line - 1] = _line(cells, end)
        else:
            name = clean.get("name", "")
            if not name or not name.replace("_", "a").isalnum() or name[0].isdigit():
                raise EditError(f"{name!r} is not a coefficient name: letters, digits and _, not starting with a digit")
            key = _key(clean)
            for row in csv.DictReader(io.StringIO("".join(lines))):
                if _key({k: (v or "").strip() for k, v in row.items() if k}) == key:
                    raise EditError(f"the CSV already has a row {key}")
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append(_line([clean.get(c, "") for c in header], "\n"))
    else:
        raise EditError(f"no row edit {op}")
    out = "".join(lines)
    try:  # the CSV still reads as coefficients would
        list(csv.DictReader(io.StringIO(out)))
    except csv.Error as exc:
        raise EditError(f"the edit would break the CSV: {exc}") from None
    return out


# ---------------------------------------------------------------------- applying
TERM_OPS = ("set_term", "add_term", "delete_term")
ROW_OPS = ("set_cell", "add_row", "delete_row")


def own_copy(path: Path, pkg, project_root: Path) -> Path:
    """Where the project's own copy of a package file goes: the same relative path in the project's package folder."""
    return project_root / "packages" / pkg.name / pkg.relative(path)


def plan_edit(op: str, spec: Path, csv_path: Path | None, pkg, project_root: Path, args: dict) -> list[Change]:
    """The changes one edit makes, not yet written: the file it edits (a copy in the project when the project does
    not own it)."""
    if op in TERM_OPS:
        target = spec
        text = spec.read_text(encoding="utf-8")
        new = edit_terms(text, op, args.get("index"), args.get("text"), args.get("expect"))
    elif op in ROW_OPS:
        if csv_path is None:
            raise EditError("the spec names no coefficients file that exists")
        target = csv_path
        text = csv_path.read_text(encoding="utf-8")
        values = {str(k): str(v) for k, v in (args.get("values") or {}).items()}
        new = edit_rows(text, op, args.get("line"), args.get("expect"), values)
    else:
        raise EditError(f"no edit {op}")
    root = project_root.resolve()
    if target.resolve().is_relative_to(root):
        return [Change(target, text, new)]
    copy = own_copy(target, pkg, root)
    if copy.exists():
        raise EditError(f"{copy} exists but the run does not read it; check the package's folders")
    return [Change(copy, None, new, copied_from=target)]
