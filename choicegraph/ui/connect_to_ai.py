"""The page Connect to AI of the Project tab: it connects an AI assistant on this computer to the project, in three steps.

    Assistants(ws).shown()     what the page shows: how the Claude desktop app and any other assistant stand
    Assistants(ws).do(body)    {do: connect | disconnect}: the project's entry in the settings of the Claude desktop app
                               {do: serve | stop | new_address}: the address that the app serves while it runs (`--mcp`)
                               {do: open}: the folder of Claude's settings, in Finder or the like

What the AI may read is a setting of project.yaml, a row of the same page (settings_pages.py). The code of the chat is imported only
once the page is asked for, as it needs the app itself.
"""

from __future__ import annotations

import threading
import time
from contextlib import suppress
from typing import TYPE_CHECKING

from ..errors import SpecError
from . import open_folder

if TYPE_CHECKING:
    from ..chat.serve_address import Serving
    from ..chat.who_asked import Asked
    from .project_view import Workspace

PAGE = "project/ai"  # its address in the app
ADDED = "claude.json"  # when the page put the entry in


class Assistants:
    """The AI assistants of one open project."""

    def __init__(self, workspace: "Workspace") -> None:
        self.ws = workspace
        self._serving: Serving | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ the address
    def serve(self) -> str:
        """Serve the project at its address, if it is not yet; the address."""
        from ..chat.serve_address import Serving

        with self._lock:
            if self._serving is None:
                self._serving = Serving(self.ws.root, self.ws.flow)
            return self._serving.url

    def stop(self) -> None:
        with self._lock:
            serving, self._serving = self._serving, None
        if serving is not None:
            serving.close()

    def _new_address(self) -> None:
        from ..chat.serve_address import new_address

        self.stop()
        new_address(self.ws.root)
        self.serve()

    def connected(self) -> bool:
        """Whether an assistant has used the project at its address, or the Claude desktop app has."""
        now = self.shown()
        return bool(now["other"]["last"] or now["claude"]["last"])

    # ------------------------------------------------------------------ the page
    def shown(self) -> dict:
        from ..chat import connect, who_asked

        root, name = self.ws.root, connect.name_of(self.ws.root)
        argv = connect.command(root, self.ws.flow, name)
        serving = self._serving
        by_address = next(iter(who_asked.seen(root, who_asked.ADDRESS)), None)
        return {
            "name": name,
            "missing": connect.missing_sdk(),
            "claude": self._claude(name, argv),
            "other": {
                "url": serving.url if serving else "",
                "last": _last(by_address),
                "command": connect.typed(argv),
                "json": {"mcpServers": {connect.called(name): _entry(argv)}},
            },
        }

    def _claude(self, name: str, argv: list[str]) -> dict:
        """How the Claude desktop app stands. state: "", added, started (the app has been opened since) or asked."""
        from ..chat import claude_desktop, connect, who_asked

        root, folder = self.ws.root, claude_desktop.folder()
        found, wrong, entry_name = None, "", connect.called(name)
        if there := folder.is_dir():
            try:
                found = claude_desktop.find(root)
                entry_name = claude_desktop.free_name(entry_name, root)
            except SpecError as exc:
                wrong = str(exc)
        added = float(who_asked.read(who_asked.folder(root) / ADDED).get("added") or 0)
        seen = next((a for a in who_asked.seen(root, who_asked.COMMAND) if _is_claude(a.by)), None)
        state = ""
        if found and found.works:
            since = seen if seen and seen.started > added else None
            state = "added" if since is None else "asked" if since.asked else "started"
        return {
            "there": there,
            "state": state,
            "gone": bool(found and not found.works),
            "wrong": wrong,
            "last": _last(seen) if state == "asked" else 0,
            "entry": {entry_name: _entry(argv)},
            "file": {
                "shown": open_folder.shown(folder / claude_desktop.FILE),
                "path": str(folder / claude_desktop.FILE),
                "why": open_folder.said(folder)["why"],
            },
        }

    def do(self, body: dict) -> dict:
        from ..chat import claude_desktop, connect, who_asked

        root = self.ws.root
        match body.get("do"):
            case "connect":
                connect.needs_sdk()
                if not claude_desktop.folder().is_dir():
                    raise SpecError(
                        "The Claude desktop app is not on this computer, or was never opened. Open it once first."
                    )
                name = connect.name_of(root)
                with suppress(OSError):  # the page then waits for no later start of the app
                    who_asked.write(who_asked.folder(root) / ADDED, {"added": time.time()})
                entry = claude_desktop.free_name(connect.called(name), root)
                claude_desktop.put(root, entry, _entry(connect.command(root, self.ws.flow, name)))
            case "disconnect":
                claude_desktop.take_out(root)
            case "serve":
                self.serve()
            case "stop":
                self.stop()
            case "new_address":
                self._new_address()
            case "open":
                open_folder.opened(claude_desktop.folder())
            case other:
                raise SpecError(f"nothing to do for {other!r}")
        return self.shown()


def _entry(argv: list[str]) -> dict:
    return {"command": argv[0], "args": argv[1:]}


def _last(asked: "Asked | None") -> float:
    return asked.asked if asked else 0


def _is_claude(by: str) -> bool:
    """Whether a name that an assistant gives itself is that of the desktop app, which has been claude-ai; Claude Code has its own."""
    by = by.lower()
    return by.startswith("claude") and "code" not in by
