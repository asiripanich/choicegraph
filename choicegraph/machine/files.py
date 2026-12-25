"""Renaming and deleting files that may be open, and paths that Windows does not take.

Windows refuses to rename, replace or delete a file that a program has open or mapped into memory, and to rename a folder
that holds one. Elsewhere it is done, and who has the file open goes on with what it was. `insist` makes the two alike as
far as this process can: it closes the skim stores that the process itself has open there.
"""

from __future__ import annotations

import contextlib
import gc
import os
import shutil
import sys
import tempfile
import time
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol, TypeVar

T = TypeVar("T")
_LONGEST = 248  # characters of a folder's path; a file's may have 259


class Mapped(Protocol):
    """Something that maps a file in `folder` into memory. After `release` it maps the file again when it needs it."""

    folder: Path

    def release(self) -> None: ...


_MAPPED: weakref.WeakSet[Mapped] = weakref.WeakSet()
_WAITS = (0.0, 0.1, 0.2, 0.4, 0.8)  # seconds: a virus scanner, or a program that only reads the file, soon lets go


def note_mapped(it: Mapped) -> None:
    """Say that `it` maps a file, for `insist` to close."""
    _MAPPED.add(it)


def insist(act: Callable[[], T], folder: Path) -> T:
    """`act()`, which renames, replaces or deletes files in `folder`. When Windows refuses because one is open, what this
    process maps there is released, and it is tried again. The PermissionError is raised when that does not help: another
    program has the file open."""
    for wait in _WAITS:
        try:
            return act()
        except PermissionError:
            if sys.platform != "win32":  # no right to the file, which waiting does not give
                raise
        gc.collect()  # a project that nothing uses any more may hold one
        for it in [m for m in _MAPPED if folder.absolute() in (m.folder.absolute(), *m.folder.absolute().parents)]:
            it.release()
        time.sleep(wait)
    return act()


def discard(folder: str | Path) -> None:
    """Delete a temporary folder. What cannot be deleted stays, and is no error."""
    with contextlib.suppress(OSError):
        insist(lambda: shutil.rmtree(folder), Path(folder))


@contextmanager
def scratch(prefix: str) -> Iterator[Path]:
    """A temporary folder, deleted after."""
    folder = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield folder
    finally:
        discard(folder)


def too_long(error: Exception) -> str:
    """What to add to the message of an error over a file or folder that Windows says is not there, when that is because
    its path is too long."""
    name = getattr(error, "filename", None)
    path = os.path.abspath(name) if name else ""  # with the folder that a relative one is in
    if sys.platform != "win32" or len(path) < _LONGEST:
        return ""
    return (
        f". Its path has {len(path)} characters, and Windows takes about {_LONGEST}: move the project to a shorter path, "
        "or turn on long paths in Windows (the docs' page Install says how)"
    )
