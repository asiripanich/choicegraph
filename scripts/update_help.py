"""Write what the Help panel of the browser app shows, choicegraph/ui/static/help-topics.js, from docs/_help.yaml and the table
of the docs' videos (docs/_videos.py). An installed choicegraph has no docs, so the panel can't read either itself.

    python scripts/update_help.py          # write the file
    python scripts/update_help.py --check  # exit 1 if it is stale (tests/test_help.py runs this)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "docs"))

from _videos import VIDEOS

TOPICS = ROOT / "docs" / "_help.yaml"
OUT = ROOT / "choicegraph" / "ui" / "static" / "help-topics.js"
KEYS = {"at", "more", "name", "says", "video", "docs"}


def topics() -> list[dict]:
    """The topics as the panel reads them: `at` has every screen, the topic's own first, and `video` what plays it."""
    videos = {v.name: v for v in VIDEOS}
    out = []
    for topic in yaml.safe_load(TOPICS.read_text(encoding="utf-8")):
        if wrong := topic.keys() - KEYS:
            raise SystemExit(f"{TOPICS.name}: {topic.get('name')} has {', '.join(sorted(wrong))}, which no topic has")
        said = {"at": [topic["at"], *topic.get("more", [])], "name": topic["name"], "says": topic["says"]}
        if name := topic.get("video"):
            if name not in videos:
                raise SystemExit(f"{TOPICS.name}: {topic['name']} names the video {name}, which docs/_videos.py lacks")
            video = videos[name]
            said["video"] = {"name": name, "title": video.title, "length": video.length, "src": video.src}
        out.append({**said, "docs": topic["docs"]})
    return out


def text() -> str:
    lines = "".join(f"  {json.dumps(t, ensure_ascii=False)},\n" for t in topics())
    return f"// Written by scripts/update_help.py from docs/_help.yaml and docs/_videos.py: change those, and run it again.\nexport const TOPICS = [\n{lines}];\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only say whether the file is stale")
    new, old = text(), OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
    if parser.parse_args().check:
        if new != old:
            raise SystemExit(f"{OUT.relative_to(ROOT)} is stale: run python scripts/update_help.py")
        return
    OUT.write_text(new, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
