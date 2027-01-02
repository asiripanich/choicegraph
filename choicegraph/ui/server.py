"""The app's HTTP server: Python's standard library, on 127.0.0.1 only.

    GET /?token=T            the page of the project that the command names (static/index.html)
    GET /?token=T&project=P  that of another one, opened from the first page
    GET /?token=T&start=1    the first page (static/start.html), which opens and makes projects; also when the command names none
    GET /static/...          their scripts and styles
    GET, POST /api/...       a question or an order of a page (answers.py lists them, and first_page.py those of the first page).
                             The X-Project header says which project it is about, when it is not the command's own

Every /api request carries the token the command printed (the X-Token header), and its Host header must be this
server's own address, so another page in the browser can neither read the project nor reach the server through a
name that points here. No CORS headers are sent. Only the first page looks outside the projects that are open.
"""

from __future__ import annotations

import json
import mimetypes
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from contextlib import suppress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from ..core.check.draw_graph import GRAPH_PAGE
from ..core.reporting.colour import mark, show
from ..errors import ChoicegraphError, SpecError
from . import open_apps
from .answers import Answers, error, said
from .connect_to_ai import PAGE
from .first_page import PROJECT, Start
from .project_view import Workspace

STATIC = Path(__file__).parent / "static"
# the drawing that the page of `choicegraph graph` has too, served as /static/graph/...
SHARED = {f"graph/{name}": GRAPH_PAGE / name for name in ("graph.js", "graph.css")}
_PLAIN = re.compile(r"[\w-][\w.-]*(?:/[\w-][\w.-]*)*")  # the name of a file under STATIC
HOST = "127.0.0.1"
MAX_BODY = 5_000_000  # bytes of a request: an edit of every number of a large model has one
NOT_OPEN = error(HTTPStatus.NOT_FOUND, "this project is not open; open it from the first page")
LINGER = 2.0  # seconds that a refused request has to finish sending its body


class App(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = (
        128  # a page asks for all its files at once, and Windows refuses what the queue has no room for
    )
    allow_reuse_address = (
        sys.platform != "win32"
    )  # where it would share the port with another program that listens there

    def __init__(self, project: Workspace | Path, port: int = 0, token: str | None = None) -> None:
        """project: the one that the page shows, or a folder without one, where the first page starts."""
        self.open: dict[str, Answers] = {}  # before the port, as one that is taken closes the server
        super().__init__((HOST, port), Handler)
        self.token = token or secrets.token_urlsafe(24)
        self.home = str(project.root) if isinstance(project, Workspace) else ""
        if isinstance(project, Workspace):
            self.open[self.home] = Answers(project)
        self.start = Start(
            project.root.parent if isinstance(project, Workspace) else project, self.open_project, self.bring
        )
        self._opening = threading.Lock()
        self.noted = False  # others find it by its file (open_apps.py)

    @property
    def answers(self) -> Answers:
        """Of the project that the command named."""
        return self.open[self.home]

    def open_project(self, folder: Path) -> str:
        """Open the project in `folder`, if it is not open yet; the address of its page. A run that goes in another project
        goes on."""
        with self._opening:
            if str(folder) not in self.open or not (folder / PROJECT).is_file():  # it may be gone since
                self.open[str(folder)] = Answers(Workspace(folder))
                if self.noted:
                    open_apps.note(self)
        return f"/?token={self.token}&project={quote(str(folder), safe='')}"

    def bring(self, folder: Path) -> None:
        """Start to bring the data files of the project open in `folder`."""
        ws = self.open[str(folder)].workspace
        with suppress(SpecError):  # the page then has its own buttons for them
            ws.getting.start_all(ws)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port}/?token={self.token}"

    def server_close(self) -> None:
        for answers in self.open.values():
            answers.assistants.stop()
        super().server_close()

    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exception(), ConnectionError):  # a browser that closes its window hangs up
            super().handle_error(request, client_address)

    def hosts(self) -> set[str]:
        return {f"{HOST}:{self.port}", f"localhost:{self.port}"}


class Handler(BaseHTTPRequestHandler):
    server: App
    server_version = "choicegraph-ui"
    # A page keeps its few connections and asks again on them. With a new one for each of its 30 files, Windows now and
    # then has no room left for the next (ERR_NO_BUFFER_SPACE), and the page stays half loaded.
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True  # else a body waits up to 40 ms for the browser to confirm the headers

    def log_message(self, format: str, *args) -> None:
        pass  # the console is for the command's own lines

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _said(self, status: int, text: str) -> None:
        self._send(status, text.encode(), "application/json")

    def _knows(self, token: str) -> bool:
        return secrets.compare_digest(token.encode(errors="replace"), self.server.token.encode())

    def _refuse(self, status: int, why: str) -> None:
        self._said(*error(status, why))

    def _refuse_unread(self, status: int, why: str) -> None:
        """Refuse a POST and hang up: a body that is not read would pass for the next request of a kept connection."""
        self.close_connection = True
        self._refuse(status, why)
        # Closing with some of the body unread resets the connection, and on Windows the page may then lose the answer.
        # So say that no more is coming, and take in what the page still sends until it hangs up too.
        until = time.monotonic() + LINGER
        with suppress(OSError):  # it takes too long, or has hung up already
            self.connection.shutdown(socket.SHUT_WR)
            while (left := until - time.monotonic()) > 0:
                self.connection.settimeout(left)
                if not self.connection.recv(65536):
                    break

    def do_GET(self) -> None:
        if self.headers.get("Host", "") not in self.server.hosts():
            return self._refuse(HTTPStatus.FORBIDDEN, "unknown host")
        url = urlparse(self.path)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            if not self._knows(query.get("token", "")):
                return self._send(
                    HTTPStatus.FORBIDDEN,
                    b"Open the address choicegraph ui printed: it holds the token.",
                    "text/plain; charset=utf-8",
                )
            first = "start" in query or query.get("project", self.server.home) not in self.server.open
            return self._file(STATIC / ("start.html" if first else "index.html"))
        if url.path.startswith("/static/"):
            name = url.path[len("/static/") :]
            if not _PLAIN.fullmatch(
                name
            ):  # before the disk is asked: on Windows a name can be of a file on another computer
                return self._refuse(HTTPStatus.NOT_FOUND, "not found")
            return self._send_file(SHARED[name]) if name in SHARED else self._file(STATIC / name)
        if url.path.startswith("/api/"):
            if not self._knows(self.headers.get("X-Token", "")):
                return self._refuse(HTTPStatus.FORBIDDEN, "no token")
            route = url.path[len("/api/") :]
            if route.partition("/")[0] == "start":
                return self._said(*said(self.server.start.ask, route, query))
            return self._said(*(answers.to_question(route, query) if (answers := self._project()) else NOT_OPEN))
        return self._refuse(HTTPStatus.NOT_FOUND, "not found")

    def _file(self, path: Path) -> None:
        path = path.resolve()
        if not path.is_relative_to(STATIC.resolve()) or not path.is_file():
            return self._refuse(HTTPStatus.NOT_FOUND, "not found")
        self._send_file(path)

    def _send_file(self, path: Path) -> None:
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix == ".js":
            kind = "text/javascript"
        if kind.startswith("text/"):
            kind += "; charset=utf-8"
        self._send(HTTPStatus.OK, path.read_bytes(), kind)

    def do_POST(self) -> None:
        if self.headers.get("Host", "") not in self.server.hosts():
            return self._refuse_unread(HTTPStatus.FORBIDDEN, "unknown host")
        if not self._knows(self.headers.get("X-Token", "")):
            return self._refuse_unread(HTTPStatus.FORBIDDEN, "no token")
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self._refuse_unread(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "send JSON")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= MAX_BODY or "Transfer-Encoding" in self.headers:
                return self._refuse_unread(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "no size, or too large")
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("send a JSON object")
        except ValueError as exc:  # maybe of the size, and then the body is not read
            return self._refuse_unread(HTTPStatus.BAD_REQUEST, str(exc))
        route = urlparse(self.path).path.removeprefix("/api/")
        if route.partition("/")[0] == "start":
            return self._said(*said(self.server.start.do, route, body))
        self._said(*(answers.to_order(route, body) if (answers := self._project()) else NOT_OPEN))

    def _project(self) -> Answers | None:
        """The project that a page asks about."""
        return self.server.open.get(unquote(self.headers.get("X-Project", "")) or self.server.home)


def serve(
    project: str | Path | None, port: int = 0, open_browser: bool = True, flow: str | None = None, mcp: bool = False
) -> int:
    """Run the app until Ctrl-C. Prints the address with its token. project: None, or a folder that holds no project, for the
    first page, where one is opened or made. mcp: AI assistants can use the project at an address, for as long as the app runs."""
    here = Path(project or ".").resolve()
    first = here.is_dir() and not (here / PROJECT).exists()
    if first and flow:
        raise SpecError(f"--flow is of a project, and {here} holds none")
    if first and mcp:
        raise SpecError(f"--mcp connects AI assistants to a project, and {here} holds none")
    workspace = None if first else Workspace(here, flow=flow)
    try:
        app = App(workspace or here, port)
    except OSError as exc:  # most often another app that still runs there
        raise SpecError(
            f"port {port} of {HOST} can't be used ({exc.strerror}); leave --port out for a free one"
        ) from None
    at = ""
    if mcp:
        try:
            at = app.answers.assistants.serve()
        except ChoicegraphError as exc:
            app.server_close()
            raise SpecError(f"--mcp: {exc} choicegraph ui without --mcp opens the page that does this") from None
    if workspace is None:
        show(f"{mark('strong', 'choicegraph ui:')} {here} holds no project; the page opens one, or makes one")
    else:
        show(f"{mark('strong', 'choicegraph ui:')} {workspace.root}")
        app.start.recent.add(workspace.root)
    show(f"open {mark('next', app.url)}")
    if mcp:
        show(f"AI assistants: {mark('next', at)}")
        show(
            mark(
                "quiet", "Give it to your assistant once, or press Connect on the page that opens. Keep it to yourself."
            )
        )
    show(mark("quiet", "Ctrl-C stops it. The files stay the truth: edit them by hand and the page follows."))
    if workspace is not None:  # read while the browser opens
        threading.Thread(target=workspace.state, name="choicegraph-ui-warm", daemon=True).start()
    if open_browser:
        webbrowser.open(f"{app.url}#{PAGE}" if mcp and not app.answers.assistants.connected() else app.url)
    try:
        with open_apps.noted(app):
            app.serve_forever()
    except KeyboardInterrupt:
        print("stopped", file=sys.stderr)
    finally:
        app.server_close()
    return 0
