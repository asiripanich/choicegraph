"""The validation of the base run, for an AI chat: what it is held against, and how far off it is (core/validate.py compares).

It only reads. The person sets the limits, without the app's page showing how far off the model is, and presses Compare; so before
there is a comparison, what is told is what is still missing. Never told: a row of one place, road or other single thing, nor one
that fewer than FEW people of the survey or of the run stand behind, nor those that give such a one away by what they leave.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.settings import validation
from ..errors import ChoicegraphError, SpecError
from ..ui import validation_setup
from . import privacy_limits, results
from .before_fitting import _single, _singles
from .calibrate_and_estimate import _left, _many, apart
from .privacy_limits import FEW
from .shared_surveys import Shares

if TYPE_CHECKING:
    from ..ui.compare_results import Dashboard
    from ..ui.households import Households

ROWS = 30  # of one measure that are told, the furthest off first
OUTSIDE = 3  # rows of each measure outside its limits that the whole names
SET_UP = (
    "Agree on the data and the limits with the person, and ask how near is near enough before they know how near it is: a limit that is "
    "set after the result proves nothing. Ask whether a calibration or an estimation has used the data already. open_app at "
    "set_up_validation is where they write it: no tool here does"
)
PRESS = "The person presses Compare on the page validate (open_app, point_at). It runs no model and takes seconds"
NEXT = (
    "Being inside the limits says that the model is near these data, not that it forecasts well: never call the model validated or "
    "right because of it. Where it is outside, say by how much and in which direction, and what could be behind it as your own view"
)


def listed(dashboard: "Dashboard") -> list[str]:
    """For about_project: where it stands, in a line."""
    try:
        now = _state(dashboard)
    except (ChoicegraphError, OSError):
        return ["Validation: its file has a mistake"]
    if now["error"]:
        return ["Validation: its file has a mistake"]
    if not now["measures"]:
        return ["Validation, of the base run against data that nothing was fitted to (validation): none set up"]
    its = now["compared"]
    stands = (
        "not compared yet" if its is None else _headline(its) + (", before its data changed" if its["stale"] else "")
    )
    return [f"Validation, of the run {now['run']} against data that nothing was fitted to (validation): {stands}"]


def run_of(dashboard: "Dashboard") -> str:
    """The run that is validated, as the file names it."""
    return _state(dashboard)["run"]


def told(dashboard: "Dashboard", households: "Households", shares: Shares, measure: str = "") -> str:
    """All measures, or one with its rows."""
    now = _state(dashboard)
    if now["error"]:
        return (
            "The file of the validation has a mistake. What it is is not sent here, as it can quote the data: the page "
            "set_up_validation says it (open_app)"
        )
    if not now["measures"]:
        return f"No validation is set up: there is nothing that the base run is held against. {SET_UP}."
    if now["compared"] is None:
        if measure:
            raise SpecError("nothing is compared yet, so a measure has no result: leave measure out")
        lines = [f"- {m['said']}: {m['limit']}{_used(m)}" for m in now["measures"]]
        missing = (
            PRESS
            if now["has_run"]
            else f"First the run {now['run']} has to be there: run_scenario with no scenario makes it"
        )
        return "\n".join(["Nothing is compared yet. Set up:", *lines, "", f"{missing}."])
    have = results._finished(dashboard, now["run"])
    privacy_limits.answer(dashboard, have, (now["run"],))
    ws = households.workspace
    found = validation_setup.results(ws, ws._loaded(), dashboard.board, households, now["run"])
    told = _Told(households, shares, found)
    return told.one(measure) if measure else told.all(now)


def measures(dashboard: "Dashboard") -> list[str]:
    """Those that the page of the results can open."""
    now = _state(dashboard)
    return [m["name"] for m in now["measures"]] if now["compared"] else []


def _state(dashboard: "Dashboard") -> dict:
    ws = dashboard.workspace
    return validation_setup.state(ws, ws._loaded(), dashboard.board)


def _headline(its: Mapping) -> str:
    if not its["total"]:
        return "every measure compared is of data that a calibration or an estimation used, so it says little"
    return f"{its['inside']} of {_many(its['total'], 'independent measure', 'independent measures')} inside the person's limits"


def _used(m: Mapping) -> str:
    return f" ({m['chip']}, so it is shown and not counted)" if m["chip"] else ""


class _Told:
    """What was found (ui/validation_setup.results), in words."""

    def __init__(self, households: "Households", shares: Shares, found: dict) -> None:
        loaded = households.workspace._loaded()
        self.found, self.singles = found, _singles(loaded.declarations)
        self.shared: set[str] = set()  # the measures worked out from a survey that the person shares
        for m in validation.read(loaded.decl.chain).measures:
            if m.survey and shares.why(Path(m.survey.project).resolve()):
                self.shared.add(m.name)

    def all(self, now: Mapping) -> str:
        found, own = self.found, [m for m in self.found["measures"] if m["group"] != "used"]
        used = [m for m in found["measures"] if m["group"] == "used"]
        out = [f"The run {found['run']} beside what was observed: {_headline(now['compared'])}."]
        if found["stale"]:
            out.append(f"The observed data or the limits changed since, so this is of before the change. {PRESS}.")
        else:
            out.append("It is up to date, so the app has no button to compare again.")
        for m in sorted(own, key=lambda m: (m["inside"], -_far(m["gap_in_limits"]))):
            out += ["", self._line(m)]
            if not m["inside"]:
                out += [f"  {line}" for line in self._rows(m, OUTSIDE, outside=True)]
        if used:
            out += ["", "Of data that the model was moved towards, so that being inside says little. Not counted"]
            out += [self._line(m) for m in used]
        if found["cannot"]:
            names = ", ".join(c["said"] for c in found["cannot"])
            out += ["", f"Could not be compared, and not counted as inside: {names}. The app's page says why"]
        if found["warnings"]:
            out += [
                "",
                f"choicegraph has {_many(len(found['warnings']), 'warning', 'warnings')} there, which the app's page shows",
            ]
        return "\n".join([*out, "", f"{NEXT}. validation with a measure has its rows."])

    def one(self, asked: str) -> str:
        from .app_pages import _one

        have, cannot = self.found["measures"], [c["measure"] for c in self.found["cannot"]]
        name = _one(asked, [*(m["name"] for m in have), *cannot], "measure of the validation")
        if name in cannot:
            return f"{name} could not be compared, which is not being inside its limit. The app's page says why: open_app at validation"
        m = next(m for m in have if m["name"] == name)
        out = [self._line(m)]
        if m["rmse"] is not None:
            out.append(f"RMSE, the typical gap, is {100 * m['rmse']:.1f}% of the mean count")
        if m["apart"] is not None and m["apart"] > 1:
            out.append("The rest of the survey misses this limit too, so the limit is tighter than the survey can tell")
        out += ["", "Each row, the furthest off first", *self._rows(m, ROWS)]
        return "\n".join([*out, "", f"{NEXT}."])

    def _line(self, m: Mapping) -> str:
        x = m["gap_in_limits"]
        far = "a row has no value in the model" if x is None else f"{x:.2g} of the limit"
        rows = (
            "" if m["rows_inside"] is None else f", {m['rows_inside']} of {_many(m['rows_used'], 'row', 'rows')} inside"
        )
        where = "inside" if m["inside"] else "OUTSIDE"
        source = f" ({m['source'].strip()})" if (m["source"] or "").strip() else ""
        return f"- {m['said']}{source}: {where}, {far}{rows}. Limit: {m['limit']}{_used(m)}"

    def _rows(self, m: Mapping, most: int, outside: bool = False) -> list[str]:
        if any(_single(str(c), self.singles) for c in m["columns"]) or (m["area"] or {}).get("zone"):
            return ["- its rows are single places or roads, which are not told here: the app shows them, also on a map"]
        rows = m["rows"]
        hidden = self._hidden(m)
        shown = [
            r for k, r in enumerate(rows) if k not in hidden and r["use"] and not (outside and r["inside"] is not False)
        ]
        shown.sort(
            key=lambda r: -_far(r["ratio"]) if r["ratio"] is not None or r["model"] is None else -abs(r["gap"] or 0)
        )
        out = [_row(r, m) for r in shown[:most]]
        if len(shown) > most:
            out.append(f"- and {len(shown) - most} more{' outside' if outside else ''}")
        off = sum(rows[k]["inside"] is False for k in hidden)
        if hidden and (off or not outside):
            out.append(f"- {_left(len(hidden))}" + (f", {off} of them outside" if off else ""))
        if m["more"] and not outside:
            out.append(f"- and {m['more']:,} rows that only the file rows.csv of the run has")
        return out

    def _hidden(self, m: Mapping) -> set[int]:
        """Which rows are of a handful, or would give one away."""
        rows = m["rows"]
        if m["kind"] == "counts":  # vehicles on the roads, not people
            return set()
        shared = m["name"] in self.shared
        behind = [min(_of_run(r, m), FEW if shared or r["n"] is None else r["n"]) for r in rows]
        if m["kind"] != "shares":
            return {k for k, n in enumerate(behind) if n < FEW}
        return apart([r["key"][:-1] for r in rows], [r["key"][-1:] for r in rows], behind)


def _of_run(r: Mapping, m: Mapping) -> float:
    """About how many of the run are behind a row: of a share, from the noise that a drawn one has, sqrt(p (1 - p) / n)."""
    model, noise = r["model"], r["noise"]
    if model is None:
        return FEW
    if m["kind"] != "shares":
        return model if m["counted"] else FEW
    return model * model * (1 - model) / (noise * noise) if noise else FEW  # nobody is no handful


def _row(r: Mapping, m: Mapping) -> str:
    vs = "counted" if m["kind"] == "counts" else "observed"
    gap = "" if r["gap"] is None else f", {_gap(r, m)}"
    limit = f", limit {_amount(r['tolerance'], m, True)}" if r["tolerance"] is not None else ""
    geh = f", GEH {r['geh']:.1f}" if r["geh"] is not None else ""
    rest = f", the rest of the survey {_amount(r['rest'], m)}" if r["rest"] is not None else ""
    word = "" if r["inside"] is None else ": inside" if r["inside"] else ": OUTSIDE"
    return f"- {_called(r, m)}: model {_amount(r['model'], m)}, {vs} {_amount(r['observed'], m)}{rest}{gap}{limit}{geh}{word}"


def _called(r: Mapping, m: Mapping) -> str:
    """The groups of a row; one that is a number, or yes or no, with what it is of."""
    bare = lambda s: s[:1].isdigit() or s in ("yes", "no")
    return ", ".join(f"{head} {s}" if bare(s) else s for head, s in zip(m["heads"], r["said"], strict=False)) or "all"


def _gap(r: Mapping, m: Mapping) -> str:
    side = "too high" if r["gap"] > 0 else "too low"
    share = "" if m["kind"] == "shares" or not r["observed"] else f" ({100 * abs(r['gap']) / r['observed']:.1f}%)"
    gap = _amount(abs(r["gap"]), m, True)
    return f"{gap}{share} {side}" if float(gap.split()[0].replace(",", "")) else "no gap"


def _amount(x: float | None, m: Mapping, gap: bool = False) -> str:
    if x is None:
        return "nothing"
    if m["kind"] == "shares":
        return f"{100 * x:.1f} points" if gap else f"{100 * x:.1f}%"
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.3g}"


def _far(x: float | None) -> float:
    return float("inf") if x is None else x
