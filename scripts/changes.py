"""What changed since the last release: one small file per pull request, so that two of them never change the same lines.

    python scripts/changes.py show              # the changelog of the next release, as it stands
    python scripts/changes.py release 0.9.0     # move it into CHANGELOG.md and docs/whats-new/0.9.md, and delete the files

changes/README.md says what such a file looks like. docs/conf.py shows them all in the docs of main. Reading them needs
only the standard library.
"""

import argparse
import datetime
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIRST, LAST = "Results that change", "Repairs"  # the other sections stand between them, by name
NAME = re.compile(r"(next-)?[a-z0-9]+(-[a-z0-9]+)*\.md")


def change_files(root: Path = ROOT) -> list[Path]:
    return sorted(p for p in (root / "changes").glob("*.md") if p.name != "README.md")


def feature_files(root: Path = ROOT) -> list[Path]:
    """The sections of What's new for the next release, one file each."""
    return sorted((root / "docs" / "whats-new").glob("next-*.md"))


def sections(text: str) -> dict[str, str]:
    """What stands under each `### ` heading."""
    found: dict[str, str] = {}
    for part in re.split(r"^### ", text, flags=re.M)[1:]:
        name, _, content = part.partition("\n")
        found[name.strip()] = "\n".join(filter(None, (found.get(name.strip()), content.strip("\n"))))
    return found


def problems(path: Path) -> list[str]:
    """What keeps a file from being joined with the others, each in a sentence."""
    text = path.read_text(encoding="utf-8")
    found = [] if NAME.fullmatch(path.name) else ["name it in small letters, digits and hyphens"]
    if path.name.startswith("next-"):
        if not re.match(r"## \S", text) or re.search(r"^# ", re.sub(r"^```.*?^```", "", text, flags=re.M | re.S), re.M):
            found.append("start with the feature's own `## Heading`, and have no `# Title`")
        return found
    if not re.match(r"### \S", text) or re.search(r"^##? ", text, flags=re.M):
        found.append("start with a section such as `### The app`, and have no larger heading")
    found += [
        f'"{name}" must be a list: start it with "- "'
        for name, content in sections(text).items()
        if not content.startswith("- ")
    ]
    return found


def changelog(root: Path = ROOT) -> str:
    """Every change file as one text, each section once."""
    joined: dict[str, list[str]] = {}
    for path in change_files(root):
        for name, content in sections(path.read_text(encoding="utf-8")).items():
            joined.setdefault(name, []).append(content)
    order = sorted(joined, key=lambda name: (name != FIRST, name == LAST, name.lower()))
    return "\n\n".join(f"### {name}\n\n" + "\n".join(joined[name]) for name in order)


def features(root: Path = ROOT) -> str:
    return "\n\n".join(path.read_text(encoding="utf-8").strip() for path in feature_files(root))


def release(version: str, date: str, root: Path = ROOT) -> str:
    """Move every file into the changelog and the release's page of What's new; what is left to do by hand."""
    files, pages = change_files(root), feature_files(root)
    if wrong := [f"{path.name}: {problem}" for path in files + pages for problem in problems(path)]:
        sys.exit("\n".join(wrong))
    if not files:
        sys.exit("There is no file in changes/, so nothing to release.")
    log = root / "CHANGELOG.md"
    text = log.read_text(encoding="utf-8")
    if f"## {version} (" in text:
        sys.exit(f"CHANGELOG.md has {version} already.")
    above, heading, below = text.partition("\n## ")
    entry = f"\n## {version} ({date})\n\n{changelog(root)}\n"
    log.write_text(above + entry + heading + below, encoding="utf-8", newline="\n")
    left = ""
    if pages:
        short = ".".join(version.split(".")[:2])
        page = root / "docs" / "whats-new" / f"{short}.md"
        new = not page.exists()
        before = f"# What's new in {short}" if new else page.read_text(encoding="utf-8").strip()
        page.write_text(f"{before}\n\n{features(root)}\n", encoding="utf-8", newline="\n")
        if new:
            left = f" Write a first sentence in docs/whats-new/{short}.md, and give it a row and a line in the menu of docs/whats-new/index.md."
    for path in files + pages:
        path.unlink()
    return f"{len(files)} changes and {len(pages)} features are in {version}. Put the sections in the order that a reader wants.{left}"


def into_docs(docname: str, text: str, root: Path = ROOT) -> str:
    """A page of the docs with what is not released yet in it; the docs of a release have none, and no page `next`."""
    log = changelog(root)
    if docname == "whats-new/next":
        return text + "\n" + features(root)
    if docname == "whats-new/changelog" and log:
        # a link starts at the root of the repository in a change file, and at docs/whats-new/ on this page
        log = log.replace("](docs/", "](../")
        # the page includes CHANGELOG.md: once for what is above its first release, and once for the rest
        lines = (root / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
        first = next(number for number, line in enumerate(lines) if line.startswith("## "))
        above, rest = (text.replace("\n:", f"\n:{key}-line: {first}\n:", 1).strip() for key in ("end", "start"))
        return f"{above}\n\n## Not released yet\n\n{log}\n\n{rest}\n"
    if docname == "whats-new/index" and feature_files(root):
        text = text.replace(
            "| Release | In one line |",
            "**On the main branch, not released yet:** [what comes next](next.md).\n\n| Release | In one line |",
        )
        return text.replace(":hidden:\n\n", ":hidden:\n\nNext <next>\n")
    return text


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show", help="print the changelog of the next release")
    releasing = commands.add_parser("release", help="move the files into the changelog and What's new")
    releasing.add_argument("version", help="such as 0.9.0")
    releasing.add_argument("--date", default=datetime.date.today().isoformat(), help="today when left out")
    args = parser.parse_args()
    if args.command == "show":
        print(changelog() or "Nothing has changed since the last release.")
    elif not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        sys.exit(f"{args.version} is not a version such as 0.9.0.")
    else:
        print(release(args.version, args.date))


if __name__ == "__main__":
    main()
