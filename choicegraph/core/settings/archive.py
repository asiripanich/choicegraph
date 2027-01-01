"""Downloading what an entry of fetch: has an address for: an archive of data files, or one file (`choicegraph fetch`).

The project names the checksum, so a version of a project gets the files that it was made with, and no others. Nothing of a file
that is not whole, or is another one, comes near the inputs: it is downloaded beside them (`part_of`), a download that broke
off goes on where it stopped, and each file moves to its place once the checksum is right. A file that is there already is left
as it is, unless it is asked for again. `.fetched.json` beside the files says which archive they are from.

An archive brings files, not links, and none whose name begins with a dot. In a folder that is not the project's own, such as one
beside it or that of --inputs-dir, it brings files of data alone (`DATA`). What is left out is named.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Callable
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlparse

from ...errors import DataError
from .fetch import Fetch

MARK = ".fetched.json"  # {name of the entry: the checksum that its files came with}
TARS, ZIPS = (".tar.gz", ".tgz", ".tar", ".tar.xz"), (".zip",)
# the endings of files that hold data and that no program runs
DATA = frozenset(
    ".arrow .cpg .csv .dbf .feather .geojson .gpkg .gz .h5 .hdf5 .md .npz .omx .parquet .prj .shp .shx .tif .tsv .txt .xlsx .zip".split()
)
WAITS = (1, 5, 20)  # seconds before each new try of one that broke off
_PIECE = 1 << 20


def bring(
    fetch: Fetch, inputs: Path, say: Callable[[str], None], again: bool = False, file: Path | None = None
) -> list[Path]:
    """The files that were not there, brought to their folder; with `again`, all of them. file: the archive, already here."""
    folder = fetch.folder(inputs)
    if not again and is_here(fetch, inputs):
        return []
    all_new = again or not has_any(fetch, inputs)
    folder.mkdir(parents=True, exist_ok=True)
    part = _own(part_of(fetch, inputs))
    if file is None:
        say(f"downloading {fetch.address}")
        _download(fetch.address, part, say)
    got = file or part
    with got.open("rb") as f:
        found = hashlib.file_digest(f, "sha256").hexdigest()
    if found != fetch.sha256:
        part.unlink(missing_ok=True)
        whose = str(file) if file else f"what is at {fetch.address}"
        raise DataError(
            f"{whose} is not the file that project.yaml names for {fetch.name}: its SHA-256 checksum is {found}, and "
            f"{fetch.sha256} was expected. No file was changed"
        )
    with tempfile.TemporaryDirectory(
        prefix=".fetching-", dir=folder
    ) as name:  # on the same disk, so that a move is quick
        _unpack(got, Path(unquote(urlparse(fetch.address).path)).name, Path(name))
        came, left = _put(Path(name), folder, fetch.here, again)
    if left:
        say(f"left out, as only data files are brought: {', '.join(left)}")
    part.unlink(missing_ok=True)
    lost = [f for f, places in fetch.paths(inputs).items() if not any(p.exists() for p in places)]
    if lost:
        raise DataError(f"{fetch.address} does not hold {', '.join(lost)}, which fetch: says it brings")
    if all_new:  # files of an older archive that were left keep its mark
        text = json.dumps({**_marks(folder), fetch.name: fetch.sha256}, indent=1)
        _own(folder / MARK).write_text(text + "\n", encoding="utf-8")
    return came


def part_of(fetch: Fetch, inputs: Path) -> Path:
    """The download so far. Its name has the checksum, so that it never goes on with another version."""
    return fetch.folder(inputs) / f".{fetch.sha256[:16]}.part"


def is_here(fetch: Fetch, inputs: Path) -> bool:
    """Whether every one of its files is there."""
    return all(any(p.exists() for p in places) for places in fetch.paths(inputs).values())


def has_any(fetch: Fetch, inputs: Path) -> bool:
    return any(p.exists() for places in fetch.paths(inputs).values() for p in places)


def is_other(fetch: Fetch, inputs: Path) -> bool:
    """Whether its files were brought here from another archive than the entry names now."""
    if not fetch.address:
        return False
    came = _marks(fetch.folder(inputs)).get(fetch.name)
    return came is not None and came != fetch.sha256 and has_any(fetch, inputs)


def _marks(folder: Path) -> dict[str, str]:
    try:
        marks = json.loads((folder / MARK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return marks if isinstance(marks, dict) else {}


def _download(address: str, part: Path, say: Callable[[str], None]) -> None:
    for wait in (*WAITS, None):
        try:
            return _go_on(address, part, say)
        except HTTPError as exc:
            if exc.code == 416:  # nothing is left to send: the checksum says whether it is whole
                return None
            if exc.code < 500 or wait is None:
                raise DataError(f"{address} answers {exc.code} {exc.reason}") from exc
        except (OSError, HTTPException) as exc:
            if wait is None:
                raise DataError(
                    f"the download of {address} broke off: {exc}. The same command goes on where it stopped"
                ) from exc
        time.sleep(wait)
    return None


def _go_on(address: str, part: Path, say: Callable[[str], None]) -> None:
    """Download what `part` does not have yet."""
    has = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": "choicegraph"} | ({"Range": f"bytes={has}-"} if has else {})
    with urllib.request.urlopen(urllib.request.Request(address, headers=headers), timeout=60) as answer:
        if answer.status != 206:  # it sends all of it again
            has = 0
        whole = has + int(answer.headers.get("Content-Length") or 0)
        told = has * 10 // whole if whole else 0
        with part.open("ab" if has else "wb") as f:
            while piece := answer.read(_PIECE):
                f.write(piece)
                has += len(piece)
                if whole and has * 10 // whole > told:
                    told = has * 10 // whole
                    say(f"  {has / 1e6:,.1f} of {whole / 1e6:,.1f} MB")
    if has < whole:
        raise OSError(f"{whole - has:,} bytes short")


def _unpack(archive: Path, name: str, to: Path) -> None:
    """The files of an archive, or the one file under its own name. No file of an archive goes outside `to`."""
    try:
        if name.endswith(TARS):
            with tarfile.open(archive) as tar:
                tar.extractall(to, filter="data")
        elif name.endswith(ZIPS):
            with zipfile.ZipFile(archive) as z:
                z.extractall(to)
        else:
            shutil.copyfile(archive, to / name)
    except (tarfile.TarError, zipfile.BadZipFile) as exc:
        raise DataError(f"{name} can't be unpacked: {exc}") from exc


def _own(path: Path) -> Path:
    """A path of ours to write to, and not what a link there leads to."""
    if path.is_symlink():
        path.unlink()
    return path


def _put(found: Path, folder: Path, project: Path, again: bool) -> tuple[list[Path], list[str]]:
    """The files that came, and the names of those that were left out."""
    came, left = [], []
    for path in sorted(p for p in found.rglob("*") if p.is_symlink() or p.is_file()):
        name = path.relative_to(found)
        there = folder / name
        in_project = there.parent.resolve().is_relative_to(project.resolve())
        if (
            path.is_symlink()
            or any(part.startswith(".") for part in name.parts)
            or not (in_project or path.suffix.lower() in DATA)
        ):
            left.append(name.as_posix())
            continue
        if there.exists() and not again:
            continue
        there.parent.mkdir(parents=True, exist_ok=True)
        path.replace(there)
        came.append(there)
    return came, left
