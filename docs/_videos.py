"""The videos of the docs: one table, from which conf.py makes each page's player and the list on videos.md.

The files are not in the repository, because a clone would then download them all. They are attached to a pull request on
GitHub, which gives each an address (https://github.com/user-attachments/assets/...); that address goes in the table.
The pictures shown before a video plays are in docs/_static/video/. A video without an address is left out of the docs.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from pathlib import Path

ASSETS = "https://github.com/user-attachments/assets/"


@dataclass(frozen=True)
class Video:
    name: str  # of the picture, and of the player: _generated/showcase/video-NAME.html
    title: str
    length: str
    page: str  # the page that plays it, without .md
    about: str
    recorded: str = "Recorded with the development version, December 2026"
    asset: str = ""  # the last part of its address

    @property
    def src(self) -> str:
        return ASSETS + self.asset


VIDEOS = (
    Video(
        "getting-started",
        "Getting started",
        "3:02",
        "quickstart",
        "Install it, run a model, read the results and try a change.",
        "Recorded with choicegraph 0.1.0",
    ),
    Video(
        "import",
        "Bring your ActivitySim model",
        "2:41",
        "import-activitysim",
        "One command converts a configs folder; then read the report, run it and check it.",
    ),
    Video(
        "scenarios",
        "Scenarios",
        "2:16",
        "scenarios",
        "Double the transit fares in a small file, compare with the base run, and see how sure the answer is.",
    ),
    Video(
        "read-a-model",
        "Read and change a model",
        "2:19",
        "models/spec",
        "Open the car ownership model, read one line of it, and change a few numbers.",
    ),
    Video(
        "explain",
        "Why did they choose that?",
        "2:10",
        "explain",
        "Ask why one person drove, what everyone who drove has in common, and what would have changed it.",
    ),
    Video(
        "whole-region",
        "A whole region, on one machine",
        "2:07",
        "workers-memory-chunks",
        "2.9 million households on 4 cores: say how much memory the run may use, look at the plan, and run.",
        "Recorded on a cloud machine with 4 cores and 16 GB, December 2026",
    ),
    Video(
        "loop",
        "Demand and roads in a loop",
        "1:53",
        "mtc-loop",
        "The models and the roads take turns until they agree.",
        "Recorded on a cloud machine with 4 cores, December 2026, so it takes longer there than in the figures on this page",
    ),
    Video(
        "own-step",
        "Write your own step",
        "1:48",
        "models/write-your-own-step",
        "A few lines of Python become a step of the run, and lint checks them.",
    ),
)


def build(out: Path) -> None:
    """Write video-NAME.html for each page, and videos.html, the list. A video that has no address gives an empty file."""
    cards = []
    for number, v in enumerate(VIDEOS, 1):
        up = "../" * v.page.count("/")  # from the page to the top of the site
        player = f"""<figure class="cg-video">
<video controls playsinline preload="metadata" width="1280" height="720" poster="{up}_static/video/{v.name}.jpg"
 src="{v.src}" aria-label="Video: {escape(v.title)}, {v.length}"></video>
<figcaption><strong>Video, {v.length}.</strong> {escape(v.about)} {escape(v.recorded)}; the voice is computer-generated,
and every sentence is also on screen. <a href="{up}videos.html">All videos</a></figcaption>
</figure>
"""
        (out / f"video-{v.name}.html").write_text(player if v.asset else "\n", encoding="utf-8")
        if v.asset:
            cards.append(f"""<a class="cg-video-card" href="{v.page}.html">
<img src="_static/video/{v.name}.jpg" alt="" width="1280" height="720" loading="lazy">
<strong>{number}. {escape(v.title)}</strong> <span>{v.length}</span>
<p>{escape(v.about)}</p></a>
""")
    grid = f'<div class="cg-video-grid">\n{"".join(cards)}</div>\n' if cards else "<p>No videos yet.</p>\n"
    (out / "videos.html").write_text(grid, encoding="utf-8")
