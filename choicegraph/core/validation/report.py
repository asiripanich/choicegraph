"""report.html of a validation: how many independent measures are inside their limits, one bar each, and their rows."""

from __future__ import annotations

import html
import math
from typing import TYPE_CHECKING

import polars as pl

from ..calibration.report import STYLE, html_table
from ..tables import road_counts
from .measure import CLOSE, ROAD_KIND

if TYPE_CHECKING:
    from ..validate import Validated
    from .measure import Compared

INSIDE, OUTSIDE = "#1a7f4b", "#b4541a"
PERIOD_COLOURS = ("#2f6db5", "#b4541a", "#1a7f4b", "#7a4fa3", "#8a6d1d", "#c0437a", "#27807f", "#5b6673")
REACH = 5.0  # the longest bar, in limits
GROUPS = (
    ("independent", "Independent", "Data that no calibration or estimation of the project used."),
    (
        "kept aside",
        "Homes kept aside",
        "Homes of the survey that calibration and estimation did not see. The tick on a bar is the rest of the survey, held "
        "against these homes: past the limit, the limit is tighter than the survey itself can tell.",
    ),
    (
        "used",
        "Used in calibration or estimation",
        "The model was moved towards these, so being inside says little. They are not counted above.",
    ),
)
CANNOT_SEE = (
    "What this cannot see: the same data in another file with other rows, or a model fitted outside choicegraph. "
    "Write <code>used: true</code> on such a measure."
)
_EXTRA = """
.bar{font-size:12px} .pill{font-size:12px;border-radius:9px;padding:0 .5rem;color:#fff}
.in{background:#1a7f4b} .out{background:#b4541a} .warn{color:#b4541a}
details>summary{color:#1c2733;font-weight:600}
"""


def page(out: "Validated") -> str:
    own = out.independent
    good = own and all(c.inside for c in own)
    parts = [
        "<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>validation of {html.escape(out.run)}</title><style>{STYLE}{_EXTRA}</style>",
        "<h1>Validation of the base model</h1>",
        f'<p class="lead">{html.escape(out.description or "")}</p>',
        f'<p><b class="{"ok" if good else "off"}">{html.escape(out.headline)}</b></p>',
        f'<p class="note">Saved run <code>{html.escape(out.run)}</code>'
        + (f", the mean of {out.seeds} seeds" if out.seeds > 1 else "")
        + ". No model ran and no coefficient moved.</p>",
        *(f'<p class="warn">Warning: {html.escape(w)}</p>' for w in out.warnings),
    ]
    for group, title, says in GROUPS:
        these = [c for c in out.compared if c.group == group]
        if these:
            parts += [f"<h2>{title}</h2>", f'<p class="note">{says}</p>', _bars(these)]
    if out.cannot:
        parts.append("<h2>Could not be compared</h2><ul>")
        parts += [f"<li><b>{html.escape(n)}</b>: {html.escape(why)}</li>" for n, why in out.cannot]
        parts.append("</ul>")
    if out.compared:
        parts.append("<h2>Each measure</h2>")
        parts += [_measure(c) for c in out.compared]
    parts.append(f'<p class="note">{CANNOT_SEE}</p>')
    return "\n".join(parts)


def _bars(compared: list["Compared"]) -> str:
    """One bar per measure: how far its worst row is from the limit, in limits. The line is at 1."""
    finite = [c.ratio for c in compared if math.isfinite(c.ratio)]
    reach = min(REACH, max([2.0, *(r * 1.05 for r in finite)]))
    left, width, line = 220, 560, 24
    height = 26 + line * len(compared)
    x = lambda v: left + width * min(v, reach) / reach
    out = [
        f'<svg class="bar" viewBox="0 0 {left + width + 110} {height}" width="100%" role="img" '
        f'aria-label="gap of each measure in limits">'
    ]
    out.append(f'<rect x="{left}" y="20" width="{x(1) - left:.1f}" height="{height - 24}" fill="#e3f3ea"/>')
    out.append(f'<line x1="{x(1):.1f}" x2="{x(1):.1f}" y1="18" y2="{height - 4}" stroke="{INSIDE}"/>')
    out.append(f'<text x="{x(1):.1f}" y="13" text-anchor="middle">limit</text>')
    for i, c in enumerate(compared):
        y = 22 + line * i
        name = html.escape(c.measure.name)
        colour = INSIDE if c.inside else OUTSIDE
        out.append(f'<a href="#m-{name}"><text x="{left - 8}" y="{y + 13}" text-anchor="end">{name}</text></a>')
        out.append(f'<rect x="{left}" y="{y + 3}" width="{x(c.ratio) - left:.1f}" height="14" fill="{colour}"/>')
        said = "no value" if math.isinf(c.ratio) else f"{c.ratio:.2f} × limit"
        if c.apart is not None and math.isfinite(c.apart):
            at = x(c.apart)
            out.append(
                f'<line x1="{at:.1f}" x2="{at:.1f}" y1="{y}" y2="{y + 20}" stroke="currentColor" stroke-width="2">'
                f"<title>the rest of the survey: {c.apart:.2f} × limit</title></line>"
            )
        end = max(x(c.ratio), x(c.apart) if c.apart is not None and math.isfinite(c.apart) else 0)
        out.append(f'<text x="{end + 6:.1f}" y="{y + 14}">{said}</text>')
    out.append("</svg>")
    return "".join(out)


def _measure(c: "Compared") -> str:
    name = html.escape(c.measure.name)
    pill = '<span class="pill in">inside</span>' if c.inside else '<span class="pill out">outside</span>'
    rows_said = f"{c.rows_used} rows" if c.rows_inside is None else f"{c.rows_inside} of {c.rows_used} rows inside"
    parts = [
        f'<details id="m-{name}"{"" if c.inside else " open"}><summary>{name} {pill} '
        f'<span class="note">{rows_said}</span></summary>',
        f'<p class="note">Limit: {html.escape(c.limit)}.'
        + (f" RMSE is {c.rmse:.0%} of the mean count." if c.rmse is not None and math.isfinite(c.rmse) else "")
        + f" Source: {html.escape(c.source)}.</p>",
    ]
    if c.apart is not None and math.isfinite(c.apart):
        parts.append(
            f'<p class="note">The rest of the survey, held against the homes kept aside, is {c.apart:.2f} × the limit.'
            + (" So this limit is tighter than the survey itself can tell.</p>" if c.apart > 1 + CLOSE else "</p>")
        )
    if c.why_used:
        parts.append(f'<p class="warn">Used: {html.escape("; ".join(c.why_used))}.</p>')
    if c.pairs is not None:
        parts.append(_dots(c))
        parts += _sums(c.pairs, road_counts.PERIOD, "By period")
        parts += _sums(c.pairs, ROAD_KIND, "By road kind")
    parts += ["<p class='note'>Rows, the furthest first</p>", html_table(_shown(c), ("row", "note", "inside"))]
    parts.append("</details>")
    return "".join(parts)


def _shown(c: "Compared") -> pl.DataFrame:
    """The rows as the page shows them: the worst first, and no column that says nothing here."""
    rows = c.rows.sort("ratio", descending=True, nulls_last=True)
    error = pl.when(pl.col("error").is_not_null()).then(pl.format("{}%", (100 * pl.col("error")).round(0)))
    inside = pl.when(~pl.col("use")).then(pl.lit("not used")).when(pl.col("inside")).then(pl.lit("yes"))
    inside = inside.when(pl.col("inside").not_()).then(pl.lit("no"))
    rows = rows.select(
        "row",
        "model",
        "observed",
        "gap",
        pl.col("rest").alias("rest_of_survey"),
        pl.col("tolerance").alias("limit"),
        pl.col("geh").alias("GEH"),
        inside.alias("inside"),
        error.alias("sampling_error"),
        pl.col("noise").alias("drawing_noise"),
        "note",
    )
    empty = [n for n in rows.columns if n not in ("row", "model", "observed") and rows[n].null_count() == rows.height]
    return rows.drop(empty).head(500)


def _sums(pairs: pl.DataFrame, by: str, title: str) -> list[str]:
    """Counts added up by period or road kind: how many, what was counted and what the model puts there."""
    if pairs[by].null_count() == pairs.height:
        return []
    table = (
        pairs.with_columns(pl.col(by).fill_null("(not said)"))
        .group_by(by, maintain_order=True)
        .agg(
            counts=pl.len(),
            observed=pl.col("observed").sum(),
            model=pl.col("model").sum(),
            rmse=((pl.col("model") - pl.col("observed")) ** 2).mean().sqrt() / pl.col("observed").mean(),
        )
        .with_columns(
            difference=pl.format("{}%", (100 * (pl.col("model") / pl.col("observed") - 1)).round(1)),
            rmse=pl.format("{}%", (100 * pl.col("rmse")).round(0)),
        )
        .sort(by)
        .select(pl.col(by).alias(by.replace("_", " ")), "counts", "observed", "model", "difference", "rmse")
    )
    return [f"<p class='note'>{title}</p>", html_table(table, (by.replace("_", " "),))]


def _dots(c: "Compared") -> str:
    """Model against observed, a dot for each row, with the line where they are equal."""
    rows = c.rows.filter(pl.col("use") & pl.col("model").is_not_null())
    if not rows.height:
        return ""
    top = float(max(rows["model"].to_numpy().max(), rows["observed"].to_numpy().max())) * 1.05 or 1.0
    size, pad = 320, 46
    x = lambda v: pad + (size - pad - 8) * v / top
    y = lambda v: size - pad - (size - pad - 8) * v / top
    period = road_counts.PERIOD if road_counts.PERIOD in c.keys else None
    periods = sorted({str(p) for p in rows[period].to_list()}) if period else []
    colour = {p: PERIOD_COLOURS[i % len(PERIOD_COLOURS)] for i, p in enumerate(periods)}
    out = [
        f'<svg viewBox="0 0 {size + 90} {size}" width="min(100%, 420px)" role="img" '
        f'aria-label="model against observed">'
        f'<line x1="{x(0):.0f}" y1="{y(0):.0f}" x2="{x(top):.0f}" y2="{y(0):.0f}" stroke="#9aa7b4"/>'
        f'<line x1="{x(0):.0f}" y1="{y(0):.0f}" x2="{x(0):.0f}" y2="{y(top):.0f}" stroke="#9aa7b4"/>'
        f'<line x1="{x(0):.0f}" y1="{y(0):.0f}" x2="{x(top):.0f}" y2="{y(top):.0f}" stroke="{INSIDE}" '
        f'stroke-dasharray="4 3"/>'
        f'<text x="{x(top / 2):.0f}" y="{size - 8}" text-anchor="middle">observed</text>'
        f'<text x="{x(0):.0f}" y="{size - 26}">0</text>'
        f'<text x="{x(top):.0f}" y="{size - 26}" text-anchor="end">{top:,.0f}</text>'
        f'<text x="12" y="{y(top / 2):.0f}" transform="rotate(-90 12 {y(top / 2):.0f})" '
        f'text-anchor="middle">model</text>'
    ]
    for r in rows.iter_rows(named=True):
        fill = colour.get(str(r[period]), "#2f6db5") if period else "#2f6db5"
        out.append(
            f'<circle cx="{x(r["observed"]):.1f}" cy="{y(r["model"]):.1f}" r="3.5" fill="{fill}" fill-opacity="0.75">'
            f"<title>{html.escape(r['row'])}: model {r['model']:,.0f}, observed {r['observed']:,.0f}</title></circle>"
        )
    for i, p in enumerate(periods):
        out.append(f'<circle cx="{size + 12}" cy="{18 + 18 * i}" r="4" fill="{colour[p]}"/>')
        out.append(f'<text x="{size + 22}" y="{22 + 18 * i}">{html.escape(p)}</text>')
    out.append("</svg>")
    return "".join(out)
