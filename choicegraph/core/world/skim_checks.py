"""What is wrong with the values of skims, and with the zones they cover: `choicegraph check --data` says it. A run does not
look, as that would read every cell of every matrix.

    skim SOV_TIME: 1,475 negative values in AM, e.g. -5 from zone 4 to zone 1
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from functools import partial

import numpy as np
import polars as pl

from ...data import Skims
from ...skimstore import ALL, SkimStack, SkimStore
from ...two_zone_skims import TwoZoneSkims

# what is looked for, and what a cell of it holds
KINDS: dict[str, Callable[[np.ndarray], np.ndarray]] = {
    "NaN": np.isnan,
    "infinite": np.isinf,
    "negative": lambda v: (v < 0) & np.isfinite(v),
}
PAIRS = "between pairs of small zones"

Matrix = tuple[str, str, "np.ndarray | None", Callable[[], np.ndarray]]  # as SkimStore.stored gives them


class _Bad:
    """The cells of one kind in one skim, over its periods."""

    def __init__(self, value: float, origin: int, destination: int, period: str):
        self.count, self.periods = 0, list[str]()
        self.value, self.origin, self.destination, self.first = value, origin, destination, period

    def line(self, name: str, kind: str) -> str:
        periods = [p for p in self.periods if p not in (ALL, "")]
        in_ = f" in {', '.join(periods)}" if periods else ""
        value = f"{self.value:g} " if kind == "negative" else ""
        there = f" in {self.first}" if len(periods) > 1 else ""
        return (
            f"skim {name}: {self.count:,} {kind} value{'s' * (self.count != 1)}{in_}, "
            f"e.g. {value}from zone {self.origin} to zone {self.destination}{there}"
        )


def value_problems(skims: Skims, names: Collection[str]) -> list[str]:
    """A line for each of these skims and each kind of value that no model can use: NaN, infinite and negative."""
    large = skims.large if isinstance(skims, TwoZoneSkims) else skims
    found: dict[tuple[str, str], _Bad] = {}
    for name, period, values, cells in _matrices(large, names):
        _look(found, name, period, values, cells, large.zone_ids)
    if isinstance(skims, TwoZoneSkims):
        for name, pair in sorted(skims.small.pairs.items()):
            if name in names:
                _look_pairs(found, name, pair, skims.small.zone_ids)
    order = list(KINDS)
    return [
        bad.line(name, kind)
        for (name, kind), bad in sorted(found.items(), key=lambda i: (i[0][0], order.index(i[0][1])))
    ]


def _matrices(skims: Skims, names: Collection[str]) -> Iterator[Matrix]:
    """Every matrix of these skims that a model reads, of a stack the newest layer's."""
    seen: set[tuple[str, str]] = set()
    for layer in skims.layers if isinstance(skims, SkimStack) else [skims]:
        if isinstance(layer, SkimStore):
            matrices: Iterator[Matrix] = layer.stored(names)
        else:  # skims held in memory
            matrices = (
                (name, period, None, partial(_in_memory, layer, name, period))
                for name in sorted(set(names) & layer.names())
                for period in layer.periods()
                if layer.has(name, period)
            )
        for name, period, values, cells in matrices:
            if (name, period) not in seen:
                seen.add((name, period))
                yield name, period, values, cells


def _in_memory(skims: Skims, name: str, period: str) -> np.ndarray:
    return np.asarray(skims.matrix(name, period))


def _look(found, name: str, period: str, values: np.ndarray | None, cells: Callable[[], np.ndarray], zones) -> None:
    """Count a matrix's bad cells into `found`. A coded matrix's cells are read only when its table has a bad value."""
    read: np.ndarray | None = None
    for kind, is_bad in KINDS.items():
        if values is not None:
            of_table = is_bad(values)
            if not of_table.any():
                continue
            read = cells() if read is None else read
            bad = of_table[read]
        else:
            read = cells() if read is None else read
            bad = is_bad(read)
        n = int(np.count_nonzero(bad))
        if not n:
            continue
        if (name, kind) not in found:
            o, d = divmod(int(np.argmax(bad)), bad.shape[1])
            value = values[read[o, d]] if values is not None else read[o, d]
            found[name, kind] = _Bad(float(value), int(zones[o]), int(zones[d]), period)
        found[name, kind].count += n
        found[name, kind].periods.append(period)


def _look_pairs(found, name: str, pair, zones) -> None:
    """The listed pairs of small zones of one skim. A pair the skim does not have holds NaN, so NaN says nothing here."""
    values = np.asarray(pair.read)
    for kind, is_bad in KINDS.items():
        if kind == "NaN":
            continue
        bad = is_bad(values)
        n = int(np.count_nonzero(bad))
        if n:
            k = int(np.argmax(bad))
            o = int(np.searchsorted(pair.start, k, side="right")) - 1
            key = f"{name} {PAIRS}"
            found[key, kind] = _Bad(float(values[k]), int(zones[o]), int(zones[pair.dest[k]]), ALL)
            found[key, kind].count = n


def zones_without(zones: pl.Series, skims: Skims) -> str | None:
    """A line for the zones of the zones table that the skims lack: a model that reads a skim stops on one."""
    have = pl.Series(skims.zone_ids).cast(pl.Int64)
    lack = zones.filter(~zones.is_in(have.implode()))
    if not lack.len():
        return None
    shown = ", ".join(str(z) for z in lack.sort().head(5).to_list()) + (", ..." if lack.len() > 5 else "")
    one = lack.len() == 1
    return (
        f"zones: {lack.len():,} zone{'' if one else 's'} {'has' if one else 'have'} no skims, e.g. {zones.name} {shown}; "
        f"the skims have {have.len():,} zones"
    )
