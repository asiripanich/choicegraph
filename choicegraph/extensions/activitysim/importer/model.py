"""One ActivitySim model -> its files in the project: the spec, its coefficients and the tables they read.

`Planned` is a model of settings.yaml, `Import` what the models of one import share, and `Model.convert` does the work:
the model's yaml and csv files, what wiring.yaml says of the model (`over`) and the tables' columns in, files and a line
of the report out.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from . import accessibility, cdap, escorting, location, scheduling, segments, spec as imp, vehicles
from .coefficients import Coefficients
from .configs import Configs, expression_rows
from .folder import ModelsFolder
from .periods import Periods
from .report import ModelLine, Report
from .tables import PERSONS_MERGED, Tables, targets
from .translator import ImportError_, Translator, blank_with


@dataclass
class Planned:
    """A model of settings.yaml that becomes a step: one that the extension ships whole, or one of the extension's
    models, whose spec is imported."""

    asim: str  # ActivitySim's name
    yml: dict  # its yaml, whose name may be wiring.yaml's, ActivitySim's or the extension's
    shipped: dict | None = None  # the step that the extension ships for it; the fields below are then empty
    model: str = ""  # the extension's name
    entry: dict = field(default_factory=dict)  # what models.yaml says of it
    over: dict = field(default_factory=dict)  # what wiring.yaml says of it

    @property
    def writes(self) -> list[str]:
        """The columns the model writes on its choosers (models.yaml `as:`)."""
        as_ = self.entry.get("as")
        return [str(k) for k in as_] if isinstance(as_, dict) else [str(as_)] if as_ else []


def parts_of(over: dict, yml: dict) -> dict:
    """The specs a model is imported as, one step each: wiring.yaml's parts: that the config has a spec for, or, for a
    config that gives a spec per tour type (SPEC_SEGMENTS), one part per type that picks its tours. ActivitySim does not
    read the SPEC of a config that has TOUR_SPEC_SEGMENTS."""
    given = yml.get("SPEC_SEGMENTS")
    if over.get("parts"):
        parts = {name: part for name, part in over["parts"].items() if name in (given or over["parts"])}
        return {name: next((part[k] for k in parts if k in part), part) for name, part in parts.items()}
    if (yml.get("SPEC") and not yml.get("TOUR_SPEC_SEGMENTS")) or not isinstance(given, dict):
        return {}
    base = (over.get("spec") or {}).get("filter")
    out = {}
    for seg in yml["SPEC_SEGMENTS"]:
        pick = f"chooser.tour_type == '{seg}'"
        out[seg] = {"spec": {"filter": f"({base}) and {pick}" if base else pick}}
    return out


@dataclass
class Import:
    """What the models of one import share."""

    cfgs: Configs
    tables: Tables
    report: Report
    wiring: dict  # wiring.yaml
    folder: ModelsFolder
    then: dict[str, list[dict]] = field(default_factory=dict)  # a model -> the steps that another model adds after it


class Model:
    """One model on its way from its files in the configs to its files in the project. A model whose yaml lists a spec
    per tour type (SPEC_SEGMENTS: work, school) is imported once per `part`, as <model>_<part>.

    `convert` runs the phases; each leaves what it found here for the ones after it."""

    # what _find_files finds
    csv: Path  # the spec's sheet, or the first segment's
    coefs: Coefficients
    segments: list[dict]  # those that have a spec or a column of a spec each: their SPEC, COEFFICIENTS and NAME
    segment_column: str | None  # the chooser's column that holds a segment

    def __init__(self, shared: Import, planned: Planned, line: ModelLine, part: str | None = None):
        self.cfgs, self.tables, self.report, self.folder = shared.cfgs, shared.tables, shared.report, shared.folder
        self.origins: dict[str, str] = shared.wiring["origin"]
        self.asim, self.model, self.part = planned.asim, planned.model, part
        self.line = line  # its line of the report, where its rows are counted
        self.label = line.step
        self.unit: str = planned.entry["choosers"]
        over, yml = planned.over, planned.yml
        self.whole = yml  # its yaml with every part's files
        if "SPEC" not in yml and "SPECIFICATION" in yml:  # ARC's trip_departure_choice names it so
            yml = {**yml, "SPEC": yml["SPECIFICATION"]}
        if part:
            mine = parts_of(over, yml)[part] or {}
            over = {**over, "spec": {**(over.get("spec") or {}), **(mine.get("spec") or {})}}
            yml = {**yml, **(yml.get("SPEC_SEGMENTS") or {}).get(part, {})}  # this part's SPEC and COEFFICIENTS
        self.folder.later[self.label] = {column for table in PERSONS_MERGED for column in self.tables.later(table)}
        self.over: dict = over  # what wiring.yaml says of it
        self.yml: dict = yml
        self.constants: dict = {**self.cfgs.yaml("constants"), **(yml.get("CONSTANTS") or {})}
        self.names: dict[str, str] = {}  # a column that the spec names and its chooser does not hold -> ns.column
        self.prepare: dict = {}  # the columns that the spec's prepare: makes
        self.attributes: dict[str, str] = {}  # a mode choice's preprocessor
        self.flags: dict = {}  # what a mode choice's expressions ask of ActivitySim's tables
        self.skipped: list = []  # the rows of the preprocessor that were not converted

    def convert(self) -> None:
        """Write the model's spec and coefficients. Raises (UNREADABLE) why it cannot be converted."""
        if self.over.get("cdap"):
            return self._cdap()
        if self.over.get("accessibility"):
            return self._accessibility()
        if self.over.get("probabilities"):
            return self._probabilities()
        if self.over.get("vehicle_types"):
            self._vehicle_types()
        if self.over.get("vehicle_levels"):
            if self.tables.fleet is None:
                raise ImportError_("it chooses among the vehicles that vehicle_type_choice makes")
            self.line.with_ = {"levels": self.tables.fleet.levels, "keep": self.tables.fleet.kept}  # kept: filled later
        self._find_files()
        self._name_columns()
        if self.over.get("mode"):
            self._read_mode_preprocessor()
        else:
            self._read_preprocessor()
        got = self._merged_segments() if self.segments else self._translate(self.csv, self.coefs)
        if self.over.get("mode") and self.unit == "tours":
            self.folder.absent.update(got.absent)
        if self.over.get("destination") is not None:
            self._destination(got)
        if self.over.get("logsum") is not None and self.part:
            self._tdd_logsum(got)
        self._count(self.csv.name, got.rows, got.skipped, got.unavailable)
        self._remark(self.csv.name, got.remarks)
        self._share_columns()
        self._add_prepare(got)
        self._wire(got)
        if got.skipped or self.skipped:
            got.yaml["not_imported"] = _reasons([*self.skipped, *got.skipped])
        self.folder.add_spec(got)
        for column, test in (self.over.get("empties") or {}).items():
            self.tables.emptied[column] = ast.parse(test, mode="eval").body

    def _remark(self, file: str, remarks: list[tuple[str, str]]) -> None:
        """What the report says of rows of one file, once for all the rows that it is said of."""
        rows: dict[str, list[str]] = {}
        for label, remark in remarks:
            rows.setdefault(remark, []).append(label)
        self.report.notes += [f"{file}, {', '.join(labels)}: {remark}" for remark, labels in rows.items()]

    def _count(self, file: str, rows: int, skipped: list, unavailable: Iterable[imp.Unavailable] = ()) -> None:
        """The rows of one file, in the report."""
        self.line.rows += rows
        self.line.unconverted += len(skipped)
        self.report.add_rows(self.asim, file, skipped)
        self.report.unavailable += [(self.asim, file, u) for u in unavailable]

    # ---- models that are not one spec
    def _cdap(self) -> None:
        names = self.tables.names_for(self.unit)
        indiv, n_inter, self.line.with_ = cdap.import_cdap(
            self.yml, self.cfgs, constants=self.constants, names=names, folder=self.folder
        )
        self._count(str(self.yml["INDIV_AND_HHSIZE1_SPEC"]), indiv.rows, indiv.skipped)
        self.line.note = f"{n_inter} interaction rows; cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv"

    def _accessibility(self) -> None:
        csv = self.cfgs.path("accessibility.csv")
        if csv is None:
            raise ImportError_("accessibility.csv not found")
        spec, skipped, rows = accessibility.import_accessibility(
            csv, self.cfgs.constants.plain_for(self.constants, "accessibility"), model=self.label
        )
        self._count(csv.name, rows, skipped)
        if skipped:
            spec["not_imported"] = _reasons(skipped)
        self.folder.add(self.label, spec, "from ActivitySim's accessibility.csv")

    def _probabilities(self) -> None:
        """A model that draws from a table of observed shares (trip_purpose, trip_scheduling): there are no
        utilities, so the spec is the preprocessor's columns and a probabilities: block over that table."""
        spec, yml = self.over["probabilities"], self.yml
        name = yml.get(spec["file"]) or spec.get("default")  # a config that leaves the key out: ActivitySim's file name
        src = self.cfgs.path(name)
        if src is None:
            raise ImportError_(f"{name} is not in the configs folders")
        derived: dict = dict(spec.get("prepare") or {})
        skipped: list = []
        pre_csv = self.cfgs.path((yml.get("preprocessor") or {}).get("SPEC"))
        if pre_csv is not None:
            result = self.tables.preprocess(expression_rows(pre_csv), self.unit, yml.get("CONSTANTS"))
            derived = {**result.columns, **derived}
            skipped = result.skipped
            self._count(pre_csv.name, result.rows, skipped)
        self.folder.add_file(src.name, src.read_bytes())
        if "pairs" in spec:
            self._note_missing_pairs(src, *spec["pairs"])
        out: dict = {"model": self.label, "unit": self.unit}
        if derived:
            out["prepare"] = {"derived": derived}
        out["probabilities"] = {"table": src.name, **{k: v for k, v in spec.items() if k in ("match", "between")}}
        if skipped:
            out["not_imported"] = _reasons(skipped)
        self.folder.add(self.label, out, f"from ActivitySim's {src.name}", folded=True)
        self.line.note = f"{src.name} copied as the table of shares"
        self.line.with_ = {k: yml[v] for k, v in (spec.get("with") or {}).items() if v in yml}

    def _note_missing_pairs(self, table: Path, first: str, second: str) -> None:
        """The pairs of two columns' values that a table of shares has no rows for: a trip of one stops the run."""
        rows = pl.read_csv(table, comment_prefix="#", infer_schema=False)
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
        self.segments = [{**e, "SPEC": e.get("SPEC") or name} for e in listed]
        csv = cfgs.path(name)
        if csv is None:
            raise ImportError_("no single SPEC csv (segmented or kind-specific models are imported with their wiring)")
        self.csv = csv
        files = [yml.get(k) for k in ("COEFFICIENTS", "COEFFICIENT_TEMPLATE", "LEGACY_COEFFICIENTS")]
        files += [e.get(k) for e in self.segments for k in ("SPEC", "COEFFICIENTS")]
        if missing := [name for name in files if name and cfgs.path(name) is None]:
            raise ImportError_(
                f"{', '.join(missing)} not found in the configs folders (a folder that this one inherits from? --configs-dir)"
            )
        # ARC's legacy file is a template too: a column of numbers per segment, read by name inside an `@` expression
        template = yml.get("COEFFICIENT_TEMPLATE") or yml.get("LEGACY_COEFFICIENTS")
        if template and not over.get("segment"):
            raise ImportError_("a coefficient template needs the column that segments it (wiring.yaml segment:)")
        self.coefs = Coefficients.read(cfgs.path(yml.get("COEFFICIENTS")), cfgs.path(template), over.get("segment"))
        settings = {k: v for k, v in cfgs.settings().items() if isinstance(v, (int, float, str, bool))}
        self.constants |= {f"setting:{k}": v for k, v in settings.items()}

    def _name_columns(self) -> None:
        """What the spec's plain column names read, where that is not the chooser's own column."""
        cfgs, yml, over = self.cfgs, self.yml, self.over
        names = {**self.tables.names_for(self.unit, over.get("merged")), **(over.get("names") or {})}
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
        if self.part in alts_pre:
            alts_pre = alts_pre[self.part]
        elif "SPEC" not in alts_pre:
            # the tours' parts share one alternatives table: a part with no preprocessor reads what another part's makes
            alts_pre = next((v for v in alts_pre.values() if isinstance(v, dict) and "SPEC" in v), {})
        if (alts_csv := cfgs.path(alts_pre.get("SPEC"))) is not None:
            rows = expression_rows(alts_csv)
            made = self.tables.preprocess(rows, "tdd_alts", yml.get("CONSTANTS"), adds=["duration"])
            self.tables.need("tdd_alts", made.columns)
            names |= {c: f"alt.{c}" for c in made.columns}
            self.report.add_rows(self.asim, str(alts_pre["SPEC"]), made.skipped)
        alt_file = cfgs.path(over.get("alternative_columns"))
        if alt_file is not None:  # an alternatives table: its columns are the alternative's
            header = alt_file.read_text(encoding="utf-8").splitlines()[0]
            names |= {c.strip(): f"alt.{c.strip()}" for c in header.split(",")}
        self.names = names

    def _read_preprocessor(self) -> None:
        """The preprocessor's rows as columns of the chooser."""
        over, yml = self.over, self.yml
        pre = yml.get("preprocessor") or yml.get("PREPROCESSOR") or {}  # ARC's trip_departure_choice writes it so
        csv = self.cfgs.path(pre.get("SPEC"))
        if csv is None:
            return
        windows = over.get("windows") or {"gives": {}}
        zones = self.cfgs.path("accessibility.csv")
        rows, earlier = expression_rows(csv), over.get("escorting")  # the choices of the stages before a stage
        result = self.tables.preprocess(
            self._with_overlaps(rows, windows["gives"]) if earlier is None else escorting.as_columns(rows),
            self.unit,
            yml.get("CONSTANTS"),
            adds=[*windows["gives"].values(), *(earlier or [])],
            links=None if earlier is None else escorting.WHO,
            settle=earlier is not None,
            skim_ends=tuple(over["skim_ends"].values()) if over.get("skim_ends") else None,
            skim_pairs={k: (v[0], v[1]) for k, v in (over.get("skim_pairs") or {}).items()},
            skip={*windows.get("skip", []), *(over.get("skip") or [])},
            periods=Periods.read(self.cfgs),
            accessibility=set(targets(zones)) if zones else set(),
            choosers=self._choosers(),
        )
        self.prepare = result.columns
        if earlier is not None:
            result.rows = len([expr for _, expr in rows if expr])
            self._escorting(earlier)
        links = self.tables.names_for(self.unit)
        for column in result.derived:  # a column that the preprocessor makes hides the person's of the same name
            if column in links and self.names.get(column) == links[column]:
                del self.names[column]
        self._count(csv.name, result.rows, result.skipped)
        self.skipped += result.skipped

    def _with_overlaps(self, rows: list[tuple[str, str]], gives: dict[str, str]) -> list[tuple[str, str]]:
        """The rows with the columns of a python hook in place of the texts they stand for. A row that makes something
        else of one under the same name (_HH_OVERLAPS['aa']/2.25) gets a name of its own, which the spec then reads."""
        out, renamed = [], dict[str, str]()
        for target, expr in rows:
            for name, new in renamed.items():
                expr = re.sub(rf"\b{name}\b", new, expr)
            for text, column in gives.items():
                expr = expr.replace(text, column)
            if target in gives.values() and expr != target:
                renamed[target] = f"{target}_scaled"
                self.names[target] = f"chooser.{renamed[target]}"
            out.append((renamed.get(target, target), expr))
        return out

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
        plain, spec = {**earlier, **self.prepare}, [self.csv.read_text(encoding="utf-8")]
        columns, note = escorting.wrapped(plain, hours)
        self.prepare = imp.reached(columns, spec)
        line = f"school_escorting: {note}"  # once for its three choices
        if self.prepare != imp.reached(plain, spec) and line not in self.report.notes:
            self.report.notes.append(line)

    def _read_mode_preprocessor(self) -> None:
        """A mode choice's preprocessor: its rows are attributes that read the skims' zones."""
        mode, tours = self.over["mode"], self.unit == "tours"
        self.flags = {
            "_DF_IS_TOUR": tours,
            "_HAVE_PARENT_TOURS": tours,
            # a trip's own columns: a stop's two logsums read them there too, and not the ends of the logsum's leg
            "reindex:land_use:df[orig_col_name]": "orig" if tours else "link:origin",
            "reindex:land_use:df[dest_col_name]": "dest" if tours else "link:destination",
            "has:tour_category": tours,
            "has:start": tours,
            "has:end": tours,
            "has:land_use.access_dist_transit": "access_dist_transit" in self.tables.columns.get("zones", []),
            "lognormal_sd_zero": True,  # waits are their means, as the starter does
            **mode.get("flags", {}),
        }
        csv = self.cfgs.path((self.yml.get("preprocessor") or {}).get("SPEC"))
        reach: dict[str, str] = {}
        of_vehicles: dict[str, str] = {}
        if csv is not None:
            rows = expression_rows(csv)
            if self.label == "tour_mode_choice" and "home_zone_id" in dict(rows).get("origin", ""):
                self.report.notes.append(
                    f"atwork_subtour_destination: the rows of {csv.name} that read the zone `origin` read where the "
                    "subtour starts, the workplace. ActivitySim reads the person's home there while it chooses the "
                    "subtour's destination, though not in the subtour's mode choice"
                )
            rows, of_vehicles = self._vehicle_columns(rows)
            translator = Translator(
                self.constants,
                {**self.names, **mode.get("names", {}), **{c: f"chooser.{c}" for c in of_vehicles}},
                flags=self.flags,
                coefficients=self.coefs.expressions(),  # ARC's reads some
            )
            made = imp.import_preprocessor(
                rows, translator, mode.get("skip", [])
            )  # skip: the prepare: block gives them
            if tours:
                self.folder.not_tour.update(made.not_tour)
                self.folder.absent.update(made.absent)
            self._count(csv.name, len(made.attributes) + len(made.skipped), made.skipped)
            self._remark(csv.name, made.remarks)
            self.skipped += made.skipped
            self.attributes, reach = made.attributes, made.reach
        if not tours:
            self.folder.logsum_columns[self.label] = {
                name: mode["stop_destination"].replace("*", path.partition(".")[2])
                for name, path in reach.items()
                if path.startswith("destination.")
            }
        self.prepare = {**reach, **(mode.get("prepare") or {}), **of_vehicles}
        if "value_of_time" not in self.tables.all_columns("persons"):  # ARC has none
            if "person.value_of_time" in self.prepare.get("value_of_time", ""):
                del self.prepare["value_of_time"]

    def _vehicle_columns(self, rows: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], dict[str, str]]:
        """The rows of a mode choice's preprocessor that read the household's vehicles are columns of the chooser. Returns
        the other rows, and those columns that they or the spec read."""
        tables, fleet = self.tables, self.tables.fleet
        mine = fleet.rows(rows) if fleet is not None else []
        if fleet is None or not mine:
            return rows, {}
        others = [row for row in rows if row not in mine]
        text = "\n".join([self.csv.read_text(encoding="utf-8"), *(expr for _, expr in others)])
        given = self.over["mode"].get("prepare") or {}

        def columns(lacks: Iterable[str]) -> dict[str, str]:
            made = tables.preprocess(mine, self.unit, self.yml.get("CONSTANTS"), adds=given, lacks=lacks)
            if not lacks:
                self._count(self.csv.name, made.rows, made.skipped)
                self.skipped += made.skipped
            return imp.reached(made.columns, [text])

        if self.unit == "tours":  # a logsum of a tour that is not made yet, or has no vehicle, reads them otherwise
            self.folder.logsum_columns[self.label] = columns([*fleet.columns["tours"], *fleet.defs])
        return others, columns([])

    # ---- a spec: its terms
    def _translate(
        self, csv: Path, coefs: Coefficients, sheet: pl.DataFrame | None = None, column: str | None = None
    ) -> imp.Imported:
        """A spec's file. sheet: its rows, if they are not as the file has them; column: the only one to read."""
        return imp.import_spec(
            imp.read_spec(csv) if sheet is None else sheet,
            coefs,
            alternatives=[column] if column else None,
            model=self.label,
            unit=self.unit,
            constants=self.constants,
            names=self.names,
            nests=self.yml.get("NESTS"),
            header=f"from ActivitySim's {csv.name}",
            derived=self.attributes,
            flags={**{f"has:{column}": True for column in self.tables.all_columns(self.unit)}, **self.flags},
            od=(self.over.get("mode") or {}).get("od"),
            numbers=self.tables.numbers(self.unit),
            members=lambda cond: self.tables.count_members(cond, self.constants, self._choosers()),
            missing=self.tables.missing(self.unit),
            blanks=blank_with(self.prepare, self.tables.lookups()),
        )

    def _merged_segments(self) -> imp.Imported:
        """A spec per value of a chooser column, merged into one with coefficients indexed by that column."""
        by = str(self.segment_column)
        sheet: pl.DataFrame | None = None
        numbers: dict[str, dict[str, float]] = {}
        if self.over.get("column_segments"):  # the columns hold numbers: each row's number is a coefficient of its own
            sheet, numbers = imp.name_cells(imp.read_spec(self.csv), [e["NAME"] for e in self.segments])
        parts: dict[str, imp.Imported] = {}
        for e in self.segments:
            csv, column = self.cfgs.path(e["SPEC"]), None
            assert csv is not None  # _find_files looked for each
            coefs = Coefficients.read(self.cfgs.path(e.get("COEFFICIENTS")))
            if numbers:
                coefs = Coefficients(numbers[e["NAME"]])
            if self.over.get("segment_columns"):  # the spec column of this segment
                column = e.get("NAME")
            one = self._translate(csv, coefs, sheet, column)
            if column:  # every segment's column is the one alternative, alt
                one.rename_alternatives({column: "alt"})
            parts[str(e.get(by, e.get(by.upper(), e.get("NAME"))))] = one
        merged, table = segments.combine(
            {value: one.yaml for value, one in parts.items()},
            {value: one.coefficients for value, one in parts.items()},
            f"chooser.{by}",
        )
        skipped: list = []
        for one in parts.values():  # the rows a segment could not convert, each once
            skipped += [s for s in one.skipped if s not in skipped]
        return imp.Imported(
            merged,
            table,
            skipped,
            rows=sum(one.rows for one in parts.values()),
            unavailable=[u for one in parts.values() for u in one.unavailable],
            header=next(iter(parts.values())).header,
        )

    # ---- a spec: what ActivitySim's engine makes for it
    def _destination(self, got: imp.Imported) -> None:
        """A destination choice, with its sample's spec in a file of its own."""
        sample_csv = self.cfgs.path(self.yml.get("SAMPLE_SPEC"))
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
                sample.yaml["not_imported"] = _reasons(sample.skipped)
            self._count(sample_csv.name, sample.rows, sample.skipped, sample.unavailable)
            self.folder.add(f"{self.model}_sample", sample.yaml, sample.header)

    def _trip_destination(self, got: imp.Imported, sample: imp.Imported | None) -> bool:
        """A stop's destination: the trip's purposes and two logsums. Returns whether it corrects for its sample."""
        corrected = location.trip_destination(got, self.yml, self.cfgs)
        top = location.trip_top_keys(self.yml, self.model)
        if any("ov." in u for u in got.yaml.get("utilities", [])):  # ARC's op_skims: origin to the primary destination
            top["od"]["via"] = top["od"]["primary"]
        got.insert(top)
        got.insert({"logsum_inputs": {"trip_mode_back": {"origin": "alt.zone_id"}}}, after="logsums")
        if sample is not None:
            location.trip_destination(sample, self.yml, self.cfgs)
            sample.insert({k: top[k] for k in ("alternatives_from", "od")})
            sample.yaml["model"] = f"{self.model}_sample"
            sample.yaml["coefficients"] = f"{self.model}_sample.csv"  # its rows carry numbers, named by their labels
            self.folder.add_file(f"{self.model}_sample.csv", sample.coefficients)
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
        got.insert(top)
        block, inputs = self._logsum_chooser(self.over["destination"])
        self.prepare = {**block, **self.prepare}
        segment = yml.get("CHOOSER_SEGMENT_COLUMN_NAME")
        if self.unit == "persons" and segment and segment not in self.tables.columns.get("persons", []):
            if segment in self.tables.columns.get("households", []):  # as persons_merged has it
                self.prepare = {segment: f"household.{segment}", **self.prepare}
        if inputs:
            got.insert({"logsum_inputs": {next(iter(top["logsums"])): inputs}}, after="logsums")
        if sample is not None:
            location.destination(sample, yml, cfgs, selector=selector)
            sample.insert({k: top[k] for k in ("alternatives_from", "od")})
            sample.yaml["model"] = f"{self.model}_sample"
            sample.yaml["coefficients"] = f"{self.model}.csv"
            sample_only = sample.coefficients.filter(~pl.col("name").is_in(got.coefficients["name"].to_list()))
            if not sample_only.is_empty():
                # a sample spec with rows of its own (ARC's, named by their labels): their numbers go in the file too
                got.coefficients = pl.concat([got.coefficients, sample_only], how="diagonal_relaxed")
        return corrected

    def _tdd_logsum(self, got: imp.Imported) -> None:
        """A tour's logsum, computed for each start and end hour (tdd), as ActivitySim does with LOGSUM_SETTINGS."""
        if not self.yml.get("LOGSUM_SETTINGS"):
            return
        self.tables.need("tdd_alts", scheduling.tdd_columns(self.cfgs, list(parts_of(self.over, self.whole))))
        has_segments = self.cfgs.path(scheduling.SEGMENTS_FILE) is not None
        if not scheduling.logsum(got, self.yml, str(self.part), segments=has_segments):
            return
        block, _ = self._logsum_chooser(self.over["logsum"])
        block["tour_purpose"] = "tour_type"
        if "univ" in (self.yml.get("TOUR_SPEC_SEGMENTS") or {}):  # the logsum's coefficients of university students
            block["tour_purpose"] = "where(tour_type == 'school' and person.is_university, 'univ', tour_type)"
        self.prepare = {**block, **self.prepare}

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
        if not self.yml.get("LOGSUM_SETTINGS") and "chooser.mode_choice_logsum" in str(got.yaml):
            # ActivitySim computes mode_choice_logsum only for a model with LOGSUM_SETTINGS; elsewhere the column is not
            # there to read, and a row that reads it can only be evaluated as nothing
            got.yaml = _replace_text(got.yaml, "chooser.mode_choice_logsum", "0")
            self.report.notes.append(
                f"{self.asim}: reads mode_choice_logsum without LOGSUM_SETTINGS (ActivitySim does not set it): read as 0"
            )
        if rename := over.get("alternatives_rename"):
            got.rename_alternatives(rename)
            if rename.get("alt") == "tdd" and "duration" not in self.tables.all_columns("tdd_alts"):
                self.tables.need("tdd_alts", {"duration": "end - start"})  # tour scheduling reads alt.duration
        for name in over.get("copy") or []:  # files a step reads that no spec names
            self._copy(name, "copy")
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
            self._copy(name, "files")

    def _copy(self, name: str, key: str) -> None:
        """A file that the step reads, beside its spec. key: what names it in wiring.yaml."""
        src = self.cfgs.path(name)
        if name in self.folder:  # the import has made it of the file
            return
        if src is not None:
            self.folder.add_file(name, src.read_bytes())
        elif name in scheduling.GENERATED:  # ActivitySim's python makes it, not a config file
            self.folder.add_file(name, scheduling.GENERATED[name](self.cfgs))
        else:
            self.report.notes.append(f"{self.asim}: {name} (wiring.yaml {key}:) is not in the configs folders")


def _reasons(skipped: list) -> list[str]:
    """The rows that were not converted, for not_imported: in a spec, on which lint fails."""
    return [f"{label}: {why}" for label, _expr, why in skipped]


def _bracketed(test: str) -> str:
    """A condition, to put an `and` beside."""
    return f"({test})" if " or " in test else test


def _replace_text(spec: dict, old: str, new: str) -> dict:
    """The spec with `old` replaced by `new` in every string."""
    return imp.change_strings(spec, lambda text: text.replace(old, new))
