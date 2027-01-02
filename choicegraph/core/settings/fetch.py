"""fetch: of project.yaml: what brings the project's data files, for `choicegraph check`, a run and the app to show when
a file is not there (core.check.missing_files). An entry has a command of its own, which runs only when asked for (`choicegraph fetch
--run`, or the app once its reader has said so: ui/fetch_files.py), or the address of an archive, which `choicegraph fetch` downloads (core.settings.download).

    fetch:
      the example's data:                       # what it brings, as a message names it
        files: [land_use, households, skims.omx]   # as inputs: and skims: name them
        command: curl -fsSL --create-dirs --output-dir {inputs} --remote-name-all "https://..."
      the survey:
        files: [tours, trips]
        from: https://example.org/survey-1.tar.gz   # or one file that is no archive
        sha256: 5150722695af...                     # its checksum: any other file is refused
        to: "{here}/inputs"                         # the folder that it goes to; left out: {inputs}

A command is shown whole, so that it can be pasted in any folder. In it, {inputs} is the run's inputs folder, {here} the
folder of the project.yaml that has the entry, and {python} the Python that choicegraph runs on; a path that follows
one of them counts from there, and any other brace stays as it is. The entries of a project that this one extends stay,
and `null` takes one out.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ...errors import DataError, SpecError

KEY = "fetch"
TABLES = (".csv", ".parquet")  # the endings that a table's file may be named without
_PLACE = re.compile(r"\{(inputs|here|python)\}([^\s\"']*)")


@dataclass(frozen=True)
class Fetch:
    """One entry of fetch:."""

    name: str  # what it brings: "the example's data"
    files: tuple[str, ...]
    command: str  # "" of one that has an address
    here: Path  # the folder of the project.yaml that has the entry
    address: str = ""
    sha256: str = ""
    to: str = "{inputs}"  # the folder that what is at the address goes to

    def shown(self, inputs: Path, quote: Callable[[str], str] | None = None) -> str:
        """The command with its places filled in, each a whole path. quote: as another shell than a reader's takes them."""
        if self.address:
            quote = quote or quoted
            return f"{quote(sys.executable)} -m choicegraph {' '.join(map(quote, self.asked(inputs)))}"
        places = {"inputs": str(Path(inputs).resolve()), "here": str(self.here.resolve()), "python": sys.executable}

        def put(found: re.Match) -> str:
            return (quote or quoted)(os.path.normpath(places[found[1]] + found[2]))

        return _PLACE.sub(put, " ".join(self.command.split()))

    def asked(self, inputs: Path) -> list[str]:
        """What `choicegraph` is given to bring this one from its address."""
        words = ["fetch", str(self.here.resolve()), "--only", self.name]
        elsewhere = "{inputs}" in self.to and Path(inputs).resolve() != (self.here / "inputs").resolve()
        return [*words, "--inputs-dir", str(Path(inputs).resolve())] if elsewhere else words

    def folder(self, inputs: Path) -> Path:
        """Where what is at the address goes."""
        places = {"{inputs}": str(Path(inputs).resolve()), "{here}": str(self.here.resolve())}
        out = self.to
        for place, path in places.items():
            out = out.replace(place, path)
        return Path(os.path.normpath(self.here / out))

    def paths(self, inputs: Path) -> dict[str, list[Path]]:
        """Where each of its files may be: in the run's inputs folder or in that of its own project, whose files a project
        that extends it may read where they are; with the ending it was given, or with .csv or .parquet."""
        folders = dict.fromkeys([self.folder(inputs)] if self.address else [inputs, self.here / "inputs"])
        return {f: [Path(f"{folder / f}{end}") for folder in folders for end in ("", *TABLES)] for f in self.files}


def in_shell(fetch: Fetch, inputs: Path) -> str:
    """The command for the shell that Python starts: cmd on Windows, which knows no single quotes and takes a / in the path
    of a program for a switch."""
    return fetch.shown(inputs, (lambda path: f'"{path}"') if sys.platform == "win32" else None)


def run_command(fetch: Fetch, inputs: Path, root: Path) -> None:
    """Run the command of an entry that has no address, in the project's folder."""
    done = subprocess.run(in_shell(fetch, inputs), shell=True, cwd=root)
    if done.returncode:
        raise DataError(f"the command that brings {fetch.name} ended with code {done.returncode}")


def quoted(path: str) -> str:
    """A path as a shell takes it, on Windows with the slashes that its shells take too."""
    return shlex.quote(Path(path).as_posix())


def parse(
    raw: Mapping[str, dict | None] | None, origins: Mapping[str, str], folders: Mapping[str, Path]
) -> list[Fetch]:
    """The entries of the merged project.yaml, whose shape its schema checked. origins: "fetch.NAME" -> the project that
    has the entry, and folders: the folder of each project."""
    return [
        _entry(str(name), entry, folders[origins[f"{KEY}.{name}"]])
        for name, entry in (raw or {}).items()
        if entry is not None
    ]


def _entry(name: str, entry: Mapping, here: Path) -> Fetch:
    at, command, address = f"project.yaml: {KEY}: {name}", entry.get("command", ""), entry.get("from", "")
    if bool(command) == bool(address):
        raise SpecError(f"{at}: give command:, or from: with sha256:, and not both")
    if address and not entry.get("sha256"):
        raise SpecError(f"{at}: from: needs sha256:, the checksum of the file at that address")
    if command and (extra := [key for key in ("sha256", "to") if key in entry]):
        raise SpecError(f"{at}: {extra[0]}: goes with from:, not with command:")
    more = {"to": entry["to"]} if "to" in entry else {}
    return Fetch(name, tuple(entry["files"]), command, here, address, entry.get("sha256", "").lower(), **more)


def bringing(entries: Sequence[Fetch], file: Path, inputs: Path) -> Fetch | None:
    """The entry that brings a file: one that names it, with or without its .csv or .parquet (`Fetch.paths`)."""

    def plain(path: Path) -> str:
        whole = os.path.abspath(path)
        return whole.removesuffix(".csv").removesuffix(".parquet")

    def named(entry: Fetch) -> set[str]:
        return {plain(path) for paths in entry.paths(inputs).values() for path in paths}

    return next((e for e in entries if plain(file) in named(e)), None)
