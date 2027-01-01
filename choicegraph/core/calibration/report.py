"""report.html of a calibration: what moved, and how far each target row was and is from its target."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from .solve import reason_text

if TYPE_CHECKING:
    from .calibrate import Result

STYLE = """
body{font:14px/1.45 system-ui,sans-serif;margin:2rem auto;max-width:980px;padding:0 1rem;color:#1c2733}
h1{font-size:1.4rem;margin:0 0 .2rem} h2{font-size:1.05rem;margin:1.8rem 0 .5rem}
p.lead{margin:.2rem 0 1rem;color:#44525f}
table{border-collapse:collapse;font-size:13px} th,td{padding:.2rem .6rem;text-align:right;border-bottom:1px solid #e3e8ee}
th:first-child,td:first-child,td.t,th.t{text-align:left} th{color:#44525f;font-weight:600}
.ok{color:#1a7f4b} .off{color:#b4541a} .note{color:#44525f;font-size:13px}
svg text{font:12px system-ui,sans-serif;fill:#1c2733}
details{margin:.4rem 0} summary{cursor:pointer;color:#44525f}
"""


def number(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    if isinstance(v, bool):
        return "yes" if v else ""
    if isinstance(v, (int, np.integer)):
        return f"{v:,}"
    if isinstance(v, (float, np.floating)):
        return f"{v:.4g}"
    return html.escape(str(v))


def html_table(df: pl.DataFrame, text: tuple[str, ...] = ()) -> str:
    head = "".join(
        f'<th class="{"t" if c in text else ""}">{html.escape(c.replace("_", " "))}</th>' for c in df.columns
    )
    body = "".join(
        "<tr>"
        + "".join(f'<td class="{"t" if c in text else ""}">{number(v)}</td>' for c, v in zip(df.columns, row))
        + "</tr>"
        for row in df.iter_rows()
    )
    return f"<table><tr>{head}</tr>{body}</table>"


def _shown(targets: pl.DataFrame) -> pl.DataFrame:
    """targets.csv as the report's tables show it: the error in percent, and no column that says nothing here."""
    targets = targets.with_columns(
        error=pl.when(pl.col("error").is_not_null()).then(
            pl.format("{}%", (100 * pl.col("error").fill_null(0)).round(0).cast(pl.Int64))
        )
    )
    empty = [
        *(["error"] if targets["error"].is_null().all() else []),
        *(["asked"] if targets["asked"].equals(targets["tolerance"]) else []),
        *(["use"] if (targets["use"] == "yes").all() else []),
    ]
    return targets.drop(empty)


def _gaps(targets: pl.DataFrame) -> str:
    """Each target row on one line: its gap before (hollow) and after (filled), in tolerances, with the band a row is
    inside shaded."""
    rows = targets.with_columns(
        b=pl.col("gap_before") / pl.col("tolerance"), a=pl.col("gap_after") / pl.col("tolerance")
    )
    reach = max(2.0, float(np.nanmax(np.abs(rows.select("b", "a").to_numpy()))) * 1.05)
    left, width, line = 260, 560, 20
    height = 34 + line * rows.height
    x = lambda v: left + width * (v + reach) / (2 * reach)
    ends = {"count": left + width + 84, "n": left + width + 154} if "count" in rows.columns else {}
    if "n" in rows.columns and not ends:
        ends = {"n": left + width + 84}
    out = [
        f'<svg viewBox="0 0 {max(ends.values(), default=left + width + 84) + 6} {height}" width="100%" role="img" aria-label="gaps to target">'
    ]
    out.append(
        f'<rect x="{x(-1):.1f}" y="22" width="{x(1) - x(-1):.1f}" height="{line * rows.height}" fill="#e3f3ea"/>'
    )
    out.append(f'<line x1="{x(0):.1f}" x2="{x(0):.1f}" y1="22" y2="{height - 10}" stroke="#1a7f4b"/>')
    for tick, label, anchor in (
        (-reach, f"{reach:.3g} tolerances under", "start"),
        (0, "target", "middle"),
        (reach, f"{reach:.3g} tolerances over", "end"),
    ):
        out.append(f'<text x="{x(tick):.1f}" y="14" text-anchor="{anchor}">{label}</text>')
    out += [f'<text x="{end}" y="14" text-anchor="end">{name}</text>' for name, end in ends.items()]
    last = None
    for i, r in enumerate(rows.iter_rows(named=True)):
        y = 22 + line * i + line / 2
        name = r["row"] if r["summary"] == last else f"{r['summary']}: {r['row']}"
        last = r["summary"]
        out.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{html.escape(name[:40])}</text>')
        out.append(f'<line x1="{x(r["b"]):.1f}" x2="{x(r["a"]):.1f}" y1="{y}" y2="{y}" stroke="#9aa7b4"/>')
        out.append(f'<circle cx="{x(r["b"]):.1f}" cy="{y}" r="4" fill="#fff" stroke="#6b7a89"/>')
        colour = "#1a7f4b" if r["inside"] else "#b4541a"
        out.append(f'<circle cx="{x(r["a"]):.1f}" cy="{y}" r="4.5" fill="{colour}"/>')
        for column, end in ends.items():
            if r[column] is not None:
                out.append(f'<text x="{end}" y="{y + 4:.1f}" text-anchor="end">{r[column]:,.0f}</text>')
    out.append("</svg>")
    return "".join(out)


def page(
    result: "Result",
    shifts: pl.DataFrame,
    cells: pl.DataFrame,
    targets: pl.DataFrame,
    passes: pl.DataFrame,
    watched: dict[str, pl.DataFrame],
) -> str:
    cal = result.plan.cal
    if targets["n"].is_null().all():
        targets = targets.drop("count", "n")
    elif targets["count"].equals(targets["n"]):
        targets = targets.drop("count")
    targets = _shown(targets)
    only = targets.filter(~pl.col("objective")).drop("objective", "loss")
    targets = targets.filter(pl.col("objective")).drop("objective")
    if (targets["loss"] == "squared").all():
        targets = targets.drop("loss")
    inside, total = int(targets["inside"].sum()), targets.height
    warned = [*result.plan.warnings, *result.few]
    counted = [m.name for m in result.plan.matched if m.rerun]
    was = int((targets["gap_before"].abs() <= targets["tolerance"]).sum())
    kept = (
        f"The shifts are the project's scenario <code>{html.escape(cal.name)}</code>: run it, compare it, and "
        f"<code>choicegraph calibrate {html.escape(cal.name)} --accept</code> makes them the project's own."
        if result.scenario is not None
        else "No coefficient moved, so no scenario was written."
    )
    parts = [
        f"<!doctype html><meta charset='utf-8'><title>calibration {html.escape(cal.name)}</title><style>{STYLE}</style>",
        f"<h1>Calibration {html.escape(cal.name)}</h1>",
        f'<p class="lead">{html.escape(cal.description or "")}</p>',
        f'<p><b class="{"ok" if inside == total else "off"}">{inside} of {total} target rows inside their tolerance</b> '
        f"(before: {was}). Stopped after {len(result.passes)} passes: {html.escape(reason_text(result.reason))}. "
        f"Method: <code>{html.escape(cal.method.shown)}</code>. {kept}</p>",
        *(
            ["<h2>Few observations</h2><ul>" + "".join(f"<li>{html.escape(w)}</li>" for w in warned) + "</ul>"]
            if warned
            else []
        ),
        *(
            ["<h2>Barely held</h2><ul>" + "".join(f"<li>{html.escape(w)}</li>" for w in result.loose) + "</ul>"]
            if result.loose
            else []
        ),
        "<h2>Gaps to target, before and after</h2>",
        '<p class="note">Hollow: before. Filled: after (green inside the tolerance, orange outside). The values are '
        "what the models' probabilities give, so they carry no drawing noise; the run's drawn values are in "
        "<code>outputs/&lt;package&gt;/targets/</code>."
        + (f" Counted from each rerun instead, as drawn: {html.escape(', '.join(counted))}." if counted else "")
        + (" On the right, " if "n" in targets.columns else "")
        + ("<code>count</code>: the observations of the row; " if "count" in targets.columns else "")
        + ("<code>n</code>: all the observations behind the target." if "n" in targets.columns else "")
        + "</p>",
        _gaps(targets),
        "<details><summary>the numbers</summary>",
        html_table(targets, ("summary", "row")),
        "</details>",
        *(
            [
                "<h2>Reported, not calibrated</h2>",
                '<p class="note">Targets with <code>objective: false</code>, as the full runs drew them: before, the '
                "project as it was; after, the run saved. Also the rows whose file says not to use them, and those "
                "no choice could give.</p>",
                html_table(only, ("summary", "row")),
            ]
            if only.height
            else []
        ),
        "<h2>Shifts</h2>",
        '<p class="note"><code>could be off</code>: how far from its value the shift could be, the others following, '
        "before the targets came out one tolerance further off. One that could be off by a quarter or more of the way "
        "between its limits is barely held by them.</p>"
        if result.open is not None
        else "",
        html_table(shifts if result.open is not None else shifts.drop("could_be_off"), ("shift",)),
        f"<details><summary>the {cells.height} cells they move</summary>",
        html_table(cells, ("shift", "model", "file", "name", "index", "alt")),
        "</details>",
        "<h2>Passes</h2>",
        html_table(passes, ("note",)),
    ]
    if result.plan.notes:
        parts.append("<h2>Notes</h2><ul>" + "".join(f"<li>{html.escape(n)}</li>" for n in result.plan.notes) + "</ul>")
    for name, table in watched.items():
        parts.append(f"<h2>Watched: {html.escape(name)}</h2>")
        parts.append(html_table(table.head(60), tuple(c for c in table.columns if not table[c].dtype.is_numeric())))
    return "\n".join(parts)
