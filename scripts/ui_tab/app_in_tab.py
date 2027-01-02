"""choicegraph's no-install version, with no server: Python runs in the tab that shows it.

The tab has two workers, each with a Python and a file system of its own, as the installed app has two processes:

    the app   answers the page, as `choicegraph ui` does over HTTP (`App`)
    a run     does what `choicegraph run` does in a process of its own (`run`). It is made for one run, and stopping the run is
              ending the worker, which also gives its memory back

A phone gives a page too little memory for two, and ends one that asks for more. There the app's own Python does the run (`run_here`),
answers nothing meanwhile, and a run can't be stopped.

A run gets the project's files as they are when it starts, without the other runs, and sends back those it writes, after each line of
its progress (`Mirror`). It works in smaller pieces than elsewhere (`in_small_pieces`), which changes nothing that it chooses.
worker.js holds one or the other, and page.js passes on what they say to each other.

What a person changed leaves the tab as a zip of the project, for a choicegraph that is installed (`zipped`).
"""

from __future__ import annotations

import gc
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import time
import traceback
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import IO, Any, cast

import packed_skims

from choicegraph.errors import SpecError
from choicegraph.ui import commands
from choicegraph.ui.answers import Answers
from choicegraph.ui.background_command import Child, refuse_beside
from choicegraph.ui.data_check import Checking
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.removed_steps import NOTE
from choicegraph.ui.run_estimation import Estimating
from choicegraph.ui.run_queue import Job, Runner

Post = Callable[
    ..., None
]  # hands named things to the page: texts, numbers, and files as {path: (its bytes, when it was written)}
STOPPED = 130  # the code of a command that Ctrl-C ended
RUNS = "runs"  # the folder of the saved runs
SLOWER = 2.5  # a run here beside the page's saved run, which was made outside a browser: until a run made here tells
MADE_AGAIN = frozenset({RUNS, ".choicegraph", "__pycache__"})  # folders that no zip has: a run makes what is in them,
# but for the app's note of the steps that were taken out (NOTE)


WIRE = Path("/tmp/wire")  # where the two sides of a worker leave each other what they say (worker.js says why)


def leave(said: Mapping[str, Any], at: Path = WIRE / "out") -> None:
    """Something for the page. files: {path: (its bytes, when it was written)}, or the bytes alone."""
    files = {}
    for n, (path, file) in enumerate((said.get("files") or {}).items()):
        body, written = file if isinstance(file, tuple) else (file, 0)
        (at / str(n)).write_bytes(body)
        files[path] = n, str(written)  # a number of the page has not that many digits
    more = {"files": files} if "files" in said else {}
    (at / "said.json").write_text(json.dumps({**said, **more}), encoding="utf-8")


def given(at: Path = WIRE / "in") -> dict[str, Any]:
    """What the page said last. files: as `leave` has them, and not there when there are none."""
    said = json.loads((at / "said.json").read_text(encoding="utf-8"))
    files = {}
    for path, (n, written) in said.pop("files").items():
        files[path] = (at / str(n)).read_bytes(), int(written)
        (at / str(n)).unlink()
    return {**said, "files": files} if files else said


def _households(argv: Sequence[str], full: int) -> int | None:
    """How many households a command runs, by its --sample; None when only the run can tell."""
    text = argv[argv.index("--sample") + 1] if "--sample" in argv else "all"
    if text == "all":
        return full
    try:
        return round(full * float(text[:-1]) / 100) if text.endswith("%") else int(text)
    except ValueError:
        return None


def unpack(stored: bytes, root: str, runs: bool) -> None:
    """The project that the page came with, as files that keep when each was written. runs: with its saved runs, which a run has no use for."""

    def wanted(member: tarfile.TarInfo, to: str) -> tarfile.TarInfo | None:
        return tarfile.data_filter(member, to) if runs or Path(member.name).parts[:1] != (RUNS,) else None

    with tarfile.open(fileobj=io.BytesIO(stored), mode="r:gz") as whole:
        whole.extractall(root, filter=wanted)


def zipped(root: Path) -> bytes:
    """The project as it is now, in a folder of its name, for a choicegraph on a computer. Without the runs, whose tables only a tab
    reads (browser_replacements.py), and without a skim store that has its OMX file beside it: the first run there makes the store again.
    A store that is packed (packed_skims.py) leaves as a computer reads it."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as whole:
        for folder, inside, names in os.walk(root):
            here = Path(folder)
            stores = {p.stem for p in here.glob("*.omx") if (here / p.stem / "manifest.json").is_file()}
            inside[:] = sorted(set(inside) - MADE_AGAIN - stores)
            tight = [name for name in inside if packed_skims.beside(here / name).is_file()]
            whole.compresslevel = 1 if tight else None  # 640 MB, at three times the pace
            for name in tight:
                with whole.open((root.name / (here / name / "skims.bin").relative_to(root)).as_posix(), "w") as store:
                    packed_skims.unpack(here / name, store)
            for name in sorted(set(names) - {packed_skims.beside(here / name).name for name in tight}):
                whole.write(here / name, root.name / (here / name).relative_to(root))
        if (root / NOTE).is_file():
            whole.write(root / NOTE, root.name / NOTE)
    return out.getvalue()


def in_small_pieces(rows: int = 2**13, mb: float = 32.0) -> None:
    """Have the steps and the logsums inside them take their rows a few at a time. A chunk_mb: of the person's own goes first."""
    from choicegraph import engine
    from choicegraph.core.settings import local
    from choicegraph.core.steps import outputs

    read = local.read

    def read_here(*args: Any, **more: Any) -> local.Local:
        said = read(*args, **more)
        return said if "chunk_mb" in said.given else replace(said, chunk_mb=mb)

    local.read = read_here
    engine.LOGSUM_ROWS, outputs.STREAM_CHUNK_MB = rows, mb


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

    def for_a_run(self, *names: str) -> dict[str, Any]:
        """{files, gone}: what a run needs, which begins with the files that the page came with but no saved runs. It gets those of these
        names: its own, which it replaces or carries on, the one that the run of a scenario starts from, and one that holds its scenario."""
        self.known = self._now()
        saved = {path: Path(path).parts[1] for path in {**self.first, **self.known} if Path(path).parts[0] == RUNS}
        before = {path: about for path, about in self.first.items() if path not in saved}
        now = {path: about for path, about in self.known.items() if saved.get(path, names[0]) in names}
        return self._between(before, now)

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
    """Starts, watches and stops a run in a worker of its own. The next one that was asked for begins when that says it is over."""

    several = False

    def __init__(self, root: Path, post: Post) -> None:
        super().__init__(root)
        self.post = post
        self.mirror = Mirror(root)
        self.number = 0  # of the run: what one that was stopped still says is not of the next
        self.other: InWorker | None = None  # the command that has the worker, in place of a run
        # (what ran, households) -> the seconds that each run of the last such command took here
        self.took: dict[tuple[str, int], float] = {}

    def plan(self, args: dict) -> dict:
        return {**super().plan(args), "expected": self.expected(commands.asked(self.root, args, self.several))}

    def expected(self, asked: Sequence[commands.Command]) -> dict | None:
        """What the runs of a press of Start would take: {seconds, at_most: it is less, as the households are fewer than in
        any run that could tell, mb: what they add to the tab's memory}; None when no saved run can tell."""
        try:
            folder, metas = self._saved_runs("base")
            full, outside = int(metas[0]["households"]), float(metas[0]["seconds"]) * SLOWER
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return None
        size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e6 / len(metas)
        seconds, mb, at_most = 0.0, 0.0, False
        for command in asked:
            if "--from" in command.argv or command.argv[0] != "run":
                return None
            (thing,) = command.makes.values()
            households = _households(command.argv, full)
            if households is None:
                return None
            like = self.took.get((thing, households)) or next(
                (t for (_, n), t in self.took.items() if n == households), None
            )
            if like is None:  # none with these households: all of them take longer than fewer
                at_most |= households < full
                like = self.took.get((thing, full)) or outside * max(households / full, 1.0)
            seconds += like * command.count
            mb += size * min(households / full, 1.0) * command.count
        return {"seconds": round(seconds), "at_most": at_most, "mb": round(mb)}

    def _saved_runs(self, name: str) -> tuple[Path, list[dict]]:
        """A saved run's folder and its run.json, or that of each of its seeds."""
        from choicegraph.core.saved import runs, seeds

        folder = runs.run_folder(self.root, name)
        return folder, list(seeds.run_metas(folder).values()) or [runs.said(folder / "run.json")]

    def _record(self, job: Job) -> None:
        (name,), (thing,) = job.command.makes, job.command.makes.values()
        metas = self._saved_runs(name)[1]
        if households := metas[0].get("households"):
            self.took[thing, households] = (time.time() - job.started) / job.command.count

    def hand(self, argv: Sequence[str], *names: str) -> None:
        """Give a worker a command, with the saved runs of these names (`Mirror.for_a_run`)."""
        self.number += 1
        self.post(run=self.number, argv=list(argv), **self.mirror.for_a_run(*names))

    def _begin(self, job: Job, out: IO[bytes]) -> Going:  # type: ignore[override]
        (name,) = job.command.makes
        self.other = None
        saved = Path(str(self.root), RUNS)  # a try of a specification runs a scenario that its fit left in a saved run
        given = [Path(a).relative_to(saved).parts[0] for a in job.command.argv if Path(a).is_relative_to(saved)]
        self.hand(job.command.argv, name, *(names[0] for names in job.command.bases.values()), *given)
        return Going()

    def _watch(self, job: Job) -> None:
        """The page hears when it ends (`heard`)."""

    def heard(self, number: int, said: Mapping[str, Any]) -> None:
        """What the run, or the command in its place, says: {files, gone, text, code}, each when there is one."""
        if number == self.number and self.other is not None:
            return self.other.heard(said)
        job = self.job
        if number != self.number or job is None or not job.going():
            return
        self.mirror.take(said.get("files") or {}, said.get("gone") or [])
        if said.get("text") and job.output is not None:
            with job.output.open("a", encoding="utf-8") as f:
                f.write(said["text"])
        if said.get("code") is not None:
            self._ended(job, said["code"])

    def _ended(self, job: Job, code: int) -> None:
        cast(Going, job.proc).returncode = code
        if not code and job.command.argv[0] == "run" and "--from" not in job.command.argv:
            self._record(job)
        if code:  # a worker that was ended wrote nothing of how its runs ended
            self._settle(job, "stopped" if job.told_to_stop else "failed")
        self._over(job)

    def _interrupt(self, job: Job) -> None:
        job.told_to_stop = True
        self.post(stop=self.number)
        self._ended(job, STOPPED)

    def _settle(self, job: Job, status: str) -> None:
        """Say of the runs that still say they go how they ended, which a process that is stopped writes itself."""
        from choicegraph.core.saved import runs, seeds

        (name,) = job.command.makes
        folder = runs.run_folder(self.root, name)
        each = [seeds.folder_of(folder, k) / "run.json" for k in seeds.run_metas(folder)]
        for about in (folder / "run.json", *each, folder / seeds.FILE):
            if about.is_file() and (said := json.loads(about.read_text(encoding="utf-8"))).get("status") == "running":
                said |= {"status": status, "ended": datetime.now().astimezone().isoformat(timespec="seconds")}
                if about.name != seeds.FILE:
                    said["seconds"] = round(time.time() - job.started, 1)
                about.write_text(json.dumps(said, indent=1), encoding="utf-8")

    def _going(self, name: str | None = None) -> None:
        """Nobody else can start a run here."""


class InWorker(Child):
    """A command that is no run, started, watched and stopped in the worker that a run would have."""

    runner: TabRunner

    def begin(self, name: str, args: Sequence[str] | str, command: str) -> dict:
        refuse_beside(self.beside)
        if self.runner.running():
            raise SpecError("a run is still going; stop it first")
        with tempfile.NamedTemporaryFile(prefix="choicegraph-ui-", suffix=".txt", delete=False) as out:
            self.output = Path(out.name)
        self.proc = cast(Any, Going())
        self.name, self.command = name, command
        self.started, self.ended, self.told_to_stop = time.time(), None, False
        self.runner.other = self
        self.runner.hand(args, name)
        return self.status()

    def heard(self, said: Mapping[str, Any]) -> None:
        if not self.running():
            return
        self.runner.mirror.take(said.get("files") or {}, said.get("gone") or [])
        if said.get("text") and self.output is not None:
            with self.output.open("a", encoding="utf-8") as f:
                f.write(said["text"])
        if said.get("code") is not None:
            cast(Any, self.proc).returncode = said["code"]

    def stop(self) -> dict:
        if not self.running():
            raise SpecError(f"no {self.what.removeprefix('the ')} is going")
        self.told_to_stop = True
        self.runner.post(stop=self.runner.number)
        cast(Any, self.proc).returncode = STOPPED
        return self.status()


class TabEstimating(InWorker, Estimating):
    """`choicegraph estimate` there."""


class TabChecking(InWorker, Checking):
    """`choicegraph check --data` there."""


class App:
    def __init__(self, root: str, post: Post) -> None:
        workspace = Workspace(root)
        self.runner = workspace.runner = TabRunner(workspace.root, post)
        workspace.beside.remove(workspace.estimating)
        workspace.estimating = TabEstimating(workspace.root, self.runner, workspace.beside)
        workspace.beside.remove(workspace.checking)
        workspace.checking = TabChecking(workspace.root, self.runner, workspace.beside)
        for child in workspace.beside:
            child.runner = self.runner  # which says that nothing starts a process here
        self.answers = Answers(workspace)

    def answer(self, route: str, query: Mapping[str, str], body: str | None) -> tuple[int, str]:
        if body is None:
            return self.answers.to_question(route, query)
        return self.answers.to_order(route, json.loads(body))

    def answered(self, route: str, query: Mapping[str, str], body: str | None = None) -> dict[str, Any]:
        status, text = self.answer(route, query, body)
        return {"status": status, "files": {"text": text.encode()}}

    def zip(self, folder: str | None = None) -> tuple[str, bytes]:
        """The name of a file to download, and what is in it: the project, or one that the app saved from a scenario in this folder,
        which leaves with it."""
        root = Path(folder) if folder else self.runner.root
        body = zipped(root)
        if folder:
            shutil.rmtree(root)
        return f"{root.name}.zip", body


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


def run(
    root: str, argv: list[str], gone: list[str], post: Post, files: Mapping[str, tuple[bytes, int]] | None = None
) -> None:
    """Do the command on the project as the app has it, and say how it goes: at the end {code}."""
    mirror = Mirror(Path(root))
    mirror.take(files or {}, gone)
    code = _done(root, argv, post, lambda event, step: post(**mirror.changed()))
    post(**mirror.changed(), code=code)


def run_here(app: App, number: int, argv: list[str], post: Post) -> None:
    """The same in the app's own Python, which has the files and answers nothing until the run has ended. The page hears {doing}: the
    step it is at, and nothing at the end."""

    def heard(**said: Any) -> None:
        app.runner.heard(number, said)

    heard(code=_done(str(app.runner.root), argv, heard, lambda event, step: event == "start" and post(doing=step)))
    post(doing="")


class _Ran:
    """A run that has been made, as core.several_runs asks a process."""

    def __init__(self, code: int) -> None:
        self.returncode = code

    def poll(self) -> int:
        return self.returncode


def _in_this_python(argv: list[str], out: IO[str] | None) -> _Ran:
    """`core.several_runs.start` where no process starts: each run of `run --seeds N` is made here, one after the other. One
    that breaks is one that failed, and the others go on, as with processes."""
    from choicegraph.cli import main

    try:
        return _Ran(main(argv))
    except SystemExit as exc:
        return _Ran(exc.code if isinstance(exc.code, int) else int(exc.code is not None))
    except Exception:
        traceback.print_exc()
        return _Ran(1)
    finally:
        gc.collect()  # the next run needs the room of this one's tables


def _done(root: str, argv: list[str], post: Post, heard: Callable[[str, str], object]) -> int:
    """Do the command and give its code. heard is called with each event of its progress and the step's name."""
    from choicegraph.cli import main
    from choicegraph.core import several_runs
    from choicegraph.core.reporting import progress

    several_runs.start = _in_this_python  # type: ignore[assignment]
    note, was, out, err = progress._note, os.getcwd(), sys.stdout, sys.stderr

    def noted(event: str, **fields: object) -> None:
        note(event, **fields)
        heard(event, str(fields.get("name")))

    progress._note = noted
    os.chdir(root)
    sys.stdout = sys.stderr = _Told(post)  # type: ignore[assignment]
    try:
        return main(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else int(exc.code is not None)
    finally:
        progress._note, sys.stdout, sys.stderr = note, out, err
        os.chdir(was)
