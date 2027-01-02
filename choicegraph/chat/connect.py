"""What `choicegraph mcp` does when it starts: it answers the AI assistant that started it, or tells a person how to connect one."""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..core.reporting.colour import mark, show
from ..core.settings import ai_chat
from ..errors import SpecError
from .answers import Chat
from .household_in_words import shared as household_shared
from .shared_surveys import MOST

NAME = "choicegraph"  # what the AI assistant calls the server
# of a name: the names of the tools hold it, and some programs take only these characters, and 64 of them in all
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}")


def called(name: str) -> str:
    """What the AI assistant calls the server of the project that the person calls by this name, "" for the only one."""
    return f"{NAME}-{name}" if name else NAME


def serve(project: str | Path, flow: str | None = None, name: str = "") -> int:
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
    chat = Chat(root, flow)
    if sys.stdin.isatty():
        have = {s["name"]: s["path"] for s in chat.explore.surveys()}
        shared = {s: why for s, path in have.items() if (why := chat.shares.why((root / path).resolve()))}
        unknown = [s for s in ai_chat.of(root).surveys if s not in have]
        show(setup(root, flow, name, shared, *household_shared(root), unknown))
    else:
        try:
            build(chat, name).run()
        finally:
            chat.app.close()
    return 0


def setup(
    root: Path,
    flow: str | None = None,
    name: str = "",
    shared: Mapping[str, str] | None = None,
    simulated: bool = False,
    why_not: str = "",
    unknown: Sequence[str] = (),
) -> str:
    """How to connect an AI assistant: what a person sees who starts the command in a terminal. simulated, why_not: as
    household_in_words.shared has them. unknown: names of ai_chat: share_surveys: that no survey has."""
    own = shutil.which("choicegraph", path=str(Path(sys.executable).parent))
    command = [own] if own else [sys.executable, "-m", "choicegraph"]
    argv = [*command, "mcp", str(root), *(["--name", name] if name else []), *(["--flow", flow] if flow else [])]
    typed = subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)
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
            f"project.yaml says so ({ai_chat.SHARED}). If they are people who answered a survey, take that line out.",
        ]
    elif why_not:
        records += ["", why_not]
    if unknown:
        records += [
            "",
            f"project.yaml shares records of {', '.join(unknown)}, and no survey has that name, so nothing is shared.",
        ]
    if shared or simulated:
        records.append(
            "They go to the company behind your AI assistant. A survey's agreement may forbid that: read it before you connect."
        )
    return "\n".join(
        [
            f"{mark('strong', 'choicegraph mcp')} lets an AI assistant on this computer use this project. The assistant starts it by itself:",
            "",
            mark("strong", "Claude desktop app")
            + ": Settings > Developer > Edit Config, put this in the file, and start the app again",
            json.dumps({"mcpServers": {called(name): entry}}, indent=2),
            "",
            mark("strong", "Claude Code") + ": type this in the folder that you work in",
            f"claude mcp add {called(name)} -- {typed}",
            "",
            mark("strong", "Another AI assistant") + ": add a local (stdio) server with this command",
            typed,
            "",
            mark("strong", "Several projects")
            + ": give each a short name with --name, such as --name brisbane, and add what each command prints. The AI sees the names.",
            *records,
        ]
    )
