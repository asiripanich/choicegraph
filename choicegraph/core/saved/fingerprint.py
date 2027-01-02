"""What a run read besides the files that its steps name: the inputs, the skims, and the Python that made it.

`resume` keeps what each step read. A person who types `--from` knows what else they changed; a scenario that takes steps from
another run by itself (core.reused_steps) has nobody to ask, so a run keeps these too, as it starts, and one of them that is not as it
was makes every step run:

    run.json state.inputs  {"<file>": "<bytes> <time> <sha256>"}: the files under inputs:, and the one of sample:. Of a project
                           with Python that reads the data in (data:, or python: under inputs:), every file of the inputs
                           folder too, without the hash: nobody can say which of them it opens
    run.json state.python  {"<file>": "<sha256>"}: every .py file of the project and of those it extends
    run.json state.engine  "<sha256>" of choicegraph's own Python, which the version does not tell in a working copy, and of
                           the versions of Python and of the libraries that work out its numbers
    run.json state.logs    whose reasons the choice log keeps, and whether it has the margins
    run.json state.skims   the digest of the skim stores (core.saved.run_state)

A file with the size and the time that it had is not read again. What this cannot see: a file that the project's own code opens
by a name that nothing in the project's files says, outside the inputs folder.
"""

from __future__ import annotations

import functools
import hashlib
import os
import platform
from collections.abc import Iterator, Mapping
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING

from ...skimstore import MANIFEST
from ..world.inputs import sample_file, table_file
from ..world.skim_catalog import inputs_folder
from . import resume, runs

if TYPE_CHECKING:
    from ..settings.project_settings import ProjectDecl

ENGINE = Path(__file__).resolve().parents[2]
# folders of a project that hold no code of it
ELSEWHERE = {"runs", "inputs", "outputs", "benchmarks", "node_modules", "site-packages", "__pycache__"}
LIBRARIES = ("numba", "numpy", "polars")  # which work out its numbers
KEYS = ("logs", "inputs", "python", "engine")  # of run.json's state
UNKNOWN = "it kept no record of its inputs and code"


def of(decl: ProjectDecl, options: Mapping[str, object], logs: str) -> dict[str, object]:
    """What run.json keeps of a run that starts now. logs: what its choice log keeps beside the choices."""
    return {
        "logs": logs,
        "inputs": {name: _stamp(path, whole) for name, (path, whole) in _inputs(decl, options).items()},
        "python": _python(decl),
        "engine": _engine(),
    }


def changed(saved: Mapping, decl: ProjectDecl, options: Mapping[str, object], logs: str, skims: str | None) -> str:
    """What is not as the run of this record (run.json's state) read it, in words; empty when nothing is. skims: the digest of
    the skim stores now."""
    if not set(KEYS) <= saved.keys():
        return UNKNOWN
    if saved["logs"] != logs:
        return f"its choice log has {saved['logs']}, and this one {logs}"
    if saved["engine"] != _engine():
        return "choicegraph's own code, or a library that it uses, changed since"
    now = _inputs(decl, options)
    for name in sorted({*saved["inputs"], *now}):
        if name not in saved["inputs"]:
            return f"{name} is new since"
        if name not in now or not now[name][0].is_file():
            return f"{name} is gone since"
        if not _same(saved["inputs"][name], *now[name]):
            return f"{name} changed since"
    code = _python(decl)
    if other := sorted(f for f in {*saved["python"], *code} if saved["python"].get(f) != code.get(f)):
        return f"{other[0]} changed since"
    if saved.get("skims") != skims:
        return "the skims changed since"
    if skims is None and decl.skims and not decl.data:  # the store is not made, so nobody can say what was read
        return "nobody can say whether the skims are the same"
    return ""


def _inputs(decl: ProjectDecl, options: Mapping[str, object]) -> dict[str, tuple[Path, bool]]:
    """{how it is named: (where it is, whether its content counts and not its time alone)} of the files that a run reads in."""
    given = dict(options)
    files = {table_file(entry, decl.root, given): True for entry in decl.inputs.values() if entry.file}
    if (ids := sample_file(given, decl.root)) is not None:
        files[ids] = True
    if decl.data or any(entry.python for entry in decl.inputs.values()):
        for path in _files(inputs_folder(decl.root, given), ""):
            files.setdefault(path, False)
    return {runs.in_project(path, decl.root): (path, whole) for path, whole in files.items()}


def _files(folder: Path, suffix: str, but: frozenset[str] = frozenset()) -> Iterator[Path]:
    """The files under a folder whose names end so, but for hidden ones and those in folders of the names in `but`."""
    for top, folders, names in os.walk(folder):
        folders[:] = sorted(f for f in folders if not f.startswith(".") and f not in but)
        if MANIFEST in names:  # a skim store, which has a digest of its own; runs make files in its folders too
            folders.clear()
            continue
        yield from (Path(top, name) for name in sorted(names) if name.endswith(suffix) and not name.startswith("."))


def _stamp(path: Path, whole: bool) -> str:
    try:
        about = path.stat()
    except OSError:  # whoever loads it says so
        return "gone"
    said = f"{about.st_size} {about.st_mtime_ns}"
    return f"{said} {_hash(path)}" if whole else said


def _same(was: str, path: Path, whole: bool) -> bool:
    about = path.stat()
    size, time, *digest = was.split()
    if size == str(about.st_size) and time == str(about.st_mtime_ns):
        return True
    return bool(whole and digest) and size == str(about.st_size) and digest[0] == _hash(path)


def _hash(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _python(decl: ProjectDecl) -> dict[str, str]:
    """The hash of each .py file of the project and of those it extends, but for the extensions that come with choicegraph."""
    out = {}
    for folder in decl.folders:
        if not folder.resolve().is_relative_to(ENGINE):
            for path in _files(folder, ".py", frozenset(ELSEWHERE)):
                out[runs.in_project(path, decl.root)] = resume.sha256_of(path)
    return out


@functools.cache
def _engine() -> str:
    """The hash of choicegraph's code but for the app's, and of what it runs on, as they are when first asked."""
    on = [platform.python_version(), platform.machine(), *map(_version, LIBRARIES)]
    said = hashlib.sha256(" ".join(on).encode())
    for path in _files(ENGINE, ".py", frozenset({"__pycache__", "ui", "chat"})):
        said.update(path.relative_to(ENGINE).as_posix().encode())
        said.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return said.hexdigest()[:16]


def _version(library: str) -> str:
    try:
        return f"{library} {metadata.version(library)}"
    except metadata.PackageNotFoundError:  # the app in a browser tab has no numba
        return f"no {library}"
