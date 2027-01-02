"""The types of step a package lists, one class each: what a step is, reads from disk and does.

    ModelStep     a spec whose choices are drawn and logged, by itself or through an extension's kind
    PythonStep    python: a function of the package
    ShippedStep   use: a step an extension ships (core.packages.extensions ExtensionStep); runs as a python step
    MatricesStep  od_matrices: trips summed into origin-destination matrices

core.steps.package_files reads a package's files and makes them. `StepDecl`, their base, holds what every step has (its
package, its target, its settings, and the file and line that hold them) and lists the questions each type answers:

    files, constants                      what it is made of, for a resume and `choicegraph status` to compare
    contract, adds                        the tables, columns, links, measures and skims it names
    before, describe, check_settings      its box, its edges and its problems in the graph (core.check.graph)
    meets, in_blocks, alone,              its part in a run in blocks (core.parallel.blocks)
    joins, sum_blocks, join_blocks
    run                                   do it

A new type of step is a class here and its keys in core.steps.package_files (those of od_matrices: in
core.tables.matrices).
Code elsewhere may pick out the model steps (`PackageDecl.models`), but asks a step its questions and never what type it
is.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np
import polars as pl

from ... import group_values
from ..._closest_name import near
from ...compact_columns import WEIGHT
from ...data import key_text
from ...errors import DataError, SpecError
from ...no_alternative import NoAlternative
from ...spec import ChoiceModel
from ...spec_expressions import SKIM_NS, Ref
from ...spec_files import coefficients_of, files_of_spec, with_named_specs
from ...two_zone_skims import TwoZoneSkims
from ...yaml_lines import at_file
from ..choices import choice_rounds, entity_choice, expected_shadow_prices
from ..choices.choice import ChoiceResult, choosing
from ..choices.chunks import chunked, gated
from ..choices.entity_choice import EntityChoice
from ..choices.entity_shadow_prices import Solve
from ..choices.models import (
    ExtensionModel,
    compile_any,
    constants_of,
    load_model,
    overlay_coefficients,
    overlay_constants,
    specs_of,
)
from ..choices.reasons import logging_reasons
from ..choices.skip_households import skipping
from ..packages.block_phases import COMBINE, ONCE, InBlocks, Meets
from ..packages.declarations import Declarations, StepDecl
from ..packages.extensions import ExtensionStep, ask, find_kind, find_step
from ..packages.reads_and_writes import LOG, Contract, parse
from ..packages.step_dependencies import lacking, measure_id, read_by, stored, table_id
from ..tables import table_formulas as cexpr
from ..tables.matrices import OD_MATRICES, OdMatrices, each_trip, sum_trips
from ..world.choice_log import choice_column
from ..world.links import partitioned_entities
from .block_processes import OD_SUM
from .step_checks import BAD_SPEC, MODELS, SETTINGS, Code, read_code, steps_named

# the way out for a python step that reads a divided table and changes nothing or writes a whole table
SUMMARY_HINT = (
    " A summary in the package's models/summaries.yaml with `python:` runs once on every household, "
    "in the combine phase (docs/models/summaries.md)."
)

# why a step that every block runs may not write a file or report a number of the pass
ONE_FOR_ALL = (
    "and every block runs it for its own households, so the run would keep one block's or none. Do that in a python "
    "step of its own with `writes: []`, which runs once after the blocks"
)

# why it may not count on from the last key of a table that blocks divide, either
OWN_LAST_KEY = (
    "from the last key (step.world.new_keys), and every process of a run in blocks has a last key of its own, so rows of "
    "two of them would get one key. Make each key from the row it is for: with step.new_keys, or above every key of the "
    "file, as 10**9 + person_id for the household that a person starts"
)

if TYPE_CHECKING:
    from ..choices.models import Models
    from ..project import Project
    from .step_checks import StepChecks
    from .step_context import StepContext


def _divided(c: Contract, partitioned: frozenset[str], given: Iterable[str] = ()) -> tuple[str, str]:
    """Of what a step's Python touches, what blocks divide between them of what it reads, and what it writes that every
    block holds whole. The choice log is divided, as a block logs its own households' choices. given: tables whose rows
    it is handed besides those under reads:."""
    whole = [*(t for t in c.written() if t not in partitioned), *sorted(c.measures)]
    return ", ".join(sorted((c.reads | set(given)) & (partitioned | {LOG}))), ", ".join(whole)


def _made_alike(c: Contract, split: str, partitioned: frozenset[str]) -> frozenset[str]:
    """The tables that blocks divide to which a step's Python, or a model's kind, adds the same rows in every block, as it
    reads none of what they divide (split, of `_divided`)."""
    return frozenset() if split else c.rows & partitioned


def _changed(c: Contract) -> str:
    return ", ".join([*c.written(), *sorted(c.measures)])


def _for_the_run(project: Project, step: StepDecl, python: str) -> str:
    """What the step's Python gives the run as a whole, which one process of several cannot: files, or numbers for the
    row of a pass; '' for neither."""
    code = read_code(project.declarations.packages[step.package], python)
    if code.writes_files:
        return "writes files (step.outputs)"
    return "gives numbers for the pass (step.report)" if code.reports else ""


def _counts_keys(project: Project, step: StepDecl, python: str, partitioned: frozenset[str]) -> str:
    """That the step's Python numbers rows of tables that blocks divide on from the last key; '' when it does not."""
    own = read_code(project.declarations.packages[step.package], python).counts_keys & partitioned
    return f"numbers new rows of {', '.join(sorted(own))} {OWN_LAST_KEY}" if own else ""


def _partial_answer(split: str, whole: str) -> str:
    """Why a block cannot write to a whole table what it works out from divided ones."""
    return (
        f"reads {split} (which blocks divide between them) and writes {whole} (which every block holds whole), so each "
        "block would write its own households' answer." + SUMMARY_HINT
    )


@dataclass
class ModelStep(StepDecl):
    """A step with a spec, the project's own or one for an extension's model. Its target is the spec's path."""

    has_spec: ClassVar[bool] = True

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
        with group_values.reading(self.own):
            return load_model(*self.spec_key, folders=self.folders)

    def spec_files(self) -> list[Path]:
        """Its spec and the specs it names, and those that they name."""
        return with_named_specs(self.target, self.folders)

    def files(self, models: Models) -> list[Path]:
        named = _as_changed(files_of_spec(self.target, self.folders), models)
        return _resolved([*named, *self.own_code(models), *super().files(models)])

    def coefficients(self, models: Models) -> set[Path]:
        return {*super().coefficients(models), *_as_changed(coefficients_of(self.target, self.folders), models)}

    def constants(self, models: Models) -> dict[str, str]:
        """Those of its specs, of the models it reads (logsums:, sample:) and those read in turn, and of its formulas
        (prepare:, filters), and of its Python."""
        model, compiled = models.of(self)
        names = {name for m in (model, *_submodels(compiled)) for name, _ in constants_of(m)}
        have = models.decl.constants
        return {**super().constants(models), **{n: have.digest(n) for n in sorted(names) if n in have}}

    def own_code(self, models: Models) -> list[Path]:
        prepares = [getattr(s, "prepare", None) for s in specs_of(models.of(self)[0])]
        found = [self.module(models, p.python) for p in prepares if p is not None]
        return [*(f for f in found if f is not None), *super().own_code(models)]

    @property
    def title(self) -> str:
        return f"{self.label} then {self.options['then']}" if "then" in self.options else self.label

    def adds(self, decl: Declarations) -> frozenset[str]:
        own = self.of_kind(decl)[0].rows if "kind" in self.options else frozenset()
        return own | (self.contract(decl)[0].rows if "then" in self.options else frozenset())

    def own_options(self, decl: Declarations) -> dict[str, Any]:
        """Its kind's settings, checked and complete: its with:, and how it finds shadow prices (shadow_pricing)."""
        if "kind" not in self.options:
            return super().own_options(decl)
        name, model = self.options["kind"], self.load()
        prices = {"shadow_pricing": self.options["shadow_pricing"]} if "shadow_pricing" in self.options else {}
        try:
            return find_kind(name).settings(model, {**super().own_options(decl), **prices}, decl)
        except SpecError as exc:
            raise SpecError(self.mistake(f"{model.name} (kind {name}): {exc}")) from exc

    def of_kind(self, decl: Declarations, where: str = "") -> tuple[Contract, list[str]]:
        """What its kind says the step touches besides its spec and its choice, and the problems with the names."""
        kind, model, settings = find_kind(self.options["kind"]), self.load(), self.own_options(decl)
        label = f"{where} {self.label}: kind {self.options['kind']}"
        reads, writes = (kind.touches(side, model, settings) for side in ("reads", "writes"))
        return parse(decl, self.package, label, reads, writes)

    def micro_only(self, decl: Declarations) -> str:
        model, column, link = self.load(), self.as_column, self.options.get("link")
        if "kind" in self.options:
            why = find_kind(self.options["kind"]).why_micro(model, self.own_options(decl))
            if why:
                return why
        if (seq := getattr(model, "sequence", None)) is not None:
            seen = "windows the one before filled" if seq.timetable else "choices the one before made"
            return f"sequence: chooses round by round, each round seeing the {seen}"
        if column is not None:
            return f"as: {column[0]} is a column, with one choice for each row"
        return f"link: {link} moves each row to the one zone or row it chose" if link else ""

    def meets(self, decl: Declarations, partitioned: frozenset[str]) -> Meets:
        model, name = self.load(), self.options.get("kind")
        # each process holds the whole of a table with no households (firms), so its choices would be added up N times
        divided = self._chooses(partitioned)[0] in partitioned
        if name:
            kind = find_kind(name)
            said = kind.why_meet(model, self.own_options(decl))
            if said:
                return Meets(said, kind.summed and divided)
        if isinstance(model, EntityChoice) and model.chooser in partitioned:
            if model.shadow_pricing is not None:
                return Meets("capacity")
        elif not name and "shadow_pricing" in self.options:
            return Meets("shadow pricing", summed=divided)  # the expected method adds up every chooser's demand
        return Meets()

    def in_blocks(self, project: Project, partitioned: frozenset[str], loop: bool) -> InBlocks:
        chooser, alternatives = self._chooses(partitioned)
        if alternatives:
            return InBlocks(
                refused=f"has {chooser} choose among {alternatives}, which blocks divide between them, so each block "
                "would offer its own households' only; run the project without --blocks"
            )
        if counts := self._counts_divided(project, partitioned):
            return InBlocks(
                refused=f"{counts}, which blocks divide between them, so each block would count its own only"
            )
        split, whole = self._hook_divided(project, partitioned)
        if split and whole:
            return InBlocks(refused=f"has a then: hook that {_partial_answer(split, whole)}")
        if "then" not in self.options:
            return InBlocks()
        gives = _for_the_run(project, self, self.options["then"])
        wrong = f"{gives}, {ONE_FOR_ALL}" if gives else _counts_keys(project, self, self.options["then"], partitioned)
        return InBlocks(refused=f"has a then: hook that {wrong}" if wrong else "")

    def in_order(self, project: Project, partitioned: frozenset[str]) -> str:
        said = _counts_keys(project, self, self.options["then"], partitioned) if "then" in self.options else ""
        return f"has a then: hook that {said}" if said else ""

    def alone(self, project: Project, partitioned: frozenset[str]) -> str:
        chooser, alternatives = self._chooses(partitioned)
        if alternatives:
            return f"has {chooser} choose among {alternatives}, which each process holds a share of"
        if counts := self._counts_divided(project, partitioned):
            return f"{counts}, which each process holds a share of"
        split, whole = self._hook_divided(project, partitioned)
        if split and whole:
            return (
                f"has a then: hook that reads {split} (a share in each process) and writes {whole} (which every process "
                "holds whole)"
            )
        if "then" not in self.options:
            return ""
        if counts := _counts_keys(project, self, self.options["then"], partitioned):
            return f"has a then: hook that {counts}"
        gives = _for_the_run(project, self, self.options["then"]) if split else ""
        return f"has a then: hook that {gives} and reads {split}, which each process holds a share of" if gives else ""

    def _counts_divided(self, project: Project, partitioned: frozenset[str]) -> str:
        """That choosers every block holds whole (zones) count rows of tables that blocks divide, in prepare:; else ''."""
        decl, found = project.declarations, set()
        for spec in specs_of(self.load()):
            prepare, chooser = getattr(spec, "prepare", None), getattr(spec, "choosers", "")
            if prepare is None or chooser in partitioned or chooser not in decl.entities:
                continue
            for formula in prepare.derived.values():
                found |= {
                    table for table, _ in stored(decl, read_by(decl, chooser, cexpr.parse(formula)))
                } & partitioned
        return f"counts or sums {', '.join(sorted(found))} in its prepare:" if found else ""

    def _chooses(self, partitioned: frozenset[str]) -> tuple[str, str]:
        """Its choosers, and the table of alternatives they choose from when blocks divide it, else ''."""
        model = self.load()
        if isinstance(model, EntityChoice):
            return model.chooser, model.alternatives if model.alternatives in partitioned else ""
        among = getattr(model, "alternatives_from", None)
        return model.choosers, among if isinstance(among, str) and among in partitioned else ""

    def functions(self) -> list[tuple[str, str]]:
        model = self.load()
        chooser = model.chooser if isinstance(model, EntityChoice) else getattr(model, "choosers", "")
        prepare = getattr(getattr(model, "prepare", None), "python", None)
        return [(name, chooser) for name in (prepare, self.options.get("then")) if name]

    def _hook_divided(self, project: Project, partitioned: frozenset[str]) -> tuple[str, str]:
        """_divided of its then: hook, which is also handed what the model's choosers chose; ("", "") without one."""
        if "then" not in self.options:
            return "", ""
        return _divided(project._contract(self), partitioned, [self._chooses(partitioned)[0]])

    def before(self, checks: StepChecks) -> None:
        checks.g.spec_files[checks.sid] = [Path(self.target)]  # describe adds the files the spec names
        if "then" in self.options:
            checks.read_code(self.options["then"])
        super().before(checks)
        if self.as_column is not None:
            checks.made.setdefault("*", set()).add(self.as_column[0])
        if "kind" in self.options:
            checks.says = self._kind_says(checks)
            for table, columns in checks.says.columns.items():
                checks.made.setdefault(table, set()).update(columns)

    def _kind_says(self, checks: StepChecks) -> Contract:
        """What its kind reads and writes besides its spec and its choice. An unknown kind, or a spec that does not
        load, is reported where the step is described."""
        try:
            find_kind(self.options["kind"])
            self.load()
        except BAD_SPEC:
            return Contract(checks.where)
        try:
            says, problems = self.of_kind(checks.decl, checks.where)
        except SpecError as exc:
            kind = f"kind {self.options['kind']}"  # a bad setting's error names it already
            checks.report(f"{checks.where}: {exc}" if kind in str(exc) else f"{checks.where}: {kind}: {exc}")
            return Contract(checks.where)
        checks.report(*problems)
        return says

    def describe(self, checks: StepChecks) -> None:
        g, decl, t, where = checks.g, checks.decl, checks.touched, checks.where
        try:
            model = self.load()
        except BAD_SPEC as exc:
            checks.box("model", self.label, [f"cannot load: {exc}"])
            g.not_loaded.append(self.label)
            checks.report(f"{where}: {exc}")
            return
        g.spec_files[checks.sid] = self.spec_files()
        name = getattr(model, "name", None) or model.spec.name
        checks.made.setdefault(MODELS, set()).add(name)  # for od_matrices mode:
        overlay_coefficients(model, decl.packages.values())
        overlay_constants(model, g.constants)
        try:
            with at_file(self.target):
                compile_any(model)
        except (SpecError, OSError, KeyError, ValueError) as exc:
            checks.report(f"{where} {self.label}: {exc}")
        parts = [model, getattr(model, "spec", None)]
        parts += model.parts() if isinstance(model, ExtensionModel) else []
        checks.note_constants(model)
        g.notes += [n for p in parts for n in getattr(p, "notes", ()) if n not in g.notes]
        for part in parts:
            if isinstance(part, ChoiceModel):
                checks.note_unavailable_coefficients(part)

        spec: ExtensionModel | ChoiceModel
        if isinstance(model, ExtensionModel):
            spec, chooser, alts = model, model.choosers, None
            detail, refs = self._describe_extension(checks, model)
        elif isinstance(model, EntityChoice):
            spec, chooser, alts = model.spec, model.chooser, model.alternatives
            detail, refs = self._describe_entities(checks, model)
        else:
            spec, chooser, alts = model, model.choosers, model.alternatives_from
            detail, refs = self._describe_choice(checks, model)
        t.write("log", [spec.name])
        for used in (chooser, alts):
            if used in decl.entities:  # reading a table's rows
                t.read(used, [decl.entities[used].key])
        if chooser not in decl.entities:
            checks.report(
                f"{where} {spec.name}: chooser {chooser!r} is not a declared entity{near(chooser, decl.entities)}"
            )

        opts, column = self.options, self.as_column
        if "use" in opts:
            detail.insert(1, f"use: {opts['use']}")
            if opts["choosers"] != chooser:
                checks.report(
                    f"{where} {spec.name}: {opts['use']} is chosen by {opts['choosers']}, "
                    f"but the spec has {chooser} choosing"
                )
        if column is not None:
            if taken := _not_for_as(decl, chooser, column[0]):
                checks.report(f"{where} {spec.name}: as: {column[0]} is {taken}; give the choice a name of its own")
            t.write(chooser, [column[0]])
            detail.append("as: " + " = ".join(filter(None, column)))
        if "link" in opts:
            detail.append(f"link: {opts['link']}")
        if "then" in opts:
            detail.append(f"then: {opts['then']}")
        chooses = True
        if "kind" in opts:
            detail.insert(1, f"kind: {opts['kind']}")
            try:
                chooses = find_kind(opts["kind"]).chooses
            except SpecError as exc:
                checks.report(f"{where} {spec.name}: {exc}")
        checks.box("model", spec.name, detail)

        g.edge(table_id(chooser), checks.sid, "chooser", "chooses")
        if alts:
            g.edge(checks.sid, table_id(alts), "alternatives", "from")
        for ref in model.measures if isinstance(model, EntityChoice) else ():
            g.edge(measure_id(ref.measure), checks.sid, "reads", ref.measure.split(".")[-1])
        if any(r.ns in SKIM_NS for r in refs):
            g.draw_skims(checks.sid)
        if column is not None:
            g.edge(checks.sid, table_id(chooser), "writes", column[0], dashed=True)
        if checks.says is not None:
            if not chooses:
                detail[0] = f"works out {chooser} columns; nothing is chosen"
                t.writes.discard(("log", spec.name))
            checks.touch(checks.says)
            detail += [f"writes {names}" for names in checks.draw_writes(checks.says)]
        if "link" in opts:
            link = decl.link(chooser, opts["link"])
            if link is None:
                checks.report(f"{where} {spec.name}: link {opts['link']!r} is not declared on {chooser}")
            else:
                if link.target != alts:
                    checks.report(
                        f"{where} {spec.name}: link {link.name} goes {link.source} → {link.target}, "
                        f"but the model has {chooser} choosing {alts}"
                    )
                g.edge(checks.sid, table_id(link.source), "writes", link.name, dashed=True)
                t.write(link.source, [link.name])
        if "then" in opts:
            c = checks.draw_names()
            if c.reads:
                detail.append(f"then {opts['then']} reads " + ", ".join(sorted(c.reads)))

    def check_settings(self, checks: StepChecks) -> list[str]:
        """The columns that its kind reads because a setting names them are declared, or made by a step or the model's
        prepare:. The others the kind looks for itself, and may do without."""
        read = {} if checks.says is None else checks.says.read_columns
        return [
            f"with: names {table}.{column}, which {table} does not declare and no step makes"
            for table, columns in sorted(read.items())
            for column in sorted((columns & checks.named) - checks.known(table))
        ]

    def _describe_extension(self, checks: StepChecks, model: ExtensionModel) -> tuple[list[str], set[Ref]]:
        """A spec an extension reads, run through one of its kinds: the lines of its box, and what its specs name."""
        where, chooser, tables = checks.where, model.choosers, checks.decl.entities
        columns = checks.known(chooser) if chooser in tables else None
        try:
            detail, found, wanted = ask(
                f"check() of its type of spec, {type(model).__name__},",
                model.check,
                columns,
                tables[chooser].key if chooser in tables else None,
            )
        except SpecError as exc:
            detail, found, wanted = [], [str(exc)], set()
        checks.report(*[f"{where} {model.name}: {p}" for p in found])
        if "kind" not in self.options:
            checks.report(f"{where} {model.name}: this type of spec is run by a model kind; name one with kind:")
        filled = model.filled_by_kind()  # the kind fills these in before the model runs
        checks.touched.read(chooser, wanted - filled)
        checks.own[chooser] = set(filled)
        for part in model.parts():  # a member model may read what the kind fills
            checks.check_refs(where, part, part.requires())
        checks.own.clear()
        return detail, set().union(*(m.requires() for m in model.parts()))

    def _describe_entities(self, checks: StepChecks, model: EntityChoice) -> tuple[list[str], set[Ref]]:
        """A choice among the rows of a table."""
        where, spec, chooser, alts = checks.where, model.spec, model.chooser, model.alternatives
        detail = [
            f"{chooser}{f'[{model.chooser_filter}]' if model.chooser_filter else ''} choose "
            f"{alts}{f'[{model.alt_filter}]' if model.alt_filter else ''}"
        ]
        if model.shadow_pricing:
            c = model.shadow_pricing
            detail.append(f"shadow_pricing: {c.supply}" + (f" for {c.demand}" if c.demand else "") + f", {c.balance}")
        reads = model.reads()
        if alts not in checks.decl.entities:
            checks.report(
                f"{where} {spec.name}: alternatives {alts!r} is not a declared entity{near(alts, checks.decl.entities)}"
            )
        else:
            checks.check_attrs(spec.name, alts, reads["alternatives"], "alternatives")
        if chooser in checks.decl.entities:
            checks.check_attrs(spec.name, chooser, reads["chooser"], "chooser")
        for entity, keep in ((chooser, model.chooser_filter), (alts, model.alt_filter)):
            if keep is not None and entity in checks.decl.entities:
                checks.check_filter(spec.name, entity, keep)
        for ref in model.measures:
            if ref.measure not in checks.decl.measures:
                checks.report(f"{where} {spec.name}: reads {ref.measure}, which no loaded package publishes")
            elif ref.measure not in checks.pkg.reads:
                checks.report(f"{where} {spec.name}: reads {ref.measure}; list it under reads: in the step's settings")
        checks.touched.read("measures", [ref.measure for ref in model.measures])
        refs = spec.requires()
        checks.touched.read("skims", [r.skim for r in refs if r.ns in SKIM_NS])
        return detail, refs

    def _describe_choice(self, checks: StepChecks, model: ChoiceModel) -> tuple[list[str], set[Ref]]:
        """A choice among named alternatives, or the rows of an alternatives table."""
        t, chooser, alts = checks.touched, model.choosers, model.alternatives_from
        names = [a.name for a in model.alternatives]
        shown = ", ".join(names[:4]) + (f" +{len(names) - 4}" if len(names) > 4 else "")
        detail = [f"{chooser} choose " + (alts if alts else f"{shown}") + f" ({model.kind.replace('_', ' ')})"]
        refs = model.requires()
        uses = sorted({r.ns for r in refs} - {"chooser", "p"})
        if uses:
            detail.append("reads " + ", ".join(uses))
        own: set[str] = set()  # columns the model's prepare: makes for itself
        prepared: set[tuple[str, str]] = set()  # what prepare: reads
        prep = model.prepare
        if prep is not None:
            own = checks.own[chooser] = set(prep.columns)
            shown_own = [c for c in prep.columns if not prep.lookup or c not in prep.lookup.columns]
            if shown_own:
                detail.append("prepares " + ", ".join(shown_own))
            if prep.lookup:
                detail.append(f"draws from {Path(prep.lookup.table).name} by " + ", ".join(prep.lookup.keys))
            prepared = checks.check_prepare(model)
        checks.check_logsums(checks.where, model, detail)
        checks.check_benefits(model)
        checks.check_sample(model, detail)
        if model.sequence is not None:
            self._describe_rounds(checks, model, detail)
        checks.check_refs(checks.where, model, refs)
        t.reads = {r for r in t.reads if r[0] != chooser or r[1] not in own} | prepared
        return detail, refs

    def _describe_rounds(self, checks: StepChecks, model: ChoiceModel, detail: list[str]) -> None:
        """sequence: the rounds fill <carry>_previous on the choosers, and may fill time windows."""
        t, decl, where = checks.touched, checks.decl, checks.where
        chooser, alts, seq = model.choosers, model.alternatives_from, model.sequence
        assert seq is not None
        checks.own[chooser] = checks.own.get(chooser, set()) | set(seq.previous_columns)
        detail.append(
            f"in rounds by {seq.rounds}, filling {seq.timetable} windows"
            if seq.timetable
            else f"in rounds by {seq.rounds}, each seeing the rounds before"
        )
        if seq.inside:
            detail.append(f"inside the {seq.timetable}'s {seq.inside[0]}..{seq.inside[1]}")
        if seq.keep:  # later steps read the kept times
            checks.made.setdefault(chooser, set()).update(seq.keep)
            detail.append("keeps " + ", ".join(seq.keep))
            t.write(chooser, seq.keep)
        checks.note_unkept_schedule(model)
        columns = checks.known(chooser) if chooser in decl.entities else None
        named = [c for c in dict.fromkeys((seq.rounds, seq.previous_by, seq.timetable)) if c is not None]
        for col in named:
            if columns is not None and col not in columns and col != seq.timetable:  # a timetable is checked below
                checks.report(f"{where} {model.name}: sequence reads {chooser}.{col}, which {chooser} does not declare")
        t.read(chooser, named)
        if alts in decl.entities:  # the alternatives' windows, what the next round sees and what is kept
            t.read(alts, {*(("start", "end") if seq.timetable else ()), *seq.carry, *seq.keep})
        if seq.timetable:
            link = decl.link(chooser, seq.timetable)
            if link is not None and seq.inside and link.target in decl.entities:
                t.read(link.target, seq.inside)  # the owner's own span
            if link is None:
                checks.report(
                    f"{where} {model.name}: sequence.timetable {seq.timetable!r} is not a link from {chooser}"
                )
            elif not seq.inside:  # the windows, which every such model reads and fills
                t.read("timetable", [link.target])
                t.write("timetable", [link.target])

    def run(self, ctx: StepContext) -> ChoiceResult | None:
        """Choose, log the choices, and do with them what as:, link: and then: say."""
        project = ctx.project
        hook: Contract | None = None  # what the then: hook may touch, once it runs
        with (
            chunked(project._step_chunk_mb(self)),  # a step's own budget wins
            gated(f"{ctx.package.name}.{self.label}"),  # and its kind binds models through the chunker only
            choosing(project.decl.method),
            logging_reasons(project._reasons_scope(self)),
            skipping(project._skip if project._skip.limit.on else None),
        ):
            try:
                result = self._choose(ctx)
                if result is not None:
                    self._keep(ctx, result)
                    if "then" in self.options:
                        hook = project._contract(self)
                        divided = partitioned_entities(project.declarations)
                        with project._made_alike(_made_alike(hook, self._hook_divided(project, divided)[0], divided)):
                            given = ctx.package.function(self.options["then"])(replace(ctx, contract=hook), result)
                        _gives_nothing(given, hook.where, f"then: {self.options['then']}")
            except NoAlternative as exc:
                raise project._explain_stop(exc, self._out_of_reach(project, exc)) from None
            except (DataError, pl.exceptions.ColumnNotFoundError) as exc:
                if hook is not None:
                    raise _not_under_reads(project, hook, exc) from exc
                raise project._step_reads.left_out(self, exc) from exc
            finally:
                project._skip.flush()
            project._skip.remove()  # the households this step skipped leave every table
            return result

    def _out_of_reach(self, project: Project, exc: NoAlternative) -> str | None:
        """Why the run stops at choosers that skip_failed_households or allow_zero_probs would let it go on without:
        neither reaches into a model whose logsum the step's reads."""
        model, compiled = project._compiled(self)
        behind = [m.name for m in _submodels(compiled)]
        said = ["skip_failed_households"] if project._skip.limit.on else []
        said += ["allow_zero_probs"] if getattr(model, "allow_zero_probs", False) else []
        if exc.model == model.name or exc.model not in behind or not said:
            return None
        return (
            f"{' and '.join(said)} {'do' if len(said) > 1 else 'does'} not reach into the model behind "
            f"logsum.{exc.model}, which {model.name} reads, so the run stops"
        )

    def _choose(self, ctx: StepContext) -> ChoiceResult | None:
        """What the model chose; None when its kind wrote columns and chose nothing."""
        project = ctx.project
        model, compiled = project._compiled(self)
        if "kind" in self.options:  # an extension's model kind runs the project's spec
            self.own_options(project.declarations)  # a bad setting stops the step here, whatever the kind reads
            with project._made_alike(self._kind_alike(project.declarations, model)):
                return find_kind(self.options["kind"]).run(ctx, model, compiled)
        if isinstance(model, ExtensionModel):
            raise SpecError(f"{model.name}: {self.target} is run by a model kind; name one with kind: in the step")
        if isinstance(model, EntityChoice):
            return entity_choice.choose(ctx, model, compiled)
        if "shadow_pricing" in self.options:
            if model.alternatives_from is None or model.sequence is not None:
                raise SpecError(f"{model.name}: shadow_pricing: is for a destination model (alternatives_from: zones)")
            return expected_shadow_prices.solve(ctx, model, compiled, Solve.of_step(self.options, model.name))
        chooser = model.choosers
        if chooser not in project.declarations.entities:
            raise SpecError(f"{model.name}: chooser {chooser!r} is not a declared entity")
        if model.sequence is not None:
            return choice_rounds.choose(ctx, model, compiled)
        return ctx.run(model, compiled)

    def _kind_alike(self, decl: Declarations, model: Any) -> frozenset[str]:
        """The tables that blocks divide to which its kind adds the same rows in every block: the choosers (firms) are a
        table that each block holds whole, and it reads none that they divide."""
        partitioned = partitioned_entities(decl)
        if (model.chooser if isinstance(model, EntityChoice) else model.choosers) in partitioned:
            return frozenset()
        says = self.of_kind(decl)[0]
        return _made_alike(says, _divided(says, partitioned)[0], partitioned)

    def _keep(self, ctx: StepContext, result: ChoiceResult) -> None:
        """Log what was chosen, then as: and link:."""
        project = ctx.project
        ctx.record(result)
        project.results[result.model] = result.summary()
        if self.as_column is not None:
            self._keep_column(ctx, result, *self.as_column)
        if "link" in self.options:
            self._move(ctx, result)

    def _keep_column(self, ctx: StepContext, result: ChoiceResult, column: str, label: str | None) -> None:
        """as: makes the choice a column of its choosers."""
        project = ctx.project
        if label is not None and label not in (result.labels or []):
            raise SpecError(f"{result.model}: 'as: {{{column}: {label}}}' names an option the model does not have")
        e = project.declarations.entities[result.chooser]
        v = choice_column(result.keys, result.options, result.labels, column)  # from the result, not the log
        if label is not None:  # as: {relocating: move} -> True / False
            v = v.with_columns(pl.col(column) == (int(label) if v[column].dtype.is_integer() else label))
        v = v.rename({"key": e.key})
        if column in e.attrs:  # a declared column is stored, so formulas over it see it
            project.world.update(result.chooser, v)
            if label is not None:  # as in a column that is not declared: no for whom the model did not choose
                project.world._no_for_blanks(result.chooser, column)
        else:
            project._held.attach_choice(result.chooser, column, v, result.model, label, project._keys)

    def _move(self, ctx: StepContext, result: ChoiceResult) -> None:
        """link: moves each chooser to the entity it chose."""
        project = ctx.project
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


def _columns_now(project: Project, entity: str) -> set[str]:
    """The columns the entity's table has as the run stands, besides its key and its weight."""
    e = project.declarations.entities[entity]
    links = (link.name for link in project.declarations.one_links(entity))
    return {*e.attrs, *e.derived, *links, *project._held.columns(entity)}


def _not_under_reads(project: Project, c: Contract, exc: Exception) -> Exception:
    """A python step or hook that reads a table by column (reads: [persons.age]) is given those columns, the links and
    no others. When it then lacks one, say so, naming the step, the table and the column, instead of a bare missing
    column: name it under reads:, or read the table whole."""
    not_given = {}
    for entity, named in c.read_columns.items():
        links = {link.name for link in project.declarations.one_links(entity)}
        not_given[entity] = sorted(_columns_now(project, entity) - named - links)
    lost = lacking(exc, not_given)
    if not lost:
        return exc
    tables = [name.partition(".")[0] for name in lost]
    names = ", ".join(f"{table}.{n}" for table in tables for n in sorted(c.read_columns[table]))
    column = " or ".join(lost)
    return DataError(
        f"{c.where}: {column} is a column the step is not given, because reads: names {names} and not {column}; "
        f"add {column} to reads:, or read {' or '.join(tables)} whole ({exc})"
    )


@dataclass
class PythonStep(StepDecl):
    """`python:`, a function of the package: a table step when its first argument names a table it reads, otherwise
    it gets the step. Its target is module.function."""

    writes_skims: ClassVar[bool] = True

    def files(self, models: Models) -> list[Path]:
        return _resolved([*self.own_code(models), *super().files(models)])

    def own_code(self, models: Models) -> list[Path]:
        own = self.module(models, self.target)
        return [*([] if own is None else [own]), *super().own_code(models)]

    def adds(self, decl: Declarations) -> frozenset[str]:
        return self.contract(decl)[0].rows

    def before(self, checks: StepChecks) -> None:
        checks.read_code(self.target)
        super().before(checks)

    def describe(self, checks: StepChecks) -> None:
        code = checks.code
        detail = [self.options.get("description") or code.doc or "python step"]
        checks.box("python", self.label, detail)
        c = checks.draw_names()
        if code.params and code.params[0] in checks.decl.entities:  # a table step
            for p in code.params:
                if p not in c.reads:
                    checks.report(
                        f"{c.where}: its code reads {p}, an argument of the table step, which is not under reads:"
                    )
        if c.reads:
            detail.append("reads " + ", ".join(sorted(c.reads)))
        declared = self.options.get("skims") or []
        checks.touched.read("skims", declared)
        if code.world_skims:
            checks.report(
                f"{checks.where} {self.label}: reads skims through the world; name them under skims: "
                f"in the step's settings and read them through step.skims"
            )
        for name in dict.fromkeys(code.skims):
            if name not in declared:
                checks.report(
                    f"{checks.where} {self.label}: reads skim {name!r}, which is not under skims: in the step's settings"
                )
        if declared:
            detail.append("skims " + ", ".join(declared))
            checks.g.draw_skims(checks.sid, ", ".join(declared))

    def in_blocks(self, project: Project, partitioned: frozenset[str], loop: bool) -> InBlocks:
        c = project._contract(self)
        split, whole = _divided(c, partitioned)
        if c.skims:
            if not loop:
                return InBlocks(refused="writes skims, which a block cannot do; run the project without --blocks")
            if c.changes:
                return InBlocks(
                    refused=f"writes skims and also {', '.join(c.written() + sorted(c.measures))}, "
                    "which one process cannot do for the blocks; run the project without --blocks"
                )
            if split:
                return InBlocks(
                    refused=f"writes skims and reads {split}, which blocks divide between "
                    "them, so it would see one block's households only"
                )
            return InBlocks(ONCE, "runs once a pass, after the blocks, on the whole region's matrices")
        if not c.changes:
            whole_log = split == LOG and not loop  # what the combine phase holds, and a pass's last process does not
            if split and not whole_log:
                return InBlocks(
                    refused=f"changes nothing in the world and reads {split}, "
                    "which blocks divide between them, so it would see one block's households only." + SUMMARY_HINT
                )
            if loop:
                return InBlocks(ONCE, "runs once a pass, after the blocks")
            return InBlocks(COMBINE, "runs once, after every block")
        if whole and split:
            return InBlocks(refused=_partial_answer(split, whole))
        if gives := _for_the_run(project, self, self.target):
            return InBlocks(refused=f"{gives} and changes {_changed(c)}, {ONE_FOR_ALL}")
        return InBlocks(refused=_counts_keys(project, self, self.target, partitioned))

    def in_order(self, project: Project, partitioned: frozenset[str]) -> str:
        return _counts_keys(project, self, self.target, partitioned)

    def alone(self, project: Project, partitioned: frozenset[str]) -> str:
        c = project._contract(self)
        split, whole = _divided(c, partitioned)
        if c.skims:
            return "writes skims"
        if split and not c.changes:
            return f"changes nothing in the world and reads {split}, which each process holds a share of"
        if split and whole:
            return f"reads {split} (a share in each process) and writes {whole} (which every process holds whole)"
        if counts := _counts_keys(project, self, self.target, partitioned):
            return counts
        gives = _for_the_run(project, self, self.target) if split else ""
        return f"{gives} and reads {split}, which each process holds a share of" if gives else ""

    def functions(self) -> list[tuple[str, str]]:
        return [(self.target, "")]

    def function(self, ctx: StepContext) -> Callable:
        return ctx.package.function(self.target)

    def run(self, ctx: StepContext) -> None:
        c = ctx.project._contract(self)
        ctx, divided = replace(ctx, contract=c), partitioned_entities(ctx.project.declarations)
        try:
            if ctx.team.alone or not self._runs_once(c):
                with ctx.project._made_alike(_made_alike(c, _divided(c, divided)[0], divided)):
                    self.call(ctx)
            else:
                ctx.team.once(f"step {ctx.package.name}.{self.label}", lambda: self.call(ctx))
        except (DataError, pl.exceptions.ColumnNotFoundError) as exc:
            raise _not_under_reads(ctx.project, c, exc) from exc

    def _runs_once(self, c: Contract) -> bool:
        """Whether the step runs once for the whole region: one that writes skims (a loop's road assignment, which takes
        the whole region's matrices), or that changes nothing in the world (it writes a file, such as the trip
        matrices). Any other runs on the households of each process, and so does one whose files the combine phase
        joins. core.parallel.block_plan.make_plan has refused every step a block cannot run."""
        return not self.joins() and (bool(c.skims) or not c.changes)

    def call(self, ctx: StepContext) -> None:
        """Call the function, and write the columns a table step returns."""
        c, tables = ctx.contract, ctx.project.declarations.entities
        assert c is not None
        fn = self.function(ctx)
        params = list(inspect.signature(fn).parameters)
        if not params or params[0] not in tables or params[0] not in c.reads:
            _gives_nothing(fn(ctx), c.where, f"{self.target}, which takes the step,")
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
        """A table step's columns: declared ones are stored, others last the run. A link it names under writes: is set."""
        project = ctx.project
        ent = project.declarations.entities.get(table)
        if ent is None or table not in c.written():
            raise SpecError(f"{c.where}: returns columns of {table!r}, which is not under writes:")
        if ent.key not in df.columns:
            raise SpecError(f"{c.where}: returns {table} without its key column {ent.key!r}")
        links = self._links_given(ctx, c, table, df)
        if table in c.rows:  # written whole: its stored columns, and the new ones
            if c.columns_read(table) is None:
                have = set(ctx.table(table).columns)
            else:  # read by column: the table's columns, without reading them all
                have = _columns_now(project, table) | {ent.key, WEIGHT}
            keep = [col for col in df.columns if col in ent.attrs or col not in have]
        else:
            wanted = c.columns.get(table, frozenset())
            missing = sorted((wanted | links.keys()) - set(df.columns))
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
        for name, link in links.items():
            some = df[name].is_not_null()
            project.world.link(link, df[ent.key].filter(some), df[name].filter(some))
            project.world.unlink(link, df[ent.key].filter(~some))

    def _links_given(self, ctx: StepContext, c: Contract, table: str, df: pl.DataFrame) -> dict[str, str]:
        """The links of the table that writes: names, by the name of the column, with their ids. A link that is not
        named keeps what it was, so one that the frame changes is refused."""
        decl = ctx.project.declarations
        named = {k.name: k.id for k in decl.links.values() if k.source == table and k.id in c.links}
        if many := [link for link in named.values() if decl.links[link].many]:
            raise SpecError(
                f"{c.where}: writes {many[0]}, a link to many rows, which a table step cannot return; "
                "take step as the argument and use step.world.link"
            )
        others = [k.name for k in decl.one_links(table) if k.name not in named and k.name in df.columns]
        if others:
            key = decl.entities[table].key
            now = ctx.project.world.snapshot().columns(table, set()).select(key, *others)
            was = df.select(pl.col(key).cast(pl.Int64)).join(now, on=key, how="left", maintain_order="left")
            for name in others:
                if not was[name].equals(df[name].cast(pl.Int64, strict=False)):
                    raise SpecError(
                        f"{c.where}: returns {table} with a changed link {name}; name {table}.{name} under "
                        "writes: to set it"
                    )
        return named


def models_run(models: Models, step: StepDecl) -> list[ModelStep]:
    """The steps whose models this one's own code runs, in a step.sandbox() or as step.other_step(): those that it names
    there, itself or through its with:, or all of them where it does not say which."""
    packages = models.declarations.packages
    if isinstance(step, ShippedStep):
        code = Code(runs_models=step.shipped.runs_models, model_names={SETTINGS})
    else:
        function = step.target if isinstance(step, PythonStep) else step.options.get("then")
        code = read_code(packages[step.package], function) if function else Code()
    if not code.runs_models:
        return []
    # a model may go by another name than its step's, as in Project._step
    names = [
        (s, {s.label, f"{s.package}.{s.label}", models.of(s)[0].name}) for p in packages.values() for s in p.models
    ]
    return steps_named(code.model_names, step.options.get("with"), names)


@dataclass
class ShippedStep(PythonStep):
    """`use:` with a step an extension ships: the extension's code, with the settings under with:."""

    @property
    def shipped(self) -> ExtensionStep:
        found = find_step(self.options["use"])
        assert found is not None  # core.steps.package_files makes this step only of one it found
        return found

    def before(self, checks: StepChecks) -> None:
        StepDecl.before(self, checks)  # what it reads and writes comes from its settings, not from its code
        checks.code.runs_models = self.shipped.runs_models

    def contract(self, decl: Declarations, where: str = "") -> tuple[Contract, list[str]]:
        found, problems = super().contract(decl, where)
        return found, [self.mistake(p) for p in problems]  # a name that does not fit is one of its settings

    def check_settings(self, checks: StepChecks) -> list[str]:
        check = self.shipped.check
        if check is None:
            return []
        try:
            return ask(self._its("check"), check, self.options["with"], checks.decl, checks.known)
        except SpecError as exc:
            return [str(exc)]

    def functions(self) -> list[tuple[str, str]]:
        return []  # the extension's own

    def _its(self, hook: str) -> str:
        return f"{hook}() of the step {self.options['use']}"

    def function(self, ctx: StepContext) -> Callable:
        return self.shipped.run

    def micro_only(self, decl: Declarations) -> str:
        return self.shipped.micro

    def meets(self, decl: Declarations, partitioned: frozenset[str]) -> Meets:
        shipped = self.shipped
        why = None if shipped.meets is None else ask(self._its("meets"), shipped.meets, self.options["with"])
        return Meets(why, shipped.summed) if why else Meets()

    def in_blocks(self, project: Project, partitioned: frozenset[str], loop: bool) -> InBlocks:
        if self.joins():
            return InBlocks(why="each block writes its own households' files and the combine phase puts them together")
        return super().in_blocks(project, partitioned, loop)

    def joins(self) -> bool:
        return self.shipped.join is not None

    def join_blocks(self, saves: list[Path], folder: Path, partitioned: frozenset[str]) -> None:
        if self.shipped.join is not None:
            self.shipped.join(self.options["with"], saves, folder, partitioned, self.package)


@dataclass
class MatricesStep(StepDecl):
    """`od_matrices:`, trips summed into matrices by class and period. Its target is the matrices' name."""

    @property
    def label(self) -> str:
        return f"{OD_MATRICES}.{self.target}"

    def in_blocks(self, project: Project, partitioned: frozenset[str], loop: bool) -> InBlocks:
        return InBlocks(
            why=f"its trips are added up over the blocks {'once a pass' if loop else 'in the combine phase'}"
        )

    def sum_blocks(self, project: Project, saves: list[Path]) -> None:
        shares = [OdMatrices.load(p / "sums" / f"{self.target}.npz") for p in saves]
        self._keep(project, shares[0].added(shares[1:]))

    def _keep(self, project: Project, raw: OdMatrices) -> None:
        """Hand the project the matrices, once every household's trips are added up: scaled by the share of households
        sampled, so that they hold everyone's trips."""
        rate = self._rate(project)
        project._keep_matrices(self.target, raw if rate == 1.0 else raw.scaled(1 / rate))

    def _rate(self, project: Project) -> float:
        return project.sample_rate(self.options["from"]) if self.options["expand"] else 1.0

    def describe(self, checks: StepChecks) -> None:
        decl, t, o = checks.decl, checks.touched, self.options
        where, table, legs = f"{checks.where} {self.label}", o["from"], o["legs"]
        periods = [p for _, _, p in legs if p]
        detail = [
            o.get("description") or f"sums {table} into origin-destination matrices by class and period",
            "classes " + ", ".join(o["classes"]),
        ]
        if o.get("mode"):
            detail.append(f"modes from {o['mode']}")
        elif o.get("mode_column"):
            detail.append(f"modes from {table}.{o['mode_column']}")
        if o["by"]:
            detail.append("split by " + ", ".join(o["by"]))
        checks.box("python", self.label, detail)
        t.write(OD_MATRICES, [self.target])
        if o.get("mode"):
            t.read("log", [o["mode"]])
        if table not in decl.entities:
            checks.report(f"{where}: from: {table!r} is not a declared table")
            return
        checks.g.edge(table_id(table), checks.sid, "uses", "reads")
        named = [o.get("mode_column"), o.get("weight"), *(c.get("where") for c in o["classes"].values())]
        cols = list(dict.fromkeys([legs[0][0], legs[0][1], *periods, *filter(None, named)]))
        t.read(table, [decl.entities[table].key, *cols])
        checks.check_columns(where, table, cols)
        checks.check_split(where, table, o["by"])
        if o.get("mode") and o["mode"] not in checks.made.get(MODELS, set()):
            checks.report(f"{where}: mode: {o['mode']!r} is not a model that runs before it")
        have = self._modes(decl)
        for name, c in o["classes"].items():
            for mode in [m for m in c["modes"] if have and m not in have]:  # its matrix would stay empty
                checks.report(f"{where}: class {name}: modes: {mode!r} is not a mode of {table}{near(mode, have)}")

    def _modes(self, decl: Declarations) -> list[str]:
        """The modes its rows can have; empty when they are not known."""
        o = self.options
        if o.get("mode_column"):
            return [key_text(m) for m in decl.labels_of(o["from"], o["mode_column"]) or ()]
        for step in (s for p in decl.packages.values() for s in p.models if o.get("mode")):
            try:
                model = step.load()
            except BAD_SPEC:
                continue
            if isinstance(model, ChoiceModel) and model.name == o["mode"] and not model.alternatives_from:
                return [key_text(m) for m in model.alternative_names]
        return []

    def run(self, ctx: StepContext) -> None:
        project = ctx.project
        rows, key, modes, zones, whole = self._table(ctx, ())
        if project._team.rank and self.options["from"] not in partitioned_entities(project.declarations):
            rows = rows.clear()  # every process holds the whole table: the first one counts its trips
        raw = sum_trips(f"{ctx.package.name}.{self.label}", self.target, rows, key, self.options, modes, zones, whole)
        raw = project._team.sum(f"{OD_SUM}{self.target}", raw)  # every block's households
        self._keep(project, raw)

    def trips(self, ctx: StepContext, period: str, paths: Collection[str]) -> dict[str, pl.DataFrame]:
        """The trips of one period that it sums in a saved run, one by one: class -> `cell`, `trips` (as in the matrix, for
        everyone) and these columns and link paths of the table."""
        rows, key, modes, zones, whole = self._table(ctx, paths, self.needs(ctx.declarations, paths))
        where, keep = f"{ctx.package.name}.{self.label}", list(paths)
        each = each_trip(where, rows, key, self.options, modes, zones, whole, period, keep)
        return {cls: of.with_columns(pl.col("trips") / self._rate(ctx.project)) for cls, of in each.items()}

    def needs(self, decl: Declarations, paths: Collection[str]) -> dict[str, set[str]]:
        """The columns that `trips` reads, by table: those that it names, and what by: and these paths lead to."""
        o = self.options
        table = o["from"]
        named = [o.get("mode_column"), o.get("weight"), *(c.get("where") for c in o["classes"].values())]
        out = {table: {c for c in [*named, *(c for leg in o["legs"] for c in leg)] if c}}
        for path in [*o["by"].values(), *paths]:
            *links, last = path.split(".")
            at = table
            for name in links:
                link = decl.link(at, name)
                assert link is not None  # check_split read by:, and the paths of others are made of links
                at = link.target
                out.setdefault(at, set())
            out[at].add(last)
        return out

    def _table(self, ctx: StepContext, more: Collection[str], needs: dict[str, set[str]] | None = None) -> tuple:
        """What it sums: the rows of its table, with the columns and paths of by: and `more`, their key, the choices of its mode model,
        and the zones (see sum_trips). needs: the only columns to read, by table."""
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
            if model in project.log.models:
                df = project.log.choices(model, run=project.run_id, columns=["model", "key", "option", "weight"])
                modes = project.log.labelled(df).select("key", pl.col("label").alias("mode"), "weight")
            elif project._team.alone:
                raise DataError(f"{where}: mode model {model!r} has no choices in the log; run it before this step")
            else:  # nobody in this block had it to make; the others may have some
                modes = pl.DataFrame(schema={"key": pl.Int64, "mode": pl.String, "weight": pl.Float64})
            if not modes.height and project._team.alone:
                raise DataError(f"{where}: mode model {model!r} made no choices")
        large = skims.large_at if isinstance(skims, TwoZoneSkims) else None  # two zone levels: sum to the large zones

        def read(name: str) -> pl.DataFrame:
            return ctx.table(name) if needs is None else project.view(name, columns=frozenset(needs[name]))

        rows = read(table)
        paths = [c for c in dict.fromkeys([*o["by"].values(), *more]) if c not in rows.columns]
        if paths:
            rows = rows.with_columns(project.world.snapshot().path_values(table, rows, paths, read).values())
        whole = None if large is None else (np.asarray(skims.whole.zone_ids), large)
        return rows, key, modes, np.asarray(skims.zone_ids), whole


def _gives_nothing(given: Any, where: str, what: str) -> None:
    """Refuse a table returned by a function that nothing reads the answer of: it writes through the step."""
    frames = given.values() if isinstance(given, dict) else [given]
    if any(isinstance(v, (pl.DataFrame, pl.LazyFrame)) for v in frames):
        raise SpecError(
            f"{where}: {what} returns a table, which would be lost; write it with step.attach(name, table), or "
            f"step.world.update(name, table) for columns that entities.yaml declares"
        )


def _not_for_as(decl: Declarations, table: str, column: str) -> str:
    """What a column of the choosers is that as: cannot write, else ''."""
    entity = decl.entities.get(table)
    if entity is None:
        return ""
    if column == entity.key:
        return f"the key of {table}"
    if column == WEIGHT:
        return f"the weight of a row of {table}"
    if column in entity.derived:
        return f"a derived column of {table}, which entities.yaml works out"
    return f"a link of {table}, which link: sets" if decl.link(table, column) is not None else ""


def _submodels(compiled: Any) -> Iterator[ChoiceModel]:
    """The specs a compiled model reads through logsums: and sample:, and those that they read."""
    for sub in getattr(compiled, "submodels", {}).values():
        yield sub.spec
        yield from _submodels(sub)


def _resolved(paths: list) -> list[Path]:
    return list(dict.fromkeys(Path(p).resolve() for p in paths if p))


def _as_changed(files: list[Path], models: Models) -> list[Path]:
    """The files as a model reads them: a coefficients CSV whose rows the project changes is the one with the changes."""
    packages = models.declarations.packages.values()
    changed = {own: file for pkg in packages for own, file in pkg.changed_files().items()}
    return _resolved([changed.get(f, f) for f in _resolved(files)])
