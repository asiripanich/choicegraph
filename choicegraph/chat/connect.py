"""What `choicegraph mcp` does when it starts: it answers the AI assistant that started it, or tells a person how to connect one."""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path

from .._yaml import read_yaml
from ..core.reporting.colour import mark, show
from ..core.settings.ai_chat import SHARED
from ..errors import ChoicegraphError, SpecError
from . import who_asked
from .answers import Chat
from .household_in_words import shared as household_shared
from .shared_surveys import MOST

NAME = "choicegraph"  # what the AI assistant calls the server
# of a name: the names of the tools hold it, and some programs take only these characters, and 64 of them in all
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}")


def called(name: str) -> str:
    """What the AI assistant calls the server of the project that the person calls by this name, "" for the only one."""
    return f"{NAME}-{name}" if name else NAME


def name_of(project: Path) -> str:
    """A name for a project that nobody named: what the app calls it, with what a name can't have left out."""
    called_so = None
    with suppress(OSError, ChoicegraphError):  # a file that does not read still has a folder
        said = read_yaml(project / "project.yaml")
        called_so = said.get("name") if isinstance(said, dict) else None
    plain = re.sub(r"[^A-Za-z0-9_-]+", "-", str(called_so or project.name)).strip("-_")[:24].rstrip("-_")
    return plain if _NAME.fullmatch(plain) else "project"


def missing_sdk() -> str:
    """What to type where the Python SDK of the protocol is not installed; "" where it is."""
    return "" if importlib.util.find_spec("mcp") else 'pip install "choicegraph[mcp]"'


def needs_sdk() -> None:
    if how := missing_sdk():
        raise SpecError(f"AI assistants need one more package. Install it and start choicegraph again: {how}")


def command(root: Path, flow: str | None = None, name: str = "") -> list[str]:
    """What an AI assistant starts."""
    own = shutil.which("choicegraph", path=str(Path(sys.executable).parent))
    words = [own] if own else [sys.executable, "-m", "choicegraph"]
    return [*words, "mcp", str(root), *(["--name", name] if name else []), *(["--flow", flow] if flow else [])]


def typed(argv: Sequence[str]) -> str:
    """A command as one types it on this computer."""
    return subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)


def serve(project: str | Path, flow: str | None = None, name: str = "", share: Sequence[str] = ()) -> int:
    """Answer an AI assistant until it closes the input; a person who starts the command in a terminal reads how to connect one."""
    try:
        from .server import build
    except ImportError as exc:
        raise SpecError(
            f'needs the Python SDK of the Model Context Protocol: pip install "choicegraph[mcp]" ({exc})'
        ) from None
    if name and not _NAME.fullmatch(name):
        raise SpecError(f"--name {name}: up to 24 letters, digits, - and _, such as brisbane")
    root = Path(project).resolve()
    chat = Chat(root, flow, shares=share)
    have = {s["name"]: s["path"] for s in chat.explore.surveys()} if share or sys.stdin.isatty() else {}
    if unknown := [s for s in share if s not in have]:
        raise SpecError(f"--share-survey {unknown[0]}: no such survey. There is: {', '.join(have) or 'none'}")
    if sys.stdin.isatty():
        shared = {s: why for s, path in have.items() if (why := chat.shares.why((root / path).resolve()))}
        show(setup(root, flow, name, share, shared, *household_shared(root)))
    else:
        try:
            build(chat, name, who_asked.Notes(root, who_asked.COMMAND).heard).run()
        finally:
            chat.app.close()
    return 0


def setup(
    root: Path,
    flow: str | None = None,
    name: str = "",
    share: Sequence[str] = (),
    shared: Mapping[str, str] | None = None,
    simulated: bool = False,
    why_not: str = "",
) -> str:
    """How to connect an AI assistant: what a person sees who starts the command in a terminal. simulated, why_not: as
    household_in_words.shared has them."""
    argv = [*command(root, flow, name), *(word for survey in share for word in ("--share-survey", survey))]
    entry = {"command": argv[0], "args": argv[1:]}
    records = []
    for survey, why in (shared or {}).items():
        records += [
            "",
            mark("strong", f"The AI may see records of the survey {survey}")
            + f", up to {MOST} for each question. {why}",
        ]
    if simulated:
        records += [
            "",
            mark("strong", "The AI may read the simulated household that you have open in Explain")
            + ": its people, trips, places and choices, when you ask about the page.",
            f"project.yaml says so ({SHARED}). If they are people who answered a survey, take that line out.",
        ]
    elif why_not:
        records += ["", why_not]
    if shared or simulated:
        records.append(
            "They go to the company behind your AI assistant. A survey's agreement may forbid that: read it before you connect."
        )
    return "\n".join(
        [
            f"{mark('strong', 'choicegraph mcp')} lets an AI assistant on this computer use this project. The assistant starts it by itself.",
            f"The app does this for you: type {mark('next', 'choicegraph ui --mcp')} in the project's folder. Or by hand:",
            "",
            mark("strong", "Claude desktop app")
            + ": Settings > Developer > Edit Config, put this in the file, and start the app again",
            json.dumps({"mcpServers": {called(name): entry}}, indent=2),
            "",
            mark("strong", "Claude Code") + ": type this in the folder that you work in",
            f"claude mcp add {called(name)} -- {typed(argv)}",
            "",
            mark("strong", "Another AI assistant") + ": add a local (stdio) server with this command",
            typed(argv),
            "",
            mark("strong", "Several projects")
            + ": give each a short name with --name, such as --name brisbane, and add what each command prints. The AI sees the names.",
            *records,
        ]
    )
