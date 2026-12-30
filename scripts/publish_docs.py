"""Put a built docs site into a checkout of the gh-pages branch, one folder per version.

    python scripts/publish_docs.py SITE PAGES NAME [--stable]

SITE is the built html folder, PAGES the gh-pages checkout, NAME the folder to
fill ("dev" or a release such as "0.1.0"). --stable also copies the site to
"stable". Then versions.json (read by the version picker in every page, and by
the app in a tab) and the root redirect are rewritten. The site's address opens dev until 1.0 is released,
and stable from then on.

app/index.html is the short address of the app in a tab (cg.amarin.dev/app). It forwards to the page of the version that
the site opens, or of the first one that has the app, with the address's query and # part.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path


def _replace(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def _release_key(name: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", name))


def _forward_to_app(pages: Path, versions: list[dict]) -> None:
    name = next((v["name"] for v in versions if v.get("app")), None)  # the one the site opens stands first
    if name is None:
        return
    url = f"../{name}/in-your-browser/index.html"
    (pages / "app").mkdir(exist_ok=True)
    (pages / "app" / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>choicegraph</title>'
        f'<script>location.replace("{url}" + location.search + location.hash)</script>'
        f'<noscript><meta http-equiv="refresh" content="0; url={url}"></noscript>'
        f'<a href="{url}">Open choicegraph in your browser</a>\n',
        encoding="utf-8",
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("site", type=Path)
    ap.add_argument("pages", type=Path)
    ap.add_argument("name")
    ap.add_argument("--stable", action="store_true")
    args = ap.parse_args()

    _replace(args.site, args.pages / args.name)
    if args.stable:
        _replace(args.site, args.pages / "stable")

    releases = sorted(
        (p.name for p in args.pages.iterdir() if p.is_dir() and re.fullmatch(r"\d+(\.\d+)*", p.name)),
        key=_release_key,
        reverse=True,
    )
    first = ("stable", "dev") if releases and _release_key(releases[0]) >= (1,) else ("dev", "stable")
    names = [n for n in first if (args.pages / n).is_dir()] + releases
    opens = names[0]
    labels = {"stable": "stable (latest release)", "dev": "dev (not yet released)"}
    versions = [{"name": n, "label": labels.get(n, n)} for n in names]
    for version in versions:  # the page that runs the app in a tab offers those that have that page
        if (args.pages / version["name"] / "in-your-browser" / "tab.json").is_file():
            version["app"] = True
    (args.pages / "versions.json").write_text(json.dumps(versions, indent=1) + "\n", encoding="utf-8")
    (args.pages / "index.html").write_text(
        f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={opens}/">'
        f'<a href="{opens}/">choicegraph documentation</a>\n',
        encoding="utf-8",
    )
    _forward_to_app(args.pages, versions)
    (args.pages / ".nojekyll").write_text("", encoding="utf-8")
    cname = Path(__file__).resolve().parents[1] / "docs" / "_extra" / "CNAME"
    if cname.exists():
        shutil.copy(cname, args.pages / "CNAME")


if __name__ == "__main__":
    main()
