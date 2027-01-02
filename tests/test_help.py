"""What the Help panel of the app shows: docs/_help.yaml, joined with the table of the docs' videos."""

import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
TOPICS = yaml.safe_load((DOCS / "_help.yaml").read_text(encoding="utf-8"))


def sections(page: Path) -> set[str]:
    """The names that a link to a section of a page can have: those of its headings, and those that stand above them as (name)=."""
    text = re.sub(r"(?ms)^(`{3,}).*?^\1\s*$", "", page.read_text(encoding="utf-8"))
    headings = re.findall(r"(?m)^#{1,4} (.+)$", text)
    return {re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-") for h in headings} | set(
        re.findall(r"(?m)^\((.+)\)=$", text)
    )


def test_the_panel_has_what_the_docs_say() -> None:
    done = subprocess.run([sys.executable, ROOT / "scripts/update_help.py", "--check"], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_every_topic_leads_to_a_section_of_the_docs() -> None:
    lost = []
    for topic in TOPICS:
        page, _, section = topic["docs"].partition("#")
        file = DOCS / f"{page}.md"
        if not file.is_file() or (section and section not in sections(file)):
            lost.append(f"{topic['name']}: {topic['docs']}")
    assert not lost


def test_a_topic_is_three_short_lines_at_most() -> None:
    names = [topic["name"] for topic in TOPICS]
    assert len(names) == len(set(names)), "the panel tells topics apart by their names"
    assert not [t["name"] for t in TOPICS if not 1 <= len(t["says"]) <= 3 or max(map(len, t["says"])) > 120]


# videos of the app that are no topic: about the app in a web page, an AI chat, and Help itself
ELSEWHERE = {
    "in-your-browser",
    "brisbane-tab",
    "brisbane-all-zones",
    "agencies-tab",
    "roads-tab",
    "chat-map",
    "chat-who-gains",
    "calibrate-from-a-chat",
    "chat-survey-records",
    "help-on-every-screen",
}


def test_every_feature_with_a_video_has_a_topic() -> None:
    sys.path.insert(0, str(DOCS))
    from _videos import VIDEOS

    told = {topic.get("video") for topic in TOPICS} | {topic["docs"] for topic in TOPICS}
    left = [v.name for v in VIDEOS if v.group == "videos-app" and not {v.name, v.page + v.section} & told]
    assert set(left) == ELSEWHERE, "give the feature a topic in docs/_help.yaml"
