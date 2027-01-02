"""The page Connect to AI of the Project tab: it connects an AI assistant on this computer, once for every
project that is open in the app, in three steps.

    Assistants(ws).shown()     what the page shows: how the Claude desktop app and any other assistant stand
    Assistants(ws).do(body)    {do: connect | disconnect}: the entry in the settings of the Claude desktop app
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


class Address:
    """The address for the AI assistants of this computer, as this app serves it, whichever of its projects asks."""

    def __init__(self) -> None:
        self._serving: Serving | None = None
        self._lock = threading.Lock()

    def serve(self) -> str:
        """Serve it, if it is not yet; the address."""
        from ..chat.serve_address import Serving

        with self._lock:
            if self._serving is None or self._serving.over:
                self._serving = Serving()
            return self._serving.url

    def stop(self) -> None:
        """This app serves it no more. Another app that does goes on."""
        with self._lock:
            serving, self._serving = self._serving, None
        if serving is not None:
            serving.close()

    def turn_off(self) -> None:
        """No app serves it any more."""
        from ..chat.serve_address import turn_off

        turn_off()
        self.stop()

    def renew(self) -> None:
        from ..chat.serve_address import new_address

        self.stop()
        new_address()
        self.serve()

    def url(self) -> str:
        """Where it is served, by this app or another one; "" where it is not."""
        from ..chat.serve_address import served

        serving = self._serving
        return serving.url if serving and not serving.over else served()


ADDRESS = Address()


class Assistants:
    """The AI assistants of this computer, as the page of one open project shows them."""

    def __init__(self, workspace: "Workspace") -> None:
        self.ws = workspace

    def connected(self) -> bool:
        """Whether an assistant has come by the address, or the Claude desktop app has."""
        now = self.shown()
        return bool(now["other"]["last"] or now["claude"]["last"])

    # ------------------------------------------------------------------ the page
    def shown(self) -> dict:
        from ..chat import connect, who_asked

        argv, by_address = connect.command(), next(iter(who_asked.seen(who_asked.ADDRESS)), None)
        return {
            "name": connect.name_of(self.ws.root),
            "missing": connect.missing_sdk(),
            "claude": self._claude(argv),
            "other": {
                "url": ADDRESS.url(),
                "last": _last(by_address),
                "command": connect.typed(argv),
                "json": {"mcpServers": {connect.NAME: _entry(argv)}},
            },
        }

    def _claude(self, argv: list[str]) -> dict:
        """How the Claude desktop app stands. state: "", added, started (the app has been opened since) or asked."""
        from ..chat import claude_desktop, connect, who_asked

        folder = claude_desktop.folder()
        found, wrong, entry_name = claude_desktop.Found("", False, ()), "", connect.NAME
        if there := folder.is_dir():
            try:
                found = claude_desktop.find()
                entry_name = claude_desktop.free_name(entry_name)
            except SpecError as exc:
                wrong = str(exc)
        added = float(who_asked.read(who_asked.folder() / ADDED).get("added") or 0)
        seen = next((a for a in who_asked.seen(who_asked.COMMAND) if _is_claude(a.by)), None)
        state = ""
        if found.works:
            since = seen if seen and seen.started > added else None
            state = "added" if since is None else "asked" if since.asked else "started"
        return {
            "there": there,
            "state": state,
            "gone": bool(found.name and not found.works),
            "older": len(found.older),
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

        match body.get("do"):
            case "connect":
                connect.needs_sdk()
                if not claude_desktop.folder().is_dir():
                    raise SpecError(
                        "The Claude desktop app is not on this computer, or was never opened. Open it once first."
                    )
                with suppress(OSError):  # the page then waits for no later start of the app
                    who_asked.write(who_asked.folder() / ADDED, {"added": time.time()})
                claude_desktop.put(claude_desktop.free_name(connect.NAME), _entry(connect.command()))
            case "disconnect":
                claude_desktop.take_out()
            case "serve":
                ADDRESS.serve()
            case "stop":
                ADDRESS.turn_off()
            case "new_address":
                ADDRESS.renew()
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
