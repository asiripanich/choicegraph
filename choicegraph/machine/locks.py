"""Locks on files, which processes that do the same work take one after another. The operating system drops a lock when its
process ends, however it ends, so a killed process never blocks the rest.
"""

from __future__ import annotations

import errno
import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _try_lock(fd: int, wait: bool) -> bool:
    """Take the exclusive lock on the file fd, waiting for it if `wait`; whether it was taken."""
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                if not wait:
                    return False
                time.sleep(0.1)
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        return True
    except BlockingIOError:
        return False
    except OSError as error:
        if error.errno in (errno.ENOLCK, errno.EOPNOTSUPP):  # a network drive without locks: go on as if alone
            return True
        raise


@contextmanager
def lock_file(path: Path, waiting=None, mode: int = 0o600) -> Iterator[None]:
    """Hold an exclusive lock on the file at `path`, which is made if need be and stays when the lock is released.
    `waiting()` is called once if the lock is taken already, before the wait."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, mode)
    try:
        if not _try_lock(fd, wait=False):
            if waiting is not None:
                waiting()
            _try_lock(fd, wait=True)
        yield
    finally:
        os.close(fd)  # closing the file releases the lock


@contextmanager
def lock_if_free(path: Path, mode: int = 0o600) -> Iterator[bool]:
    """Hold an exclusive lock on the file at `path`, as `lock_file` does, unless it is taken: then False, at once."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, mode)
    try:
        yield _try_lock(fd, wait=False)
    finally:
        os.close(fd)
