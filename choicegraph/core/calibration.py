"""Calibration files: `calibrations/<name>.yaml`, which coefficients may move so that which summaries meet their
targets.

    # calibrations/work_modes.yaml
    description: work tour mode shares to the 2023 survey
    match: [work_tour_modes]                 # summaries that have a target (targets: in models/summaries.yaml)
    adjust:
      - rows: {tour_mode_choice: "ASC_*[work/*]"}   # cells of that model's coefficients file
        per: alt                                    # one shift for each alternative
        limit: [-2, 2]                              # how far a shift may go
    watch: [tour_modes]                      # reported before and after, never matched
    passes: 6                                # reruns at most
    method: {use: newton}                    # or spsa, with its options under spsa: (core.calibration_solve)

`choicegraph calibrate work_modes` finds one number for each shift, adds it to every cell the shift holds, and
keeps the result as a scenario, `scenarios/work_modes.yaml`, so the calibrated project is run, compared and looked
at as any scenario is. `--accept` then writes the cells into the coefficient files themselves (core.calibrate
does the finding; docs/calibration.md is the guide).

A row pattern is a coefficient the way the spec reads it, `name[key/key]`, the last key the alternative for a
coefficient read by alternative. `*` stands for any text in a name or a key, `a|b` for either, and a name alone
takes every cell of that name. A pattern picks cells of the CSV as written: the row `asc,*` is one cell for each
alternative it has a value for, and a shift moves that row for every chooser it serves.
"""

from __future__ import annotations

import difflib
import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl
import yaml

from .._yaml import load_yaml
from ..engine import ALT_COLUMN, KEY_SEP, index_patterns
from ..spec import SpecError
from . import extends, scenarios

if TYPE_CHECKING:
    from .extends import Layer

FOLDER = "calibrations"
KEYS = ("description", "match", "adjust", "watch", "passes", "flow", "method")
ADJUST_KEYS = ("rows", "per", "limit", "name")
PER = ("name", "index", "alt")
LIMIT = (-5.0, 5.0)  # of a shift, unless the entry says another
PASSES = 6
DECIMALS = 6  # of a shift, as it is written
# each method of method: with its options and what they are unless the file says (None: worked out in the solve)
METHODS: dict[str, dict[str, object]] = {
    "newton": {"max_calls": 60},
    "spsa": {
        "iterations": 100,  # of a solve, two model evaluations each
        "a": None,  # the step gain (None: tuned in the warm-up so the first steps move a shift by first_step)
        "c": 0.1,  # the size of the two-sided nudge
        "A": None,  # the stability constant (None: a tenth of iterations)
        "alpha": 0.602,
        "gamma": 0.101,
        "warm_up": 5,  # gradient estimates the tuning of a averages
        "first_step": 0.1,
        "per_parameter": False,  # nudge and move a shift that does less to the targets by more
        "seed": 0,
    },
}
UNAVAILABLE = 999.0  # a cell at or beyond -999 or 999 switches an alternative off: it is never moved
MARK = "# written by choicegraph calibrate"  # the first line of a scenario a calibration keeps its result in
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_PATTERN = re.compile(r"^\s*([^\[\]\s]+)\s*(?:\[(.*)\])?\s*$")


@dataclass(frozen=True)
class Match:
    summary: str
    weight: float = 1.0


@dataclass(frozen=True)
class Adjust:
    """One entry of adjust:."""

    rows: dict[str, tuple[str, ...]]  # model -> its row patterns
    per: tuple[str, ...]  # one shift for each value of these (none: one shift for all the cells)
    lo: float
    hi: float
    name: str | None
    where: str


@dataclass(frozen=True)
class Method:
    """method: of a calibration file: which solve finds the shifts between passes, and its options."""

    use: str = "newton"
    options: tuple[tuple[str, object], ...] = tuple(METHODS["newton"].items())

    @property
    def shown(self) -> str:
        given = ", ".join(f"{k}: {v}" for k, v in self.options if v != METHODS[self.use][k])
        return self.use + (f" ({given})" if given else "")


@dataclass(frozen=True)
class Calibration:
    """One calibration file, read and checked but for the project it is for."""

    name: str
    file: Path
    description: str | None
    match: tuple[Match, ...]
    adjust: tuple[Adjust, ...]
    watch: tuple[str, ...] = ()
    passes: int = PASSES
    flow: str | None = None
    method: Method = Method()

    @property
    def label(self) -> str:
        return f"{FOLDER}/{self.file.name}"

    @property
    def models(self) -> list[str]:
        """The models whose coefficients file it has rows of, in the order written."""
        return list(dict.fromkeys(m for a in self.adjust for m in a.rows))


@dataclass(frozen=True)
class Cell:
    """One value of a coefficients file: a row, and the alternative's column for a coefficient read by alternative."""

    model: str  # the model the calibration names the file by
    name: str
    index: str  # as the CSV writes it
    alt: str
    value: float

    @property
    def shown(self) -> str:
        keys = [k for k in (self.index, self.alt) if k]
        return f"{self.model}: {self.name}" + (f"[{KEY_SEP.join(keys)}]" if keys else "")


@dataclass(frozen=True)
class Shift:
    """One number the solve finds, added to each of its cells."""

    name: str
    lo: float
    hi: float
    cells: tuple[Cell, ...]


def names(chain: list[Layer]) -> list[str]:
    return sorted({p.stem for layer in chain for p in (layer.folder / FOLDER).glob("*.yaml")})


def read(chain: list[Layer], name: str) -> Calibration:
    """The calibration called `name`, from the first project of the chain that has calibrations/<name>.yaml."""
    if not _NAME.fullmatch(name) or name.endswith((".yaml", ".yml")):
        raise SpecError(f"calibrate {name!r}: name a file of {FOLDER}/ without .yaml (letters, digits, '-', '_', '.')")
    rel = Path(FOLDER) / f"{name}.yaml"
    path = extends.find(chain, rel)
    if path is None:
        have = names(chain)
        near = difflib.get_close_matches(name, have, n=3)
        raise SpecError(
            f"calibrate {name}: the project has no {rel}"
            + (
                f"; closest: {', '.join(near)}"
                if near
                else f"; it has {', '.join(have)}"
                if have
                else "; write the file: match: the summaries to meet, adjust: the coefficient rows that may move"
            )
        )
    return parse(load_yaml(path.read_text()), name, path)


def parse(raw, name: str, path: Path) -> Calibration:
    where = f"{FOLDER}/{name}.yaml"
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: a calibration holds match: and adjust: (and {', '.join(KEYS[3:])})")
    for key in raw:
        if key not in KEYS:
            close = difflib.get_close_matches(str(key), KEYS, n=1)
            raise SpecError(
                f"{where}: no key {key!r}"
                + (f"; did you mean {close[0]!r}?" if close else f"; a calibration holds {', '.join(KEYS)}")
            )
    description = raw.get("description")
    if description is not None and not isinstance(description, str):
        raise SpecError(f"{where}: description: is text")
    match = []
    for i, entry in enumerate(_listed(raw.get("match"))):
        at = f"{where}: match[{i}]"
        if isinstance(entry, str):
            match.append(Match(entry))
        elif isinstance(entry, dict) and isinstance(entry.get("summary"), str) and set(entry) <= {"summary", "weight"}:
            weight = entry.get("weight", 1.0)
            if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not weight > 0:
                raise SpecError(f"{at}: weight: is a number above 0; got {weight!r}")
            match.append(Match(entry["summary"], float(weight)))
        else:
            raise SpecError(f"{at}: is a summary's name, or {{summary: name, weight: 2}}")
    if not match:
        raise SpecError(f"{where}: needs match:, the summaries to meet; each has a target (targets: in summaries.yaml)")
    if len({m.summary for m in match}) < len(match):
        raise SpecError(f"{where}: match: names a summary twice")
    adjust = [_adjust(entry, f"{where}: adjust[{i}]") for i, entry in enumerate(_listed(raw.get("adjust")))]
    if not adjust:
        raise SpecError(
            f"{where}: needs adjust:, the coefficient rows that may move, such as "
            f'- rows: {{tour_mode_choice: "ASC[work/*]"}}'
        )
    watch = _listed(raw.get("watch"))
    if not all(isinstance(w, str) for w in watch):
        raise SpecError(f"{where}: watch: lists summaries by name")
    both = sorted({m.summary for m in match} & set(watch))
    if both:
        raise SpecError(f"{where}: {', '.join(both)} is under match: and watch:; a summary is matched or only watched")
    passes = raw.get("passes", PASSES)
    if isinstance(passes, bool) or not isinstance(passes, int) or passes < 1:
        raise SpecError(f"{where}: passes: is a whole number of reruns, 1 or more; got {passes!r}")
    flow = raw.get("flow")
    if flow is not None and not isinstance(flow, str):
        raise SpecError(f"{where}: flow: is the name of a flow of project.yaml's run:")
    method = _method(raw.get("method"), f"{where}: method")
    return Calibration(name, path, description, tuple(match), tuple(adjust), tuple(watch), passes, flow, method)


def _method(raw, where: str) -> Method:
    """method: newton, or {use: spsa, spsa: {iterations: 200}}: the method and the options of that method."""
    if raw is None:
        return Method()
    if isinstance(raw, str):
        raw = {"use": raw}
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: is a method's name ({', '.join(METHODS)}) or {{use: NAME, NAME: {{its options}}}}")
    unknown = [k for k in raw if k != "use" and k not in METHODS]
    if unknown:
        near = difflib.get_close_matches(str(unknown[0]), ["use", *METHODS], n=1)
        raise SpecError(
            f"{where}: unknown key {unknown[0]!r}"
            + (f"; did you mean {near[0]!r}?" if near else "")
            + f". Its keys are use and a block of options for each method: {', '.join(METHODS)}"
        )
    use = raw.get("use", "newton")
    if use not in METHODS:
        near = difflib.get_close_matches(str(use), list(METHODS), n=1)
        raise SpecError(
            f"{where}: use: {use!r} is not a method"
            + (f"; did you mean {near[0]!r}?" if near else "")
            + f". The methods are {', '.join(METHODS)}"
        )
    options = dict(METHODS[use])
    for method, given in raw.items():  # every block is checked, the one in use is kept
        if method == "use":
            continue
        if given is None:
            given = {}
        if not isinstance(given, dict):
            raise SpecError(f"{where}: {method}: is a mapping of that method's options")
        for key, value in given.items():
            if key not in METHODS[method]:
                near = difflib.get_close_matches(str(key), list(METHODS[method]), n=1)
                raise SpecError(
                    f"{where}: {method}: unknown option {key!r}"
                    + (f"; did you mean {near[0]!r}?" if near else "")
                    + f". Its options are {', '.join(METHODS[method])}"
                )
            default = METHODS[method][key]
            flag = isinstance(default, bool)
            if flag != isinstance(value, bool) or (
                not flag and not isinstance(value, int | float) and value is not None
            ):
                raise SpecError(
                    f"{where}: {method}: {key}: is {'true or false' if flag else 'a number'}; got {value!r}"
                )
            if not flag and value is not None and key != "seed" and value <= 0:
                raise SpecError(f"{where}: {method}: {key}: is above 0; got {value!r}")
            if method == use:
                options[key] = value
    return Method(str(use), tuple(options.items()))


def _listed(value) -> list:
    return [] if value is None else list(value) if isinstance(value, (list, tuple)) else [value]


def _adjust(entry, where: str) -> Adjust:
    if not isinstance(entry, dict) or not isinstance(entry.get("rows"), dict) or not entry["rows"]:
        raise SpecError(
            f'{where}: needs rows:, a model and its row patterns, such as rows: {{tour_mode: "asc[*/bus]"}}'
        )
    unknown = sorted(set(entry) - set(ADJUST_KEYS))
    if unknown:
        raise SpecError(f"{where}: unknown keys {unknown}; an entry takes {', '.join(ADJUST_KEYS)}")
    rows = {}
    for model, patterns in entry["rows"].items():
        found = tuple(_listed(patterns))
        for p in found:
            if not isinstance(p, str) or _PATTERN.match(p) is None:
                raise SpecError(f"{where}: rows.{model}: {p!r} is not a row pattern, name or name[key/key]")
        if not found:
            raise SpecError(f"{where}: rows.{model}: has no row pattern")
        rows[str(model)] = found
    per = tuple(_listed(entry.get("per")))
    if any(p not in PER for p in per) or len(set(per)) < len(per):
        raise SpecError(f"{where}: per: is one or more of {', '.join(PER)} (one shift for each value); got {per}")
    limit = entry.get("limit", list(LIMIT))
    ok = (
        isinstance(limit, (list, tuple))
        and len(limit) == 2
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in limit)
    )
    if not ok or not limit[0] <= 0 <= limit[1] or limit[0] == limit[1]:
        raise SpecError(
            f"{where}: limit: is [lowest, highest], how far the shift may go from the value now, such as [-2, 2]"
        )
    name = entry.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise SpecError(f"{where}: name: is text, how the outputs call the shift")
    return Adjust(rows, per, float(limit[0]), float(limit[1]), name, where)


# ---------------------------------------------------------------------------- cells and shifts
def _fits(pattern: str, value: str) -> bool:
    """Whether a pattern part takes a value: `*` any text inside it, `a|b` either, and a CSV key that is itself a
    list (`work|school`) by any of its values."""
    values = {value, *(v.strip() for v in value.split("|"))}
    return any(fnmatch.fnmatchcase(v, p.strip()) for p in pattern.split("|") for v in values)


def _matches(pattern: str, name: str, index: str, alt: str) -> bool:
    m = _PATTERN.match(pattern)
    assert m is not None
    if not _fits(m[1], name):
        return False
    if m[2] is None:
        return True
    keys = [k for k in index.split(KEY_SEP) if k] + ([alt] if alt else [])
    parts = [p.strip() for p in m[2].split(KEY_SEP)] if m[2].strip() else []
    return len(parts) == len(keys) and all(_fits(p, k) for p, k in zip(parts, keys))


def shifts(cal: Calibration, tables: dict[str, pl.DataFrame]) -> tuple[list[Shift], list[str]]:
    """(the shifts the calibration's adjust: entries make, notes on cells left out). tables: for each model it
    names, the model's coefficient table (name, index, value, alt: CompiledModel.coefficients)."""
    out: list[Shift] = []
    notes: list[str] = []
    taken: dict[tuple, str] = {}
    for entry in cal.adjust:
        groups: dict[tuple, list[Cell]] = {}
        for model, patterns in entry.rows.items():
            if model not in tables:
                near = difflib.get_close_matches(model, list(tables), n=3)
                raise SpecError(
                    f"{entry.where}: rows.{model}: the run has no model {model} with a coefficients file"
                    + (f"; closest: {', '.join(near)}" if near else "")
                )
            table = tables[model]
            for pattern in patterns:
                hit = [
                    Cell(model, r["name"], r["index"] or "", r[ALT_COLUMN] or "", float(r["value"]))
                    for r in table.iter_rows(named=True)
                    if _matches(pattern, r["name"], r["index"] or "", r[ALT_COLUMN] or "")
                ]
                if not hit:
                    have = sorted(set(table["name"].to_list()))
                    wanted = _PATTERN.match(pattern)
                    assert wanted is not None
                    near = difflib.get_close_matches(wanted[1], have, n=3)
                    raise SpecError(
                        f"{entry.where}: rows.{model}: {pattern!r} is no cell of its coefficients file"
                        + (f"; coefficients like it: {', '.join(near)}" if near else "")
                        + ". Write a coefficient as the spec reads it: name[key/alternative]"
                    )
                off = [c for c in hit if abs(c.value) >= UNAVAILABLE]
                if off:
                    notes.append(
                        f"{entry.where}: {pattern!r} leaves out {len(off)} cells at {off[0].value:g}, which switch an "
                        f"alternative off (such as {off[0].shown})"
                    )
                for cell in hit:
                    if abs(cell.value) >= UNAVAILABLE:
                        continue
                    key = tuple(getattr(cell, p) for p in entry.per)
                    if cell not in groups.setdefault(key, []):
                        groups[key].append(cell)
        if not groups:
            raise SpecError(f"{entry.where}: every cell its rows pick switches an alternative off; nothing can move")
        base = entry.name or "; ".join(f"{m}: {' '.join(p)}" for m, p in entry.rows.items())
        for key, cells in groups.items():
            name = base if not entry.per else f"{base} {{{', '.join(k or '-' for k in key)}}}"
            for cell in cells:
                at = (cell.model, cell.name, cell.index, cell.alt)
                if at in taken:
                    raise SpecError(
                        f"{entry.where}: {cell.shown} is moved by two shifts ({taken[at]!r} and {name!r}); "
                        f"a cell belongs to one"
                    )
                taken[at] = name
            out.append(Shift(name, entry.lo, entry.hi, tuple(cells)))
    if len({s.name for s in out}) < len(out):
        raise SpecError(f"{cal.label}: two adjust: entries make shifts of the same name; give each a name:")
    return out, notes


def moved(cell: Cell, value: float) -> float:
    """A cell's value with a shift added: the shift to DECIMALS places, and the sum without the float's tail
    (-0.15239190000000002). A shift of 0 leaves the cell as its file has it."""
    value = round(float(value), DECIMALS)
    return cell.value if value == 0 else round(cell.value + value, DECIMALS + 4)


def rows(found: list[Shift], values, every: bool = False) -> dict[str, pl.DataFrame]:
    """The coefficient rows the shifts change at these values, for each model: name, index and value, as a scenario's
    coefficient CSV has them (the alternative is the index's last key). A shift at 0 changes nothing and is left
    out, unless every: is set."""
    out: dict[str, list[tuple[str, str, float]]] = {}
    for shift, value in zip(found, np.asarray(values, float)):
        if round(float(value), DECIMALS) == 0 and not every:
            continue
        for cell in shift.cells:
            after = moved(cell, value)
            for keys in index_patterns(cell.index):
                index = KEY_SEP.join([*keys, *([cell.alt] if cell.alt else [])])
                out.setdefault(cell.model, []).append((cell.name, index, after))
    schema = {"name": pl.String, "index": pl.String, "value": pl.Float64}
    return {model: pl.DataFrame(lines, schema=schema, orient="row") for model, lines in out.items()}


# ---------------------------------------------------------------------------- the scenario that keeps the result
def scenario_file(root: Path, name: str) -> Path:
    return Path(root) / scenarios.FOLDER / f"{name}.yaml"


def ours(path: Path) -> bool:
    """Whether a scenario file is one a calibration wrote."""
    return path.is_file() and path.read_text().startswith(MARK)


def clear_scenario(root: Path, name: str) -> None:
    """Take away the scenario a calibration of this name wrote before, with its row files. A scenario of the name
    that someone else wrote is an error: the calibration's result would replace it."""
    path = scenario_file(root, name)
    if not path.exists():
        return
    if not ours(path):
        raise SpecError(
            f"{scenarios.FOLDER}/{name}.yaml is a scenario of the project; a calibration keeps its result as the "
            f"scenario of its own name, so give the calibration another name"
        )
    for csv in path.parent.glob(f"{name}_*.csv"):
        csv.unlink()
    path.unlink()


def write_scenario(root: Path, cal: Calibration, changed: dict[str, pl.DataFrame], note: str = "") -> Path | None:
    """The rows as the project's scenario of the calibration's name (scenarios/<name>.yaml and one CSV for each
    model), replacing the one it wrote before. None, and no file, when no row changes."""
    clear_scenario(root, cal.name)
    if not changed:
        return None
    path = scenario_file(root, cal.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    files = {}
    for model, table in changed.items():
        files[model] = f"{cal.name}_{model}.csv"
        table.with_columns(pl.col("index").replace("", None)).write_csv(path.parent / files[model])
    body = {
        "description": f"calibration {cal.name}" + (f": {cal.description}" if cal.description else ""),
        "coefficients": files,
    }
    text = yaml.safe_dump(body, sort_keys=False, width=120, allow_unicode=True)
    lines = [f"{MARK} {cal.name}{': ' + note if note else ''}"]
    lines.append(f"# the rows {FOLDER}/{cal.name}.yaml moved; `choicegraph calibrate {cal.name} --accept` writes them")
    lines.append("# into the coefficient files and takes this scenario away")
    path.write_text("\n".join(lines) + "\n" + text)
    return path
