"""Checks an extension's tests can run on a small project of their own.

    from choicegraph.testing import assert_chunking

    def test_my_kinds_keep_to_chunk_mb(tmp_path):
        assert_chunking(my_small_project(tmp_path))

assert_chunking runs the project twice, once with every model step in one chunk and once in
tiny chunks, and checks that both make the same choices and the same tables. A kind that keys
its draws by chooser and binds its models through step.chunks or step.row_chunks passes; one
whose choices depend on where the chunks are cut fails here, and one that binds a model to all
its choosers itself is refused by the run (core.choices.chunks, engine.BIND_GATE).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import polars as pl
from polars.testing import assert_frame_equal

from .core.project import Project
from .core.settings.project_settings import ProjectDecl

TINY_MB = 0.01  # a few choosers a chunk on a small project
LOG_DIGITS = 1e-6  # the choice log keeps seven digits of a probability and a logsum


def assert_chunking(
    root: str | Path, packages: list[str] | None = None, tiny_mb: float = TINY_MB, options: dict | None = None
) -> None:
    """The project at `root` makes the same choices and tables with every model step in one
    chunk as in chunks of `tiny_mb` megabytes. A step's own chunk_mb: is left as it is, so the
    project's steps should leave it out. options: the run's, as choicegraph.open takes them."""
    whole, small = (_run(root, packages, mb, options) for mb in (None, tiny_mb))
    assert whole[0].height, f"{root}: the run logged no choices, so chunking was not tried"
    assert_frame_equal(small[0], whole[0], check_exact=False, rel_tol=LOG_DIGITS, abs_tol=1e-12)
    for name, table in whole[1].items():
        assert_frame_equal(small[1][name], table, check_exact=False, rel_tol=1e-9, abs_tol=1e-12)


def _run(root, packages, mb: float | None, options) -> tuple[pl.DataFrame, dict[str, pl.DataFrame]]:
    project = Project(replace(ProjectDecl.load(root), chunk_mb=mb), packages, options)
    project.simulate()
    log = project.log.frame.sort("model", "key").select("model", "key", "option", "prob", "logsum")
    tables = {}
    for name in project.declarations.entities:
        t = project.view(name)
        tables[name] = t.sort(t.columns[0]).select(sorted(t.columns)) if t.height else t
    return log, tables
