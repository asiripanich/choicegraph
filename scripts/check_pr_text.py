"""Say what must not be in the text of a pull request, which is public: links that only their owner can open, and paths of
a private machine.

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
    wrong = problems(*(json.loads(Path(name).read_text(encoding="utf-8")) for name in (pull, commits)))
    for it in wrong:
        print(it)
    if wrong:
        print(
            "\nTake it out: this repository is public. The check runs again when you edit the title or the description. "
            "For a commit, write its message again and push the branch with --force-with-lease."
        )
    else:
        print("nothing private in the title, the description and the commit messages")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
