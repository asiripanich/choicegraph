"""An ActivitySim configs folder, or several layered as ActivitySim's `-c` flags layer them.

`activitysim run -c configs_mp -c configs` looks for each file in the folders in the order
given and takes the first it finds, so the first folder has priority. settings.yaml is
the one file that is merged: with `inherit_settings: true` the keys the first folder does
not set come from the next one.
"""

from __future__ import annotations

import re
from functools import cache, cached_property
from importlib import resources
from pathlib import Path

import polars as pl
import yaml

from choicegraph._yaml import load_foreign_yaml, load_yaml

from .constants import Book
from .translator import CODE

NOT_MODELS = {"settings", "constants", "network_los", "logging"}  # their values are never named constants


_FILLED = re.compile(r"\b([A-Za-z_]\w*)\.(?:isna|isnull|notna|notnull|fillna)\(")
_COMPARED = re.compile(r"\b([A-Za-z_]\w*)\s*(?:[=!]=|[<>]=?)\s*(-?[\w.]+)")  # persons.age >= 18


class Configs:
    def __init__(self, dirs: list[str | Path]):
        self.dirs = [Path(d).expanduser().resolve() for d in dirs]
        missing = [str(d) for d in self.dirs if not d.is_dir()]
        if missing:
            raise FileNotFoundError(f"no configs folder: {', '.join(missing)}")
        self.constants = Book.of(self._model_constants())  # the numbers that become c.name

    def _model_constants(self) -> dict[str, dict]:
        """The CONSTANTS of each model's yaml, by the yaml's name."""
        found: dict[str, dict] = {}
        for d in self.dirs:
            for file in sorted(d.glob("*.yaml")):
                if file.stem in found or file.stem in NOT_MODELS:
                    continue
                try:
                    constants = load_yaml_file(file).get("CONSTANTS")
                except yaml.YAMLError:
                    constants = None
                found[file.stem] = constants if isinstance(constants, dict) else {}
        return found

    @cached_property
    def blanks(self) -> set[str]:
        """The columns that an expression of the configs fills or tests for a blank, so they may be one."""
        return set(_FILLED.findall(self._expressions))

    @cached_property
    def _expressions(self) -> str:
        files = (file for d in self.dirs for file in d.glob("*.csv"))
        return "\n".join(file.read_text(encoding="utf-8", errors="replace") for file in files)

    @cached_property
    def kinds(self) -> dict[str, str]:
        """The columns that an expression of the configs compares with a number other than 0 and 1: they are no flags."""
        numbers = {k: v for k, v in self.yaml("constants").items() if isinstance(v, (int, float))}
        found = {}
        for column, to in _COMPARED.findall(self._expressions):
            value = numbers.get(to, to)
            if re.fullmatch(r"-?\d+\.?\d*", str(value)) and float(value) not in (0, 1):
                found[column] = CODE
        return found

    def path(self, name: str | None, suffixes: tuple[str, ...] = ("", ".csv")) -> Path | None:
        """The first folder's file called `name` (with or without its extension)."""
        if not name:
            return None
        for d in self.dirs:
            for suffix in suffixes:
                candidate = d / f"{name}{suffix}"
                if candidate.is_file():
                    return candidate
        return None

    def yaml(self, name: str) -> dict:
        """A model's yaml, `{}` when no folder has it."""
        found = self.path(name, (".yaml",))
        got = load_yaml_file(found) if found else {}
        if found and isinstance(got.get("CONSTANTS"), dict):
            got["CONSTANTS"] = self.constants.wrap(found.stem, got["CONSTANTS"])
        base = got.pop("include_settings", None)  # another model's yaml, which this one adds to
        if base and Path(base).stem != name:
            got = {**self.yaml(Path(base).stem), **got}
        return got

    def settings(self) -> dict:
        merged: dict = {}
        for d in self.dirs:
            file = d / "settings.yaml"
            if not file.is_file():
                continue
            here = load_yaml_file(file)
            merged = {**here, **merged}  # what an earlier folder set wins
            if not here.get("inherit_settings"):
                break
        return merged


def load_yaml_file(path: Path) -> dict:
    """A yaml file as a dict; ActivitySim's jinja-style `%` lines and tabs are not read."""
    text = path.read_text(encoding="utf-8")
    try:
        return load_foreign_yaml(text) or {}
    except yaml.YAMLError:
        kept = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("%"))
        return load_foreign_yaml(kept.replace("\t", "    ")) or {}


@cache
def extension_yaml(name: str) -> dict:
    """A YAML file of the activitysim extension. It is read once and shared, so do not change what this returns."""
    return load_yaml((resources.files("choicegraph.extensions.activitysim") / name).read_text(encoding="utf-8"))


def expression_rows(csv: str | Path) -> list[tuple[str, str]]:
    """The (target, expression) of each row of a Description, Target, Expression file, in order, without the rows that
    are commented out (#). A target may be written with spaces (ARC: "home is urban"), which become underscores."""
    df = pl.read_csv(csv, infer_schema=False, truncate_ragged_lines=True, comment_prefix="#")
    df = df.rename({c: c.strip() for c in df.columns})
    out = []
    for r in df.iter_rows(named=True):
        desc, target, expr = ((r.get(c) or "").strip() for c in ("Description", "Target", "Expression"))
        if target and not desc.startswith("#"):
            out.append(("_".join(target.split()), expr))
    return out
