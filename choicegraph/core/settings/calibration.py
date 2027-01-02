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
    survey: ../../../survey                  # a survey project, as an estimation's: the targets with no file: are of it
    targets:
      work_tour_modes:                       # a summary written here, with its target CSV beside this file
        summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
        file: work_tour_modes.csv
        tolerance: 0.01
        widen: true                          # false: rows with few observations (n) are held as tightly as the others
        warn: [25%, 50%]                     # the sampling errors to warn of, and to warn of strongly
        loss: squared                        # or absolute
        objective: true                      # false: only reported against its target
      school_modes:                          # tolerance: and no file:, worked out from the survey (core.calibration.survey_targets)
        summary: {from: tours, where: tour_type == 'school', share_of: tour_mode}
        tolerance: 0.01
      work_distance:                         # or the name of a summary with a target in models/summaries.yaml
      traffic:                               # or traffic counts, beside what the road assignment puts on those links
        counts: traffic.csv                  # link_id, period, count (core.tables.road_counts)
        by: [screenline, period]             # the rows of one name are added up. Left out: each row alone
        tolerance: 10%
    watch: [tour_modes]                      # reported before and after, with no target
    passes: 6                                # reruns at most
    method: {use: newton}                    # or spsa or log_ratio, each with its options under its own name

`method: log_ratio` moves each shift by the logarithm of target over model on the target rows the shift is linked
to, so under it an entry of parameters: says which rows with `link:`:

      - rows: {tour_mode_choice: "ASC_*[work/*]"}
        group: alt
        link: work_tour_modes                # the rows of that target that hold the shift's alternatives
        # link: {target: work_tour_modes, where: {car_group: none}, direction: down, damping: 0.5}

Under any method, a target that no model's probabilities give (a Python summary, traffic counts) needs a link: to it, from the entry
whose shift moves it: it is then counted again in each pass (core.calibration.calibrate.Replies).

`choicegraph calibrate work_modes` finds one number for each shift, adds it to every cell the shift holds, and
keeps the result as a scenario, `scenarios/work_modes.yaml`, so the calibrated project is run, compared and looked
at as any scenario is. `--accept` then makes the cells the project's own (core.calibration.calibrate
does the finding; docs/calibration.md is the guide).

A try is the same calibration done another way: fewer shifts, a wider range, one target less. `calibrations/work_modes/tries/
apart.yaml` holds the keys that differ and nothing else, and is called work_modes.apart, as its run and its scenario are:

    description: the shared rides of 2 and of 3 each with its own shift
    parameters: [...]                        # in place of the calibration's
    targets:
      school_modes: null                     # left out
      work_tour_modes: {tolerance: 0.02}     # the rest of it stays

`parameters:` is read by core.settings.parameters, as an estimation's is; its docstring says what a row pattern
picks. Each of its groups is a shift here.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import at_file
from . import extends, parameters, scenarios
from .fitted_values import Held
from .parameters import Cell, Group, Parameter

if TYPE_CHECKING:
    from .extends import Layer

FOLDER = "calibrations"
FILE = "calibration.yaml"  # calibrations/<name>/calibration.yaml
TRIES = "tries"  # calibrations/<name>/tries/<try>.yaml
KEYS = ("description", "run", "parameters", "targets", "survey", "watch", "passes", "method")
SURVEY_KEYS = ("project", "weights")
RUN_KEYS = ("flow", "through")
LINK_KEYS = ("target", "where", "direction", "damping")
DIRECTIONS = ("up", "down")  # of a link: up when a higher parameter raises the linked value
TARGET_KEYS = (
    "summary",
    "file",
    "counts",
    "by",
    "tolerance",
    "value",
    "source",
    "widen",
    "warn",
    "loss",
    "objective",
    "weight",
)
OF_FILE = ("tolerance", "value", "source", "widen", "warn")  # the ones that go with file: or a survey
LOSSES = ("squared", "absolute")
PASSES = 6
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
MARK = "# written by choicegraph calibrate"  # the first line of a scenario a calibration keeps its result in
RUN = "# run:"  # the line of it that names the run, which --accept checks
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
TRY = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")  # with no dot: the last one of work_modes.apart comes before it


@dataclass(frozen=True)
class Goal:
    """One entry of targets:. With `summary`, the summary is written here; with `file`, the target is the CSV beside
    calibration.yaml; with `surveyed`, it is worked out from the survey; else the name is a summary that has its target
    in models/summaries.yaml. With `counts`, it is traffic counts, the CSV of that name beside calibration.yaml."""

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
    widen: object = None  # as written, like tolerance
    warn: object = None
    surveyed: bool = False  # the target is worked out from the calibration's survey (core.calibration.survey_targets)
    counts: str | None = None  # the file of traffic counts
    by: tuple[str, ...] | None = None  # the columns of it that name a sum (None: each row alone)


@dataclass(frozen=True)
class Survey:
    """survey: of a calibration file: the survey project its targets with no file: are worked out from."""

    project: Path
    # table -> how many a row of it stands for: a column of it or an expression, or one number for them all
    weights: dict[str, str | float]


@dataclass(frozen=True)
class Link:
    """link: of a parameters: entry (Parameter.extra): the target rows its shifts follow under method: log_ratio, and
    the ones they move of a target counted from each rerun. A shift is linked to the rows of `target` that pass `where`
    and hold, in one of the target's group columns, the alternative of one of the shift's cells and, for an entry
    grouped by index or name, that key or name (parameters.Group.key)."""

    target: str
    where: tuple[tuple[str, tuple[str, ...]], ...] = ()  # column -> the values a row may have
    down: bool = False  # direction: down, a higher parameter lowers the linked value
    damping: float | None = None  # in place of the method's, for the shifts of this entry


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

    name: str  # of a try, the calibration's and its own: work_modes.apart
    file: Path  # calibration.yaml, which the target CSVs are beside
    description: str | None
    targets: tuple[Goal, ...]
    parameters: tuple[Parameter, ...]
    watch: tuple[str, ...] = ()
    passes: int = PASSES
    flow: str | None = None
    through: str | None = None  # run: {through: MODEL}: a pass stops after this step
    method: Method = Method()
    survey: Survey | None = None
    attempt: str | None = None  # the try of it that this is

    @property
    def home(self) -> str:
        """The folder of calibrations/ that it is in."""
        return self.name if self.attempt is None else self.name.removesuffix(f".{self.attempt}")

    @property
    def label(self) -> str:
        return _label(self.home, self.attempt)

    @property
    def models(self) -> list[str]:
        """The models whose coefficients file it has rows of, in the order written."""
        return list(dict.fromkeys(m for a in self.parameters for m in a.rows))


def names(chain: list[Layer]) -> list[str]:
    return sorted({p.parent.name for layer in chain for p in (layer.folder / FOLDER).glob(f"*/{FILE}")})


def _label(home: str, attempt: str | None) -> str:
    return f"{FOLDER}/{home}/" + (FILE if attempt is None else f"{TRIES}/{attempt}.yaml")


def tries(chain: list[Layer], name: str) -> list[str]:
    """The tries of a calibration: `apart` of work_modes.apart."""
    return sorted(_tries(chain, name))


def _tries(chain: list[Layer], name: str) -> dict[str, Path]:
    """The file of each try of a calibration. A name is looked up among the files that are there and makes no path of its own, as
    it can come from a chat or a browser: `..` finds nothing."""
    for layer in chain:
        if any(p.parent.name == name for p in (layer.folder / FOLDER).glob(f"*/{FILE}")):
            files = (layer.folder / FOLDER).glob(f"*/{TRIES}/*.yaml")
            return {p.stem: p for p in files if p.parents[1].name == name and TRY.fullmatch(p.stem)}
    return {}


def merged(whole: dict, differs: dict) -> dict:
    """The keys of a calibration with those of a try in place of its own: a target's key by key, any other whole."""
    out = {**whole, **differs}
    mine, theirs = differs.get("targets"), whole.get("targets")
    if isinstance(mine, dict):
        if not isinstance(theirs, dict):
            theirs = dict.fromkeys(_listed(theirs))
        targets = dict(theirs)
        for name, body in mine.items():
            had = targets.get(name)
            targets[name] = {**had, **body} if isinstance(had, dict) and isinstance(body, dict) else body
            if body is None and name in theirs:
                del targets[name]
            elif isinstance(targets[name], dict):
                targets[name] = {k: v for k, v in targets[name].items() if v is not None}
        out["targets"] = targets
    return {k: v for k, v in out.items() if v is not None}


def read(chain: list[Layer], name: str) -> Calibration:
    """The calibration called `name`, from the first project of the chain that has calibrations/<name>/calibration.yaml, or the
    try of one: work_modes.apart."""
    if not _NAME.fullmatch(name) or name.endswith((".yaml", ".yml", ".")):  # Windows takes `modes.` for modes
        raise SpecError(f"calibrate {name!r}: name a folder of {FOLDER}/ (letters, digits, '-', '_', '.')")
    rel = f"{FOLDER}/{name}/{FILE}"
    path = extends.find(chain, rel)
    home, _, attempt = name.rpartition(".")
    if path is None and home and (whole := extends.find(chain, f"{FOLDER}/{home}/{FILE}")) is not None:
        return _read_try(chain, home, whole, attempt)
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
    with at_file(path):
        return parse(read_yaml(path, kind="calibration"), name, path)


def _read_try(chain: list[Layer], home: str, whole: Path, attempt: str) -> Calibration:
    files = _tries(chain, home)
    path = files.get(attempt)
    if path is None:
        have = sorted(files)
        raise SpecError(
            f"calibrate {home}.{attempt}: {home} has no try {attempt!r}"
            + (f"; it has {', '.join(have)}" if have else f"; a try is a file {FOLDER}/{home}/{TRIES}/{attempt}.yaml")
        )
    with at_file(whole):
        raw = read_yaml(whole, kind="calibration")
    with at_file(path):
        return parse_try(raw, read_yaml(path), home, attempt, whole)


def parse_try(raw, differs, home: str, attempt: str, path: Path) -> Calibration:
    """A try, from what the calibration's file and its own hold. path: the calibration's file."""
    if not isinstance(raw, dict) or not isinstance(differs, dict) or not differs:
        raise SpecError(f"{_label(home, attempt)}: a try holds the keys of {FILE} that differ")
    description = {"description": None} if "description" not in differs else {}
    return parse(merged(raw, {**description, **differs}), f"{home}.{attempt}", path, attempt)


def parse(raw, name: str, path: Path, attempt: str | None = None) -> Calibration:
    where = _label(name if attempt is None else name.removesuffix(f".{attempt}"), attempt)
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: a calibration holds targets: and parameters: (and {', '.join(KEYS[:2] + KEYS[4:])})")
    for key in raw:
        if key not in KEYS:
            close = difflib.get_close_matches(str(key), KEYS, n=1)
            raise SpecError(
                f"{where}: {key}: no key {key!r}"
                + (f"; did you mean {close[0]!r}?" if close else f"; a calibration holds {', '.join(KEYS)}")
            )
    description = raw.get("description")
    if description is not None and not isinstance(description, str):
        raise SpecError(f"{where}: description: is text")
    flow, through = _run(raw.get("run"), f"{where}: run")
    survey = survey_of(raw.get("survey"), f"{where}: survey", path)
    targets = _targets(raw.get("targets"), where, survey is not None)
    if survey is not None and not any(g.surveyed for g in targets):
        raise SpecError(
            f"{where}: survey: is what a target with tolerance: and no file: is worked out from, and no target is so"
        )
    if not any(g.objective for g in targets):
        raise SpecError(
            f"{where}: needs targets:, the summaries to meet, such as work_modes: {{summary: {{from: tours, "
            f"share_of: tour_mode}}, file: work_modes.csv, tolerance: 0.01}}"
            + ("; every one it has says objective: false, so there is nothing to calibrate" if targets else "")
        )
    entries = tuple(
        replace(entry, extra={"link": _link(entry.extra.get("link"), f"{entry.where}: link")})
        for entry in parameters.parse(raw.get("parameters"), f"{where}: parameters", ("link",))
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
        name, path, description, tuple(targets), entries, tuple(watch), passes, flow, through, method, survey, attempt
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


def survey_of(raw, where: str, file: Path) -> Survey | None:
    """survey: FOLDER, or {project: FOLDER, weights: {table: column or number}}, the folder from the file's own."""
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = {"project": raw}
    if not isinstance(raw, dict) or not isinstance(raw.get("project"), str) or set(raw) - set(SURVEY_KEYS):
        raise SpecError(
            f"{where}: is the folder of the survey's project, from this file's folder, such as ../../../survey, or "
            f"{{project: ../../../survey, weights: {{tours: tour_weight}}}}"
        )
    weights = raw.get("weights") or {}
    if not isinstance(weights, dict) or not all(isinstance(t, str) for t in weights):
        raise SpecError(f"{where}: weights: maps a table to the column that holds its weights, or to one number")
    for table, weight in weights.items():
        text = isinstance(weight, str) and weight.strip()
        if not text and (isinstance(weight, bool) or not isinstance(weight, (int, float)) or not weight > 0):
            raise SpecError(
                f"{where}: weights: {table}: is a column of {table}, a path to one (person.weight) or a number above "
                f"0; got {weight!r}"
            )
    return Survey((file.parent / raw["project"]).resolve(), dict(weights))


def _targets(raw, where: str, survey: bool = False) -> list[Goal]:
    """targets: a mapping of each target's name to its settings, or a list of names of summaries.yaml. survey: the file
    names a survey, which a target with tolerance: and no file: is worked out from."""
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
        counts, by = counts_of(body, at)
        if summary is not None and (not isinstance(summary, dict) or not summary):
            raise SpecError(f"{at}: summary: is a summary as summaries.yaml writes one, such as {{from: tours, ...}}")
        if file is not None and (not isinstance(file, str) or not file.strip()):
            raise SpecError(f"{at}: file: is a CSV beside {FILE}, such as file: {name}.csv")
        surveyed = survey and counts is None and file is None and (summary is not None or "tolerance" in body)
        if summary is not None and file is None and not surveyed:
            raise SpecError(
                f"{at}: a summary written here needs file:, its target CSV beside {FILE}, or survey: at the top of the "
                f"file, the survey project to work it out from"
            )
        if (file is not None or counts is not None or surveyed) and "tolerance" not in body:
            raise SpecError(
                f"{at}: needs tolerance:, how far the model may be from the target: a number in the value's unit "
                f"(0.01 of a share is one percentage point) or a share of the target (5%)"
            )
        if file is None and counts is None and not surveyed and any(k in body for k in OF_FILE):
            given = next(k for k in OF_FILE if k in body)
            raise SpecError(
                f"{at}: {given}: goes with file:"
                + (", or with tolerance: for a target from the survey" if survey else "")
                + f". With no file:, the target is the one summaries.yaml gives {name}"
            )
        loss = body.get("loss", LOSSES[0])
        if loss not in LOSSES:
            raise SpecError(f"{at}: loss: is {' or '.join(LOSSES)}; got {loss!r}")
        objective = body.get("objective", True)
        if not isinstance(objective, bool):
            raise SpecError(f"{at}: objective: is true (calibrated) or false (only reported); got {objective!r}")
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
                body.get("widen"),
                body.get("warn"),
                surveyed,
                counts,
                by,
            )
        )
    return out


def counts_of(body: dict, at: str) -> tuple[str | None, tuple[str, ...] | None]:
    """counts: and by: of a target: the file of traffic counts, and the columns that its rows are added up by."""
    counts, by = body.get("counts"), body.get("by")
    if counts is None:
        if by is not None:
            raise SpecError(f"{at}: by: goes with counts:; the groups of a summary are in its own by: or within:")
        return None, None
    if not isinstance(counts, str) or not counts.strip():
        raise SpecError(f"{at}: counts: is a CSV of traffic counts beside {FILE}, such as counts: traffic.csv")
    other = next((k for k in ("summary", "file", "value", "warn") if body.get(k) is not None), None)
    if other:
        raise SpecError(f"{at}: {other}: does not go with counts:, whose file has both the places and their target")
    if by is not None and not all(isinstance(c, str) and c.strip() for c in _listed(by)):
        raise SpecError(f"{at}: by: lists columns of {counts}, such as by: [screenline, period]")
    return counts, None if by is None else tuple(dict.fromkeys(c.strip() for c in _listed(by)))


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
def link_of(shift: Group) -> Link | None:
    """link: of the entry of parameters: a shift comes from."""
    return None if shift.entry is None else shift.entry.extra.get("link")


def table(
    found: list[Group],
    files: Callable[[Cell], str],
    linked: dict[str, list[str]] | None = None,
    links: dict[str, str] | None = None,
) -> pl.DataFrame:
    """The parameter table (parameters.table), with the targets each shift is linked to. linked: shift -> the targets
    that answer it; links: shift -> the target rows its link: names, the ones method: log_ratio moves it by."""
    cells = parameters.table(found, files).rename({"group": "shift", "grouped": "group"})
    names = cells["shift"].to_list()
    return cells.with_columns(
        pl.Series("targets", [", ".join((linked or {}).get(name, [])) for name in names], pl.String),
        pl.Series("link", [(links or {}).get(name, "") for name in names], pl.String),
    )


def table_lines(
    found: list[Group], linked: dict[str, list[str]] | None = None, links: dict[str, str] | None = None
) -> list[str]:
    """The parameter table by shift, a line each, for the console (parameters.table_lines), with the targets that answer
    it and, with link:, the target rows it is linked to."""
    return [
        f"{line}; targets: {', '.join((linked or {}).get(shift.name, [])) or 'none'}"
        + (f"; link: {link}" if (link := (links or {}).get(shift.name)) else "")
        for shift, line in zip(found, parameters.table_lines(found))
    ]


# ---------------------------------------------------------------------------- the scenario that keeps the result
def scenario(root: Path, name: str) -> Held:
    """The scenario of a calibration's name, which keeps what it found."""
    taken = (
        f"{scenarios.FOLDER}/{name}.yaml is a scenario of the project; a calibration keeps its result as the "
        f"scenario of its own name, so give the calibration another name"
    )
    return Held(Path(root) / scenarios.FOLDER / f"{name}.yaml", MARK, taken)


def run_of(path: Path) -> str | None:
    """The run (its name under runs/) whose shifts a scenario of a calibration holds."""
    line = next((x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith(RUN)), None)
    return None if line is None else line[len(RUN) :].strip()


def write_scenario(root: Path, cal: Calibration, changed: dict[str, pl.DataFrame], note: str, run: str) -> Path | None:
    """The rows as the project's scenario of the calibration's name, replacing the one it wrote before. None, and no file,
    when no row changes. run: the run they are from."""
    head = [
        f"{MARK} {cal.name}{': ' + note if note else ''}",
        f"{RUN} {run}",
        f"# the rows {cal.label} moved; `choicegraph calibrate {cal.name} --accept` writes them",
        "# into the project's coefficients and takes this scenario away",
    ]
    description = f"calibration {cal.name}" + (f": {cal.description}" if cal.description else "")
    return scenario(root, cal.name).write(head, description, changed)
