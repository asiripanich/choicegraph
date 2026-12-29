"""Capture the chart that docs/estimation.md shows, from a real fit to a made-up survey.

    python docs/capture_estimation.py DATA SKIMS OUT_DIR

DATA holds the Bay Area's households, persons and land_use tables and SKIMS its skim store (skims/), as
`python examples/mtc/loop-region/build.py WORK --households 5000` makes them. The docs build has neither, so the chart is
kept in docs/estimation_output/ and made again with this script when the fit or its report changes.

The survey is made up so that the answer is known: a run of the MTC starter with other tour mode coefficients (`TRUTH`)
gives the choices, and `choicegraph estimate` starts from the starter's own. The chart shows each mode's share against
the survey's, before and after the fit, and the time coefficients it found beside the ones that made the choices.
"""

import csv
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path

import polars as pl
import yaml

import choicegraph as cg

ROOT = Path(__file__).resolve().parents[1]
STARTER = ROOT / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models/tour_mode_choice.csv"
MODEL = "tour_mode_choice"
TIME = 1.4  # the survey's people mind time this many times as much as the project says
WALK_TRANSIT = ("WALK_LOC", "WALK_LRF", "WALK_EXP", "WALK_HVY", "WALK_COM")
# ... and on these tours, which the survey has enough of, like walking less and a bike and transit more: what is added
# to the constants of the modes where everyone has a car
TRUTH = {"WALK": -0.6, "BIKE": 0.6} | dict.fromkeys(WALK_TRANSIT, 0.6)
TOURS = ("work", "school", "shopping", "othdiscr")
CONSTANTS = "ASC_auto_sufficient"
MODES = {
    "Drive alone": ("DRIVEALONEFREE", "DRIVEALONEPAY"),
    "Shared, 2 people": ("SHARED2FREE", "SHARED2PAY"),
    "Shared, 3 or more": ("SHARED3FREE", "SHARED3PAY"),
    "Walk": ("WALK",),
    "Bike": ("BIKE",),
    "Transit, on foot": WALK_TRANSIT,
    "Transit, by car": ("DRIVE_LOC", "DRIVE_LRF", "DRIVE_EXP", "DRIVE_HVY", "DRIVE_COM"),
    "Taxi or ride-hail": ("TAXI", "TNC_SINGLE", "TNC_SHARED"),
}
ESTIMATION = {
    "survey": "../../../survey",
    "models": {MODEL: None},
    "parameters": [
        {"rows": {MODEL: "coef_ivt"}, "group": "each"},
        {"rows": {MODEL: f"{CONSTANTS}[{'|'.join(TOURS)}/WALK|BIKE]"}, "group": "each"},
        {"rows": {MODEL: f"{CONSTANTS}[{'|'.join(TOURS)}/{'|'.join(WALK_TRANSIT)}]"}, "group": "index"},
    ],
}
SURVEY = {
    "extends": "../project",
    "inputs": {
        "zones": {"file": "land_use", "rename": {"TAZ": "zone_id", "COUNTY": "county_id"}},
        "households": {"file": "households"},
        "persons": {"file": "persons", "links": {"household": "household"}},
        "tours": {"file": "tours", "links": {"person": "person", "parent_tour": "parent_tour"}},
        "trips": {"file": "trips", "links": {"tour": "tour", "person": "person"}},
    },
}


def main(data: Path, skims: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        project, survey = Path(tmp) / "project", Path(tmp) / "survey"
        _write(project / "project.yaml", {"extends": "activitysim/mtc"})
        _write(project / "local.yaml", {"inputs_dir": str(data), "skims_dir": str(skims)})
        _write(project / "scenarios" / "truth.yaml", {"coefficients": {MODEL: "truth.csv"}})
        _write(project / "estimations" / "modes" / "estimation.yaml", ESTIMATION)
        with open(STARTER, encoding="utf-8") as f:
            rows = _truth(list(csv.DictReader(f)))
        pl.DataFrame(rows, schema=["name", "index", "value"], orient="row").write_csv(project / "scenarios/truth.csv")
        _command("run", str(project), "--scenario", "truth")
        _survey(project / "runs" / "truth", survey, data, skims)
        _command("estimate", "modes", str(project))
        result = project / "runs" / "modes" / "estimation"
        chart = _chart(_shares(result / "report.md"), _times(pl.read_csv(result / "estimates.csv")))
        (out / "fit.html").write_text(f'<div class="cg-figure">\n{chart}</div>\n', encoding="utf-8")


def _write(path: Path, what: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(what, sort_keys=False), encoding="utf-8")


def _command(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "choicegraph", *args], check=True)


def _truth(rows: list[dict[str, str]]) -> list[tuple[str, str, float]]:
    """The rows of the starter's coefficients that the made-up survey changes."""
    changed = []
    for row in rows:
        name, index = row["name"], row["index"]
        if name == "coef_ivt":
            changed.append((name, index, TIME * float(row["value"])))
        elif name == CONSTANTS and index in TOURS:
            changed += [(name, f"{index}/{mode}", float(row[mode]) + add) for mode, add in TRUTH.items()]
    return changed


def _survey(run: Path, survey: Path, data: Path, skims: Path) -> None:
    """The run's people, tours and trips as a survey project. A tour's mode is the one the model chose: for the tours
    of escorted schoolchildren a later step writes over it."""
    _write(survey / "project.yaml", SURVEY | {"skims": str(skims / "skims")})
    steps = {"accessibility": ["accessibility_peak", "accessibility_offpeak"]}
    _write(survey / "packages/activitysim/package.yaml", {"package": "activitysim", "steps": steps})
    (survey / "inputs").mkdir()
    log = cg.load(run).log
    chosen = log.labelled(log.where(model=MODEL).frame).select(tour_id="key", chose="label")
    for name in ("households", "persons", "tours", "trips"):
        table = pl.read_parquet(run / "state" / "world" / "entity" / f"{name}.parquet")
        if name == "tours":
            chose = pl.coalesce("chose", pl.col("tour_mode").cast(pl.String))
            table = table.join(chosen, on="tour_id", how="left").with_columns(tour_mode=chose).drop("chose")
        made = [c for c in table.columns if c.startswith("school_escorting") or c in ("bundle", "weight")]
        table.drop(made).write_parquet(survey / "inputs" / f"{name}.parquet")
    pl.read_parquet(data / "land_use.parquet").write_parquet(survey / "inputs" / "land_use.parquet")


def _shares(report: Path) -> dict[str, tuple[float, float, float]]:
    """Of each group of modes: its share of tours in the survey, before the fit and after, in percent."""
    table = report.read_text(encoding="utf-8").split(f"### Shares of {MODEL}\n")[1]
    lines = [[x.strip() for x in line.strip("|").split("|")] for line in table.splitlines() if line.startswith("|")]
    of = {name: tuple(map(float, shares)) for name, _, *shares in lines[2:]}
    return {group: tuple(sum(of[m][k] for m in modes) for k in range(3)) for group, modes in MODES.items()}


def _times(estimates: pl.DataFrame) -> dict[str, tuple[float, float]]:
    """Of each purpose: the fitted time coefficient and its standard error, as multiples of the project's value."""
    fitted = estimates.filter(pl.col("coefficient").str.starts_with("coef_ivt["), pl.col("status") == "fitted")
    return {
        name.removeprefix("coef_ivt[").rstrip("]"): (value / before, abs(error / before))
        for name, before, value, error in fitted.select("coefficient", "before", "value", "standard_error").iter_rows()
    }


PURPOSES = {"eatout": "Eat out", "othdiscr": "Other leisure", "othmaint": "Other errands", "univ": "University"}


def _chart(shares: dict[str, tuple[float, float, float]], times: dict[str, tuple[float, float]]) -> str:
    """Two panels: how far each mode's share is from the survey's, before and after, and the time coefficients."""
    row, top = 27, 66
    height = top + row * max(len(shares), len(times)) + 48
    low, high = _ends([v - seen for seen, *ours in shares.values() for v in ours])
    left, right = _axis(125, 405, low, high), _axis(560, 845, 0.8, 1.8)
    foot = height - 44
    body = [
        '<text class="cg-title" x="0" y="16">Shares of modes: how far from the survey</text>',
        '<circle class="cg-hollow" cx="6" cy="37" r="4.5"/><text class="cg-value" x="16" y="41">before the fit</text>',
        '<circle class="cg-dot cg-s1" cx="106" cy="37" r="5"/><text class="cg-value" x="116" y="41">after</text>',
        '<text class="cg-title" x="455" y="16">Time in the vehicle: how much people mind it</text>',
        '<circle class="cg-dot cg-s1" cx="461" cy="37" r="5"/>',
        '<text class="cg-value" x="471" y="41">fitted, with its 95% range</text>',
        '<line class="cg-truth" x1="640" y1="29" x2="640" y2="45"/>',
        '<text class="cg-value" x="648" y="41">what made the survey</text>',
    ]
    for at, ticks, shown, name in (
        (left, range(int(low), int(high) + 1), lambda t: f"{t:+d}" if t else "0", "percentage points above or below the survey"),
        (right, (1.0, 1.2, 1.4, 1.6, 1.8), lambda t: f"{t:g}", "times the project's present value"),
    ):  # fmt: skip
        for t in ticks:
            body.append(f'<line class="cg-grid" x1="{at(t):.1f}" y1="{top - 10}" x2="{at(t):.1f}" y2="{foot}"/>')
            body.append(f'<text class="cg-tick" x="{at(t):.1f}" y="{foot + 16}" text-anchor="middle">{shown(t)}</text>')
        middle = (at(ticks[0]) + at(ticks[-1])) / 2
        body.append(f'<text class="cg-tick" x="{middle:.1f}" y="{foot + 34}" text-anchor="middle">{name}</text>')
    body.append(f'<line class="cg-axis" x1="{left(0):.1f}" y1="{top - 10}" x2="{left(0):.1f}" y2="{foot}"/>')
    body.append(f'<line class="cg-truth" x1="{right(TIME):.1f}" y1="{top - 10}" x2="{right(TIME):.1f}" y2="{foot}"/>')
    for i, (mode, (seen, before, after)) in enumerate(shares.items()):
        y = top + i * row + 6
        a, b = left(before - seen), left(after - seen)
        body += [
            f'<text class="cg-label" x="112" y="{y + 4}" text-anchor="end">{escape(mode)}</text>',
            f'<line class="cg-leader" x1="{a:.1f}" y1="{y}" x2="{b:.1f}" y2="{y}"/>',
            f'<circle class="cg-hollow" cx="{a:.1f}" cy="{y}" r="4.5"/>',
            f'<circle class="cg-dot cg-s1" cx="{b:.1f}" cy="{y}" r="5">'
            f"<title>{escape(mode)}: {seen:.1f}% in the survey, {before:.1f}% before, {after:.1f}% after</title></circle>",
        ]
    for i, (purpose, (value, error)) in enumerate(times.items()):
        y = top + i * row + 6
        body += [
            f'<text class="cg-label" x="547" y="{y + 4}" text-anchor="end">{PURPOSES.get(purpose, purpose.title())}</text>',
            f'<line class="cg-line cg-s1" x1="{right(value - 1.96 * error):.1f}" y1="{y}" x2="{right(value + 1.96 * error):.1f}" y2="{y}"/>',
            f'<circle class="cg-dot cg-s1" cx="{right(value):.1f}" cy="{y}" r="5">'
            f"<title>{purpose}: {value:.2f} times, standard error {error:.2f}</title></circle>",
        ]
    worst = [max(abs(s[k] - s[0]) for s in shares.values()) for k in (1, 2)]
    label = (
        f"Left: the shares of modes are up to {worst[0]:.1f} percentage points from the survey's before the fit and up to "
        f"{worst[1]:.1f} after. Right: the fitted time coefficient of each purpose, as a multiple of the project's value, "
        f"beside the {TIME:g} the survey was made with."
    )
    head = f'<svg class="cg-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 {height}" role="img" aria-label="{escape(label)}">'
    return "\n".join([head, *body, "</svg>"]) + "\n"


def _axis(x0: float, x1: float, low: float, high: float):
    return lambda v: x0 + (x1 - x0) * (v - low) / (high - low)


def _ends(values: list[float]) -> tuple[int, int]:
    """Whole numbers around the values."""
    return int(min(values) // 1), int(-(-max(values) // 1))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]))
