"""Calibrations and estimations from an AI chat: starting one, how far it is, and what it found.

A calibration goes as a run does, through the app's runner. An estimation is no run, and goes as the app starts one
(ui/estimating.py). Either is what the person has set up in the project: nothing here writes one. What is found waits in a
scenario. No tool makes it the project's own: the answer says how the person does.

What is told is how near the targets are, the coefficients, and how well they say what people chose. Never a row of a survey, a
target by zone, by road or by id, nor a number that fewer than FEW of the people asked stand behind.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.estimation import estimation, specifications
from ..core.saved import runs
from ..core.settings import calibration
from ..core.tables import road_counts
from ..errors import ChoicegraphError, SpecError
from ..ui import calibration as calibrated, estimation_setup
from ..ui.scenario_sheet import COEFFICIENTS
from .results import _PLACES, FEW

if TYPE_CHECKING:
    from ..ui.workspace import Workspace

LOOK = 0.25  # seconds between two looks at one that goes
MOST = 150  # coefficients or rows of a list
COUNTS = ("count", road_counts.VALUE)  # the columns of a target that count people, trips or vehicles
CHANGED = "Its file changed since, so this is what it found before the change."


class Fits:
    """The calibrations and the estimations of a project, as an AI chat asks about them."""

    def __init__(self, workspace: "Workspace", wait: float) -> None:
        self.workspace, self.wait = workspace, wait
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
            out.append(
                f"- {one['name']}{_says(one['description'])}. Of {', '.join(one['models']) or 'no model'}: {had}"
            )
        return out if len(out) > 4 else [*out, "none set up"]

    def _calibration_line(self, name: str) -> str:
        try:
            says = calibration.read(self.workspace._loaded().decl.chain, name).description or ""
        except (ChoicegraphError, OSError):
            return f"- {name}: its file has a mistake"
        met = calibrated.met(self._folder(name))
        had = "not calibrated yet" if met is None else f"has a result, {met['met']} of {met['rows']} target rows met"
        return f"- {name}{_says(says)}: {had}"

    # ---------------------------------------------------------------- starting one
    def calibrate(self, name: str, sample: str = "", again: bool = False) -> str:
        """What a calibration found; it is started where it has no result, or where the person wants another."""
        ws = self.workspace
        have = calibration.names(ws._loaded().decl.chain)
        if name not in have:
            raise SpecError(f"no calibration {name!r}: {_among(have)}")
        if self._goes(name):
            return self.status(name)
        folder = self._folder(name)
        if calibrated.folder_of(folder) is not None and not again:
            return self._calibrated(name)
        self.refuse_beside()
        args = {"calibration": name, "sample": sample}
        ws.runner.start({**args, "replace": [name] if folder.exists() else []})
        return self.status(name)

    def estimate(self, name: str, specification: str = "", again: bool = False) -> str:
        """What an estimation found, or with a specification, what the model in that way of writing it found."""
        ws = self.workspace
        chain = ws._loaded().decl.chain
        have = estimation.names(chain)
        if name not in have:
            raise SpecError(f"no estimation {name!r}: {_among(have)}")
        if specification and specification not in (its := specifications.names(estimation.read(chain, name))):
            raise SpecError(f"{name} has no specification {specification!r}: {_among(its)}")
        if self._estimates(name) and ws.estimating.running():
            return self.status(name)
        if self._fit(name, specification) is not None and not again:
            return self._estimated(name, specification)
        self.refuse_beside()
        self._was = _written(self._file(name, specification))
        ws.estimating.start(name, specification)
        return self.status(name)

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
            most = f" of at most {about['limit']}" if about["limit"] else ""
            return f"The calibration {name} is running: pass {len(done) + 1}{most}, {it['seconds'] or 0:.0f} s so far.{last} Ask run_status again."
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
        found = calibrated.view(folder, ws._loaded())
        if found is None:
            raise SpecError(f"{name} has no result of a calibration")
        file = calibration.read(ws._loaded().decl.chain, name).file
        out = [
            f"The calibration {name}{_says(found['description'] or '')}",
            f"{found['met']} of {found['rows']} target rows are met, {found['met_before']} before it, after {_many(len(found['passes']), 'pass', 'passes')}: {found['reason']}.",
            self._stands(found["standing"]["is"], name, f"choicegraph calibrate {name} --accept", ran=name),
        ]
        wrote = folder / runs.CALIBRATION / "about.json"
        if file.stat().st_mtime > wrote.stat().st_mtime:
            out.append(CHANGED)
        counts = {t["name"]: t for t in json.loads(wrote.read_text(encoding="utf-8"))["targets"]}
        for target in found["targets"]:
            out += ["", *_target(target, counts[target["name"]])]
        cells = [(s, c) for s in found["shifts"] for c in s["cells"]]
        out += ["", f"Coefficients that moved (the ids start with {COEFFICIENTS}/)"]
        out += _some(
            [
                f"- {c['model']}/{c['name']} from {c['before']:.4g} to {c['after']:.4g}: {c['said']}"
                + (", as far as it may move" if s["at_limit"] else "")
                for s, c in cells
                if c["before"] != c["after"]
            ]
        ) or ["- none"]
        limits = [s["said"] for s in found["shifts"] if s["at_limit"]]
        if limits:
            out.append(f"At the limit of what the file lets them move: {', '.join(limits)}. Tell the person.")
        if found["loose"]:
            out.append(
                f"The targets barely hold these, so another value would meet them too: {', '.join(found['loose'])}"
            )
        if found["few"]:
            out.append(f"These rest on few people of the survey: {', '.join(found['few'])}")
        return "\n".join(out)

    # ---------------------------------------------------------------- what an estimation found
    def _file(self, name: str, specification: str) -> Path:
        from ..core.estimation import estimate

        return estimation.results(self.workspace.root, name, specification or None) / estimate.FIT

    def _fit(self, name: str, specification: str) -> dict | None:
        found = estimation_setup.report(self.workspace, self.workspace._loaded(), name, specification or None)
        return found if found["fit"] is not None else None

    def _estimated(self, name: str, specification: str) -> str:
        found = self._fit(name, specification)
        assert found is not None
        of = f"The estimation {name}" + (f", specification {specification}" if specification else "")
        out = [of]
        if not found["fit"]["settled"]:
            out.append("It did not settle, so it gives no new values. Do not quote those below as results.")
        elif specification:
            out.append(
                "Its values wait beside its results, and the project keeps its own model. The person compares, tries or takes it in "
                f"the app, or with `choicegraph estimate {name} --compare {specification}`"
            )
        else:
            how = f"choicegraph estimate {name} --accept"
            out.append(self._stands(found["standing"], found["scenario"], how))
        if found["changed"]:
            out.append(CHANGED)
        few = set()
        for fit in found["fit"]["fits"]:
            models = ", ".join(fit["models"])
            if fit["not_fitted"] is not None:
                out.append(f"- {models}: not fitted, as {fit['not_fitted']}")
            elif fit["choosers"] < FEW:
                few |= set(fit["models"])
                out.append(f"- {models}: left out, as fewer than {FEW} choices of the survey are behind it")
            else:
                at = fit["log_likelihood"]
                out.append(
                    f"- {models}: {fit['fitted']} of {fit['fitted'] + fit['held']} coefficients fitted to {fit['choosers']:,} choices. "
                    f"Log-likelihood {at['now']:,.1f} before, {at['fitted']:,.1f} fitted (nearer 0 is better), "
                    f"{at['equal_shares']:,.1f} with equal shares"
                )
                out += [f"  {w}" for w in fit["warnings"]]
        rows = [r for r in found["rows"] if r["model"] not in few]
        out += ["", f"Coefficients fitted (the ids start with {COEFFICIENTS}/)"]
        out += _some([_coefficient(r) for r in rows if r["fitted"]]) or ["- none"]
        held: dict[str, list[str]] = {}
        for r in rows:
            if not r["fitted"]:
                held.setdefault(r["why"] or "its file says so", []).append(f"{r['model']}/{r['name']}")
        if held:
            out += [
                "",
                "Held at the value that they had",
                *_some([f"- {', '.join(n)}: {why}" for why, n in held.items()]),
            ]
        for shares in found["shares"]:
            if shares["model"] in few:
                continue
            out += ["", f"Shares of {shares['model']}: observed in the survey, the model before, and fitted"]
            told = [r for r in shares["rows"] if (r["chosen"] or 0) >= FEW]
            out += _some([f"- {r['said']}: {_shares(r)}" for r in told])
            if left := len(shares["rows"]) - len(told):
                out.append(f"- left out, as fewer than {FEW} chose it: {left} more")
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
def _target(target: dict, about: dict) -> list[str]:
    rows = target["rows"]
    aim = "" if target["calibrated"] else ", only reported and not aimed at"
    source = f"; source: {target['source']}" if target["source"] else ""
    head = f"Target {target['name']} ({'shares' if target['share'] else target['value']}{aim}{source})"
    met = f"- {sum(r['met'] for r in rows)} of {len(rows)} rows met"
    if any(_PLACES.search(str(c)) for c in about["by"]):
        return [head, f"{met}. Its rows are places, which are not told here"]
    told = [r for r in rows if not _handful(r, target["value"])]
    out = [head, met]
    out += _some(
        [
            f"- {', '.join(r['said']) or 'all'}: {_n(r['before'], target)} before, {_n(r['after'], target)} now; "
            f"target {_n(r['target'], target)}, give or take {_n(r['tolerance'], target)}: {'met' if r['met'] else 'NOT met'}"
            for r in told
        ]
    )
    if left := len(rows) - len(told):
        out.append(f"- left out, as fewer than {FEW} stand behind it: {left} more")
    return out


def _handful(row: dict, value: str) -> bool:
    """Whether a row of a target tells of a handful: of those asked, or of those counted where it counts them."""
    counts = [row[k] or 0 for k in ("target", "before", "after")] if value in COUNTS else []
    return any(n < FEW for n in ([] if row["sample"] is None else [row["sample"]]) + counts)


def _n(x: float | None, target: dict) -> str:
    if x is None:
        return "nothing"
    return f"{100 * x:.1f}%" if target["share"] else f"{x:,.4g}"


def _coefficient(r: dict) -> str:
    low, high = r["before"]
    was = f"{low:.4g}" if low == high else f"{low:.4g} to {high:.4g}"
    sure = f" (standard error {r['error']:.2g})" if r["error"] else " (no standard error)"
    return f"- {r['model']}/{r['name']} from {was} to {r['value']:.4g}{sure}: {r['said']}" + (
        f". {r['why']}" if r["why"] else ""
    )


def _shares(r: dict) -> str:
    return ", ".join("unknown" if r[k] is None else f"{100 * r[k]:.1f}%" for k in ("observed", "now", "fitted"))


def _written(file: Path) -> int | None:
    return file.stat().st_mtime_ns if file.is_file() else None


def _why(command: str) -> str:
    """A reason can quote the survey, so the chat does not get it."""
    return f"The reason is not sent here, as it can quote the data: the person can type `{command}` in the project's folder to read it."


def _says(words: str) -> str:
    words = " ".join(words.split())
    return f": {words.rstrip('.')}" if words else ""


def _among(names: Sequence[str]) -> str:
    return ", ".join(names) or "the project has none. The person sets one up in the app, on the Run screen (open_app)"


def _many(n: int, one: str, more: str) -> str:
    return f"{n} {one if n == 1 else more}"


def _some(lines: list[str]) -> list[str]:
    left = len(lines) - MOST
    return [*lines[:MOST], f"- and {left} more, which the app shows"] if left > 0 else lines
