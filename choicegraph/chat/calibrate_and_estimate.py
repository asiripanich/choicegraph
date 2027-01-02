"""Calibrations and estimations from an AI chat: starting one, how far it is, and what it found.

A calibration goes as a run does, through the app's runner. An estimation is no run, and goes as the app starts one
(ui/run_estimation.py). Either is what the person has set up in the project, or the chat with them (before_fitting.py). What is found waits in
a scenario. No tool makes it the project's own: the answer says how the person does.

What is told is how near the targets are, the coefficients, and how well they say what people chose. Never a row of a survey, a
target by zone, by road or by id, nor a number that fewer than FEW of the people asked stand behind, nor those that give one away
by what they leave. What choicegraph says of a mistake can name a row of a file, so that is not told either.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Container, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from ..core.estimation import estimation_file, specifications
from ..core.fit_checks import doubtful_values
from ..core.saved import runs
from ..core.settings import calibration
from ..core.tables import road_counts
from ..errors import ChoicegraphError, SpecError
from ..ui import calibration_results as calibrated, estimation_setup
from ..ui.plain_names import Words, plain_name
from ..ui.scenario_sheet import COEFFICIENTS
from .project_summary import households_of, run_of
from .results import _PLACES, FEW
from .shared_surveys import Shares

if TYPE_CHECKING:
    from ..ui.project_view import Workspace

LOOK = 0.25  # seconds between two looks at one that goes
TELLS = 10.0  # seconds between two words to the app that one goes, which forgets it after 30 (ui/ai_at_work.py)
MOST = 150  # coefficients or rows of a list
_SHIFT = re.compile(r"the shift (.+?) rests on few observations")  # a line of `few`, of core/calibration/calibrate.py
_PATTERN = re.compile(r"(?P<model>\w+): (?P<name>\w+)\[(?P<cells>.+)\](?: \{(?P<of>.+)\})?")
COUNTS = ("count", road_counts.VALUE)  # the columns of a target that count people, trips or vehicles
CHANGED = "Its file changed since, so this is what it found before the change."


class Fits:
    """The calibrations and the estimations of a project, as an AI chat asks about them."""

    def __init__(
        self, workspace: "Workspace", wait: float, shares: Shares, tell: Callable[..., None] = lambda word, **more: None
    ) -> None:
        """tell: says to the open app what the AI does, for its mascot to act out."""
        self.workspace, self.wait, self.shares, self.tell = workspace, wait, shares, tell
        self._had = False  # whether the calibration that goes has a result from before
        self._was: int | None = None  # when the result was written that was there before the estimation that goes

    # ---------------------------------------------------------------- what there is
    def listed(self) -> list[str]:
        """For about_project: each of them, and how its last result stands."""
        chain = self.workspace._loaded().decl.chain
        out = ["Calibrations, which move coefficients until totals of the model meet targets (calibrate)"]
        out += [self._calibration_line(name) for name in calibration.names(chain)] or ["none set up"]
        out += ["", "Estimations, which fit coefficients to what the people of a survey chose (estimate)"]
        for one in estimation_setup.listed(self.workspace, self.workspace._loaded()):
            fit = one["fit"]
            had = "not estimated yet" if fit is None else "has a result" if fit["settled"] else "did not settle"
            had = "its file has a mistake" if one["error"] else had
            line = f"- {one['name']}{_says(one['description'])}. Of {', '.join(one['models']) or 'no model'}: {had}"
            out.append(line + self._specifications(one))
        out += [] if out[-1].startswith("- ") else ["none set up"]
        surveys = [
            s["name"]
            + (" (you may see its records, with survey_records)" if self.shares.why(self._at(s["path"])) else "")
            for s in estimation_setup.surveys(self.workspace, self.workspace._loaded())
        ]
        return [*out, "", f"Surveys, of what people were observed to do (look): {', '.join(surveys) or 'none set up'}"]

    def _at(self, way: str) -> Path:
        """The folder of a survey, by its way from the project's."""
        return (Path(self.workspace.root) / Path(way).expanduser()).resolve()

    def _specifications(self, one: dict) -> str:
        if one["error"]:
            return ""
        its = specifications.names(estimation_file.read(self.workspace._loaded().decl.chain, one["name"]))
        return f". Its specifications: {', '.join(its)}" if its else ""

    def _calibration_line(self, name: str) -> str:
        try:
            says = calibration.read(self.workspace._loaded().decl.chain, name).description or ""
        except (ChoicegraphError, OSError):
            return f"- {name}: its file has a mistake"
        met = calibrated.met(self._folder(name))
        had = "not calibrated yet" if met is None else f"has a result, {met['met']} of {met['rows']} target rows met"
        tries = calibration.tries(self.workspace._loaded().decl.chain, name)
        return f"- {name}{_says(says)}: {had}" + (f". Its tries: {', '.join(tries)}" if tries else "")

    # ---------------------------------------------------------------- starting one
    def calibrate(self, name: str, sample: str = "", again: bool = False) -> str:
        """What a calibration found; it is started where it has no result, or where the person wants another."""
        ws = self.workspace
        chain = ws._loaded().decl.chain
        have = calibration.names(chain)
        home, _, attempt = name.rpartition(".")
        if name not in have and (home not in have or attempt not in calibration.tries(chain, home)):
            raise SpecError(f"no calibration {name!r}: {_among(have)}")
        if self._goes(name):
            return self.status(name)
        had = calibrated.folder_of(self._folder(name)) is not None
        if had and not again:
            return self._calibrated(name)
        self.refuse_beside()
        with _quiet(f"The calibration {name}", f"choicegraph check --calibration {name}"):
            calibration.read(ws._loaded().decl.chain, name)
        self._had = had
        ws.runner.start({"calibration": name, "sample": sample, "replace": [name] if had else []})
        self._follow(name)
        return self.status(name)

    def estimate(self, name: str, specification: str = "", again: bool = False) -> str:
        """What an estimation found, or with a specification, what the model in that way of writing it found."""
        ws = self.workspace
        chain = ws._loaded().decl.chain
        have = estimation_file.names(chain)
        if name not in have:
            raise SpecError(f"no estimation {name!r}: {_among(have)}")
        with _quiet(f"The estimation {name}", f"choicegraph estimate {name}"):
            its = specifications.names(estimation_file.read(chain, name))
        if specification and specification not in its:
            raise SpecError(
                f"{name} has no specification {specification!r}: {', '.join(its) or 'there is none yet, write_estimation makes one'}"
            )
        if self._estimates(name) and ws.estimating.running():
            return self.status(name)
        if self._fit(name, specification) is not None and not again:
            return self._estimated(name, specification)
        self.refuse_beside()
        self._was = _written(self._file(name, specification))
        ws.estimating.start(name, specification)
        self._follow(name)
        return self.status(name)

    def _follow(self, name: str) -> None:
        """Tell the app that one goes, until it ends, and how it ended."""

        tool = {"tool": "estimate"} if self._estimates(name) else {}  # the app follows a calibration by itself

        self.tell("runs", **tool)  # here: one that is soon over may end before the thread looks

        def follows() -> None:
            last = time.monotonic()
            while self._goes(name):
                if time.monotonic() - last >= TELLS:
                    last = time.monotonic()
                    self.tell("runs", **tool)
                time.sleep(LOOK)
            if ended := self._ended(name):
                self.tell(ended)

        threading.Thread(target=follows, name="choicegraph-follows", daemon=True).start()

    def _ended(self, name: str) -> str:
        """done, failed, or "" for one that was stopped."""
        if not self._estimates(name):
            row = self._row(name)
            return {"finished": "done", "failed": "failed"}.get(row["state"], "") if row else ""
        it = self.workspace.estimating
        if it.status()["status"] == "stopped":
            return ""
        wrote = _written(self._file(name, it.specification))
        return "done" if wrote is not None and wrote != self._was else "failed"

    def refuse_beside(self) -> None:
        """One goes at a time, as they share the memory of the computer."""
        ws = self.workspace
        now = ws.runner.status()
        name = now["name"] if now.get("going") else ws.estimating.name if ws.estimating.running() else ""
        if name:
            raise SpecError(f"{name} is still going, and one goes at a time: wait for it with run_status")

    # ---------------------------------------------------------------- how one goes
    def status(self, name: str) -> str:
        """How one goes that this server started, after a little wait for it; "" for another name."""
        until = time.monotonic() + self.wait
        while self._goes(name) and time.monotonic() < until:
            time.sleep(LOOK)
        if self._estimates(name):
            return self._estimation_goes(name)
        return self._calibration_goes(name) if self._row(name) is not None else ""

    def stop(self, name: str) -> bool:
        """Stop an estimation that this server started. A calibration stops as a run does."""
        if not (self._estimates(name) and self.workspace.estimating.running()):
            return False
        self.workspace.estimating.stop()
        return True

    def known(self, name: str) -> bool:
        """Whether this server started a calibration or an estimation of this name."""
        return self.calibrates(name) or self._estimates(name)

    def calibrates(self, name: str) -> bool:
        """Whether a name is that of a calibration that this server started."""
        return self._row(name) is not None

    def _row(self, name: str) -> dict | None:
        """The row of a calibration among what the runner started last."""
        runner = self.workspace.runner
        of = f"calibration/{name}"
        job = next((j for j in reversed(runner.jobs) if j.command.makes.get(name) == of), None)
        return None if job is None else runner._row(job, name)

    def _estimates(self, name: str) -> bool:
        return self.workspace.estimating.proc is not None and self.workspace.estimating.name == name

    def _goes(self, name: str) -> bool:
        if self._estimates(name):
            return self.workspace.estimating.running()
        row = self._row(name)
        return row is not None and row["state"] in ("running", "waiting")

    def _calibration_goes(self, name: str) -> str:
        row, it = self._row(name), self.workspace.runner.of(name)
        assert row is not None
        if row["state"] == "finished":
            return self._calibrated(name)
        kept = " The result that it had before is there as it was." if it["put_back"] else ""
        if row["state"] == "running":
            about = it["calibration"] or {"passes": [], "limit": None}
            done = about["passes"]
            last = f" Pass {len(done)} met {done[-1]['met']} of {done[-1]['rows']} target rows." if done else ""
            last_one = about["limit"] and len(done) >= about["limit"]  # the best pass is run once more, and saved
            now = "the last run, with the best pass" if last_one else f"pass {len(done) + 1}"
            now += f" of at most {about['limit']}" if about["limit"] and not last_one else ""
            new = " If it finishes, its result takes the place of the one from before." if self._had else ""
            return f"The calibration {name} is running: {now}, {it['seconds'] or 0:.0f} s so far.{last}{new} Ask run_status again."
        if row["state"] == "stopped":
            return f"The calibration {name} was stopped.{kept}"
        return f"The calibration {name} failed. {_why(f'choicegraph calibrate {name}')}{kept}"

    def _estimation_goes(self, name: str) -> str:
        it = self.workspace.estimating
        now, more = it.status(), f" --specification {it.specification}" if it.specification else ""
        if now["status"] == "running":
            return f"The estimation {name} is running, {now['seconds']:.0f} s so far. Ask run_status again."
        wrote = _written(self._file(name, it.specification))
        if wrote is not None and wrote != self._was:  # also one that did not settle, which ends with 1
            return self._estimated(name, it.specification)
        if now["status"] == "stopped":
            return f"The estimation {name} was stopped. A result that it had before is there as it was."
        return f"The estimation {name} failed. {_why(f'choicegraph estimate {name}{more}')}"

    # ---------------------------------------------------------------- what a calibration found
    def _folder(self, name: str) -> Path:
        return runs.run_folder(self.workspace.root, name)

    def _calibrated(self, name: str) -> str:
        ws, folder = self.workspace, self._folder(name)
        with _quiet(f"The result of the calibration {name}", f"choicegraph check --calibration {name}"):
            found = calibrated.view(folder, ws._loaded())
            its = calibration.read(ws._loaded().decl.chain, name)
            file = its.file
            shared = its.survey is not None and bool(self.shares.why(its.survey.project.resolve()))
        if found is None:
            raise SpecError(f"{name} has no result of a calibration")
        out = [
            f"The calibration {name} is finished{_says(found['description'] or '')}.",
            f"{found['met']} of {found['rows']} target rows are met, {found['met_before']} before it, after {_many(len(found['passes']), 'pass', 'passes')}: {found['reason']}.",
            self._stands(found["standing"]["is"], name, f"choicegraph calibrate {name} --accept", ran=name),
        ]
        if "passes allowed" in found["reason"]:
            out.append(
                f"With more passes it may come nearer: the person can type `choicegraph calibrate {name} --resume --passes N`, where N "
                f"counts the {len(found['passes'])} done too."
            )
        wrote = folder / runs.CALIBRATION / "about.json"
        if file.stat().st_mtime > wrote.stat().st_mtime:
            out.append(CHANGED)
        if meta := run_of(ws, name):
            out.append(f"Its runs were of {households_of(meta)}.")
        out += _careful(found["shifts"], found["loose"], found["few"])
        out += _doubts(folder / runs.CALIBRATION)
        counts = {t["name"]: t for t in json.loads(wrote.read_text(encoding="utf-8"))["targets"]}
        entities = ws._loaded().declarations.entities.values()
        things = {name for e in entities for name in (e.name, e.key, e.alias or e.key)}
        for target in found["targets"]:
            out += ["", *_target(target, counts[target["name"]], things, shared)]
        out += [
            "",
            "Before and now are what the model gives on average. look counts the choices that one saved run drew, so it can say a "
            "little more or less.",
        ]
        out += ["", f"Coefficients that moved (the ids start with {COEFFICIENTS}/)"]
        out += _some([line for shift in found["shifts"] for line in _moved(shift)]) or ["- none"]
        return "\n".join(out)

    # ---------------------------------------------------------------- what an estimation found
    def _file(self, name: str, specification: str) -> Path:
        from ..core.estimation import estimate

        return estimation_file.results(self.workspace.root, name, specification or None) / estimate.FIT

    def _fit(self, name: str, specification: str) -> dict | None:
        with _quiet(f"The result of the estimation {name}", f"choicegraph estimate {name}"):
            found = estimation_setup.report(self.workspace, self.workspace._loaded(), name, specification or None)
        return found if found["fit"] is not None else None

    def _estimated(self, name: str, specification: str) -> str:
        found = self._fit(name, specification)
        assert found is not None
        words = self.workspace._loaded().words
        of = f"The estimation {name}" + (f", specification {specification}" if specification else "")
        out = [f"{of} is finished."]
        if not found["fit"]["settled"]:
            out.append("It did not settle, so it gives no new values. Do not quote those below as results.")
        elif specification:
            out.append(
                "Its values wait beside its results, and the project keeps its own model. The person compares, tries or takes it in "
                f"the app. In the project's folder: `choicegraph estimate {name} --specification {specification} --accept` takes it into "
                f"the project, and `choicegraph estimate {name} --specification {specification} --keep-as SCENARIO` makes it a scenario, which "
                "run_scenario can then run. No tool here does either."
            )
        else:
            how = f"choicegraph estimate {name} --accept"
            out.append(self._stands(found["standing"], found["scenario"], how))
        if found["changed"]:
            out.append(CHANGED)
        out += [*_doubts(self._file(name, specification).parent), ""]
        with _quiet(f"The estimation {name}", f"choicegraph estimate {name}"):
            survey = estimation_file.read(self.workspace._loaded().decl.chain, name).survey
        shared = bool(self.shares.why(survey.resolve()))
        few = set()
        for fit in found["fit"]["fits"]:
            models = ", ".join(fit["models"])
            if fit["not_fitted"] is not None:
                out.append(f"- {models}: not fitted, as {fit['not_fitted']}")
            elif fit["choosers"] < FEW and not shared:
                few |= set(fit["models"])
                out.append(f"- {models}: left out, as fewer than {FEW} choices of the survey are behind it")
            else:
                at = fit["log_likelihood"]
                out.append(
                    f"- {models}: {fit['fitted']} of {fit['fitted'] + fit['held']} coefficients fitted to {fit['choosers']:,} choices. "
                    f"Log-likelihood {at['now']:,.1f} before, {at['fitted']:,.1f} fitted (nearer 0 is better), "
                    f"{at['equal_shares']:,.1f} with equal shares"
                )
        rows = [r for r in found["rows"] if r["model"] not in few]
        out += ["", f"Coefficients fitted (the ids start with {COEFFICIENTS}/)"]
        out += _some([_coefficient(r, words) for r in rows if r["fitted"]]) or ["- none"]
        held: dict[str, list[str]] = {}
        for r in rows:
            if not r["fitted"]:
                held.setdefault(r["why"] or "its file says so", []).append(f"{r['model']}/{_plain(r, words)[0]}")
        if held:
            out += [
                "",
                "Held at the value that they had",
                *_some([f"- {', '.join(n)}: {why}" for why, n in held.items()]),
            ]
        for shares in found["shares"]:
            if shares["model"] in few:
                continue
            out += [
                "",
                f"Shares of {shares['model']}, of all its choices together: observed in the survey, the model before, and fitted",
            ]
            hidden = set() if shared else _hidden([(r["chosen"] or 0) for r in shares["rows"]])
            out += _some([f"- {r['said']}: {_shares(r)}" for k, r in enumerate(shares["rows"]) if k not in hidden])
            if hidden:
                out.append(f"- {_left(len(hidden))}")
        return "\n".join(out)

    def _stands(self, where: str, scenario: str, command: str, ran: str = "") -> str:
        """Where the new values are, and who makes them the project's own."""
        if where == "kept":
            see = (
                f"results with {ran} says what else they change"
                if ran
                else f"run_scenario with {scenario} says what they change"
            )
            return (
                f"The new values wait in the scenario {scenario}: {see}. The project is as it was. Only the person can make them its "
                f"own, in the app (Accept these coefficients) or with `{command}` in the project's folder."
            )
        if where == "accepted":
            return "The project has these values now."
        if where in ("nothing", "none"):
            return "No coefficient moved, so there are no new values."
        return "Its values are neither in a scenario nor in the project any more."


# ---------------------------------------------------------------------- lines
def _target(target: dict, about: dict, things: Container[str] = (), shared: bool = False) -> list[str]:
    """A target and its rows. things: the columns that name one household, one person or another single thing. shared: the
    person shares the survey, so only what the runs count in a handful is left out."""
    rows = target["rows"]
    aim = "" if target["calibrated"] else ", only reported and not aimed at"
    source = f"; source: {target['source']}" if target["source"] else ""
    head = f"Target {target['name']} ({'shares' if target['share'] else target['value']}{aim}{source})"
    met = f"- {sum(r['met'] for r in rows)} of {len(rows)} rows met"
    if any(c in things or _PLACES.search(str(c)) for c in about["by"]):
        return [head, f"{met}. Its rows are places or single things, which are not told here"]
    few = {k for k, r in enumerate(rows) if _handful(r, target["value"], shared)}
    if not shared and target["share"] and all(r["sample"] is not None for r in rows):
        few |= apart([r["said"][:-1] for r in rows], [r["said"][-1:] for r in rows], [r["sample"] for r in rows])
    told = [r for k, r in enumerate(rows) if k not in few]
    out = [head, met]
    out += _some(
        [
            f"- {', '.join(r['said']) or 'all'}: {_n(r['before'], target)} before, {_n(r['after'], target)} now; "
            f"target {_n(r['target'], target)}, give or take {_n(r['tolerance'], target)}: {'met' if r['met'] else 'NOT met'}"
            for r in told
        ]
    )
    if few:
        missed = sum(not rows[k]["met"] for k in few)
        out.append(f"- {_left(len(few))}" + (f", {missed} of them NOT met" if missed else ""))
    return out


def _hidden(people: Sequence[float], already: Sequence[bool] = ()) -> set[int]:
    """Which shares of a whole are not told, by how many people chose each: those of a handful, and then the smallest others until the
    shares that are told don't give a handful away by what they leave. already: those that are left out for another reason."""
    out = {k for k, n in enumerate(people) if n < FEW or (already and already[k])}
    for k in sorted(set(range(len(people))) - out, key=lambda k: people[k]):
        if not out or (len(out) > 1 and sum(people[i] for i in out) >= FEW):
            break
        out.add(k)
    return out


def apart(groups: Sequence, choices: Sequence, people: Sequence[float]) -> set[int]:
    """Which shares of a table are not told: those of a handful, and the smallest others of their group and of their choice, as
    either one's total would say what is left. people: those behind each row."""
    lines: list[list[int]] = []
    for names in (groups, choices):
        at: dict[str, list[int]] = {}
        for k, value in enumerate(names):
            at.setdefault(json.dumps(value), []).append(k)
        lines += [its for its in at.values() if len(its) > 1]
    out = {k for k, n in enumerate(people) if n < FEW}
    while True:
        more = {its[i] for its in lines for i in _hidden([people[k] for k in its], [k in out for k in its])} - out
        if not more:
            return out
        out |= more


def _left(n: int) -> str:
    return f"left out, as fewer than {FEW} stand behind it or what is left would say so: {n} more"


def _handful(row: dict, value: str, shared: bool = False) -> bool:
    """Whether a row of a target tells of a handful: of those asked, or of those counted where it counts them. shared: those
    asked, and the target that comes from them, are of a survey that the person shares."""
    keys = ("before", "after") if shared else ("target", "before", "after")
    counts = [row[k] or 0 for k in keys] if value in COUNTS else []
    asked = [] if shared or row["sample"] is None else [row["sample"]]
    return any(n < FEW for n in asked + counts)


def _n(x: float | None, target: dict) -> str:
    if x is None:
        return "nothing"
    return f"{100 * x:.1f}%" if target["share"] else f"{x:,.4g}"


def _careful(shifts: list[dict], loose: list[str], few: list[str]) -> list[str]:
    """What to be careful with, which choicegraph's own lines say by the names in the file and by the rows of the target."""
    of_few = {m[1] for line in few if (m := _SHIFT.match(line))}
    for_each = (
        (
            "These went as far as the file lets them, and the targets may want more",
            [s for s in shifts if s["at_limit"]],
        ),
        (
            "The targets say little about these: a quite different value would meet them as well, so read nothing into it",
            [s for s in shifts if doubtful_values.held_loosely([s["name"]], loose)],
        ),
        (
            "These rest on few people of the survey, and may follow what a few happened to do",
            [s for s in shifts if s["name"] in of_few],
        ),
    )
    lines = [f"- {says}: {'; '.join(s['said'] for s in those)}" for says, those in for_each if those]
    return ["", "Be careful with: tell the person", *lines] if lines else []


def _doubts(folder: Path) -> list[str]:
    """The warnings of choicegraph on what was found, but for those that _careful says in its own words."""
    found = doubtful_values.read(folder).filter(~pl.col("rule").is_in(["limit", "loose", "few"]))
    if not found.height:
        return []
    return [
        "",
        "Warnings of choicegraph on numbers that may make no sense: tell the person each",
        *(f"- {said}" for said in found["says"]),
    ]


def _moved(shift: dict) -> list[str]:
    """The coefficients of a shift that moved, those of a name that moved alike on one line."""
    alike: dict[tuple, list[dict]] = {}
    for c in shift["cells"]:
        if c["before"] != c["after"]:
            alike.setdefault((c["model"], c["name"].partition("[")[0], c["before"], c["after"]), []).append(c)
    out = []
    for (model, _, before, after), those in alike.items():
        more = f" and {len(those) - 1} more" if len(those) > 1 else ""
        limit = ", as far as it may move" if shift["at_limit"] else ""
        said = [c["said"].split(" · ") for c in those]
        same = 0
        while len(those) > 1 and all(len(s) > same + 1 and s[same] == said[0][same] for s in said):
            same += 1
        words = " · ".join([*said[0][:same], " / ".join(" · ".join(s[same:]) for s in said)])
        out.append(f"- {model}/{those[0]['name']}{more} from {before:.4g} to {after:.4g}: {words}{limit}")
    return out


def _plain(r: dict, words: Words) -> tuple[str, str]:
    """The id of a fitted number and what it is. One number for many cells has the name of its entry in the file, which is the pattern
    of the cells where the file gives it none: `MODEL: NAME[a|b/c|d] {a}`, which is told as NAME[a/c|d]."""
    found = _PATTERN.fullmatch(r["name"])
    if r["cells"] == 1 or found is None or found["model"] != r["model"]:
        return r["name"], r["said"]
    of = (found["of"] or "").split(", ")
    parts = [next(([x] for x in of if x in part.split("|")), part.split("|")) for part in found["cells"].split("/")]
    term = (
        words.terms.get(f"{r['model']}.{found['name']}") or words.terms.get(found["name"]) or plain_name(found["name"])
    )
    said = [" / ".join(words.name(x, r["model"]) for x in part) for part in parts if part != ["*"]]
    return f"{found['name']}[{'/'.join('|'.join(p) for p in parts)}]", " · ".join([term, *said])


def _coefficient(r: dict, words: Words) -> str:
    low, high = r["before"]
    was = f"{low:.4g}" if low == high else f"values between {low:.4g} and {high:.4g}"
    sure = f" (standard error {r['error']:.2g})" if r["error"] else " (no standard error)"
    name, said = _plain(r, words)
    return f"- {r['model']}/{name} from {was} to {r['value']:.4g}{sure}: {said}" + (f". {r['why']}" if r["why"] else "")


def _shares(r: dict) -> str:
    return ", ".join("unknown" if r[k] is None else f"{100 * r[k]:.1f}%" for k in ("observed", "now", "fitted"))


def _written(file: Path) -> int | None:
    return file.stat().st_mtime_ns if file.is_file() else None


@contextmanager
def _quiet(what: str, command: str) -> Iterator[None]:
    """A mistake in the files of a calibration or an estimation, without the row or the path that choicegraph names."""
    try:
        yield
    except (ChoicegraphError, OSError):
        raise SpecError(f"{what} does not read. {_why(command)}") from None


def _why(command: str) -> str:
    """A reason can quote the survey, so the chat does not get it."""
    return f"The reason is not sent here, as it can quote the data: the person can type `{command}` in the project's folder to read it."


def _says(words: str) -> str:
    words = " ".join(words.split())
    return f": {words.rstrip('.')}" if words else ""


def _among(names: Sequence[str]) -> str:
    return (
        ", ".join(names)
        or "the project has none. write_calibration and write_estimation make one, once the person agrees to what it holds"
    )


def _many(n: int, one: str, more: str) -> str:
    return f"{n} {one if n == 1 else more}"


def _some(lines: list[str]) -> list[str]:
    left = len(lines) - MOST
    return [*lines[:MOST], f"- and {left} more, which the app shows"] if left > 0 else lines
