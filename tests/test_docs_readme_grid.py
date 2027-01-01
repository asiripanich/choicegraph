"""The feature grid of the README is what docs/_readme_grid.py draws, and its rows and links hold."""

import re
from itertools import accumulate
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def grid(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(ROOT / "docs"))
    import _readme_grid

    return _readme_grid


def test_the_pictures_are_of_this_program(grid: ModuleType) -> None:
    there = {p.name for p in grid.OUT.iterdir()} - {"drawn-from.txt"}
    assert there == {name for name, _ in grid.pictures()}
    drawn = (grid.OUT / "drawn-from.txt").read_text(encoding="utf-8").strip()
    assert drawn == grid.drawn_from(), "the grid changed: draw it again, as docs/_readme_grid.py says at its top"


def test_the_readme_shows_the_grid(grid: ModuleType) -> None:
    assert grid.in_readme((ROOT / "README.md").read_text(encoding="utf-8")) == grid.part()
    shown = set(re.findall(r"readme-grid/([\w-]+\.svg)", grid.part()))
    assert shown == {name for name, _ in grid.pictures()}


@pytest.mark.parametrize("share", [0, 2], ids=["wide page", "phone"])
def test_rows_are_full(grid: ModuleType, share: int) -> None:
    ends = list(accumulate(grid.TILES[name][share] for name, *_ in grid.LINKS))
    assert set(range(100, ends[-1] + 1, 100)) <= set(ends) and ends[-1] % 100 == 0


def test_every_tile_links_a_page_that_is_there(grid: ModuleType) -> None:
    pages = [page for _, page, _ in grid.LINKS if not page.startswith("http")]
    missing = [p for p in pages if not (ROOT / "docs" / p).with_suffix(".md").exists()]
    assert pages and not missing
