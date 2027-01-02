"""A small project with settings files to change, for the tests of its change log."""

import json
import os
from pathlib import Path

import pytest

from choicegraph.core.editing import change_log
from choicegraph.ui.answers import Answers

PROJECT = "name: region\nrun: [p]\n"
CSV = "name,index,value\na,,1\nb,work,2\nc,,3\nd,,4\ne,,5\nf,,6\n"
COSTS = "packages/p/models/mode.csv"
CSV_OF_CITY = "packages/travel/models/tour_mode.csv"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(change_log, "who", lambda root: os.environ.get("WHO", "Ana"))
    folder = tmp_path / "ana"
    (folder / "packages/p/models").mkdir(parents=True)
    for rel, text in {"project.yaml": PROJECT, COSTS: CSV, "local.yaml": "cores: 2\n"}.items():
        (folder / rel).write_bytes(text.encode())
    return folder


def put(root: Path, rel: str, was: str, now: str) -> None:
    """Change a file as an editor does, with the line ends that it has."""
    text = (root / rel).read_bytes().decode()
    windows = "\r\n" in text
    text = text.replace("\r\n", "\n")
    assert was in text
    text = text.replace(was, now)
    (root / rel).write_bytes((text.replace("\n", "\r\n") if windows else text).encode())


def held(root: Path) -> dict[str, str]:
    """The settings files, as the log has to give them back: without the line ends of Windows, which are for Git to choose."""
    files = (p for p in root.rglob("*") if p.suffix in (".yaml", ".csv", ".py") and "history" not in p.parts)
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in files if p.name != "local.yaml"}


def post(answers: Answers, route: str, body: dict) -> dict:
    status, text = answers.to_order(route, body)
    assert status == 200, text
    return json.loads(text)
