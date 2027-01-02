"""The tools of `choicegraph mcp` at an address of this computer, for as long as the app runs (`choicegraph ui --mcp`).

An AI assistant keeps the address, so it is the same each time: a port and a key of the project, kept with the user's own settings
(who_asked.folder) and never in the project. Whoever has the key can use the project as a chat does, so only this computer can reach
the port, and a page of a website can't: the SDK refuses a request with the name or the page of another host.
"""

from __future__ import annotations

import random
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

from ..errors import SpecError
from ..ui.server import HOST
from . import connect, who_asked
from .answers import Chat

PORTS = range(20000, 32000)  # below those that systems give away by themselves
FILE = "address.json"
ENDS_IN = 3.0  # seconds that the server has to end
STARTS_IN = 20.0


def address(project: Path) -> tuple[int, str]:
    """The port and the key of a project, made when they are first asked for."""
    said = who_asked.read(who_asked.folder(project) / FILE)
    port, key = said.get("port"), said.get("key")
    return (port, key) if isinstance(port, int) and isinstance(key, str) and key else new_address(project)


def new_address(project: Path) -> tuple[int, str]:
    """Another port and key: what has the old address can't connect any more."""
    for port in random.SystemRandom().sample(PORTS, 20):
        try:
            _listen(port).close()
        except OSError:
            continue
        key = secrets.token_urlsafe(16)
        try:
            who_asked.write(who_asked.folder(project) / FILE, {"project": str(project), "port": port, "key": key})
        except OSError as exc:
            raise SpecError(f"the address can't be kept on this computer ({exc.strerror or exc})") from None
        return port, key
    raise SpecError("no port of this computer can be opened for an AI assistant")


def url(port: int, key: str) -> str:
    return f"http://{HOST}:{port}/mcp/{key}"


def _listen(port: int) -> socket.socket:
    """The port, open for this computer alone. An error says that another program has it."""
    own = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":  # where two programs could share it otherwise
            own.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:  # else a port stays closed for a minute after its last connection
            own.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        own.bind((HOST, port))
        own.listen(64)
    except BaseException:
        own.close()
        raise
    return own


class Serving:
    """A project at its address, from now until `close`."""

    def __init__(self, project: Path, flow: str | None = None) -> None:
        connect.needs_sdk()
        import uvicorn

        from .server import build

        port, key = address(project)
        try:
            listens = _listen(port)
        except OSError:
            raise SpecError(
                f"Port {port}, which the address of this project has, is used by another program. It may be another choicegraph "
                "with this project: stop that one, or make a new address."
            ) from None
        self.url = url(port, key)
        self._chat = Chat(project, flow)
        notes = who_asked.Notes(project, who_asked.ADDRESS)
        app = build(self._chat, connect.name_of(project), notes.heard).streamable_http_app(
            streamable_http_path=f"/mcp/{key}", host=HOST
        )
        # it logs nothing, as the address holds the key
        self._server = uvicorn.Server(
            uvicorn.Config(app, log_config=None, access_log=False, timeout_graceful_shutdown=1)
        )
        self._thread = threading.Thread(
            target=self._server.run, kwargs={"sockets": [listens]}, name="choicegraph-mcp", daemon=True
        )
        self._thread.start()
        until = time.monotonic() + STARTS_IN
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > until:
                listens.close()
                raise SpecError("the server for AI assistants did not start")
            time.sleep(0.02)

    def close(self) -> None:
        self._server.should_exit = True
        self._thread.join(ENDS_IN)  # one that still works out an answer ends with the app
        self._chat.app.close()
