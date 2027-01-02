"""The settings file of the Claude desktop app: whether it has the entry of choicegraph, and putting it in or taking it out.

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
    """The entry for every open project. works: whether its command is still there; older: entries of ours for one project each."""

    name: str
    works: bool
    older: tuple[str, ...]


def find() -> Found:
    """The entry that starts `choicegraph mcp` without a folder, whatever it is called and whoever wrote it; name "" for none."""
    have = _servers(_read())
    older = tuple(n for n, e in have.items() if (its := _args(e)) is not None and its)
    for name, entry in have.items():
        if _args(entry) == []:
            return Found(name, bool(shutil.which(str(entry.get("command") or ""))), older)
    return Found("", False, older)


def free_name(name: str) -> str:
    """The name that the entry has, or this one, with a number where another entry has it."""
    found, have = find(), _servers(_read())
    if found.name:
        return found.name
    have = {n: e for n, e in have.items() if n not in found.older}
    return next(n for n in (name, *(f"{name}-{k}" for k in range(2, len(have) + 3))) if n not in have)


def put(name: str, entry: Mapping[str, object]) -> None:
    """Add the entry, or give the one that is there this command. It takes the place of those of one project each, whose tools an AI
    would see twice."""
    settings, found = _read(), find()
    have = {n: e for n, e in _servers(settings).items() if n not in found.older}
    at = found.name or name
    if not found.name and at in have:
        raise SpecError(f"Claude's settings have another entry {at}. Try again.")
    _write({**settings, SERVERS: {**have, at: {**(have[at] if found.name else {}), **entry}}})


def take_out() -> None:
    settings, found = _read(), find()
    if found.name:
        _write({**settings, SERVERS: {n: e for n, e in _servers(settings).items() if n != found.name}})


def _args(entry: object) -> list[str] | None:
    """What an entry gives `choicegraph mcp`: [] for nothing; None where it starts something else."""
    args = entry.get("args") if isinstance(entry, dict) else None
    if not isinstance(entry, dict) or not isinstance(args, list) or "mcp" not in args:
        return None
    at = args.index("mcp")
    ours = Path(str(entry.get("command") or "").replace("\\", "/")).stem.lower() == "choicegraph"
    return [str(a) for a in args[at + 1 :]] if ours or "choicegraph" in args[:at] else None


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


def _write(settings: dict) -> None:
    file = (folder() / FILE).resolve()  # a link stays a link
    try:
        if file.is_file():
            shutil.copy2(file, folder() / COPY)
        write_whole(file, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    except OSError as exc:
        raise SpecError(f"Claude's settings file can't be written ({exc.strerror or exc}).") from None
