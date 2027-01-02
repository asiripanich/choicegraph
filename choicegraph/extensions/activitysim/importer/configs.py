"""An ActivitySim configs folder, or several layered as ActivitySim's `-c` flags layer them.

`activitysim run -c configs_mp -c configs` looks for each file in the folders in the order given and takes the first it
finds, so the first folder has priority. A yaml with `inherit_settings: true` also has the keys that it does not set, from
the next folder with a yaml of that name.
"""

from __future__ import annotations

import csv
import io
import re
from functools import cache, cached_property
from importlib import resources
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from choicegraph._yaml import load_foreign_yaml, load_yaml
from choicegraph.errors import SpecError

from .constants import Book, NamedList
from .translate_expressions import CODE, ZONE_ID, ImportError_

NOT_FOUND = "not found in the configs folders (a folder that this one inherits from? --configs-dir)"
NOT_MODELS = {"settings", "constants", "network_los", "logging"}  # their values are never named constants


# persons.hours.fillna(0) and persons['hours'].isna(), whose double quotes a csv file has twice; pd.isna(persons.hours)
_FILLED = re.compile(r"""\b([A-Za-z_]\w*)(?:["']+\])?\.(?:isna|isnull|notna|notnull|fillna)\(""")
_ASKED = re.compile(r"""\b(?:np|pd)\.(?:isnan|isna|isnull|notna|notnull)\(\s*(?:\w+(?:\.|\[["']+))?(\w+)""")
_COMPARED = re.compile(r"\b([A-Za-z_]\w*)\s*(?:[=!]=|[<>]=?)\s*(-?[\w.]+)")  # persons.age >= 18


class Settings(dict):
    """What a yaml sets. It keeps the keys that the import asks for, and unused_settings.py names the others in the report."""

    def __init__(self, given: dict, asked: set[str] | None = None):
        super().__init__({k: v if k == "CONSTANTS" else as_settings(v) for k, v in given.items()})
        self.asked: set[str] = set() if asked is None else asked

    def __getitem__(self, key: str) -> Any:
        self.asked.add(key)
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        self.asked.add(key)
        return super().get(key, default)

    def plus(self, more: dict) -> Settings:
        """These settings and more. What is asked of them is asked of both."""
        if isinstance(more, Settings):
            more.asked = self.asked
        return Settings({**self, **more}, self.asked)


def as_settings(value: Any) -> Any:
    """A yaml's value whose maps, in lists too, are Settings."""
    if isinstance(value, list) and not isinstance(value, NamedList):
        return [as_settings(v) for v in value]
    return Settings(value) if isinstance(value, dict) and not isinstance(value, Settings) else value


class Configs:
    def __init__(self, dirs: list[str | Path]):
        self.dirs = [Path(d).expanduser().resolve() for d in dirs]
        missing = [str(d) for d in self.dirs if not d.is_dir()]
        if missing:
            raise FileNotFoundError(f"no configs folder: {', '.join(missing)}")
        self.constants = Book.of(self._model_constants())  # the numbers that become c.name
        self.read: dict[str, Path] = {}  # the files that the import asked for and found, by name
        self._yamls: dict[str, Settings] = {}

    def _model_constants(self) -> dict[str, dict]:
        """The CONSTANTS of each model's yaml, by the yaml's name."""
        found: dict[str, dict] = {}
        if lists := {k: v for k, v in self.merged("constants").items() if isinstance(v, list)}:
            found["constants"] = lists
        for name in dict.fromkeys(file.stem for d in self.dirs for file in sorted(d.glob("*.yaml"))):
            if name in NOT_MODELS:
                continue
            try:
                constants = self.merged(name).get("CONSTANTS")
            except SpecError:  # it matters if a model reads the file
                constants = None
            found[name] = constants if isinstance(constants, dict) else {}
        return found

    @cached_property
    def blanks(self) -> set[str]:
        """The columns that an expression of the configs fills or tests for a blank, so they may be one."""
        return {*_FILLED.findall(self._expressions), *_ASKED.findall(self._expressions)}

    @cached_property
    def _expressions(self) -> str:
        files = (file for d in self.dirs for file in d.glob("*.csv"))
        return "\n".join(file.read_text(encoding="utf-8", errors="replace") for file in files)

    @cached_property
    def kinds(self) -> dict[str, str]:
        """The columns that an expression of the configs compares with a number other than 0 and 1, which are no flags, and
        those of zones that ActivitySim numbers itself."""
        numbers = {k: v for k, v in self.yaml("constants").items() if isinstance(v, (int, float))}
        found = {}
        for column, to in _COMPARED.findall(self._expressions):
            value = numbers.get(to, to)
            if re.fullmatch(r"-?\d+\.?\d*", str(value)) and float(value) not in (0, 1):
                found[column] = CODE
        return found | dict.fromkeys(self._renumbered(), ZONE_ID)

    def _renumbered(self) -> set[str]:
        """The columns whose zones ActivitySim gives numbers of its own, from 0 (recode_columns), and those that its models
        make of them. It does so with recode_pipeline_columns alone, which is off by default."""
        settings = self.yaml("settings")
        if not settings.get("recode_pipeline_columns"):
            return set()
        tables = settings.get("input_table_list") or []
        found = {column for table in tables for column in table.get("recode_columns") or {}}
        return found | {"origin", "destination", "workplace_zone_id", "school_zone_id"} if found else found

    def path(self, name: str | None) -> Path | None:
        """The first folder's file called `name` (with or without its extension)."""
        if not name:
            return None
        for d in self.dirs:
            for suffix in ("", ".csv"):
                candidate = d / f"{name}{suffix}"
                if candidate.is_file():
                    self.read[candidate.name] = candidate
                    return candidate
        return None

    def file(self, name: str | None) -> Path | None:
        """The file that a yaml names, None when it names none. Raises ImportError_ when no folder has it."""
        found = self.path(name)
        if name and found is None:
            raise ImportError_(f"{name} {NOT_FOUND}")
        return found

    def preprocessor(self, given: dict | list | None) -> tuple[str, list[list[tuple[str, str]]]]:
        """The csv files that a preprocessor names, a list of them running in turn: their names, and the rows of each."""
        named = [self.file(one.get("SPEC")) for one in (given if isinstance(given, list) else [given or {}])]
        files = [path for path in named if path is not None]
        return ", ".join(path.name for path in files), [expression_rows(path) for path in files]

    def merged(self, name: str, heirs: tuple[str, ...] = ()) -> dict:
        """What `name`.yaml sets, `{}` when no folder has it: the first folder's, and with inherit_settings the keys that
        it does not set, from the folders after it or, if that names another yaml, from that one. heirs: the yamls that
        inherit from this one."""
        got: dict = {}
        if name in heirs:
            raise SpecError(f"{name}.yaml inherits its settings from itself (inherit_settings: in {', '.join(heirs)})")
        for file in filter(Path.is_file, (d / f"{name}.yaml" for d in self.dirs)):
            here = load_yaml_file(file)
            got = {**here, **got}
            more = here.get("inherit_settings")
            if isinstance(more, str):
                got = {**self.merged(Path(more).stem, (*heirs, name)), **got}
            if more is not True:
                break
        got.pop("inherit_settings", None)
        return got

    def yaml(self, name: str) -> Settings:
        """A model's yaml, `{}` when no folder has it."""
        if name not in self._yamls:
            self._yamls[name] = Settings(self._read_yaml(name))
        return self._yamls[name]

    def _read_yaml(self, name: str) -> dict:
        got = self.merged(name)
        if name == "constants":
            got = self.constants.wrap(name, got)
        if isinstance(got.get("CONSTANTS"), dict):
            got["CONSTANTS"] = self.constants.wrap(name, got["CONSTANTS"])
        base = got.pop("include_settings", None)  # another model's yaml, which this one adds to
        if base and Path(base).stem != name:
            got = {**self._read_yaml(Path(base).stem), **got}
        return got


def load_yaml_file(path: Path) -> dict:
    """A yaml file as a dict; ActivitySim's jinja-style `%` lines and tabs are not read."""
    try:
        text = path.read_text(encoding="utf-8")
        try:
            got = load_foreign_yaml(text)
        except yaml.YAMLError:
            kept = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("%"))
            got = load_foreign_yaml(kept.replace("\t", "    "))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise SpecError(f"{path} cannot be read as YAML: {exc}") from None
    if not isinstance(got or {}, dict):
        raise SpecError(f"{path} is not a list of settings (key: value)")
    return got or {}


@cache
def extension_yaml(name: str) -> dict:
    """A YAML file of the activitysim extension. It is read once and shared, so do not change what this returns."""
    return load_yaml((resources.files("choicegraph.extensions.activitysim") / name).read_text(encoding="utf-8"))


# ActivitySim reads its csv files with pandas' comment="#": a # outside quotes ends its line
_COMMENT = re.compile(r'(^#[^\r\n]*|(?:^|,)"(?:[^"]|"")*")|#[^\r\n]*', re.MULTILINE)
# what pandas reads as a blank
_BLANK = set(
    ",#N/A,#N/A N/A,#NA,-1.#IND,-1.#QNAN,-NaN,-nan,1.#IND,1.#QNAN,<NA>,N/A,NA,NULL,NaN,None,n/a,nan,null".split(",")
)


def csv_text(path: str | Path) -> str:
    """The text of a csv file of the configs as ActivitySim reads it: without what follows a # in a row, and without the
    byte order mark that Excel puts in front. The lines that are only a comment are still there."""
    return _COMMENT.sub(lambda m: m[1] or "", _decoded(Path(path)))


def _decoded(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportError_(
            f"{path.name} is not UTF-8 text, which ActivitySim needs too: save it as CSV UTF-8"
        ) from None


def cut_rows(path: Path) -> list[str]:
    """The lines of a csv file of the configs whose # leaves out more of the row's cells, and not only a comment."""
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    cuts = (m for m in _COMMENT.finditer(text) if m[1] is None and m[0].partition(",")[2].strip(', "'))
    return [str(text.count("\n", 0, m.start()) + 1) for m in cuts]


def read_table(path: str | Path, *needs: str) -> pl.DataFrame:
    """A csv file of the configs with each cell as a text, and None for a blank, which NA is too, as in pandas. needs:
    the columns that it must have."""
    text = re.sub(r"^#.*", "", csv_text(path), flags=re.MULTILINE)
    rows = [row for row in csv.reader(io.StringIO(text, newline="")) if len(row) > 1 or "".join(row).strip()]
    if not rows:
        raise ImportError_(f"{Path(path).name} is empty")
    first = [name.strip() for name in rows.pop(0)]  # a second column of a name gets a number, as in pandas
    twice = [f".{n}" if (n := first[:i].count(name)) else "" for i, name in enumerate(first)]
    names = [f"{name}{twice[i]}" if name else f"Unnamed: {i}" for i, name in enumerate(first)]
    if lost := [name for name in needs if name not in names]:
        raise ImportError_(f"{Path(path).name} has no column {', '.join(lost)}")
    cells = [[None if cell in _BLANK else cell for cell in [*row, *[""] * len(names)][: len(names)]] for row in rows]
    return pl.DataFrame(cells, schema=dict.fromkeys(names, pl.String), orient="row")


def read_numbers(path: str | Path, *needs: str) -> pl.DataFrame:
    """read_table, with a column of numbers as numbers."""
    return pl.read_csv(read_table(path, *needs).write_csv().encode(), infer_schema_length=None)


def header(path: Path) -> list[str]:
    """The names of a csv file's columns, without a read of the rest: a data file may be large."""
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as file:
        names = next((row for row in csv.reader(file) if row and not row[0].startswith("#")), [])
    return [name.partition("#")[0].strip() for name in names]


def expression_rows(path: str | Path) -> list[tuple[str, str]]:
    """The (target, expression) of each row of a Description, Target, Expression file, in order. A target may be written
    with spaces (ARC: "home is urban"), which become underscores."""
    rows = read_table(path, "Target", "Expression").select("Target", "Expression").iter_rows()
    return [("_".join(target.split()), (expr or "").strip()) for target, expr in rows if (target or "").strip()]
