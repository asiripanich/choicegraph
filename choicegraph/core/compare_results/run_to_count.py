"""A saved run, open to be counted under any filter."""

from __future__ import annotations

from pathlib import Path

from ...errors import SpecError
from ..project import Project
from ..result_tables.index import Index
from ..saved import runs


def opened(folder: str | Path) -> Index:
    """The index of a saved run: read from its folder, and made there the first time."""
    folder = Path(folder).absolute()
    meta = runs.read(folder)
    if meta.get("saved_run") is False:
        raise SpecError(
            f"{meta.get('name', folder.name)} kept its results only ({runs.why_no_state(meta)}), so no filter can reach its "
            "households: run it again with --option save.state=true"
        )
    return Index.of_saved(Project._load(folder, only={}), folder, meta)
