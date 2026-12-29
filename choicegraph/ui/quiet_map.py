"""The quiet map under the zones, as the page asks for it (core.diary.quiet): whether the project has one of a region, getting it
once the reader has pressed for it, and what there is to draw.

It is fetched by a thread of the app and by no command, as it is a thing of the page alone: no model reads it, and a run does not know
of it. While a run goes it may be fetched too.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..errors import ChoicegraphError, SpecError

if TYPE_CHECKING:
    from ..core.diary.quiet import Box
    from .workspace import Workspace


class _Fetch:
    """One of them, from its start until another takes its place."""

    def __init__(self, box: Box, file: Path) -> None:
        self.here, self.of, self.began, self.failed = 0, 0, time.monotonic(), ""
        self.stop = threading.Event()
        self._thread = threading.Thread(
            target=self._get, args=(box, file), name="choicegraph-ui-quiet-map", daemon=True
        )
        self._thread.start()

    @property
    def goes(self) -> bool:
        return self._thread.is_alive() and not self.stop.is_set()

    def _get(self, box: Box, file: Path) -> None:
        from ..core.diary import quiet

        try:
            quiet.get(box, file, self._told, self.stop)
        except quiet.Stopped:
            pass
        except Exception as exc:  # whatever it is, the page has to say it: nobody waits for this thread
            self.failed = str(exc) if isinstance(exc, (ChoicegraphError, OSError)) else f"{type(exc).__name__}: {exc}"

    def _told(self, here: int, of: int) -> None:
        self.here, self.of = here, of


class QuietMap:
    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self._lock = threading.Lock()
        self._last: _Fetch | None = None

    def status(self, box: Box) -> dict:
        """here: {streets, credit, size, made}, of the map that this region has, or None; going: {here, of, seconds} while one is
        fetched; failed: why the last one did not come; can: whether this app is able to fetch one."""
        from ..core.diary import quiet

        file, last, here, going = self._kept(box), self._last, None, None
        if file is not None:
            its, at = quiet.about(file), file.stat()
            here = {"streets": its.streets, "credit": its.credit, "size": at.st_size, "made": f"{at.st_mtime_ns:x}"}
        if last is not None and last.goes:
            going = {"here": last.here, "of": last.of, "seconds": round(time.monotonic() - last.began)}
        failed = "" if last is None or going else last.failed
        return {"here": here, "going": going, "failed": failed, "can": sys.platform != "emscripten"}

    def drawn(self, box: Box) -> str:
        """The map of this region, as JSON: {box, layers}."""
        from ..core.diary import quiet

        file = self._kept(box)
        if file is None:
            raise SpecError("the quiet map of this region is not here yet")
        return f'{{"box": {json.dumps(quiet.about(file).box)}, "layers": {quiet.drawn(file)}}}'

    def start(self, box: Box) -> dict:
        from ..core.diary import quiet

        quiet.around(box)  # which says no to a region that can have none
        with self._lock:
            if self._last is None or not self._last.goes:
                self._last = _Fetch(box, self.workspace.root / quiet.FILE)
        return self.status(box)

    def stop(self, box: Box) -> dict:
        if self._last is not None:
            self._last.stop.set()
        return self.status(box)

    def _kept(self, box: Box) -> Path | None:
        from ..core.diary import quiet

        loaded = self.workspace.state().loaded
        folders = [layer.folder for layer in loaded.decl.chain] if loaded is not None else [self.workspace.root]
        return quiet.kept(folders, box)


def box_of(given: Mapping[str, Any]) -> Box:
    """The region that the page is about: `box`, its west, south, east and north."""
    try:
        west, south, east, north = map(float, str(given.get("box", "")).split(","))
    except ValueError:
        raise SpecError("box is four numbers: west, south, east, north") from None
    return west, south, east, north
