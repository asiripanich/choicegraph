"""The folder of the project, opened in Finder, File Explorer or the file manager of Linux.

    said(folder)    what the page shows: {"path", "shown": the path as people write it, "why": why it can't be opened from here,
                    "" where it can}
    opened(folder)  opens it, or says why not

Only the folder of a project that is open is ever given here: a page names none. Where no window can open, or it would open on
another computer than the reader's, the page shows the path to copy.
"""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from shutil import which

from ..errors import SpecError

SOON = 2.0  # seconds in which a program that can't open the folder has said so


def shown(folder: Path) -> str:
    """A folder as people write it, from their own."""
    with suppress(ValueError, RuntimeError):
        return str(Path("~") / folder.relative_to(Path.home()))
    return str(folder)


def said(folder: Path) -> dict:
    return {"path": str(folder), "shown": shown(folder), "why": _why_not()}


def opened(folder: Path) -> dict:
    if why := _why_not():
        raise SpecError(why)
    if not folder.is_dir():
        raise SpecError("The folder is not there any more.")
    try:
        if sys.platform == "win32":
            os.startfile(
                f"{folder}{os.sep}"
            )  # without the \ it could start a program beside it, X.exe for the folder X
        elif _tell(_command(folder)):
            raise SpecError("The folder did not open.")
    except OSError as exc:
        raise SpecError(f"The folder did not open: {exc.strerror or exc}.") from None
    return said(folder)


def _why_not() -> str:
    if os.environ.get("SSH_CONNECTION"):
        return "The app runs on another computer, so the folder can't be opened here."
    if sys.platform in ("win32", "darwin"):
        return ""
    screen = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    return "" if screen and which("xdg-open") else "The folder can't be opened from here."


def _command(folder: Path) -> list[str]:
    # Finder is named, as a folder called X.app would be started as a program
    return ["open", "-a", "Finder", str(folder)] if sys.platform == "darwin" else ["xdg-open", str(folder)]


def _tell(command: list[str]) -> int:
    """Run it; its exit code, 0 for one that goes on, as a file manager may for as long as its window is open."""
    quiet = subprocess.DEVNULL
    proc = subprocess.Popen(command, stdin=quiet, stdout=quiet, stderr=quiet, start_new_session=True)
    try:
        return proc.wait(SOON)
    except subprocess.TimeoutExpired:
        return 0
