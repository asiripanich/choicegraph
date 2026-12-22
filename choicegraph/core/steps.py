"""The types of step a package lists, one class each: what a step is, reads from disk and does.

    ModelStep     a spec whose choices are drawn and logged, by itself or through an extension's kind
    PythonStep    python: a function of the package
    ShippedStep   use: a step an extension ships (core.extensions ExtensionStep); runs as a python step
    MatricesStep  od_matrices: trips summed into origin-destination matrices

core.decl reads a package's files and makes them. `StepDecl`, their base, holds what every step has: its package, its
target, its settings, and the file and line that hold them.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np
import polars as pl

from ..data import DataError
from ..no_alternative import NoAlternative
from ..spec import CONSTANT_PREFIX, ChoiceModel, SpecError, is_constant_name
from ..twozone import TwoZoneSkims
from . import expected
from . import expr as cexpr
from .capacity import Solve
from .choice import (
    ChoiceResult,
    EntityChoice,
    ExtensionModel,
    choosing,
    chunked,
    gated,
    load_model,
    run_entity,
)
from .contract import Contract, contract, parse
from .decl import OD_MATRICES, WEIGHT, Declarations, StepDecl
from .extensions import ExtensionStep, find_kind, find_step, kind_options
from .log import choice_column
from .matrices import sum_trips
from .reasons import logging_reasons
from .skip import skipping
from .team import OD_SUM

if TYPE_CHECKING:
    from .project import Project
    from .step_context import StepContext


@dataclass
class ModelStep(StepDecl):
    """A step with a spec, the project's own or one for an extension's model. Its target is the spec's path."""

    kind: ClassVar[str] = "model"

    @property
    def spec_key(self) -> tuple[str, str | None, str | None]:
        """What load_model takes: the spec's path, and the filter and name an extension's model with filter: adds. It
        chooses some of the rows and is named after itself, since two such models can share one spec (tour mode choice
        and at-work subtour mode choice)."""
        rows = self.options.get("filter")
        if rows is None:
            return self.target, None, None
        return self.target, rows, str(self.options["use"]).partition(".")[2]

    @property
    def label(self) -> str:
        return self.spec_key[2] or Path(self.target).stem

    def load(self) -> Any:
        """The model of its spec, not compiled."""
        return load_model(*self.spec_key)

    def files(self, project: Project) -> list[Path]:
        model, compiled = project.compiled(self)
        found: list[str | Path | None] = [self.target]
        for s in _specs(model):
            found.append(getattr(s, "coefficients", None))
            found += (getattr(s, "logsums", None) or {}).values()
            sample, prepare = getattr(s, "sample", None), getattr(s, "prepare", None)
            if sample is not None:
                found.append(sample.spec)
            if prepare is not None:
                found.append(self.module(project, prepare.python))
        found += [sub.spec.coefficients for sub in getattr(compiled, "submodels", {}).values()]
        return _resolved([*found, *super().files(project)])

    def constants(self, project: Project) -> dict[str, str]:
        """Those of its specs, of the models it reads (logsums:, sample:) and of its formulas (prepare:, filters)."""
        model, compiled = project.compiled(self)
        names: set[str] = set()
        formulas = [model.chooser_filter, model.alt_filter] if isinstance(model, EntityChoice) else []
        for spec in [*_specs(model), *(c.spec for c in getattr(compiled, "submodels", {}).values())]:
            if not isinstance(spec, ChoiceModel):  # an extension's own spec (a joint model's) holds its parts' specs
                continue
            names |= {n[len(CONSTANT_PREFIX) :] for n in spec.parameter_names() if is_constant_name(n)}
            if spec.prepare is not None:
                formulas += [str(src) for src in spec.prepare.derived.values()]
        for src in formulas:
            if src:
                names |= cexpr.constants_read(cexpr.parse(src))
        have = project.decl.constants
        return {n: have.digest(n) for n in sorted(names) if n in have}

    def adds(self, decl: Declarations) -> frozenset[str]:
        own = self.of_kind(decl)[0].rows if "kind" in self.options else frozenset()
        return own | (contract(decl, self, "")[0].rows if "then" in self.options else frozenset())

    def of_kind(self, decl: Declarations, where: str = "") -> tuple[Contract, list[str]]:
        """What its kind says the step touches besides its spec and its choice, and the problems with the names."""
        kind, model, settings = find_kind(self.options["kind"]), self.load(), self.options.get("with") or {}
        label = f"{where} {self.label}: kind {self.options['kind']}"
        reads, writes = (kind.touches(side, model, settings) for side in ("reads", "writes"))
        return parse(decl, self.package, label, reads, writes)

    def run(self, ctx: StepContext) -> ChoiceResult | None:
        """Choose, log the choices, and do with them what as:, link: and then: say."""
        project = ctx.project
        with (
            chunked(project.step_chunk_mb(self)),  # a step's own budget wins
            gated(f"{ctx.package.name}.{self.label}"),  # and its kind binds models through the chunker only
            choosing(project.decl.method),
            logging_reasons(project.reasons_scope(self)),
            skipping(project.skip if project.skip.limit.on else None),
        ):
            try:
                result = self._choose(ctx)
                if result is not None:
                    self._keep(ctx, result)
            except NoAlternative as exc:
                raise project._explain_stop(exc) from None
            except (DataError, pl.exceptions.ColumnNotFoundError) as exc:
                raise project._left_out(ctx.package, self, exc) from exc
            finally:
                project.skip.flush()
            project.skip.remove()  # the households this step skipped leave every table
            return result

    def _choose(self, ctx: StepContext) -> ChoiceResult | None:
        """What the model chose; None when its kind wrote columns and chose nothing."""
        project = ctx.project
        model, compiled = project.compiled(self)
        snap = project.world.snapshot()
        if "kind" in self.options:  # an extension's model kind runs the project's spec
            kind = find_kind(self.options["kind"])
            try:
                kind.refuse(self.options["kind"], model, kind_options(self.options))
            except SpecError as exc:
                raise SpecError(f"{model.name}: {exc}") from None
            return kind.run(ctx, model, compiled)
        if isinstance(model, ExtensionModel):
            raise SpecError(f"{model.name}: {self.target} is run by a model kind; name one with kind: in the step")
        if isinstance(model, EntityChoice):
            return run_entity(
                model,
                compiled,
                snap,
                ctx.table(model.chooser),
                ctx.table(model.alternatives),
                project.world,
                streams=project.streams,
                kind=ctx.mode,
                table=ctx.table,
                solve=Solve.of_step(self.options, model.name),
                start=_entity_start(ctx.iteration_before(model.name)) if model.shadow_pricing is not None else None,
            )
        if "shadow_pricing" in self.options:
            return expected.solve(ctx, model, compiled, Solve.of_model_step(self.options, model))
        if model.sequence is not None and model.sequence.timetable is None:
            return project._run_plain_rounds(model, compiled, ctx)
        chooser = model.choosers
        if chooser not in project.declarations.entities:
            raise SpecError(f"{model.name}: chooser {chooser!r} is not a declared entity")
        entity = (
            model.alternatives_from
            if model.alternatives_table is None and model.alternatives_from in project.declarations.entities
            else None
        )
        if model.sequence is not None:
            prep = ctx.prepare(model)
            return project._run_rounds(model, compiled, snap, prep.for_rounds(entity), prep.rows, ctx)
        return ctx.run(model, compiled, entity=entity)

    def _keep(self, ctx: StepContext, result: ChoiceResult) -> None:
        """Log what was chosen, then as:, link: and then:."""
        project = ctx.project
        project.log.record(
            run=project.run_id,
            model=result.model,
            chooser=result.chooser,
            keys=result.keys,
            options=result.options,
            prob=result.prob,
            logsum=result.logsum,
            weight=result.weight,
            labels=result.labels,
            alternatives=result.alternatives,
            kind=result.kind,
            reasons=result.reasons,
            margin=result.margin,
        )
        project.results[result.model] = result.summary()
        if "as" in self.options:
            self._as_column(ctx, result)
        if "link" in self.options:
            self._move(ctx, result)
        if "then" in self.options:
            ctx.package.function(self.options["then"])(replace(ctx, contract=project.contract(self)), result)

    def _as_column(self, ctx: StepContext, result: ChoiceResult) -> None:
        """as: makes the choice a column of its choosers."""
        project = ctx.project
        if ctx.mode != "micro":
            raise SpecError(
                f"{result.model}: 'as:' makes a column, which needs one choice per chooser "
                f"(micro mode); read log.view() for fractional runs"
            )
        spec = self.options["as"]
        column, label = (spec, None) if isinstance(spec, str) else next(iter(spec.items()))
        label = None if label is None else str(label)  # as: {cars: 0} names alternative 0
        if label is not None and label not in (result.labels or []):
            raise SpecError(f"{result.model}: 'as: {{{column}: {label}}}' names an option the model does not have")
        e = project.declarations.entities[result.chooser]
        v = choice_column(result.keys, result.options, result.labels, column)  # from the result, not the log
        if label is not None:  # as: {relocating: move} -> True / False
            v = v.with_columns(pl.col(column) == (int(label) if v[column].dtype.is_integer() else label))
        v = v.rename({"key": e.key})
        if column in e.attrs:  # a declared column is stored, so formulas over it see it
            project.world.update(result.chooser, v)
        else:  # kept for the run, in the columns steps attached; view fills in a flag's rows with no choice
            project._views.setdefault(result.chooser, {})[column] = (result.model, label)
            project.attach(result.chooser, v)

    def _move(self, ctx: StepContext, result: ChoiceResult) -> None:
        """link: moves each chooser to the entity it chose."""
        project = ctx.project
        if ctx.mode != "micro":
            raise SpecError(f"{result.model}: 'link:' moves each chooser to one entity, which needs micro mode")
        link = project.declarations.link(result.chooser, self.options["link"])
        if link is None:
            raise SpecError(f"{result.model}: link {self.options['link']!r} is not declared on {result.chooser}")
        if link.target != result.alternatives:
            raise SpecError(
                f"{result.model}: link {link.name} goes {link.source} -> {link.target}, "
                f"but the model has {result.chooser} choosing {result.alternatives}"
            )
        if len(result.keys):
            current = (
                project.world.snapshot()
                .columns(link.source, set())
                .select(
                    pl.col(project.declarations.entities[link.source].key).alias("key"), pl.col(link.name).alias("cur")
                )
            )
            moved = (
                pl.DataFrame({"key": result.keys, "new": result.options})
                .join(current, on="key", how="left")
                .filter(pl.col("cur").is_null() | (pl.col("cur") != pl.col("new")))
            )
            project.world.link(link.id, moved["key"].to_numpy(), moved["new"].to_numpy())


@dataclass
class PythonStep(StepDecl):
    """`python:`, a function of the package: a table step when its first argument names a table it reads, otherwise
    it gets the step. Its target is module.function."""

    kind: ClassVar[str] = "python"

    def files(self, project: Project) -> list[Path]:
        return _resolved([self.module(project, self.target), *super().files(project)])

    def adds(self, decl: Declarations) -> frozenset[str]:
        return contract(decl, self, "")[0].rows

    def function(self, ctx: StepContext) -> Callable:
        return ctx.package.function(self.target)

    def run(self, ctx: StepContext) -> None:
        c = ctx.project.contract(self)
        ctx = replace(ctx, contract=c)
        try:
            if ctx.project.team.alone or not self._after_every_block(c):
                self.call(ctx)
            else:
                ctx.project.team.once(f"step {ctx.package.name}.{self.label}", lambda: self.call(ctx))
        except (DataError, pl.exceptions.ColumnNotFoundError) as exc:
            raise ctx.project._left_out_python(self, c, exc) from exc

    def _after_every_block(self, c: Contract) -> bool:
        """Whether a block of a run in blocks puts the step off until every block has finished: one that writes skims
        (a loop's road assignment, which takes the whole region's matrices), or that changes nothing in the world (it
        writes a file, such as the trip matrices). Any other runs on the block's own households, and so does one
        whose files the combine phase joins. core.blocks.make_plan has refused every step a block cannot run."""
        return not self.joins() and bool(c.skims or not (c.written() or c.measures or c.log))

    def call(self, ctx: StepContext) -> None:
        """Call the function, and write the columns a table step returns."""
        c, tables = ctx.contract, ctx.project.declarations.entities
        assert c is not None
        fn = self.function(ctx)
        params = list(inspect.signature(fn).parameters)
        if not params or params[0] not in tables or params[0] not in c.reads:
            fn(ctx)
            return
        wrong = [p for p in params if p not in tables or p not in c.reads]
        if wrong:
            raise SpecError(f"{c.where}: a table step takes the tables under reads:; {wrong} are not among them")
        out = fn(**{p: ctx.table(p) for p in params})
        if isinstance(out, pl.DataFrame):
            written = c.written()
            if len(written) != 1 or c.measures or c.log:
                raise SpecError(
                    f"{c.where}: returns one table, but writes: names {written or 'none'}; a table step that "
                    f"writes columns of several tables returns {{table: frame}}"
                )
            out = {written[0]: out}
        if not isinstance(out, dict) or not all(isinstance(v, pl.DataFrame) for v in out.values()):
            raise SpecError(f"{c.where}: a table step returns a frame, or {{table: frame}}")
        for table, df in out.items():
            self._write_table(ctx, c, table, df)

    def _write_table(self, ctx: StepContext, c: Contract, table: str, df: pl.DataFrame) -> None:
        """A table step's columns: declared ones are stored, others last the run."""
        project = ctx.project
        ent = project.declarations.entities.get(table)
        if ent is None or table not in c.written():
            raise SpecError(f"{c.where}: returns columns of {table!r}, which is not under writes:")
        if ent.key not in df.columns:
            raise SpecError(f"{c.where}: returns {table} without its key column {ent.key!r}")
        if table in c.rows:  # written whole: its stored columns, and the new ones
            if c.columns_read(table) is None:
                have = set(ctx.table(table).columns)
            else:  # read by column: the table's columns, without reading them all
                extra = project._extra.get(table)
                have = {
                    ent.key,
                    WEIGHT,
                    *ent.attrs,
                    *ent.derived,
                    *(link.name for link in project.declarations.one_links(table)),
                }
                have |= {*project._views.get(table, ()), *(extra.columns if extra is not None else ())}
            keep = [col for col in df.columns if col in ent.attrs or col not in have]
        else:
            wanted = c.columns[table]
            missing = sorted(wanted - set(df.columns))
            if missing:
                raise SpecError(
                    f"{c.where}: writes {', '.join(f'{table}.{m}' for m in missing)} but does not return it"
                )
            keep = [col for col in df.columns if col in wanted]
        stored = [col for col in keep if col in ent.attrs or col == "weight"]
        temporary = [col for col in keep if col not in stored]
        if stored:
            project.world.update(table, df.select(ent.key, *stored))
        if temporary:
            project.attach(table, df.select(ent.key, *temporary))


@dataclass
class ShippedStep(PythonStep):
    """`use:` with a step an extension ships: the extension's code, with the settings under with:."""

    @property
    def shipped(self) -> ExtensionStep:
        found = find_step(self.options["use"])
        assert found is not None  # core.decl makes this step only of one it found
        return found

    def function(self, ctx: StepContext) -> Callable:
        return self.shipped.run

    def joins(self) -> bool:
        return self.shipped.join is not None


@dataclass
class MatricesStep(StepDecl):
    """`od_matrices:`, trips summed into matrices by class and period. Its target is the matrices' name."""

    kind: ClassVar[str] = OD_MATRICES

    @property
    def label(self) -> str:
        return f"{OD_MATRICES}.{self.target}"

    def run(self, ctx: StepContext) -> None:
        project, o = ctx.project, self.options
        where = f"{ctx.package.name}.{self.label}"
        skims = project.world.current_skims()
        if skims is None:
            raise DataError(f"{where}: needs the skims for its zone order; the project has none")
        table = o["from"]
        if table not in project.declarations.entities:
            raise SpecError(f"{where}: from: {table!r} is not a declared table")
        key = project.declarations.entities[table].key
        modes = None
        if o.get("mode"):
            model = o["mode"]
            if model not in project.log.models:
                raise DataError(f"{where}: mode model {model!r} has no choices in the log; run it before this step")
            df = project.log.choices(model).filter(pl.col("run") == project.run_id)  # its partition alone
            if not df.height:
                raise DataError(f"{where}: mode model {model!r} made no choices")
            modes = project.log.labelled(df).select("key", pl.col("label").alias("mode"), "weight")
        large = skims.large_at if isinstance(skims, TwoZoneSkims) else None  # two zone levels: sum to the large zones
        raw = sum_trips(
            where,
            self.target,
            ctx.table(table),
            key,
            o,
            modes,
            np.asarray(skims.zone_ids),
            whole=None if large is None else (np.asarray(skims.whole.zone_ids), large),
        )
        raw = project.team.sum(f"{OD_SUM}{self.target}", raw)  # every block's households
        project.keep_matrices(self, raw)


def _specs(model: Any) -> list:
    """The specs a loaded model is made of."""
    if hasattr(model, "specs"):
        return model.specs()
    return [model.spec if isinstance(model, EntityChoice) else model]


def _resolved(paths: list) -> list[Path]:
    return list(dict.fromkeys(Path(p).resolve() for p in paths if p))


def _entity_start(before) -> tuple[np.ndarray, np.ndarray] | None:
    """A choice among entities in a loop starts from the prices its iteration before found (alternative keys and
    prices), so a later iteration needs few rounds; None in the first iteration and outside a loop."""
    cap = None if before is None else before.capacity
    if cap is None or before.alt_ids is None or len(before.alt_ids) != len(cap.constants):
        return None
    return np.asarray(before.alt_ids, np.int64), np.asarray(cap.constants, float)
