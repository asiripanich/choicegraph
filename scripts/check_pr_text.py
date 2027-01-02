"""Say what must not be in the text of a pull request, which is public: links that only their owner can open, and paths of
a private machine. Say too when the description holds a video cover that shows as raw text.

    python scripts/check_pr_text.py PULL.json COMMITS.json

PULL.json is GitHub's answer for the pull request (its title and description) and COMMITS.json the one for its commits.
It ends with 1 when it finds something. It says where and what kind, and never repeats the text: anybody can write that,
and GitHub obeys some lines that a job prints.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FORBIDDEN = {
    "a Claude-Session line": r"claude-session\s*:",
    "a link to a private page of claude.ai": r"\bclaude\.ai/(?!code/?(?![\w/-]))\w",  # claude.ai/code itself is public
    "the id of a project's message or chat": r"\b(?:cmsg|chan)_\w{16,}",
    "a line that says who requested it": r"^[\W_]*requested by(?![^\W_])",
    "a path of the project's private files": r"/mnt/project-files\b",
}

# A tool that sends a description to GitHub may put a linked picture written in Markdown into code, as `[[Title](a.jpg)](a.mp4)`.
RAW_COVER = r"`[ \t]*\[(?:!?\[|<img\b)[^\n]*\]\(https?://"


def raw_covers(text: str) -> list[str]:
    return [
        f"description, line {number}: a picture link that shows as raw text"
        for number, line in enumerate(text.splitlines(), 1)
        if re.search(RAW_COVER, line)
    ]


def found(place: str, text: str) -> list[str]:
    """Where in the text something stands that is forbidden, and what."""
    return [
        f"{place}, line {number}: {what}"
        for number, line in enumerate(text.splitlines(), 1)
        for what, pattern in FORBIDDEN.items()
        if re.search(pattern, line, re.IGNORECASE)
    ]


def problems(pull: dict, commits: list[dict]) -> list[str]:
    of_commits = [found(f"message of commit {it['sha'][:9]}", it["commit"]["message"]) for it in commits]
    return [*found("title", pull["title"]), *found("description", pull["body"] or ""), *sum(of_commits, [])]


def main(pull: str, commits: str) -> int:
    pull_request, of_branch = (json.loads(Path(name).read_text(encoding="utf-8")) for name in (pull, commits))
    wrong = problems(pull_request, of_branch)
    raw = raw_covers(pull_request["body"] or "")
    for it in [*wrong, *raw]:
        print(it)
    if raw:
        print(
            "\nWrite the picture link in HTML, then read the description back:\n"
            '<a href="VIDEO.mp4"><img src="COVER.jpg" alt="Title, 0:40" width="640"></a>'
        )
    if wrong:
        print(
            "\nTake it out: this repository is public. The check runs again when you edit the title or the description. "
            "For a commit, write its message again and push the branch with --force-with-lease."
        )
    elif not raw:
        print("nothing private in the title, the description and the commit messages, and no picture shows as raw text")
    return 1 if wrong or raw else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
