"""Two specifications of an estimation beside each other: which one says better what the survey's people chose.

Each was fitted by itself (core.estimation.specifications), so each has a log-likelihood for every choice
(`likelihood.parquet` beside its bundle). The two can be compared when these are the same choices of the same people:
`beside` says so, or says why not. Models that were fitted together are compared together, by one of two tests:

`ratio`      when one is the other with some of its coefficients held still: 2 x the difference in log-likelihood is no larger
             than a chi-squared number when those coefficients add nothing, with as many degrees of freedom as there are of
             them. Whether one is, is worked out from the utilities (`_special_case`), not from the names in the specs.
`closeness`  for any two others (Vuong 1989): the mean over the households of the difference in log-likelihood, over its
             standard error, once each has paid log(n) / 2 for every coefficient that it fits, as in BIC.

A difference counts at the 5% level. A choice of weights is no likelihood, so weighted fits have only the second test, with
the weights scaled to a mean of 1.

BIC is log(n) x the coefficients fitted - 2 x the log-likelihood, over n choices: lower is better.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from ...engine import ALT_COLUMN
from ...errors import SpecError
from ...machine.files import insist, write_whole
from ..reporting.text_format import percent
from .estimate import FIT, LIKELIHOOD, read_cells
from .estimation_data import FILE as BUNDLE, Bundle
from .fit import Data

LEVEL = 0.05  # a difference that chance alone makes less often than this counts
CLOSE = 1e-3  # of a log-likelihood: two fits nearer than this found the same
EXACT = 1e-6  # of the spread of the utilities: two models nearer than this say the same
RATIO, CLOSENESS, SAME = "ratio", "closeness", "same"
SEED = 7
SOME, ENOUGH = 16, 200  # one of so many choosers is looked at first, where that leaves enough of them


@dataclass(frozen=True)
class Side:
    """What one of the two found."""

    log_likelihood: float
    fitted: int  # how many coefficients
    bic: float | None  # None of a weighted fit
    rho: float  # rho-squared, against equal shares


@dataclass(frozen=True)
class Compared:
    """The models that were fitted together, in both."""

    models: list[str]
    choices: int
    households: int
    why: str | None = None  # why the two can't be compared
    first: Side | None = None
    second: Side | None = None
    test: str | None = None
    value: float | None = None  # of the test: a chi-squared number, or a z that is above 0 when the second is better
    extra: int | None = None  # the coefficients that one has more, for `ratio`
    chance: float | None = None  # how often chance alone gives as large a difference
    better: str | None = None  # "first", "second", or None when the survey can't tell
    weighted: bool = False

    def said(self, first: str, second: str) -> str:
        """The result in one sentence. first, second: what the two are called."""
        what = " and ".join(self.models)
        if self.why is not None:
            return f"{what}: {self.why}"
        if self.test == SAME:
            return f"{what}: the two say the same of every choice"
        assert self.chance is not None
        chance = "less than 0.1%" if self.chance < 0.001 else percent(self.chance)
        seen = f"chance alone makes as large a difference in {chance} of surveys"
        if self.better is None:
            return f"{what}: the survey can't tell which is better ({seen})"
        name, other = (first, second) if self.better == "first" else (second, first)
        if self.test == RATIO and self._smaller == self.better:
            more = "one more coefficient of" if self.extra == 1 else f"{self.extra} more coefficients of"
            adds = "adds" if self.extra == 1 else "add"
            return f"{what}: {name} is enough: the {more} {other} {adds} nothing that shows ({seen})"
        return f"{what}: {name} fits better than {other} ({seen})"

    @property
    def _smaller(self) -> str:
        assert self.first is not None and self.second is not None
        return "first" if self.first.fitted < self.second.fitted else "second"


def beside(first: Path, second: Path) -> list[Compared]:
    """Compare what two fits of one estimation found, each in its folder of results, a lot of models after the other."""
    one, two = (_read(folder) for folder in (first, second))
    lots = {tuple(f["models"]): f for f in two["fits"]}
    out = []
    for f in one["fits"]:
        other = lots.get(tuple(f["models"]))
        if other is None:
            why = "they were fitted together with other models in one of the two"
            out.append(Compared(f["models"], f["choosers"], f["households"], why))
        else:
            out.append(_compared(first, second, f, other, one, two))
    return out


def saved(first: Path, second: Path, folder: Path) -> list[Compared]:
    """`beside`, kept in `folder` until one of the two is fitted again. The app asks for it several times at once."""
    stamp = _hash(*((f / FIT).read_bytes() for f in (first, second)))
    file = folder / f"{first.name}__{second.name}.json"
    if file.is_file():
        have = json.loads(insist(file.read_bytes, folder))
        if have["of"] == stamp:
            return [
                Compared(**{**c, **{side: Side(**c[side]) for side in ("first", "second") if c[side]}})
                for c in have["compared"]
            ]
    out = beside(first, second)
    folder.mkdir(parents=True, exist_ok=True)
    write_whole(file, json.dumps({"of": stamp, "compared": [asdict(c) for c in out]}, indent=2) + "\n")
    return out


def _read(folder: Path) -> dict[str, Any]:
    if not (folder / FIT).is_file():
        raise SpecError(f"{folder} holds no fit")
    return json.loads((folder / FIT).read_text(encoding="utf-8"))


def side_of(fit: Mapping[str, Any]) -> Side:
    """What one lot of a fit found, as fit.json has it."""
    end, n = fit["log_likelihood"]["fitted"], fit["choosers"]
    equal = fit["log_likelihood"]["equal_shares"]
    bic = None if fit["weighted"] or not n else math.log(n) * fit["fitted"] - 2 * end
    return Side(end, fit["fitted"], bic, 1 - end / equal if equal else 0.0)


def _compared(a: Path, b: Path, one: dict, two: dict, says_a: dict, says_b: dict) -> Compared:
    """Two fits of the same models."""
    models, weighted = one["models"], one["weighted"] or two["weighted"]
    base = Compared(models, one["choosers"], one["households"], weighted=weighted)

    def with_(**more: Any) -> Compared:
        return replace(base, **more)

    for fit in (one, two):
        if fit["not_fitted"] is not None or not fit["settled"]:
            return with_(why="one of the two did not settle")
    first, second = side_of(one), side_of(two)
    if says_a["choices"] and any(says_a["choices"].get(m) != says_b["choices"].get(m) for m in models):
        n, m = one["choosers"], two["choosers"]
        shown = f"{n:,} choices and {m:,}" if n != m else "other choices, or other samples of zones"
        return with_(
            why=f"the two were fitted to different choices ({shown}), so their log-likelihoods can't be compared",
            first=first,
            second=second,
        )
    each = pl.concat([_choices(a, b, m) for m in models])
    gap = (each["second"] - each["first"]).to_numpy()
    if np.abs(gap).max(initial=0.0) < CLOSE and first.fitted == second.fitted:
        return with_(first=first, second=second, test=SAME, chance=1.0)
    if not weighted and first.fitted != second.fitted:
        small, large = (a, b) if first.fitted < second.fitted else (b, a)
        if all(_special_case(small, large, m) for m in models):
            more = abs(second.fitted - first.fitted)
            gained = abs(second.log_likelihood - first.log_likelihood)
            if (second.log_likelihood > first.log_likelihood) != (second.fitted > first.fitted):
                gained = 0.0  # to rounding, or the larger one stopped at a lower top
            chance = chi_squared_above(2 * gained, more)
            larger, smaller = ("second", "first") if second.fitted > first.fitted else ("first", "second")
            return with_(
                first=first, second=second, test=RATIO, value=2 * gained, extra=more, chance=chance,
                better=larger if chance < LEVEL else smaller,
            )  # fmt: skip
    z = _closeness(each, gap, second.fitted - first.fitted)
    chance = math.erfc(abs(z) / math.sqrt(2))
    better = None if chance >= LEVEL else "second" if z > 0 else "first"
    return with_(first=first, second=second, test=CLOSENESS, value=z, chance=chance, better=better)


def _choices(a: Path, b: Path, model: str) -> pl.DataFrame:
    """household, weight, first and second (the log of the chance that each fit gives the choice) of every choice."""
    key = json.loads((a / model / BUNDLE).read_text(encoding="utf-8"))["key"]
    who = pl.read_parquet(a / model / "choosers.parquet", columns=[key, "household", "weight"]).rename({key: "key"})
    for name, folder in (("first", a), ("second", b)):
        logs = pl.read_parquet(folder / model / LIKELIHOOD).rename({"log_likelihood": name})
        who = who.join(logs, on="key", how="inner", maintain_order="left")
    return who.select(pl.col("household").cast(pl.Int64), pl.col("weight").cast(pl.Float64), "first", "second")


def _closeness(each: pl.DataFrame, gap: np.ndarray, more: int) -> float:
    """Vuong's z of the second against the first, each household's choices taken together. more: the coefficients that the
    second has more."""
    n = each.height
    w = each["weight"].to_numpy()
    gained = gap * w / w.mean() - more * math.log(n) / (2 * n)
    house = each["household"].fill_null(-1 - pl.int_range(n))
    sums = pl.DataFrame({"h": house, "g": gained}).group_by("h").agg(pl.col("g").sum())["g"].to_numpy()
    spread = float(np.sqrt(((sums - sums.mean()) ** 2).sum() * len(sums) / max(len(sums) - 1, 1)))
    return float(sums.sum() / spread) if spread > 0 else 0.0


# ---------------------------------------------------------------- whether one is a special case of the other
def _special_case(small: Path, large: Path, model: str) -> bool:
    """Whether whatever values the coefficients of the smaller model take, some values of the larger one's give every
    alternative the same chance for everyone. Its values are looked for by least squares, at a place drawn near the
    smaller one's estimates: the utilities are what tells, so a term written another way is no other term. False when it
    can't be told, as of a choice among zones."""
    a, b = (_Model.read(folder, model) for folder in (small, large))
    if a is None or b is None or set(a.names) != set(b.names) or not _nests_fit(a, b):
        return False
    draw = np.random.default_rng(SEED)
    order = [b.names.index(name) for name in a.names]
    x = a.x + draw.normal(size=len(a.x)) * np.maximum(0.1 * np.abs(a.x), 1e-3)
    return b.reaches(a.utilities(x)[:, np.argsort(order)], a)  # in the order of b's alternatives


@dataclass
class _Model:
    """A fitted model, read back, with its coefficients to try others."""

    data: Data
    names: list[str]  # of its alternatives
    x: np.ndarray  # its estimates
    known: dict[tuple, int]  # the cells of its estimates: (name, index, alternative) -> which
    nests: dict[frozenset, tuple[float, int]] = field(default_factory=dict)  # members -> (scale, the estimate or -1)

    @staticmethod
    def read(folder: Path, model: str) -> _Model | None:
        bundle = Bundle(folder / model)
        if not isinstance(bundle.about["alternatives"], list) or bundle.patterns is not None or bundle.sizes:
            return None
        home = _read(folder)["home"].get(model, model)
        cells = read_cells(folder).filter(pl.col("model") == home)
        groups = {name: i for i, name in enumerate(cells["coefficient"].unique(maintain_order=True))}
        known = {(r["name"], r["index"], r["alt"]): groups[r["coefficient"]] for r in cells.iter_rows(named=True)}
        x = np.zeros(len(groups))
        for r in cells.iter_rows(named=True):
            x[groups[r["coefficient"]]] = r["after"]
        rows = bundle.coefficients.select("name", "index", ALT_COLUMN, "constant").iter_rows()
        takes = np.array([-1 if fixed else known.get((n, i or "", a or ""), -1) for n, i, a, fixed in rows], np.int64)
        out = _Model(Data(bundle, takes, len(x)), [str(a) for a in bundle.about["alternatives"]], x, known)
        out._read_nests()
        return out

    def _read_nests(self) -> None:
        data = self.data
        for q, nest in enumerate(data.nests):
            if nest.scale is None:
                continue
            which, value = data._scale(q)
            self.nests[self._members(q)] = (float(self.x[which]) if which >= 0 else value, which)

    def _members(self, q: int) -> frozenset:
        nest = self.data.nests[q]
        return frozenset(self.names[j] for j in nest.members).union(*(self._members(c) for c in nest.nests))

    def utilities(self, x: np.ndarray) -> np.ndarray:
        """A row per chooser, in the order of the bundle, and a column per alternative; minus infinity for one that they
        can't take."""
        out = np.empty((self.data.n, self.data.J))
        for first, last, _, V, _, _ in self.data._chunks(x):
            out[self.data.order[first:last]] = V
        return out

    def reaches(self, want: np.ndarray, other: _Model) -> bool:
        """Whether some values of its coefficients give these utilities, up to one number for each chooser."""
        there = np.isfinite(want)
        want = _centred(want, there)
        size = float(np.sqrt((want**2).mean())) or 1.0
        x = self.x.copy()
        for cell, i in self.known.items():  # those that both have start from the other's
            if (j := other.known.get(cell)) is not None:
                x[i] = other.x[j]
        # some of the choosers tell most models apart, and find the values that everyone is then asked about
        for one_of in (SOME, 1) if self.data.n > SOME * ENOUGH else (1,):
            near = self._nearest(want, there, size, x, one_of)
            if near is None:
                return False
            x = near
            V = self.utilities(x)
            if np.array_equal(np.isfinite(V), there) and _off(want - _centred(V, there)) < EXACT * size:
                return True
        return False

    def _nearest(
        self, want: np.ndarray, there: np.ndarray, size: float, x: np.ndarray, one_of: int
    ) -> np.ndarray | None:
        """The values that give one of so many choosers these utilities, looked for from x on; None without any."""
        for _ in range(12):
            H, g, off, n = np.zeros((len(x), len(x))), np.zeros(len(x)), 0.0, 0
            for first, last, here, V, dV, _ in self.data._chunks(x):
                some = slice(-first % one_of, None, one_of)
                at, V, dV = self.data.order[first:last][some], V[some], dV[some]
                mine = np.isfinite(V)
                if not np.array_equal(mine, there[at]):
                    return None
                D = np.where(mine[:, :, None], dV, 0.0)
                middle = D.sum(axis=1) / np.maximum(mine.sum(axis=1), 1)[:, None]
                D = np.where(mine[:, :, None], D - middle[:, None, :], 0.0)
                left = (want[at] - _centred(V, mine)).ravel()
                table = D.reshape(left.size, len(here))  # of these choosers no coefficient may count
                off += float(left @ left)
                n += left.size
                H[np.ix_(here, here)] += table.T @ table
                g[here] += table.T @ left
            if math.sqrt(off / max(n, 1)) < EXACT * size:
                return x
            scale = np.sqrt(np.maximum(np.diag(H), 1e-300))
            step = np.linalg.lstsq(H / np.outer(scale, scale), g / scale, rcond=1e-10)[0] / scale
            x = x + step
            if np.abs(step * scale).max(initial=0.0) < 1e-3 * EXACT * size:
                return None
        return None


def _centred(V: np.ndarray, there: np.ndarray) -> np.ndarray:
    """Utilities less their mean for each chooser, and 0 where an alternative can't be taken."""
    V = np.where(there, V, 0.0)
    return np.where(there, V - (V.sum(axis=1) / np.maximum(there.sum(axis=1), 1))[:, None], 0.0)


def _off(gap: np.ndarray) -> float:
    return math.sqrt(float((gap**2).mean())) if gap.size else 0.0


def _nests_fit(a: _Model, b: _Model) -> bool:
    """Whether b's nests can say what a's do: it has each of them, with a scale that can take the same values, and those
    that only b has can have the scale of the nest around them, where they change nothing."""
    if not set(a.nests) <= set(b.nests):
        return False
    for members, (scale, which) in a.nests.items():
        value, fitted = b.nests[members]
        if fitted < 0 and (which >= 0 or not math.isclose(scale, value, rel_tol=1e-9)):
            return False
    more = [b.nests[m][1] for m in set(b.nests) - set(a.nests)]
    shared = {b.nests[m][1] for m in a.nests}
    return all(w >= 0 for w in more) and len(set(more)) == len(more) and not set(more) & shared


# ---------------------------------------------------------------- chance
def chi_squared_above(x: float, freedom: int) -> float:
    """How often a chi-squared number of so many degrees of freedom is above x."""
    if x <= 0:
        return 1.0
    half = x / 2
    if freedom % 2 == 0:
        total = 0.0
        logs = [k * math.log(half) - math.lgamma(k + 1) for k in range(freedom // 2)]
    else:
        total = math.erfc(math.sqrt(half))
        logs = [(k - 0.5) * math.log(half) - math.lgamma(k + 0.5) for k in range(1, (freedom - 1) // 2 + 1)]
    return min(1.0, total + sum(math.exp(term - half) for term in logs))


# ---------------------------------------------------------------- which choices a fit was made to
def choices(folder: Path) -> str:
    """A hash of whose choices the bundle of a model holds, with what they weigh, and of the zones in their samples."""
    about = json.loads((folder / BUNDLE).read_text(encoding="utf-8"))
    key = about["key"]
    who = pl.read_parquet(folder / "choosers.parquet", columns=[key, "observed", "weight"]).sort(key)
    parts = [
        str(who[key].to_list()).encode(),
        str(who["observed"].to_list()).encode(),
        who["weight"].to_numpy().tobytes(),
    ]
    if about.get("sample") is not None:
        for file in sorted((folder / "utilities").glob("*.parquet")):
            parts += [pl.read_parquet(file, columns=[c])[c].to_numpy().tobytes() for c in (key, "alternative")]
    return _hash(*parts)


def _hash(*parts: bytes) -> str:
    out = hashlib.sha256()
    for part in parts:
        out.update(len(part).to_bytes(8, "little") + part)
    return out.hexdigest()[:16]
