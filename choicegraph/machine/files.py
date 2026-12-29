"""Writing, renaming and deleting files that may be open, and paths that Windows does not take.

Windows refuses to rename, replace or delete a file that a program has open or mapped into memory, and to rename a folder
that holds one. Elsewhere it is done, and who has the file open goes on with what it was. `insist` makes the two alike as
far as this process can: it closes the skim stores that the process itself has open there. What another process has open it
cannot close, so what a run only wants out of the way goes with `delete`, which leaves it there.
"""

from __future__ import annotations

import atexit
import gc
import os
import secrets
import shutil
import sys
import tempfile
import time
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Protocol, TypeVar

T = TypeVar("T")
_LONGEST = 248  # characters of a folder's path; a file's may have 259


class Mapped(Protocol):
    """Something that maps a file in `folder` into memory. After `release` it maps the file again when it needs it."""

    folder: Path

    def release(self) -> None: ...


_MAPPED: weakref.WeakSet[Mapped] = weakref.WeakSet()
_AFTER: list[Callable[[], None]] = []  # what `once_gone` does as a garbage collection ends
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
        for it in _mapped(folder):
            it.release()
        time.sleep(wait)
    return act()


def read_text(path: Path) -> str:
    """The text of a settings file. Windows refuses to read it in the instant in which another program, or the app, puts a
    new one in its place."""
    return insist(partial(path.read_text, encoding="utf-8"), path.parent)


def write_whole(path: Path, text: str) -> None:
    """Write the file whole or not at all: a new file beside it takes its place once it is on the disk, so a full disk
    or a stop halfway leaves the old one, and who reads it meanwhile finds the old one or the new one. It keeps the
    file's mode."""
    new = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with new.open("xb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            new.chmod(path.stat().st_mode & 0o7777)
        insist(lambda: os.replace(new, path), path.parent)
    except BaseException:
        new.unlink(missing_ok=True)
        raise


def _mapped(folder: Path) -> list[Mapped]:
    """What this process maps in the folder, or did before `release`."""
    return [m for m in _MAPPED if folder.absolute() in (m.folder.absolute(), *m.folder.absolute().parents)]


def in_use(folder: Path) -> bool:
    """Whether to delete the folder takes from this process what it still reads there. Elsewhere than on Windows a mapped
    file can be read after it is deleted."""
    return sys.platform == "win32" and bool(_mapped(folder))


def once_gone(owner: object, folder: Path, act: Callable[[], None]) -> weakref.finalize:
    """`act()`, which deletes files in `folder`, when `owner`, which may map some of them, is gone or Python ends."""
    return weakref.finalize(owner, _going, folder, act)


def _going(folder: Path, act: Callable[[], None]) -> None:
    """The owner is about to go. Mostly a garbage collection takes it, with what it maps, which `insist` then no longer
    finds and which is closed only as the collection ends: on Windows `act` waits for that. As Python ends, `weakref` turns
    the collections off and the owner is still whole."""
    if sys.platform != "win32" or _mapped(folder) or not gc.isenabled():
        act()
        return
    _AFTER.append(act)
    if _collected not in gc.callbacks:
        gc.callbacks.append(_collected)
        atexit.register(_collected, "stop", {})


def _collected(phase: str, info: dict) -> None:
    while phase == "stop" and _AFTER:
        _AFTER.pop()()


def delete(path: Path) -> None:
    """Delete a file or a folder that a run is done with. Windows refuses while another process maps a file of it, by that
    name or by any other hard link to it, as the runs that start from one base run do with its road times. That file then
    stays, which takes room on the disk and stops nothing, and the rest of the folder goes."""
    act = (
        partial(shutil.rmtree, path)
        if path.is_dir() and not path.is_symlink()
        else partial(path.unlink, missing_ok=True)
    )
    try:
        insist(act, path)
    except PermissionError:
        if sys.platform != "win32":
            raise
        shutil.rmtree(path, ignore_errors=True)  # goes on past what is held, where the one above stopped


def discard(folder: str | Path) -> None:
    """Delete a temporary folder. What cannot be deleted stays, and is no error."""
    try:
        insist(lambda: shutil.rmtree(folder), Path(folder))
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)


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
        "or turn on long paths in Windows (https://learn.microsoft.com/windows/win32/fileio/maximum-file-path-limitation)"
    )
