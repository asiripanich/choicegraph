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
import copy
import difflib
import functools
import itertools
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from . import no_alternative
from .data import DataContext, key_text
from .destination_sampling import MOST_CORRECTION, Drawn, draw, keeping_sample_rows
from .errors import ChoicegraphError, DataError, SpecError
from .expression_values import Evaluator
from .kernels.engine_used import computed, given, refused
from .kernels.plan import NotPlanned, TextValue
from .kernels.when_to_use import pays
from .no_alternative import (
    SHOWN,
    BlankUtilities,
    NoAlternative,
    blank_availability,
    blank_refs,
    closed_by_prices,
    diagnose,
    diagnose_blank,
    has_blank,
)
from .random_draws import (
    NestKeys,
    RandomStreams,
    StepStream,
    alt_keys,
    error_terms,
    nest_keys,
    pick,
    pick_with_errors,
)
from .shadow_prices import ShadowPrices, for_takers
from .spec import ChoiceModel, prune
from .spec_expressions import (
    ALT,
    AT,
    CONSTANT_PREFIX,
    SCALE,
    SKIM_NS,
    Ref,
    Term,
    is_constant_name,
    leg_by_alternative,
    of_alternative,
    param_reads_in,
)
from .spec_files import kept, reused
from .two_zone_skims import TwoZoneSkims
from .via_zone_logsums import VIA_KEY, with_via
from .yaml_lines import at_file

# where a destination model's compiled sample model (sample: spec:) sits among its sub-models
SAMPLE_KEY = "@sample"

KERNEL_ROWS = 2**18  # rows a logsum kernel computes utilities for at once for rows with their own destination
LOGSUM_ROWS = 2**15  # rows a logsum sub-model computes utilities for at once: bounds its memory, changes no result
# chooser and zone pairs from which a location model's logsums run in the compiled kernel
# (logsum_plan, logsum_numba). Fewer are quicker in NumPy than loading the kernel.
KERNEL_MIN_PAIRS = 4096
# chooser and alternative cells from which a model over an alternatives table gets its utilities
# from a compiled kernel (utility_plan, utility_numba). Fewer are quicker in NumPy.
UTILITY_KERNEL_MIN_CELLS = 2**16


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
    return reused("coefficients", Path(path), lambda: _read_coefficients(path))


def _read_coefficients(path: str | Path) -> pl.DataFrame:
    try:
        # as bytes: polars would open the file twice, and an edit of the app may replace it in between
        df = pl.read_csv(Path(path).read_bytes(), comment_prefix="#", infer_schema_length=0)
    except pl.exceptions.NoDataError:
        raise _in_file(str(path), "is empty; its first line names the columns, such as name,index,value") from None
    except pl.exceptions.ComputeError as exc:
        first = str(exc).splitlines()[0]
        why = (
            "save it as UTF-8 text"
            if "utf" in first.lower()
            else "a row has more fields than the header, often a comma in a note: put the note in double quotes"
        )
        raise _in_file(str(path), f"cannot read the coefficients CSV ({first}); {why}") from exc
    return _normalise_coefs(df, str(path))


def _normalise_coefs(df: pl.DataFrame, where: str = "coefficients") -> pl.DataFrame:
    """df, as written in a CSV or already loaded, as columns name, index, value, alt
    (alt is "" for a value row)."""
    if "name" not in df.columns:
        raise _in_file(where, "needs a name column")
    if "index" not in df.columns:
        df = df.with_columns(index=pl.lit(""))
    df = df.with_columns(pl.col("index").cast(pl.String).fill_null("").str.strip_chars())
    if ALT_COLUMN in df.columns:  # loaded already
        out = df.select("name", "index", pl.col("value").cast(pl.Float64), pl.col(ALT_COLUMN).fill_null(""))
    else:
        columns = [c for c in df.columns if c not in _KEY_COLUMNS]
        cells = [c for c in ("value", *columns) if c in df.columns]
        if not cells:
            raise _in_file(where, "needs a value column, or one column per alternative")
        df = df.filter(~pl.all_horizontal(_empty_cell(df, c) for c in df.columns))  # an empty line says nothing
        if len(nameless := df.filter(_empty_cell(df, "name"))):
            said = ",".join("" if v is None else str(v) for v in nameless.row(0))
            raise _in_file(where, f"a row has no name: {said}")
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
                raise _in_file(where, f"row {shown} fills both value and {filled[0]}; fill one or the other")
            if value is None and not filled:
                raise _in_file(where, f"row {shown} has no value, under value or under an alternative")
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


def _empty_cell(df: pl.DataFrame, column: str) -> pl.Expr:
    cell = pl.col(column)
    return cell.is_null() | (cell.str.strip_chars() == "") if df[column].dtype == pl.String else cell.is_null()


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


def as_coef_table(coefficients, model: str, reads: Iterable[str] = ()) -> pl.DataFrame:
    """The coefficients of a spec as a table: given as one, as {name: value}, or as the CSV of its own name or the one
    that `coefficients:` names. model: the spec's name, and reads: its coefficients, for the error when there is no such
    file."""
    if isinstance(coefficients, pl.DataFrame):
        return _normalise_coefs(coefficients)
    if isinstance(coefficients, dict):
        return _normalise_coefs(
            pl.DataFrame({"name": list(coefficients), "value": [float(v) for v in coefficients.values()]})
        )
    if not Path(coefficients).is_file():
        names = [f"p.{n}" for n in sorted(reads)]
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        holds = f"; it holds the values of {shown}, in the columns name, index and value" if names else ""
        raise SpecError(f"{model}.coefficients: {coefficients} not found{holds}")
    return load_coefficients(coefficients)


def index_patterns(index: str, where: str = "coefficients") -> list[tuple[str, ...]]:
    """The keys one CSV index matches, each value as `key_text` writes it, with lists spread out: "work|school/*"
    gives ("work", "*") and ("school", "*"); "" gives (); a lone "*" gives ("*",)."""
    try:
        return list(_patterns(index))
    except ValueError as exc:
        raise SpecError(f"{where}: index {index!r} {exc}") from None


@functools.lru_cache(maxsize=1 << 16)
def _patterns(index: str) -> tuple[tuple[str, ...], ...]:
    """The same, once for each text: a project with a few changed coefficients asks for every row of a CSV many times."""
    if not index:
        return ((),)
    options = []
    for part in index.split(KEY_SEP):
        values = [key_text(v.strip()) for v in part.split(ONE_OF)]
        if any(not v for v in values):
            raise ValueError("has an empty value; write a value, a list a|b or *")
        if ANY in values and len(values) > 1:
            raise ValueError("lists * with other values; * already matches them")
        options.append(values)
    return tuple(itertools.product(*options))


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
    more specific row to settle it: each is an error."""
    out = []
    wild = [(p, idx) for p, idx in rows if ANY in p]
    for i, (a, ia) in enumerate(wild):
        for b, ib in wild[i + 1 :]:
            if ia == ib or len(a) != len(b) or a.count(ANY) != b.count(ANY):
                continue
            if not all(x == y or ANY in (x, y) for x, y in zip(a, b)):
                continue  # no key matches both
            both = tuple(y if x == ANY else x for x, y in zip(a, b))
            # a lone * has one star and settles nothing: it is the least specific of all
            if any(_covers(c, both) and c != (ANY,) and c.count(ANY) < a.count(ANY) for c, _ in rows):
                continue
            shown = KEY_SEP.join(both)
            out.append(
                f"{where}: rows {name},{ia} and {name},{ib} both match {name}[{shown}] equally well; "
                f"add a row {name},{shown} or make one of them more specific"
            )
    return out


# ---------------------------------------------------------------- compile
# Inside a model step a model is bound only by core's chunker (core.choices.choice.run_prepared, core.choices.chunks:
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


@dataclass(frozen=True)
class _Pairs:
    """The pairs a logsum is worked out for (CompiledModel.pair_logsums). via: the od.via of each, where it is not the
    chooser's own."""

    choosers: pl.DataFrame
    row: np.ndarray
    zone_ids: np.ndarray
    zone: np.ndarray
    spec: ChoiceModel
    varies: str
    via: pl.Series | None

    def frame(self, at: slice | np.ndarray) -> pl.DataFrame:
        """The choosers of these pairs, each at the pair's zones."""
        key = self.spec.od[self.varies]
        assert isinstance(key, Ref)  # the chooser column of the zone: a model without one has no kernel
        out = self.choosers[self.row[at]].with_columns(pl.Series(key.name, self.zone_ids[self.zone[at]]))
        return out if self.via is None else out.with_columns(self.via[at].alias(self.spec.od["via"].name))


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
        self._row_of: dict[tuple, int] = {}  # (name, pattern) -> the row of `values` it is from
        lone: list[tuple[int, str, str, float, str]] = []  # the rows for any index of one alternative
        given = itertools.chain(self.coefficients.iter_rows(), self.constants.iter_rows())
        for i, (n, idx, v, column) in enumerate(given):
            if idx == ANY and column:
                lone.append((i, n, idx, v, key_text(column)))
            for keys in index_patterns(idx, f"{where}: {n}"):
                pattern = (*keys, key_text(column)) if column else keys  # the alternative is the last key
                if (n, pattern) in self._row_of:
                    first = self.values["index"][self._row_of[n, pattern]]
                    raise SpecError(f"{where}: rows {n},{first} and {n},{idx} both give {n}[{KEY_SEP.join(pattern)}]")
                self._row_of[n, pattern] = i
                self._patterns.setdefault(n, []).append((pattern, v))
                self._rows.setdefault(n, []).append((pattern, idx))
        lengths: dict[str, set[int]] = {}  # how many keys the spec reads a coefficient by
        for read in self.spec.param_reads if lone else ():
            lengths.setdefault(read.name, set()).add(len(read.index))
        for i, n, idx, v, alt in lone:  # stands for a * for each key, where no row has those
            for length in sorted(lengths.get(n, ())):
                pattern = (*[ANY] * (length - 1), alt)
                if (n, pattern) not in self._row_of:
                    self._row_of[n, pattern] = i
                    self._patterns[n].append((pattern, v))
                    self._rows[n].append((pattern, idx))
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
        self._coef_rows: dict[tuple, dict[tuple, np.ndarray]] = {}  # kernels.plan.coefficient_rows keeps its rows here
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
        key = tuple(map(key_text, key))
        pattern = self.match(name, key)
        if pattern is None:
            shown = f"{name}[{', '.join(key)}]" if key else name
            row = f"{name},{KEY_SEP.join(key)}" if key else name
            if is_constant_name(name):
                raise SpecError(
                    f"{self.spec.name}: constants.yaml has no value for {shown}; add {', '.join(key)}: "
                    f"<value> to {name[len(CONSTANT_PREFIX) :]}"
                )
            raise SpecError(
                f"{self.spec.name}: no value for {shown} in the coefficients file; add a row {row},<value> "
                f"(or a row with * to cover it, such as {name},*,0)"
            )
        self._memo[memo_key] = self._exact[name, pattern]
        return self._memo[memo_key]

    def match(self, name: str, key: tuple[str, ...]) -> tuple[str, ...] | None:
        """The keys, as the coefficients file writes them, that give parameter `name` its value at `key` (written by
        `key_text`): the most specific match. None when no row covers it."""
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
            if wild is None or not _covers(pattern, key):
                continue
            if best_wild is None or wild < best_wild:
                best, best_wild = pattern, wild
        return best

    @functools.cached_property
    def values(self) -> pl.DataFrame:
        """Every value a parameter can take: the rows of `coefficients`, then those of the project's `constants`."""
        return pl.concat([self.coefficients, self.constants.select(self.coefficients.columns)])

    def value_row(self, name: str, key: tuple = ()) -> int:
        """Which row of `values` gives parameter `name` its value at index `key`."""
        self.parameter(name, key)  # an error when none does
        pattern = self.match(name, tuple(map(key_text, key)))
        assert pattern is not None
        return self._row_of[name, pattern]

    def _index_values(self, index: Any) -> tuple:
        """What one index of a parameter can be before data is read: the constant, the
        values its key declares, or (None,) for a value only the data knows."""
        if not isinstance(index, Ref):
            return (key_text(index),)
        return next((k.values for k in self.spec.keys.values() if k.ref == index and k.values), (None,))

    def _check_resolves(self) -> None:
        """Every parameter the spec indexes by alternatives only has a row for each
        alternative it is used at, and one indexed by data has rows that can match
        those alternatives; the rest is checked when data is bound."""
        missing: list[str] = []
        for read in self.spec.param_reads:
            name = read.name
            if name not in self._patterns:
                continue  # reported by compile_model
            for fixed in itertools.product(*map(self._index_values, read.index)):  # each declared value of a key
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
        reads = [r for r in param_reads_in(item) if not r.listed]
        for read in reads:
            varies = [str(k) for k in read.index if isinstance(k, Ref)]
            if varies:
                out.append(f"by {', '.join(varies)}")
            else:
                out.append(f"{self.parameter(read.name, tuple(map(str, read.index))):g}")
        if len(out) > 1:
            out = [f"{read.name} {v}" for read, v in zip(reads, out, strict=True)]
        return ", ".join(out) or "1"

    def coefficient_table(self, name: str) -> pl.DataFrame:
        """Parameter `name` as the spec reads it: for p.name[..., alt],
        one row per value of its other keys (a value the CSV names, or * for any
        other) and one column per alternative; otherwise its CSV rows."""
        if name not in self._patterns:
            raise SpecError(f"{self.spec.name}: no parameter {name!r} in the coefficients file")
        index = next((r.index for r in self.spec.param_reads if r.name == name and r.by_alt), None)
        if index is None:
            rows = self.coefficients.filter(pl.col("name") == name)
            return rows.select("index", "value")
        keys = index[:-1]  # the last is the alternative
        patterns = [p for p, _ in self._patterns[name] if len(p) == len(index)]
        values = [sorted({p[i] for p in patterns} - {ANY}) + [ANY] for i in range(len(keys))]
        combos = list(itertools.product(*values))
        out: dict[str, list] = {
            str(k) if isinstance(k, Ref) else repr(k): [c[i] for c in combos] for i, k in enumerate(keys)
        }
        for alt in self.spec.alternative_names:
            col: list[float | None] = []
            for combo in combos:
                try:
                    col.append(self.parameter(name, (*combo, alt)))
                except SpecError:
                    col.append(None)
            out[alt] = col
        return pl.DataFrame(
            out,
            schema={
                **{k: pl.String for k in out if k not in self.spec.alternative_names},
                **dict.fromkeys(self.spec.alternative_names, pl.Float64),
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
        past_blanks: bool = False,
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
        to fit coefficients to (`destination_sampling.draw`).
        past_blanks: with skip_stranded and terms, a missing value in a model whose logsum this one reads does not stop
        the bind either. A fit asks for it; a run never does: skip_failed_households does not reach into a logsum."""
        check_bind(self.spec.name)
        df = ctx.table(self.spec.choosers) if choosers is None else choosers
        self.check_data(ctx, df)
        if self.spec.filter is not None and apply_filter:
            df = df.filter(pl.Series(self.keeps(ctx, df, unit)))
        sample = None
        if picks is not None:
            if not self.spec.sample:
                raise SpecError(f"{self.spec.name}: picks are a sample, so the spec needs sample:")
            counts, prob = map(np.asarray, picks)
            sample = Drawn(None, counts, prob)
        elif self.spec.sample:
            if draws is None:
                raise DataError(
                    f"{self.spec.name}: samples its alternatives, so it needs random draws "
                    f"(bind(..., draws=streams.step(...)))"
                )
            sampler = self.submodels.get(SAMPLE_KEY)
            if sampler is None:
                raise SpecError(f"{self.spec.name}: names a sample model, but none was compiled with it")
            prices = None if shadow is None or shadow.expected else shadow
            main = Evaluator(self, ctx, df, unit)
            sample = draw(main, sampler, draws, sample_method, prices, skip_stranded, observed)
        bound = BoundModel(self, ctx, df, unit, sample, terms, skip_stranded, past_blanks)
        return bound.with_shadow(shadow) if shadow is not None else bound

    def check_data(self, ctx: DataContext, choosers: pl.DataFrame) -> None:
        """Stop when the tables or the skims lack something the spec reads."""
        problems = ctx.check(choosers, self.spec.requires(), set(self.submodels))
        if problems:
            raise DataError(f"{self.spec.name}: data does not meet the spec:\n  " + "\n  ".join(problems))

    def keeps(self, ctx: DataContext, df: pl.DataFrame, unit: str | None = None) -> np.ndarray:
        """Which rows of df the spec's filter: keeps (all of them with no filter)."""
        if self.spec.filter is None:
            return np.ones(df.height, dtype=bool)
        return np.asarray(Evaluator(self, ctx, df, unit).eval(self.spec.filter.tree, template=False), dtype=bool)

    def like_origins(self, ctx: DataContext, choosers: pl.DataFrame) -> tuple[np.ndarray, np.ndarray] | None:
        """Where the skims have two zone levels: (one chooser of each large zone, which of these each chooser is like),
        when all choosers in a large zone have the same utilities, because the model over a table reads nothing of
        them but skims between large zones from their zone. None otherwise."""
        od, skims, orig = self.spec.od, ctx.skims, self.spec.od.get("orig")
        if not isinstance(skims, TwoZoneSkims) or not isinstance(orig, Ref) or orig.ns != "chooser":
            return None

        def of_large_zones(ref: Ref) -> bool:
            if ref.ns not in SKIM_NS:
                return of_alternative(ref, od)
            return {*leg_by_alternative(ref.ns, od)[:2]} == {"orig", ALT} and ref.skim not in skims.small.pairs

        read = [t.expr for a in self.spec.alternatives for t in a.terms] + [*self.spec.effective.values()]
        read += [e for e in (self.spec.filter, *(a.available for a in self.spec.alternatives)) if e is not None]
        by_chooser = any(isinstance(od.get(k), Ref) for k in ("period", "back_period"))
        if by_chooser or not all(of_large_zones(ref) for expr in read for ref in expr.refs):
            return None
        large = skims.large_at[skims.positions(choosers[orig.name].to_numpy())]
        _, first, like = np.unique(large, return_index=True, return_inverse=True)
        return first, like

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
                from .kernels import utility_numba
                from .kernels.utility_plan import plan_utilities

                plan = plan_utilities(self.spec, self.text_values)
                if kind == "sample" and plan.givens:
                    raise NotPlanned("the utilities read a value NumPy works out for the kernel")
                make = utility_numba.kernel if kind == "utilities" else utility_numba.sample_kernel
                cache[kind, self.text_values] = (plan, make(plan))
            except NotPlanned as exc:
                cache[kind, self.text_values] = str(exc)
        return cache[kind, self.text_values]

    def worth_a_kernel(self, cells: int) -> bool:
        """Whether a compiled kernel pays for the utilities of this many cells, chooser by row of a table."""
        return bool(self.spec.alternatives_from) and pays(cells, UTILITY_KERNEL_MIN_CELLS)

    def kernel_inputs(self, kind: str, values: Evaluator, report: bool = True) -> tuple | None:
        """(plan, kernel, its inputs for the choosers of `values`) of the "utilities" or the "sample" kernel, or
        None when the model or the data has none (utility_plan says which; `report` tells the
        run, which `kernels=require` makes an error)."""
        from .kernels.utility_plan import utility_inputs

        while not isinstance(found := self._kernel(kind), str):
            plan, run = found
            try:
                return plan, run, utility_inputs(plan, values)
            except TextValue as exc:  # plan again: a comparison of text is a given
                if exc.keys <= self.text_values:
                    found = str(exc)
                    break
                self.text_values = self.text_values | exc.keys
            except NotPlanned as exc:
                found = str(exc)
                break
        if report:
            refused(self.spec.name, found)
        return None

    def row_kernel(self) -> tuple | str | None:
        """(plan, kernel) of the utilities of this model with named alternatives, the reason it has
        none (logsum_plan says why), or None when it is not worth one (`worth_a_row_kernel`); asked once."""
        if not hasattr(self, "_row_kernel"):
            try:
                from .kernels.logsum_numba import row_kernel
                from .kernels.logsum_plan import plan_logsums, worth_a_row_kernel

                plan = plan_logsums(self.spec)
                self._row_kernel: tuple | str | None = (plan, row_kernel(plan)) if worth_a_row_kernel(plan) else None
            except NotPlanned as exc:
                self._row_kernel = str(exc)
        return self._row_kernel

    def many_pairs(self, n: int) -> bool:
        """Whether so many pairs are worth a logsum kernel."""
        return pays(n, KERNEL_MIN_PAIRS)

    def pair_logsums(
        self,
        ctx: DataContext,
        choosers: pl.DataFrame,
        row: np.ndarray,
        zone_ids: np.ndarray,
        zone: np.ndarray,
        unit: str | None = None,
        varies: str = "dest",
        stop: Callable[[DataError], None] | None = None,
        among: int | None = None,
    ) -> np.ndarray:
        """This model's logsum for each pair (choosers[row[q]], zone_ids[zone[q]]): the zone takes the place of the
        chooser's od.dest (with varies="orig": od.orig, for a logsum from the zone). A compiled kernel works them out,
        or NumPy a block at a time when there are few of them or the model or its data has no kernel. stop: called with
        the error of choosers who have no logsum, in place of raising it. among: how many pairs these are some of, when
        the others' logsums are known (KeptLogsums): it decides on the kernel, whose rounding is not quite NumPy's."""
        if len(row) and self.many_pairs(among or len(row)):
            via = None
            if self.draws_via and not isinstance(self._logsum_kernel(varies), str):
                via = self._pairs_via(ctx, choosers, row, zone_ids, zone, unit, varies, stop)
            logsums = self.kernel_logsums(ctx, choosers, row, zone_ids, zone, unit, varies, stop, via)
            if logsums is not None:
                return logsums
        column = self.spec.od[varies].name
        pairs = lambda s: choosers[row[s]].with_columns(pl.Series(column, zone_ids[zone[s]]))
        return self.row_logsums(ctx, len(row), pairs, unit, stop)

    @property
    def draws_via(self) -> bool:
        """Whether this model's logsum is worked out through a zone drawn for each row (logsum_via:, via_zone_logsums.py)."""
        return VIA_KEY in self.submodels

    def _pairs_via(
        self,
        ctx: DataContext,
        choosers: pl.DataFrame,
        row: np.ndarray,
        zone_ids: np.ndarray,
        zone: np.ndarray,
        unit: str | None,
        varies: str,
        stop: Callable[[DataError], None] | None,
    ) -> pl.Series:
        """The zone each pair (see pair_logsums) goes through, a block of pairs at a time."""
        varying, via = self.spec.od[varies].name, self.spec.od["via"].name
        out = [pl.Series(via, [], dtype=pl.Int64)]
        for lo in range(0, len(row), KERNEL_ROWS):
            at = slice(lo, lo + KERNEL_ROWS)
            pairs = choosers[row[at]].with_columns(pl.Series(varying, zone_ids[zone[at]]))
            out.append(with_via(self, ctx, pairs, unit, stop or _raise)[via].cast(pl.Int64))
        return pl.concat(out)

    def row_logsums(
        self,
        ctx: DataContext,
        n: int,
        rows_of: Callable[[slice], pl.DataFrame],
        unit: str | None = None,
        stop: Callable[[DataError], None] | None = None,
    ) -> np.ndarray:
        """This model's logsum for each of n choosers, made a block at a time by rows_of(slice). Each is a pair of
        itself and its own od.dest, so the compiled kernel computes utilities for a block of KERNEL_ROWS when the
        model has one; NumPy computes utilities for the rest. stop: see pair_logsums."""
        out = np.empty(n)
        dest = self.spec.od.get("dest")
        column = dest.name if isinstance(dest, Ref) and dest.ns == "chooser" else None
        by_kernel = pays(n, KERNEL_MIN_PAIRS) and column is not None
        step = KERNEL_ROWS if by_kernel else LOGSUM_ROWS
        for i in range(0, n, step):
            part = slice(i, min(i + step, n))
            frame = rows_of(part)
            if self.draws_via:
                frame = with_via(self, ctx, frame, unit, stop or _raise)
            if by_kernel and frame.height >= KERNEL_MIN_PAIRS and column in frame.columns:
                zone_ids, zone = np.unique(frame[column].to_numpy(), return_inverse=True)
                rows = np.arange(frame.height)
                logsums = self.kernel_logsums(ctx, frame, rows, zone_ids, zone.ravel(), unit, stop=stop)
                if logsums is not None:
                    out[part] = logsums
                    continue
                by_kernel = False  # the model or the data has none: NumPy for the rest
            computed(self.spec.name, frame.height, kernel=False)
            for j in range(0, frame.height, LOGSUM_ROWS):
                out[part.start + j : part.start + min(j + LOGSUM_ROWS, frame.height)] = self._numpy_logsums(
                    ctx, frame.slice(j, LOGSUM_ROWS), unit, stop
                )
        return out

    def repeated_logsums(
        self,
        ctx: DataContext,
        choosers: pl.DataFrame,
        given: pl.DataFrame,
        unit: str | None = None,
        stop: Callable[[DataError], None] | None = None,
    ) -> np.ndarray:
        """This model's logsum for each chooser with each row of `given`, whose values stand in the columns it names
        (the periods and duration of a tour): (choosers, rows of given). stop: see pair_logsums."""
        n, times = choosers.height, given.height
        logsums = self._kernel_repeated(ctx, choosers, given, unit)
        if logsums is not None:
            return logsums

        def each(s: slice) -> pl.DataFrame:
            pair = np.arange(s.start, s.stop)
            return choosers[pair // times].with_columns(
                [pl.Series(c, given[c].to_numpy()[pair % times]) for c in given.columns]
            )

        return self.row_logsums(ctx, n * times, each, unit, stop).reshape(n, times)

    def _kernel_repeated(
        self, ctx: DataContext, choosers: pl.DataFrame, given: pl.DataFrame, unit: str | None
    ) -> np.ndarray | None:
        """`repeated_logsums` from the compiled kernel, with what does not read the columns of `given` worked out once
        for each chooser. None when `row_logsums` has to make every row: there are few, no kernel takes them, `given`
        moves an end of the trip, each row draws the zone it goes through, or a chooser may have no logsum, which it
        knows how to tell."""
        from .kernels.logsum_plan import repeated_inputs

        n, times = choosers.height, given.height
        ends = [self.spec.od.get("orig"), self.spec.od.get("dest"), *filter(None, [self.spec.od.get("via")])]
        if not pays(n * times, KERNEL_MIN_PAIRS) or self.draws_via or any(has_blank(given[c]) for c in given.columns):
            return None
        if not all(isinstance(end, Ref) and end.ns == "chooser" and end.name in choosers.columns for end in ends):
            return None
        found = self._logsum_kernel("dest")
        if isinstance(found, str):
            return None
        plan, run = found
        out, stranded, step = np.empty((n, times)), 0, max(KERNEL_ROWS // times, 1)
        for i in range(0, n, step):
            some = choosers.slice(i, step)
            first = some.with_columns(given[c].new_from_index(0, some.height) for c in given.columns)
            self.check_data(ctx, first)
            bound = Evaluator(self, ctx, first, unit)
            if blank_refs(bound):
                return None
            try:
                parts = repeated_inputs(plan, bound, given)
            except NotPlanned:
                return None
            block = out[i : i + step].reshape(-1)  # a view: the rows are whole
            for pairs, arrays in parts:
                block[pairs], bad = run(arrays)
                stranded += bad
        if (no_alternative.BLANK_STOPS and not (out < np.inf).all()) or (stranded and not self.allow_stranded):
            return None
        computed(self.spec.name, out.size, kernel=True)
        return out

    def numpy_logsums(
        self,
        ctx: DataContext,
        choosers: pl.DataFrame,
        unit: str | None = None,
        stop: Callable[[DataError], None] | None = None,
    ) -> np.ndarray:
        """This model's logsum for each of these choosers, computed with NumPy in one go. stop: see pair_logsums."""
        if self.draws_via:
            choosers = with_via(self, ctx, choosers, unit, stop or _raise)
        return self._numpy_logsums(ctx, choosers, unit, stop)

    def _numpy_logsums(
        self, ctx: DataContext, choosers: pl.DataFrame, unit: str | None, stop: Callable[[DataError], None] | None
    ) -> np.ndarray:
        """numpy_logsums of choosers who have the zone they go through."""
        past = stop is not None
        bound = self.bind(ctx, choosers, apply_filter=False, unit=unit, skip_stranded=past, past_blanks=past)
        if stop is not None:
            for error in bound.stops:
                stop(error)
        return bound.logsums()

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
        via: pl.Series | None = None,
    ) -> np.ndarray | None:
        """This model's logsum for each pair (choosers[row[q]], zone_ids[zone[q]]) from its
        compiled kernel: what bind(...).logsums() gives for those choosers with od.dest set
        to the zone (with varies="orig": od.orig, for a logsum from the zone), to rounding.
        None when the model or the data has no kernel (logsum_plan says which), and the
        caller computes its utilities with NumPy. stop: see pair_logsums. via: the od.via of
        each pair, in place of the chooser's own."""
        from .kernels.logsum_plan import inputs

        found = self._logsum_kernel(varies)
        if isinstance(found, str):
            refused(self.spec.name, found)
            return None
        plan, run = found
        stop = stop or _raise
        if via is not None:
            choosers = choosers.with_columns(pl.lit(None, dtype=pl.Int64).alias(self.spec.od["via"].name))
        pairs_of = _Pairs(choosers, row, zone_ids, zone, self.spec, varies, via)
        told = self._check_pairs(ctx, pairs_of, unit, stop)
        try:
            parts = inputs(plan, self, ctx, choosers, row, zone_ids, zone, unit, via)
        except NotPlanned as exc:
            refused(self.spec.name, str(exc))
            return None
        out, stranded = np.empty(len(row)), 0
        for pairs, arrays in parts:
            out[pairs], bad = run(arrays)
            stranded += bad
            del arrays  # its skims, before the next part's are read
        blank = ~(out < np.inf)  # NaN or +inf
        if no_alternative.BLANK_STOPS and blank.any():
            stop(self._stop_pairs(ctx, pairs_of, unit, blank, BlankUtilities))
        if stranded and not self.allow_stranded and (closed := np.isneginf(out) & ~told).any():
            stop(self._stop_pairs(ctx, pairs_of, unit, closed, NoAlternative))
        computed(self.spec.name, len(row), kernel=True)
        return out

    def _logsum_kernel(self, varies: str) -> tuple | str:
        """(plan, kernel) of this model's logsum for a zone that takes the od: end `varies`, or why it has none."""
        kernels = self.__dict__.setdefault("_logsum_kernels", {})
        if varies not in kernels:
            try:
                from .kernels.logsum_numba import kernel
                from .kernels.logsum_plan import plan_logsums

                plan = plan_logsums(self.spec, varies)
                kernels[varies] = (plan, kernel(plan))
            except NotPlanned as exc:
                kernels[varies] = str(exc)
        return kernels[varies]

    def _check_pairs(self, ctx: DataContext, pairs: _Pairs, unit: str | None, stop) -> np.ndarray:
        """Stop when a missing value decides an availability of one of these pairs (see blank_availability). The pairs
        are looked at only when a column that the availability reads has a missing value. Returns the pairs of the
        choosers it was told of, when `stop` goes on past them."""
        told = np.zeros(len(pairs.row), bool)
        key = self.spec.od.get(pairs.varies)
        if not (isinstance(key, Ref) and key.ns == "chooser"):
            return told
        # a relation is read through the chooser's own columns, and a zone's columns by the pairs' zones
        refs = blank_refs(Evaluator(self, ctx, pairs.choosers, unit))
        for lo in range(0, len(pairs.row) if refs else 0, KERNEL_ROWS):
            at = slice(lo, lo + KERNEL_ROWS)
            values = Evaluator(self, ctx, pairs.frame(at), unit)
            error = blank_availability(values, refs)
            if error is not None:
                stop(error)
                told[at] = np.isin(values.ids, error.ids)
        return told

    def stop_for(
        self, ctx: DataContext, unit: str | None, ids: np.ndarray, some: pl.DataFrame, kind: type[NoAlternative]
    ) -> DataError:
        """The stop for choosers `ids`, whose utilities a kernel, or a sample drawn by large zones, found blank or all
        closed (`kind`). NumPy computes `some` of them again, which names the term or the clause."""
        try:
            self.bind(ctx, some, apply_filter=False, unit=unit)
        except NoAlternative as exc:
            return type(exc)(exc.model, exc.unit, ids, exc.rows)
        return DataError(f"{self.spec.name}: {len(ids)} choosers {kind.what}, e.g. ids {ids[:SHOWN].tolist()}")

    def _stop_pairs(
        self,
        ctx: DataContext,
        pairs: _Pairs,
        unit: str | None,
        bad: np.ndarray,
        kind: type[NoAlternative],
    ) -> DataError:
        """`stop_for` the choosers of the pairs of a logsum kernel that the mask `bad` marks."""
        at = np.flatnonzero(bad)
        ids = np.unique(pairs.choosers[ctx.id_column(unit or self.spec.choosers)].to_numpy()[pairs.row[at]])
        return self.stop_for(ctx, unit, ids, pairs.frame(at[: no_alternative.STOP_ROWS]), kind)


def _raise(error: DataError) -> None:
    raise error


def compile_model(
    spec: ChoiceModel, coefficients=None, submodels: dict[str, CompiledModel] | None = None
) -> CompiledModel:
    """The spec with its coefficients (and the project's constants it reads, `spec.constants`). A spec read from a
    file is compiled once for each content of its files and constants; every call gets its own copy, with its own
    sub-models. An error names that file, also when another spec reads this one."""
    source, files = getattr(spec, "_parsed", (None, ()))
    with at_file(*files[:1]):  # the spec's own; the others are the tables it reads
        if source is None or coefficients is not None or not spec.coefficients:
            return _compile_model(spec, coefficients, submodels)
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
    table = as_coef_table(coefficients, spec.name, needed)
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
    wanted_alt: dict[str, bool] = {}
    for name, by_alt in sorted(_read_by_alt(spec, wanted).items()):
        reads = [r for r in spec.param_reads if r.name == name]
        lengths = {len(r.index) for r in reads}  # how many keys each read gives
        short = name[len(CONSTANT_PREFIX) :]
        if short not in constants.values:
            raise SpecError(f"{spec.name}: reads {name}, which constants.yaml does not have{constants.near(short)}")
        listed = {r.listed for r in reads}
        if constants.members(short) is not None:
            if False in listed:
                raise SpecError(
                    f"{spec.name}: {name} is a list in constants.yaml, so it is read only after 'in' and 'not in', "
                    f"as chooser.mode in {name}"
                )
            continue
        if True in listed:
            from .core.tables.constants import type_of  # here to avoid an import cycle

            raise SpecError(
                f"{spec.name}: after 'in' {name} must be a list, and constants.yaml gives it "
                f"{type_of(constants.values[short])}"
            )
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


def _read_by_alt(spec: ChoiceModel, names: set[str]) -> dict[str, bool]:
    """Whether the spec reads each of these parameters with [alt]. A constant has one value for each key, so one read with
    the key written out (c.speed['bus'], as c.speed[alt] is in an attribute) goes with either way."""
    ways: dict[str, set[bool]] = {}
    for read in spec.param_reads:
        if read.name in names:
            fixed = bool(read.index) and not any(isinstance(key, Ref) for key in read.index)
            either = is_constant_name(read.name) and fixed and not read.by_alt
            ways.setdefault(read.name, set()).update(() if either else (read.by_alt,))
    for name, found in ways.items():
        if len(found) > 1:
            shown = name if is_constant_name(name) else f"p.{name}"
            raise SpecError(f"{spec.name}: {shown} is read both with [alt] and without; use two names")
    return {name: True in found for name, found in ways.items()}


def _blank_cells(spec: ChoiceModel, table: pl.DataFrame, needed: set[str]) -> set[tuple[str, str]]:
    """The (name, alternative) of every p.name[..., alt] with no cell for that
    alternative in any row, after checking that each coefficient fills value or
    alternative columns as the spec reads it."""
    where = Path(spec.coefficients).name if spec.coefficients else f"{spec.name} coefficients"
    by_alt = _read_by_alt(spec, needed)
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
    reads: dict[str, list[tuple]] = {}  # parameter -> its keys, in each place it is read
    for read in spec.param_reads:
        if read.index:
            reads.setdefault(read.name, []).append(read.index)
    checked = {  # parameter -> the declared key at each place of its index; None where it has none or its reads differ
        name: [declared.get(at[0]) if len(set(at)) == 1 else None for at in zip(*places)]
        for name, places in reads.items()
        if len({len(index) for index in places}) == 1
    }
    where = Path(spec.coefficients).name if spec.coefficients else f"{spec.name} coefficients"
    for name, index, _, column in table.iter_rows():
        declares = checked.get(name, [])
        for pattern in index_patterns(index, f"{where}: {name}"):
            keys = (*pattern, column) if column else pattern
            for value, by in zip(keys, declares if len(declares) == len(keys) else ()):
                if by is not None and value != ANY and value not in by[1]:
                    key, values = by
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


# ---------------------------------------------------------------- bound model
@dataclass(frozen=True, eq=False)
class Larger:
    """What a choice has from a larger one that it is part of, such as a person's day from the household's."""

    label: str | None = None  # what `term` is called when the choice is explained
    term: np.ndarray | None = None  # (choosers, alternatives): what the rest adds to each utility; -inf closes it
    # stream -> the random draws, (choosers, alternatives), when they are not one for each chooser and alternative; None
    # from it: the choice was not drawn with error terms
    errors: Callable[[StepStream], np.ndarray | None] | None = None
    chance: np.ndarray | None = None  # what each chooser's probabilities add up to, where a choice may fail (None: 1)
    options: np.ndarray | None = None  # BoundModel.option_values, where the log stores something else
    note: str | None = None  # why many choosers together did not choose as the probabilities say

    def take(self, rows: np.ndarray) -> "Larger":
        """The same of these choosers, without their draws."""
        cut = lambda a: None if a is None else a[rows]
        options = self.options if self.options is None or self.options.ndim == 1 else self.options[rows]
        return Larger(self.label, cut(self.term), None, cut(self.chance), options, self.note)


ALONE = Larger()


class BoundModel(Evaluator):
    """A model on a set of choosers: their utilities, and what follows from them."""

    def __init__(
        self,
        compiled: CompiledModel,
        ctx: DataContext,
        choosers: pl.DataFrame,
        unit: str | None = None,
        sample: Drawn | None = None,
        terms: bool = True,
        skip_stranded: bool = False,
        past_blanks: bool = False,
    ):
        """sample: the alternatives each chooser holds, in place of every one; terms, skip_stranded, past_blanks: see
        CompiledModel.bind."""
        if sample is None:
            super().__init__(compiled, ctx, choosers, unit)
        else:
            super().__init__(compiled, ctx, choosers, unit, sample.at, sample.counts)
            if sample.counts.shape != (self.n, self.J) or sample.prob.shape != (self.n, self.J):
                raise DataError(f"{self.spec.name}: picks must be (choosers, alternatives), {(self.n, self.J)}")
        self._sample = sample
        self.pick_prob = None if sample is None else sample.prob
        self.terms = terms
        self._skip_stranded = skip_stranded
        self.stops: list[NoAlternative] = []  # those a skip_stranded bind went on past
        self.blank = np.zeros(self.n, bool)  # the choosers of them whom a missing value keeps from choosing
        # a bind that keeps no terms works its logsums out in views, which cannot say whom they went past
        self.past_blanks = past_blanks and terms and skip_stranded
        self.kept: pl.DataFrame | None = (
            None  # core.choices.chunks.model_chunks: columns of the chunk's rows before the filter
        )
        self.variant = 0  # core.choices.chunks.model_chunks: which of the kind's variants of the chunk this is
        self.shadow: ShadowPrices | None = None
        self._sp_term: np.ndarray | None = None
        self._larger = ALONE  # what `within` says of a choice that is part of a larger one
        for passed in () if sample is None else sample.stops:
            self._stop(passed)
        self.warm_skims()
        try:
            # a bind that keeps no terms keeps no columns either
            if (error := blank_availability(self if terms else self.take(slice(None)))) is not None:
                self._stop(error)
            self._compute_utilities()
        except (TypeError, ValueError) as exc:  # what NumPy says of text names no column
            if not isinstance(exc, ChoicegraphError) and (said := no_alternative.text_as_number(self)):
                raise DataError(said) from exc
            raise

    def _compute_utilities(self) -> None:
        """Sum the terms into the utilities `utilities()` gives, and stop when a chooser can't choose."""
        linear, self.fixed, self.avail = self._accumulate()
        check_nest_scales(self.spec, {n.scale: self.coef(n.scale) for n in self.spec.nests})
        self._U0 = np.where(self.avail, linear + self.fixed, -np.inf)
        # each chooser's largest utility says whether they can choose, in one pass over the sum. Without the stop
        # their probabilities would all be 0, and the first alternative would be picked: NaN is a blank utility,
        # +inf has no probability, and -inf is a chooser with nothing available, or nothing with a utility above
        # -inf (log(0) for every zone)
        top = self._U0.max(axis=1, initial=-np.inf)
        if np.isfinite(top).all():
            return
        if no_alternative.BLANK_STOPS and ((np.isnan(top) | (top == np.inf)) & ~self.blank).any():
            new = ~self.blank[:, None]
            self._stop(diagnose_blank(self, np.isnan(self._U0) & new, (self._U0 == np.inf) & new))
        self._stop_stranded(top, lambda stranded: diagnose(self, stranded))

    def _stop(self, error: NoAlternative) -> None:
        """Raise the error, or keep it when the bind goes on past it (skip_stranded)."""
        if not self._skip_stranded:
            raise error
        self.stops = [*self.stops, error]
        if isinstance(error, BlankUtilities):
            self.blank = self.blank | np.isin(self.ids, error.ids)

    @property
    def stranded_error(self) -> NoAlternative | None:
        """The first stop a skip_stranded bind went on past."""
        return self.stops[0] if self.stops else None

    def _stop_in_logsum(self, error: DataError) -> None:
        super()._stop_in_logsum(error)
        assert isinstance(error, BlankUtilities)
        self._stop(error)

    def _stop_stranded(self, top: np.ndarray, why: Callable[[np.ndarray], NoAlternative]) -> None:
        """Stop when a chooser's largest utility is -inf; compiled.allow_stranded keeps such choosers
        (logsum -inf, probabilities 0)."""
        stranded = np.isneginf(top) & ~self.blank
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
                    value = np.broadcast_to(np.asarray(self.eval(term.expr.tree, template), dtype=float), shape)
                    if not template:
                        self._cache[key] = value
                yield cols, term.coef, value

    def _accumulate(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(linear, fixed, available): the sum of the terms with a coefficient, the sum of the rest (with a
        sample's correction), and what each chooser can take."""
        from_kernel = self._kernel_utilities()
        if from_kernel is not None:
            linear, fixed, avail = from_kernel
        else:
            linear, fixed, avail = self._numpy_utilities()
            # every model chosen from counts, so that a step that computes utilities never shows a blank engine: the
            # bind asked for no terms (a logsum sub-model's rows are counted where it is called), and a model too
            # small to be worth a kernel is plain numpy, a refused one gets its note (kernels.engine_used.refused)
            if self.spec.alternatives_from or not self.terms:
                computed(self.spec.name, self.n * self.J, kernel=False)
        if self.picks is not None:  # sample: drawn alternatives only, with the correction
            avail &= self.picks > 0
            if self.corrected:
                fixed += self.sample_correction()
        return linear, fixed, avail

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
                    beta = self.coef(coef)
                    linear[:, cols] += value * (beta[:, None] if template else beta)
        for j, alt in enumerate(self.spec.alternatives):
            if alt.available is not None:
                avail[:, slice(None) if template else j] &= np.broadcast_to(
                    np.asarray(self.eval(alt.available.tree, template), dtype=bool), shape
                )
        return linear, fixed, avail

    def _kernel_utilities(self) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """(linear, fixed, available) from the compiled kernel of a model over an alternatives
        table, or of a model with named alternatives, or None for NumPy to compute: the bind may be
        asked for term values, it is too small to pay, or the model or its data has no kernel
        (utility_plan and logsum_plan say which; the run is told, and kernels=require makes it
        an error)."""
        cells = self.n * self.J
        if self.terms or not pays(cells, UTILITY_KERNEL_MIN_CELLS):
            return None
        if not self.spec.alternatives_from:
            return self._named_utilities(cells)
        found = self.compiled.kernel_inputs("utilities", self)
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
        from .kernels.logsum_plan import own_inputs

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
            beta[:, k] = self.coef(key)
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
                r = (at[coef] - expected[coef][inv]) * self.coef(coef)[rows]
                if np.any(r):
                    out[coef] = r
        return out

    @property
    def corrected(self) -> bool:
        to_fit = self._sample is not None and self._sample.to_fit
        return self.picks is not None and (self.spec.sample is None or self.spec.sample.correction or to_fit)

    def sample_correction(self) -> np.ndarray:
        """log(times drawn / probability of a draw) of each drawn alternative, which the
        utilities carry so that choosing among a sample matches choosing among them all."""
        assert self.picks is not None and self.pick_prob is not None
        drawn = self.picks > 0
        with np.errstate(divide="ignore"):
            correction = np.log(self.picks / np.where(drawn, self.pick_prob, 1.0))
        return np.where(drawn, np.minimum(correction, MOST_CORRECTION), 0.0)

    # ---- outputs ---------------------------------------------------------
    def utilities(self, shadow: bool = True) -> np.ndarray:
        """Utilities per chooser and alternative. Shadow prices, when bound, are
        added as their own term; shadow=False leaves the price out but keeps
        zones with a zero target unavailable (used to strip it from logsums)."""
        if self._sp_term is None:
            return self._U0
        if shadow:
            return self._U0 + self._sp_term
        return np.where(np.isfinite(self._sp_term), self._U0, -np.inf)

    # ---- shadow pricing --------------------------------------------------
    def _shadow_term(self, prices: ShadowPrices) -> np.ndarray:
        """Each chooser's shadow price per alternative, by the chooser's segment."""
        values, codes = prices.aligned(self.every_alt_id), self.price_rows(prices)
        return values[codes] if self.drawn is None else values[codes[:, None], self.drawn]

    def with_shadow(self, prices: ShadowPrices | None) -> "BoundModel":
        """The same bound model with other shadow prices. The terms and
        the utilities without shadow prices are shared, so each shadow price
        iteration is only a softmax and a sum."""
        if prices is not None and self.spec.shadow_pricing is None:
            raise SpecError(f"{self.spec.name}: shadow prices given but the spec has no shadow_pricing block")
        if prices is None:
            out = self.priced(None)
        else:
            term = self._shadow_term(prices)
            out = self.priced(for_takers(self._U0, term) if prices.expected else term)
            if self.stranded_error is None and np.isneginf(prices.values).any():  # a price can close every zone left
                out._stop_stranded(
                    out.utilities().max(axis=1, initial=-np.inf),
                    lambda stranded: closed_by_prices(out, stranded, term),
                )
        out.shadow = prices
        return out

    def priced(self, term: np.ndarray | None) -> "BoundModel":
        """The same bound model with this shadow price for each chooser and alternative, in place of any it has."""
        out = copy.copy(self)
        out._sp_term = term
        return out

    # ---- a part of a larger choice -----------------------------------------
    def within(self, larger: Larger) -> "BoundModel":
        """The same bound model where the choice is part of a larger one, as a kind works it out again (Kind.again)."""
        out = copy.copy(self)
        out._sp_term, out._larger = larger.term, larger
        return out

    @property
    def beside(self) -> str | None:
        """What the number that is added to the utilities is called, when it is not a shadow price."""
        return self._larger.label

    @property
    def drawn_again(self) -> str | None:
        """Why many choosers together did not choose as the probabilities say, where some drew more than once."""
        return self._larger.note

    @property
    def numbered(self) -> bool:
        """Whether the choice log has a number of the kind's own for each alternative, such as the hour a trip leaves."""
        return self._larger.options is not None

    def option_values(self) -> np.ndarray:
        """What the choice log stores for each alternative: (alternatives,), or (choosers, alternatives) when each
        chooser holds alternatives of their own."""
        if self._larger.options is not None:
            return self._larger.options
        return self.alt_ids.astype(np.int64) if self.spec.alternatives_from else np.arange(self.J)

    def errors(self, stream: StepStream, rows: np.ndarray | None = None) -> np.ndarray | None:
        """The random draw that a choice with explicit error terms adds to each utility, (choosers, alternatives), of
        these rows (None: all). None where the choice is not drawn so."""
        if self._larger.errors is not None:
            return self._larger.errors(stream)
        keys = alt_keys(self.alt_ids if self.spec.alternatives_from else self.alt_names)
        ids, nests = self.ids.astype(np.int64), self._nest_keys()
        if rows is not None:
            ids, keys = ids[rows], keys if keys.ndim == 1 else keys[rows]
            nests = None if nests is None else NestKeys(nests.parent, nests.mu[rows], nests.keys, nests.leaf)
        return error_terms(ids, keys, stream, nests)

    # ---- nests -----------------------------------------------------------
    def _nests(self) -> list[tuple[str, tuple[str, ...], np.ndarray]]:
        """(name, members, each chooser's scale) of the root, whose name is "" and scale 1, and of every nest,
        each after the one it is a member of."""
        nests = {n.name: n for n in self.spec.nests}
        nested = {m for n in self.spec.nests for m in n.members}
        out: list[tuple[str, tuple[str, ...], np.ndarray]] = []
        todo = [("", tuple(m for m in (*self.alt_names, *nests) if m not in nested), np.ones(self.n))]
        while todo:
            out.append(todo.pop())
            todo += [(m, nests[m].members, self.coef(nests[m].scale)) for m in out[-1][1] if m in nests]
        return out

    def inclusive_values(self, U: np.ndarray) -> dict[str, np.ndarray]:
        """The inclusive value of each alternative (its utility in U) and nest, by name, and of the root (""):
        the logsum."""
        iv = {a: U[:, j] for j, a in enumerate(self.alt_names)}
        for name, members, mu in reversed(self._nests()):
            iv[name] = mu * logsumexp(np.stack([iv[m] for m in members], 1) / mu[:, None])
        return iv

    def logsums(self, shadow: bool = True) -> np.ndarray:
        """Logsum per chooser. shadow=False strips shadow prices from it (appraisal)."""
        U = self.utilities(shadow)
        return self.inclusive_values(U)[""] if self.spec.nests else logsumexp(U)

    def probabilities(self) -> np.ndarray:
        return self.probabilities_and_logsums()[0]

    def probabilities_and_logsums(self) -> tuple[np.ndarray, np.ndarray]:
        """(probabilities(), logsums()) from one pass over the nests: both start from the same
        inclusive values."""
        U = self.utilities()
        if not self.spec.nests:  # every alternative under the root: one pass, not one per column
            lse = logsumexp(U)
            with np.errstate(invalid="ignore"):
                P = np.nan_to_num(np.exp(U - lse[:, None]))
            return P if self._larger.chance is None else P * self._larger.chance[:, None], lse
        iv = self.inclusive_values(U)
        P = np.zeros((self.n, self.J))
        col = {a: j for j, a in enumerate(self.alt_names)}
        p = {"": np.ones(self.n)}  # the probability of the root and of each nest
        for name, members, mu in self._nests():
            for m in members:
                with np.errstate(invalid="ignore"):
                    p_m = np.nan_to_num(p[name] * np.exp((iv[m] - iv[name]) / mu))
                if m in col:
                    P[:, col[m]] = p_m
                else:
                    p[m] = p_m
        return P, iv[""]

    def _nest_keys(self) -> NestKeys | None:
        """The nests as the error-term pick reads them: parents before their nests."""
        if not self.spec.nests:
            return None
        nests = self._nests()[1:]  # all but the root
        holds = {m: k for k, (_, members, _) in enumerate(nests) for m in members}
        return NestKeys(
            [holds.get(name, -1) for name, _, _ in nests],
            np.stack([mu for _, _, mu in nests], axis=1),
            nest_keys([name for name, _, _ in nests]),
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
        and the margin it won by (random_draws.pick_with_errors). An error is keyed by the chooser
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
    def explain(self, chooser_id, errors: StepStream | None = None) -> pl.DataFrame:
        """Term-by-term utility breakdown for one chooser.

        errors: the stream a choice with explicit error terms drew from (pick_with_errors).
        Each available alternative then gets two more rows: its error term, and
        "= utility + error", which is highest for the alternative the chooser took."""
        at = np.flatnonzero(self.ids == chooser_id)
        sample = None if self._sample is None else self._sample.take(at)
        one = BoundModel(self.compiled, self.ctx, self.choosers[at], self.unit, sample).with_shadow(self.shadow)
        if self._larger is not ALONE:
            one = one.within(self._larger.take(at))
        template = bool(self.spec.alternatives_from)
        U, P = one.utilities()[0], one.probabilities()[0]
        E = None
        if errors is not None:
            keys = alt_keys(one.alt_ids if self.spec.alternatives_from else one.alt_names)
            E = error_terms(one.ids, keys, errors, one._nest_keys())[0]

        def read(term: Term) -> tuple[Term, float, np.ndarray]:
            """The term, its coefficient and its value for each alternative."""
            beta = 1.0 if term.coef is None else float(one.coef(term.coef)[0])
            x = np.asarray(one.eval(term.expr.tree, template), dtype=float)
            return term, beta, np.broadcast_to(x, (1, one.J))[0]

        terms = [[read(t) for t in alt.terms] for alt in self.spec.alternatives]  # the rows of a table share theirs
        rows: list[dict] = []

        def add(alt_name: Any, term: str, contribution: float, **more: Any) -> None:
            rows.append({"alternative": str(alt_name), "term": term, "contribution": contribution, **more})

        for j, name in enumerate(one.alt_names if one.drawn is None else one.alt_ids[0].tolist()):
            if one.drawn is not None and not one.picks[0, j]:  # type: ignore[index]  # a spare place in the sample
                continue
            for term, beta, values in terms[0 if template else j]:
                x = float(values[j])
                shown = term.source if template else f"{term.source}{AT}{name}"
                add(name, shown, beta * x, coefficient=term.coef, beta=beta, x=x)
            if one._sp_term is not None:
                price = float(one._sp_term[0, j])
                add(name, one.beside or "shadow_price", price, beta=1.0, x=price)
            add(name, "= utility", float(U[j]), available=bool(one.avail[0, j]), probability=float(P[j]))
            if E is not None and np.isfinite(U[j]):
                add(name, "error term", float(E[j]))
                add(name, "= utility + error", float(U[j] + E[j]))
        schema = {  # given: a row leaves out the columns it has no value for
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


def probabilities_and_logsums(U: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Each row's logit probabilities and its logsum, from one pass; zeros and -inf in a row with nothing available."""
    top = U.max(axis=1, keepdims=True, initial=-np.inf)  # initial: a table may have no alternatives
    top = np.where(np.isfinite(top), top, 0.0)
    e = np.exp(U - top)
    total = e.sum(axis=1, keepdims=True)
    with np.errstate(divide="ignore"):
        return e / np.where(total > 0, total, 1.0), (top + np.log(total))[:, 0]


def softmax(U: np.ndarray) -> np.ndarray:
    """Each row's logit probabilities; a row with nothing available gets zeros."""
    return probabilities_and_logsums(U)[0]
