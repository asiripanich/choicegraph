"""fetch: of project.yaml: the commands that bring the project's data files, for `choicegraph lint`, a run and the browser
app to show when a file is not there (core.lint.ready). choicegraph never runs them.

    fetch:
      the example's data:                       # what it brings, as a message names it
        files: [land_use, households, skims.omx]   # as inputs: and skims: name them
        command: curl -fsSL --create-dirs --output-dir {inputs} --remote-name-all "https://..."

A command is shown whole, so that it can be pasted in any folder. In it, {inputs} is the run's inputs folder, {here} the
folder of the project.yaml that has the entry, and {python} the Python that choicegraph runs on; a path that follows
one of them counts from there, and any other brace stays as it is. The entries of a project that this one extends stay,
and `null` takes one out.
"""

from __future__ import annotations

import os
import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

KEY = "fetch"
_PLACE = re.compile(r"\{(inputs|here|python)\}([^\s\"']*)")


@dataclass(frozen=True)
class Fetch:
    """One entry of fetch:."""

    name: str  # what it brings: "the example's data"
    files: tuple[str, ...]
    command: str
    here: Path  # the folder of the project.yaml that has the entry

    def shown(self, inputs: Path) -> str:
        """The command with its places filled in, each a whole path."""
        places = {"inputs": str(Path(inputs).resolve()), "here": str(self.here.resolve()), "python": sys.executable}

        def put(found: re.Match) -> str:
            return quoted(os.path.normpath(places[found[1]] + found[2]))

        return _PLACE.sub(put, " ".join(self.command.split()))


def quoted(path: str) -> str:
    """A path as a shell takes it, on Windows with the slashes that its shells take too."""
    return shlex.quote(Path(path).as_posix())


def parse(
    raw: Mapping[str, dict | None] | None, origins: Mapping[str, str], folders: Mapping[str, Path]
) -> list[Fetch]:
    """The entries of the merged project.yaml, whose shape its schema checked. origins: "fetch.NAME" -> the project that
    has the entry, and folders: the folder of each project."""
    return [
        Fetch(str(name), tuple(entry["files"]), entry["command"], folders[origins[f"{KEY}.{name}"]])
        for name, entry in (raw or {}).items()
        if entry is not None
    ]


def bringing(entries: Sequence[Fetch], file: Path, inputs: Path) -> Fetch | None:
    """The entry that brings a file: one that names it, with or without its .csv or .parquet, in the run's inputs folder
    or in that of its own project, whose files a project that extends it may read where they are."""

    def plain(path: Path) -> str:
        whole = os.path.abspath(path)
        return whole.removesuffix(".csv").removesuffix(".parquet")

    def named(entry: Fetch) -> set[str]:
        return {plain(folder / f) for folder in (inputs, entry.here / "inputs") for f in entry.files}

    return next((e for e in entries if plain(file) in named(e)), None)
