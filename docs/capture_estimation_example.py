"""Capture the chart that docs/estimation.md shows of ActivitySim's estimation example: its published estimates and ours.

    python examples/mtc_estimation/build.py WORK
    choicegraph estimate frequencies WORK/project
    choicegraph estimate destinations WORK/project
    python docs/capture_estimation_example.py WORK OUT_DIR

The published estimates are those that ActivitySim's own tests hold its estimation tool to, from the source that build.py
downloaded. The docs build has neither, so the chart is kept in docs/estimation_output/ and made again with this script
when the fit changes.
"""

import io
import sys
import tarfile
from html import escape
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "mtc_estimation"))
from build import COMMIT

PUBLISHED = f"activitysim-{COMMIT}/activitysim/estimation/test/test_larch_estimation"
SAME = {  # fitted to the same rows as ours
    "auto_ownership": ("frequencies", "test_simple_simulate_auto_ownership_BHHH_"),
    "free_parking": ("frequencies", "test_simple_simulate_free_parking_BHHH_"),
}
SAMPLED = {  # fitted to 30 draws of zones for each person or tour, ours to every zone
    "school_location": ("destinations", "test_location_model_school_location_SLSQP_None_"),
    "workplace_location": ("destinations", "test_location_model_workplace_location_SLSQP_None_"),
    "non_mandatory_tour_destination": (
        "destinations",
        "test_location_model_non_mandatory_tour_destination_SLSQP_None_",
    ),
    "atwork_subtour_destination": ("destinations", "test_location_model_atwork_subtour_destination_BHHH_None_"),
}
Pairs = pl.DataFrame  # model, coefficient, value, standard_error, published


def main(work: Path, out: Path) -> None:
    same, sampled = (_pairs(work, models) for models in (SAME, SAMPLED))
    for pairs in (same, sampled):
        gap = pairs.with_columns(gap=((pl.col("value") - pl.col("published")) / pl.col("standard_error")).abs())
        print(gap.group_by("model", maintain_order=True).agg(pl.len(), *((pl.col("gap") < x).sum().alias(f"under {x} se") for x in (0.01, 0.1, 1, 2))))  # fmt: skip
    out.mkdir(parents=True, exist_ok=True)
    (out / "activitysim.html").write_text(f'<div class="cg-figure">\n{_chart(same, sampled)}</div>\n', encoding="utf-8")


def _pairs(work: Path, models: dict[str, tuple[str, str]]) -> Pairs:
    """Every coefficient that both fitted. A weight of a size has another unit in each, so it is left out."""
    found = []
    with tarfile.open(work / "cache" / COMMIT) as tar:
        for model, (estimation, name) in models.items():
            file = tar.extractfile(f"{PUBLISHED}/{name}.csv")
            assert file is not None
            theirs = pl.read_csv(io.BytesIO(file.read())).select(coefficient="param_name", published="value")
            ours = pl.read_csv(work / f"project/runs/{estimation}/estimation/estimates.csv", infer_schema_length=None)
            ours = ours.filter(pl.col("model") == model, pl.col("status") == "fitted")
            columns = "model", "coefficient", "value", "standard_error"
            found.append(ours.select(columns).join(theirs, on="coefficient", maintain_order="left"))
    return pl.concat(found)


def _chart(same: Pairs, sampled: Pairs) -> str:
    """Two panels of points, ActivitySim's estimate across and ours up: on the dashed line they are equal."""
    size, top = 300, 72
    height = top + size + 48
    apart = _apart(same)
    panels = (
        (same.join(apart, on="coefficient", how="anti"), 60, (-3, 0, 3, 6, 9), "Cars and free parking", "The same rows for both"),
        (sampled, 500, (-0.8, -0.4, 0, 0.4, 0.8), "Where people go", "Ours: every zone, with its 95% range. Theirs: 30 draws"),
    )  # fmt: skip
    body, said = [], []
    for pairs, left, ticks, title, note in panels:
        least, most = ticks[0], ticks[-1]
        x, y = _axis(left, left + size, least, most), _axis(top + size, top, least, most)
        body.append(f'<text class="cg-title" x="{left - 40}" y="16">{title}</text>')
        body.append(f'<text class="cg-value" x="{left - 40}" y="38">{note}</text>')
        for t in ticks:
            shown = f"{t:g}".replace("-", "\N{MINUS SIGN}")
            body += [
                f'<line class="cg-grid" x1="{x(t):.1f}" y1="{top}" x2="{x(t):.1f}" y2="{top + size}"/>',
                f'<line class="cg-grid" x1="{left}" y1="{y(t):.1f}" x2="{left + size}" y2="{y(t):.1f}"/>',
                f'<text class="cg-tick" x="{x(t):.1f}" y="{top + size + 18}" text-anchor="middle">{shown}</text>',
                f'<text class="cg-tick" x="{left - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{shown}</text>',
            ]
        body += [
            f'<text class="cg-tick" x="{left + size / 2}" y="{top + size + 38}" text-anchor="middle">ActivitySim\'s estimate</text>',
            f'<text class="cg-tick" x="{left - 40}" y="{top - 10}">choicegraph\'s estimate</text>',
            f'<line class="cg-truth" x1="{left}" y1="{top + size}" x2="{left + size}" y2="{top}"/>',
        ]
        inside = pairs.filter(pl.col(c).is_between(least, most) for c in ("value", "published"))
        for _, _, value, error, published in inside.iter_rows() if pairs is sampled else ():
            low, high = (max(least, min(most, value + side * 1.96 * error)) for side in (-1, 1))
            body.append(f'<line class="cg-leader" x1="{x(published):.1f}" y1="{y(low):.1f}" x2="{x(published):.1f}" y2="{y(high):.1f}"/>')  # fmt: skip
        for _, name, value, error, published in inside.iter_rows():
            body.append(
                f'<circle class="cg-dot cg-s1" cx="{x(published):.1f}" cy="{y(value):.1f}" r="4">'
                f"<title>{escape(name)}: {value:.3f} here, {published:.3f} by ActivitySim, standard error {error:.3f}</title></circle>"
            )
        said.append(f"{title}: {inside.height} of {pairs.height} coefficients shown")
    label = (
        "ActivitySim's published estimates against choicegraph's, each near the line where they are equal. "
        + ". ".join(said)
    )
    head = f'<svg class="cg-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 {height}" role="img" aria-label="{escape(label)}">'
    print(label, f"; left out as they move with one that ran away: {apart['coefficient'].to_list()}", sep="")
    return "\n".join([head, *body, "</svg>"]) + "\n"


def _apart(same: Pairs) -> Pairs:
    """The coefficients of a number of cars for which a published one ran away, where the two do not agree: they move with it."""
    far = (pl.col("value") - pl.col("published")).abs() > pl.col("standard_error") / 10
    return same.filter(far)


def _axis(x0: float, x1: float, low: float, high: float):
    return lambda v: x0 + (x1 - x0) * (v - low) / (high - low)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
