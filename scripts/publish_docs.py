"""Put a built docs site into a checkout of the gh-pages branch, one folder per version.

    python scripts/publish_docs.py SITE PAGES NAME [--stable]

SITE is the built html folder, PAGES the gh-pages checkout, NAME the folder to
fill ("dev" or a release such as "0.1.0"). --stable also copies the site to
"stable". Then versions.json (read by the version picker in every page) and the
root redirect are rewritten.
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
    names = [n for n in ("stable", "dev") if (args.pages / n).is_dir()] + releases
    latest = "stable" if "stable" in names else "dev"
    versions = [{"name": n, "label": f"{n} (latest release)" if n == "stable" else n} for n in names]
    (args.pages / "versions.json").write_text(json.dumps(versions, indent=1) + "\n", encoding="utf-8")
    (args.pages / "index.html").write_text(
        f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={latest}/">'
        f'<a href="{latest}/">choicegraph documentation</a>\n',
        encoding="utf-8",
    )
    (args.pages / ".nojekyll").write_text("", encoding="utf-8")
    cname = Path(__file__).resolve().parents[1] / "docs" / "_extra" / "CNAME"
    if cname.exists():
        shutil.copy(cname, args.pages / "CNAME")


if __name__ == "__main__":
    main()
