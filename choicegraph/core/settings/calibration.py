"""Calibration files: `calibrations/<name>/calibration.yaml`, one file that says what to run, which coefficients
may move, the targets to meet and the method that finds the moves. Its target CSVs sit beside it.

    # calibrations/work_modes/calibration.yaml
    description: work tour mode shares to the 2023 survey
    run: {through: tour_mode_choice}         # a pass stops after this model; one full run at the end is saved
    parameters:
      - rows: {tour_mode_choice: "ASC_*[work/*]"}   # cells of that model's coefficients file; or {re: "^ASC_"}
        group: alt                                  # one shift for each alternative
        move: [-2, 2]                               # how far a shift may go from the value now
        bounds: [-20, 20]                           # where the value itself must stay
        keep_sign: true                             # no cell crosses 0
    targets:
      work_tour_modes:                       # a summary written here, with its target CSV beside this file
        summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
        file: work_tour_modes.csv
        tolerance: 0.01
        loss: squared                        # or absolute
        objective: true                      # false: reported against its target, never fitted
      work_distance:                         # or the name of a summary with a target in models/summaries.yaml
    watch: [tour_modes]                      # reported before and after, with no target
    passes: 6                                # reruns at most
    method: {use: newton}                    # or spsa or log_ratio, each with its options under its own name

`method: log_ratio` moves each shift by the logarithm of target over model on the target rows the shift is linked
to, so under it an entry of parameters: says which rows with `link:`:

      - rows: {tour_mode_choice: "ASC_*[work/*]"}
        group: alt
        link: work_tour_modes                # the rows of that target that hold the shift's alternatives
        # link: {target: work_tour_modes, where: {car_group: none}, direction: down, damping: 0.5}

`choicegraph calibrate work_modes` finds one number for each shift, adds it to every cell the shift holds, and
keeps the result as a scenario, `scenarios/work_modes.yaml`, so the calibrated project is run, compared and looked
at as any scenario is. `--accept` then makes the cells the project's own (core.calibration.calibrate
does the finding; docs/calibration.md is the guide).

A row pattern is a coefficient the way the spec reads it, `name[key/key]`, the last key the alternative for a
coefficient read by alternative. `*` stands for any text in a name or a key, `a|b` for either, and a name alone
takes every cell of that name. `{re: TEXT}` is a regular expression instead, searched for in the cell written that
way. A pattern picks cells of the CSV as written: the row `asc,*` is one cell for each alternative it has a value
for, and a shift moves that row for every chooser it serves.
"""

from __future__ import annotations

import difflib
import fnmatch
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl
import yaml

from ..._yaml import load_yaml
from ...engine import ALT_COLUMN, KEY_SEP, index_patterns
from ...errors import SpecError
from . import extends, scenarios

if TYPE_CHECKING:
    from .extends import Layer

FOLDER = "calibrations"
FILE = "calibration.yaml"  # calibrations/<name>/calibration.yaml
KEYS = ("description", "run", "parameters", "targets", "watch", "passes", "method")
RUN_KEYS = ("flow", "through")
PARAMETER_KEYS = ("rows", "group", "move", "bounds", "keep_sign", "name", "link")
LINK_KEYS = ("target", "where", "direction", "damping")
DIRECTIONS = ("up", "down")  # of a link: up when a higher parameter raises the linked value
TARGET_KEYS = ("summary", "file", "tolerance", "value", "source", "loss", "objective", "weight")
GROUP = ("name", "index", "alt")  # group: one shift for each value of these; `one` for none, `each` for all three
LOSSES = ("squared", "absolute")
MOVE = (-5.0, 5.0)  # of a shift, unless the entry says another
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
    "log_ratio": {
        "damping": 1.0,  # the share of ln(target / model) a shift moves by
        "iterations": 20,  # of a solve at most, one model evaluation each
    },
}
UNAVAILABLE = 999.0  # a cell at or beyond -999 or 999 switches an alternative off: it is never moved
MARK = "# written by choicegraph calibrate"  # the first line of a scenario a calibration keeps its result in
RUN = "# run:"  # the line of it that names the run, which --accept checks
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_PATTERN = re.compile(r"^\s*([^\[\]\s]+)\s*(?:\[(.*)\])?\s*$")


@dataclass(frozen=True)
class Goal:
    """One entry of targets:. With `summary`, the summary is written here; with `file`, the target is the CSV beside
    calibration.yaml; with neither, the name is a summary that has its target in models/summaries.yaml."""

    name: str
    summary: dict | None = None  # the summary as summaries.yaml would write it
    file: str | None = None  # the target CSV, beside calibration.yaml
    tolerance: object = None  # as written: 0.01 or 5%
    value: str | None = None
    source: str | None = None
    loss: str = "squared"
    objective: bool = True
    weight: float = 1.0
    where: str = ""


@dataclass(frozen=True)
class Pattern:
    """One row pattern: `name[key/key]` with `*` and `a|b`, or a regular expression."""

    text: str
    regex: bool = False

    @property
    def shown(self) -> str:
        return f"re: {self.text}" if self.regex else self.text


@dataclass(frozen=True)
class Link:
    """link: of a parameters: entry: the target rows its shifts follow under method: log_ratio. A shift is linked to
    the rows of `target` that pass `where` and hold, in one of the target's group columns, the alternative of one of
    the shift's cells and, for an entry grouped by index or name, that key or name (Shift.key)."""

    target: str
    where: tuple[tuple[str, tuple[str, ...]], ...] = ()  # column -> the values a row may have
    down: bool = False  # direction: down, a higher parameter lowers the linked value
    damping: float | None = None  # in place of the method's, for the shifts of this entry


@dataclass(frozen=True)
class Parameter:
    """One entry of parameters:."""

    rows: dict[str, tuple[Pattern, ...]]  # model -> its row patterns
    group: tuple[str, ...]  # one shift for each value of these (none: one shift for all the cells)
    lo: float  # move:, how far a shift may go
    hi: float
    bounds: tuple[float | None, float | None] | None  # of a cell's value itself
    keep_sign: bool
    name: str | None
    where: str
    link: Link | None = None

    @property
    def grouped(self) -> str:
        """group: as the parameter table says it."""
        return "one" if not self.group else "each" if len(self.group) == len(GROUP) else ", ".join(self.group)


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
    targets: tuple[Goal, ...]
    parameters: tuple[Parameter, ...]
    watch: tuple[str, ...] = ()
    passes: int = PASSES
    flow: str | None = None
    through: str | None = None  # run: {through: MODEL}: a pass stops after this step
    method: Method = Method()

    @property
    def label(self) -> str:
        return f"{FOLDER}/{self.name}/{FILE}"

    @property
    def models(self) -> list[str]:
        """The models whose coefficients file it has rows of, in the order written."""
        return list(dict.fromkeys(m for a in self.parameters for m in a.rows))


@dataclass(frozen=True)
class Cell:
    """One value of a coefficients file: a row, and the alternative's column for a coefficient read by alternative."""

    model: str  # the model the calibration names the file by
    name: str
    index: str  # as the CSV writes it
    alt: str
    value: float

    @property
    def written(self) -> str:
        """The cell as a spec reads it and a pattern picks it: name[key/alternative]."""
        keys = [k for k in (self.index, self.alt) if k]
        return self.name + (f"[{KEY_SEP.join(keys)}]" if keys else "")

    @property
    def shown(self) -> str:
        return f"{self.model}: {self.written}"


@dataclass(frozen=True)
class Shift:
    """One number the solve finds, added to each of its cells."""

    name: str
    lo: float  # how far it may go: the entry's move:, cut to what bounds: and keep_sign: leave
    hi: float
    cells: tuple[Cell, ...]
    entry: Parameter | None = None

    @property
    def key(self) -> list[set[str]]:
        """What the shift is for, as the sets of values a target row linked to it must hold one of each of: the
        alternatives of its cells (when they have one), and for an entry grouped by index or name, each key of the
        index and the name. A key the CSV writes as a list (`work|school`) is any of its values."""
        out: list[set[str]] = []
        alts = {c.alt for c in self.cells if c.alt}
        if alts:
            out.append(alts)
        cell = self.cells[0]  # the cells of a shift share what its entry groups by
        for part in () if self.entry is None else self.entry.group:
            if part == "index":
                out += [{v.strip() for v in k.split("|")} for k in cell.index.split(KEY_SEP) if k and k != "*"]
            elif part == "name":
                out.append({cell.name})
        return out


def names(chain: list[Layer]) -> list[str]:
    return sorted({p.parent.name for layer in chain for p in (layer.folder / FOLDER).glob(f"*/{FILE}")})


def read(chain: list[Layer], name: str) -> Calibration:
    """The calibration called `name`, from the first project of the chain that has calibrations/<name>/calibration.yaml."""
    if not _NAME.fullmatch(name) or name.endswith((".yaml", ".yml")):
        raise SpecError(f"calibrate {name!r}: name a folder of {FOLDER}/ (letters, digits, '-', '_', '.')")
    rel = Path(FOLDER) / name / FILE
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
                else "; write the file: targets: the summaries to meet, parameters: the coefficient rows that may move"
            )
        )
    return parse(load_yaml(path.read_text(encoding="utf-8")), name, path)


def parse(raw, name: str, path: Path) -> Calibration:
    where = f"{FOLDER}/{name}/{FILE}"
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: a calibration holds targets: and parameters: (and {', '.join(KEYS[:2] + KEYS[4:])})")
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
    flow, through = _run(raw.get("run"), f"{where}: run")
    targets = _targets(raw.get("targets"), where)
    if not any(g.objective for g in targets):
        raise SpecError(
            f"{where}: needs targets:, the summaries to meet, such as work_modes: {{summary: {{from: tours, "
            f"share_of: tour_mode}}, file: work_modes.csv, tolerance: 0.01}}"
            + ("; every one it has says objective: false, so there is nothing to fit" if targets else "")
        )
    parameters = [
        _parameter(entry, f"{where}: parameters[{i}]") for i, entry in enumerate(_listed(raw.get("parameters")))
    ]
    if not parameters:
        raise SpecError(
            f"{where}: needs parameters:, the coefficient rows that may move, such as "
            f'- rows: {{tour_mode_choice: "ASC[work/*]"}}'
        )
    watch = _listed(raw.get("watch"))
    if not all(isinstance(w, str) for w in watch):
        raise SpecError(f"{where}: watch: lists summaries by name")
    both = sorted({g.name for g in targets} & set(watch))
    if both:
        raise SpecError(f"{where}: {', '.join(both)} is under targets: and watch:; a summary is one or the other")
    passes = raw.get("passes", PASSES)
    if isinstance(passes, bool) or not isinstance(passes, int) or passes < 1:
        raise SpecError(f"{where}: passes: is a whole number of reruns, 1 or more; got {passes!r}")
    method = _method(raw.get("method"), f"{where}: method")
    return Calibration(
        name, path, description, tuple(targets), tuple(parameters), tuple(watch), passes, flow, through, method
    )


def _run(raw, where: str) -> tuple[str | None, str | None]:
    """run: {flow: NAME, through: MODEL}: the flow of project.yaml's run: a pass runs, and the step it stops after."""
    if raw is None:
        return None, None
    if not isinstance(raw, dict) or set(raw) - set(RUN_KEYS):
        raise SpecError(
            f"{where}: takes through:, the model a pass stops after, and flow:, a flow of project.yaml's run:"
        )
    for key in RUN_KEYS:
        if raw.get(key) is not None and (not isinstance(raw[key], str) or not raw[key].strip()):
            what = "the name of a step of the run" if key == "through" else "the name of a flow of project.yaml's run:"
            raise SpecError(f"{where}: {key}: is {what}")
    return raw.get("flow"), raw.get("through")


def _targets(raw, where: str) -> list[Goal]:
    """targets: a mapping of each target's name to its settings, or a list of names of summaries.yaml."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)) and all(isinstance(n, str) for n in raw):
        raw = dict.fromkeys(raw)
    if not isinstance(raw, dict):
        raise SpecError(
            f"{where}: targets: maps a name to its target, such as work_modes: {{summary: {{from: tours, share_of: "
            f"tour_mode}}, file: work_modes.csv, tolerance: 0.01}}, or lists summaries that have a target in "
            f"summaries.yaml"
        )
    out = []
    for name, body in raw.items():
        at = f"{where}: targets.{name}"
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise SpecError(f"{at}: a target's name is made of letters, digits, '-', '_' and '.'")
        body = {} if body is None else body
        if not isinstance(body, dict):
            raise SpecError(f"{at}: is a mapping of {', '.join(TARGET_KEYS)}, or empty for a summary of summaries.yaml")
        unknown = [k for k in body if k not in TARGET_KEYS]
        if unknown:
            close = difflib.get_close_matches(str(unknown[0]), TARGET_KEYS, n=1)
            raise SpecError(
                f"{at}: unknown key {unknown[0]!r}"
                + (f"; did you mean {close[0]!r}?" if close else "")
                + f". A target takes {', '.join(TARGET_KEYS)}"
            )
        summary, file = body.get("summary"), body.get("file")
        if summary is not None and (not isinstance(summary, dict) or not summary):
            raise SpecError(f"{at}: summary: is a summary as summaries.yaml writes one, such as {{from: tours, ...}}")
        if file is not None and (not isinstance(file, str) or not file.strip()):
            raise SpecError(f"{at}: file: is a CSV beside {FILE}, such as file: {name}.csv")
        if summary is not None and file is None:
            raise SpecError(f"{at}: a summary written here needs file:, its target CSV beside {FILE}")
        if file is not None and "tolerance" not in body:
            raise SpecError(
                f"{at}: needs tolerance:, how far the model may be from the target: a number in the value's unit "
                f"(0.01 of a share is one percentage point) or a share of the target (5%)"
            )
        if file is None and any(k in body for k in ("tolerance", "value", "source")):
            given = next(k for k in ("tolerance", "value", "source") if k in body)
            raise SpecError(
                f"{at}: {given}: goes with file:. With no file:, the target is the one summaries.yaml gives {name}"
            )
        loss = body.get("loss", LOSSES[0])
        if loss not in LOSSES:
            raise SpecError(f"{at}: loss: is {' or '.join(LOSSES)}; got {loss!r}")
        objective = body.get("objective", True)
        if not isinstance(objective, bool):
            raise SpecError(f"{at}: objective: is true (fitted) or false (reported only); got {objective!r}")
        weight = body.get("weight", 1.0)
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not weight > 0:
            raise SpecError(f"{at}: weight: is a number above 0; got {weight!r}")
        out.append(
            Goal(
                name,
                summary,
                file,
                body.get("tolerance"),
                None if body.get("value") is None else str(body["value"]),
                None if body.get("source") is None else str(body["source"]),
                str(loss),
                objective,
                float(weight),
                at,
            )
        )
    return out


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
            if key == "damping" and value > 1:
                raise SpecError(f"{where}: {method}: damping: is above 0 and at most 1, the whole step; got {value!r}")
            if method == use:
                options[key] = value
    return Method(str(use), tuple(options.items()))


def _listed(value) -> list:
    return [] if value is None else list(value) if isinstance(value, (list, tuple)) else [value]


def _pair(value, where: str, what: str, open_ends: bool = False) -> tuple:
    ok = isinstance(value, (list, tuple)) and len(value) == 2
    for v in value if ok else ():
        ok = ok and ((v is None and open_ends) or (isinstance(v, (int, float)) and not isinstance(v, bool)))
    if not ok:
        raise SpecError(f"{where}: is [lowest, highest], {what}")
    return tuple(None if v is None else float(v) for v in value)


def _parameter(entry, where: str) -> Parameter:
    if not isinstance(entry, dict) or not isinstance(entry.get("rows"), dict) or not entry["rows"]:
        raise SpecError(
            f'{where}: needs rows:, a model and its row patterns, such as rows: {{tour_mode: "asc[*/bus]"}}'
        )
    unknown = [k for k in entry if k not in PARAMETER_KEYS]
    if unknown:
        close = difflib.get_close_matches(str(unknown[0]), PARAMETER_KEYS, n=1)
        raise SpecError(
            f"{where}: unknown key {unknown[0]!r}"
            + (f"; did you mean {close[0]!r}?" if close else "")
            + f". An entry takes {', '.join(PARAMETER_KEYS)}"
        )
    rows = {}
    for model, patterns in entry["rows"].items():
        found = []
        for p in _listed(patterns):
            if isinstance(p, dict) and set(p) == {"re"} and isinstance(p["re"], str) and p["re"]:
                try:
                    re.compile(p["re"])
                except re.error as exc:
                    raise SpecError(
                        f"{where}: rows.{model}: re: {p['re']!r} is not a regular expression: {exc}"
                    ) from None
                found.append(Pattern(p["re"], True))
            elif isinstance(p, str) and _PATTERN.match(p) is not None:
                found.append(Pattern(p))
            else:
                raise SpecError(
                    f"{where}: rows.{model}: {p!r} is not a row pattern: name, name[key/key], or {{re: expression}}"
                )
        if not found:
            raise SpecError(f"{where}: rows.{model}: has no row pattern")
        rows[str(model)] = tuple(found)
    given = entry.get("group", "one")
    group = () if given == "one" else GROUP if given == "each" else tuple(_listed(given))
    if any(g not in GROUP for g in group) or len(set(group)) < len(group):
        raise SpecError(
            f"{where}: group: is one (a single shift), each (a shift for every cell), or one or more of "
            f"{', '.join(GROUP)} (a shift for each value); got {given!r}"
        )
    lo, hi = _pair(
        entry.get("move", list(MOVE)), f"{where}: move:", "how far the shift may go from the value now, such as [-2, 2]"
    )
    if not lo <= 0 <= hi or lo == hi:
        raise SpecError(f"{where}: move: is [lowest, highest] around 0, such as [-2, 2]; got [{lo:g}, {hi:g}]")
    bounds = None
    if entry.get("bounds") is not None:
        bounds = _pair(
            entry["bounds"],
            f"{where}: bounds:",
            "where a cell's value itself must stay, such as [-10, 0]; leave an end open with null",
            open_ends=True,
        )
        if bounds[0] is not None and bounds[1] is not None and not bounds[0] < bounds[1]:
            raise SpecError(f"{where}: bounds: the lowest is below the highest; got [{bounds[0]:g}, {bounds[1]:g}]")
    keep_sign = entry.get("keep_sign", False)
    if not isinstance(keep_sign, bool):
        raise SpecError(f"{where}: keep_sign: is true or false; got {keep_sign!r}")
    name = entry.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise SpecError(f"{where}: name: is text, how the outputs call the shift")
    return Parameter(rows, group, lo, hi, bounds, keep_sign, name, where, _link(entry.get("link"), f"{where}: link"))


def _link(raw, where: str) -> Link | None:
    """link: TARGET, or {target: TARGET, where: {column: value or values}, direction: up or down, damping: 0.5}."""
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = {"target": raw}
    if not isinstance(raw, dict) or not isinstance(raw.get("target"), str) or not raw["target"].strip():
        raise SpecError(
            f"{where}: is the name of a target, or {{target: NAME, where: {{column: value}}, direction: up or down, "
            f"damping: 0.5}}"
        )
    unknown = [k for k in raw if k not in LINK_KEYS]
    if unknown:
        close = difflib.get_close_matches(str(unknown[0]), LINK_KEYS, n=1)
        raise SpecError(
            f"{where}: unknown key {unknown[0]!r}"
            + (f"; did you mean {close[0]!r}?" if close else "")
            + f". A link takes {', '.join(LINK_KEYS)}"
        )
    rows = raw.get("where") or {}
    if not isinstance(rows, dict) or not all(isinstance(c, str) for c in rows):
        raise SpecError(f"{where}: where: maps a column of the target to the value its rows have, or a list of values")
    picked = []
    for column, values in rows.items():
        values = _listed(values)
        if not values or any(isinstance(v, (dict, list, tuple)) or v is None for v in values):
            raise SpecError(f"{where}: where: {column}: is a value or a list of values")
        picked.append((column, tuple(str(v) for v in values)))
    direction = raw.get("direction", DIRECTIONS[0])
    if direction not in DIRECTIONS:
        raise SpecError(
            f"{where}: direction: is up (a higher parameter raises the linked value) or down; got {direction!r}"
        )
    damping = raw.get("damping")
    if damping is not None and (
        isinstance(damping, bool) or not isinstance(damping, (int, float)) or not 0 < damping <= 1
    ):
        raise SpecError(
            f"{where}: damping: is above 0 and at most 1, the share of ln(target / model) these shifts move by in "
            f"place of the method's; got {damping!r}"
        )
    return Link(raw["target"].strip(), tuple(picked), direction == "down", None if damping is None else float(damping))


# ---------------------------------------------------------------------------- cells and shifts
def _fits(pattern: str, value: str) -> bool:
    """Whether a pattern part takes a value: `*` any text inside it, `a|b` either, and a CSV key that is itself a
    list (`work|school`) by any of its values."""
    values = {value, *(v.strip() for v in value.split("|"))}
    return any(fnmatch.fnmatchcase(v, p.strip()) for p in pattern.split("|") for v in values)


def _matches(pattern: Pattern, cell: Cell) -> bool:
    if pattern.regex:
        return re.search(pattern.text, cell.written) is not None
    m = _PATTERN.match(pattern.text)
    assert m is not None
    if not _fits(m[1], cell.name):
        return False
    if m[2] is None:
        return True
    keys = [k for k in cell.index.split(KEY_SEP) if k] + ([cell.alt] if cell.alt else [])
    parts = [p.strip() for p in m[2].split(KEY_SEP)] if m[2].strip() else []
    return len(parts) == len(keys) and all(_fits(p, k) for p, k in zip(parts, keys))


def _bounds(low: float | None, high: float | None) -> str:
    """bounds: as text, an open end as -inf or inf."""
    return f"[{'-inf' if low is None else format(low, 'g')}, {'inf' if high is None else format(high, 'g')}]"


def _range(entry: Parameter, cells: list[Cell]) -> tuple[float, float]:
    """How far a shift of these cells may go: the entry's move:, cut so that every cell stays inside bounds: and,
    with keep_sign:, on its side of 0. A cell outside bounds: as the file has it is an error."""
    lo, hi = entry.lo, entry.hi
    if entry.bounds is not None:
        low, high = entry.bounds
        for cell in cells:
            if (low is not None and cell.value < low) or (high is not None and cell.value > high):
                shown = _bounds(low, high)
                raise SpecError(
                    f"{entry.where}: {cell.shown} is {cell.value:g} in its file, outside bounds: {shown}; "
                    f"widen the bounds or leave the row out"
                )
        if low is not None:
            lo = max(lo, low - min(c.value for c in cells))
        if high is not None:
            hi = min(hi, high - max(c.value for c in cells))
    if entry.keep_sign:
        above = [c.value for c in cells if c.value > 0]
        below = [c.value for c in cells if c.value < 0]
        if above:
            lo = max(lo, -min(above))
        if below:
            hi = min(hi, -max(below))
    return min(lo, 0.0), max(hi, 0.0)


def shifts(cal: Calibration, tables: dict[str, pl.DataFrame]) -> tuple[list[Shift], list[str]]:
    """(the shifts the calibration's parameters: entries make, notes on cells left out). tables: for each model it
    names, the model's coefficient table (name, index, value, alt: CompiledModel.coefficients)."""
    out: list[Shift] = []
    notes: list[str] = []
    taken: dict[tuple, str] = {}
    for entry in cal.parameters:
        groups: dict[tuple, list[Cell]] = {}
        for model, patterns in entry.rows.items():
            if model not in tables:
                near = difflib.get_close_matches(model, list(tables), n=3)
                raise SpecError(
                    f"{entry.where}: rows.{model}: the run has no model {model} with a coefficients file"
                    + (f"; closest: {', '.join(near)}" if near else "")
                )
            table = tables[model]
            every = [
                Cell(model, r["name"], r["index"] or "", r[ALT_COLUMN] or "", float(r["value"]))
                for r in table.iter_rows(named=True)
            ]
            for pattern in patterns:
                hit = [cell for cell in every if _matches(pattern, cell)]
                if not hit:
                    have = sorted(set(table["name"].to_list()))
                    wanted = None if pattern.regex else _PATTERN.match(pattern.text)
                    near = difflib.get_close_matches(wanted[1], have, n=3) if wanted is not None else []
                    raise SpecError(
                        f"{entry.where}: rows.{model}: {pattern.shown!r} is no cell of its coefficients file"
                        + (f"; coefficients like it: {', '.join(near)}" if near else "")
                        + (
                            f". An expression is searched for in a cell written name[key/alternative], such as "
                            f"{every[0].written}"
                            if pattern.regex and every
                            else ". Write a coefficient as the spec reads it: name[key/alternative]"
                        )
                    )
                off = [c for c in hit if abs(c.value) >= UNAVAILABLE]
                if off:
                    notes.append(
                        f"{entry.where}: {pattern.shown!r} leaves out {len(off)} cells at {off[0].value:g}, which "
                        f"switch an alternative off (such as {off[0].shown})"
                    )
                for cell in hit:
                    if abs(cell.value) >= UNAVAILABLE:
                        continue
                    key = tuple(getattr(cell, p) for p in entry.group)
                    if cell not in groups.setdefault(key, []):
                        groups[key].append(cell)
        if not groups:
            raise SpecError(f"{entry.where}: every cell its rows pick switches an alternative off; nothing can move")
        base = entry.name or "; ".join(f"{m}: {' '.join(p.shown for p in ps)}" for m, ps in entry.rows.items())
        for key, cells in groups.items():
            name = base if not entry.group else f"{base} {{{', '.join(k or '-' for k in key)}}}"
            for cell in cells:
                at = (cell.model, cell.name, cell.index, cell.alt)
                if at in taken:
                    raise SpecError(
                        f"{entry.where}: {cell.shown} is moved by two shifts ({taken[at]!r} and {name!r}); "
                        f"a cell belongs to one"
                    )
                taken[at] = name
            lo, hi = _range(entry, cells)
            if hi - lo < 10.0**-DECIMALS:
                notes.append(
                    f"{entry.where}: the shift {name!r} cannot move: bounds: and keep_sign: leave its cells no room"
                )
            out.append(Shift(name, lo, hi, tuple(cells), entry))
    if len({s.name for s in out}) < len(out):
        raise SpecError(f"{cal.label}: two parameters: entries make shifts of the same name; give each a name:")
    return out, notes


def table(
    found: list[Shift],
    files: Callable[[Cell], str],
    linked: dict[str, list[str]] | None = None,
    links: dict[str, str] | None = None,
) -> pl.DataFrame:
    """The parameter table: one row for each cell a shift may move, with the shift it belongs to, its file, its
    value, how far it may move, the bounds on the value and the targets its shift is linked to.
    files: the file that gives a cell its value, as the table names it; linked: shift -> the targets that answer it;
    links: shift -> the target rows its link: names, the ones method: log_ratio moves it by."""
    lines = []
    for shift in found:
        entry = shift.entry
        low, high = (None, None) if entry is None or entry.bounds is None else entry.bounds
        for cell in shift.cells:
            lines.append(
                (
                    shift.name,
                    "" if entry is None else entry.grouped,
                    cell.model,
                    files(cell),
                    cell.name,
                    cell.index,
                    cell.alt,
                    cell.value,
                    shift.lo,
                    shift.hi,
                    low,
                    high,
                    False if entry is None else entry.keep_sign,
                    ", ".join((linked or {}).get(shift.name, [])),
                    (links or {}).get(shift.name, ""),
                )
            )
    schema = {
        "shift": pl.String,
        "group": pl.String,
        "model": pl.String,
        "file": pl.String,
        "name": pl.String,
        "index": pl.String,
        "alt": pl.String,
        "value": pl.Float64,
        "move_lowest": pl.Float64,
        "move_highest": pl.Float64,
        "bound_lowest": pl.Float64,
        "bound_highest": pl.Float64,
        "keep_sign": pl.Boolean,
        "targets": pl.String,
        "link": pl.String,
    }
    return pl.DataFrame(lines, schema=schema, orient="row")


def table_lines(
    found: list[Shift], linked: dict[str, list[str]] | None = None, links: dict[str, str] | None = None
) -> list[str]:
    """The parameter table by shift, a line each, for the console: its cells and their values, how far it may move
    (the entry's move:, cut to what bounds: and keep_sign: leave), the targets that answer it and, with link:, the
    target rows it is linked to."""
    lines = []
    for shift in found:
        values = [c.value for c in shift.cells]
        files = sorted({c.model for c in shift.cells})
        span = f"{min(values):g}" if min(values) == max(values) else f"{min(values):g} to {max(values):g}"
        entry = shift.entry
        extra = []
        if entry is not None and entry.bounds is not None:
            low, high = entry.bounds
            extra.append(f"bounds {_bounds(low, high)}")
        if entry is not None and entry.keep_sign:
            extra.append("keeps its sign")
        targets = ", ".join((linked or {}).get(shift.name, [])) or "none"
        link = (links or {}).get(shift.name)
        lines.append(
            f"{shift.name}: {len(shift.cells)} cells of {', '.join(files)}, now {span}; may move "
            f"{shift.lo:g} to {shift.hi:+g}"
            + "".join(f", {e}" for e in extra)
            + f"; targets: {targets}"
            + (f"; link: {link}" if link else "")
        )
    return lines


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
    return path.is_file() and path.read_text(encoding="utf-8").startswith(MARK)


def free_scenario(root: Path, name: str) -> None:
    """Raises when the project has a scenario of a calibration's name that no calibration wrote: the calibration's
    result would replace it."""
    path = scenario_file(root, name)
    if path.exists() and not ours(path):
        raise SpecError(
            f"{scenarios.FOLDER}/{name}.yaml is a scenario of the project; a calibration keeps its result as the "
            f"scenario of its own name, so give the calibration another name"
        )


def clear_scenario(root: Path, name: str) -> None:
    """Take away the scenario a calibration of this name wrote before, with its row files."""
    free_scenario(root, name)
    path = scenario_file(root, name)
    if not path.exists():
        return
    # the row files this scenario names, and no other file that starts like them (calibration modes_by_income's)
    for file in ((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("coefficients") or {}).values():
        if Path(file).name == file and file.startswith(f"{name}_"):
            (path.parent / file).unlink(missing_ok=True)
    path.unlink()


def run_of(path: Path) -> str | None:
    """The run (its name under runs/) whose shifts a scenario of a calibration holds."""
    line = next((x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith(RUN)), None)
    return None if line is None else line[len(RUN) :].strip()


def write_scenario(root: Path, cal: Calibration, changed: dict[str, pl.DataFrame], note: str, run: str) -> Path | None:
    """The rows as the project's scenario of the calibration's name (scenarios/<name>.yaml and one CSV for each
    model), replacing the one it wrote before. None, and no file, when no row changes. run: the run they are from."""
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
    lines.append(f"{RUN} {run}")
    lines.append(f"# the rows {cal.label} moved; `choicegraph calibrate {cal.name} --accept` writes them")
    lines.append("# into the project's coefficients and takes this scenario away")
    path.write_text("\n".join(lines) + "\n" + text, encoding="utf-8")
    return path
