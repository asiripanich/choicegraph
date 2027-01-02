"""Which AI assistants reached a project, and when: the page Connect to AI of the app ticks its steps by it.

Each assistant has a small file, in a folder for each project beside the list of recent projects, which only the user can read. It
holds the name that the assistant gives itself and two times, and nothing of what was asked. An assistant that starts
`choicegraph mcp` and one that uses the address of `choicegraph ui --mcp` are kept apart.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path

from ..ui.first_page import recent_file

COMMAND, ADDRESS = "command", "address"  # the ways in


@dataclass(frozen=True)
class Asked:
    by: str  # as the assistant calls itself: claude-ai, claude-code
    started: float = 0.0  # when it last connected
    asked: float = 0.0  # when it last used a tool


def folder(project: Path) -> Path:
    """What is kept on this computer of a project and its assistants."""
    return recent_file().parent / "assistants" / hashlib.sha256(str(project).encode()).hexdigest()[:16]


def write(file: Path, said: dict) -> None:
    """A file of that folder, which no other user of the computer can read."""
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_name(f"{file.name}.{secrets.token_hex(4)}.new")
    try:
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump(said, f)
        new.replace(file)
    finally:
        new.unlink(missing_ok=True)


def read(file: Path) -> dict:
    """What a file of that folder says; {} where there is none that can be read."""
    with suppress(OSError, ValueError):
        said = json.loads(file.read_text(encoding="utf-8"))
        return said if isinstance(said, dict) else {}
    return {}


class Notes:
    """What one server writes down. One that can't write answers all the same."""

    def __init__(self, project: Path, way: str) -> None:
        self._folder, self._way = folder(project), way
        self._have: dict[str, Asked] = {}

    def heard(self, by: str, tool: bool) -> None:
        """An assistant has connected, or uses a tool."""
        called = (re.sub(r"[^a-z0-9]+", "-", by.lower()).strip("-") or "assistant")[:40]
        had, now = self._have.get(called), time.time()
        if had and not tool:
            return
        asked = Asked(by[:80], had.started if had else now, now if tool else 0.0)
        self._have[called] = asked
        with suppress(OSError):
            write(self._folder / f"{self._way}-{called}.json", asdict(asked))


def seen(project: Path, way: str) -> list[Asked]:
    """Those that came this way, the last one first."""
    out = []
    for file in folder(project).glob(f"{way}-*.json"):
        said = read(file)
        with suppress(KeyError, TypeError, ValueError):
            out.append(Asked(str(said["by"]), float(said["started"]), float(said["asked"])))
    return sorted(out, key=lambda a: max(a.started, a.asked), reverse=True)
