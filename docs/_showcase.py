"""What the docs show that the build makes itself: the output of commands that need no data,
and the diagrams in docs/_static/, ready to include.

conf.py calls `build()`. It writes into docs/_generated/showcase/:

    coefficients.txt                         `choicegraph coefficients` on one of the MTC example's specs
    colours.html, check-problems.txt          what each colour of a command's output means, and `choicegraph check` on a misspelt name
    video-*.html, videos.html, videos-app.html  the videos, from the table in docs/_videos.py
    readme-grid.html                          the grid of features of the README, drawn by docs/_readme_grid.py
    workflow.html, loop.html, run-flow.html, choice-log.html and the rest  the diagrams in docs/_static/, as figures

Output that needs a run of examples/mtc/loop-region (its data and a download, about ten minutes) is
kept in docs/mtc_loop_output/ and made again with docs/capture_mtc_loop.py. Pictures of numbers are drawn from the output
that a page shows, so the two agree: explain from the answers kept there (docs/_explain_figures.py), scenarios and
segments from docs/compare_output/ (docs/_compare_figures.py), studies from docs/study_output/ (docs/_study_figures.py), Python's
tables from docs/python_output/ (docs/_python_figures.py), the
fractional run from docs/fractional_output/ (docs/_fractional_figures.py), small surveys from
docs/calibration_output/ (docs/_calibration_figures.py), ActivitySim's models from
docs/activitysim_models_output/ (docs/_activitysim_models.py). The fit that docs/estimation.md
shows is in docs/estimation_output/, made with docs/capture_estimation.py and docs/capture_estimation_example.py.

A diagram takes its colours from CSS variables set in docs/_static/style.css, so it
follows furo's light and dark themes (docs/develop/workflow.md, "Figures"). A page takes one in with `{raw} html` and `:file:`,
which puts the SVG in the page itself.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import _activitysim_models  # these are beside this file, which conf.py has on the path
import _calibration_figures
import _compare_figures
import _explain_figures
import _fractional_figures
import _python_figures
import _readme_grid
import _study_figures
import _videos
from _coloured import coloured
from _svg import figure

SPEC = "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models/auto_ownership.yaml"

COLOURS = (  # style, an example, what it means
    ("good", "done in 60.8 s", "it worked"),
    ("bad", "2 problems", "it did not"),
    ("care", "note:", "look at this"),
    ("next", "runs/base", "what to type or open next"),
    ("more", "+0.8 pts", "more of it, or what speaks for it"),
    ("less", "-0.7 pts", "less of it, or what speaks against it"),
    ("taken", "WALK", "the option that was chosen"),
    ("other", "BIKE", "an option that was not"),
    ("chance", "0.462", "the random draw"),
    ("strong", "tour_mode_choice", "a name, or a result to look at first"),
    ("quiet", "0.17 GB  numpy", "what you can skip at first"),
)


def build(docs: Path, root: Path) -> None:
    out = docs / "_generated" / "showcase"
    out.mkdir(parents=True, exist_ok=True)
    argv = [sys.executable, "-m", "choicegraph", "coefficients", str(root / SPEC), "coef_asc"]
    done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    if done.returncode:
        raise RuntimeError(f"choicegraph coefficients failed:\n{done.stdout}")
    shown = "$ choicegraph coefficients " + SPEC + " coef_asc\n" + done.stdout.replace(f"{root}/", "")
    (out / "coefficients.txt").write_text(shown.rstrip() + "\n", encoding="utf-8")
    (out / "readme-grid.html").write_text(_readme_grid.for_docs(), encoding="utf-8")
    _colours(out, root)
    _explain_figures.draw(docs / "mtc_loop_output", docs / "explain_output", out)
    _compare_figures.draw(docs / "compare_output", out)
    _study_figures.draw(docs / "study_output", out)
    _python_figures.draw(docs / "python_output", out)
    _fractional_figures.draw(docs / "fractional_output", out)
    _calibration_figures.draw(docs / "calibration_output", out)
    _activitysim_models.draw(docs, out)
    _videos.build(out)
    _videos.check(docs)
    for diagram in (
        "workflow",
        "loop",
        "mtc-cycle",
        "run-flow",
        "model-step",
        "code-map",
        "every-core",
        "workers-blocks",
        "blocks-per-step",
        "checkpoint-blocks",
        "quickstart-steps",
        "dev-workflow",
        "ci-checks",
        "release-flow",
        "ext-register",
        "kernel-pipeline",
        "skims-flow",
        "skim-versions",
        "skims-list",
        "traffic-trips",
        "road-turns",
        "loop-blocks",
        "why-faster",
        "choice-log",
        "choice-draws",
        "micro-fractional",
        "file-lookup",
        "spec-to-choice",
        "cdap",
        "scenario-runs",
        "scenario-takes-steps",
        "scenario-tree",
        "turn-the-tree",
        "two-zone",
        "tour-trips",
        "asim-stages",
        "pass-start",
        "skim-again",
        "step-keep",
        "asim-import",
        "asim-shadow",
        "asim-parking",
        "parked-trip-ends",
        "telework",
        "park-and-ride",
        "park-and-ride-full",
        "asim-compare",
        "asim-compare-examples",
        "calibration-survey",
        "estimation-flow",
        "estimation-groups",
        "estimation-order",
        "estimation-turns",
        "estimation-together",
        "estimation-vehicles",
        "estimation-vehicle-use",
        "estimation-sample",
        "ui-flow",
        "ui-writes",
        "ui-which-value",
        "explain-questions",
        "segment-reach",
        "study-flow",
        "study-shapes",
    ):
        figure(out, diagram, (docs / "_static" / f"{diagram}.svg").read_text(encoding="utf-8"))


def _colours(out: Path, root: Path) -> None:
    """The colours of the command line, and what check says of a misspelt constant."""
    from choicegraph.core.reporting.colour import STYLES

    if {style for style, _, _ in COLOURS} != set(STYLES):
        raise RuntimeError("docs/_showcase.py: COLOURS does not explain every style of core/reporting/colour.py")
    ansi = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "magenta": "35", "cyan": "36"}
    rows = [
        f"\x1b[{';'.join(ansi[word] for word in STYLES[style].split())}m{shown}\x1b[0m{' ' * (20 - len(shown))}{means}"
        for style, shown, means in COLOURS
    ]
    (out / "colours.html").write_text(coloured("\n".join(rows)), encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "bay_area"
        models = project / "packages" / "activitysim" / "models"
        models.mkdir(parents=True)
        (project / "project.yaml").write_text("extends: activitysim/mtc\n", encoding="utf-8")
        spec = (root / SPEC).with_name("tour_mode_choice.yaml").read_text(encoding="utf-8")
        (models / "tour_mode_choice.yaml").write_text(spec.replace("costPerMile", "costPerMle", 1), encoding="utf-8")
        argv = [sys.executable, "-m", "choicegraph", "check"]
        env = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"}
        done = subprocess.run(
            argv, cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8"
        )
    if done.returncode != 1:
        raise RuntimeError(f"choicegraph check found nothing wrong:\n{done.stdout}")
    shown = "$ choicegraph check\n" + done.stdout.replace(f"{project}/", "")
    (out / "check-problems.txt").write_text(shown.rstrip() + "\n", encoding="utf-8")
