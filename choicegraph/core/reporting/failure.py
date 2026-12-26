"""Where a run stopped: the step, the block or phase it ran in, and the line of the project's own Python.

An error raised in a step is marked as it leaves the step (`Progress.step` calls `mark`). In a run in blocks the
process that failed sends the mark to the hub beside the error (`packed`, `unpacked`), because a traceback does not
cross a pipe. `report` is what `choicegraph run` prints:

    FAILED in block 1, step 28 of 46: activitysim.cost_per_mile
      packages/activitysim/mine.py, line 2, in cost_per_mile
        return households["no_such_column"]
      ColumnNotFoundError: "no_such_column" not found

An error that no step raised, such as a misspelt step name, is `stopped: ` and its text.
"""

from __future__ import annotations

import pickle
import sysconfig
import traceback
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ...errors import DataError, SpecError, TeamError
from .colour import mark as mark_text  # `mark` here is of an error

if TYPE_CHECKING:
    from .progress import At

_MARK = "_choicegraph_failure"
_PACKAGE = Path(__file__).resolve().parents[2]
_STARTERS = _PACKAGE / "extensions" / "activitysim" / "projects"  # projects, though they ship in the package
_LIBRARIES = tuple(
    {Path(p).resolve() for k in ("stdlib", "platstdlib", "purelib", "platlib") if (p := sysconfig.get_path(k))}
)


@dataclass(frozen=True)
class Failure:
    error: str  # what the error says
    expected: bool  # the text alone tells the user what to do, so the traceback is not offered
    code: tuple[str, int, str, str] | None = None  # the project's own Python: file, line, function, source line
    trace: str | None = None  # the whole traceback, of the process that failed
    step: str | None = None  # activitysim.trip_mode_choice; None: outside a step
    number: int | None = None  # its number in the package
    total: int | None = None  # the package's steps
    place: str | None = None  # block 2; shared phase; pass 3, block 2; None: a run in one piece

    @property
    def plain(self) -> bool:
        """The error's text says all: where it was raised would not help (an input file that is not there, whichever
        process looked for it)."""
        return self.step is None and self.code is None and (self.expected or self.place is None)

    @property
    def where(self) -> str:
        """block 1, step 28 of 46"""
        step = f"step {self.number} of {self.total}" if self.step else None
        return ", ".join(p for p in (self.place, step) if p)


def of(exc: BaseException) -> Failure:
    """What is known of where `exc` was raised."""
    return getattr(exc, _MARK, None) or _read(exc)


def mark(exc: BaseException, **known: str | int | None) -> None:
    """Add to what the error says of where it was raised (`step`, `number`, `total`, `place`). What it says already
    stays: the innermost knows best."""
    has = of(exc)
    _put(exc, replace(has, **{k: v for k, v in known.items() if getattr(has, k) is None}))  # type: ignore[arg-type]


def packed(exc: BaseException) -> tuple[Failure, BaseException]:
    """In the process that failed: what to send the hub, the mark with the traceback, and the error (another in its
    place when it cannot cross the pipe)."""
    found = replace(of(exc), trace="".join(traceback.format_exception(exc)))
    try:
        pickle.loads(pickle.dumps(exc))
    except Exception:  # whatever its class does when it is copied
        return found, TeamError(found.error)
    return found, exc


def unpacked(found: Failure, exc: BaseException) -> BaseException:
    """In the hub: the error, marked as the process that failed marked it."""
    _put(exc, found)
    return exc


def died(what: str, exitcode: int | None, place: str | None, at: At | None) -> BaseException:
    """The error of a process that ended without a word, in the step `at` it had said it started."""
    exc = TeamError(f"{what} died (exit code {exitcode}); it may have run out of memory")
    if at is not None:
        mark(exc, step=at.step, number=at.number, total=at.total)
    mark(exc, place=place)
    return exc


def report(exc: BaseException, root: str | Path | None = None) -> str:
    """What `choicegraph run` prints of an error, with marks (core.reporting.colour). root: the project's folder, for a
    short file name."""
    found = of(exc)
    if found.plain:
        return f"{mark_text('bad', 'stopped:')} {found.error}"
    said = "FAILED" + (f" in {found.where}" if found.where else "") + (":" if found.step else "")
    lines = [mark_text("bad", said) + (f" {mark_text('strong', found.step)}" if found.step else "")]
    if found.code is not None:
        file, line, name, source = found.code
        lines.append(f"  {mark_text('strong', f'{_short(file, root)}, line {line}')}, in {name}")
        if source:
            lines.append(f"    {mark_text('quiet', source)}")
    return "\n".join([*lines, *(f"  {text}" for text in found.error.splitlines())])


def summary(exc: BaseException) -> str:
    """The error in run.json: activitysim.cost_per_mile (block 1, step 28 of 46): ColumnNotFoundError: ..."""
    found = of(exc)
    if found.step:
        return f"{found.step} ({found.where}): {found.error}"
    return found.error if found.plain or not found.where else f"{found.where}: {found.error}"


def trace(exc: BaseException) -> str:
    """The whole traceback, of the process that failed."""
    return of(exc).trace or "".join(traceback.format_exception(exc))


# --------------------------------------------------------------------------- reading an error
def _put(exc: BaseException, found: Failure) -> None:
    try:
        setattr(exc, _MARK, found)
    except AttributeError:  # an error with __slots__ keeps no mark
        pass


def _read(exc: BaseException) -> Failure:
    """What the error itself says. One written for the user (a SpecError, a DataError, a message choicegraph raises
    as a KeyError or a ValueError) is its text alone; any other has its type's name, without which 'zone' says
    nothing."""
    text = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
    ours = isinstance(exc, (KeyError, ValueError, FileNotFoundError)) and " " in text and _raised_by_us(exc)
    if ours or isinstance(exc, (SpecError, DataError, TeamError)):
        return Failure(text, expected=True, code=_own_code(exc))
    name = type(exc).__name__
    return Failure(f"{name}: {exc}" if str(exc) else name, expected=False, code=_own_code(exc))


def _raised_by_us(exc: BaseException) -> bool:
    frames = traceback.extract_tb(exc.__traceback__)
    return bool(frames) and Path(frames[-1].filename).resolve().is_relative_to(_PACKAGE) and not _is_own(frames[-1])


def _own_code(exc: BaseException) -> tuple[str, int, str, str] | None:
    """The deepest line of the traceback that is neither choicegraph's nor a library's: the project's own Python. When
    the error has none, that of the error it was raised from."""
    seen: set[int] = set()
    at: BaseException | None = exc
    while at is not None and id(at) not in seen:
        seen.add(id(at))
        for frame in reversed(traceback.extract_tb(at.__traceback__)):
            if _is_own(frame):
                return frame.filename, frame.lineno or 0, frame.name, (frame.line or "").strip()
        at = at.__cause__ or at.__context__
    return None


def _is_own(frame: traceback.FrameSummary) -> bool:
    if frame.filename.startswith("<"):
        return False
    path = Path(frame.filename).resolve()
    if path.is_relative_to(_PACKAGE):
        return path.is_relative_to(_STARTERS)
    return not any(path.is_relative_to(folder) for folder in _LIBRARIES)


def _short(file: str, root: str | Path | None) -> str:
    path = Path(file).resolve()
    if root is not None and path.is_relative_to(Path(root).resolve()):
        return path.relative_to(Path(root).resolve()).as_posix()
    return file
