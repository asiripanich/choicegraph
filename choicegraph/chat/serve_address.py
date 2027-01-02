"""The tools of `choicegraph mcp` at an address of this computer, for as long as an app runs that serves it (`choicegraph ui --mcp`).

An AI assistant keeps the address, so it is the same each time: one port and one key for all projects, kept with the user's own
settings (who_asked.folder). It reaches every project that is open (open_projects.py). Whoever has the key can use them as a chat does,
so only this computer can reach the port, and a page of a website can't: the SDK refuses a request with the name or the page of another
host. Of several apps one serves, and another takes over when that one ends.
"""

from __future__ import annotations

import http.client
import random
import secrets
import socket
import sys
import threading
import time
from contextlib import suppress

from ..errors import SpecError
from ..ui.server import HOST
from . import connect, who_asked
from .open_projects import OpenProjects

PORTS = range(20000, 32000)  # below those that systems give away by themselves
FILE = "address.json"
ENDS_IN = 3.0  # seconds that the server has to end
STARTS_IN = 20.0
LOOKS = 1.0  # seconds between two looks at whether another app has stopped serving, or the address has changed


def address() -> tuple[int, str]:
    """The port and the key, made when they are first asked for."""
    said = who_asked.read(who_asked.folder() / FILE)
    port, key = said.get("port"), said.get("key")
    return (port, key) if isinstance(port, int) and isinstance(key, str) and key else new_address()


def new_address() -> tuple[int, str]:
    """Another port and key: what has the old address can't connect any more."""
    for port in random.SystemRandom().sample(PORTS, 20):
        try:
            _listen(port).close()
        except OSError:
            continue
        key = secrets.token_urlsafe(16)
        _keep(port, key)
        return port, key
    raise SpecError("no port of this computer can be opened for an AI assistant")


def _keep(port: int, key: str, off: float = 0.0) -> None:
    """off: when a person last turned the address off, which ends it in every app."""
    try:
        who_asked.write(who_asked.folder() / FILE, {"port": port, "key": key, "off": off})
    except OSError as exc:
        raise SpecError(f"the address can't be kept on this computer ({exc.strerror or exc})") from None


def url(port: int, key: str) -> str:
    return f"http://{HOST}:{port}/mcp/{key}"


def served() -> str:
    """The address, where an app of this computer serves it now, else ""."""
    said = who_asked.read(who_asked.folder() / FILE)
    port, key = said.get("port"), said.get("key")
    return url(port, key) if isinstance(port, int) and isinstance(key, str) and _ours(port, key) else ""


def _ours(port: int, key: str) -> bool:
    """Whether choicegraph answers at the port: only it knows a page of the key's name."""
    asked = http.client.HTTPConnection(HOST, port, timeout=1.0)
    try:
        asked.request("DELETE", f"/mcp/{key}")  # of no session, so it ends nothing
        return asked.getresponse().status != http.HTTPStatus.NOT_FOUND
    except (OSError, http.client.HTTPException):
        return False
    finally:
        asked.close()


def turn_off() -> None:
    """End the address in every app that serves it."""
    port, key = address()
    _keep(port, key, time.time())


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
    """The address, from now until `close`: served from here, or, as long as another app serves it, by that one."""

    def __init__(self) -> None:
        connect.needs_sdk()
        self._at = address()
        self._since = time.time()
        self._server: _Server | None = None
        self._ends = threading.Event()
        try:
            self._server = _Server(*self._at)
        except OSError:
            if not _ours(*self._at):
                raise SpecError(
                    f"Port {self._at[0]}, which the address for AI assistants has, is used by another program. Stop that one, or make "
                    "a new address."
                ) from None
        self._watches = threading.Thread(target=self._watch, name="choicegraph-mcp-watch", daemon=True)
        self._watches.start()

    @property
    def url(self) -> str:
        return url(*self._at)

    @property
    def over(self) -> bool:
        """Whether it was turned off, here or in another app."""
        return self._ends.is_set()

    def _watch(self) -> None:
        while not self._ends.wait(LOOKS):
            said = who_asked.read(who_asked.folder() / FILE)
            if float(said.get("off") or 0) > self._since:
                self._ends.set()
            elif said and (said.get("port"), said.get("key")) != self._at:
                self._drop()
                self._at = address()
            if not self._ends.is_set() and self._server is None:
                with suppress(OSError, SpecError):  # another app has it still
                    self._server = _Server(*self._at)
        self._drop()

    def _drop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.close()

    def close(self) -> None:
        self._ends.set()
        self._watches.join(ENDS_IN + LOOKS)


class _Server:
    def __init__(self, port: int, key: str) -> None:
        import uvicorn

        from .server import build

        listens = _listen(port)
        self._projects = OpenProjects()
        notes = who_asked.Notes(who_asked.ADDRESS)
        app = build(self._projects, heard=notes.heard).streamable_http_app(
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
        self._projects.close()
