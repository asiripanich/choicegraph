"""What an AI chat looks at, agrees on and writes before a calibration or an estimation runs, and its tries beside each other.

The steps are those of choicegraph.fitting: look at what was observed beside the model, agree on what may move and how far, try
it in several ways, compare. An AI chat is told of a survey in shares of a group, never a row of it: a group of fewer than FEW
people, a choice that fewer of them made, and the next smallest where the others would give it away, are left out, and the answer
says so and why. People are told apart only by the columns that the project offers, and by none that names one place or one thing.
Of a survey that the person shares (chat.shared_surveys), its shares are told of any group and MOST of its records to a question, of the
columns that the models read alone, never an id or a zone.

A set-up or a try that is written stands beside the project's own files. Nothing here makes a result the project's own.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl
import polars.selectors as selectors

from .. import fitting
from .._yaml import model_file
from ..core.calibration import survey_targets as surveys_of
from ..core.calibration.calibrate import counts
from ..core.estimation import estimation_file, overview, specifications
from ..core.fit_checks import before_fitting, compare_tries, survey_beside_model
from ..core.fit_checks.coefficient_meaning import MINUTES
from ..core.packages import step_dependencies
from ..core.settings import calibration
from ..core.status import outdated
from ..core.steps.steps import ModelStep
from ..core.tables import table_formulas as cexpr
from ..errors import ChoicegraphError, DataError, SpecError
from ..ui import estimation_setup
from ..ui.formula_names import skims_of
from ..ui.plain_names import plain_name
from . import note_figure
from .calibrate_and_estimate import _among, _many, apart
from .privacy_limits import PLACES
from .results import FEW
from .shared_surveys import MOST, WHERE, Shares, located, own_tables

if TYPE_CHECKING:
    from ..core.packages.declarations import Declarations
    from ..core.project import Project
    from ..ui.project_view import Workspace, _Loaded

COLUMNS = 12  # by which the model is furthest from the survey, that are told
GROUPS = 12  # of one column
LONG = 900  # characters of a formula
_OWN = re.compile(
    r"\b(od|do)\.\w+_([A-Z0-9]+)\b"
)  # od.WLK_LOC_WLK_IWAIT, which is od.WLK_EXP_WLK_IWAIT for another mode
WHY = (
    f"Not told: what fewer than {FEW} people of the survey did, as it could say what one of them did, and a few more where the "
    "rest would give it away. Tell the person so if they ask for it; the app and Python on their computer show all of it"
)
LOOK_UP = (
    "These are facts of this project alone. choicegraph does not say which values are usual elsewhere: look that up yourself before "
    "you suggest a range, a value or a term. Ask the person which region this is and which year, if they did not say. Search the web for models that agencies use in their work, best of this region and of this "
    "purpose, and for studies that pool many others. An example model that comes with software is no evidence. Compare minutes of riding, "
    "not coefficients, as the scale of utility differs between models, and say when you divided two published numbers yourself. Give each value with its link, place and year, and say when you "
    "found one source alone. If you can't search here, say so, say that what you remember is not checked, and ask the person for a "
    "source. Put no name and no number of this project into a search"
)
SHARED = (
    f"{{why}} So its shares are told of any group, however small; the model's side of a row still keeps to {FEW} or more of the "
    "saved run. Never put a number of a small group into a web search"
)
NOT_SHARED = (
    "the records of the survey {name} are not shared with this chat, which has its shares and averages alone. Tell the person. "
    "They can share them by writing ai_chat: {{share_surveys: [{name}]}} in project.yaml; the survey's agreement may forbid it, and it "
    "is theirs to decide: never write it for them unasked"
)
OF_THE_RUN = "The model's shares are of the people of the run. The result of an estimation has them for the people of the survey, so the two differ"
NEXT = (
    "Nothing ran, and nothing of the project changed. Talk it over with the person before the next step: what would they like "
    "to look at or to change?"
)


@dataclass(frozen=True)
class Target:
    """A share to aim at, as the chat gives it."""

    name: str
    table: str
    share_of: str
    tolerance: float
    where: str = ""
    within: Sequence[str] = ()
    shares: Mapping[str, float] = field(default_factory=dict)
    source: str = ""


@dataclass(frozen=True)
class Movable:
    """Coefficients that move together, and how far."""

    model: str
    rows: Sequence[str]
    group: str = "one"
    move: tuple[float, float] | None = None
    name: str = ""

    def entry(self) -> dict[str, Any]:
        out: dict[str, Any] = {"rows": {self.model: list(self.rows)}, "group": self.group or "one"}
        if self.move is not None:
            out["move"] = [float(x) for x in self.move]
        return {**out, "name": self.name} if self.name else out


class Explore:
    """The steps before a calibration or an estimation, for the chat of one project."""

    def __init__(self, workspace: Workspace, shares: Shares | None = None) -> None:
        self.workspace = workspace
        self.shares = shares or Shares(Path(workspace.root))

    # ---------------------------------------------------------------- look
    def surveys(self) -> list[dict]:
        return estimation_setup.surveys(self.workspace, self.workspace._loaded())

    def survey_of(self, name: str) -> Path:
        """The folder of a survey, by the name that about_project tells."""
        have = self.surveys()
        if not have:
            raise SpecError(
                "no survey is set up for this project: it is a project folder of its own beside this one, which holds what people "
                "were observed to do. The person makes one as https://cg.amarin.dev/dev/estimation.html says"
            )
        its = [s for s in have if s["name"] == name] if name else have
        if len(its) != 1:
            raise SpecError(
                f"{'no survey ' + repr(name) if name else 'name the survey'}: {', '.join(s['name'] for s in have)}"
            )
        return (Path(self.workspace.root) / its[0]["path"]).resolve()

    def look(
        self, model: str, by: str = "", survey: str = "", where: str = "", observed: str = "", run: str = ""
    ) -> tuple[str, dict | None]:
        """The choice of a model in the survey beside the saved run: by which columns they are furthest apart, or by one column; and
        a chart of it, None where there is no run or nothing to show."""
        folder = self.survey_of(survey)
        shared = self.shares.why(folder)
        project = self.workspace._loaded().project()
        package, step = project._step(model)
        observed = observed or self._observed(folder, step.label)
        listed = estimation_file._listed(
            project, estimation_file.Wanted(model, observed or None), package.name, step.label
        )
        weights = self._weights(folder)
        of, alone = fitting.what_it_chooses(listed, calibration.Survey(folder, weights), "the chat", where or None)
        _no_single(project.declarations, where, "" if of.choice in _zones(project.declarations) else observed)
        with _told(), survey_beside_model.looking(self.workspace._loaded().decl, of, run or None, alone) as at:
            offered = at.offered()
            if by and by not in offered:
                raise SpecError(
                    f"{by} is no column to tell people apart by: {', '.join(offered)}. A column that names one place, one person or "
                    "another single thing is never one: say so, and why, if the person asked for it"
                )
            head = f"What people chose in the survey {folder.name}" + (f", where {where}" if where else "")
            beside = (
                f", beside the run {at.run}"
                if at.run
                else ". There is no saved run to set beside it: run_scenario makes one"
            )
            whole = at.at(None)
            out = [f"{head}: {at.chosen}{beside}.", *_old(outdated(self.workspace.root, at.run))]
            out += _shares(whole, bool(shared))
            if by:
                out += ["", f"By {by}", *_shares(at.at(by), bool(shared))]
            elif at.run is not None:
                out += ["", *_misses(at.misses(lambda one: _nameable(one, bool(shared))))]
            else:
                out += ["", f"Columns that they can be told apart by: {', '.join(offered)}"]
            if at.run is not None:
                out += ["", OF_THE_RUN]
            rows = at.at(by) if by else whole
            named = [_nameable(its, bool(shared)) for its in (rows, whole)]
            chart = note_figure.beside(
                named[0],
                f"{plain_name(step.label)}: the model beside the survey",
                everyone=named[1] if by else None,
                left=any(told.height < _of_run(its).height for told, its in zip(named, (rows, whole), strict=True)),
            )
        return "\n".join([*out, "", SHARED.format(why=shared) if shared else WHY, NEXT]), chart

    def _observed(self, survey: Path, model: str) -> str:
        """The column of the survey that holds the choice, as an estimation of the project says it; "" where none does."""
        chain = self.workspace._loaded().decl.chain
        for name in estimation_file.names(chain):
            with _passed_over():
                its = estimation_file.read(chain, name)
                if its.survey.resolve() == survey.resolve():
                    found = [w.observed for w in its.models if w.model.rpartition(".")[2] == model and w.observed]
                    if found:
                        return found[0]
        return ""

    # ---------------------------------------------------------------- records
    def records(
        self, table: str, columns: Sequence[str] = (), where: str = "", survey: str = ""
    ) -> tuple[str, int, str]:
        """At most MOST records of a survey that the person shares: what to say, how many records it holds, and the
        survey's name."""
        folder = self.survey_of(survey)
        why = self.shares.why(folder)
        if not why:
            raise SpecError(NOT_SHARED.format(name=folder.name))
        loaded = self.workspace._loaded()
        read = _read_by_models(loaded, folder)
        with _told():
            own = own_tables(folder, Path(self.workspace.root))
            if table not in own:
                raise SpecError(
                    f"the survey {folder.name} has no table {table!r} of what was observed: {', '.join(own)}"
                )
            asked = calibration.Survey(folder, {})
            with surveys_of.opened(loaded.decl, [], asked, Path(), "records", "records") as (its, _):
                decl = its.declarations
                places = _singles(decl) | located(decl)
                allowed = lambda path: _recordable(decl, read, places, table, path)
                columns_of, links = _own_columns(decl, table)
                every = [c for c in columns_of if allowed(c)]
                of_links = f"those of a linked row, as {links[0]}.column, by {', '.join(links)}" if links else ""
                wanted = list(dict.fromkeys(columns)) or every
                _no_single(decl, where)
                tree = cexpr.parse(where) if where else None
                used = set() if tree is None else _columns_of(tree) - set(decl.constants or ())
                if odd := sorted(c for c in {*wanted, *used} if not allowed(c)):
                    raise SpecError(
                        f"{', '.join(odd)}: not sent. Records have no id and no zone, and only columns that a model reads: "
                        f"{', '.join(every)}" + (f"; and {of_links}" if links else "")
                    )
                if not wanted:
                    raise SpecError(f"name columns of {table} to send: {of_links or 'no model reads one'}")
                df = its._following(table, {*wanted, *used})
                if tree is not None:
                    skims = its.world.current_skims()
                    df = df.filter(cexpr.condition(tree, skims, df.schema, decl.constants))
                total = df.height
                if not total:
                    return f"No record of the table {table} in the survey {folder.name} is such.", 0, folder.name
                picked = df.select(wanted).with_columns(selectors.float().round(3))
                if total > MOST:
                    picked = picked.sample(MOST, seed=0)
        head = f"{picked.height} of {total:,} records of the table {table} in the survey {folder.name}"
        head += f", where {where}" if where else ""
        head += ", picked at random" if total > picked.height else ""
        more = [c for c in every if c not in wanted]
        text = [
            head,
            picked.write_csv().rstrip(),
            "",
            "Each row is one that was asked, not weighted. Ids, zones and the columns that no model reads are not sent."
            + (f" Other columns that can be asked for: {', '.join(more)}." if more else "")
            + (f" Also {of_links}." if links else ""),
            f"{why} These {picked.height} records are now with the company behind your AI assistant: tell the person how many "
            "you were sent. Never put a record, or a number of one, into a web search.",
        ]
        return "\n".join(text), picked.height, folder.name

    def _weights(self, folder: Path) -> dict[str, str | float]:
        """How many people a row of the survey stands for, as the project's calibrations and estimations of that survey have it."""
        chain, out = self.workspace._loaded().decl.chain, dict[str, str | float]()
        for name in calibration.names(chain):
            with _passed_over():
                its = calibration.read(chain, name).survey
                out |= its.weights if its is not None and its.project.resolve() == folder else {}
        project = self.workspace._loaded().project()
        for name in estimation_file.names(chain):
            with _passed_over():
                est = estimation_file.read(chain, name)
                for w in est.models if est.survey.resolve() == folder else ():
                    if w.weight:
                        package, step = project._step(w.model)
                        out.setdefault(estimation_file._listed(project, w, package.name, step.label).choosers, w.weight)
        return out

    # ---------------------------------------------------------------- agree
    def changes(self, model: str = "", name: str = "", attempt: str = "") -> str:
        """What may move: of a model, every coefficient with its kind; of a calibration, each shift with its range, and the targets."""
        out = []
        if name:
            its = self._calibration(name)
            with _told():
                moves, aims = its.moves(attempt or None), self._aims(its, attempt)
            out += [f"What may move in the calibration {name}{f', try {attempt}' if attempt else ''}", *_moves(moves)]
            out += ["", *aims]
        else:
            if not model:
                raise SpecError("name a model or a calibration: about_project lists both")
            project = self.workspace._loaded().project()
            has = before_fitting.coefficients(project, [model])
            out += [f"The coefficients of {model}", *_coefficients(has)]
            out += _inside(project, model, has) + _readable(project, model, skims_of(self.workspace._loaded())[0])
        return "\n".join([*out, "", LOOK_UP, NEXT])

    # ---------------------------------------------------------------- try
    def write_calibration(
        self,
        name: str,
        attempt: str = "",
        description: str = "",
        survey: str = "",
        targets: Sequence[Target] = (),
        leave_out: Sequence[str] = (),
        parameters: Sequence[Movable] = (),
    ) -> str:
        """A new calibration, or a try of one that is there."""
        declarations = self.workspace._loaded().declarations
        setup: dict[str, Any] = {"description": description} if description else {}
        for t in targets:
            _no_single(declarations, t.where, t.share_of, *t.within)
        if targets or leave_out:
            setup["targets"] = {t.name: _target(t) for t in targets} | dict.fromkeys(leave_out)
        if parameters:
            setup["parameters"] = [p.entry() for p in parameters]
        if survey or (not attempt and any(not t.shares for t in targets)):
            folder = self.survey_of(survey)
            weights = self._weights(folder)
            setup["survey"] = {"project": folder, "weights": weights} if weights else folder
        with _told():
            if attempt:
                its = self._calibration(name)
                its.write(attempt, **setup)
            else:
                its = fitting.Calibration(self.workspace.root, name, **setup)
            moves, aims = its.moves(attempt or None), self._aims(its, attempt)
        wrote = f"Wrote the try {attempt} of the calibration {name}" if attempt else f"Wrote the calibration {name}"
        shared = self._shared_of(name)
        return "\n".join(
            [f"{wrote}. It may move", *_moves(moves), "", *aims, "", SHARED.format(why=shared) if shared else WHY, NEXT]
        )

    def write_estimation(
        self,
        name: str,
        specification: str = "",
        description: str = "",
        survey: str = "",
        models: Sequence[str] = (),
        observed: Mapping[str, str] = {},
        fitted: Sequence[Movable] = (),
        like: str = "",
        add: Sequence[str] = (),
        drop: Sequence[str] = (),
        attributes: Mapping[str, str] = {},
        nests: Mapping[str, Any] | None = None,
        start: Mapping[str, float] = {},
    ) -> str:
        """A new estimation, or a specification of one that is there."""
        parameters = [{k: v for k, v in p.entry().items() if k != "move"} for p in fitted] or None
        _no_single(self.workspace._loaded().declarations, *observed.values())
        with _told():
            if specification:
                its = self._estimation(name)
                its.write(
                    specification,
                    like=like or None,
                    add=add,
                    drop=drop,
                    attributes=attributes,
                    nests=nests,
                    start=start,
                    parameters=parameters,
                    description=description,
                )
            else:
                if add or drop or attributes or nests is not None or start or like:
                    raise SpecError(
                        "terms and nests are of a specification: write the estimation first, then a specification of it"
                    )
                setup: dict[str, Any] = {"description": description} if description else {}
                setup |= {"survey": self.survey_of(survey), "parameters": parameters}
                setup["models"] = {m: {"observed": observed[m]} if m in observed else None for m in models}
                its = fitting.Estimation(self.workspace.root, name, **{k: v for k, v in setup.items() if v is not None})
            table = its.fitted(specification or None)
        wrote = (
            f"Wrote the specification {specification} of {name}" if specification else f"Wrote the estimation {name}"
        )
        rows = [
            f"- {r['coefficient']}" + (f" ({r['values']} numbers)" if r["values"] > 1 else "")
            for r in table.iter_rows(named=True)
        ]
        return "\n".join([f"{wrote}. It would fit {len(rows)} coefficients", *_few(rows, 40), "", NEXT])

    def _aims(self, its: fitting.Calibration, attempt: str) -> list[str]:
        """The targets beside the base run, without the rows of a handful and those of places."""
        plan = its._plan(its._full(attempt or None))
        aims = before_fitting.targets(*plan)
        before = outdated(its.root, survey_beside_model.BASE) if aims["model"].count() else None
        about = [counts(m) for m in [*plan[1].matched, *plan[1].reported]]
        told, left = _safe_targets(
            aims, about, self._singles(), "target", pl.col("people") * pl.col("aim"), bool(self._shared_of(its.name))
        )
        shares = {a["name"] for a in about if a["value"] == "share"}
        return [*_old(before), *_aims(aims.filter("objective"), told.filter("objective"), left, shares)]

    def _singles(self) -> set[str]:
        return _singles(self.workspace._loaded().declarations)

    def _shared_of(self, name: str) -> str:
        """Why the survey of a calibration is shared; "" where it is not, or where it has none."""
        with _passed_over():
            its = calibration.read(self.workspace._loaded().decl.chain, name).survey
            return "" if its is None else self.shares.why(its.project.resolve())
        return ""

    # ---------------------------------------------------------------- compare
    def compare(self, name: str, first: str = "", second: str = "") -> str:
        """The tries of a calibration, or the specifications of an estimation, beside each other; two of them in full."""
        chain = self.workspace._loaded().decl.chain
        ours, fits = name in calibration.names(chain), name in estimation_file.names(chain)
        if ours and not (fits and {first, second} & set(self._estimation(name).specifications)):
            return self._tries(name, first, second)
        if fits:
            return self._specifications(name, first, second)
        have = [*calibration.names(chain), *estimation_file.names(chain)]
        raise SpecError(f"no calibration and no estimation {name!r}: {', '.join(have) or 'the project has none'}")

    def _tries(self, name: str, first: str, second: str) -> str:
        listed = compare_tries.listing(self.workspace.root, name)
        out = [f"The calibration {name} and its tries"]
        for x in listed:
            r = x.row()
            if r["rows"] is None:
                out.append(f"- {x.called}: {'its file has a mistake' if x.error else x.state}")
                continue
            more = [
                f"{r['met']} of {r['rows']} target rows met with {r['shifts']} shifts",
                f"{r['met_in_the_run']} in the run that was saved",
                f"the furthest is {r['furthest']:.1f} times its tolerance away",
                f"{r['at_limit']} at the limit of its range" if r["at_limit"] else "",
                f"{r['barely_held']} that the targets say little of" if r["barely_held"] else "",
                _many(r["warnings"], "warning", "warnings") if r["warnings"] else "",
                "" if x.state == compare_tries.DONE else x.state,
            ]
            out.append(f"- {x.called}: {', '.join(m for m in more if m)}")
        if first or second:
            a, b = (compare_tries.of(listed, n or compare_tries.ITSELF) for n in (first, second))
            both, hidden = _apart(a, b, self._singles(), bool(self._shared_of(name)))
            out += [
                "",
                f"Where {a.called} and {b.called} differ most: how many times its tolerance each is from the target",
            ]
            for r in both.head(15).iter_rows(named=True):
                far = " and ".join(
                    "not aimed at" if r[k] is None else f"{r[k]:.1f}" for k in ("first_off", "second_off")
                )
                out.append(f"- {r['summary']}, {r['row']}: {far}")
            out += [f"- left out, as fewer than {FEW} people are behind them: {hidden} rows"] if hidden else []
        out += [
            "",
            "More shifts meet more targets, also when they only follow chance: fewer with nearly as much met are the better model.",
        ]
        return "\n".join(out)

    def _specifications(self, name: str, first: str, second: str) -> str:
        its = self._estimation(name)
        with _told():
            listed = overview.listing(self.workspace.root, name)
            pair = its.compare(first or None, second or None) if first or second else None
            numbers = (
                overview.numbers(*(overview.of(listed, n or specifications.PROJECT) for n in (first, second)))
                if first or second
                else None
            )
        table = its.compare()
        out = [
            f"The specifications of {name}. A log-likelihood nearer 0 and a lower BIC, which counts the coefficients against the fit, are "
            "better"
        ]
        for r in table.iter_rows(named=True):
            called = r["specification"]
            called += " (the project's own model, its coefficients fitted)" if called == specifications.PROJECT else ""
            if r["log_likelihood"] is None:
                out.append(f"- {called}: {r['state'] if r['state'] != 'none' else 'not fitted yet'}")
                continue
            more = [
                f"{r['fitted']} fitted",
                f"log-likelihood {r['log_likelihood']:,.1f}, from {r['before']:,.1f} with the values that it started from",
            ]
            more += [f"BIC {r['bic']:,.1f}"] if r["bic"] is not None else []
            more += [_many(r["warnings"], "warning", "warnings")] if r["warnings"] else []
            more += [] if r["same_choices"] else ["fitted to other choices, so not to be compared"]
            more += ["changed since it was fitted"] if r["state"] == "changed" else []
            out.append(f"- {called}: {', '.join(more)}")
        if pair is not None and numbers is not None:
            out += ["", *(f"- {said}" for said in pair["says"])]
            a, b = first or specifications.PROJECT, second or specifications.PROJECT
            out += [f"The coefficients in {a} and in {b}"]
            number = lambda x: "none" if x is None else f"{x:.4g}"
            out += _few(
                [
                    f"- {r['coefficient']}: {number(r['first_value'])} and {number(r['second_value'])}"
                    for r in numbers.iter_rows(named=True)
                    if r["first_value"] != r["second_value"]
                ],
                40,
            )
        out += [
            "",
            "One that was tried stays until the person deletes its folder: no tool here does. To run the model with one, the person presses "
            "Try it in a run beside it in the app (open_app at set_up_estimation, part specifications; point_at), or types "
            f"`choicegraph estimate {name} --specification NAME --keep-as SCENARIO`, and run_scenario runs that scenario.",
        ]
        return "\n".join(out)

    # ---------------------------------------------------------------- what is there
    def _calibration(self, name: str) -> fitting.Calibration:
        have = calibration.names(self.workspace._loaded().decl.chain)
        if name not in have:
            raise SpecError(f"no calibration {name!r}: {_among(have)}")
        return fitting.Calibration(self.workspace.root, name)

    def _estimation(self, name: str) -> fitting.Estimation:
        have = estimation_file.names(self.workspace._loaded().decl.chain)
        if name not in have:
            raise SpecError(f"no estimation {name!r}: {_among(have)}")
        return fitting.Estimation(self.workspace.root, name)


# ---------------------------------------------------------------------- what is not told
@contextmanager
def _told() -> Iterator[None]:
    """A mistake in what was asked for is told, so that the chat can mend it. What the tables of a survey or a run say is not."""
    try:
        yield
    except (DataError, pl.exceptions.PolarsError, OSError):
        raise SpecError(
            "the tables of the survey or of the run do not read so. The reason is not sent here, as it can quote what a person "
            "said. Tell the person that, and that `choicegraph calibrate NAME --look` or `choicegraph estimate NAME --look` in the "
            "project's folder says it"
        ) from None


@contextmanager
def _passed_over() -> Iterator[None]:
    """A file with a mistake is passed over here: about_project says that it has one."""
    try:
        yield
    except (ChoicegraphError, OSError):
        return


def _zones(decl: Declarations) -> set[str]:
    """The columns that hold a zone: links to the zones, whatever they are called."""
    return {
        link.name
        for table in decl.entities
        for link in decl.one_links(table)
        if link.target == survey_beside_model.ZONES
    }


def _singles(decl: Declarations) -> set[str]:
    """The columns that name one household, one person, one place or another single thing."""
    links = {link.name for table in decl.entities for link in decl.one_links(table)}
    return links | {name for e in decl.entities.values() for name in (e.name, e.key, e.alias or e.key)}


def _single(column: str, singles: set[str]) -> bool:
    return bool(survey_beside_model.PLACE.search(column)) or column.rpartition(".")[2] in singles


def _no_single(decl: Declarations, *formulas: str) -> None:
    """Refuse formulas that pick one place, one person or another single thing."""
    singles = _singles(decl)
    for text in filter(None, formulas):
        tree = cexpr.parse(text)
        quoted = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        odd = sorted(c for c in cexpr.names(tree) | cexpr.paths(tree) if c not in quoted and _single(c, singles))
        if odd:
            raise SpecError(
                f"{', '.join(odd)} names one place, one person or another single thing, which the chat is never told of: say so, and "
                "why, if the person asked for it"
            )


def _safe(table: pl.DataFrame, group: str, choice: str, chose: str, shared: bool = False) -> tuple[pl.DataFrame, int]:
    """The rows that can be told, and how many are left out: those of a handful, and the smallest others of their group and of their
    choice, as either one's total would say what is left. chose: the people behind a row; empty, it counts as none. shared: the
    person shares the survey, so its rows are all told."""
    if shared:
        return table, 0
    out = apart(table[group].to_list(), table[choice].to_list(), table[chose].fill_null(0).to_list())
    return table.filter(pl.Series([k not in out for k in range(table.height)], dtype=pl.Boolean)), len(out)


def _of_run(look: survey_beside_model.Look) -> pl.DataFrame:
    """The table of a look without the model's shares that tell of a handful of the saved run, or would give one away."""
    table = look.table
    if look.run is None:
        return table
    people = [n or FEW for n in look.behind]  # nobody is no handful
    out = apart(table["group"].to_list(), table["choice"].to_list(), people)
    keep = pl.Series([k not in out for k in range(table.height)], dtype=pl.Boolean)
    blank = [pl.when(pl.lit(keep)).then(pl.col(c)).alias(c) for c in ("model", "gap", "clear", "noise")]
    return table.with_columns(blank)


def _nameable(look: survey_beside_model.Look, shared: bool = False) -> pl.DataFrame:
    """The rows that a gap between the survey and the model can be told from."""
    told, _ = _safe(_of_run(look), "group", "choice", "chose", shared)
    return told.filter(pl.col("model").is_not_null())


def _safe_targets(
    rows: pl.DataFrame, about: Sequence[Mapping], singles: set[str], name: str, sample: pl.Expr, shared: bool = False
) -> tuple[pl.DataFrame, int]:
    """The rows of targets that can be told, and how many are left out. about: what each target counts (calibrate.counts), its
    rows in the order of these. sample: the people behind a row of shares."""
    parts, left = [], 0
    rows = rows.with_columns(sample.cast(pl.Float64).alias("__n"))
    for target in about:
        its = rows.filter(pl.col(name) == target["name"])
        if not its.height:
            continue
        if any(_single(str(c), singles) for c in target["by"]):
            left += its.height
            continue
        if shared:
            parts.append(its.drop("__n"))
        elif target["value"] == "share" and len(target["keys"]) == its.height:
            its = its.with_columns(
                pl.Series("__group", [json.dumps(k[:-1]) for k in target["keys"]]),
                pl.Series("__choice", [json.dumps(k[-1:]) for k in target["keys"]]),
            )
            had = its.filter(pl.col("__n").is_null())  # shares of a source that says no count of people
            told, n = _safe(its.filter(pl.col("__n").is_not_null()), "__group", "__choice", "__n")
            parts.append(pl.concat([told, had]).drop("__n", "__group", "__choice"))
            left += n
        else:  # a count or a mean, which the calibration's own answer tells by the same rule
            few = pl.col("__n").fill_null(FEW) < FEW
            parts.append(its.filter(~few).drop("__n"))
            left += its.filter(few).height
    return (pl.concat(parts) if parts else rows.drop("__n").clear()), left


def _apart(
    first: compare_tries.Listed, second: compare_tries.Listed, singles: set[str], shared: bool = False
) -> tuple[pl.DataFrame, int]:
    """compare_tries.beside, without the rows that few people are behind."""
    both = compare_tries.beside(first, second)
    for x in (first, second):
        assert x.targets is not None and x.about is not None
        rows = x.targets.with_columns(pl.col("count").cast(pl.Float64, strict=False).alias("people"))
        about = _objective(x.about["targets"], rows)
        told, _ = _safe_targets(rows, about, singles, "summary", pl.col("people"), shared)
        gone = rows.join(told, on=["summary", "row"], how="anti")
        both = both.join(gone, on=["summary", "row"], how="anti", maintain_order="left")
    whole = compare_tries.beside(first, second).height
    return both, whole - both.height


def _objective(about: Sequence[Mapping], rows: pl.DataFrame) -> list[Mapping]:
    return [a for a in about if a["name"] in set(rows["summary"])]


# ---------------------------------------------------------------------- records
def _read_by_models(loaded: _Loaded, survey: Path) -> set[tuple[str, str]]:
    """The columns, by table, that the steps of a run read or choose, and those in which an estimation says that the survey
    has a choice under another name."""
    named = {pair for step in loaded.graph.touched if step.in_plan for pair in step.reads | step.writes}
    chain = loaded.decl.chain
    for name in estimation_file.names(chain):
        with _passed_over():
            its = estimation_file.read(chain, name)
            for wanted in its.models if its.survey.resolve() == survey else ():
                table, _, column = (wanted.observed or "").rpartition(".")
                if table:
                    _, step = loaded.project()._step(wanted.model)
                    chosen = model_file(Path(step.target))[1].get("alternatives_from")
                    named |= (
                        set() if chosen == survey_beside_model.ZONES else {(table, column)}
                    )  # what it chose is a zone
    return step_dependencies.stored(loaded.declarations, named)


def _columns_of(tree: ast.AST) -> set[str]:
    """The columns that a formula reads, not the words that it quotes."""
    quoted = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    return {c for c in cexpr.names(tree) | cexpr.paths(tree) if c not in quoted}


def _own_columns(decl: Declarations, table: str) -> tuple[list[str], list[str]]:
    """The columns of a table, and the links by which columns of another row can be asked for: household.hhsize."""
    entity = decl.entities[table]
    links = decl.one_links(table)
    own = [c for c in [*entity.attrs, *entity.derived] if c not in {link.name for link in links}]
    return own, [
        link.name for link in links if link.target in decl.entities and link.target != survey_beside_model.ZONES
    ]


def _recordable(decl: Declarations, read: set[tuple[str, str]], places: set[str], table: str, path: str) -> bool:
    """Whether a column may stand in a record: a model reads it, and it is no id, no zone and nothing of a zone."""
    *hops, column = path.split(".")
    for hop in hops:
        link = decl.link(table, hop)
        if link is None or link.many or link.target not in decl.entities or link.target == survey_beside_model.ZONES:
            return False
        table = link.target
    if (table, column) not in read or column in places or PLACES.search(column) or WHERE.search(column):
        return False
    return not any(t == survey_beside_model.ZONES for t, _ in step_dependencies.stored(decl, {(table, column)}))


# ---------------------------------------------------------------------- lines
def _old(said: str | None) -> list[str]:
    """That a saved run is from before the project changed."""
    return [f"Tell the person first: {said} (run_scenario without a scenario)."] if said else []


def _few(lines: list[str], most: int) -> list[str]:
    return lines if len(lines) <= most else [*lines[:most], f"- and {len(lines) - most} more"]


def _percent(x: float | None) -> str:
    return "nothing" if x is None else f"{100 * x:.1f}%"


def _shares(look: survey_beside_model.Look, shared: bool = False) -> list[str]:
    """Each group on a line: what it chose, in the survey and in the run. A gap that is more than chance is marked."""
    told, left = _safe(_of_run(look), "group", "choice", "chose", shared)
    hidden = _safe(look.table, "group", "choice", "chose", shared)[0]["model"].count() - told["model"].count()
    out = []
    for (group,), part in told.group_by(["group"], maintain_order=True):
        said = []
        for r in part.iter_rows(named=True):
            clear = " (more than chance)" if r["clear"] else ""
            said.append(
                f"{r['choice']} {_percent(r['observed'])}"
                + ("" if r["model"] is None else f", model {_percent(r['model'])}{clear}")
            )
        out.append(f"- {group}, {part['people'][0]:,} in the survey: {'; '.join(said)}")
    more = [f"- left out: {left} shares"] if left else []
    if hidden:
        more.append(
            f"- the model's share is not shown for {hidden}, as fewer than {FEW} of the saved run are behind each, or the others would give it away"
        )
    return [*_few(out, GROUPS), *more]


def _misses(table: pl.DataFrame) -> list[str]:
    """By which columns the model is furthest from the survey."""
    out = [
        "By which columns the model is furthest from the survey, in percentage points beyond chance, and the clearest gap of each"
    ]
    for r in table.head(COLUMNS).iter_rows(named=True):
        out.append(
            f"- {r['by']}: {100 * r['misfit']:.1f}. {r['group']}, {r['choice']}: {_percent(r['observed'])} in the survey, "
            f"{_percent(r['model'])} in the run"
        )
    rest = table["by"].to_list()[COLUMNS:]
    return [*out, *([f"- less far by {', '.join(rest)}"] if rest else [])]


def _moves(table: pl.DataFrame) -> list[str]:
    out = []
    for r in table.iter_rows(named=True):
        now = f"{r['lowest']:.3g}" if r["lowest"] == r["highest"] else f"{r['lowest']:.3g} to {r['highest']:.3g}"
        worth = "" if r["minutes"] is None else f", worth up to {r['minutes']:,.0f} minutes of travel"
        many = f" ({r['values']} numbers)" if r["values"] > 1 else ""
        out.append(f"- {r['shift']}{many}, a {r['kind']}, now {now}: may go {r['down']:+.3g} to {r['up']:+.3g}{worth}")
    return _few(out, 40)


def _coefficients(table: pl.DataFrame) -> list[str]:
    out = []
    for r in table.iter_rows(named=True):
        now = (
            f"{r['lowest']:.3g}"
            if r["lowest"] == r["highest"]
            else f"{r['values']} numbers, {r['lowest']:.3g} to {r['highest']:.3g}"
        )
        low, high = r["minutes_lowest"], r["minutes_highest"]
        worth = (
            "" if low is None else f"; in minutes of riding {low:,.3g}" + ("" if low == high else f" to {high:,.3g}")
        )
        out.append(
            f"- {r['coefficient']}, a {r['kind']}: {now}{worth}" + (f". Times {r['of'][:120]}" if r["of"] else "")
        )
    return _few(out, 60)


def _inside(project: Project, model: str, coefficients: pl.DataFrame) -> list[str]:
    """What stands in the data that a time or a cost is multiplied by, as the spec writes it: minutes of walking can have their weight
    in there, and no coefficient of their own."""
    attributes = _spec(project, model).attributes or {}
    of = coefficients.filter(pl.col("kind").is_in([*MINUTES, "transfer", "cost"]))["of"].to_list()
    named = _names(of, attributes)
    out = []
    for name in named:  # which grows by those that the formulas read: a weight can have a name of its own
        alike: dict[str, list[str]] = {}
        for alternative, text in attributes[name].items():
            alike.setdefault(_OWN.sub(r"\1.*_\2", text), []).append(alternative)
        named += [n for n in _names(alike, attributes) if n not in named]
        for text, alternatives in alike.items():
            whose = "" if len(alike) == 1 else f" of {', '.join(alternatives)}"
            out.append(f"- {name}{whose} = {text[:LONG]}{' ...' if len(text) > LONG else ''}")
    head = "What these times and costs are made of, with the weights in them (od.*_TIME: that skim of the alternative itself)"
    return ["", head, *_few(out, 40)] if out else []


def _names(formulas: Iterable[str], known: Mapping[str, Any]) -> list[str]:
    return [n for n in dict.fromkeys(re.findall(r"(?<![\w.])[A-Za-z_]\w*", " ".join(formulas))) if n in known]


def _spec(project: Project, model: str) -> Any:
    _, step = project._step(model)
    assert isinstance(step, ModelStep)  # the steps that _step looks among
    return project._compiled(step)[0]


def _readable(project: Project, model: str, skims: list[str]) -> list[str]:
    """What a new term of a model can read."""
    spec = _spec(project, model)
    names = [n for n in getattr(spec, "attributes", None) or () if not n.startswith("_")]
    table = project.declarations.entities.get(str(getattr(spec, "choosers", "")))
    columns = (
        [f"chooser.{c}" for c in [*table.attrs, *table.derived] if not survey_beside_model.PLACE.search(c)]
        if table
        else []
    )
    named = [n for n in skims if survey_beside_model.is_distance(n)] + [
        n for n in skims if not survey_beside_model.is_distance(n)
    ]
    way = (
        f", or the way to the alternative, as od.{named[0]} < 1 with the skims {', '.join(named[:30])}" if named else ""
    )
    return [
        "",
        f"What a new term can read: {', '.join(names) or 'no attribute yet'}",
        f"And what a new attribute of the specification can: {', '.join(columns[:60]) or 'columns of chooser'}{way}",
    ]


def _aims(aims: pl.DataFrame, told: pl.DataFrame, left: int, shares: set[str]) -> list[str]:
    """The target rows that can be told, the one that is furthest away first."""
    met = aims.filter(pl.col("off") <= 1).height
    said = f", {met} of them met by the saved run as it is" if aims["model"].count() else ". There is no saved run yet"
    out = []
    for r in told.sort("off", descending=True, nulls_last=True).iter_rows(named=True):
        n = _percent if r["target"] in shares else lambda x: f"{x:,.4g}"
        beside = "" if r["model"] is None else f"; the run has {n(r['model'])}, {r['off']:.1f} tolerances away"
        out.append(f"- {r['target']}, {r['row']}: {n(r['aim'])}, give or take {n(r['tolerance'])}{beside}")
    gone = [f"- left out: {left} rows, of few people or of places"] if left else []
    return [f"Targets: {aims.height} rows{said}", *_few(out, 30), *gone]


def _target(t: Target) -> dict[str, Any]:
    summary: dict[str, Any] = {"from": t.table, "share_of": t.share_of}
    if t.where:
        summary["where"] = t.where
    if t.within:
        summary["within"] = list(t.within)
    out: dict[str, Any] = {"summary": summary, "tolerance": t.tolerance}
    if t.shares:
        if t.within:
            raise SpecError(
                f"{t.name}: shares that you give are of everyone; leave within out, or take them from a survey"
            )
        out["file"] = pl.DataFrame({t.share_of: list(t.shares), "target": [float(x) for x in t.shares.values()]})
    return {**out, "source": t.source} if t.source else out
