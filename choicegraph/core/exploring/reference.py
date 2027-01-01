"""What is known of the values of a model, from documents and from other published models: reference.yaml, as tables.

It is told beside a model's own numbers, so that a range can be agreed on before anything runs. It decides nothing.
"""

from __future__ import annotations

import functools
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..._yaml import read_yaml

FILE = Path(__file__).with_name("reference.yaml")


@dataclass(frozen=True)
class Source:
    title: str
    date: str
    url: str


@dataclass(frozen=True)
class Range:
    """Which values a number has elsewhere."""

    kind: str
    of: str
    low: float
    high: float
    source: Source
    place: str
    note: str = ""

    def said(self) -> str:
        more = f" ({self.note})" if self.note else ""
        return f"{self.of}: {self.low:g} to {self.high:g}{more}. {self.source.title}, {self.source.date}, {self.place}"


@dataclass(frozen=True)
class Other:
    """Another published model: the coefficient of a minute of riding, and how many of them other minutes count for."""

    model: str
    purpose: str
    ivt: float
    walk: float | None
    wait: float | None
    source: Source

    def said(self) -> str:
        ratios = [
            f"{what} {x:g} times that" for what, x in (("walking", self.walk), ("waiting", self.wait)) if x is not None
        ]
        more = f", a minute of {', of '.join(ratios)}" if ratios else ""
        return f"{self.model}, {self.purpose}: a minute of riding {self.ivt:g}{more}"


@dataclass(frozen=True)
class Idea:
    """Something to try, and who says it."""

    when: str  # what it helps with: distance, income, constants, time, cost
    says: str
    source: Source
    place: str

    def said(self) -> str:
        return f"{self.says} {self.source.title}, {self.source.date}, {self.place}"


@functools.cache
def _raw() -> dict[str, Any]:
    raw = read_yaml(FILE)
    raw["sources"] = {name: Source(**{k: str(v) for k, v in s.items()}) for name, s in raw["sources"].items()}
    return raw


def ranges(kinds: Collection[str] | None = None) -> list[Range]:
    """The ranges of these kinds of coefficient, or every one."""
    raw = _raw()
    return [
        Range(
            r["kind"],
            r["of"],
            float(r["range"][0]),
            float(r["range"][1]),
            raw["sources"][r["source"]],
            str(r["place"]),
            r.get("note", ""),
        )
        for r in raw["ranges"]
        if kinds is None or r["kind"] in kinds
    ]


def others() -> list[Other]:
    raw = _raw()
    return [
        Other(m["model"], m["purpose"], m["ivt"], m.get("walk"), m.get("wait"), raw["sources"][m["source"]])
        for m in raw["models"]
    ]


def ideas(when: Collection[str] | None = None) -> list[Idea]:
    raw = _raw()
    return [
        Idea(i["when"], " ".join(i["says"].split()), raw["sources"][i["source"]], str(i["place"]))
        for i in raw["ideas"]
        if when is None or i["when"] in when
    ]
