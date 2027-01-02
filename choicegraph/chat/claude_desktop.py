"""The settings file of the Claude desktop app: whether it has an entry for a project, and putting one in or taking it out.

The app starts the command of each entry by itself, once it has been quit and opened again. Every other entry and setting stays as it
is, a copy of the file is kept beside it, and a file that can't be read is never written. Entries can hold the keys of other
services, so nothing of them leaves this module.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ..errors import SpecError
from ..machine.files import read_text, write_whole

FILE = "claude_desktop_config.json"
COPY = "claude_desktop_config.before-choicegraph.json"
SERVERS = "mcpServers"


def folder() -> Path:
    """Where the app keeps its settings; it is there once the app has been opened."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude"
    if sys.platform == "win32":
        # the app of the Windows installer reads a folder of its own in place of the one in APPDATA
        packages = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Packages"
        for own in sorted(packages.glob("Claude_*/LocalCache/Roaming/Claude")):
            return own
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Claude"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "Claude"


@dataclass(frozen=True)
class Found:
    """The entry of a project. works: whether its command is still there."""

    name: str
    works: bool


def find(project: Path) -> Found | None:
    """The entry that starts `choicegraph mcp` on this project, whatever it is called and whoever wrote it."""
    return _of(_servers(_read()), project)


def free_name(name: str, project: Path) -> str:
    """This name, or with a number where another entry has it."""
    have = _servers(_read())
    if found := _of(have, project):
        return found.name
    return next(n for n in (name, *(f"{name}-{k}" for k in range(2, len(have) + 3))) if n not in have)


def put(project: Path, name: str, entry: Mapping[str, object]) -> None:
    """Add the entry, or give the one that the project has this command."""
    settings = _read()
    have = _servers(settings)
    found = _of(have, project)
    if found is None and name in have:
        raise SpecError(f"Claude's settings have another entry {name}. Try again.")
    at = found.name if found else name
    _write({**settings, SERVERS: {**have, at: {**(have[at] if found else {}), **entry}}})


def take_out(project: Path) -> None:
    settings = _read()
    have = _servers(settings)
    if found := _of(have, project):
        _write({**settings, SERVERS: {n: e for n, e in have.items() if n != found.name}})


def _read() -> dict:
    file = folder() / FILE
    try:
        text = read_text(file).removeprefix("\ufeff")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise SpecError(f"Claude's settings file can't be read, so nothing was changed. {BY_HAND}") from None
    try:
        settings = json.loads(text) if text.strip() else {}
    except (ValueError, RecursionError):
        settings = None
    if not isinstance(settings, dict) or not isinstance(settings.get(SERVERS, {}), dict):
        raise SpecError(f"Claude's settings file has a mistake in it, so nothing was changed. {BY_HAND}")
    return settings


BY_HAND = "Repair it, or put the entry in by hand."


def _servers(settings: Mapping) -> dict:
    return settings.get(SERVERS, {})


def _of(servers: Mapping, project: Path) -> Found | None:
    for name, entry in servers.items():
        args = entry.get("args") if isinstance(entry, dict) else None
        if not isinstance(args, list) or "mcp" not in args:
            continue
        if any(isinstance(a, str) and os.path.isabs(a) and _same(Path(a), project) for a in args):
            command = str(entry.get("command") or "")
            return Found(name, bool(shutil.which(command)))
    return None


def _same(one: Path, project: Path) -> bool:
    try:
        return one.resolve() == project
    except OSError:
        return False


def _write(settings: dict) -> None:
    file = (folder() / FILE).resolve()  # a link stays a link
    try:
        if file.is_file():
            shutil.copy2(file, folder() / COPY)
        write_whole(file, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    except OSError as exc:
        raise SpecError(f"Claude's settings file can't be written ({exc.strerror or exc}).") from None
