"""Simulation engine (NumPy reference implementation).

Generic and stateless: contains no model-specific code. The flow is

    compiled = compile_model(spec, coefficients, submodels)   # checks spec + coefficients
    bound    = compiled.bind(ctx)                              # checks data, builds design
    bound.utilities() / probabilities() / logsums()
    bound.choose(streams) / simulate(streams) / explain(id)

Utilities are linear in parameters: U[n, j] = X[n, j, :] @ beta[n, :] + fixed[n, j].
beta varies by chooser only when a parameter is indexed by data.

Tables come in and go out as Polars DataFrames; all maths is NumPy. Sampled
destination logsums have a generated Numba kernel (logsum_plan.py, logsum_numba.py).
"""

from __future__ import annotations

import ast
import contextlib
import difflib
import functools
import itertools
import copy
from contextvars import ContextVar
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from collections.abc import Callable, Iterable
from typing import Any

import numpy as np
import polars as pl

from .data import PeriodGroups, DataContext, DataError, Skims
from .no_alternative import (
    BlankUtilities,
    NoAlternative,
    blank_availability,
    blank_refs,
    closed_by_prices,
    diagnose,
    diagnose_blank,
)
from .rng import (
    PARALLEL_PICK_MIN,
    NestKeys,
    RandomStreams,
    StepStream,
    alt_keys,
    error_terms,
    nest_keys,
    pick,
    pick_with_errors,
    sample_rows,
)
from .shadow import ALL, ShadowPrices
from .spec import (
    CONSTANT_PREFIX,
    SAMPLE_METHODS,
    SCALE,
    ALT,
    SKIM_NS,
    VIA_NS,
    ChoiceModel,
    Nest,
    Ref,
    SpecError,
    _param_name,
    is_constant_name,
    kept,
    prune,
)
from .expressions import apply_numpy
from .kernel_report import computed, given, refused
from .logsum_plan import varies_for
from .twozone import TwoZoneSkims

# where a destination model's compiled sample model (sample: spec:) sits among its sub-models
SAMPLE_KEY = "@sample"

KERNEL_ROWS = 2**18  # rows a logsum kernel computes utilities for at once for rows with their own destination
LOGSUM_ROWS = 2**15  # rows a logsum sub-model computes utilities for at once: bounds its memory, changes no result
# chooser and zone pairs from which a location model's logsums run in the compiled kernel
# (logsum_plan, logsum_numba). Fewer are quicker in NumPy than loading the kernel.
KERNEL_MIN_PAIRS = 4096
BLANK_STOPS = True  # a blank (NaN) utility stops the bind; tests that compare engines on NaN turn it off
BLANK_PAIRS_SHOWN = 200  # pairs of a logsum kernel with blank utilities that NumPy computes again, to name the term
# chooser and alternative cells from which a model over an alternatives table gets its utilities
# from a compiled kernel (utility_plan, utility_numba). Fewer are quicker in NumPy.
UTILITY_KERNEL_MIN_CELLS = 2**16
MOST_CORRECTION = 60.0  # the correction for a sample goes no higher, as in ActivitySim
SAMPLE_FUSED_ROWS = 1 << 15  # groups of like choosers the sample kernel draws for at a time: its memory is theirs
SAMPLE_BLOCK_MB = (
    128  # working memory of the sample model, which computes utilities for every zone for a block of choosers
)
# the sample model's rows kept from one chunk of choosers to the next (keeping_sample_rows)
_SAMPLE_ROWS: ContextVar[dict | None] = ContextVar("sample_rows", default=None)


@contextlib.contextmanager
def keeping_sample_rows():
    """Inside, a model run in chunks keeps the rows its sample model worked out: the
    probabilities of every zone for one group of like choosers (the same home zone and
    segment, say). A later chunk with choosers of that group draws from the row kept, so
    the sample model computes utilities for a group once in the run, not once in each chunk. Only for one
    model on one set of data and shadow prices; it keeps up to SAMPLE_BLOCK_MB."""
    token = _SAMPLE_ROWS.set({})
    try:
        yield
    finally:
        _SAMPLE_ROWS.reset(token)


# ---------------------------------------------------------------- coefficients
KEY_SEP = "/"  # between the keys of p.asc[chooser.purpose, alt]: work/walk
ONE_OF = "|"  # a list of values for one key: walk|bike
ANY = "*"  # any value of one key; alone, any index


ALT_COLUMN = "alt"  # in a loaded table, the column a value was written under
_COEF_SCHEMA = {"name": pl.String, "index": pl.String, "value": pl.Float64, ALT_COLUMN: pl.String}
_KEY_COLUMNS = ("name", "index", "value", "note")


def load_coefficients(path: str | Path) -> pl.DataFrame:
    """A coefficients CSV as one value per row: name, index, value, alt.

    The CSV has columns name, index (optional), value, one column per alternative the
    spec names, and note (optional). A row fills value, for a coefficient read as
    p.name, or alternative columns, for one read as p.name[alt]; a blank cell means
    the term does not enter that alternative.

    index holds the values a parameter is indexed by, one per key in the order the
    spec writes them, joined with "/": "work/peak" for p.asc[chooser.purpose,
    chooser.period, alt]. "*" matches any value of its key, a lone "*" matches any
    index, and "walk|bike" matches either value. The most specific row (fewest "*")
    wins, separately for each alternative.
    """
    try:
        df = pl.read_csv(path, comment_prefix="#", infer_schema_length=0)
    except pl.exceptions.ComputeError as exc:
        first = str(exc).splitlines()[0]
        raise SpecError(
            f"{path}: cannot read the coefficients CSV ({first}); a row has more fields than the header, "
            f"often a comma in a note: put the note in double quotes"
        ) from exc
    return _normalise_coefs(df, str(path))


def _normalise_coefs(df: pl.DataFrame, where: str = "coefficients") -> pl.DataFrame:
    """df, as written in a CSV or already loaded, as columns name, index, value, alt
    (alt is "" for a value row)."""
    missing = [c for c in ("name",) if c not in df.columns]
    if missing:
        raise SpecError(f"{where}: needs a name column")
    if "index" not in df.columns:
        df = df.with_columns(index=pl.lit(""))
    df = df.with_columns(pl.col("index").cast(pl.String).fill_null("").str.strip_chars())
    if ALT_COLUMN in df.columns:  # loaded already
        out = df.select("name", "index", pl.col("value").cast(pl.Float64), pl.col(ALT_COLUMN).fill_null(""))
    else:
        columns = [c for c in df.columns if c not in _KEY_COLUMNS]
        cells = [c for c in ("value", *columns) if c in df.columns]
        if not cells:
            raise SpecError(f"{where}: needs a value column, or one column per alternative")
        try:
            df = df.with_columns(
                (pl.col(c).str.strip_chars().replace("", None) if df[c].dtype == pl.String else pl.col(c))
                .cast(pl.Float64)
                .alias(c)
                for c in cells
            )
        except pl.exceptions.InvalidOperationError as exc:
            raise _in_file(where, _not_numbers(df, cells) or str(exc).splitlines()[0]) from None
        dupes = df.filter(df.select("name", "index").is_duplicated())
        if dupes.height:
            twice = ", ".join(
                sorted({r[0] + (f" [{r[1]}]" if r[1] else "") for r in dupes.select("name", "index").rows()})
            )
            raise _in_file(where, f"duplicate coefficients: {twice}; one row each")
        long = []
        for i, row in enumerate(df.iter_rows(named=True)):
            shown = f"{row['name']},{row['index']}"
            filled = [c for c in columns if row[c] is not None]
            value = row.get("value")
            if value is not None and filled:
                raise SpecError(f"{where}: row {shown} fills both value and {filled[0]}; fill one or the other")
            if value is None and not filled:
                raise SpecError(f"{where}: row {shown} has no value, under value or under an alternative")
            if value is not None:
                long.append((i, row["name"], row["index"], value, ""))
            long += [(i, row["name"], row["index"], row[c], c) for c in filled]
        out = pl.DataFrame(
            [r[1:] for r in long],
            schema={"name": pl.String, "index": pl.String, "value": pl.Float64, ALT_COLUMN: pl.String},
            orient="row",
        )
    dupes = out.filter(out.select("name", "index", ALT_COLUMN).is_duplicated())
    if dupes.height:
        raise SpecError(f"{where}: duplicate coefficients {dupes['name'].to_list()}")
    return out


def _in_file(where: str, what: str) -> SpecError:
    """An error in a coefficients CSV, which is then the file its message points at, not the spec that names it."""
    error = SpecError(f"{where}: {what}")
    if where.endswith(".csv"):
        error.file, error.line = where, None  # type: ignore[attr-defined]
    return error


def _not_numbers(df: pl.DataFrame, cells: list[str]) -> str:
    """The cells of a coefficients CSV that are not numbers, by row and column."""
    bad = []
    for c in cells:
        if df[c].dtype == pl.String:
            text = df[c].str.strip_chars().replace("", None)
            wrong = df.with_columns(text.alias(c)).filter(
                text.is_not_null() & text.cast(pl.Float64, strict=False).is_null()
            )
            bad += [
                f"{name}{f' [{index}]' if index else ''} has {value!r} under {c}"
                for name, index, value in wrong.select("name", "index", c).iter_rows()
            ]
    more = f" and {len(bad) - 3} more" if len(bad) > 3 else ""
    return f"{', '.join(bad[:3])}{more}; every value and alternative cell is a number or blank" if bad else ""


def as_coef_table(coefficients) -> pl.DataFrame:
    if isinstance(coefficients, pl.DataFrame):
        return _normalise_coefs(coefficients)
    if isinstance(coefficients, dict):
        return _normalise_coefs(
            pl.DataFrame({"name": list(coefficients), "value": [float(v) for v in coefficients.values()]})
        )
    return load_coefficients(coefficients)


def index_patterns(index: str, where: str = "coefficients") -> list[tuple[str, ...]]:
    """The keys one CSV index matches, with lists spread out: "work|school/*" gives
    ("work", "*") and ("school", "*"); "" gives (); a lone "*" gives ("*",)."""
    if not index:
        return [()]
    options = []
    for part in index.split(KEY_SEP):
        values = [v.strip() for v in part.split(ONE_OF)]
        if any(not v for v in values):
            raise SpecError(f"{where}: index {index!r} has an empty value; write a value, a list a|b or *")
        if ANY in values and len(values) > 1:
            raise SpecError(f"{where}: index {index!r} lists * with other values; * already matches them")
        options.append(values)
    out: list[tuple[str, ...]] = [()]
    for values in options:
        out = [p + (v,) for p in out for v in values]
    return out


def _wildness(pattern: tuple, key_len: int) -> int | None:
    """How many keys pattern leaves open when it matches a key of key_len values, or
    None when it can't match that many. A lone "*" is the least specific of all."""
    if pattern == (ANY,):
        return key_len + 1
    if len(pattern) != key_len:
        return None
    return sum(p == ANY for p in pattern)


def _covers(general: tuple, specific: tuple) -> bool:
    """Every key specific matches, general matches too."""
    if general == (ANY,):
        return True
    return len(general) == len(specific) and all(g in (ANY, s) for g, s in zip(general, specific))


def _ties(name: str, rows: list[tuple[tuple, str]], where: str) -> list[str]:
    """Pairs of rows of one parameter that match the same key equally well, with no
    more specific row to settle it: each is a lint error."""
    out = []
    wild = [(p, idx) for p, idx in rows if ANY in p]
    for i, (a, ia) in enumerate(wild):
        for b, ib in wild[i + 1 :]:
            if ia == ib or len(a) != len(b) or a.count(ANY) != b.count(ANY):
                continue
            if not all(x == y or ANY in (x, y) for x, y in zip(a, b)):
                continue  # no key matches both
            both = tuple(y if x == ANY else x for x, y in zip(a, b))
            if any(_covers(c, both) and c.count(ANY) < a.count(ANY) for c, _ in rows):
                continue
            shown = KEY_SEP.join(both)
            out.append(
                f"{where}: rows {name},{ia} and {name},{ib} both match {name}[{shown}] equally well; "
                f"add a row {name},{shown} or make one of them more specific"
            )
    return out


# ---------------------------------------------------------------- compile
def _has_zone(a: np.ndarray) -> np.ndarray:
    if a.dtype.kind in "iu":
        return np.ones(a.shape, dtype=bool)
    if a.dtype.kind == "f":
        return ~np.isnan(a)
    return np.vectorize(lambda z: z is not None and z == z, otypes=[bool])(a)


def _pinned(ref: Ref, period: PeriodGroups, shape: tuple[int, ...]) -> PeriodGroups:
    """The periods a skim reference reads: the model's own, or its one fixed period (`od.CAR_TIME__MD`)."""
    if ref.pinned is None:
        return period
    return PeriodGroups([ref.pinned], np.zeros(shape, dtype=np.int64))


def _leg_lookup(skims: Skims, name: str, o: np.ndarray, d: np.ndarray, period) -> np.ndarray:
    """A skim between two ends, NaN where an end has no zone (a tour without a lot)."""
    ok = _has_zone(np.asarray(o)) & _has_zone(np.asarray(d))
    if ok.all():
        return skims.lookup(name, o, d, period)
    out = np.full(np.shape(o), np.nan)
    if ok.any():
        per = period.labels[period.codes] if isinstance(period, PeriodGroups) else np.broadcast_to(period, ok.shape)
        o_ok, d_ok = np.asarray(o)[ok].astype(np.int64), np.asarray(d)[ok].astype(np.int64)
        out[ok] = skims.lookup(name, o_ok, d_ok, np.broadcast_to(per, ok.shape)[ok])
    return out


# Inside a model step a model is bound only by core's chunker (core.choice: run_named,
# bound_chunks, row_chunks, all_at_once; cg.model's own streams), so every step keeps to its
# chunk_mb. The value: None outside a model step (a notebook, a python step: any bind goes),
# the step's name inside one (a bind is refused), OPEN inside the chunker.
BIND_GATE: ContextVar[str | None] = ContextVar("bind_gate", default=None)
OPEN = ""


def check_bind(model: str) -> None:
    """Refuse a bind made inside a model step but outside core's chunker."""
    if step := BIND_GATE.get():
        raise SpecError(
            f"{step}: {model} was bound to its choosers outside core's chunker, so the step's chunk_mb "
            f"would not hold. A kind binds through step.chunks(...) or step.row_chunks(...), or inside "
            f'`with step.all_at_once("why"):` when it needs every row at once (docs/develop/index.md, Kinds)'
        )


@dataclass
class CompiledModel:
    spec: ChoiceModel
    coefficients: pl.DataFrame
    submodels: dict[str, "CompiledModel"] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    allow_stranded: bool = False  # rows with no available alternative are kept
    declared: ChoiceModel | None = None  # the spec before blank [alt] cells took terms out
    # the rows of the project's constants this spec reads (c.name), named c.name: they are looked up as
    # parameters, but they are not coefficients, so calibration and `with_coefficients` never touch them
    constants: pl.DataFrame = field(default_factory=lambda: pl.DataFrame(schema=_COEF_SCHEMA))

    def __post_init__(self):
        where = self.spec.coefficients or f"{self.spec.name} coefficients"
        self._patterns: dict[str, list] = {}
        self._rows: dict[str, list] = {}
        seen: dict[tuple, str] = {}
        for n, idx, v, column in itertools.chain(self.coefficients.iter_rows(), self.constants.iter_rows()):
            for keys in index_patterns(idx, f"{where}: {n}"):
                pattern = (*keys, column) if column else keys  # the alternative is the last key
                if (n, pattern) in seen:
                    raise SpecError(
                        f"{where}: rows {n},{seen[(n, pattern)]} and {n},{idx} both give {n}[{KEY_SEP.join(pattern)}]"
                    )
                seen[(n, pattern)] = idx
                self._patterns.setdefault(n, []).append((pattern, v))
                self._rows.setdefault(n, []).append((pattern, idx))
        ties = [t for n, rows in self._rows.items() for t in _ties(n, rows, where)]
        if ties:
            raise SpecError("\n".join(ties))
        # lookup tables (thousands of indexed rows, e.g. probability tables) -
        # exact matches by dict, wildcard scan narrowed by the first index position, memoised
        self._exact = {(n, p): v for n, ps in self._patterns.items() for p, v in ps}
        self._by_first: dict[tuple, list] = {}
        for n, ps in self._patterns.items():
            for p, v in ps:
                self._by_first.setdefault((n, p[0] if p else None), []).append((p, v))
        self._memo: dict[tuple, float] = {}
        self._coef_rows: dict[tuple, dict[tuple, np.ndarray]] = {}  # logsum_plan.coefficient_rows keeps its rows here
        self._check_resolves()

    @property
    def coef_names(self) -> list[str]:
        """Effective coefficient keys: the columns of the per-chooser beta matrix."""
        return self.spec.effective_keys()

    def parameter(self, name: str, key: tuple = ()) -> float:
        """Value of parameter `name` at index `key`; the most specific match wins."""
        memo_key = (name, tuple(key))
        if memo_key in self._memo:
            return self._memo[memo_key]
        pattern = self._match(name, tuple(key))
        if pattern is None:
            shown = f"{name}[{', '.join(map(str, key))}]" if key else name
            row = f"{name},{KEY_SEP.join(map(str, key))}" if key else name
            if is_constant_name(name):
                raise SpecError(
                    f"{self.spec.name}: constants.yaml has no value for {shown}; add {', '.join(map(str, key))}: "
                    f"<value> to {name[len(CONSTANT_PREFIX) :]}"
                )
            raise SpecError(
                f"{self.spec.name}: no value for {shown} in the coefficients file; add a row {row},<value> "
                f"(or a row with * to cover it, such as {name},*,0)"
            )
        self._memo[memo_key] = self._exact[(name, pattern)]
        return self._memo[memo_key]

    def _match(self, name: str, key: tuple) -> tuple | None:
        """The keys, as the coefficients file writes them, that give parameter `name` its value at `key`: the most
        specific match."""
        if (name, key) in self._exact:  # no wildcard: the most specific match
            return key
        first = key[0] if key else None
        candidates = (
            self._by_first.get((name, first), [])
            + self._by_first.get((name, ANY), [])
            + ([] if first is None else self._by_first.get((name, None), []))
        )
        best, best_wild = None, None
        for pattern, _ in candidates:
            wild = _wildness(pattern, len(key))
            if wild is None or not _covers(pattern, tuple(map(str, key))):
                continue
            if best_wild is None or wild < best_wild:
                best, best_wild = pattern, wild
        return best

    @functools.cached_property
    def values(self) -> pl.DataFrame:
        """Every value a parameter can take: the rows of `coefficients`, then those of the project's `constants`."""
        return pl.concat([self.coefficients, self.constants.select(self.coefficients.columns)])

    @functools.cached_property
    def _row_of(self) -> dict[tuple, int]:
        out = {}
        for i, (n, idx, _, column) in enumerate(self.values.iter_rows()):
            for keys in index_patterns(idx, n):
                out[(n, (*keys, column) if column else keys)] = i
        return out

    def value_row(self, name: str, key: tuple = ()) -> int:
        """Which row of `values` gives parameter `name` its value at index `key`."""
        self.parameter(name, key)  # an error when none does
        pattern = self._match(name, tuple(key))
        assert pattern is not None
        return self._row_of[(name, pattern)]

    def _index_values(self, node: ast.expr) -> tuple:
        """What one index of a parameter can be before data is read: the constant, the
        values its key declares, or (None,) for a value only the data knows."""
        if isinstance(node, ast.Constant):
            return (str(node.value),)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            ref = Ref(node.value.id, node.attr)
            for key in self.spec.keys.values():
                if key.ref == ref and key.values:
                    return key.values
        return (None,)

    def _check_resolves(self) -> None:
        """Every parameter the spec indexes by alternatives only has a row for each
        alternative it is used at, and one indexed by data has rows that can match
        those alternatives; the rest is checked when data is bound."""
        missing: list[str] = []
        for node in _param_nodes(self.spec):
            name = _param_name(node)
            if name not in self._patterns:
                continue  # reported by compile_model
            elts = []
            if isinstance(node, ast.Subscript):
                elts = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
            choices = [self._index_values(e) for e in elts]
            for fixed in itertools.product(*choices):  # each declared value of a key
                if all(f is not None for f in fixed):
                    try:
                        self.parameter(name, fixed)
                    except SpecError:
                        missing.append(f"{name}[{', '.join(map(str, fixed))}]")
                    continue
                ok = any(
                    p == (ANY,) or (len(p) == len(fixed) and all(f is None or x in (ANY, f) for x, f in zip(p, fixed)))
                    for p, _ in self._patterns[name]
                )
                if not ok:
                    missing.append(f"{name}[{', '.join(f if f is not None else '?' for f in fixed)}]")
        gone = sorted({m for m in missing if is_constant_name(m)})
        if gone:
            raise SpecError(
                f"{self.spec.name}: constants.yaml has no value for {', '.join(gone)}; add the key to that table"
            )
        if missing:
            raise SpecError(
                f"{self.spec.name}: no row in the coefficients file for {', '.join(sorted(set(missing)))}; "
                f"add one (a row with * covers many, such as asc,*,0)"
            )

    def cell(self, item: ast.AST) -> str:
        """The values of the coefficients one alternative's term reads, for spec show:
        "1" for a term with none, "by chooser.purpose" for one that varies by data.
        A term that reads several names each one."""
        out = []
        names = []
        for node in _param_nodes_in(item):
            names.append(_param_name(node))
            idx = []
            if isinstance(node, ast.Subscript):
                idx = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            varies = [ast.unparse(e) for e in idx if not isinstance(e, ast.Constant)]
            if varies:
                out.append(f"by {', '.join(varies)}")
            else:
                out.append(
                    f"{self.parameter(_param_name(node), tuple(str(e.value) for e in idx if isinstance(e, ast.Constant))):g}"
                )
        if len(out) > 1:
            out = [f"{n} {v}" for n, v in zip(names, out, strict=True)]
        return ", ".join(out) or "1"

    def coefficient_table(self, name: str) -> pl.DataFrame:
        """Parameter `name` as the spec reads it: for p.name[..., alt],
        one row per value of its other keys (a value the CSV names, or * for any
        other) and one column per alternative; otherwise its CSV rows."""
        if name not in self._patterns:
            raise SpecError(f"{self.spec.name}: no parameter {name!r} in the coefficients file")
        layout = None
        for node in _param_nodes(self.spec):
            if isinstance(node, ast.Subscript) and _param_name(node) == name:
                elts = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
                if any(hasattr(e, "_alt") for e in elts):
                    layout = [None if hasattr(e, "_alt") else ast.unparse(e) for e in elts]
                    break
        if layout is None:
            rows = self.coefficients.filter(pl.col("name") == name)
            return rows.select("index", "value")
        keys = [i for i, k in enumerate(layout) if k is not None]
        values = {
            i: sorted({p[i] for p, _ in self._patterns[name] if len(p) == len(layout) and p[i] != ANY}) + [ANY]
            for i in keys
        }
        combos: list[tuple] = [()]
        for i in keys:
            combos = [c + (v,) for c in combos for v in values[i]]
        out: dict[str, list] = {str(layout[i]): [c[n] for c in combos] for n, i in enumerate(keys)}
        for alt in self.spec.alternative_names:
            col: list[float | None] = []
            for combo in combos:
                given = iter(combo)
                key = tuple(alt if k is None else next(given) for k in layout)
                try:
                    col.append(self.parameter(name, key))
                except SpecError:
                    col.append(None)
            out[alt] = col
        return pl.DataFrame(
            out,
            schema={
                **{k: pl.String for k in out if k not in self.spec.alternative_names},
                **{a: pl.Float64 for a in self.spec.alternative_names},
            },
        )

    def with_constants(self, changes: dict) -> "CompiledModel":
        """The same model with other values for some of the project's constants ({name: number or table}), as
        `Constants.with_changes` checks them. Its sub-models read the same constants. No kernel is compiled
        again: a constant is read from the parameter path, with the coefficients."""
        spec = self.declared or self.spec
        if spec.constants is None:
            raise SpecError(f"{self.spec.name}: has no constants to change; its project has no constants.yaml")
        new = replace(spec, constants=spec.constants.with_changes(changes, self.spec.name))
        subs = {name: sub.with_constants(changes) for name, sub in self.submodels.items()}
        return compile_model(new, self.coefficients, subs)

    def with_coefficients(self, coefficients, submodels: dict[str, "CompiledModel"] | None = None) -> "CompiledModel":
        """Same spec, new coefficients (and, when given, new sub-models): used by calibration loops."""
        return compile_model(
            self.declared or self.spec, coefficients, self.submodels if submodels is None else submodels
        )

    def bind(
        self,
        ctx: DataContext,
        choosers: pl.DataFrame | None = None,
        apply_filter: bool = True,
        shadow: ShadowPrices | None = None,
        unit: str | None = None,
        draws: StepStream | None = None,
        picks: tuple[np.ndarray, np.ndarray] | None = None,
        sample_method: str | None = None,
        terms: bool = True,
        skip_stranded: bool = False,
        observed: np.ndarray | None = None,
    ) -> "BoundModel":
        """The model on these choosers. unit names the table the choosers are rows of
        when it is not the spec's own: a tour mode model evaluated for each person and
        zone, as the logsum of a location model, binds to persons. draws is the random
        stream a model with sample: draws its alternatives from; picks is instead a
        sample drawn outside the model, (times each alternative was drawn, its
        probability in the sample), both (choosers, alternatives), for a model kind
        that samples over more than one model run, such as origin-destination pairs.
        sample_method is how a spec whose sample: names no method draws (replacement
        when left out). terms=False is the caller's promise never to ask this bind for the
        value of a term (reasons, the design array, a recompute): the utilities of a model over
        an alternatives table then come from a compiled kernel, which makes none of them.
        skip_stranded: choosers with no available alternative do not stop the bind; the error
        that would have stopped it is kept as `stranded_error`, for the caller to drop them.
        observed: the row of the alternatives table each chooser is known to have chosen, which makes the sample one
        to fit coefficients to (`BoundModel._with_observed`)."""
        check_bind(self.spec.name)
        df = ctx.table(self.spec.choosers) if choosers is None else choosers
        problems = ctx.check(df, self.spec.requires(), set(self.submodels))
        if problems:
            raise DataError(f"{self.spec.name}: data does not meet the spec:\n  " + "\n  ".join(problems))
        if self.spec.filter is not None and apply_filter:
            df = df.filter(pl.Series(self.keeps(ctx, df, unit)))
        bound = BoundModel(
            self,
            ctx,
            df,
            unit=unit,
            draws=draws,
            picks=picks,
            shadow=shadow,
            sample_method=sample_method,
            terms=terms,
            skip_stranded=skip_stranded,
            observed=observed,
        )
        return bound.with_shadow(shadow) if shadow is not None else bound

    def keeps(self, ctx: DataContext, df: pl.DataFrame, unit: str | None = None) -> np.ndarray:
        """Which rows of df the spec's filter: keeps (all of them with no filter)."""
        if self.spec.filter is None:
            return np.ones(df.height, dtype=bool)
        pre = BoundModel(self, ctx, df, build=False, unit=unit)
        return np.asarray(pre._eval(self.spec.filter.tree, template=False), dtype=bool)

    def simulate(
        self,
        ctx: DataContext,
        streams: RandomStreams,
        chunk_size: int | None = None,
        method: str = "eet",
        shadow: ShadowPrices | None = None,
    ) -> pl.DataFrame:
        """Bind and simulate in chunks. Results are identical for any chunk size."""
        df = ctx.table(self.spec.choosers)
        draws = streams.step(f"{self.spec.name}.sample") if self.spec.sample else None
        if not chunk_size:
            return self.bind(ctx, df, shadow=shadow, draws=draws).simulate(streams, method)
        with keeping_sample_rows():
            return pl.concat(
                [
                    self.bind(ctx, df.slice(i, chunk_size), shadow=shadow, draws=draws).simulate(streams, method)
                    for i in range(0, df.height, chunk_size)
                ]
            )

    text_values: frozenset[str] = frozenset()  # row and alternative values the data showed to be text

    def utility_kernel(self) -> tuple | str:
        """(plan, kernel) of the utilities of this model over an alternatives table, or the
        reason it has none (utility_plan says why); asked once for each set of values the
        data showed to be text (`text_values`: a comparison of them is a given)."""
        return self._kernel("utilities")

    def sample_kernel(self) -> tuple | str:
        """`utility_kernel` for the kernel that draws the sample of a sample model: the
        utilities over every zone, their probabilities and the draws, in one pass. A model
        whose utilities read a sub-model's logsum or a timetable has none: the engine works
        those out, and it computes such a model with the utility kernel."""
        return self._kernel("sample")

    def _kernel(self, kind: str) -> tuple | str:
        cache = self.__dict__.setdefault("_utility_kernels", {})
        if (kind, self.text_values) not in cache:
            try:
                from . import utility_numba
                from .utility_plan import NotPlanned, plan_utilities

                plan = plan_utilities(self.spec, self.text_values)
                if kind == "sample" and plan.givens:
                    raise NotPlanned("the utilities read a value NumPy works out for the kernel")
                make = utility_numba.kernel if kind == "utilities" else utility_numba.sample_kernel
                cache[kind, self.text_values] = (plan, make(plan))
            except NotPlanned as exc:
                cache[kind, self.text_values] = str(exc)
        return cache[kind, self.text_values]

    def row_kernel(self) -> tuple | str | None:
        """(plan, kernel) of the utilities of this model with named alternatives, the reason it has
        none (logsum_plan says why), or None when it is not worth one (`worth_a_row_kernel`); asked once."""
        if not hasattr(self, "_row_kernel"):
            try:
                from .logsum_numba import row_kernel
                from .logsum_plan import NotPlanned, plan_logsums, worth_a_row_kernel

                plan = plan_logsums(self.spec)
                self._row_kernel: tuple | str | None = (plan, row_kernel(plan)) if worth_a_row_kernel(plan) else None
            except NotPlanned as exc:
                self._row_kernel = str(exc)
        return self._row_kernel

    def kernel_logsums(
        self,
        ctx: DataContext,
        choosers: pl.DataFrame,
        row: np.ndarray,
        zone_ids: np.ndarray,
        zone: np.ndarray,
        unit: str | None = None,
        varies: str = "dest",
        stop: Callable[[DataError], None] | None = None,
    ) -> np.ndarray | None:
        """This model's logsum for each pair (choosers[row[q]], zone_ids[zone[q]]) from its
        compiled kernel: what bind(...).logsums() gives for those choosers with od.dest set
        to the zone (with varies="orig": od.orig, for a logsum from the zone), to rounding.
        None when the model or the data has no kernel (logsum_plan says which), and the
        caller computes its utilities with NumPy. stop: called with the error of blank values in
        place of raising it (`BoundModel._stop_in_logsum`)."""
        from .logsum_plan import NotPlanned, inputs, plan_logsums

        kernels = self.__dict__.setdefault("_logsum_kernels", {})
        if varies not in kernels:
            try:
                from .logsum_numba import kernel

                plan = plan_logsums(self.spec, varies)
                kernels[varies] = (plan, kernel(plan))  # or why there is none
            except NotPlanned as exc:
                kernels[varies] = str(exc)
        if isinstance(kernels[varies], str):
            refused(self.spec.name, kernels[varies])
            return None
        plan, run = kernels[varies]
        stop = stop or _raise
        self._check_pairs(ctx, choosers, row, zone_ids, zone, unit, varies, stop)
        try:
            parts = inputs(plan, self, ctx, choosers, row, zone_ids, zone, unit)
        except NotPlanned as exc:
            refused(self.spec.name, str(exc))
            return None
        out, stranded = np.empty(len(row)), 0
        for pairs, arrays in parts:
            out[pairs], bad = run(arrays)
            stranded += bad
        if stranded and not self.allow_stranded:
            ids = choosers[ctx.id_column(unit or self.spec.choosers)].to_numpy()[row[np.isneginf(out)]]
            raise DataError(
                f"{self.spec.name}: {stranded} choosers have no available alternative, e.g. ids {ids[:5].tolist()}"
            )
        if BLANK_STOPS and not out.sum() < np.inf:  # NaN or +inf (+inf and -inf also sum to NaN)
            blank = np.flatnonzero(~(out < np.inf))
            if blank.size:
                stop(self._blank_pairs(ctx, choosers, row, zone_ids, zone, unit, varies, blank))
        computed(self.spec.name, len(row), kernel=True)
        return out

    def _check_pairs(self, ctx, choosers, row, zone_ids, zone, unit, varies, stop) -> None:
        """Stop when a missing value decides an availability of one of these pairs (see blank_availability). The pairs
        are looked at only when a column that the availability reads has a missing value."""
        key = self.spec.od.get(varies)
        if not BLANK_STOPS or all(a.available is None for a in self.spec.alternatives):
            return
        if not (isinstance(key, Ref) and key.ns == "chooser"):
            return
        # a relation is read through the chooser's own columns, and a zone's columns by the pairs' zones
        refs = blank_refs(BoundModel(self, ctx, choosers, build=False, unit=unit))
        for lo in range(0, len(row) if refs else 0, KERNEL_ROWS):
            at = slice(lo, lo + KERNEL_ROWS)
            frame = choosers[row[at]].with_columns(pl.Series(key.name, zone_ids[zone[at]]))
            error = blank_availability(BoundModel(self, ctx, frame, build=False, unit=unit), refs)
            if error is not None:
                stop(error)

    def _blank_pairs(self, ctx, choosers, row, zone_ids, zone, unit, varies, blank: np.ndarray) -> DataError:
        """The stop for the pairs of a logsum kernel that came out NaN or +inf: NumPy computes utilities for the first
        of them, which names the term; the choosers are all those of the pairs."""
        ids = choosers[ctx.id_column(unit or self.spec.choosers)].to_numpy()[row[blank]]
        key = self.spec.od.get(varies)
        if isinstance(key, Ref) and key.ns == "chooser":
            first = blank[:BLANK_PAIRS_SHOWN]
            frame = choosers[row[first]].with_columns(pl.Series(key.name, zone_ids[zone[first]]))
            try:
                self.bind(ctx, frame, apply_filter=False, unit=unit)
            except BlankUtilities as exc:
                return type(exc)(exc.model, exc.unit, np.unique(ids), exc.rows)
        return DataError(
            f"{self.spec.name}: {blank.size} (chooser, zone) pairs have blank (NaN) or infinite utilities, "
            f"e.g. choosers {np.unique(ids)[:5].tolist()}"
        )


def _raise(error: DataError) -> None:
    raise error


def compile_model(
    spec: ChoiceModel, coefficients=None, submodels: dict[str, CompiledModel] | None = None
) -> CompiledModel:
    """The spec with its coefficients (and the project's constants it reads, `spec.constants`). A spec read from a
    file is compiled once for each content of its files and constants; every call gets its own copy, with its own
    sub-models."""
    parsed = getattr(spec, "_parsed", None)
    if parsed is None or coefficients is not None or not spec.coefficients:
        return _compile_model(spec, coefficients, submodels)
    source, files = parsed
    constants = getattr(spec.constants, "fingerprint", None)
    compiled = kept(
        ("model", source, spec.coefficients, constants),
        lambda: _compile_model(spec),
        lambda _: [*files, spec.coefficients],
    )
    model = copy.copy(compiled)
    model.submodels, model.warnings = dict(submodels or {}), list(model.warnings)
    return model


def _compile_model(
    spec: ChoiceModel, coefficients=None, submodels: dict[str, CompiledModel] | None = None
) -> CompiledModel:
    names = spec.parameter_names()
    needed = {n for n in names if not is_constant_name(n)}  # the coefficients file gives these
    if coefficients is None and not spec.coefficients and not needed:
        coefficients = pl.DataFrame({"name": [], "value": []}, schema={"name": pl.String, "value": pl.Float64})
    if coefficients is None:
        if not spec.coefficients:
            raise SpecError(f"{spec.name}: no coefficients given and none named in the spec")
        coefficients = spec.coefficients
    table = as_coef_table(coefficients)
    have = set(table["name"].to_list())
    missing = sorted(needed - have)
    if missing:
        raise SpecError(f"{spec.name}: coefficients missing from file: {missing}{_near_rows(missing, have, needed)}")
    constants = _constant_table(spec, names - needed)
    declared = spec
    spec = prune(spec, _blank_cells(spec, table, needed))
    _check_key_values(spec, table)
    warnings = list(spec.notes)
    warnings += [f"{spec.name}: coefficient {c!r} is in the file but unused" for c in sorted(have - needed)]
    model = CompiledModel(spec, table, dict(submodels or {}), warnings, declared=declared, constants=constants)
    check_nest_scales(spec, {n.scale: np.array([model.parameter(SCALE, (n.name,))]) for n in spec.nests})
    return model


def _near_rows(missing: list[str], have: set[str], needed: set[str]) -> str:
    """`; did you mean ...?` for coefficients the file lacks: a row that no term reads is the likelier slip."""
    near = {}
    for name in missing:
        for rows in (have - needed, have):
            close = difflib.get_close_matches(name, sorted(rows), n=1, cutoff=0.8)
            if close:
                near[name] = close[0] + (", a row that no term reads" if close[0] not in needed else "")
                break
    if not near:
        return ""
    if len(missing) == 1:
        return f"; did you mean {near[missing[0]]}?"
    return "; did you mean " + "; ".join(f"for {name}: {row}" for name, row in near.items()) + "?"


def _constant_table(spec: ChoiceModel, wanted: set[str]) -> pl.DataFrame:
    """The rows (name, index, value, alt) of the constants a spec reads, named c.<name>, from the project's
    constants. Raises SpecError for a constant the project lacks (with the nearest name), a table read as one
    number, a number indexed, or a constant read both by alternative and by data."""
    if not wanted:
        return pl.DataFrame(schema=_COEF_SCHEMA)
    constants = spec.constants
    shown = ", ".join(sorted(wanted))
    if constants is None:
        raise SpecError(
            f"{spec.name}: reads {shown}, but there is no constants.yaml: the spec runs in a project that has one"
        )
    reads: dict[str, tuple[bool, set[int]]] = {}  # name -> (read by [alt], how many keys each read gives)
    for node in _param_nodes(spec):
        name = _param_name(node)
        if name not in wanted:
            continue
        elts = []
        if isinstance(node, ast.Subscript):
            elts = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        by_alt = any(hasattr(e, "_alt") for e in elts)
        seen_alt, lengths = reads.get(name, (by_alt, set()))
        if seen_alt != by_alt:
            raise SpecError(f"{spec.name}: {name} is read both with [alt] and without; use two names")
        reads[name] = (by_alt, lengths | {len(elts)})
    wanted_alt: dict[str, bool] = {}
    for name, (by_alt, lengths) in sorted(reads.items()):
        short = name[len(CONSTANT_PREFIX) :]
        if short not in constants.values:
            raise SpecError(f"{spec.name}: reads {name}, which constants.yaml does not have{constants.near(short)}")
        table = isinstance(constants.values[short], dict)
        if table and 0 in lengths:
            raise SpecError(
                f"{spec.name}: {name} is a table of numbers by code; read one with {name}[chooser.<column>] or {name}[alt]"
            )
        if table and lengths - {1}:
            raise SpecError(f"{spec.name}: {name} is a table keyed by one code: {name}[key]")
        if not table and lengths != {0}:
            raise SpecError(
                f"{spec.name}: {name} is one number in constants.yaml, so it is read as {name}, with no [...]"
            )
        wanted_alt[short] = by_alt
    rows = constants.rows(wanted_alt, spec.name)
    return pl.DataFrame(rows, schema=_COEF_SCHEMA, orient="row")


def _blank_cells(spec: ChoiceModel, table: pl.DataFrame, needed: set[str]) -> set[tuple[str, str]]:
    """The (name, alternative) of every p.name[..., alt] with no cell for that
    alternative in any row, after checking that each coefficient fills value or
    alternative columns as the spec reads it."""
    where = Path(spec.coefficients).name if spec.coefficients else f"{spec.name} coefficients"
    by_alt: dict[str, bool] = {}
    for node in _param_nodes(spec):
        name = _param_name(node)
        idx = (
            node.slice.elts
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Tuple)
            else ([node.slice] if isinstance(node, ast.Subscript) else [])
        )
        column = any(hasattr(i, "_alt") for i in idx)
        if by_alt.setdefault(name, column) != column:
            raise SpecError(f"{spec.name}: p.{name} is read both with [alt] and without; use two names")
    for name in needed - set(by_alt):
        by_alt[name] = False  # read by shadow_pricing or a nest
    alts = spec.alternative_names
    filled: dict[str, set[str]] = {}
    for name, index, _, column in table.iter_rows():
        if name not in needed:
            continue
        if by_alt[name] and not column:
            raise SpecError(
                f"{where}: row {name},{index} fills value, but {spec.name} reads p.{name}[..., alt]; "
                f"put the values under the alternatives' columns"
            )
        if column and not by_alt[name]:
            raise SpecError(
                f"{where}: row {name},{index} fills the column {column}, but {spec.name} reads p.{name} "
                f"without [alt]; put the value under value"
            )
        if column:
            if column not in alts:
                raise SpecError(
                    f"{where}: row {name},{index} fills the column {column!r}, which is not an alternative "
                    f"of {spec.name}: {list(alts)}"
                )
            filled.setdefault(name, set()).add(column)
    return {(name, alt) for name, have in filled.items() for alt in alts if alt not in have}


def _check_key_values(spec: ChoiceModel, table: pl.DataFrame) -> None:
    """A coefficient indexed by a key with declared values: no row names another value."""
    declared = {k.ref: (name, k.values) for name, k in spec.keys.items() if k.values}
    if not declared:
        return
    reads: dict[str, set[tuple]] = {}  # parameter -> the refs of its index, in each place it is read
    for node in _param_nodes(spec):
        if not isinstance(node, ast.Subscript):
            continue
        elts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        refs = tuple(
            Ref(e.value.id, e.attr) if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) else None
            for e in elts
        )
        reads.setdefault(_param_name(node), set()).add(refs)
    where = Path(spec.coefficients).name if spec.coefficients else f"{spec.name} coefficients"
    for name, index, _, column in table.iter_rows():
        places = reads.get(name, set())
        for pattern in index_patterns(index, f"{where}: {name}"):
            keys = (*pattern, column) if column else pattern
            for i, value in enumerate(keys):
                at = {refs[i] if len(refs) == len(keys) else None for refs in places}
                ref = at.pop() if len(at) == 1 else None
                if ref in declared and value != ANY and value not in declared[ref][1]:
                    key, values = declared[ref]
                    raise SpecError(
                        f"{where}: row {name},{index} names {value!r}, which is not one of keys.{key}.values: "
                        f"{list(values)}"
                    )


def check_nest_scales(spec: ChoiceModel, scales: dict[str, np.ndarray]) -> None:
    """Nest scales are absolute, each relative to the root (the Daly form): every scale
    is in (0, 1], and a nest inside another nest has a scale no larger than its parent's.
    `scales` holds each scale's value, per chooser or as one value."""
    for nest in spec.nests:
        mu = scales.get(nest.scale)
        if mu is not None and ((mu <= 0) | (mu > 1)).any():
            raise SpecError(f"{spec.name}: nest {nest.name}'s scale p.{nest.scale} must be in (0, 1], got {_span(mu)}")
    parent = {m: n for n in spec.nests for m in n.members}
    for nest in spec.nests:
        mu, up = scales.get(nest.scale), parent.get(nest.name)
        if up is None or mu is None:
            continue
        mu_up = scales.get(up.scale)
        if mu_up is not None and (mu > mu_up).any():
            raise SpecError(
                f"{spec.name}: nest {nest.name} sits inside nest {up.name}, so its scale p.{nest.scale} "
                f"({_span(mu)}) must be no larger than p.{up.scale} ({_span(mu_up)}). Scales are "
                f"absolute, relative to the root: an ActivitySim nest coefficient is relative to its "
                f"parent, so its scale here is the product of the coefficients down its path"
            )


def _span(values: np.ndarray) -> str:
    lo, hi = float(np.min(values)), float(np.max(values))
    return f"{lo:g}" if lo == hi else f"{lo:g} to {hi:g}"


def _param_nodes_in(tree: ast.AST):
    """Every p.name and p.name[...] in tree, also inside the attributes it reads (a constant, c.name, can be
    there; each shared attribute tree is searched once and its answer kept on it)."""
    stack = [tree]
    while stack:
        node = stack.pop()
        if node is not tree and getattr(node, "_local_key", None) is not None:
            found = getattr(node, "_param_nodes", None)
            if found is None:
                found = tuple(_param_nodes_in(node))
                node._param_nodes = found  # type: ignore[attr-defined]
            yield from found
            continue
        leaf = node.value if isinstance(node, ast.Subscript) else node
        if isinstance(leaf, ast.Attribute) and isinstance(leaf.value, ast.Name) and leaf.value.id == "p":
            yield node
            if isinstance(node, ast.Subscript):
                stack.append(node.slice)
            continue
        stack.extend(ast.iter_child_nodes(node))


def _param_text(node: ast.AST) -> str:
    """ast.unparse of a p.name or p.name[...] node, kept on it: a big spec asks for it of the same nodes many times."""
    text = getattr(node, "_text", None)
    if text is None:
        text = node._text = ast.unparse(node)  # type: ignore[attr-defined]
    return text


def _param_nodes(spec: ChoiceModel):
    """Every p.name and p.name[...] the spec reads: in its coefficients and inside data
    transforms (a Box-Cox lambda)."""
    trees = [e.tree for e in spec.effective.values()]
    trees += [t.expr.tree for a in spec.alternatives for t in a.terms]
    trees += [a.available.tree for a in spec.alternatives if a.available is not None]
    if spec.filter is not None:
        trees.append(spec.filter.tree)
    seen = set()
    for tree in trees:
        for node in _param_nodes_in(tree):
            key = _param_text(node)
            if key not in seen:
                seen.add(key)
                yield node


# ---------------------------------------------------------------- bound model
class BoundModel:
    def __init__(
        self,
        compiled: CompiledModel,
        ctx: DataContext,
        choosers: pl.DataFrame,
        build: bool = True,
        unit: str | None = None,
        draws: StepStream | None = None,
        picks: tuple[np.ndarray, np.ndarray] | None = None,
        shadow: ShadowPrices | None = None,
        sample_method: str | None = None,
        terms: bool = True,
        skip_stranded: bool = False,
        observed: np.ndarray | None = None,
    ):
        """skip_stranded, observed: see CompiledModel.bind. terms: whether the value of a term may be asked for (see CompiledModel.bind).
        shadow: prices the sample model (sample:) draws with too, as in ActivitySim,
        whose sample spec carries the same shadow price terms; with_shadow adds them
        to this model's own utilities."""
        if compiled.spec.alternatives_table is not None:  # the spec's own alternatives (grid:)
            name = compiled.spec.alternatives_from
            assert name is not None
            ctx = ctx.with_table(name, compiled.spec.alternatives_table, name)
        self.compiled, self.spec, self.ctx = compiled, compiled.spec, ctx
        self.choosers = choosers
        self.unit = unit
        self.id_col = ctx.id_column(unit or self.spec.choosers)
        self.ids = choosers[self.id_col].to_numpy()
        self.n = choosers.height
        self._cache: dict[tuple, Any] = {}
        self._draws = draws  # kept so explain can draw one chooser's sample again
        self._sample_method = sample_method
        self.terms = terms
        self._skip_stranded = skip_stranded
        self._observed = observed
        self.stranded_error: NoAlternative | None = None  # the stop a skip_stranded bind went on past
        self.blank = np.zeros(self.n, bool)  # the choosers of it whom a missing value keeps from choosing
        self.kept: pl.DataFrame | None = None  # core.choice.model_chunks: columns of the chunk's rows before the filter
        self.variant = 0  # core.choice.model_chunks: which of the kind's variants of the chunk this is
        self.shadow: ShadowPrices | None = None
        self._sp_term: np.ndarray | None = None
        self._U0: np.ndarray | None = None
        if self.spec.alternatives_from:
            zones = ctx.table(self.spec.alternatives_from)
            self.alt_ids = zones[ctx.id_column(self.spec.alternatives_from)].to_numpy()
            self.alt_names = tuple(self.alt_ids.tolist())
        else:
            self.alt_names = self.spec.alternative_names
        self.J = len(self.alt_names)
        # a model that draws its own sample holds only the zones each chooser drew, as rows
        # of the alternatives table, (n, J) like alt_ids; every_alt_id is the whole table's
        self.drawn: np.ndarray | None = None
        self.every_alt_id: Any = getattr(self, "alt_ids", None)
        self.picks: np.ndarray | None = None  # times each alternative was drawn (sample:)
        self.pick_prob: np.ndarray | None = None  # its probability in the sample model
        if build:
            if picks is not None:
                if not self.spec.sample:
                    raise SpecError(f"{self.spec.name}: picks are a sample, so the spec needs sample:")
                counts, prob = (np.asarray(a) for a in picks)
                if counts.shape != (self.n, self.J) or prob.shape != (self.n, self.J):
                    raise DataError(f"{self.spec.name}: picks must be (choosers, alternatives), {(self.n, self.J)}")
                self.picks, self.pick_prob = counts, prob
            elif self.spec.sample:
                self._draw_sample(draws, unit, shadow if shadow is None or shadow.in_sample else None)
            self._warm_skims()
            self._check_availability()
            self._compute_utilities()

    def _check_availability(self) -> None:
        """Stop when a missing value decides whether an alternative is available."""
        if BLANK_STOPS and any(a.available is not None for a in self.spec.alternatives):
            # a bind that keeps no terms keeps no columns either: a view has a cache of its own
            error = blank_availability(self if self.terms else self._rows(0, self.n))
            if error is not None:
                self._stop(error)

    def _compute_utilities(self) -> None:
        """Sum the terms into utilities (fixed, avail, and the linear part utilities() adds)."""
        self.fixed, self.avail = self._accumulate()
        check_nest_scales(self.spec, {n.scale: self._coef(n.scale) for n in self.spec.nests})
        self._U0 = np.where(self.avail, self._linear + self.fixed, -np.inf)
        # each chooser's largest utility says whether they can choose, in one pass over the sum. Without the stop
        # their probabilities would all be 0, and the first alternative would be picked: NaN is a blank utility,
        # +inf has no probability, and -inf is a chooser with nothing available, or nothing with a utility above
        # -inf (log(0) for every zone)
        top = self._U0.max(axis=1, initial=-np.inf)
        if np.isfinite(top).all():
            return
        if BLANK_STOPS and (np.isnan(top) | (top == np.inf)).any():
            self._stop(diagnose_blank(self, np.isnan(self._U0), self._U0 == np.inf))
        self._stop_stranded(top, lambda stranded: diagnose(self, stranded))

    def _stop(self, error: NoAlternative) -> None:
        """Raise the error, or keep the first one when the bind goes on past it (skip_stranded)."""
        if not self._skip_stranded:
            raise error
        self.stranded_error = self.stranded_error or error
        if isinstance(error, BlankUtilities):
            self.blank = self.blank | np.isin(self.ids, error.ids)

    def _stop_in_logsum(self, error: DataError) -> None:
        """Raise the error of a sub-model whose logsum this model reads, or go on past the choosers whom a missing
        value keeps from having it. A bind that keeps no terms works its logsums out in views, which cannot say so."""
        if not (self.terms and isinstance(error, BlankUtilities)):
            raise error
        self._stop(error)

    def _logsums_of(self, sub: CompiledModel, choosers: pl.DataFrame, unit: str | None) -> np.ndarray:
        """The logsum of a sub-model for each of these rows, computed with NumPy."""
        bound = sub.bind(
            self.ctx, choosers, apply_filter=False, unit=unit, skip_stranded=self.terms and self._skip_stranded
        )
        if bound.stranded_error is not None:
            self._stop_in_logsum(bound.stranded_error)
            self.blank = self.blank | np.isin(self.ids, bound.ids[bound.blank])
        return bound.logsums()

    def _stop_stranded(self, top: np.ndarray, why: Callable[[np.ndarray], NoAlternative]) -> None:
        """Stop when a chooser's largest utility is -inf; compiled.allow_stranded keeps such choosers
        (logsum -inf, probabilities 0)."""
        stranded = np.isneginf(top)
        if stranded.any() and not getattr(self.compiled, "allow_stranded", False):
            self._stop(why(stranded))

    def recomputed(self, compiled: CompiledModel, changed: set[str]) -> "BoundModel":
        """This bind with other coefficients: the same choosers and data, and every value
        worked out from data alone kept. changed names the parameters whose values differ;
        what read one of them (a term that has a parameter inside it, a coefficient, a
        parameter lookup) is worked out again, and the utilities are summed again.
        The spec's terms must be those of this bind's own spec (same alternatives, terms and
        coefficient keys): a blank cell filled or emptied changes them, and needs a new bind."""
        self._needs_terms("recomputed")
        if self.spec.alternatives_from or self.compiled.submodels or self.shadow is not None:
            raise SpecError(f"{self.spec.name}: only a model with named alternatives and no sub-models is recomputed")
        terms = {t.expr.value_key: t.expr.params for a in self.spec.alternatives for t in a.terms}
        effective = {k: e.params for k, e in self.spec.effective.items()}

        def stale(key: tuple) -> bool:
            if key[0] == "param":
                return key[1].removeprefix("p.").partition("[")[0] in changed
            if key[0] == "coef":
                return bool(effective[key[1]] & changed)
            if key[0] == "term":
                return bool(
                    terms.get(key[1], changed) & changed
                )  # a term not known to be free of them is worked out again
            if key[0] == "factor" or key[0] == "od_groups" or isinstance(key[0], Ref):
                return False  # data alone: resolved references, factors, period groups
            return True  # anything else (a derived local may hold a parameter) is worked out again

        new = copy.copy(self)
        new.__dict__.pop("X", None)  # cached design array and effective coefficients, of the old values
        new.__dict__.pop("beta", None)
        new.compiled, new.spec = compiled, compiled.spec
        new._cache = {k: v for k, v in self._cache.items() if not stale(k)}
        new._U0 = None
        new._compute_utilities()
        return new

    @property
    def kept_mb(self) -> float:
        """Megabytes of term values this bind keeps, which recomputed reuses."""
        held: dict[int, int] = {}  # a term seen through broadcast_to is the memory of what it broadcasts
        for k, v in self._cache.items():
            if k[0] == "term" and isinstance(v, np.ndarray):
                base = v
                while isinstance(base.base, np.ndarray):
                    base = base.base
                held[id(base)] = base.nbytes
        return sum(held.values()) / 1e6

    def _draw_sample(self, draws: StepStream | None, unit: str | None, shadow: ShadowPrices | None = None) -> None:
        """Each chooser draws sample.size alternatives, with replacement, from the
        sample model's probabilities, never more than there are alternatives. With
        sample.cap_at_available, never more than the alternatives the sample model
        makes available to them (ActivitySim drops zones with no size before it sets
        the sample size). Alternatives not drawn become unavailable.

        With the poisson method each alternative is in the sample on its own draw, keyed
        by the chooser and the alternative, with the probability it had of being drawn at
        least once: q = 1 - (1 - prob) ** draws. picks is then 1 and pick_prob is q, so
        the correction is -log(q). A chooser left with an empty sample takes the
        alternatives the sample model likes best, as many as they would have drawn.

        A sample to fit coefficients to (observed) has sample.size draws with replacement, whatever
        the spec says of the way to draw: the correction for the observed alternative is that of such draws."""
        if draws is None:
            raise DataError(
                f"{self.spec.name}: samples its alternatives, so it needs random draws "
                f"(bind(..., draws=streams.step(...)))"
            )
        sampler = self.compiled.submodels.get(SAMPLE_KEY)
        if sampler is None:
            raise SpecError(f"{self.spec.name}: names a sample model, but none was compiled with it")
        assert self.spec.sample is not None
        to_fit = self._observed is not None
        poisson = (self.spec.sample.method or self._sample_method or SAMPLE_METHODS[0]) == "poisson" and not to_fit
        cap = self.spec.sample.cap_at_available and not to_fit
        if isinstance(self.ctx.skims, TwoZoneSkims) and self.spec.alternatives_from == self.ctx.zones:
            from . import zonesample

            # a Poisson sample draws every zone on its own, so it computes utilities for every small zone
            parts = (
                "a Poisson sample draws each zone on its own"
                if poisson
                else zonesample.split(sampler.spec, self.ctx.skims)
            )
            if isinstance(parts, zonesample.Split):
                drawn = zonesample.draw(parts, sampler, self, draws.uniform, cap, shadow)
                self._hold_sample(sampler, drawn.at, drawn.counts, drawn.prob)
                return
            warnings.warn(
                f"{self.spec.name}: its sample model {sampler.spec.name} computes utilities for all {self.J} zones for every "
                f"chooser, not the large zones: {parts}",
                stacklevel=2,
            )
        # the sample model computes utilities for every zone, but only once for the choosers that get the same utilities,
        # a block of them at a time; the model itself then holds only the zones drawn
        group, first, names = self._computed_alike(sampler, shadow)
        found = _SAMPLE_ROWS.get()
        shared = found is not None and names is not None
        kept: dict = found if found is not None else {}
        room = int(SAMPLE_BLOCK_MB * 2**20 // (8 * self.J))  # rows the run may keep
        order = np.argsort(group, kind="stable")
        ends = np.searchsorted(group[order], np.arange(len(first) + 1))
        # the prices stay (segments, zones); a block of groups takes its rows from them below, so no row per chooser is held
        prices = None if shadow is None else shadow.aligned(self.alt_ids)
        seg = None if shadow is None else shadow.segment_codes(self.shadow_segments())
        size = min(self.J, self.spec.sample.size)
        step = max(int(SAMPLE_BLOCK_MB * 2**20 // (8 * 10 * self.J)), 1)
        fused = self._fused_sample(
            sampler,
            draws,
            unit,
            first,
            order,
            ends,
            cap,
            poisson,
            None if prices is None or seg is None else (prices, seg[first]),
        )
        blocks: list[tuple[np.ndarray, ...]] = [] if fused is None else fused
        for lo in range(0, len(first) if fused is None else 0, step):
            one = first[lo : lo + step]
            # named with the sample model too: a logsum model inside may draw a sample of its own
            mine_names = [(id(sampler), *name) for name in names[lo : lo + step]] if shared and names else []
            new = np.array([i for i, name in enumerate(mine_names) if name not in kept], dtype=np.int64)
            if not shared:
                new = np.arange(len(one))
            Q, k = np.empty((len(one), self.J)), np.empty(len(one), dtype=np.int64)
            if len(new):
                sb = sampler.bind(
                    self.ctx,
                    self.choosers[one[new]],
                    apply_filter=False,
                    unit=unit,
                    terms=False,
                    skip_stranded=self._skip_stranded,  # they get an empty sample, and this model's bind says so
                )
                if sb.blank.any():
                    self._blank_in_sample(sampler, np.flatnonzero(np.isin(group, lo + new[sb.blank])))
                if len(sb.alt_ids) != self.J or (sb.alt_ids != self.alt_ids).any():
                    raise DataError(f"{self.spec.name}: the sample model's alternatives differ from the model's")
                if prices is not None and seg is not None:  # the model's prices, by its own segments
                    sb.utilities()
                    sb._sp_term = prices[seg[one[new]]]
                Q[new] = sb.probabilities()
                Q[new[sb.blank]] = 0.0
                count = sb.avail.sum(axis=1) if cap else np.full(len(new), self.J)
                k[new] = np.clip(count, 1, self.spec.sample.size)  # nothing available: one draw, of nothing
            if shared:
                fresh = set(new.tolist())
                for i, name in enumerate(mine_names):
                    if i not in fresh:
                        Q[i], k[i] = kept[name]
                    elif len(kept) < room:
                        kept[name] = (Q[i].copy(), int(k[i]))
            rows = order[ends[lo] : ends[lo + len(one)]]
            mine = group[rows] - lo
            if not poisson:
                blocks.append((rows, *sample_rows(Q, mine, draws.uniform(self.ids[rows], size), k[mine])))
                continue
            for b in range(0, len(rows), step):  # one number per chooser and zone: a block of choosers
                r, g = rows[b : b + step], mine[b : b + step]
                take, q = self._poisson_sample(draws, Q[g], k[g], self.ids[r])
                at_row, zone = np.nonzero(take)
                place = np.arange(len(zone)) - np.searchsorted(at_row, np.arange(len(r)))[at_row]
                shape = len(r), int(np.max(place, initial=0)) + 1
                za, zc, zq = np.zeros(shape, np.int64), np.zeros(shape, np.int64), np.zeros(shape)
                za[at_row, place], zc[at_row, place], zq[at_row, place] = zone, 1, q[at_row, zone]
                blocks.append((r, za, zc, zq))
        width = max((part[1].shape[1] for part in blocks), default=size)
        at, picks, prob = (
            np.zeros((self.n, width), np.int64),
            np.zeros((self.n, width), np.int64),
            np.zeros((self.n, width)),
        )
        for rows, a, c, q in blocks:
            at[rows, : a.shape[1]], picks[rows, : a.shape[1]], prob[rows, : a.shape[1]] = a, c, q
        self._hold_sample(sampler, at, picks, prob)

    def _blank_in_sample(self, sampler: CompiledModel, rows: np.ndarray) -> None:
        """The sample model has a blank utility for the choosers at `rows`: stop, or go on past them when the sample is
        to fit coefficients to, and the caller gives them an empty one. NumPy computes the utilities of the first of
        them, which names the term."""
        first = self.choosers[rows[:BLANK_PAIRS_SHOWN]]
        try:
            sampler.bind(self.ctx, first, apply_filter=False, unit=self.unit)
        except BlankUtilities as exc:
            error = type(exc)(exc.model, exc.unit, self.ids[rows], exc.rows)
        else:
            raise DataError(f"{sampler.spec.name}: {len(rows)} choosers have blank utilities (NaN)")
        if not self._past_blanks:
            raise error
        self._stop(error)

    @property
    def _past_blanks(self) -> bool:
        """Whether a blank utility in the sample model does not stop this bind."""
        return self._observed is not None and self._skip_stranded

    def _hold_sample(self, sampler: CompiledModel, at: np.ndarray, picks: np.ndarray, prob: np.ndarray) -> None:
        """Keep only the alternatives of the sample: rows `at` of the table, how many times each was drawn and its
        probability in the sample model."""
        # a chooser with nothing to draw from draws the first column, with probability 0: that is no draw
        picks = np.where(prob > 0, picks, 0)
        if self._observed is not None:
            at, picks, prob = self._with_observed(sampler, self._observed, at, picks, prob)
        self._hold_drawn(at)
        self.picks, self.pick_prob = picks, prob

    def _with_observed(
        self, sampler: CompiledModel, observed: np.ndarray, at: np.ndarray, picks: np.ndarray, prob: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The sample with the alternative each chooser was observed to choose, for a fit.

        The observed one is put in once more, whether it was drawn or not. The chance that a chooser who chose i has
        this sample is then in proportion to (times i is in it) / (probability of i), so with log of that added to the
        utilities (`sample_correction`) the choice among the sample tells the coefficients of the choice among them
        all. Put in only when it was not drawn, the ones drawn would count too little.

        One the sample model gives no chance stays out: no draw could have shown it beside another choice."""
        hit = (at == observed[:, None]) & (picks > 0)
        extra, chance = np.zeros(self.n, np.int64), np.zeros(self.n)
        todo = np.flatnonzero(~hit.any(axis=1) & (picks > 0).any(axis=1))
        if len(todo):
            # its probability comes from that of one that was drawn: their ratio is exp of the difference in utility
            drawn = prob[todo].argmax(axis=1)
            two = BoundModel(sampler, self.ctx, self.choosers[todo], build=False, unit=self.unit, skip_stranded=True)
            two._hold_drawn(np.stack([at[todo, drawn], observed[todo]], axis=1))
            two._warm_skims()
            two._compute_utilities()
            U = two.utilities()
            q = prob[todo, drawn] * np.exp(U[:, 1] - U[:, 0])
            chance[todo] = np.where(q > np.exp(-MOST_CORRECTION), q, 0.0)
            extra = (chance > 0).astype(np.int64)
        return np.c_[at, observed], np.c_[picks + hit, extra], np.c_[prob, chance]

    def _fused_sample(
        self,
        sampler: CompiledModel,
        draws: StepStream,
        unit: str | None,
        first: np.ndarray,
        order: np.ndarray,
        ends: np.ndarray,
        cap: bool,
        poisson: bool,
        prices: tuple[np.ndarray, np.ndarray] | None,
    ) -> list[tuple[np.ndarray, ...]] | None:
        """The sample, from the compiled kernel that computes the sample model over every zone and
        draws in the same pass (utility_numba.sample_kernel): for each block of groups of like
        choosers, (their rows, the zones drawn, how many times each and its probability), which is
        what `sample_rows` (or `_poisson_sample`) gives for the probabilities of the same zones.
        `prices` is the shadow prices, (segments, zones), and each group's segment. Nothing of size
        (choosers, zones) is held, and a group's utilities are worked out once for all its choosers.
        None when the sample model has no such kernel, there are too few cells to pay, or the data
        has none (the caller computes it as before, which tells the run why)."""
        assert self.spec.sample is not None
        if len(first) * self.J < UTILITY_KERNEL_MIN_CELLS or not sampler.spec.alternatives_from:
            return None
        problems = self.ctx.check(self.choosers, sampler.spec.requires(), set(sampler.submodels))
        if problems:
            raise DataError(f"{sampler.spec.name}: data does not meet the spec:\n  " + "\n  ".join(problems))
        size = min(self.J, self.spec.sample.size)
        keys = alt_keys(self.alt_ids)
        blocks: list[tuple[np.ndarray, ...]] = []
        for lo in range(0, len(first), SAMPLE_FUSED_ROWS):
            reps = first[lo : lo + SAMPLE_FUSED_ROWS]
            sb = BoundModel(
                sampler,
                self.ctx,
                self.choosers[reps],
                unit=unit,
                terms=False,
                build=False,
                skip_stranded=self._past_blanks,
            )
            if len(sb.alt_ids) != self.J or (sb.alt_ids != self.alt_ids).any():
                raise DataError(f"{self.spec.name}: the sample model's alternatives differ from the model's")
            sb._warm_skims()
            sb._check_availability()
            found = sb._kernel_inputs(sampler.sample_kernel, report=False)
            if found is None:
                return None
            from .utility_numba import PoissonDraws  # only now: Numba is loaded for a kernel alone

            _, run, inputs = found
            rows = order[ends[lo] : ends[lo + len(reps)]]
            navail, at, counts, prob = run(
                inputs,
                ends[lo : lo + len(reps) + 1] - ends[lo],
                PoissonDraws(self.ids[rows], keys, draws.key) if poisson else draws.uniform(self.ids[rows], size),
                cap,
                self.spec.sample.size,
                None if prices is None else (prices[0], prices[1][lo : lo + len(reps)]),
            )
            blank = (navail < 0) | sb.blank  # the kernel counts -1 for a chooser with a blank or infinite utility
            if BLANK_STOPS and blank.any():
                theirs = np.repeat(blank, np.diff(ends[lo : lo + len(reps) + 1]))
                self._blank_in_sample(sampler, np.sort(rows[theirs]))
                prob[theirs] = 0.0
            stranded = navail == 0  # nothing available, or nothing with a utility above -inf
            if stranded.any() and not (self._skip_stranded or getattr(sampler, "allow_stranded", False)):
                why = self.choosers[reps[stranded]]
                sampler.bind(self.ctx, why, apply_filter=False, unit=unit, terms=False)  # stops, and says why
                raise DataError(
                    f"{sampler.spec.name}: {int(stranded.sum())} choosers have no available "
                    f"alternative, e.g. ids {sb.ids[stranded][:5].tolist()}"
                )
            blocks.append((rows, at, counts, prob))
        computed(sampler.spec.name, len(first) * self.J, kernel=True)
        return blocks

    def _computed_alike(
        self, sampler: CompiledModel, shadow: ShadowPrices | None
    ) -> tuple[np.ndarray, np.ndarray, list[tuple] | None]:
        """The choosers that get the same utilities from the sample model, those with the same value of every
        chooser column it reads (and the same shadow price segment): (each chooser's
        group, one chooser of each group, each group's values, which name it in any
        chunk of choosers). A sample model that reads a logsum or a timetable computes utilities for each
        chooser on their own, and its groups have no names."""
        pre = BoundModel(sampler, self.ctx, self.choosers, build=False, unit=self.unit)
        columns = [] if shadow is None else [shadow.segment_codes(self.shadow_segments())]
        for ref in sorted(sampler.spec.requires(), key=str):
            if ref.ns in ("dest", "orig", ALT, *SKIM_NS):  # by zone, or by the origin and period od: names
                continue
            if ref.ns != "chooser" and ref.ns not in self.ctx.relations:
                return np.arange(self.n), np.arange(self.n), None
            columns.append(np.asarray(pre._resolve(ref, template=False)))
        code = np.zeros(self.n, dtype=np.int64)
        for values in columns:
            inv = np.unique(values if values.dtype.kind in "iubf" else values.astype(str), return_inverse=True)[1]
            code = np.unique(code * (int(np.max(inv, initial=0)) + 1) + inv.ravel(), return_inverse=True)[1].ravel()
        _, first, group = np.unique(code, return_index=True, return_inverse=True)
        names = (
            list(zip(*[values[first].tolist() for values in columns], strict=True)) if columns else [()] * len(first)
        )
        return group.ravel(), first, names

    def _hold_drawn(self, at: np.ndarray) -> None:
        """Keep only the alternatives drawn: column k of row i is row at[i, k] of the table."""
        self.drawn, self.alt_ids = at, self.alt_ids[at]
        self.J = at.shape[1]
        self.alt_names = tuple(range(self.J))  # columns hold different zones in each row

    def _rows(self, first: int, last: int) -> "BoundModel":
        """A view of choosers first..last of this bind, for evaluating references to their data:
        it shares everything else and has a cache of its own (its values are those of these
        choosers only). Its utilities are not computed."""
        return self._take(slice(first, last))

    def _take(self, at: slice | np.ndarray) -> "BoundModel":
        """`_rows` for any choosers (their positions)."""
        view = copy.copy(self)
        view.choosers, view.ids = self.choosers[at], self.ids[at]
        view.n = len(view.ids)
        view._cache = {}
        if self.drawn is not None:
            view.drawn, view.alt_ids = self.drawn[at], self.alt_ids[at]
        if self.picks is not None and self.pick_prob is not None:  # a logsum is worked out for the drawn pairs alone
            view.picks, view.pick_prob = self.picks[at], self.pick_prob[at]
        return view

    def _per_row(self, values: np.ndarray) -> np.ndarray:
        """Values per alternative as (1, J), or the (n, J) of a model that holds only drawn ones."""
        return values if values.ndim == 2 else values[None, :]

    def _poisson_sample(
        self, draws: StepStream, Q: np.ndarray, k: np.ndarray, ids: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        keys = alt_keys(self.alt_ids)
        if Q.size >= PARALLEL_PICK_MIN:  # compiled, on all cores: the same draws without (n, J) temporaries
            from . import _eet

            take, q = np.empty(Q.shape, dtype=np.int64), np.empty(Q.shape)
            Q64 = np.ascontiguousarray(Q, dtype=np.float64)
            flags = np.empty(len(Q), dtype=np.uint8)
            _eet.poisson_take(
                Q64, np.asarray(k, dtype=np.int64), np.asarray(ids).astype(np.uint64), keys, draws.key, take, q, flags
            )
            empty = np.flatnonzero(flags)
        else:
            with np.errstate(divide="ignore"):  # Q of 1: log(0), and q comes out 1
                q = -np.expm1(k[:, None] * np.log1p(-np.minimum(Q, 1.0)))  # 1 - (1 - Q) ** k; exact for small Q
            q = np.where(Q >= 1.0, 1.0, q)
            take = (draws.uniform(ids, keys) < q).astype(np.int64)
            empty = np.flatnonzero(~take.any(axis=1) & (Q > 0).any(axis=1))
        if len(empty):  # rare: no draw passed. Take the k most likely, as if they were certain
            order = np.argsort(-Q[empty], axis=1, kind="stable")
            top = (np.arange(self.J)[None, :] < k[empty, None]) & (np.take_along_axis(Q[empty], order, axis=1) > 0)
            fallback = np.zeros((len(empty), self.J), dtype=bool)
            np.put_along_axis(fallback, order, top, axis=1)
            take[empty] = fallback
            q[empty] = np.where(fallback, 1.0, q[empty])
        return take, q

    def _warm_skims(self) -> None:
        """Ask a lazy skim store to read, up front, the skims this step declares
        for the periods its choosers use (a no-op for in-memory skims)."""
        warm = getattr(self.ctx.skims, "warm", None)
        if warm is None:
            return
        refs = [r for r in self.spec.requires() if r.ns in SKIM_NS]
        if not refs:
            return
        names = {r.skim for r in refs if r.pinned is None}
        periods: set[str] = set()
        for key in ("period", "back_period"):
            if self.spec.od.get(key) is not None:
                periods.update(str(label) for label in self._od(key).labels)
        if names:
            warm(names, periods or None)
        for period in {r.pinned for r in refs if r.pinned}:  # a skim fixed to one period reads only that one
            warm({r.skim for r in refs if r.pinned == period}, {period})

    # ---- data resolution -------------------------------------------------
    def _skim_block(self, ref: Ref, period: PeriodGroups, outbound: bool) -> np.ndarray | None:
        """A skim between every chooser's origin and every row of the alternatives table, shape (choosers,
        alternatives), read as one block of the matrix (its rows, then its columns) instead of a cell at a time.
        The cells are the ones `lookup` reads. None when the read is not that plain: a drawn sample, more than
        one period among the choosers, origins that are not whole numbers, or skims with no whole matrix (two
        zone levels) or that are not `Skims` (a wrapper with its own `lookup`)."""
        skims = self._skims(ref)
        if self.drawn is not None or self.alt_ids.ndim != 1:
            return None
        if not isinstance(skims, Skims) or skims.whole is not skims or not isinstance(period, PeriodGroups):
            return None
        orig = np.asarray(self._od("orig"))
        if orig.ndim != 1 or orig.dtype.kind not in "iu":
            return None
        if ref.pinned is not None:
            label = ref.pinned
        else:
            used = np.unique(period.codes)
            if len(used) != 1:
                return None
            label = str(period.labels[used[0]])
        o, d = skims.positions(orig), skims.positions(np.asarray(self.alt_ids))
        block = skims.block(ref.skim, label, o, d) if outbound else skims.block(ref.skim, label, d, o).T
        return np.asarray(block, dtype=float)

    def _skims(self, ref: Ref) -> Skims:
        if self.ctx.skims is None:
            raise DataError(f"{self.spec.name}: {ref} reads a skim, but the data context has no skims")
        return self.ctx.skims

    def _od(self, key: str):
        if key in ("period", "back_period"):  # tuned: grouped once, reused per skim
            ck = ("od_groups", key)
            if ck not in self._cache:
                value = self.spec.od.get(key)
                raw = self._resolve(value, template=False) if isinstance(value, Ref) else np.full(self.n, value)
                labels, codes = np.unique(np.asarray(raw).astype(str), return_inverse=True)
                self._cache[ck] = PeriodGroups(labels, codes.ravel())
            return self._cache[ck]
        value = self.spec.od.get(key)
        if isinstance(value, Ref):
            return self._resolve(value, template=False)
        return np.full(self.n, value, dtype=object)

    def _end(self, key: str, template: bool) -> tuple[np.ndarray, bool]:
        """A leg's end: the chooser's zones, or each alternative zone (od.via: alt, or the
        destination of a destination model without od.dest)."""
        alt_via = key == "via" and self.spec.od.get("via") == ALT
        if alt_via or (template and key == "dest" and self.spec.od.get("dest") is None):
            return self.alt_ids, True
        return self._od(key), False

    def _resolve(self, ref: Ref, template: bool) -> np.ndarray:
        key = (ref, template)
        if key in self._cache:
            return self._cache[key]
        col = (lambda a: a[:, None]) if template else (lambda a: a)
        ctx = self.ctx
        if ref.ns == "chooser":
            out = col(self.choosers[ref.name].to_numpy())
        elif ref.ns in ctx.relations:
            out = col(ctx.related(self.choosers, ref.ns, ref.name))
        elif ref.ns == "orig":
            out = col(ctx.zone_values(ref.name, self._od("orig")))
        elif ref.ns == "dest":
            if template:
                out = self._per_row(ctx.zone_values(ref.name, self.alt_ids))
            else:
                out = ctx.zone_values(ref.name, self._od("dest"))
        elif ref.ns == "od":
            orig, period = self._od("orig"), self._od("period")
            if template:
                shape = (self.n, self.J)
                out = self._skim_block(ref, period, True)
                if out is None:
                    out = self._skims(ref).lookup(
                        ref.skim,
                        np.broadcast_to(orig[:, None], shape),
                        np.broadcast_to(self._per_row(self.alt_ids), shape),
                        _pinned(ref, period.broadcast(shape), shape),
                    )
            else:
                out = self._skims(ref).lookup(ref.skim, orig, self._od("dest"), _pinned(ref, period, (self.n,)))
        elif ref.ns == "alt":  # a column of the alternatives table
            if not self.spec.alternatives_from:
                raise SpecError(f"{ref} needs alternatives_from")
            vals = ctx.table(self.spec.alternatives_from)[ref.name].to_numpy()
            vals = vals[None, :] if self.drawn is None else vals[self.drawn]
            out = vals if template else np.broadcast_to(vals, (self.n, self.J))
        elif ref.ns in ("do", "od_back", "do_out"):  # the return leg and the other two direction x period legs
            back = ref.ns in ("do", "od_back")
            per = self._od("back_period" if back else "period")
            outbound = ref.ns == "od_back"  # origin -> destination, else destination -> origin
            if template:  # each alternative is the destination
                out = self._skim_block(ref, per, outbound)
                if out is None:
                    shape = (self.n, self.J)
                    o, d = (
                        np.broadcast_to(self._od("orig")[:, None], shape),
                        np.broadcast_to(self._per_row(self.alt_ids), shape),
                    )
                    o, d = (o, d) if outbound else (d, o)
                    out = self._skims(ref).lookup(ref.skim, o, d, _pinned(ref, per.broadcast(shape), shape))
            else:
                o, d = (self._od("orig"), self._od("dest")) if outbound else (self._od("dest"), self._od("orig"))
                out = self._skims(ref).lookup(ref.skim, o, d, _pinned(ref, per, (self.n,)))
        elif ref.ns == "dp":  # second leg of a detour: dest (or each alternative) -> primary at period
            primary, period = self._od("primary"), self._od("period")
            if template:
                shape = (self.n, self.J)
                out = self._skims(ref).lookup(
                    ref.skim,
                    np.broadcast_to(self._per_row(self.alt_ids), shape),
                    np.broadcast_to(primary[:, None], shape),
                    _pinned(ref, period.broadcast(shape), shape),
                )
            else:
                out = self._skims(ref).lookup(ref.skim, self._od("dest"), primary, _pinned(ref, period, (self.n,)))
        elif ref.ns in VIA_NS:  # a leg through od.via (a park and ride lot), or each alternative zone
            frm, to, per_key = VIA_NS[ref.ns]
            per = self._od(per_key)
            leg_shape: tuple[int, ...] = (self.n, self.J) if template else (self.n,)
            o, d = (
                np.broadcast_to(self._per_row(e) if is_alt else (e[:, None] if template else e), leg_shape)
                for e, is_alt in (self._end(frm, template), self._end(to, template))
            )
            out = _leg_lookup(
                self._skims(ref), ref.skim, o, d, _pinned(ref, per.broadcast(leg_shape) if template else per, leg_shape)
            )
        elif ref.ns in getattr(ctx, "timetables", {}):  # chooser x alternative timetable feature
            tt, owner = ctx.timetables[ref.ns]
            if not template:
                raise SpecError(f"{ref} needs an alternatives table (alternatives_from)")
            if len(tt.alt_ids) != self.J or (np.asarray(tt.alt_ids) != np.asarray(self.alt_ids)).any():
                raise DataError(f"{ref}: the timetable's alternatives differ from {self.spec.alternatives_from}")
            out = tt.feature(ref.name, self.choosers[owner].to_numpy())
        elif ref.ns == "logsum":
            out = self._submodel_logsum(ref.name, template)
        else:
            raise DataError(f"cannot resolve {ref}")
        self._cache[key] = out
        return out

    def _logsums_in_blocks(self, sub, n: int, rows_of, unit: str | None = None) -> np.ndarray:
        """Logsums of n rows of a sub-model, a block at a time; rows_of(slice) makes the rows.
        Each row is a pair of itself and its own od.dest, so the sub-model's compiled kernel
        computes utilities for a block of KERNEL_ROWS when it has one; NumPy computes utilities for the rest."""
        out = np.empty(n)
        dest = sub.spec.od.get("dest")
        by_kernel = n >= KERNEL_MIN_PAIRS and isinstance(dest, Ref) and dest.ns == "chooser"
        step = KERNEL_ROWS if by_kernel else LOGSUM_ROWS
        for i in range(0, n, step):
            part = slice(i, min(i + step, n))
            frame = rows_of(part)
            if by_kernel and frame.height >= KERNEL_MIN_PAIRS and dest.name in frame.columns:
                zone_ids, zone = np.unique(frame[dest.name].to_numpy(), return_inverse=True)
                logsums = sub.kernel_logsums(
                    self.ctx,
                    frame,
                    np.arange(frame.height),
                    zone_ids,
                    zone.ravel(),
                    unit=unit,
                    stop=self._stop_in_logsum,
                )
                if logsums is not None:
                    out[part] = logsums
                    continue
                by_kernel = False  # the model or the data has none: NumPy for the rest
            computed(sub.spec.name, frame.height, kernel=False)
            for j in range(0, frame.height, LOGSUM_ROWS):
                rows = slice(part.start + j, part.start + min(j + LOGSUM_ROWS, frame.height))
                out[rows] = self._logsums_of(sub, frame.slice(j, LOGSUM_ROWS), unit)
        return out

    def _table_rows(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        """The row of the alternatives table in each (row, column)."""
        return cols if self.drawn is None else self.drawn[rows, cols]

    def _ids_at(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        """The alternative's id in each (row, column)."""
        return self.alt_ids[cols] if self.drawn is None else self.alt_ids[rows, cols]

    def _submodel_logsum(self, name: str, template: bool) -> np.ndarray:
        sub = self.compiled.submodels[name]
        given = getattr(self.spec, "logsum_inputs", {}).get(name) or {}
        inputs = {col: v for col, v in given.items() if isinstance(v, Ref)}
        fixed = {col: v for col, v in given.items() if not isinstance(v, Ref)}
        choosers = self.choosers.with_columns(pl.lit(v).alias(col) for col, v in fixed.items())
        if not template:
            computed(sub.spec.name, choosers.height, kernel=False)
            return self._logsums_of(sub, choosers, self.spec.choosers)
        if inputs:  # logsum per alternative attributes
            return self._submodel_logsum_by_inputs(sub, inputs, choosers)
        dest = sub.spec.od.get("dest")
        if not (isinstance(dest, Ref) and dest.ns == "chooser"):
            raise SpecError(f"sub-model {name!r} needs od.dest as a chooser column to be used per destination")
        if self.picks is not None:  # sample: drawn pairs only; the rest are unavailable
            rows, cols = np.nonzero(self.picks)
            out = np.zeros((self.n, self.J))
            if rows.size:
                logsums = self._kernel_logsums(sub, choosers, rows, cols)
                if logsums is None:
                    pairs = lambda s: choosers[rows[s]].with_columns(
                        pl.Series(dest.name, self._ids_at(rows[s], cols[s]))
                    )
                    logsums = self._logsums_in_blocks(sub, rows.size, pairs, self.spec.choosers)
                out[rows, cols] = logsums
            return out
        if self.drawn is None:
            pair = np.arange(self.n * self.J)
            logsums = self._kernel_logsums(sub, choosers, pair // self.J, pair % self.J)
            if logsums is not None:
                return logsums.reshape(self.n, self.J)

        def every(s: slice) -> pl.DataFrame:
            pair = np.arange(s.start, s.stop)
            return choosers[pair // self.J].with_columns(pl.Series(dest.name, self.alt_ids[pair % self.J]))

        return self._logsums_in_blocks(sub, self.n * self.J, every, self.spec.choosers).reshape(self.n, self.J)

    def _kernel_logsums(self, sub, choosers: pl.DataFrame, rows: np.ndarray, cols: np.ndarray) -> np.ndarray | None:
        """Sub-model sub's logsum for each chooser and alternative (rows, cols) from its
        compiled kernel, or None when there are too few pairs or it has none."""
        if rows.size < KERNEL_MIN_PAIRS:
            return None
        zone = cols if self.drawn is None else self.drawn[rows, cols]  # rows of the alternatives table
        return sub.kernel_logsums(
            self.ctx, choosers, rows, self.every_alt_id, zone, unit=self.spec.choosers, stop=self._stop_in_logsum
        )

    def _submodel_logsum_by_inputs(self, sub, inputs: dict, choosers: pl.DataFrame) -> np.ndarray:
        """Port addition. The sub-model sees each chooser once per distinct combination of
        the alternative columns in `inputs` (sub-model chooser column -> alt.<column>),
        e.g. tour mode logsums per (out_period, in_period) of a departure-duration choice.
        With a sample: it sees each chooser once per drawn alternative."""
        assert self.spec.alternatives_from is not None
        alts = self.ctx.table(self.spec.alternatives_from)
        if self.picks is not None:  # sample: drawn pairs only; the rest are unavailable
            rows, cols = np.nonzero(self.picks)
            out = np.zeros((self.n, self.J))
            if rows.size >= KERNEL_MIN_PAIRS and varies_for(
                sub.spec, inputs, self.ctx.id_column(self.spec.alternatives_from)
            ):
                # the zone is the sub-model's origin: its kernel with the origin varying
                zone = self.drawn[rows, cols] if self.drawn is not None else cols
                logsums = sub.kernel_logsums(
                    self.ctx,
                    choosers,
                    rows,
                    self.every_alt_id,
                    zone,
                    unit=self.spec.choosers,
                    varies="orig",
                    stop=self._stop_in_logsum,
                )
                if logsums is not None:
                    out[rows, cols] = logsums
                    return out
            if rows.size:
                base = choosers.drop([c for c in inputs if c in choosers.columns])
                pairs = lambda s: base[rows[s]].with_columns(
                    [
                        pl.Series(c, alts[ref.name].to_numpy()[self._table_rows(rows[s], cols[s])])
                        for c, ref in inputs.items()
                    ]
                )
                out[rows, cols] = self._logsums_in_blocks(sub, rows.size, pairs, self.spec.choosers)
            return out
        keys = pl.DataFrame({col: alts[ref.name] for col, ref in inputs.items()})
        uniq = keys.unique(maintain_order=True)
        inverse = (
            keys.with_row_index("_j")
            .join(uniq.with_row_index("_k"), on=list(keys.columns), how="left", nulls_equal=True)
            .sort("_j")["_k"]
            .to_numpy()
        )
        K = uniq.height
        base = choosers.drop([c for c in keys.columns if c in choosers.columns])

        def each(s: slice) -> pl.DataFrame:
            pair = np.arange(s.start, s.stop)
            return base[pair // K].with_columns([pl.Series(c, uniq[c].to_numpy()[pair % K]) for c in uniq.columns])

        ls = self._logsums_in_blocks(sub, self.n * K, each).reshape(self.n, K)
        return ls[:, inverse]

    def _eval(self, node: ast.AST, template: bool):
        key = getattr(node, "_local_key", None)  # a derived local, evaluated once per bind
        if key is not None:
            ck = ("local", key, template)
            if ck not in self._cache:
                self._cache[ck] = self._eval_node(node, template)
            return self._cache[ck]
        return self._eval_node(node, template)

    def _eval_node(self, node: ast.AST, template: bool):
        ev = lambda n: self._eval(n, template)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.List):  # after in and not in
            return ast.literal_eval(node)
        if isinstance(node, ast.Subscript) or (
            isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "p"
        ):
            return self._param(node, template)
        if isinstance(node, ast.Attribute):
            assert isinstance(node.value, ast.Name)
            return self._resolve(Ref(node.value.id, node.attr), template)
        if isinstance(node, ast.BinOp | ast.UnaryOp | ast.BoolOp | ast.Compare | ast.Call):
            return apply_numpy(node, ev)  # operators and functions: one table, expressions.py
        raise SpecError(f"unsupported node {type(node).__name__}")

    # ---- design ----------------------------------------------------------
    def _term_values(self):
        """Every utility term in turn, as (alternatives it enters, coefficient key or None,
        its data). The data is (choosers,) for one named alternative, or (choosers,
        alternatives) for a template. Utilities, reasons and the design array are all sums
        over this, so only the design array ever holds choosers x alternatives x terms."""
        template = bool(self.spec.alternatives_from)
        shape = (self.n, self.J) if template else (self.n,)
        for j, alt in enumerate(self.spec.alternatives):
            cols = slice(None) if template else j
            for term in alt.terms:
                key = ("term", term.expr.value_key)  # a term several alternatives share is worked out once
                value = None if template else self._cache.get(key)
                if value is None:
                    value = np.broadcast_to(np.asarray(self._eval(term.expr.tree, template), dtype=float), shape)
                    if not template:
                        self._cache[key] = value
                yield cols, term.coef, value

    def _accumulate(self):
        """(fixed, available), with the utilities summed term by term into self._linear."""
        from_kernel = self._kernel_utilities()
        if from_kernel is not None:
            linear, fixed, avail = from_kernel
        else:
            linear, fixed, avail = self._numpy_utilities()
            # every model chosen from counts, so that a step that computes utilities never shows a blank engine: the
            # bind asked for no terms (a logsum sub-model's rows are counted where it is called), and a model too
            # small to be worth a kernel is plain numpy, a refused one gets its note (kernel_report.refused)
            if self.spec.alternatives_from or not self.terms:
                computed(self.spec.name, self.n * self.J, kernel=False)
        if self.picks is not None:  # sample: drawn alternatives only, with the correction
            avail &= self.picks > 0
            if self.corrected:
                fixed += self.sample_correction()
        self._linear = linear
        return fixed, avail

    def _numpy_utilities(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(linear, fixed, available) summed term by term with NumPy: the reference."""
        template = bool(self.spec.alternatives_from)
        shape = (self.n, self.J) if template else (self.n,)
        fixed = np.zeros((self.n, self.J), order="C" if template else "F")
        linear = np.zeros_like(fixed)
        avail = np.ones((self.n, self.J), dtype=bool)
        # a term of an alternative a chooser can't have may be a division by zero; it is masked below
        with np.errstate(invalid="ignore"):
            for cols, coef, value in self._term_values():
                if coef is None:
                    fixed[:, cols] += value
                else:
                    beta = self._coef(coef)
                    linear[:, cols] += value * (beta[:, None] if template else beta)
        for j, alt in enumerate(self.spec.alternatives):
            if alt.available is not None:
                avail[:, slice(None) if template else j] &= np.broadcast_to(
                    np.asarray(self._eval(alt.available.tree, template), dtype=bool), shape
                )
        return linear, fixed, avail

    def _kernel_inputs(self, kernel_of: Callable[[], tuple | str], report: bool = True) -> tuple | None:
        """(plan, kernel, inputs) of this bind for the kernel `kernel_of` asks the model for, or
        None when the model or the data has no kernel (utility_plan says which; `report` tells the
        run, which `kernels=require` makes an error)."""
        from .utility_plan import NotPlanned, TextValue, utility_inputs

        while True:
            found = kernel_of()
            if isinstance(found, str):
                if report:
                    refused(self.spec.name, found)
                return None
            plan, run = found
            try:
                return plan, run, utility_inputs(plan, self)
            except TextValue as exc:  # plan again: a comparison of text is a given
                known = self.compiled.text_values
                if exc.keys <= known:
                    if report:
                        refused(self.spec.name, str(exc))
                    return None
                self.compiled.text_values = known | exc.keys
            except NotPlanned as exc:
                if report:
                    refused(self.spec.name, str(exc))
                return None

    def _kernel_utilities(self) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """(linear, fixed, available) from the compiled kernel of a model over an alternatives
        table, or of a model with named alternatives, or None for NumPy to compute: the bind may be
        asked for term values, it is too small to pay, or the model or its data has no kernel
        (utility_plan and logsum_plan say which; the run is told, and kernels=require makes it
        an error)."""
        cells = self.n * self.J
        if self.terms or cells < UTILITY_KERNEL_MIN_CELLS:
            return None
        if not self.spec.alternatives_from:
            return self._named_utilities(cells)
        found = self._kernel_inputs(self.compiled.utility_kernel)
        if found is None:
            return None
        plan, run, inputs = found
        if plan.givens:
            given(self.spec.name, [ast.unparse(t) for t in plan.givens])
        linear = np.empty((self.n, self.J))
        fixed = np.empty((self.n, self.J))
        avail = np.empty((self.n, self.J), dtype=bool)
        run(inputs, linear, fixed, avail)
        computed(self.spec.name, cells, kernel=True)
        return linear, fixed, avail

    def _named_utilities(self, cells: int) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """`_kernel_utilities` of a model with named alternatives: the kernel of its logsum plan
        (logsum_numba.row_kernel) scores each chooser at its own od.dest. It gives the arrays in
        the layout NumPy does, `linear` and `fixed` by columns, which the sums over alternatives
        that follow depend on for their rounding."""
        from .logsum_plan import NotPlanned, own_inputs

        found = self.compiled.row_kernel()
        if found is None:  # a model too plain to be worth compiling: NumPy, which is not a refusal
            return None
        if isinstance(found, str):
            refused(self.spec.name, found)
            return None
        plan, run = found
        try:
            parts = own_inputs(plan, self)
        except NotPlanned as exc:
            refused(self.spec.name, str(exc))
            return None
        linear, fixed = np.zeros((self.J, self.n)), np.zeros((self.J, self.n))
        avail = np.zeros((self.n, self.J), dtype=bool)
        for _, arrays in parts:
            run(arrays, linear, fixed, avail)
        computed(self.spec.name, cells, kernel=True)
        return linear.T, fixed.T, avail

    def _needs_terms(self, what: str) -> None:
        if not self.terms:
            raise SpecError(
                f"{self.spec.name}: {what} needs the value of each term, and this bind was made without "
                f"them (terms=False, so that a compiled kernel can compute utilities for it); bind again with terms"
            )

    @functools.cached_property
    def X(self) -> np.ndarray:
        """The design array (choosers, alternatives, coefficients), for estimation and
        tests. Simulation never builds it: for a tour mode model it is 95% zeros."""
        self._needs_terms("the design array")
        k_of = {c: i for i, c in enumerate(self.compiled.coef_names)}
        X = np.zeros((self.n, self.J, len(k_of)))
        for cols, coef, value in self._term_values():
            if coef is not None:
                X[:, cols, k_of[coef]] += value
        return X

    @functools.cached_property
    def beta(self) -> np.ndarray:
        """Effective coefficients per chooser: one column per key in spec.effective."""
        keys = self.compiled.coef_names
        beta = np.empty((self.n, len(keys)))
        for k, key in enumerate(keys):
            beta[:, k] = self._coef(key)
        return beta

    def contrasts(self, P: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> dict[str, np.ndarray]:
        """For each coefficient, its term at alternative cols[i] for chooser rows[i] minus the
        term's expected value under P: what the choice log keeps as reasons. Coefficients
        that are zero throughout are left out."""
        if len(rows) == 0:
            return {}  # nothing is explained, so no term is needed
        self._needs_terms("the reasons of a choice")
        need, inv = np.unique(rows, return_inverse=True)
        whole = len(need) == self.n
        Pn = P if whole else P[need]
        at: dict[str, np.ndarray] = {}
        expected: dict[str, np.ndarray] = {}
        by_alt = {} if self.spec.alternatives_from else {j: np.flatnonzero(cols == j) for j in np.unique(cols)}
        for alt, coef, value in self._term_values():
            if coef is None:
                continue
            if coef not in at:
                at[coef], expected[coef] = np.zeros(len(rows)), np.zeros(len(need))
            v = value if whole else value[need]
            # an unavailable alternative adds nothing, even where its data is a division by zero
            if isinstance(alt, slice):
                at[coef] += value[rows, cols]
                expected[coef] += np.einsum("nj,nj->n", np.where(Pn > 0, v, 0.0), Pn)
            else:
                here = by_alt.get(alt)
                if here is not None:
                    at[coef][here] += value[rows[here]]
                expected[coef] += np.where(Pn[:, alt] > 0, v, 0.0) * Pn[:, alt]
        out = {}
        for coef in self.compiled.coef_names:
            if coef in at:
                r = (at[coef] - expected[coef][inv]) * self._coef(coef)[rows]
                if np.any(r):
                    out[coef] = r
        return out

    @property
    def corrected(self) -> bool:
        to_fit = self._observed is not None
        return self.picks is not None and (self.spec.sample is None or self.spec.sample.correction or to_fit)

    def sample_correction(self) -> np.ndarray:
        """log(times drawn / probability of a draw) of each drawn alternative, which the
        utilities carry so that choosing among a sample matches choosing among them all."""
        assert self.picks is not None and self.pick_prob is not None
        drawn = self.picks > 0
        with np.errstate(divide="ignore"):
            return np.where(
                drawn, np.minimum(np.log(self.picks / np.where(drawn, self.pick_prob, 1.0)), MOST_CORRECTION), 0.0
            )

    def _param(self, node, template: bool):
        """Parameter values per chooser: p.name, or p.name[i, ...] indexed by
        alternatives (constants) and data (looked up per chooser)."""
        cache_key = ("param", _param_text(node))
        if cache_key not in self._cache:
            self._cache[cache_key] = self._per_key(node, self.compiled.parameter, float)
        values = self._cache[cache_key]
        return values[:, None] if template else values

    def value_rows(self, more: Iterable[ast.AST] = ()) -> dict[str, np.ndarray]:
        """For estimation: each parameter the effective coefficients read, as the spec writes it, and the row of
        `CompiledModel.values` that gives each chooser its value. more: other parameters of the spec to say it of."""
        nodes = [n for key in self.compiled.coef_names for n in _param_nodes_in(self.spec.effective[key].tree)]
        nodes += more
        found = {_param_text(n): n for n in nodes}
        return {text: self._per_key(n, self.compiled.value_row, np.int64) for text, n in found.items()}

    def _per_key(self, node, value: Callable[[str, tuple], float], dtype: Any) -> np.ndarray:
        """value(name, key) of a p.name or p.name[i, ...] node, at the key each chooser has."""
        sub = node if isinstance(node, ast.Subscript) else None
        leaf = sub.value if sub else node
        assert isinstance(leaf, ast.Attribute)
        name = leaf.attr
        idx = []
        if sub is not None:
            elts = sub.slice.elts if isinstance(sub.slice, ast.Tuple) else [sub.slice]
            for e in elts:
                if isinstance(e, ast.Constant):
                    idx.append((np.array([str(e.value)]), np.zeros(self.n, dtype=np.int64)))
                else:
                    assert isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name)
                    idx.append(self._factor(Ref(e.value.id, e.attr)))
        if not idx:
            return np.broadcast_to(np.asarray(value(name, ()), dtype), (self.n,))
        # tuned: mixed-radix integer code per chooser, one parameter lookup per distinct key
        code = np.zeros(self.n, dtype=np.int64)
        for labels, inv in idx:
            code = code * len(labels) + inv
        size = int(np.prod([len(labels) for labels, _ in idx], dtype=float))
        if size <= max(self.n, 1024):  # few possible keys: index a table of them, no sort
            uniq, inverse = np.flatnonzero(np.bincount(code, minlength=size)), code
            lookup = np.empty(size, dtype)
            at = uniq
        else:
            uniq, inverse = np.unique(code, return_inverse=True)
            lookup = np.empty(len(uniq), dtype)
            at = np.arange(len(uniq))
        for i, c in zip(at.tolist(), uniq.tolist()):
            key = []
            for labels, _ in reversed(idx):
                c, r = divmod(int(c), len(labels))
                key.append(str(labels[r]))
            lookup[i] = value(name, tuple(reversed(key)))
        return lookup[inverse.ravel()] if self.n else np.empty(0, dtype)

    def _factor(self, ref: Ref):
        """(labels, codes) for a data reference, computed once per bind (tuned)."""
        key = ("factor", ref)
        if key not in self._cache:
            values = np.asarray(self._resolve(ref, template=False))
            if values.dtype.kind in "iub":  # sort the numbers, then write out only the distinct ones
                labels, codes = np.unique(values, return_inverse=True)
                labels = labels.astype(str)
            else:
                labels, codes = np.unique(values.astype(str), return_inverse=True)
            self._cache[key] = (labels, codes.ravel())
        return self._cache[key]

    def _coef(self, name: str) -> np.ndarray:
        """One effective coefficient per chooser (a view of one number where it doesn't vary)."""
        key = ("coef", name)
        if key not in self._cache:
            value = np.asarray(self._eval(self.spec.effective[name].tree, False), dtype=float)
            self._cache[key] = np.broadcast_to(value, (self.n,))
        return self._cache[key]

    # ---- outputs ---------------------------------------------------------
    def utilities(self, shadow: bool = True) -> np.ndarray:
        """Utilities per chooser and alternative. Shadow prices, when bound, are
        added as their own term; shadow=False leaves the price out but keeps
        zones with a zero target unavailable (used to strip it from logsums)."""
        assert self._U0 is not None  # summed when the model was bound
        self.__dict__.pop("_linear", None)  # the sum is kept, its part is not (a test may read it before)
        if self._sp_term is None:
            return self._U0
        if shadow:
            return self._U0 + self._sp_term
        return np.where(np.isfinite(self._sp_term), self._U0, -np.inf)

    # ---- shadow pricing --------------------------------------------------
    def shadow_segments(self) -> np.ndarray:
        """Shadow price segment label of every chooser ("*" when unsegmented)."""
        sp = self.spec.shadow_pricing
        if sp is None:
            raise SpecError(f"{self.spec.name}: the spec has no shadow_pricing block")
        if sp.segment is None:
            return np.full(self.n, ALL, dtype=object)
        return self._resolve(sp.segment, template=False).astype(str).astype(object)

    def shadow_supply_rows(self, segments) -> np.ndarray:
        """The spec's shadow_pricing.supply per segment and zone, shape (segments, zones),
        unscaled. The supply is evaluated for one chooser of each segment, since it may
        differ only by segment and zone; a segment with no chooser gets zeros."""
        sp = self.spec.shadow_pricing
        if sp is None:
            raise SpecError(f"{self.spec.name}: the spec has no shadow_pricing block")
        labels = self.shadow_segments().astype(str)
        out = np.zeros((len(segments), len(self.every_alt_id)))
        first: dict[str, int] = {}
        for i, lab in enumerate(labels.tolist()):
            first.setdefault(lab, i)
        rows = [first[str(s)] for s in segments if str(s) in first]
        if rows:
            one = BoundModel(self.compiled, self.ctx, self.choosers[rows], build=False, unit=self.unit)
            T = np.broadcast_to(np.asarray(one._eval(sp.supply.tree, True), float), (len(rows), one.J))
            at = [i for i, s in enumerate(segments) if str(s) in first]
            out[at] = T
        if not np.isfinite(out).all() or (out < 0).any():
            raise DataError(f"{self.spec.name}: shadow price supply {sp.supply.source!r} must be finite and >= 0")
        return out

    def _shadow_term(self, prices: ShadowPrices) -> np.ndarray:
        """Each chooser's shadow price per alternative, by the chooser's segment."""
        values, codes = prices.aligned(self.every_alt_id), prices.segment_codes(self.shadow_segments())
        return values[codes] if self.drawn is None else values[codes[:, None], self.drawn]

    def with_shadow(self, prices: ShadowPrices | None) -> "BoundModel":
        """The same bound model with other shadow prices. The terms and
        the utilities without shadow prices are shared, so each shadow price
        iteration is only a softmax and a sum."""
        if prices is not None and self.spec.shadow_pricing is None:
            raise SpecError(f"{self.spec.name}: shadow prices given but the spec has no shadow_pricing block")
        if not hasattr(self, "avail"):
            raise SpecError("with_shadow needs a fully bound model")
        self.utilities()  # make sure the shared base is computed
        out = copy.copy(self)
        out.shadow = prices
        if prices is None:
            out._sp_term = None
        else:
            out._sp_term = self._shadow_term(prices)
            if self.stranded_error is None and np.isneginf(prices.values).any():  # a price can close every zone left
                term = out._sp_term
                out._stop_stranded(
                    out.utilities().max(axis=1, initial=-np.inf),
                    lambda stranded: closed_by_prices(out, stranded, term),
                )
        return out

    def _tree(self):
        nests = {n.name: n for n in self.spec.nests}
        nested = {m for n in self.spec.nests for m in n.members}
        roots = [m for m in list(self.alt_names) + list(nests) if m not in nested]
        return nests, roots

    def _inclusive(self, U):
        """Inclusive values for every node (alternatives and nests)."""
        nests, roots = self._tree()
        iv = {a: U[:, j] for j, a in enumerate(self.alt_names)}
        root = logsumexp(np.stack([self._visit(r, iv, nests) for r in roots], 1))
        return iv, root, nests, roots

    # Recursion goes through methods, not nested functions: a recursive closure
    # refers to itself, so every array it captured (utilities, probabilities)
    # stayed alive until Python's cycle collector happened to run. In a chunked
    # destination run that held about 0.5 GB per chunk at 5,000 zones.
    def _visit(self, name, iv, nests):
        if name in iv:
            return iv[name]
        nest: Nest = nests[name]
        mu = self._coef(nest.scale)
        iv[name] = mu * logsumexp(np.stack([self._visit(m, iv, nests) for m in nest.members], 1) / mu[:, None])
        return iv[name]

    def logsums(self, shadow: bool = True) -> np.ndarray:
        """Logsum per chooser. shadow=False strips shadow prices from it (appraisal)."""
        U = self.utilities(shadow)
        return self._inclusive(U)[1] if self.spec.nests else logsumexp(U)

    def probabilities(self) -> np.ndarray:
        return self.probabilities_and_logsums()[0]

    def probabilities_and_logsums(self) -> tuple[np.ndarray, np.ndarray]:
        """(probabilities(), logsums()) from one pass over the nests: both start from the same
        inclusive values."""
        U = self.utilities()
        if not self.spec.nests:  # every alternative under the root: one pass, not one per column
            lse = logsumexp(U)
            with np.errstate(invalid="ignore"):
                return np.nan_to_num(np.exp(U - lse[:, None])), lse
        iv, root, nests, roots = self._inclusive(U)
        P = np.zeros((self.n, self.J))
        col = {a: j for j, a in enumerate(self.alt_names)}
        for r in roots:
            self._descend(r, np.ones(self.n), root, 1.0, iv, nests, col, P)
        return P, root

    def _descend(self, name, p, parent_iv, parent_mu, iv, nests, col, P):
        with np.errstate(invalid="ignore"):
            p_here = p * np.exp((iv[name] - parent_iv) / parent_mu)
        p_here = np.nan_to_num(p_here)
        if name in col:
            P[:, col[name]] = p_here
        else:
            nest = nests[name]
            for m in nest.members:
                self._descend(m, p_here, iv[name], self._coef(nest.scale), iv, nests, col, P)

    def _nest_keys(self) -> NestKeys | None:
        """The nests as the error-term pick reads them: parents before their nests."""
        if not self.spec.nests:
            return None
        nests, roots = self._tree()
        order: list[str] = []
        parent: dict[str, int] = {}
        todo = [(r, -1) for r in roots if r in nests]
        while todo:
            name, up = todo.pop()
            parent[name] = up
            order.append(name)
            todo += [(m, len(order) - 1) for m in nests[name].members if m in nests]
        at = {name: k for k, name in enumerate(order)}
        holds = {m: at[name] for name in order for m in nests[name].members}
        return NestKeys(
            [parent[name] for name in order],
            np.stack([self._coef(nests[name].scale) for name in order], axis=1),
            nest_keys(order),
            [holds.get(a, -1) for a in self.alt_names],
        )

    def choose(self, streams: RandomStreams | StepStream, method: str = "eet") -> np.ndarray:
        """Chosen alternative per row, as a NumPy array aligned to the choosers."""
        stream = streams.step(self.spec.name) if isinstance(streams, RandomStreams) else streams
        if method == "monte_carlo":
            idx = pick(self.probabilities(), stream.uniform(self.ids)[:, 0])
        elif method == "eet":
            idx = self.pick_with_errors(stream)[0]
        else:
            raise ValueError(f"unknown method {method!r}")
        if self.drawn is not None:
            return self._ids_at(np.arange(self.n), idx)
        return np.asarray(self.alt_names)[idx]

    def pick_with_errors(self, stream: StepStream, rows: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Explicit error terms: each chooser's column with the highest utility plus error,
        and the margin it won by (rng.pick_with_errors). An error is keyed by the chooser
        and by the alternative: a row of a table by its id, a named one by its name.
        rows: only these choosers (positions or a mask), as when a few draw again."""
        keys = alt_keys(self.alt_ids if self.spec.alternatives_from else self.alt_names)
        U, ids, nests = self.utilities(), self.ids, self._nest_keys()
        if rows is not None:
            U, ids = U[rows], ids[rows]
            if nests is not None:
                nests = NestKeys(nests.parent, nests.mu[rows], nests.keys, nests.leaf)
        return pick_with_errors(U, ids, keys, stream, nests)

    def simulate(self, streams: RandomStreams | StepStream, method: str = "eet") -> pl.DataFrame:
        return pl.DataFrame({self.id_col: self.ids, self.spec.name: self.choose(streams, method)})

    # ---- fractional (sample enumeration) operations ----------------------
    def _weights(self, weight: str) -> np.ndarray:
        w = self.choosers[weight].to_numpy().astype(float)
        if (w < 0).any() or not np.isfinite(w).all():
            raise DataError(f"{self.spec.name}: weight column {weight!r} must be finite and >= 0")
        return w

    def explain(self, chooser_id, errors: StepStream | None = None) -> pl.DataFrame:
        """Term-by-term utility breakdown for one chooser.

        errors: the stream a choice with explicit error terms drew from (pick_with_errors).
        Each available alternative then gets two more rows: its error term, and
        "= utility + error", which is highest for the alternative the chooser took."""
        # a sample is keyed by chooser, so the chooser alone draws the sample they had
        one = self.compiled.bind(
            self.ctx,
            self.choosers.filter(pl.col(self.id_col) == chooser_id),
            apply_filter=False,
            shadow=self.shadow,
            draws=self._draws,
            sample_method=self._sample_method,
        )
        rows = []
        template = bool(self.spec.alternatives_from)
        U, P = one.utilities()[0], one.probabilities()[0]
        E = None
        if errors is not None:
            keys = alt_keys(one.alt_ids if self.spec.alternatives_from else one.alt_names)
            E = error_terms(one.ids, keys, errors, one._nest_keys())[0]
        names = one.alt_names if one.drawn is None else one.alt_ids[0].tolist()
        for j, alt_name in enumerate(names):
            if one.drawn is not None and not one.picks[0, j]:  # type: ignore[index]  # a spare place in the sample
                continue
            alt = self.spec.alternatives[0 if template else j]
            for term in alt.terms:
                value = np.broadcast_to(
                    np.asarray(one._eval(term.expr.tree, template), dtype=float), (1, one.J) if template else (1,)
                )
                x = float(value[0, j] if template else value[0])
                b = 1.0 if term.coef is None else float(one._coef(term.coef)[0])
                rows.append(
                    {
                        "alternative": str(alt_name),
                        "term": term.source,
                        "coefficient": term.coef,
                        "beta": b,
                        "x": x,
                        "contribution": b * x,
                        "available": None,
                        "probability": None,
                    }
                )
            if one._sp_term is not None:
                sp = float(one._sp_term[0, j])
                rows.append(
                    {
                        "alternative": str(alt_name),
                        "term": "shadow_price",
                        "coefficient": None,
                        "beta": 1.0,
                        "x": sp,
                        "contribution": sp,
                        "available": None,
                        "probability": None,
                    }
                )
            rows.append(
                {
                    "alternative": str(alt_name),
                    "term": "= utility",
                    "coefficient": None,
                    "beta": None,
                    "x": None,
                    "contribution": float(U[j]),
                    "available": bool(one.avail[0, j]),
                    "probability": float(P[j]),
                }
            )
            if E is not None and np.isfinite(U[j]):
                for label, amount in (("error term", float(E[j])), ("= utility + error", float(U[j] + E[j]))):
                    rows.append(
                        {
                            "alternative": str(alt_name),
                            "term": label,
                            "coefficient": None,
                            "beta": None,
                            "x": None,
                            "contribution": amount,
                            "available": None,
                            "probability": None,
                        }
                    )
        schema = {  # given: the first rows leave some columns empty
            "alternative": pl.String,
            "term": pl.String,
            "coefficient": pl.String,
            "beta": pl.Float64,
            "x": pl.Float64,
            "contribution": pl.Float64,
            "available": pl.Boolean,
            "probability": pl.Float64,
        }
        return pl.DataFrame(rows, schema=schema)


def logsumexp(a: np.ndarray) -> np.ndarray:
    m = np.max(a, axis=1)
    safe = np.where(np.isfinite(m), m, 0.0)
    with np.errstate(divide="ignore"):
        return safe + np.log(np.sum(np.exp(a - safe[:, None]), axis=1))
