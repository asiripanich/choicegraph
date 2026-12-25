"""A text file that several processes add lines to at once: run.log and progress.jsonl.

Elsewhere than on Windows, what is written to a file opened to add to goes to the end it has then. On Windows Python looks for
the end first and then writes there, over what another process wrote in between.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TextIO


def open_shared(path: str | Path) -> TextIO:
    """The file, to add to a line at a time. Each line goes whole to the end."""
    if sys.platform != "win32":
        return open(path, "a", encoding="utf-8", buffering=1)
    from . import win32

    return open(path, "a", encoding="utf-8", buffering=1, opener=win32.at_the_end)
