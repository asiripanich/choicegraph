"""The apps that run on this computer now, so that `choicegraph mcp` opens the one that a project has instead of a second.

Each app keeps a file with its port, its token and the projects that it has open in a folder beside the list of recent projects (first_page.recent_file), which only
its own user can read, and takes it away when it ends. One that was killed leaves its file: it does not answer, and the file goes the
next time that someone looks.
"""

from __future__ import annotations

import http.client
import json
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from ..errors import SpecError
from .first_page import recent_file

if TYPE_CHECKING:
    from .server import App

ANSWERS_IN = 2.0  # seconds that an app has to answer: it is on this computer


@dataclass(frozen=True)
class Found:
    """An app that runs, with a project that it has open. other: the folder of one that its command did not name, else ""."""

    port: int
    token: str
    other: str = ""

    @property
    def page(self) -> str:
        return f"/?token={quote(self.token)}" + (f"&project={quote(self.other, safe='')}" if self.other else "")

    @property
    def url(self) -> str:
        from .server import HOST

        return f"http://{HOST}:{self.port}{self.page}"

    def ask(self, route: str, order: Mapping[str, object] | None = None, within: float = ANSWERS_IN) -> dict:
        """What the app answers to GET /api/ROUTE, or to a POST of this order."""
        from .server import HOST

        headers = {"X-Token": self.token, "Content-Type": "application/json"}
        if self.other:
            headers["X-Project"] = quote(self.other, safe="")
        asked = http.client.HTTPConnection(HOST, self.port, timeout=within)
        try:
            if order is None:
                asked.request("GET", f"/api/{route}", headers=headers)
            else:
                asked.request("POST", f"/api/{route}", json.dumps(order), headers)
            answer = asked.getresponse()
            said = json.loads(answer.read())
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise SpecError(f"the app does not answer ({type(exc).__name__})") from None
        finally:
            asked.close()
        if answer.status != http.HTTPStatus.OK or not isinstance(said, dict):
            raise SpecError("the app does not know what it was asked: it may be of another version of choicegraph")
        return said


def _folder() -> Path:
    return recent_file().parent / "running"


def _file(app: "App") -> Path:
    return _folder() / f"{app.port}.json"


def note(app: "App") -> None:
    """Write down where the app is and which projects it has open. One that can't write its file runs all the same."""
    if not app.open:
        return
    said = {"projects": {root: its.workspace.flow for root, its in app.open.items()}, "home": app.home}
    file = _file(app)
    with suppress(OSError):
        file.parent.mkdir(parents=True, exist_ok=True)
        new = file.with_suffix(".new")
        new.unlink(missing_ok=True)  # a new file, so that its rights are those below
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump({**said, "token": app.token}, f)
        new.replace(file)


@contextmanager
def noted(app: "App") -> Iterator[None]:
    """Others find the app while it runs."""
    with suppress(OSError):
        _file(app).unlink(missing_ok=True)  # of an app that was killed
    app.noted = True
    note(app)
    try:
        yield
    finally:
        app.noted = False
        with suppress(OSError):
            _file(app).unlink(missing_ok=True)


def running() -> Iterator[tuple[Found, str, str | None]]:
    """Every project that an app on this computer has open: how to ask the app about it, its folder and its flow of `run:`."""
    for file in sorted(_folder().glob("*.json")):
        try:
            said = json.loads(file.read_text(encoding="utf-8"))
            projects, home, token, port = dict(said["projects"]), said["home"], str(said["token"]), int(file.stem)
        except (OSError, ValueError, TypeError, KeyError):  # it ends now
            continue
        have = [(Found(port, token, "" if home == root else root), root, flow) for root, flow in projects.items()]
        if have and _answers(have[0][0]):
            yield from have
        elif have:
            with suppress(OSError):
                file.unlink(missing_ok=True)


def find(project: Path, flow: str | None = None) -> Found | None:
    """An app that runs and has this project open, with this flow of `run:`; None where there is none."""
    return next((app for app, root, its in running() if root == str(project) and its == flow), None)


def _answers(app: Found) -> bool:
    from .server import HOST

    asked = http.client.HTTPConnection(HOST, app.port, timeout=ANSWERS_IN)
    try:
        asked.request("GET", app.page)
        return asked.getresponse().status == http.HTTPStatus.OK
    except (OSError, http.client.HTTPException):
        return False
    finally:
        asked.close()
