"""File and line for spec errors.

An error names where it is in the spec the way the spec reads, as a dotted path before
its first colon: ``tour_mode.nests.auto: ...`` or ``travel.steps[2]: ...``. When a
spec file fails to load or compile, :func:`at_file` finds the deepest key of that path
in the YAML and puts the file and line in front of the message:
``packages/travel/models/tour_mode.yaml:41: tour_mode.nests.auto: ...``. A message
that names no key there gets the file alone.
"""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import yaml

from ._yaml import compose
from .errors import SpecError

_TOKEN = re.compile(r"\[(\d+)\]|([^.\[\]]+)")
_held: ContextVar[list[tuple[SpecError, bool]] | None] = ContextVar("choicegraph_held_errors", default=None)


@functools.lru_cache(maxsize=512)
def key_lines(text: str) -> dict[tuple, int]:
    """The 1-based line of every key and list item in a YAML document, by its path. Worked out once for a text, as a
    run reads its packages several times: everyone who asks gets the same mapping, to read and never change."""
    out: dict[tuple, int] = {}
    try:
        root = compose(text)
    except yaml.YAMLError:
        return out

    def walk(node, path: tuple) -> None:
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                key = path + (str(k.value),)
                out[key] = k.start_mark.line + 1
                walk(v, key)
        elif isinstance(node, yaml.SequenceNode):
            for i, v in enumerate(node.value):
                key = path + (i,)
                out[key] = v.start_mark.line + 1
                walk(v, key)

    if root is not None:
        walk(root, ())
    return out


def _tokens(message: str) -> list:
    """The key path a message starts with: its leading `a.b[2]: c:` parts, and the first
    word of the first part that holds a space (`travel.steps[2] make_tours: ...`)."""
    words = []
    for part in message.split(": "):
        part = part.strip()
        if " " in part:
            words.append(part.split(" ", 1)[0])
            break
        words.append(part)
    return [int(i) if i else name for w in words for i, name in _TOKEN.findall(w)]


def locate(message: str, lines: dict[tuple, int]) -> tuple[int, int] | None:
    """(depth, line) of the deepest YAML key the message's path names, or None."""
    tokens = _tokens(message)
    best: tuple[int, int] | None = None
    for start in range(len(tokens)):
        path: tuple = ()
        for t in tokens[start:]:
            if path + (t,) not in lines:
                break
            path += (t,)
        if path and (best is None or len(path) > best[0]):
            best = (len(path), lines[path])
    return best


def shown(path: str | Path) -> str:
    """A path as messages show it: relative to the working folder when it is inside
    it, with "/" as the project's files write it, the whole path otherwise."""
    try:
        rel = Path(os.path.relpath(path))
    except ValueError:  # another drive on Windows
        rel = Path("..")
    return str(Path(path).resolve()) if rel.parts[:1] == ("..",) else rel.as_posix()


def located(error: SpecError, files: list[Path]) -> SpecError:
    """The error with the file and line of the YAML key it names in front of its message."""
    message = str(error)
    found = None
    for f in files:
        try:
            hit = locate(message, key_lines(f.read_text(encoding="utf-8")))
        except OSError:
            continue
        if hit is not None and (found is None or hit[0] > found[1][0]):
            found = (f, hit)
    return placed(error, files[0], None) if found is None else placed(error, found[0], found[1][1])


def placed(error: SpecError, file: str | Path, line: int | None, end: str = "") -> SpecError:
    """The error with this file and line in front of its message, and `end` after it."""
    where = f"{shown(file)}:{line}" if line else shown(file)
    message = str(error) + end
    name, _, rest = message.partition(": ")
    if rest and f"/{Path(file).as_posix()}".endswith(f"/{name}"):  # "calibrations/modes/calibration.yaml: ..."
        message = rest  # names its file already
    try:
        new = type(error)(f"{where}: {message}")  # a subclass stays itself, so its catchers still match
    except TypeError:
        new = SpecError(f"{where}: {message}")
    new.file, new.line = str(file), line  # type: ignore[attr-defined]
    return new


def hold(error: SpecError, sure: bool = True) -> None:
    """An error known before a file is read. What reads the file goes first, as its own error says more of what
    belongs there; when it has none, the `at_file` around it raises this one. sure: False for what is an error only
    when the reader stumbles over it."""
    held = _held.get()
    if held is not None:
        held.append((error, sure))
    elif sure:
        raise error


@contextmanager
def at_file(*files: str | Path | None) -> Iterator[None]:
    """Spec errors raised inside name the file (the first given, or the one whose keys
    they name) and line. An error that already names its file is left as it is. Without one, an error
    held inside is raised (`hold`)."""
    paths = [Path(f) for f in files if f is not None]
    held: list[tuple[SpecError, bool]] = []
    token = _held.set(held)
    try:
        yield
    except SpecError as exc:
        if not paths or getattr(exc, "file", None):
            raise
        raise located(exc, paths) from exc
    except Exception:
        if held:
            raise held[0][0] from None
        raise
    finally:
        _held.reset(token)
    for error, sure in held:
        if sure:
            raise error
