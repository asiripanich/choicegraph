"""The description of each release, .github/release-notes/X.Y.Z.md: hold it to one layout, and put it on GitHub.

    python scripts/release_notes.py check                # every file, or the versions named
    python scripts/release_notes.py draft                # what .github/workflows/release-draft.yml runs by itself
    python scripts/release_notes.py draft 0.4.0 ...      # the same, for the versions named

`draft` makes a draft release from the file, or brings the one there up to date, once every test passed on a commit of main with
that version. It never publishes: the maintainer does, with the Publish button. With no version it takes the one in pyproject.toml,
and does nothing when that is out or still waits for its tests. For a release that is out, named, it changes the description and
nothing else.
"""

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / ".github" / "release-notes"
REPO = "asiripanich/choicegraph"
HIGHLIGHTS, FIXES, RESULTS, SPEED, PROBLEMS, THANKS = SECTIONS = (
    "✨ Highlights",
    "🐛 Fixes",
    "⚠️ Results that can change",
    "⚡ Speed and memory",
    "🚧 Known problems",
    "🙏 Thanks",
)
FIRST = "0.1.0"  # has no release before it whose results could differ
MOST_HIGHLIGHTS = 6
LONGEST_SUMMARY = 200  # characters
WORKFLOWS = ("tests.yml", "browser.yml")  # what must have passed on the commit of a release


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

    # for the people other than the maintainer whose work the release holds
    found += [
        f"a line of thanks starts with the GitHub name in bold, as **@name**, and links to the pull request: {line}"
        for line in sections.get(THANKS, "").splitlines()
        if not re.match(rf"- \*\*@[\w-]+\*\*.+\]\(https://github\.com/{REPO}/pull/(\d+|N)\)", line)
    ]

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


def our_version(pyproject: str) -> str:
    return tomllib.loads(pyproject)["project"]["version"]


def git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=ROOT, stdout=subprocess.PIPE, encoding="utf-8", check=True).stdout


def is_tagged(version: str) -> bool:
    return any(
        ref["ref"] == f"refs/tags/v{version}" for ref in github(f"repos/{REPO}/git/matching-refs/tags/v{version}")
    )


def passed(workflow: str, commit: str) -> bool:
    """Whether `workflow` passed on `commit` as it runs on main: a pull request runs fewer systems and Pythons."""
    runs = github(f"repos/{REPO}/actions/workflows/{workflow}/runs?head_sha={commit}&branch=main&status=success")
    return any(run["event"] != "pull_request" for run in runs["workflow_runs"])


def tested_commit(version: str) -> str | None:
    """The newest commit of main with `version` on which every test passed. A push of only documentation starts no tests, so
    it is often not the last commit."""
    for commit in git("rev-list", "--first-parent", "HEAD").split():
        if our_version(git("show", f"{commit}:pyproject.toml")) != version:
            return None
        if all(passed(workflow, commit) for workflow in WORKFLOWS):
            return commit
    return None


def draft(version: str, text: str, commit: str) -> str:
    """Put the notes on GitHub and return the address of the release."""
    method, path, data = request(version, text, commit, github(f"repos/{REPO}/releases?per_page=100"))
    return github(path, method, data)["html_url"]


def draft_ours() -> str:
    """The draft of the version in pyproject.toml, when it is time for it: what was done, or why nothing was."""
    version = our_version((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    if is_tagged(version):
        return f"Nothing to do: {version} is out."
    commit = tested_commit(version)
    if commit is None:
        return f"No draft of {version} yet: no commit of main with that version has passed {' and '.join(WORKFLOWS)}."
    return f"{draft(version, read(version), commit)} is the draft of {version}, from {commit}. Read it, then press Publish."


def draft_named(version: str, text: str) -> str:
    """The draft of `version`, or the description of the release when it is out; stops when it can be neither."""
    if any(r["tag_name"] == f"v{version}" and not r["draft"] for r in github(f"repos/{REPO}/releases?per_page=100")):
        return draft(version, text, "")  # its commit stays: request() sends none
    ours = our_version((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    if ours != version:
        sys.exit(f"pyproject.toml has version {ours}, not {version}.")
    if is_tagged(version):
        sys.exit(f"There is a tag v{version} already, and a release would be made from its commit.")
    commit = tested_commit(version)
    if commit is None:
        sys.exit(
            f"No commit of main with version {version} has passed {' and '.join(WORKFLOWS)}: start them on main in Actions, and wait."
        )
    return draft(version, text, commit)


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="hold the notes to the layout").add_argument("versions", nargs="*")
    commands.add_parser("draft", help="put the notes on GitHub, as a draft release").add_argument("versions", nargs="*")
    args = parser.parse_args()
    if args.command == "check":
        for version in args.versions or versions():
            read(version)
        print("The release notes follow the layout.")
    elif not args.versions:
        print(draft_ours())
    else:
        texts = {version: read(version) for version in args.versions}  # all are read before the first is sent
        for version, text in texts.items():
            print(draft_named(version, text))


if __name__ == "__main__":
    main()
