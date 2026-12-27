"""The description of each release, .github/release-notes/X.Y.Z.md: hold it to one layout, and put it on GitHub.

    python scripts/release_notes.py check                # every file, or the versions named
    python scripts/release_notes.py draft 0.4.0 ...      # what .github/workflows/release-draft.yml runs

`draft` makes a draft release from the file, or brings the one there up to date. It never publishes: the maintainer does,
with the Publish button. For a release that is out it changes the description and nothing else.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / ".github" / "release-notes"
REPO = "asiripanich/choicegraph"
HIGHLIGHTS, FIXES, RESULTS, SPEED, PROBLEMS = SECTIONS = (
    "✨ Highlights",
    "🐛 Fixes",
    "⚠️ Results that can change",
    "⚡ Speed and memory",
    "🚧 Known problems",
)
FIRST = "0.1.0"  # has no release before it whose results could differ
MOST_HIGHLIGHTS = 6
LONGEST_SUMMARY = 200  # characters


def versions() -> list[str]:
    """The versions that have notes, oldest first."""
    found = [p.stem for p in NOTES.glob("*.md") if re.fullmatch(r"\d+\.\d+\.\d+", p.stem)]
    return sorted(found, key=lambda v: [int(n) for n in v.split(".")])


def problems(version: str, text: str) -> list[str]:
    """What keeps the notes of `version` from the layout of TEMPLATE.md, each in a sentence."""
    found = []
    lines = text.strip().splitlines()
    # GitHub shows every line break of a description, so a sentence wrapped as in this repo's other files looks broken
    for number, (above, line) in enumerate(zip(lines, lines[1:]), start=2):
        same_list = above.startswith("- ") and line.startswith("- ")
        same_table = above.startswith("|") and line.startswith("|")
        if above.strip() and line.strip() and not same_list and not same_table:
            found.append(
                f"line {number} goes on from the one above: write a paragraph or a bullet on one line, with an empty line after it"
            )

    changelog = f"[Full changelog](https://github.com/{REPO}/blob/v{version}/CHANGELOG.md)"
    *body, last = lines or [""]
    if not last.endswith(changelog):
        found.append(f"the last line must end with {changelog}")

    summary, *rest = re.split(r"^## ", "\n".join(body), flags=re.M)
    summary = summary.strip()
    if not summary.endswith(".") or "\n" in summary or ". " in summary or len(summary) > LONGEST_SUMMARY:
        found.append(
            f"start with one sentence of at most {LONGEST_SUMMARY} characters that says what the release gives"
        )

    sections = {}
    for part in rest:
        name, _, content = part.partition("\n")
        sections[name.strip()] = content.strip()
    names = [part.partition("\n")[0].strip() for part in rest]
    found += [f'"{name}" is not a section: use {", ".join(SECTIONS)}' for name in names if name not in SECTIONS]
    known = [name for name in names if name in SECTIONS]
    if known != [name for name in SECTIONS if name in known]:
        found.append(f"have each section once, in this order: {', '.join(SECTIONS)}")
    found += [f'"{name}" is empty: leave the section out' for name, content in sections.items() if not content]
    if HIGHLIGHTS not in sections and FIXES not in sections:
        found.append(f'have "{HIGHLIGHTS}" or "{FIXES}"')
    if RESULTS not in sections and version != FIRST:
        found.append(f'have "{RESULTS}", also when none can: say "None" and why')

    bullets = [line for line in sections.get(HIGHLIGHTS, "").splitlines() if line.startswith("- ")]
    if len(bullets) > MOST_HIGHLIGHTS:
        found.append(
            f"{len(bullets)} highlights are too many: keep {MOST_HIGHLIGHTS}, and leave the rest to What's new"
        )
    found += [
        f"a highlight starts with its name in bold and links to its guide: {b}"
        for b in bullets
        if not re.match(r"- \*\*.+\]\(https://", b)
    ]
    if SPEED in sections and "| --- |" not in sections[SPEED]:
        found.append(f'"{SPEED}" needs a table')

    for url in re.findall(r"\]\(([^)]*)\)", text):
        if not url.startswith("https://"):
            found.append(f"{url} must be a whole https:// address: GitHub shows the notes outside the repository")
        # the pages of /stable/ move with the next release, but for What's new, which keeps a page for each
        elif url.startswith("https://cg.amarin.dev/") and not url.startswith(
            (f"https://cg.amarin.dev/{version}/", "https://cg.amarin.dev/stable/whats-new/")
        ):
            found.append(f"{url} must be a page of https://cg.amarin.dev/{version}/")
    if "<!--" in text or "X.Y" in text:
        found.append("a comment or an X.Y of the template is left")
    return found


def read(version: str) -> str:
    """The notes of `version`; stops when there are none or they are not in the layout."""
    path = NOTES / f"{version}.md"
    if version not in versions():
        sys.exit(
            f"No {path.relative_to(ROOT).as_posix()}: copy TEMPLATE.md beside it. There are notes for {', '.join(versions())}."
        )
    text = path.read_text(encoding="utf-8")
    if found := problems(version, text):
        sys.exit("\n".join(f"{path.relative_to(ROOT).as_posix()}: {problem}" for problem in found))
    return text


def request(version: str, text: str, commit: str, releases: list[dict]) -> tuple[str, str, dict]:
    """The call to GitHub that puts the notes there: method, path and what it sends.

    `draft` is only ever sent as true, and only for a release that is not there yet: sent for one that is out, it would take
    it back, and false would publish it, which uploads to PyPI.
    """
    tag = f"v{version}"
    same = [release for release in releases if release["tag_name"] == tag]
    if not same:
        new = {"tag_name": tag, "target_commitish": commit, "name": tag, "body": text, "draft": True}
        return "POST", f"repos/{REPO}/releases", new
    # a draft moves to the commit that was tested; a release that is out stays where its tag is
    moved = {"target_commitish": commit} if same[0]["draft"] else {}
    return "PATCH", f"repos/{REPO}/releases/{same[0]['id']}", {"body": text} | moved


def github(path: str, method: str = "GET", data: dict | None = None):
    command = ["gh", "api", "-X", method, path] + (["--input", "-"] if data else [])
    done = subprocess.run(
        command, input=json.dumps(data) if data else None, stdout=subprocess.PIPE, encoding="utf-8", check=True
    )
    return json.loads(done.stdout)


def draft(version: str, text: str, commit: str) -> str:
    """Put the notes on GitHub and return the address of the release."""
    releases = github(f"repos/{REPO}/releases?per_page=100")
    if not any(r["tag_name"] == f"v{version}" and not r["draft"] for r in releases):
        ready_to_release(version, commit)
    method, path, data = request(version, text, commit, releases)
    return github(path, method, data)["html_url"]


def ready_to_release(version: str, commit: str) -> None:
    """Stop unless Publish would release `version` from `commit`, and every test passed on it."""
    ours = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    if ours != version:
        sys.exit(f"pyproject.toml has version {ours}, not {version}.")
    if any(ref["ref"] == f"refs/tags/v{version}" for ref in github(f"repos/{REPO}/git/matching-refs/tags/v{version}")):
        sys.exit(f"There is a tag v{version} already, and a release would be made from its commit, not from {commit}.")
    runs = github(f"repos/{REPO}/actions/workflows/tests.yml/runs?head_sha={commit}&branch=main&status=success")
    if not runs["total_count"]:
        sys.exit(
            f"The full tests have not passed on {commit}: start them with Actions > tests > Run workflow on main, and wait."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="hold the notes to the layout").add_argument("versions", nargs="*")
    commands.add_parser("draft", help="put the notes on GitHub, as a draft release").add_argument("versions", nargs="+")
    args = parser.parse_args()
    if args.command == "check":
        for version in args.versions or versions():
            read(version)
        print("The release notes follow the layout.")
    else:
        texts = {version: read(version) for version in args.versions}  # all are read before the first is sent
        for version, text in texts.items():
            print(draft(version, text, os.environ["GITHUB_SHA"]))


if __name__ == "__main__":
    main()
