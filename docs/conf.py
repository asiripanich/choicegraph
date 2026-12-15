"""Sphinx configuration for the choicegraph documentation.

Build locally with:

    uv sync --group docs
    uv run sphinx-build -W --keep-going -b html docs docs/_build/html
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

DOCS = Path(__file__).parent
ROOT = DOCS.parent

project = "choicegraph"
author = "choicegraph contributors"
copyright = "2026, choicegraph contributors"

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx_copybutton",
]

source_suffix = {".md": "markdown"}
root_doc = "index"
# docs/choicegraph.md is the older design log kept for reference in the repository,
# not part of the site.
exclude_patterns = ["_build", "_generated", "choicegraph.md", "plans"]  # plans: working notes, read on GitHub

myst_enable_extensions = ["colon_fence", "deflist", "fieldlist"]
myst_heading_anchors = 3

autodoc_member_order = "bysource"
autodoc_typehints = "description"
autodoc_default_options = {"members": True}
smartquotes = False  # keep -- in option names as typed
napoleon_google_docstring = True
napoleon_numpy_docstring = True

html_theme = "furo"
html_title = "choicegraph"
html_extra_path = ["_generated"]  # the graph pages drawn below, served at /graphs/...
html_static_path = ["_static"]
html_css_files = ["showcase.css"]  # inks for the charts and diagrams drawn into the pages
html_theme_options = {
    "source_repository": "https://github.com/asiripanich/choicegraph/",
    "source_branch": "main",
    "source_directory": "docs/",
}
copybutton_prompt_text = r"\$ "
copybutton_prompt_is_regexp = True


def _draw_graphs() -> None:
    """Draw the example projects with the choicegraph command, so the pictures in the
    docs always match the code that builds them."""
    out = DOCS / "_generated" / "graphs"
    out.mkdir(parents=True, exist_ok=True)
    jobs = [
        ("travel_loop", [], "travel-loop.svg"),
        ("travel_loop", [], "travel-loop.html"),
        ("urban", [], "urban.svg"),
        ("urban", [], "urban.html"),
        ("urban", ["--packages", "travel"], "travel.svg"),
        ("urban", ["--io"], "urban-io.svg"),
    ]
    for project_name, extra, name in jobs:
        folder = str(ROOT / "examples" / project_name)
        cmd = [sys.executable, "-m", "choicegraph", "graph", folder, *extra, "-o", str(out / name)]
        subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True, text=True)


_draw_graphs()

# Command output and charts from runs of the examples: docs/_showcase.py.
sys.path.insert(0, str(DOCS))
import _showcase  # noqa: E402  (after the path it is found on)

_showcase.build(DOCS, ROOT)
