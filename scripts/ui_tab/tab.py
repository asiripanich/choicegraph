"""choicegraph's browser app with no server: Python runs in the tab that shows it.

The tab has two workers, each with a Python and a file system of its own, as the installed app has two processes:

    the app   answers the page, as `choicegraph ui` does over HTTP (`App`)
    a run     does what `choicegraph run` does in a process of its own (`run`). It is made for one run, and stopping the run is
              ending the worker, which also gives its memory back

A run gets the project's files as they are when it starts and sends back those it writes, after each line of its progress
(`Mirror`). worker.js holds one or the other, and page.js passes on what they say to each other.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import IO, Any

from choicegraph.errors import SpecError
from choicegraph.ui.answers import Answers
from choicegraph.ui.runner import Runner
from choicegraph.ui.workspace import Workspace

Post = Callable[
    ..., None
]  # hands named things to the page: texts, numbers, and files as {path: (its bytes, when it was written)}
STOPPED = 130  # the code of a command that Ctrl-C ended


class Mirror:
    """The files of a folder, and which of them changed. Both sides begin with the files that the page came with."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.first = self.known = self._now()  # as the page came, and as the other side has them

    def _now(self) -> dict[str, tuple[int, int]]:
        found = {}
        for folder, _, names in os.walk(self.root):
            for name in names:
                path = os.path.join(folder, name)
                about = os.stat(path)
                found[os.path.relpath(path, self.root)] = about.st_size, about.st_mtime_ns
        return found

    def changed(self) -> dict[str, Any]:
        """{files, gone}: what the other side needs, which had all that was sent before."""
        before, self.known = self.known, self._now()
        return self._between(before, self.known)

    def all_changed(self) -> dict[str, Any]:
        """The same for a side that has just begun."""
        return self._between(self.first, self._now())

    def _between(self, before: dict[str, tuple[int, int]], now: dict[str, tuple[int, int]]) -> dict[str, Any]:
        files = {p: ((self.root / p).read_bytes(), now[p][1]) for p in now if now[p] != before.get(p)}
        return {"files": files, "gone": [p for p in before if p not in now]}

    def take(self, files: Mapping[str, tuple[bytes, int]], gone: list[str]) -> None:
        """Make the changes of the other side."""
        self.known = {name: about for name, about in self.known.items() if name not in gone}
        for name in gone:
            (self.root / name).unlink(missing_ok=True)
            for folder in (self.root / name).parents:
                if folder == self.root or not folder.is_dir() or any(folder.iterdir()):
                    break
                folder.rmdir()
        for name, (body, at) in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            os.utime(path, ns=(at, at))
            about = os.stat(path)
            self.known[name] = about.st_size, about.st_mtime_ns


class Going:
    """A run in the other worker, as Runner asks a process."""

    pid = 0

    def __init__(self) -> None:
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self.returncode


class TabRunner(Runner):
    """Starts, watches and stops a run in a worker of its own."""

    proc: Going | None  # type: ignore[assignment]

    def __init__(self, root: Path, post: Post) -> None:
        super().__init__(root)
        self.post = post
        self.mirror = Mirror(root)
        self.number = 0  # of the run: what one that was stopped still says is not of the next

    def start(self, args: dict) -> dict:
        if args.get("memory") or args.get("workers"):
            raise SpecError(
                "a browser tab has one process, so a run can't be split here: leave memory and workers empty"
            )
        return super().start(args)

    def _begin(self, cmd: list[str], out: IO[bytes]) -> Going:  # type: ignore[override]
        self.number += 1
        self.post(run=self.number, argv=cmd[cmd.index("choicegraph") + 1 :], **self.mirror.all_changed())
        return Going()

    def heard(self, number: int, said: Mapping[str, Any]) -> None:
        """What the run says: {files, gone, text, code}, each when there is one."""
        if number != self.number or self.proc is None or self.proc.returncode is not None:
            return
        self.mirror.take(said.get("files") or {}, said.get("gone") or [])
        if said.get("text") and self.output is not None:
            with self.output.open("a", encoding="utf-8") as f:
                f.write(said["text"])
        self.proc.returncode = said.get("code")

    def stop(self) -> dict:
        if self.proc is None or self.proc.returncode is not None:
            raise SpecError("no run is going")
        self.told_to_stop = True
        self.proc.returncode = STOPPED
        self.post(stop=self.number)
        from choicegraph.core.saved import runs

        about = runs.run_folder(self.root, self.name) / "run.json"  # which a process that is stopped writes itself
        if about.is_file() and (said := json.loads(about.read_text(encoding="utf-8"))).get("status") == "running":
            said |= {"status": "stopped", "seconds": round(time.time() - self.started, 1)}
            said["ended"] = datetime.now().astimezone().isoformat(timespec="seconds")
            about.write_text(json.dumps(said, indent=1), encoding="utf-8")
        return self.status()

    def _going(self) -> None:
        """Nobody else can start a run here."""


class App:
    def __init__(self, root: str, post: Post) -> None:
        workspace = Workspace(root)
        self.runner = workspace.runner = TabRunner(workspace.root, post)
        self.answers = Answers(workspace)

    def answer(self, route: str, query: Mapping[str, str], body: str | None) -> tuple[int, str]:
        if body is None:
            return self.answers.to_question(route, query)
        return self.answers.to_order(route, json.loads(body))


class _Told:
    """Where a run prints: each text goes to the app at once."""

    encoding = "utf-8"

    def __init__(self, post: Post) -> None:
        self.post = post

    def write(self, text: str) -> int:
        if text:
            self.post(text=text)
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def run(root: str, argv: list[str], files: Mapping[str, tuple[bytes, int]], gone: list[str], post: Post) -> None:
    """Do the command on the project as the app has it, and say how it goes: at the end {code}."""
    from choicegraph.cli import main
    from choicegraph.core.reporting import progress

    mirror = Mirror(Path(root))
    mirror.take(files, gone)
    note = progress._note

    def noted(event: str, **fields: object) -> None:
        note(event, **fields)
        post(**mirror.changed())

    progress._note = noted
    os.chdir(root)
    sys.stdout = sys.stderr = _Told(post)  # type: ignore[assignment]
    try:
        code = main(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else int(exc.code is not None)
    post(**mirror.changed(), code=code)
