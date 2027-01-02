"""The skim periods of a day (network_los.yaml skim_time_periods), of an hour or of a column of hours.

ActivitySim puts an hour in the period that it ends: hour 5 is in (3, 5].
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .configs import Configs
from .translate_expressions import ImportError_


@dataclass(frozen=True)
class Periods:
    first: int = 0  # the hour the first period starts at
    ends: tuple[tuple[int, str], ...] = ()  # each period's last hour and label; none: the configs give no periods

    @classmethod
    def read(cls, cfgs: Configs) -> Periods:
        spec = cfgs.yaml("network_los").get("skim_time_periods") or {}
        edges, labels = spec.get("periods") or spec.get("hours") or [], spec.get("labels") or []  # hours: its old name
        if not edges or len(edges) != len(labels) + 1:
            return cls()
        ends: list[tuple[int, str]] = []
        for last, label in zip(map(int, edges[1:]), map(str, labels), strict=True):
            if ends and ends[-1][1] == label:  # neighbours with one label are one period
                ends.pop()
            ends.append((last, label))
        return cls(int(edges[0]), tuple(ends))

    def label(self, hour: int) -> str:
        """The period of an hour."""
        for last, label in self._given():
            if self.first <= hour <= last:
                return label
        raise ImportError_(f"hour {hour} is in no skim period of network_los.yaml")

    def expression(self, hour: str) -> str:
        """The period of the hour that an expression gives: where(start <= 5, 'EA', where(start <= 9, 'AM', 'EV'))."""
        return _where((f"{hour} <= {last}", repr(label)) for last, label in self._given())

    def _given(self) -> tuple[tuple[int, str], ...]:
        if not self.ends:
            raise ImportError_("network_los.yaml has no skim_time_periods")
        return self.ends


MTC = Periods(3, ((5, "EA"), (9, "AM"), (14, "MD"), (18, "PM"), (24, "EV")))


def by_value(column: str, given: Iterable[tuple[str, str]]) -> str:
    """The expression given for the value of a column: where(column == 'a', x, where(column == 'b', y, z))."""
    return _where((f"{column} == {str(value)!r}", expression) for value, expression in given)


def _where(cases: Iterable[tuple[str, str]]) -> str:
    """The value of the first case whose test holds; the last case is the else."""
    *rest, (_, out) = cases
    for test, value in reversed(rest):
        out = f"where({test}, {value}, {out})"
    return out
