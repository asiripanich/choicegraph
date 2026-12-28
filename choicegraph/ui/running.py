"""The apps that run on this computer now, so that `choicegraph mcp` opens the one that a project has instead of a second.

Each app keeps a file with its address and its token in a folder beside the list of recent projects (start.recent_file), which only
its own user can read, and takes it away when it ends. One that was killed leaves its file: it does not answer, and the file goes the
next time that someone looks.
"""

from __future__ import annotations

import http.client
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from .start import recent_file

if TYPE_CHECKING:
    from .server import App

ANSWERS_IN = 2.0  # seconds that an app has to answer: it is on this computer


def _folder() -> Path:
    return recent_file().parent / "running"


@contextmanager
def noted(app: "App") -> Iterator[None]:
    """Others find the app while it runs. One that can't write its file runs all the same."""
    file = _folder() / f"{app.port}.json"
    said = {"project": app.home, "flow": app.answers.workspace.flow, "token": app.token} if app.home else None
    with suppress(OSError):
        file.unlink(missing_ok=True)  # of an app that was killed: a new file, so that its rights are those below
        if said:
            file.parent.mkdir(parents=True, exist_ok=True)
            with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
                json.dump(said, f)
    try:
        yield
    finally:
        if said:
            with suppress(OSError):
                file.unlink(missing_ok=True)


def address(project: Path, flow: str | None = None) -> str | None:
    """The address of an app that runs on this project, with this flow of `run:`; None where there is none."""
    from .server import HOST

    for file in sorted(_folder().glob("*.json")):
        try:
            said = json.loads(file.read_text(encoding="utf-8"))
            its, its_flow, token, port = str(said["project"]), said["flow"], str(said["token"]), int(file.stem)
        except (OSError, ValueError, TypeError, KeyError):  # it ends now, or starts
            continue
        if its != str(project) or its_flow != flow:
            continue
        page = f"/?token={quote(token)}"
        if _answers(HOST, port, page):
            return f"http://{HOST}:{port}{page}"
        with suppress(OSError):
            file.unlink(missing_ok=True)
    return None


def _answers(host: str, port: int, page: str) -> bool:
    asked = http.client.HTTPConnection(host, port, timeout=ANSWERS_IN)
    try:
        asked.request("GET", page)
        return asked.getresponse().status == http.HTTPStatus.OK
    except (OSError, http.client.HTTPException):
        return False
    finally:
        asked.close()
