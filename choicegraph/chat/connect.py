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
from ..errors import SpecError
from .chat import Chat
from .household_in_words import survey_of
from .sharing import MOST

NAME = "choicegraph"  # what the AI assistant calls the server
# of a name: the names of the tools hold it, and some programs take only these characters, and 64 of them in all
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}")


def called(name: str) -> str:
    """What the AI assistant calls the server of the project that the person calls by this name, "" for the only one."""
    return f"{NAME}-{name}" if name else NAME


def serve(
    project: str | Path, flow: str | None = None, name: str = "", share: Sequence[str] = (), simulated: bool = False
) -> int:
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
    if simulated and (by := survey_of(root)):
        raise SpecError(
            f"--share-simulated: the households of this project are records of a survey, as {by} says, and not simulated ones. "
            "--share-survey, in the project that uses the survey, shares some of its records without ids or places"
        )
    chat = Chat(root, flow, shares=share, simulated=simulated)
    have = {s["name"]: s["path"] for s in chat.explore.surveys()} if share or sys.stdin.isatty() else {}
    if unknown := [s for s in share if s not in have]:
        raise SpecError(f"--share-survey {unknown[0]}: no such survey. There is: {', '.join(have) or 'none'}")
    if sys.stdin.isatty():
        shared = {s: why for s, path in have.items() if (why := chat.shares.why((root / path).resolve()))}
        show(setup(root, flow, name, share, shared, simulated))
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
    share: Sequence[str] = (),
    shared: Mapping[str, str] | None = None,
    simulated: bool = False,
) -> str:
    """How to connect an AI assistant: what a person sees who starts the command in a terminal."""
    own = shutil.which("choicegraph", path=str(Path(sys.executable).parent))
    command = [own] if own else [sys.executable, "-m", "choicegraph"]
    argv = [*command, "mcp", str(root), *(["--name", name] if name else []), *(["--flow", flow] if flow else [])]
    argv += [word for survey in share for word in ("--share-survey", survey)]
    argv += ["--share-simulated"] if simulated else []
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
            "Use it only where the households are made up by a model. If they are people who answered a survey, leave "
            "--share-simulated out.",
        ]
    if records:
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
