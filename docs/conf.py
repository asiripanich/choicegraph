"""Sphinx configuration for the choicegraph documentation.

Build locally, on Python 3.13 or later, with:

    uv sync --group docs
    uv run sphinx-build -W --keep-going -b html docs docs/_build/html
"""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

from choicegraph import running_version

DOCS = Path(__file__).parent
ROOT = DOCS.parent

project = "choicegraph"
release = version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
    "version"
]  # the package's own
author = "Amarin"
copyright = "2026, Amarin"

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx_copybutton",
]

source_suffix = {".md": "markdown"}
root_doc = "index"
exclude_patterns = ["_build", "_generated", "bay_area_output", "whats-new/next-*"]  # the last two are parts of a page

myst_enable_extensions = ["colon_fence", "deflist", "fieldlist", "dollarmath", "amsmath"]
myst_heading_anchors = 4

autodoc_member_order = "bysource"
autodoc_typehints = "description"
autodoc_default_options = {"members": True}
smartquotes = False  # keep -- in option names as typed
napoleon_google_docstring = True
napoleon_numpy_docstring = True

html_theme = "furo"
pygments_style = pygments_dark_style = "_highlight.Plain"  # the colours are in _static/style.css
_commit = (
    running_version.commit()
)  # None for a release; else the docs say dev and the commit, not the last release's number
html_title = f"choicegraph {'dev' if _commit else release}"
html_context = {"commit": _commit}
html_extra_path = ["_generated", "_extra"]  # the graph pages drawn below, served at /graphs/...; _extra holds CNAME
html_baseurl = os.environ.get(
    "DOCS_BASEURL", "https://cg.amarin.dev/stable/"
)  # the site's own address, for canonical links; each version sets its own
html_static_path = ["_static"]
templates_path = ["_templates"]
html_sidebars = {  # furo's own list, with the version under the logo
    "**": [
        "sidebar/scroll-start.html",
        "sidebar/brand.html",
        "version.html",
        "sidebar/search.html",
        "sidebar/navigation.html",
        "sidebar/ethical-ads.html",
        "sidebar/scroll-end.html",
    ]
}
html_js_files = ["versions.js"]  # the version picker
html_css_files = ["style.css", "showcase.css"]  # the letters and colours, and the parts of a figure that use them
html_favicon = "_static/logo/mark-light.svg"
html_theme_options = {
    "light_logo": "logo/choicegraph-light.svg",
    "dark_logo": "logo/choicegraph-dark.svg",
    "sidebar_hide_name": True,  # the logo already spells the name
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
    folder = str(ROOT / "examples" / "mtc" / "loop")
    for command, name in {"graph": "mtc-loop.html", "tables": "mtc-loop-tables.html"}.items():
        cmd = [sys.executable, "-m", "choicegraph", command, folder, "-o", str(out / name)]
        subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True, encoding="utf-8")


_draw_graphs()

# Command output and charts from runs of the examples: docs/_showcase.py.
sys.path.insert(0, str(DOCS))
import _highlight  # these are found on the path set above
import _showcase
import _svg
import _videos

_showcase.build(DOCS, ROOT)

sys.path.insert(0, str(ROOT / "scripts"))
import changes  # what is not released yet, one file per pull request

_UNRELEASED = ("whats-new/index", "whats-new/next", "whats-new/changelog")
if not changes.feature_files():
    exclude_patterns.append("whats-new/next.md")


def _unreleased(app, docname, source):
    if docname in _UNRELEASED:
        source[0] = changes.into_docs(docname, source[0])


def setup(app):
    """Called by Sphinx: how code is coloured, the videos of "What's new", and the SVG pictures of a page put into the page, where its colours reach them."""
    _highlight.setup(app)
    _videos.setup(app)
    app.connect("source-read", _unreleased)
    app.connect(
        "env-get-outdated", lambda app, env, added, changed, removed: [d for d in _UNRELEASED if d in env.found_docs]
    )
    app.connect("doctree-resolved", _svg.inline)
