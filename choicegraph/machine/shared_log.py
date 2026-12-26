"""A text file that several processes add lines to at once: run.log and progress.jsonl.

Elsewhere than on Windows, what is written to a file opened to add to goes to the end it has then. On Windows Python looks for
the end first and then writes there, over what another process wrote in between.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path


class Log(io.TextIOWrapper):
    """The file. Once it cannot be written, as on a full disk, it takes no more, and that is no error: the program goes on,
    or stops at something that it could not save, whose error is the one to show. `lost` says why."""

    lost: OSError | None = None

    def write(self, text: str) -> int:
        if self.lost is None:
            try:
                return super().write(text)
            except OSError as exc:
                self.lost = exc
        return len(text)

    def flush(self) -> None:
        if self.lost is None:
            try:
                super().flush()
            except OSError as exc:
                self.lost = exc

    def close(self) -> None:
        try:
            super().close()
        except OSError as exc:  # it writes what is left first; the file is closed all the same
            self.lost = self.lost or exc


def open_shared(path: str | Path) -> Log:
    """The file, to add to a line at a time. Each line goes whole to the end."""
    if sys.platform != "win32":
        return Log(open(path, "ab"), encoding="utf-8", line_buffering=True)
    from . import win32

    return Log(open(path, "ab", opener=win32.at_the_end), encoding="utf-8", line_buffering=True)
