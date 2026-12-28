"""What `choicegraph mcp` does when it starts: it answers the AI program that started it, or tells a person how to connect one."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from ..core.reporting.colour import mark, show
from ..errors import SpecError
from .chat import Chat

NAME = "choicegraph"  # what the AI program calls the server


def serve(project: str | Path, flow: str | None = None) -> int:
    """Answer an AI program until it closes the input; a person who starts the command in a terminal reads how to connect one."""
    try:
        from .server import build
    except ImportError as exc:
        raise SpecError(
            f'needs the Python SDK of the Model Context Protocol: pip install "choicegraph[mcp]" ({exc})'
        ) from None
    root = Path(project).resolve()
    chat = Chat(root, flow)
    if sys.stdin.isatty():
        show(setup(root, flow))
    else:
        try:
            build(chat).run()
        finally:
            chat.app.close()
    return 0


def setup(root: Path, flow: str | None = None) -> str:
    """How to connect an AI program: what a person sees who starts the command in a terminal."""
    own = shutil.which("choicegraph", path=str(Path(sys.executable).parent))
    command = [own] if own else [sys.executable, "-m", "choicegraph"]
    argv = [*command, "mcp", str(root), *(["--flow", flow] if flow else [])]
    typed = subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)
    entry = {"command": argv[0], "args": argv[1:]}
    return "\n".join(
        [
            f"{mark('strong', 'choicegraph mcp')} lets an AI program on this computer use this project. The program starts it by itself:",
            "",
            mark("strong", "Claude desktop app")
            + ": Settings > Developer > Edit Config, put this in the file, and start the app again",
            json.dumps({"mcpServers": {NAME: entry}}, indent=2),
            "",
            mark("strong", "Claude Code") + ": type this in the folder that you work in",
            f"claude mcp add {NAME} -- {typed}",
            "",
            mark("strong", "Another program") + ": add a local (stdio) server with this command",
            typed,
        ]
    )
