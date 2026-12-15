"""Call one model on its own: what it would score on the tables as they stand now.

    cg = choicegraph.open("examples/travel_loop")
    cg.run_until("tour_mode")                  # the steps before it, nothing after
    m = cg.model("tour_mode")                  # a ModelCall
    m.probabilities()                          # key, alternative, prob
    m.shares(by="period")                      # sum of weight x prob, share within each period

A call reuses the functions a run uses up to the point where the run draws a choice, so it
scores exactly what a run scores, and then stops: nothing is drawn, logged or written to
the world, so calling twice gives the same answer. Every result is a long Polars table, one
row per chooser and alternative, keyed by the chooser table's own key, so it joins back to
`cg.view(table, year)`.
"""

from __future__ import annotations

import contextlib
import functools
import warnings
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from .. import coef_edit
from ..data import DataError
from ..engine import BoundModel, CompiledModel
from ..spec import ChoiceModel, SpecError
from .decl import PackageDecl, StepDecl
from .extensions import find_kind

if TYPE_CHECKING:
    from .project import Project

SAMPLES = ("all", "run")


class ModelCall:
    """One model step, bound to the chooser rows and tables of one year as they stand.

    Built by `Project.model(name)`. The tables are read when the first result is asked
    for and kept, so later results (and a later run on the same project) do not change it."""

    def __init__(
        self,
        project: Project,
        pkg: PackageDecl,
        step: StepDecl,
        year: int,
        model: ChoiceModel,
        compiled: CompiledModel,
    ):
        self.project, self.package, self.step, self.year = project, pkg, step, year
        self.spec, self.compiled = model, compiled
        self.warnings: list[str] = []  # what a finished run's tables cannot say exactly

    # ---------------------------------------------------------------- binding
    @functools.cached_property
    def _logged(self) -> pl.DataFrame | None:
        """The model's choices of this run and year when the run is over, else None. A finished
        run holds the tables as the year ended; the log says which rows chose and which skims they read."""
        p = self.project
        if p._upto is not None or self.spec.name not in p.log.models:
            return None
        keys = p.log.choices(self.spec.name, self.year).filter(pl.col("run") == p.run_id)["key"]
        return None if not keys.len() else keys.to_frame()

    @contextlib.contextmanager
    def _skims_as_read(self):
        """The year's skims as the model read them in the run, for a finished run."""
        p, rec = self.project, None
        if self._logged is not None:
            rec = p.log.skims_read(p.run_id, self.year, self.spec.name)
        if rec is None:
            yield
            return
        catalog, wanted = p.world.skim_catalog, rec.get("iteration")
        as_read = catalog.as_read_at(self.year, wanted)
        if wanted and not any(v.iteration == wanted for v in as_read.versions(self.year)):
            self._note(
                f"{self.spec.name} read skim version {wanted} in the run, which is not on disk "
                f"({rec.get('version')}); it is scored on the skims it has"
            )
        p.world.skim_catalog = as_read
        try:
            yield
        finally:
            p.world.skim_catalog = catalog

    def _note(self, text: str) -> None:
        self.warnings.append(text)
        warnings.warn(text, stacklevel=4)

    def _warn_later_columns(self) -> None:
        """A finished run: columns that steps after the model wrote, which the model reads, hold
        what they ended as, not what the model saw."""
        from .depends import later_writes
        from .graph import describe

        p = self.project
        g = describe(p.decl.root, p.packages, p.options)
        at = next(
            (
                i
                for i, t in enumerate(g.touched)
                if t.step == f"s:{self.package.name}:{self.package.steps.index(self.step)}"
            ),
            None,
        )
        if at is None:
            return
        found = later_writes(p.declarations, g.touched, at)
        found.pop(f"{self.spec.choosers} rows", None)  # more rows of the chooser table: only the logged ones are scored
        if found:
            shown = "; ".join(
                f"{name} (written by {', '.join(sorted(set(steps)))})" for name, steps in sorted(found.items())
            )
            self._note(
                f"{self.spec.name} is scored on the tables as the run ended, and steps after it wrote what it reads: {shown}"
            )
        elif self.spec.prepare is not None and self.spec.prepare.python:
            self._note(f"{self.spec.name}: its prepare: python function may read columns that later steps wrote")

    @functools.cached_property
    def _bound(self) -> BoundModel:
        from .project import StepContext  # here to avoid an import cycle

        p, model = self.project, self.spec
        ctx = StepContext(p, self.package, self.step, self.year, "micro")
        snap = p.world.snapshot(self.year)
        if self._logged is not None:
            self._warn_later_columns()
        with self._skims_as_read():
            choosers = p._prepare(model, ctx, snap)
            if self._logged is not None:  # a finished run: the rows that chose, not the ones made since
                key = p.declarations.entities[model.choosers].key
                choosers = choosers.join(self._logged.rename({"key": key}), on=key, how="semi", maintain_order="left")
            data = snap.context(model.choosers, choosers=choosers, table=ctx.table)
            draws = p.streams.step(f"{model.name}.sample@{self.year}") if model.sample else None
            method = "poisson" if p.decl.method == "eet" else None  # the sample a run takes under method: eet
            return self.compiled.bind(data, choosers, draws=draws, sample_method=method)

    @property
    def choosers(self) -> pl.DataFrame:
        """The chooser rows the model scores: the table with its prepare: columns, after its filter."""
        return self._bound.choosers

    @property
    def alternatives(self) -> list:
        """The alternatives' names (a destination model's zone ids)."""
        return list(self._bound.alt_names)

    # ---------------------------------------------------------------- results
    def _long(self) -> tuple[pl.DataFrame, np.ndarray, np.ndarray]:
        """(key and alternative of every cell, its row and column): one row per chooser and
        place. A model that draws a sample has one place per draw, with the zone each holds."""
        b = self._bound
        rows = np.repeat(np.arange(b.n), b.J)
        cols = np.tile(np.arange(b.J), b.n)
        alt = (
            np.asarray(b.alt_names)[cols] if b.drawn is None and not b.spec.alternatives_from else b._ids_at(rows, cols)
        )
        return pl.DataFrame({"key": b.ids.astype(np.int64)[rows], "alternative": alt}), rows, cols

    def utilities(self, nests: bool = False) -> pl.DataFrame:
        """key, alternative, utility, available. An alternative a chooser cannot take has no
        utility (null). nests=True adds a row per nest with its inclusive value."""
        b = self._bound
        cells, _, _ = self._long()
        U = b.utilities()
        out = cells.with_columns(
            utility=pl.Series(np.where(np.isfinite(U), U, np.nan).ravel(), nan_to_null=True),
            available=pl.Series(np.isfinite(U).ravel()),
        )
        if nests and b.spec.nests:
            iv = b._inclusive(U)[0]
            rows = [
                pl.DataFrame(
                    {
                        "key": b.ids.astype(np.int64),
                        "alternative": [n.name] * b.n,
                        "utility": pl.Series(np.where(np.isfinite(iv[n.name]), iv[n.name], np.nan), nan_to_null=True),
                        "available": np.isfinite(iv[n.name]),
                    }
                )
                for n in b.spec.nests
            ]
            out = pl.concat([out.with_columns(pl.col("alternative").cast(pl.String)), *rows])
        return out

    def probabilities(self) -> pl.DataFrame:
        """key, alternative, prob: the alternatives each chooser has some chance of."""
        cells, _, _ = self._long()
        out = cells.with_columns(prob=pl.Series(self._bound.probabilities().ravel()))
        return (
            out.filter(pl.col("prob") > 0).group_by("key", "alternative", maintain_order=True).agg(pl.col("prob").sum())
        )

    def logsums(self, shadow: bool = True) -> pl.DataFrame:
        """key, logsum. shadow=False strips shadow prices, as appraisal needs."""
        b = self._bound
        return pl.DataFrame({"key": b.ids.astype(np.int64), "logsum": b.logsums(shadow)})

    def shares(self, by: str | list[str] | None = None, weight: str | None = "weight") -> pl.DataFrame:
        """by..., alternative, weight, share: the sum of weight x probability of each
        alternative within each group of choosers, and its share of the group's total.

        by names chooser columns (the table's own or its prepare: columns); left out, one
        group of all choosers. weight is a chooser column; a table without a `weight`
        column counts every chooser once, as a run does."""
        b = self._bound
        groups = [by] if isinstance(by, str) else list(by or [])
        missing = [c for c in groups if c not in b.choosers.columns]
        if missing:
            raise DataError(f"{self.spec.name}: by {missing} are not columns of {self.spec.choosers}")
        if weight is not None and weight in b.choosers.columns:
            w = b._weights(weight)
        elif weight in (None, "weight"):
            w = np.ones(b.n)
        else:
            raise DataError(f"{self.spec.name}: weight {weight!r} is not a column of {self.spec.choosers}")
        cells, rows, _ = self._long()
        P = b.probabilities().ravel()
        long = pl.DataFrame(
            {
                **{c: b.choosers[c].to_numpy()[rows] for c in groups},
                "alternative": cells["alternative"],
                "weight": w[rows] * P,
            }
        ).filter(pl.col("weight") > 0)
        out = long.group_by([*groups, "alternative"]).agg(pl.col("weight").sum())
        total = pl.col("weight").sum().over(groups) if groups else pl.col("weight").sum()
        return out.with_columns(share=pl.col("weight") / total).sort([*groups, "alternative"])

    def terms(self, keys) -> pl.DataFrame:
        """key, alternative, term, coefficient, beta, x, value, available, probability: each
        term of the utility of these choosers, with its coefficient, its data x and
        its contribution (value = beta x x); the "= utility" row of an alternative sums them."""
        b = self._bound
        out = []
        for k in np.atleast_1d(keys):
            if not (b.ids == k).any():
                raise DataError(f"{self.spec.name}: no chooser with key {k} among the rows it scores")
            one = b.explain(int(k))
            out.append(one.with_columns(key=pl.lit(int(k), dtype=pl.Int64)).rename({"contribution": "value"}))
        return pl.concat(out).select("key", pl.all().exclude("key"))

    def with_coefficients(self, changes) -> ModelCall:
        """The same call with other coefficients, scored again without reading the tables or
        skims again: `m.with_coefficients({"asc[work/walk]": 0.3, "b_cost": -0.2})`.

        changes is a dict keyed the way the spec reads a coefficient, in the slash form of the
        CSV's index (the last key of p.x[..., alt] is the alternative), or a Polars table with
        columns name, index and value; see choicegraph.coef_edit. A name or alternative the
        spec does not have is an error that names the closest one. The result is the same, to
        the last bit, as a call on a copy of the CSV with those values.

        What is worked out from data alone is kept (kept_mb says how much); a term that has a
        parameter inside it is worked out again, as is everything that depends on a changed
        value. When that would keep more than the step's chunk_mb, nothing is kept and the new
        call binds afresh."""
        table = coef_edit.override(self.compiled, changes)
        new = self.compiled.with_coefficients(table)
        out = ModelCall(self.project, self.package, self.step, self.year, self.spec, new)
        old, now = self._bound, None
        shape = lambda c: ([(t.coef, t.source) for a in c.spec.alternatives for t in a.terms], sorted(c.spec.effective))
        budget = self.project.step_chunk_mb(self.step)
        if shape(new) == shape(self.compiled) and not (budget and old.kept_mb > budget):
            try:
                now = old.rescored(new, coef_edit.changed_names(self.compiled.coefficients, table))
            except SpecError:
                now = None  # a destination model, or one with sub-models: bind again
        if now is not None:
            out.__dict__["_bound"] = now
        return out

    @property
    def kept_mb(self) -> float:
        """Megabytes of values kept for re-scoring after a coefficient change."""
        return self._bound.kept_mb

    def save_coefficients(self, path: str | Path) -> Path:
        """Write the coefficients as a CSV in the layout specs read (name, index, value, one
        column per alternative), so a calibration result stays a CSV. Notes are not kept."""
        return coef_edit.write_csv(self.compiled.coefficients, self.spec.alternative_names, path)

    def coefficients(self) -> pl.DataFrame:
        """name, index, value, alt: the coefficients as the model reads them (alt is blank
        for a value that applies to every alternative), with the extension's overlay."""
        return self.compiled.coefficients


# ---------------------------------------------------------------------------- opening
def open_call(project: Project, name: str, year: int | None, sample: int | str) -> ModelCall:
    """`Project.model`: find the step, check the model can be scored alone, and bind nothing yet."""
    pkg, step = project.step(name)
    model, compiled = project.compiled(step)
    kind = step.options.get("kind")
    plain_kind = kind is None or getattr(find_kind(kind), "plain", False)  # a kind may say it is one
    if not isinstance(model, ChoiceModel) or model.sequence is not None or not plain_kind:
        what = kind or type(model).__name__
        raise SpecError(f"{pkg.name}.{step.label}: {what} has no single-model scoring yet")
    if year is None:
        year = project.call_year(pkg.name)
    if sample != "run":
        if not model.alternatives_from:
            raise SpecError(f"{model.name}: sample= is for a destination model (alternatives_from)")
        if sample == "all":
            drawn = None
        elif isinstance(sample, int) and not isinstance(sample, bool) and sample > 0:
            if model.sample is None:
                raise SpecError(f"{model.name}: a sample of {sample} needs the spec's sample: model to draw from")
            drawn = replace(model.sample, size=int(sample))
        else:
            raise SpecError(f"{model.name}: sample= is 'all', 'run' or a number of draws, not {sample!r}")
        model = replace(model, sample=drawn)
        compiled = project.compile_variant(model, step)
    return ModelCall(project, pkg, step, year, model, compiled)
