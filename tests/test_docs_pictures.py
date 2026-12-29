"""One command takes every picture of the app that the docs show, so none is left as the app was a release ago."""

import re
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parent.parent / "docs"
OF_THE_APP = ("ui*.png", "_static/ui-*.png", "_static/in-your-browser*.png", "_static/chat-*.png")


@pytest.fixture
def groups(monkeypatch: pytest.MonkeyPatch) -> dict:
    monkeypatch.syspath_prepend(str(DOCS))
    from capture_app import GROUPS

    return GROUPS


def test_the_command_takes_every_picture_of_the_app(groups: dict) -> None:
    taken = [name for group in groups.values() for name in group.pictures.split()]
    assert len(taken) == len(set(taken)), "a picture is taken twice"
    there = {p.relative_to(DOCS).with_suffix("").as_posix() for pattern in OF_THE_APP for p in DOCS.glob(pattern)}
    assert set(taken) == there, "docs/capture_app.py names the pictures of the app, and the script that takes each"


def test_every_picture_is_on_a_page(groups: dict) -> None:
    pages = [DOCS.parent / "README.md", *(p for p in DOCS.glob("**/*.md") if "_generated" not in p.parts)]
    shown = set(re.findall(r"([\w-]+)\.png", "\n".join(p.read_text(encoding="utf-8") for p in pages)))
    left = [n for group in groups.values() for n in group.pictures.split() if n.rsplit("/", 1)[-1] not in shown]
    assert not left, f"no page shows {left}"


def test_every_script_of_the_command_is_there(groups: dict) -> None:
    scripts = {call[0] for group in groups.values() for call in group.calls}
    assert [s for s in scripts if not (DOCS / s).exists()] == []
