"""Put the links of a pull request's preview at the end of its description, or bring the ones there up to date.

    python scripts/preview_link.py PULL.json FILES.json SITE URL COMMIT

PULL.json is GitHub's answer for the pull request and FILES.json the one for its files. SITE is the built pages that URL
serves. It prints what to send back to GitHub: the new description, as JSON. preview.yml runs it.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

START, END = "<!-- preview -->", "<!-- /preview -->"
SHOWN = 10  # changed pages that get a link of their own


def changed_pages(files: list[dict], site: Path) -> list[str]:
    """The built pages of the docs pages that the pull request adds or changes."""
    pages = []
    for it in files:
        name = it["filename"]
        if it["status"] != "removed" and re.fullmatch(r"docs/[\w./-]+\.md", name):
            page = name.removeprefix("docs/").removesuffix(".md") + ".html"
            if (site / page).is_file():  # not so for a file that is only a part of a page
                pages.append(page)
    return pages


def with_preview(body: str, url: str, commit: str, pages: list[str]) -> str:
    lines = [f"**Preview** of {commit[:7]}: [docs]({url}/) · [app in the browser]({url}/in-your-browser/)"]
    if pages:
        links = " · ".join(f"[{page.removesuffix('.html')}]({url}/{page})" for page in pages[:SHOWN])
        more = f" and {len(pages) - SHOWN} more" if len(pages) > SHOWN else ""
        lines.append(f"Changed pages: {links}{more}")
    block = "\n\n".join([START, *lines, END])
    there = re.compile(f"{START}.*?{END}", re.DOTALL)
    if there.search(body):
        return there.sub(lambda _: block, body, count=1)
    return f"{body.rstrip()}\n\n{block}".lstrip()


def main(pull: str, files: str, site: str, url: str, commit: str) -> None:
    body = json.loads(Path(pull).read_text(encoding="utf-8"))["body"] or ""
    pages = changed_pages(json.loads(Path(files).read_text(encoding="utf-8")), Path(site))
    print(json.dumps({"body": with_preview(body, url.rstrip("/"), commit, pages)}))


if __name__ == "__main__":
    main(*sys.argv[1:])
