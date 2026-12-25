"""A whole project written from a few texts, for the tests that run a tiny one, and a table of it written again."""

from collections.abc import Callable, Mapping
from pathlib import Path

import polars as pl


def rewrite(file: Path, change: Callable[[pl.DataFrame], pl.DataFrame]) -> None:
    """Change the table of a Parquet file. Polars maps a file that it opens by name and can let go of it a moment later,
    and Windows writes over no file that is mapped: it gets the bytes."""
    change(pl.read_parquet(file.read_bytes())).write_parquet(file)


def write_project(
    root: Path,
    data: str,
    entities: str,
    steps: str = "",
    models: Mapping[str, str] = {},
    *,
    code: str = "",
    project: str = "",
    package: str = "travel",
) -> Path:
    """A project of one package, written in the folder `root`, which it gives back.

    `data` is data.py, whose build() fills the world, and `entities` the package's entities.yaml. `steps` are the
    entries of its run order, `  - model: models/go.yaml`, and `models` the files of its models/ folder by name.
    `code` is its steps.py, `project` more lines of project.yaml (`seed: 1`)."""
    folder = root / "packages" / package
    (folder / "models").mkdir(parents=True, exist_ok=True)
    (root / "project.yaml").write_text(f"{project}data: data.py:build\nrun: [{package}]\n", encoding="utf-8")
    (root / "data.py").write_text(data, encoding="utf-8")
    (folder / "entities.yaml").write_text(entities, encoding="utf-8")
    (folder / "package.yaml").write_text(
        f"package: {package}\nsteps:" + (f"\n{steps}" if steps else " []\n"), encoding="utf-8"
    )
    if code:
        (folder / "steps.py").write_text(code, encoding="utf-8")
    for name, text in models.items():
        (folder / "models" / name).write_text(text, encoding="utf-8")
    return root
