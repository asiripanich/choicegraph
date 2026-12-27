"""The app's HTTP server: Python's standard library, on 127.0.0.1 only.

    GET /?token=T            the page (static/index.html)
    GET /static/...          its scripts and styles
    GET /api/project         the project: name, parents, flows, lint's problems
    GET /api/steps           the run order
    GET /api/graph           the model system as the Graph screen draws it (core.lint.render.as_dict)
    GET /api/flow?name=      the run order and lint's problems of another flow of run:, for the Run screen
    GET /api/step?id=&file=  one step and its model (file: another spec the step reads)
    GET /api/calibrations    the calibrations the project can run, for the Run screen
    GET /api/calibration?name=   what one would do: its targets, what it may move, the steps it runs again (calibrations.py)
    GET /api/signature       changes when a file of the project changes; the page asks every two seconds
    GET /api/changes         what the project changes in its models and steps, one change at a time (history.py)
    GET /api/runs            the saved runs, the scenarios, and the run the app started (runner.py)
    GET /api/run?name=       one saved run: its steps, its summaries, what an edit made stale (results.py), and
                             the report of a calibration (calibration.py)
    GET /api/dashboard?base=&runs=a,b&filters={table: expression}&anyway=a   runs beside a base, for the Compare screen
    GET /api/dashboard/...   runs, reading, columns, values, rows, spread, beside: what else that screen asks (dashboard.py)
    GET /api/households?run=&sort=&page=   the households of a saved run, a page of them, for the Households screen (households.py)
    GET /api/household?run=&id=   one of them: its people, their trips and stays, its cars, and every choice behind them
    GET /api/choice?run=&id=&choice=   one of these choices: all that it was made from, and what would have changed it
    GET /api/map?run=        where the run's zones are, and what they are called
    POST /api/dashboard/segment   add a segment to segments.yaml ({name, filters, description, replace, seen}; dry: only say its lines)
    POST /api/dashboard/save      write the tables of {base, runs, segment}, as `choicegraph compare` does
    POST /api/edit           one edit of a model's files: {step, file, op, ...} (edits.py); answers the step again
    POST /api/undo           take changes back: {items: [ids]}, {step}, {all: true}, {bring_back: true};
                             open: {step, file}: answers that step again too
    POST /api/run            start `choicegraph run` ({name, flow, scenario, memory, workers}; replace: the name of a
                             saved run it may replace), or `choicegraph calibrate` ({calibration, name, sample, passes}; resume: carry on);
                             POST /api/stop stops it

Every /api request carries the token the command printed (the X-Token header), and its Host header must be this
server's own address, so another page in the browser can neither read the project nor reach the server through a
name that points here. No CORS headers are sent. The server reads nothing outside the project and its static folder.
"""

from __future__ import annotations

import json
import mimetypes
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
from urllib.parse import parse_qs, urlparse

from ..core.lint.render import GRAPH_PAGE
from ..core.reporting.colour import mark, show
from ..errors import ChoicegraphError, SpecError
from . import dashboard, households
from .workspace import Workspace

STATIC = Path(__file__).parent / "static"
# the drawing that the page of `choicegraph graph` has too, served as /static/graph/...
SHARED = {f"graph/{name}": GRAPH_PAGE / name for name in ("graph.js", "graph.css")}
HOST = "127.0.0.1"
MAX_BODY = 1_000_000  # bytes of a request: an edit is a few lines
LINGER = 2.0  # seconds that a refused request has to finish sending its body


class App(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = (
        128  # a page asks for all its files at once, and Windows refuses what the queue has no room for
    )
    allow_reuse_address = (
        sys.platform != "win32"
    )  # where it would share the port with another program that listens there

    def __init__(self, workspace: Workspace, port: int = 0, token: str | None = None) -> None:
        super().__init__((HOST, port), Handler)
        self.workspace = workspace
        self.dashboard = dashboard.Dashboard(workspace)
        self.households = households.Households(self.dashboard)
        self.token = token or secrets.token_urlsafe(24)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port}/?token={self.token}"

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

    def _json(self, value: object, status: int = HTTPStatus.OK) -> None:
        self._send(status, json.dumps(value, default=str).encode(), "application/json")

    def _knows(self, token: str) -> bool:
        return secrets.compare_digest(token.encode(errors="replace"), self.server.token.encode())

    def _refuse(self, status: int, why: str) -> None:
        self._json({"error": why}, status)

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
            return self._file(STATIC / "index.html")
        if url.path.startswith("/static/"):
            name = url.path[len("/static/") :]
            return self._send_file(SHARED[name]) if name in SHARED else self._file(STATIC / name)
        if url.path.startswith("/api/"):
            if not self._knows(self.headers.get("X-Token", "")):
                return self._refuse(HTTPStatus.FORBIDDEN, "no token")
            return self._api(url.path[len("/api/") :], query)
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

    def _api(self, route: str, query: dict[str, str]) -> None:
        ws = self.server.workspace
        try:
            if route == "project":
                return self._json(ws.project())
            if route == "steps":
                return self._json(ws.steps())
            if route == "graph":
                return self._json(ws.graph())
            if route == "flow":
                return self._json(ws.of_flow(query.get("name", "")))
            if route == "calibrations":
                return self._json(ws.calibrations())
            if route == "calibration":
                return self._json(ws.calibration(query.get("name", "")))
            if route == "step":
                return self._json(ws.step(query.get("id", ""), query.get("file") or None))
            if route == "signature":
                return self._json({"signature": ws.signature()})
            if route == "changes":
                return self._json({"changes": ws.changes()})
            if route == "runs":
                return self._json(ws.runs())
            if route == "run":
                return self._json(ws.run(query.get("name", "")))
            if route.partition("/")[0] == "dashboard":
                found = dashboard.ask(self.server.dashboard, route.partition("/")[2], query)
                if found is not None:
                    return self._json(found)
            if (said := households.ask(self.server.households, route, query)) is not None:
                return self._json(said)
        except ChoicegraphError as exc:  # a run that cannot be read: the page says why
            return self._refuse(HTTPStatus.CONFLICT, str(exc))
        except Exception as exc:
            return self._refuse(HTTPStatus.INTERNAL_SERVER_ERROR, f"{type(exc).__name__}: {exc}")
        return self._refuse(HTTPStatus.NOT_FOUND, f"no route {route}")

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
        ws = self.server.workspace
        route = urlparse(self.path).path
        try:
            if route == "/api/edit":
                args = {k: v for k, v in body.items() if k not in ("step", "file", "op")}
                return self._json(
                    ws.edit(str(body.get("step", "")), body.get("file") or None, str(body.get("op")), args)
                )
            if route == "/api/undo":
                return self._json(ws.undo(body))
            if route == "/api/run":
                return self._json(ws.runner.start(body))
            if route == "/api/stop":
                return self._json(ws.runner.stop())
            if route.startswith("/api/dashboard/"):
                done = dashboard.do(self.server.dashboard, route.removeprefix("/api/dashboard/"), body)
                if done is not None:
                    return self._json(done)
        except ChoicegraphError as exc:  # an edit that cannot be made: nothing was written
            return self._refuse(HTTPStatus.CONFLICT, str(exc))
        except Exception as exc:
            return self._refuse(HTTPStatus.INTERNAL_SERVER_ERROR, f"{type(exc).__name__}: {exc}")
        return self._refuse(HTTPStatus.NOT_FOUND, f"no route {route}")


def serve(project: str | Path, port: int = 0, open_browser: bool = True, flow: str | None = None) -> int:
    """Run the app until Ctrl-C. Prints the address with its token."""
    workspace = Workspace(project, flow=flow)
    try:
        app = App(workspace, port)
    except OSError as exc:  # most often another app that still runs there
        raise SpecError(
            f"port {port} of {HOST} can't be used ({exc.strerror}); leave --port out for a free one"
        ) from None
    show(f"{mark('strong', 'choicegraph ui:')} {workspace.root}")
    show(f"open {mark('next', app.url)}")
    show(mark("quiet", "Ctrl-C stops it. The files stay the truth: edit them by hand and the page follows."))
    threading.Thread(
        target=workspace.state, name="choicegraph-ui-warm", daemon=True
    ).start()  # read while the browser opens
    if open_browser:
        webbrowser.open(app.url)
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        print("stopped", file=sys.stderr)
    finally:
        app.server_close()
    return 0
