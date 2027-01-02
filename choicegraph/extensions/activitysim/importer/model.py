"""One ActivitySim model -> its files in the project: the spec, its coefficients and the tables they read.

`Planned` is a model of settings.yaml, `Import` what the models of one import share, and `Model.convert` does the work:
the model's yaml and csv files, what wiring.yaml says of the model (`over`) and the tables' columns in, files and a line
of the report out.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from . import (
    accessibility,
    cdap,
    escorting,
    location,
    park_and_ride,
    scheduling,
    segments,
    shadow_pricing,
    shared_coefficients,
    spec as imp,
    vehicles,
)
from .coefficients import Coefficients
from .configs import NOT_FOUND, Configs, Settings, as_settings, csv_text, header, read_table
from .models_folder import ModelsFolder
from .periods import Periods
from .report import ModelLine, Report
from .tables import PERSONS_MERGED, Tables, reasons, targets
from .translate_expressions import ImportError_, Translator, blank_with

# ActivitySim's older name of a key, or the one that ARC's trip_departure_choice has -> the key
OLD_NAMES = {
    "SPECIFICATION": "SPEC",
    "DESTINATION_SPEC": "SPEC",
    "DESTINATION_SAMPLE_SPEC": "SAMPLE_SPEC",
    "PREPROCESSOR": "preprocessor",
}

# ActivitySim's columns of a mode choice's logsum, as a spec reads them here
LOGSUMS = {
    "mode_choice_logsum": "chooser.mode_choice_logsum",
    "od_logsum": "logsum.trip_mode_out",
    "dp_logsum": "logsum.trip_mode_back",
}


@dataclass
class Planned:
    """A model of settings.yaml that becomes a step: one that the extension ships whole, or one of the extension's
    models, whose spec is imported."""

    asim: str  # ActivitySim's name
    yml: Settings  # its yaml, whose name may be wiring.yaml's, ActivitySim's or the extension's
    shipped: dict | None = None  # the step that the extension ships for it; the fields below are then empty
    model: str = ""  # the extension's name
    entry: dict = field(default_factory=dict)  # what models.yaml says of it
    over: dict = field(default_factory=dict)  # what wiring.yaml says of it

    @property
    def writes(self) -> list[str]:
        """The columns the model writes on its choosers (models.yaml `as:`)."""
        as_ = self.entry.get("as")
        return [str(k) for k in as_] if isinstance(as_, dict) else [str(as_)] if as_ else []


@dataclass
class Import:
    """What the models of one import share."""

    cfgs: Configs
    tables: Tables
    report: Report
    wiring: dict  # wiring.yaml
    folder: ModelsFolder
    then: dict[str, list[dict]] = field(default_factory=dict)  # a model -> wiring.yaml's then: of the models before it
    lots: Settings | None = None  # park_and_ride_lot_choice.yaml, in a project with that model
    first: list[dict] = field(default_factory=list)  # steps that run before all the models


class Model:
    """One model on its way from its files in the configs to its files in the project. A tour scheduling model with
    several specs (SPEC_SEGMENTS: work, school) is imported once per part of its tours, as <model>_<part>.

    `convert` runs the phases; each leaves what it found here for the ones after it."""

    # what _find_files finds
    csv: Path  # the spec's sheet, or the first segment's
    coefs: Coefficients
    segments: list[Settings]  # those that have a spec or a column of a spec each: their SPEC, COEFFICIENTS and NAME
    segment_column: str | None  # the chooser's column that holds a segment

    def __init__(
        self,
        shared: Import,
        planned: Planned,
        line: ModelLine,
        part: scheduling.Part | None = None,
        parts: Sequence[scheduling.Part] = (),
    ):
        self.cfgs, self.tables, self.report, self.folder = shared.cfgs, shared.tables, shared.report, shared.folder
        self.origins: dict[str, str] = shared.wiring["origin"]
        self.asim, self.model, self.part, self.parts = planned.asim, planned.model, part, parts
        self.line = line  # its line of the report, where its rows are counted
        self.label = line.step
        self.unit: str = planned.entry["choosers"]
        self.usual: dict = planned.entry.get("with") or {}  # the extension's own with: of its step
        over, yml = planned.over, planned.yml
        older = {new: yml[old] for old, new in OLD_NAMES.items() if old in yml}
        yml = yml.plus({new: value for new, value in older.items() if new not in yml})
        if part:
            over = {**over, "spec": {**(over.get("spec") or {}), "filter": part.filter}}
            yml = yml.plus(yml["SPEC_SEGMENTS"][part.spec])  # this part's SPEC and COEFFICIENTS
        if usual := over.get("filter_column"):
            chosen = f"chooser.{yml.get('CHOOSER_FILTER_COLUMN_NAME', usual)}"
            over = {**over, "spec": {"filter": chosen, **(over.get("spec") or {})}}
        self.lots: park_and_ride.Lots | None = None  # of the choice of a park and ride lot
        self.first = shared.first
        if shared.lots is not None and self.model == "tour_mode_choice":
            over, self.line.with_ = park_and_ride.through(over, yml, shared.lots)
        self.folder.later[self.label] = {column for table in PERSONS_MERGED for column in self.tables.later(table)}
        self.over: dict = over  # what wiring.yaml says of it
        self.yml: Settings = yml
        self.constants: dict = {**self.cfgs.yaml("constants"), **(yml.get("CONSTANTS") or {})}
        self.names: dict[str, str] = {}  # a column that the spec names and its chooser does not hold -> ns.column
        self.prepare: dict = {}  # the columns that the spec's prepare: makes
        self.attributes: dict[str, str] = {}  # a mode choice's preprocessor
        self.flags: dict = {}  # what a mode choice's expressions ask of ActivitySim's tables
        self.kinds = dict(self.tables.kinds)  # what is known of the columns (translate_expressions.kind_of)
        self.skipped: list = []  # the rows of the preprocessor that were not converted

    def convert(self) -> None:
        """Write the model's spec and coefficients. Raises (UNREADABLE) why it cannot be converted."""
        if self.over.get("cdap"):
            return self._cdap()
        if self.over.get("accessibility"):
            return self._accessibility()
        if (shares := self.over.get("probabilities")) and not any(
            self.yml.get(key) == value for key, value in (shares.get("unless") or {}).items()
        ):
            return self._probabilities()
        if self.over.get("vehicle_types"):
            self._vehicle_types()
        if self.over.get("lots"):
            self.lots = park_and_ride.Lots(self.yml, self.cfgs, self._lot_columns())
        if self.over.get("vehicle_levels"):
            if self.tables.fleet is None:
                raise ImportError_("it chooses among the vehicles that vehicle_type_choice makes")
            self.line.with_ = {"levels": self.tables.fleet.levels, "keep": self.tables.fleet.kept}  # kept: filled later
        self._find_files()
        self._tour_types()
        self._name_columns()
        if self.over.get("mode"):
            self._read_mode_preprocessor()
        else:
            self._read_preprocessor()
        if self.lots is not None:
            self._read_lots(self.lots)
        got = self._merged_segments() if self.segments else self._translate(self.csv, self.coefs)
        if self.over.get("mode") and self.unit == "tours":
            self.folder.absent.update(got.absent)
        if self.over.get("destination") is not None:
            self._destination(got)
        if self.over.get("logsum") is not None and self.part:
            self._tdd_logsum(got)
        if self.over.get("parking"):
            location.parking(got, self.yml)
            if "period" in got.yaml["od"]:
                self.prepare["trip_period"] = Periods.read(self.cfgs).expression("depart")
        for file, one in (got.files or {self.csv.name: got}).items():
            self._count(file, one.rows, one.skipped, one.unavailable, one.remarks)
        self._share_columns()
        self._add_prepare(got)
        self._wire(got)
        if got.skipped or self.skipped:
            got.yaml["not_imported"] = reasons([*self.skipped, *got.skipped])
        self.folder.add_spec(got)
        for column, test in (self.over.get("empties") or {}).items():
            self.tables.emptied[column] = ast.parse(test, mode="eval").body
        csv = self.cfgs.path(self.yml.get("COEFFICIENTS"))
        if self._add_parameters(got, self.label, self.csv.name) and csv is not None:
            self.report.readers.setdefault((self.csv.name, csv.name), []).append(self.label)

    def _add_parameters(self, got: imp.Imported, name: str, source: str) -> bool:
        """`<name>.parameters.yaml`: which coefficients ActivitySim shares between cells and which it holds fixed.
        Whether it has that file."""
        made = shared_coefficients.file(name, source, got.coefficients, got.sources)
        if isinstance(made, str):
            self.report.notes.append(made)
        elif made is not None:
            found, text = made
            self.folder.add_file(f"{name}.parameters.yaml", text.encode())
            self.report.ties.append((name, found.names, found.free, found.held))
            return True
        return False

    def _count(
        self,
        file: str,
        rows: int,
        skipped: list,
        unavailable: Iterable[imp.Unavailable] = (),
        remarks: Iterable[tuple[str, str]] = (),
    ) -> None:
        """The rows of one file, in the report."""
        self.report.remark(file, remarks)
        self.line.rows += rows
        self.line.unconverted += len(skipped)
        self.report.add_rows(self.asim, file, skipped)
        self.report.unavailable += [(self.asim, file, u) for u in unavailable]

    # ---- models that are not one spec
    def _cdap(self) -> None:
        names = self.tables.names_for(self.unit)
        indiv, n_inter, self.line.with_ = cdap.import_cdap(
            self.yml,
            self.cfgs,
            constants=self.constants,
            names=names,
            kinds=self.kinds,
            blanks=self.tables.with_blanks(),
            chosen=self.tables.chosen(),
            folder=self.folder,
        )
        file = str(self.yml["INDIV_AND_HHSIZE1_SPEC"])
        self._count(file, indiv.rows, indiv.skipped, indiv.unavailable, indiv.remarks)
        self._add_parameters(indiv, "cdap", Path(str(self.yml["COEFFICIENTS"])).name)
        self.line.note = f"{n_inter} interaction rows; cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv"

    def _accessibility(self) -> None:
        csv = self.cfgs.file(self.yml.get("SPEC", "accessibility.csv"))
        assert csv is not None
        spec, skipped, rows, remarks = accessibility.import_accessibility(
            csv, self.cfgs.constants.plain_for(self.constants, "accessibility"), model=self.label
        )
        self._count(csv.name, rows, skipped, remarks=remarks)
        if skipped:
            spec["not_imported"] = reasons(skipped)
        self.folder.add(self.label, spec, "from ActivitySim's accessibility.csv")

    def _probabilities(self) -> None:
        """A model that draws from a table of observed shares (trip_purpose, telework_duration): there are no
        utilities, so the spec is the preprocessor's columns and a probabilities: block over that table."""
        spec, yml = self.over["probabilities"], self.yml
        name = yml.get(spec["file"]) or spec.get("default")  # a config that leaves the key out: ActivitySim's file name
        src = self.cfgs.file(name)
        if src is None:
            raise ImportError_(f"{spec['file']} names no table of shares")
        derived: dict = dict(spec.get("prepare") or {})
        skipped: list = []
        pre, files = self.cfgs.preprocessor(yml.get("preprocessor"))
        if pre:
            result = self.tables.preprocess(files, self.unit, yml.get("CONSTANTS"))
            derived = {**result.columns, **derived}
            skipped = result.skipped
            self._count(pre, result.rows, skipped, remarks=result.remarks)
        self.folder.add_file(src.name, csv_text(src).encode())
        if "pairs" in spec:
            self._note_missing_pairs(src, *spec["pairs"])
        out: dict = {"model": self.label, "unit": self.unit}
        if choosers := (self.over.get("spec") or {}).get("filter"):
            out["filter"] = choosers
        row = {k: v for k, v in spec.items() if k in ("match", "between")}  # the columns that pick a row of the table
        if match := yml.get(spec.get("match_setting", "probs_join_cols")):
            row["match"] = list(match)
            above = {c: self.tables.through(self.unit, c) for c in match if c not in derived}
            derived |= {c: path for c, path in above.items() if path and c not in self.tables.all_columns(self.unit)}
        if derived:
            out["prepare"] = {"derived": derived}
        if yml.get("use_depart_time") is False:
            row.pop("between", None)
        out["probabilities"] = {"table": src.name, **row}
        if skipped:
            out["not_imported"] = reasons(skipped)
        self.folder.add(self.label, out, f"from ActivitySim's {src.name}", folded=True)
        self.line.note = f"{src.name} copied as the table of shares"
        self.line.with_ = {k: yml[v] for k, v in (spec.get("with") or {}).items() if v in yml}

    def _note_missing_pairs(self, table: Path, first: str, second: str) -> None:
        """The pairs of two columns' values that a table of shares has no rows for: a trip of one stops the run."""
        rows = read_table(table)
        if not {first, second} <= set(rows.columns):  # its shares are the same for all of them
            return
        have = set(rows.select(first, second).iter_rows())
        seconds = sorted({b for _, b in have})
        missing = {a: [b for b in seconds if (a, b) not in have] for a in sorted({a for a, _ in have})}
        if any(missing.values()):
            pairs = "; ".join(f"{a} with {', '.join(those)}" for a, those in missing.items() if those)
            self.report.notes.append(
                f"{table.name} has no rows for some pairs of {first} and {second}: {pairs}. A run that meets such a trip "
                f"stops, and so does ActivitySim. If yours does, copy the rows of a pair that is near it in {table.name}, "
                f"with the pair's own values in {first} and {second}"
            )

    def _vehicle_types(self) -> None:
        """The alternatives of vehicle_type_choice, a table that its yaml describes."""
        wired, types, derived = vehicles.type_choice(self.yml, self.cfgs)
        self.over = {**self.over, **wired}
        self.tables.stored["vehicle_types"] = types.columns
        self.tables.need("vehicle_types", derived)
        for name in wired["spec"]["files"].values():
            self.folder.add_file(name, types)

    def _tour_types(self) -> None:
        """The types of the tours that the model makes, which are the columns of its alternatives file: ActivitySim
        numbers a person's tours in their order."""
        path = self.cfgs.path(f"{self.model}_alternatives.csv")
        if path is None or "types" not in self.usual or self.usual["makes"] != "tours":
            return
        types, known = [c for c in header(path) if c not in ("alt", "tot_tours")], self.usual["types"]
        if sorted(types) == sorted(known) and types != known:
            self.line.with_ = {"order": types}
        why = f"the project's step makes no tours of this type, only {', '.join(known)}"
        lost = [(tour, "", why) for tour in types if tour not in known]
        self._count(path.name, len(lost), lost)
        self.skipped += lost

    # ---- a spec: what it reads
    def _find_files(self) -> None:
        """The spec's sheet, its coefficients and constants, and its segments: a spec each, or a column each."""
        cfgs, yml, over = self.cfgs, self.yml, self.over
        self.segment_column = yml.get("SEGMENT_COL")
        listed = yml.get("SPEC_SEGMENTS") if self.segment_column else None
        if columns := over.get("column_segments"):  # one spec, a column per segment (ARC's outbound and inbound)
            self.segment_column = columns["by"]
            listed = [{columns["by"]: value, "NAME": name} for value, name in columns["columns"].items()]
        listed = listed if isinstance(listed, list) else []
        name = yml.get("SPEC")
        if listed and cfgs.path(name) is None:  # a file per segment: the first names the model's rows in the report
            name = listed[0].get("SPEC")
        self.segments = [e.plus({"SPEC": e.get("SPEC") or name}) for e in map(as_settings, listed)]
        csv = cfgs.file(name)
        if csv is None:
            raise ImportError_("its yaml names no SPEC")
        self.csv = csv
        # ARC's legacy file is a template too: a column of numbers per segment, read by name inside an `@` expression
        template = yml.get("COEFFICIENT_TEMPLATE") or yml.get("LEGACY_COEFFICIENTS")
        files = cfgs.file(yml.get("COEFFICIENTS")), cfgs.file(template)
        if template and not over.get("segment"):
            raise ImportError_("a coefficient template needs the column that segments it (wiring.yaml segment:)")
        self.coefs = Coefficients.read(*files, over.get("segment"))
        settings = {k: v for k, v in cfgs.yaml("settings").items() if isinstance(v, (int, float, str, bool))}
        self.constants |= {f"setting:{k}": v for k, v in settings.items()}

    def _name_columns(self) -> None:
        """What the spec's plain column names read, where that is not the chooser's own column."""
        cfgs, yml, over = self.cfgs, self.yml, self.over
        names = {**self.tables.names_for(self.unit, over.get("merged")), **(over.get("names") or {})}
        if over.get("parking"):  # of two columns with one name ActivitySim reads the parking zone's, not the trip's
            names |= {column: f"alt.{column}" for column in self._zone_columns()}
        if yml.get("ALT_DEST_COL_NAME"):  # a destination choice's spec reads the alternative zone by this column name
            names.setdefault(str(yml["ALT_DEST_COL_NAME"]), "alt.zone_id")
        if over.get("mode"):
            # A mode choice is also computed for a person's or a trip's chooser, which has no `person` of its own: the
            # columns of the merged tables are the chooser's (the callers' prepare: gives them). Their zone columns are
            # the home zone's: an at-work subtour starts at the workplace, so orig. is not that zone.
            names = {
                k: f"chooser.{k}" if re.match(r"(person|household|tour|orig)\.", v) else v for k, v in names.items()
            }
        alts_pre = yml.get("ALTS_PREPROCESSOR") or {}  # columns of the alternatives (tdd_alts) that the spec reads
        # one for each spec of a tour scheduling model: they add to one table, and a spec may read what another's makes
        each = {None: alts_pre} if "SPEC" in alts_pre or isinstance(alts_pre, list) else alts_pre
        for spec, given in each.items():
            pre, files = cfgs.preprocessor(given)
            if not pre:
                continue
            made = self.tables.preprocess(files, "tdd_alts", yml.get("CONSTANTS"), adds=["duration"], hides=False)
            self.tables.need("tdd_alts", made.columns)
            self.report.remark(pre, made.remarks)
            names |= {c: f"alt.{c}" for c in made.columns}
            if made.skipped and spec in (None, self.part and self.part.spec):  # each once, and counted if it is left
                self._count(pre, len(made.skipped), made.skipped)
                self.skipped += made.skipped
        alt_file = cfgs.file(over.get("alternative_columns"))
        if alt_file is not None:  # an alternatives table: its columns are the alternative's
            names |= {c: f"alt.{c}" for c in header(alt_file)}
        self.names = names

    def _zone_columns(self) -> set[str]:
        """The columns of the zones, with those that alts_preprocessor makes of them for this model."""
        pre, files = self.cfgs.preprocessor(self.yml.get("alts_preprocessor"))
        if pre:
            made = self.tables.preprocess(files, "zones", self.yml.get("CONSTANTS"))
            self.tables.need("zones", made.columns)
            self._count(pre, made.rows, made.skipped, remarks=made.remarks)
            self.skipped += made.skipped
        return self.tables.all_columns("zones")

    def _read_preprocessor(self) -> None:
        """The preprocessor's rows as columns of the chooser."""
        over, yml = self.over, self.yml
        pre, files = self.cfgs.preprocessor(yml.get("preprocessor"))
        if not pre:
            return
        windows = over.get("windows") or {"gives": {}}
        zones = self.cfgs.path("accessibility.csv")
        earlier = over.get("escorting")  # the choices of the stages before a stage
        result = self.tables.preprocess(
            self._with_overlaps(files, windows["gives"])
            if earlier is None
            else [escorting.as_columns(f) for f in files],
            self.unit,
            yml.get("CONSTANTS"),
            adds=[*windows["gives"].values(), *(earlier or [])],
            links=None if earlier is None else escorting.WHO,
            settle=earlier is not None,
            skim_ends=tuple(over["skim_ends"].values()) if over.get("skim_ends") else None,
            skim_pairs={k: (v[0], v[1]) for k, v in (over.get("skim_pairs") or {}).items()},
            skip={**windows.get("skip", {}), **(over.get("skip") or {})},
            periods=Periods.read(self.cfgs),
            accessibility=set(targets(zones)) if zones else set(),
            choosers=self._choosers(),
        )
        self.prepare, self.kinds = result.columns, result.kinds
        if earlier is not None:
            result.rows = len([expr for rows in files for _, expr in rows if expr])
            self._escorting(earlier)
        links = self.tables.names_for(self.unit)
        for column in result.derived:  # a column that the preprocessor makes hides the person's of the same name
            if column in links and self.names.get(column) == links[column]:
                del self.names[column]
        self._count(pre, result.rows, result.skipped, remarks=result.remarks)
        self.skipped += result.skipped

    def _with_overlaps(self, files: list[list[tuple[str, str]]], gives: dict[str, str]) -> list[list[tuple[str, str]]]:
        """The rows with the columns of a python hook in place of the texts they stand for. A row that makes something
        else of one under the same name (_HH_OVERLAPS['aa']/2.25) gets a name of its own, which the spec then reads."""
        renamed: dict[str, str] = {}

        def row(target: str, expr: str) -> tuple[str, str]:
            for name, new in renamed.items():
                expr = re.sub(rf"\b{name}\b", new, expr)
            for text, column in gives.items():
                expr = expr.replace(text, column)
            if target in gives.values() and expr != target:
                renamed[target] = f"{target}_scaled"
                self.names[target] = f"chooser.{renamed[target]}"
            return renamed.get(target, target), expr

        return [[row(*given) for given in rows] for rows in files]

    def _choosers(self) -> str:
        """The test that picks the model's choosers, as their own table writes it."""
        return str((self.over.get("spec") or {}).get("filter") or "").replace("chooser.", "")

    def _escorting(self, earlier: dict[str, str]) -> None:
        """The columns of a school escorting choice that its spec reads. earlier: what the choices before it gave."""
        if order := escorting.ORDERED_BY.get(self.model):
            escorting.order_column(order, self.prepare, self.tables)
        hours = {
            c: e for c, e in self.tables.needed.get("persons", {}).items() if re.search(r"_tour\d+_(start|end)$", c)
        }
        plain, spec = {**earlier, **self.prepare}, [csv_text(self.csv)]
        columns, note = escorting.wrapped(plain, hours)
        self.prepare = imp.reached(columns, spec)
        line = f"school_escorting: {note}"  # once for its three choices
        if self.prepare != imp.reached(plain, spec) and line not in self.report.notes:
            self.report.notes.append(line)

    def _read_mode_preprocessor(self) -> None:
        """A mode choice's preprocessor: its rows are attributes that read the skims' zones."""
        mode, tours = self.over["mode"], self.unit == "tours"
        self.flags = {
            **(self._columns_of_tours() if tours else {}),
            # a trip's own columns: a stop's two logsums read them there too, and not the ends of the logsum's leg
            "reindex:land_use:df[orig_col_name]": "orig" if tours else "link:origin",
            "reindex:land_use:df[dest_col_name]": "dest" if tours else "link:destination",
            "has:land_use.access_dist_transit": "access_dist_transit" in self.tables.columns.get("zones", []),
            **mode.get("flags", {}),
        }
        pre, files = self.cfgs.preprocessor(self.yml.get("preprocessor"))
        other = self.yml.get("nontour_preprocessor")
        if other and self.cfgs.preprocessor(other)[1] != files:
            why = "its rows are not those of preprocessor:, which the project computes every logsum of a tour mode with"
            self.skipped.append(("nontour_preprocessor", "", why))
            self._count(f"{self.asim}.yaml", 1, self.skipped[-1:])
        reach: dict[str, str] = {}
        of_vehicles: dict[str, str] = {}
        if pre:
            rows = [row for rows in files for row in rows]
            if self.label == "tour_mode_choice" and "home_zone_id" in dict(rows).get("origin", ""):
                self.report.notes.append(
                    f"atwork_subtour_destination: the rows of {pre} that read the zone `origin` read where the "
                    "subtour starts, the workplace. ActivitySim reads the person's home there while it chooses the "
                    "subtour's destination, though not in the subtour's mode choice"
                )
            rows, of_vehicles = self._vehicle_columns(rows)
            translator = Translator(
                self.constants,
                {**self.names, **mode.get("names", {}), **{c: f"chooser.{c}" for c in of_vehicles}},
                flags=self.flags,
                coefficients=self.coefs.expressions(),  # ARC's reads some
                kinds=self.kinds,
                on_table=True,
            )
            made = imp.import_preprocessor(rows, translator, mode.get("skip"))  # skip: the prepare: block gives them
            if tours:
                self.folder.not_tour.update(made.not_tour)
                self.folder.absent.update(made.absent)
            self._count(pre, len(made.attributes) + len(made.skipped), made.skipped, remarks=made.remarks)
            self.skipped += made.skipped
            self.attributes, reach = made.attributes, made.reach
        if not tours:
            self.folder.logsum_columns[self.label] = {
                name: mode["stop_destination"].replace("*", path.partition(".")[2])
                for name, path in reach.items()
                if path.startswith("destination.")
            }
        self.prepare = {**reach, **(mode.get("prepare") or {}), **of_vehicles}
        for column in {*self.prepare} & {*self.attributes}:  # a row that skip: does not know says it
            del self.prepare[column]
        if "value_of_time" not in self.tables.all_columns("persons"):  # ARC has none
            if "person.value_of_time" in self.prepare.get("value_of_time", ""):
                del self.prepare["value_of_time"]

    def _lot_columns(self) -> list[str]:
        """The columns of land_use, with those that a lot choice reads of nothing else where the settings do not list
        the file's columns."""
        tables, zones = self.tables, sorted(self.tables.all_columns("zones"))
        if "zones" in tables.open:
            files = [
                self.cfgs.file(self.yml.get("SPEC")),
                self.cfgs.file((self.yml.get("alts_preprocessor") or {}).get("SPEC")),
            ]
            _, made = self.cfgs.preprocessor(self.yml.get("preprocessor"))
            known = {target for rows in made for target, _ in rows} | {*zones, park_and_ride.ZONE, park_and_ride.FULL}
            known = known.union(*(tables.all_columns(table) for table in ("tours", *PERSONS_MERGED)))
            read = re.findall(r"\bdf\.(\w+)", "\n".join(csv_text(file) for file in files if file is not None))
            zones += dict.fromkeys(c for c in [str(self.yml["LANDUSE_PNR_SPACES_COLUMN"]), *read] if c not in known)
        return zones

    def _read_lots(self, of: park_and_ride.Lots) -> None:
        """The lot choice, after its tours' preprocessor: who chooses, what is a lot, and the lots' preprocessor."""
        tours = Translator(self.constants, self.names, flags=self.flags, kinds=self.kinds)
        self.attributes = of.renamed(self.attributes)
        tours.made = {name.removesuffix("_chooser"): ast.Name(name, ast.Load()) for name in self.attributes}
        self.over = {**self.over, "spec": {**(self.over.get("spec") or {}), **of.spec(of.filter(tours))}}
        pre, made = of.of_lots(self.constants, self.kinds)
        if pre:
            self._count(pre, len(made.attributes) + len(made.skipped), made.skipped, remarks=made.remarks)
            self.skipped += made.skipped
            self.attributes = {k: v for k, v in self.attributes.items() if k not in made.attributes} | made.attributes
        self.names = of.names(self.names)
        self.tables.need("zones", {park_and_ride.FULL: "0"})
        if (screen := of.screen()) is not None:
            self.folder.add(
                park_and_ride.SCREEN, screen, "from TRANSIT_SKIMS_FOR_ELIGIBILITY of ActivitySim's lot choice"
            )
            self.tables.attached.setdefault("zones", set()).add(park_and_ride.ACCESS)
            self.first.append({"use": "activitysim.accessibility", "spec": f"models/{park_and_ride.SCREEN}.yaml"})

    def _vehicle_columns(self, rows: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], dict[str, str]]:
        """The rows of a mode choice's preprocessor that read the household's vehicles are columns of the chooser. Returns
        the other rows, and those columns that they or the spec read."""
        tables, fleet = self.tables, self.tables.fleet
        mine = fleet.rows(rows) if fleet is not None else []
        if fleet is None or not mine:
            return rows, {}
        others = [row for row in rows if row not in mine]
        text = "\n".join([csv_text(self.csv), *(expr for _, expr in others)])
        given = self.over["mode"].get("prepare") or {}

        def columns(lacks: Iterable[str]) -> dict[str, str]:
            made = tables.preprocess(
                [mine],
                self.unit,
                self.yml.get("CONSTANTS"),
                adds=given,
                lacks=lacks,
                sometimes={} if lacks else self._second_run(),
            )
            lost = [row for row in made.skipped if row not in self.skipped]
            self._count(self.csv.name, 0 if lacks else made.rows, lost, remarks=() if lacks else made.remarks)
            self.skipped += lost
            return imp.reached(made.columns, [text])

        if self.unit == "tours":  # a logsum of a tour that is not made yet, or has no vehicle, reads them otherwise
            self.folder.logsum_columns[self.label] = columns([*fleet.columns["tours"], *fleet.defs])
        return others, columns([])

    # ---- a spec: its terms
    def _translate(
        self, csv: Path, coefs: Coefficients, sheet: pl.DataFrame | None = None, column: str | None = None
    ) -> imp.Imported:
        """A spec's file. sheet: its rows, if they are not as the file has them; column: the only one to read."""
        nests, kind = self.yml.get("NESTS"), self.yml.get("LOGIT_TYPE", "MNL")
        if (kind == "NL") != bool(nests):
            raise ImportError_(
                f"LOGIT_TYPE is {kind} and there are {'' if nests else 'no '}NESTS: ActivitySim stops on it"
            )
        return imp.import_spec(
            read_table(csv, "Expression") if sheet is None else sheet,
            coefs,
            alternatives=[column] if column else None,
            model=self.label,
            unit=self.unit,
            constants=self.constants,
            names=self.names,
            nests=nests,
            header=f"from ActivitySim's {csv.name}",
            derived=self.attributes,
            flags={**self._columns_there(), **self.flags},
            od=(self.over.get("mode") or {}).get("od"),
            kinds=self.kinds,
            members=lambda cond: self.tables.count_members(cond, self.constants, self._choosers()),
            missing=self.tables.missing(self.unit),
            blanks=blank_with(self.prepare, self.tables.with_blanks()),
            chosen=self.tables.chosen() - self.prepare.keys(),
            also="" if self.lots is None else str(self.over["spec"].get("filter", "")),
        )

    def _columns_of_tours(self) -> dict[str, bool | str]:
        """has:column of the choosers of a tour mode choice: true, or a condition on the chooser. ActivitySim works its
        logsums out for a person and a zone too, and for a tour with no hours yet."""
        tables = self.tables
        persons = {column for table in PERSONS_MERGED for column in tables.all_columns(table) - tables.not_yet(table)}
        flags: dict[str, bool | str] = dict.fromkeys(tables.all_columns("tours") - persons, "chooser.is_tour")
        flags |= dict.fromkeys(persons, True) | dict.fromkeys(tables.not_yet("tours") - persons, False)
        flags |= {column: f"chooser.{test}" for column, test in self._second_run().items()}
        flags |= {"parent_tour_id": "chooser.is_tour", "start": "chooser.has_hours", "end": "chooser.has_hours"}
        return {f"has:{column}": there for column, there in flags.items()}

    def _second_run(self) -> dict[str, str]:
        """The columns that this model's annotate file gives its tours -> the tours that ActivitySim runs the model a second
        time for, which have them by then."""
        csv, again = self.cfgs.path((self.yml.get("annotate_tours") or {}).get("SPEC")), self.over["mode"].get("again")
        return dict.fromkeys(targets(csv), again) if csv and again else {}

    def _columns_there(self) -> dict[str, bool]:
        """has:column of the choosers, for `'x' in df.columns` and df.get('x', 0): not of one that a later model makes."""
        tables, later = self.tables, self.tables.not_yet(self.unit) - {*self.prepare}
        there = {f"has:{column}": True for column in {*tables.all_columns(self.unit), *self.prepare}}
        return there | {f"has:{column}": False for column in later}

    def _merged_segments(self) -> imp.Imported:
        """A spec per value of a chooser column, merged into one with coefficients indexed by that column."""
        by = str(self.segment_column)
        sheet: pl.DataFrame | None = None
        numbers: dict[str, dict[str, float]] = {}
        if self.over.get("column_segments"):  # the columns hold numbers: each row's number is a coefficient of its own
            sheet, numbers = imp.name_cells(read_table(self.csv, "Expression"), [e["NAME"] for e in self.segments])
        parts: dict[str, imp.Imported] = {}
        files: dict[str, imp.Imported] = {}
        own_files = len({e.get("COEFFICIENTS") for e in self.segments}) > 1  # a coefficients file for each segment
        for e in self.segments:
            csv, column = self.cfgs.file(e["SPEC"]), None
            assert csv is not None  # the model has a SPEC for a segment that names none
            coefs = Coefficients.read(self.cfgs.file(e.get("COEFFICIENTS")))
            if numbers:
                coefs = Coefficients(numbers[e["NAME"]])
            if self.over.get("segment_columns"):  # the spec column of this segment
                column = e.get("NAME")
            one = self._translate(csv, coefs, sheet, column)
            if column:  # every segment's column is the one alternative, alt
                one.rename_alternatives({column: "alt"})
            source = pl.col("source")
            if numbers:  # the import made the names: ActivitySim has numbers, one for each segment
                one.sources = one.sources.with_columns(source=pl.lit(""), held=pl.lit(True))
            elif own_files and e.get("COEFFICIENTS"):  # a name in two files is two coefficients
                by_file = source + f" ({Path(str(e['COEFFICIENTS'])).stem})"
                one.sources = one.sources.with_columns(pl.when(source != "").then(by_file).otherwise(source))
            parts[str(e.get(by, e.get(by.upper(), e.get("NAME"))))] = one
            said = files.setdefault(csv.name, imp.Imported({}, one.coefficients))
            said.rows += one.rows
            said.unavailable += one.unavailable
            said.skipped += [s for s in one.skipped if s not in said.skipped]  # each once, where segments share a file
            said.remarks += [r for r in one.remarks if r not in said.remarks]
        merged, table, sources = segments.combine(
            {value: one.yaml for value, one in parts.items()},
            {value: one.coefficients for value, one in parts.items()},
            f"chooser.{by}",
            {value: one.sources for value, one in parts.items()},
        )
        skipped = list(dict.fromkeys(row for one in files.values() for row in one.skipped))
        header = next(iter(parts.values())).header
        return imp.Imported(merged, table, skipped, files=files, header=header, sources=sources)

    # ---- a spec: what ActivitySim's engine makes for it
    def _destination(self, got: imp.Imported) -> None:
        """A destination choice, with its sample's spec in a file of its own where that has other terms or values."""
        sample_csv = self.cfgs.file(self.yml.get("SAMPLE_SPEC"))
        sample = self._translate(sample_csv, self.coefs) if sample_csv is not None else None
        rewrite = self._trip_destination if self.over["destination"].get("trips") else self._zone_destination
        corrected = rewrite(got, sample)
        if "sample" in got.yaml and not corrected:
            got.yaml["sample"]["correction"] = False
            self.report.notes.append(
                f"{self.asim}: the spec has no correction for the sample of zones (log(pick_count / prob) with a "
                "coefficient of 1), so the import writes `correction: false` under `sample:`"
            )
        if sample is not None and sample_csv is not None:
            if sample.skipped:
                sample.yaml["not_imported"] = reasons(sample.skipped)
            self._count(sample_csv.name, sample.rows, sample.skipped, sample.unavailable, sample.remarks)
            if "sample" in got.yaml and (left := location.left_out_of_the_sample(got, sample)) is not None:
                how = {k: v for k, v in got.yaml["sample"].items() if k != "spec"} | (
                    {"leave_out": left} if left else {}
                )
                got.yaml["sample"] = how
                self.line.note = f"draws its sample by its own spec: {sample_csv.name} has no other term or value"
                return
            # its coefficients in a file of its own: a term is named by its row's label, which the final spec may have too
            sample.yaml |= {"model": f"{self.model}_sample", "coefficients": f"{self.model}_sample.csv"}
            self.folder.add_spec(sample)

    def _trip_destination(self, got: imp.Imported, sample: imp.Imported | None) -> bool:
        """A stop's destination: the trip's purposes and two logsums. Returns whether it corrects for its sample."""
        corrected = location.trip_destination(got, self.yml, self.cfgs)
        top = location.trip_top_keys(self.yml, self.model)
        if any("ov." in u for u in got.yaml.get("utilities", [])):  # ARC's op_skims: origin to the primary destination
            top["od"]["via"] = top["od"]["primary"]
        got.insert(top)
        if "logsums" in top:
            got.insert({"logsum_inputs": {"trip_mode_back": {"origin": "alt.zone_id"}}}, after="logsums")
        if sample is not None:
            location.trip_destination(sample, self.yml, self.cfgs)
            sample.insert({k: top[k] for k in ("alternatives_from", "od")})
        return corrected

    def _zone_destination(self, got: imp.Imported, sample: imp.Imported | None) -> bool:
        """A person's or a tour's destination: the size term and the tour mode choice's logsum of each zone. Returns
        whether it corrects for its sample."""
        cfgs, yml = self.cfgs, self.yml
        if yml.get("DEST_CHOICE_LOGSUM_COLUMN_NAME"):
            self.folder.logsum_names[self.label] = str(yml["DEST_CHOICE_LOGSUM_COLUMN_NAME"])
        # ActivitySim's atwork_subtour_destination sets the selector in its code
        at_work = "atwork" if self.model == "atwork_subtour_destination" else None
        selector = yml.get("SIZE_TERM_SELECTOR") or yml.get("MODEL_SELECTOR") or at_work
        top = location.top_keys(yml, cfgs, unit=self.unit, model=self.model)
        corrected = location.destination(got, yml, cfgs, selector=selector)
        listed = yml.get("SEGMENTS")
        if listed and (others := [n for n in location.size_terms(cfgs, selector or "") if n not in listed]):
            self.report.notes.append(
                f"{self.asim}: SEGMENTS leaves out {', '.join(others)}, which the size terms have: ActivitySim would "
                "give a tour of that type no destination, and here it chooses one"
            )
        try:
            if (priced := shadow_pricing.block(got, yml, cfgs)) is not None:
                top["shadow_pricing"] = priced
                self.folder.priced.add(self.asim)
        except ImportError_ as exc:  # the model is whole without it
            self.report.notes.append(f"{self.asim}: {exc}")
        got.insert(top)
        block, inputs = self._logsum_chooser(self.over["destination"])
        self.prepare = {**block, **self.prepare}
        segment = yml.get("CHOOSER_SEGMENT_COLUMN_NAME")
        if self.unit == "persons" and segment and segment not in self.tables.columns.get("persons", []):
            if segment in self.tables.columns.get("households", []):  # as persons_merged has it
                self.prepare = {segment: f"household.{segment}", **self.prepare}
        if inputs and "logsums" in top:
            got.insert({"logsum_inputs": {next(iter(top["logsums"])): inputs}}, after="logsums")
        if sample is not None:
            location.destination(sample, yml, cfgs, selector=selector)
            sample.insert({k: top[k] for k in ("alternatives_from", "od")})
        return corrected

    def _tdd_logsum(self, got: imp.Imported) -> None:
        """A tour's logsum, computed for each start and end hour (tdd), as ActivitySim does with LOGSUM_SETTINGS."""
        if not self.yml.get("LOGSUM_SETTINGS"):
            return
        segments, hours = self.cfgs.path(scheduling.SEGMENTS_FILE) is not None, self._logsum_reads_hours()
        self.tables.need("tdd_alts", scheduling.tdd_columns(self.cfgs, self.parts, hours))
        if self.part is None:
            return
        if not scheduling.logsum(got, self.yml, self.part, segments=segments, reads_hours=hours):
            return
        if hours and not segments and "start" in self.tables.done.get("tours", ()):
            why = (
                f"the mode choice reads a tour's start or end, which its logsum has as a blank for {self.asim} without "
                f"{scheduling.SEGMENTS_FILE}: the project has none"
            )
            self.skipped.append(("mode_choice_logsum", "", why))
            self._count(f"{self.asim}.yaml", 1, self.skipped[-1:])
        block, _ = self._logsum_chooser(self.over["logsum"])
        block["tour_purpose"] = "tour_type"
        if "univ" in (self.yml.get("TOUR_SPEC_SEGMENTS") or {}):  # the logsum's coefficients of university students
            block["tour_purpose"] = "where(tour_type == 'school' and person.is_university, 'univ', tour_type)"
        self.prepare = {**block, **self.prepare}

    def _logsum_reads_hours(self) -> bool:
        """Does the mode choice of a tour's logsum read the tour's start or end."""
        mode = self.cfgs.yaml(Path(str(self.yml["LOGSUM_SETTINGS"])).stem)
        _, files = self.cfgs.preprocessor(mode.get("preprocessor"))
        spec = self.cfgs.file(mode.get("SPEC"))
        rows = [expr for rows in files for _, expr in rows] + ([csv_text(spec)] if spec else [])
        return any(re.search(r"\bdf(\.|\[')(start|end)\b|'(start|end)' in df", expr) for expr in rows)

    def _logsum_chooser(self, wired: dict) -> tuple[dict, dict]:
        """The columns that a tour mode logsum reads of this chooser, and the logsum's inputs that are constants. wired:
        what wiring.yaml says of them."""
        tables, persons = self.tables, self.unit == "persons"
        household = "household" if persons else "person.household"
        own = tables.columns.get("households", [])
        extra = {
            c: f"{household}.{tables.as_read('households', c)}"
            for c in wired.get("household", [])
            if c in own or f"{c}_input" in own
        }
        if not persons:
            extra |= {c: f"person.{c}" for c in wired.get("person", []) if c in tables.columns.get("persons", [])}
        return location.chooser_block(self.yml, self.cfgs, {**extra, **(wired.get("chooser") or {})}, unit=self.unit)

    # ---- a spec: its place in the project
    def _share_columns(self) -> None:
        """The columns that other models read off a table itself, which this model's configs or wiring.yaml make."""
        for table, columns in (self.over.get("promote") or {}).items():
            if not isinstance(columns, dict):  # a list: columns of this model's preprocessor
                columns = {c: self.prepare.pop(c) for c in columns if c in self.prepare}
            self.tables.need(table, columns)
        # a count over the chooser's children is a column of the table itself, as the starter writes it
        counts = re.compile(r"\b(?:count|sum)\(\s*(?:members|tours|joint_tours|trips)\b")
        counted = [c for c, e in self.prepare.items() if counts.search(str(e))]
        self.tables.need(self.unit, {c: self.prepare.pop(c) for c in counted})
        for table, columns in (self.over.get("aggregates") or {}).items():  # counts of the household's tours
            self.tables.need(table, columns)

    def _household_columns(self, got: imp.Imported) -> dict[str, str]:
        """A tour's or trip's spec reads its household's columns (hhsize, income) as the chooser's own, as
        ActivitySim's merged tables have them: the link of a link is a prepare: column."""
        tables, unit = self.tables, self.unit
        if unit not in ("tours", "trips", "joint_tour_participants"):
            return {}
        read = set(re.findall(r"chooser\.(\w+)", str(got.yaml))) - {*tables.columns.get(unit, ()), *self.prepare}
        out: dict[str, str] = {}
        if unit == "joint_tour_participants":  # ActivitySim's participants: the persons' columns, merged
            out = {c: f"person.{c}" for c in tables.columns.get("persons", []) if c in read}
        households = [*tables.columns.get("households", []), *sorted(tables.done.get("households", set()))]
        through = {c: f"person.household.{tables.as_read('households', c)}" for c in households if c in read}
        return out | {c: e for c, e in through.items() if c not in out}

    def _add_prepare(self, got: imp.Imported) -> None:
        """The spec's prepare: block."""
        over = self.over
        block: dict = {}
        if over.get("mode") and self.unit == "tours":  # what the logsums of it have as false (ModelsFolder.complete)
            text = str(got.yaml)
            self.prepare |= {column: "True" for column in imp.OF_A_TOUR if f"chooser.{column}" in text}
        if self.lots is not None:  # the tour mode choice's wiring gives more columns than a choice of a lot reads
            read = set(re.findall(r"chooser\.(\w+)", str(got.yaml)))
            self.prepare = {column: text for column, text in self.prepare.items() if column in read}
        if windows := over.get("windows"):  # columns a python hook makes (the time windows' overlaps)
            block = {"python": windows["python"], "adds": list(windows["gives"].values())}
        derived = {**self._household_columns(got), **(over.get("prepare") or {}), **self.prepare}
        if derived:
            block["derived"] = derived
        if block:
            got.insert({"prepare": block})

    def _wire(self, got: imp.Imported) -> None:
        """What wiring.yaml says of the spec: its origin zone, its alternatives' names, the keys no config file holds
        (filter, files, sequence ...), and the files those keys name, copied beside the spec."""
        over, unit = self.over, self.unit
        if "orig." in str(got.yaml) and unit in self.origins:
            got.insert({"od": got.yaml.get("od", {"orig": self.origins[unit]})}, after="unit")
        alternatives = got.yaml["alternatives"]
        if (strip := over.get("alternatives_strip")) and all(
            re.fullmatch(rf"{strip}\d+(?:plus)?", a) for a in alternatives
        ):  # car3plus is 3
            got.rename_alternatives({a: int(re.findall(r"\d+", a)[0]) for a in alternatives})
        for name, setting in (over.get("numbered") or {}).items():  # the name that models.yaml's as: has for it
            if (given := alternatives[int(self.yml.get(setting, 0))]) != name:
                got.rename_alternatives({given: name, name: given})
        if not self.yml.get("LOGSUM_SETTINGS"):
            # ActivitySim computes a mode choice's logsum only for a model with LOGSUM_SETTINGS. A destination choice without
            # has 0 for it; elsewhere the column is not there to read, and a row that reads it can only be evaluated as nothing
            sets = "gives it 0" if over.get("destination") is not None else "does not set it"
            for name, ours in LOGSUMS.items():
                if ours in str(got.yaml):
                    got.yaml = _replace_text(got.yaml, ours, "0")
                    self.report.notes.append(
                        f"{self.asim}: reads {name} without LOGSUM_SETTINGS (ActivitySim {sets}): read as 0"
                    )
        if rename := over.get("alternatives_rename"):
            got.rename_alternatives(rename)
            if rename.get("alt") == "tdd" and "duration" not in self.tables.all_columns("tdd_alts"):
                self.tables.need("tdd_alts", {"duration": "end - start"})  # tour scheduling reads alt.duration
        for name in over.get("copy") or []:  # files a step reads that no spec names
            self._copy(name)
        for old, new in (over.get("rewrite") or {}).items():  # a name the spec reads that is not a column of anything
            got.yaml = _replace_text(got.yaml, old, new)
        spec = dict(over.get("spec") or {})
        if "{max_duration}" in str(spec):  # the longest tour the start-and-end alternatives allow
            spec = _replace_text(spec, "{max_duration}", str(scheduling.max_duration(self.cfgs)))
        for column, extra in (over.get("exclude") or {}).items():  # a model that ran before marks who is left out
            if column in self.tables.done.get(unit, set()) and spec.get("filter"):
                spec["filter"] = f"{_bracketed(spec['filter'])} and {extra}"
        if rules := spec.pop("availability", None):
            have = got.yaml.setdefault("availability", {})
            for alt, expr in rules.items():
                have[alt] = f"{expr} and {_bracketed(have[alt])}" if alt in have else expr
        got.insert({k: v for k, v in spec.items() if k not in got.yaml})
        for name in (spec.get("files") or {}).values():
            self._copy(name)

    def _copy(self, name: str) -> None:
        """A file that the step reads, beside its spec."""
        if name in self.folder:  # the import has made it of the file
            return
        src = self.cfgs.path(name)
        if src is not None:
            self.folder.add_file(name, csv_text(src).encode())
        elif name in scheduling.GENERATED:  # ActivitySim's python makes it, not a config file
            self.folder.add_file(name, scheduling.GENERATED[name](self.cfgs))
        else:  # the spec is right without it
            lost = [(name, "", NOT_FOUND)]
            self.skipped += lost
            self._count(name, 0, lost)


def _bracketed(test: str) -> str:
    """A condition, to put an `and` beside."""
    return f"({test})" if " or " in test else test


def _replace_text(spec: dict, old: str, new: str) -> dict:
    """The spec with `old` replaced by `new` in every string."""
    return imp.change_strings(spec, lambda text: text.replace(old, new))
