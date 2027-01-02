"""Plain words for the names in a project's models: what a step does, what an alternative, a key's value or a term is.

An extension may ship them in `words.yaml`, beside its package.yaml (activitysim's says what its models' names mean),
and so may a project or a starter in its package's folder, for what differs by region: the nearest folder's words win,
and `codes:` in entities.yaml win over all of them (model_table.py).
A name without words shows as it is written, tidied (`plain_name`), so nothing depends on the file. In a spec, a
comment at the end of a term's line names the term and wins.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .._yaml import load_yaml

FILE = "words.yaml"
_JARGON = re.compile(
    r"\b(coef(ficients?)?|alternative specific constants?( for)?|dummy( for)?|shift effects?|interaction|constants?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Words:
    steps: dict[str, str] = field(default_factory=dict)  # a step -> one sentence
    changes: dict[str, dict] = field(default_factory=dict)  # a step -> what to say of a choice it changed: {why, first}
    asks: dict[str, str] = field(default_factory=dict)  # a step -> the question that each of its choices answers
    names: dict[str, str] = field(default_factory=dict)  # an alternative, nest, key's value, column or stage of a run
    codes: dict[str, dict] = field(default_factory=dict)  # a key or a model -> its values
    short: dict[str, str] = field(default_factory=dict)  # an alternative under its nest's name
    only: dict[str, dict] = field(default_factory=dict)  # a step -> key -> the values its choosers have
    terms: dict[str, str] = field(default_factory=dict)  # a term, by its coefficient or model.coefficient
    parts: dict[str, str] = field(default_factory=dict)  # a coefficient of a term that has several
    who: dict[str, str] = field(default_factory=dict)  # a condition that rows of a schedule share
    looks: dict[str, str] = field(default_factory=dict)  # a mode -> how it is drawn: walk, bike, car, taxi or transit
    data: dict[str, str] = field(default_factory=dict)  # a name in an expression
    columns: dict[str, str] = field(default_factory=dict)  # table.column
    tables: dict[str, str] = field(default_factory=dict)  # a summary -> what it holds
    settings: dict[str, dict] = field(default_factory=dict)  # a step -> setting -> what it does
    pills: dict[str, str] = field(default_factory=dict)  # a name in a formula -> the word or two it shows in there
    whose: dict[str, dict] = field(default_factory=dict)  # a table -> {word, short, icon} for one row of it
    match: dict[str, dict] = field(default_factory=dict)  # a step -> a key of its table -> {says, options, warn}

    def name(self, value: str, *under: str) -> str:
        """An alternative's or a value's plain name; under: the key it is a value of, or its model."""
        for key in under:
            said = self.codes.get(key.rpartition(".")[2], {})
            if value in said:
                return str(said[value])
        return self.names.get(value) or (value if value.isdigit() else plain_name(value))

    def key(self, key: str) -> str:
        """What a key is, for the front of the buttons that pick one of its values: `chooser.ptype` as "Person type"."""
        last = key.rpartition(".")[2]
        said = self.pills.get(last)
        return said[:1].upper() + said[1:] if said else plain_name(last)

    def place(self, value: str, *under: str) -> int | None:
        """Where the words list a value, to show values in that order."""
        for key in under:
            said = list(self.codes.get(key.rpartition(".")[2], {}))
            if value in said:
                return said.index(value)
        return list(self.names).index(value) if value in self.names else None


def plain_name(name: str) -> str:
    """A name as words: `coef_age_16_plus_asc` as `Age 16 plus constant`. What is in capitals stays so: `origTNCWait` is
    `Orig TNC wait`."""
    said = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z]{2})(?=[A-Z][a-z])", " ", name).replace("_", " ")
    said = re.sub(r"\basc\b", "CONSTANT", _JARGON.sub(" ", said), flags=re.IGNORECASE)
    said = re.sub(r"\bhh\b", "household", said.replace("CONSTANT", "constant"))
    said = " ".join(said.split())
    if not said:
        return name
    if not said.isupper():
        said = re.sub(r"[^\s-]+", lambda w: w[0] if len(w[0]) > 1 and w[0].isupper() else w[0].lower(), said)
    return said[0].upper() + said[1:]


def words_for(folders: Iterable[Path]) -> Words:
    """The words in `folders`, the first one's where two say the same name."""
    said: dict[str, dict] = {}
    for folder in folders:
        path = folder / FILE
        if path.is_file():
            for key, words in _read(path, path.stat().st_mtime_ns).items():
                said[key] = {**words, **said.get(key, {})}
    return Words(**said)


@functools.lru_cache(maxsize=8)
def _read(path: Path, stamp: int) -> dict[str, dict]:
    raw = load_yaml(path.read_text(encoding="utf-8"))
    said = raw if isinstance(raw, dict) else {}
    return {key: _by_text(said[key]) for key in Words.__dataclass_fields__ if isinstance(said.get(key), dict)}


def _by_text(raw: Any) -> Any:
    """A mapping with its keys as text: a code is 1 in YAML and "1" in a CSV."""
    return {str(k): _by_text(v) for k, v in raw.items()} if isinstance(raw, dict) else raw
