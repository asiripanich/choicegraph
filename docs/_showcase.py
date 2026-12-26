"""What the docs show that the build makes itself: the output of commands that need no data,
and the diagrams in docs/_static/, ready to include.

conf.py calls `build()`. It writes into docs/_generated/showcase/:

    coefficients.txt                         `choicegraph coefficients` on one of the MTC example's specs
    video-*.html, videos.html, videos-app.html  the videos, from the table in docs/_videos.py
    workflow.html, loop.html, run-flow.html, choice-log.html and the rest  the diagrams in docs/_static/, as figures

Output that needs a run of examples/mtc_region (its data and a download, about ten minutes) is
kept in docs/mtc_loop_output/ and made again with docs/capture_mtc_loop.py. Pictures of numbers are drawn from the output
that a page shows, so the two agree: explain from the answers kept there (docs/_explain_figures.py), scenarios and
segments from docs/compare_output/ (docs/_compare_figures.py), studies from docs/study_output/ (docs/_study_figures.py), small surveys from
docs/calibration_output/ (docs/_calibration_figures.py). The fit that docs/estimation.md
shows is in docs/estimation_output/, made with docs/capture_estimation.py and docs/capture_estimation_example.py.

A diagram takes its colours from CSS variables set in docs/_static/showcase.css, so it
follows furo's light and dark themes. A page takes one in with `{raw} html` and `:file:`,
which puts the SVG in the page itself.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import _calibration_figures  # these are beside this file, which conf.py has on the path
import _compare_figures
import _explain_figures
import _study_figures
import _videos
from _svg import figure

SPEC = "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models/auto_ownership.yaml"


def build(docs: Path, root: Path) -> None:
    out = docs / "_generated" / "showcase"
    out.mkdir(parents=True, exist_ok=True)
    argv = [sys.executable, "-m", "choicegraph", "coefficients", str(root / SPEC), "coef_asc"]
    done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    if done.returncode:
        raise RuntimeError(f"choicegraph coefficients failed:\n{done.stdout}")
    shown = "$ choicegraph coefficients " + SPEC + " coef_asc\n" + done.stdout.replace(f"{root}/", "")
    (out / "coefficients.txt").write_text(shown.rstrip() + "\n", encoding="utf-8")
    _explain_figures.draw(docs / "mtc_loop_output", out)
    _compare_figures.draw(docs / "compare_output", out)
    _study_figures.draw(docs / "study_output", out)
    _calibration_figures.draw(docs / "calibration_output", out)
    _videos.build(out)
    for diagram in (
        "workflow",
        "loop",
        "mtc-cycle",
        "run-flow",
        "model-step",
        "code-map",
        "workers-blocks",
        "quickstart-steps",
        "dev-workflow",
        "ci-checks",
        "ext-register",
        "kernel-pipeline",
        "skims-flow",
        "skim-versions",
        "skims-list",
        "traffic-trips",
        "workers-run",
        "loop-blocks",
        "why-faster",
        "choice-log",
        "choice-draws",
        "micro-fractional",
        "file-lookup",
        "spec-to-choice",
        "cdap",
        "scenario-runs",
        "two-zone",
        "tour-trips",
        "asim-stages",
        "pass-start",
        "skim-again",
        "step-keep",
        "loop-before-after",
        "asim-import",
        "asim-shadow",
        "telework",
        "asim-compare",
        "asim-compare-examples",
        "estimation-flow",
        "estimation-groups",
        "estimation-order",
        "estimation-turns",
        "estimation-together",
        "estimation-sample",
        "ui-flow",
        "ui-writes",
        "explain-questions",
        "segment-reach",
        "study-flow",
        "study-shapes",
    ):
        figure(out, diagram, (docs / "_static" / f"{diagram}.svg").read_text(encoding="utf-8"))
