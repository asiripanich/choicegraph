"""The examples that a project can be made from (examples.yaml beside this file): the folders of the repository's examples/ that
ship with choicegraph (setup.py), made into one project of its own with no data in it. Its fetch: entries bring those."""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from .._yaml import load_yaml
from ..errors import SpecError

PACKAGE = Path(__file__).resolve().parents[1]
CATALOGUE = Path(__file__).resolve().with_name("examples.yaml")


@dataclass(frozen=True)
class Example:
    name: str
    title: str
    says: str
    group: str
    mb: int
    needs: str = ""
    folder: str = ""
    also: Mapping[str, str] = field(default_factory=dict)
    write: Mapping[str, str] = field(default_factory=dict)
    replace: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    without: tuple[str, ...] = ()
    activitysim: str = ""


def shipped(path: str) -> Path:
    """A file or folder of the repository by its path from the root: the copy that an installed choicegraph has, else the
    repository's own, which one that is run from a clone reads."""
    inside = PACKAGE / "_examples" / path
    return inside if inside.exists() else PACKAGE.parent / path


@cache
def _catalogue() -> dict:
    return load_yaml(CATALOGUE.read_text(encoding="utf-8"))


def examples() -> dict[str, Example]:
    """Each example by its name, in the order of the catalogue."""
    return {name: Example(name, **entry) for name, entry in _catalogue()["examples"].items()}


def starters_said() -> dict[str, dict]:
    """`extension/starter` -> {title, says, mb?} of those that the catalogue names."""
    return _catalogue()["starters"]


def copy_into(example: Example, folder: Path) -> None:
    """The files of the example, into the new project `folder`."""
    from .new import copy_whole

    source = shipped(example.folder or f"examples/activitysim/{example.activitysim}/model")
    if not (source / "project.yaml").is_file():
        raise SpecError(f"the files of the example {example.name} are not here: {source}")
    if example.activitysim:
        shutil.copytree(source, folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        _add_activitysim(example.activitysim, folder)
    else:
        copy_whole(source, folder)
    for part in example.without:
        shutil.rmtree(folder / part) if (folder / part).is_dir() else (folder / part).unlink()
    for to, part in example.also.items():
        shutil.copytree(shipped(part), folder / to, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    for name, body in example.write.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(body, encoding="utf-8")
    for pattern, texts in example.replace.items():
        files = sorted(folder.glob(pattern))
        for old, new in texts.items():
            found = [file for file in files if old in file.read_text(encoding="utf-8")]
            if not found:
                raise SpecError(f"the example {example.name} has no {old!r} in {pattern}: examples.yaml is out of date")
            for file in found:
                text = file.read_text(encoding="utf-8").replace(old, new)
                file.write_text(text, encoding="utf-8")


def _add_activitysim(model: str, folder: Path) -> None:
    """What a model of ActivitySim's lacks beside its settings: its scenarios, its licence and the command for its data."""
    beside = shipped("examples/activitysim")
    if (beside / model / "scenarios").is_dir():
        shutil.copytree(beside / model / "scenarios", folder / "scenarios", dirs_exist_ok=True)
    shutil.copyfile(beside / "LICENSE-ActivitySim.txt", folder / "LICENSE-ActivitySim.txt")
    settings = folder / "project.yaml"
    text = settings.read_text(encoding="utf-8")
    raw = load_yaml(text)
    skims = raw["skims"]  # a name, or omx: names, some of them patterns; without either an adapter reads what there is
    omx = [skims] if isinstance(skims, str) else [name for name in skims.get("omx", []) if "*" not in name]
    files = ", ".join([table["file"] for table in raw["inputs"].values()] + omx)
    settings.write_text(
        f"{text.rstrip()}\n\nfetch:\n  the example's data and zone shapes:\n    files: [{files}]\n"
        f'    command: "{{python}} -m choicegraph.example_data activitysim {model} {{here}}"\n',
        encoding="utf-8",
    )
