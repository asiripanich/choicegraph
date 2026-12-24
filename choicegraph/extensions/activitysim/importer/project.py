"""A whole ActivitySim configs folder -> a choicegraph project folder, and a report of what was left.

    choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...]

settings.yaml's `models:` is the run order. Each model with a step in ../models.yaml becomes
`use: activitysim.<model>` with its spec and coefficients imported (spec.py); the others
are listed in the report. A step whose spec has rows the importer could not convert carries
`not_imported:`, so `choicegraph lint` fails until those are written by hand: the report
(import_report.md) lists each row with the reason.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import polars as pl
import yaml

from choicegraph._yaml import load_yaml
from choicegraph.core.extensions import find_step
from choicegraph.errors import SpecError

from . import accessibility, cdap, location, scheduling, segments, unread
from . import spec as imp
from .annotate import LINKS
from .coefficients import Coefficients
from .configs import Configs, extension_yaml
from .outputs import STEPS as OUTPUTS
from .outputs import add_outputs
from .periods import MTC, Periods
from .report import ModelLine, Report
from .tables import CHOOSER_PARENTS, Tables, read_tables, targets
from .translator import UNREADABLE, ImportError_, Translator


def outputs(entry: dict) -> list[str]:
    """The columns a model writes on its choosers (models.yaml `as:`)."""
    as_ = entry.get("as")
    if isinstance(as_, dict):
        return [str(k) for k in as_]
    return [str(as_)] if as_ else []


@dataclass
class Planned:
    """A model of settings.yaml that becomes a step."""

    asim: str  # ActivitySim's name
    model: str  # the extension's model, or "" for a step the extension ships whole
    over: dict  # what wiring.yaml says of the model
    yml: dict  # its yaml, whose name may be wiring.yaml's, ActivitySim's or the extension's


def import_project(config_dirs: list, out: str | Path, name: str | None = None) -> Report:
    cfgs = Configs(config_dirs)
    out = Path(out)
    settings = cfgs.settings()
    if not settings.get("models"):
        where = ", ".join(str(d) for d in cfgs.dirs)
        missing = "settings.yaml lists no models" if cfgs.path("settings.yaml") else "there is no settings.yaml"
        inside = sorted(f.parent for f in cfgs.dirs[0].glob("*/settings.yaml"))
        hint = ", such as " + " or ".join(map(str, inside[:3])) if inside else ""
        raise SpecError(f"nothing to import: {missing} in {where}. Give the folder that holds settings.yaml{hint}")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise SpecError(f"{out} already exists and is not empty: give a new folder name")
    report = Report()
    wiring = load_yaml(_wiring_text(cfgs))
    ext = extension_yaml("models.yaml")["models"]
    name = name or re.sub(
        r"\W+", "_", cfgs.dirs[0].parent.name if cfgs.dirs[0].name == "configs" else cfgs.dirs[0].name
    )
    tables = read_tables(cfgs, settings, report)

    plan: list[Planned] = []
    for asim in settings.get("models") or []:
        if asim in OUTPUTS:  # made last (add_outputs)
            continue
        if asim in wiring["covered"]:
            report.models.append(ModelLine(asim, "", 0, 0, f"covered: {wiring['covered'][asim]}"))
            continue
        model = wiring["aliases"].get(asim, asim)
        if asim in (wiring.get("extension_steps") or {}):  # a step the extension ships whole, not a spec
            model = ""
        elif model not in ext:
            report.models.append(ModelLine(asim, "", 0, 0, "no choicegraph step for this model yet"))
            continue
        over = (wiring.get("models") or {}).get(model, {})
        yml = cfgs.yaml(over.get("yaml") or asim) or cfgs.yaml(asim) or cfgs.yaml(model)
        plan.append(Planned(asim, model, over, yml))

    written: dict[str, list[str]] = {}  # table -> the columns models write
    for model in (p.model for p in plan if p.model):
        table = ext[model]["choosers"]
        written.setdefault(table, []).extend(c for c in outputs(ext[model]) if c not in written.get(table, []))
    tables.models_write(written)

    assigns: dict[str, set[tuple[str, str]]] = {}  # model -> the (table, column) pairs its own annotate files give
    for p in plan:  # annotate_persons: and annotate_households: blocks of a model's yaml
        if not p.model:
            continue
        for key, table in (("annotate_persons", "persons"), ("annotate_households", "households")):
            csv = cfgs.path((p.yml.get(key) or {}).get("SPEC"))
            if csv is not None:
                assigns.setdefault(p.asim, set()).update(tables.add_annotate(table, str(p.yml[key]["SPEC"]), csv))
    tables.run_annotate_files(cfgs, settings, report)

    models_dir = out / "packages" / "activitysim" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    shared = Import(cfgs, tables, report, wiring, models_dir)
    steps = []
    before: set[tuple[str, str]] = set()
    for p in plan:
        asim, model, over = p.asim, p.model, p.over
        tables.assigned |= before  # a model's preprocessor runs before its own annotate files
        before = assigns.get(asim, set())
        if not model:  # extension_steps: in wiring.yaml; max_iterations is the model's MAX_ITERATIONS setting
            pstep = copy.deepcopy(wiring["extension_steps"][asim])
            tries = p.yml.get("MAX_ITERATIONS")
            if tries is not None and "max_iterations" in (pstep.get("with") or {}):
                pstep["with"]["max_iterations"] = int(tries)
            shipped = find_step(pstep["use"])
            assert shipped is not None, pstep["use"]  # wiring.yaml names the extension's own steps
            report.models.append(
                ModelLine(asim, pstep["use"], 0, 0, "a step the extension ships: " + shipped.description)
            )
            steps.append(pstep)
            continue
        same = over.get("same_as")
        if same and any(other.model == same for other in plan):  # one spec for both, as ActivitySim runs one yaml twice
            report.models.append(ModelLine(asim, model, 0, 0, f"uses the spec of {same}"))
            steps.append({"use": f"activitysim.{model}", "spec": f"models/{same}.yaml"})
            continue
        for part in _parts_of(over, p.yml) or [None]:  # a model ActivitySim segments into specs: one step each
            label = f"{model}_{part}" if part else model
            line = ModelLine(asim, label, 0, 0)
            try:
                _Model(shared, p, line, part).convert()
            except UNREADABLE as exc:
                _stub(models_dir / f"{label}.yaml", label, ext[model]["choosers"], str(exc))
                line.note = f"not imported: {exc}"
            report.models.append(line)
            tables.done.setdefault(ext[model]["choosers"], set()).update(outputs(ext[model]))
            step: dict = {"use": f"activitysim.{model}", "spec": f"models/{label}.yaml"}
            if line.with_:
                step["with"] = line.with_
            steps.append({**step, **(over.get("step") or {})})
    _write_project(out, name, tables, steps, cfgs, report)
    unread.notes(cfgs, {p.asim: p.yml for p in plan}, report)
    report.constants = cfgs.constants.finish(out)  # constants.yaml: the numbers the written files read as c.name
    add_outputs(out, cfgs, settings, tables, report)
    report.write(out)
    return report


def _parts_of(over: dict, yml: dict) -> dict:
    """The specs a model is imported as, one step each: wiring.yaml's parts:, or, for a config that gives a spec
    per tour type (SPEC_SEGMENTS) and no SPEC of its own, one part per type that picks its tours."""
    if over.get("parts"):
        return over["parts"]
    if yml.get("SPEC") or not isinstance(yml.get("SPEC_SEGMENTS"), dict):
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
    folder: Path  # the project's models folder


class _Model:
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
        self.origins: dict[str, str] = shared.wiring.get("origin") or {}
        self.asim, self.model, self.part = planned.asim, planned.model, part
        self.line = line  # its line of the report, where its rows are counted
        self.label = line.step
        self.unit: str = extension_yaml("models.yaml")["models"][planned.model]["choosers"]
        over, yml = planned.over, planned.yml
        if "SPEC" not in yml and "SPECIFICATION" in yml:  # ARC's trip_departure_choice names it so
            yml = {**yml, "SPEC": yml["SPECIFICATION"]}
        if part:
            mine = _parts_of(over, yml)[part] or {}
            over = {**over, "spec": {**(over.get("spec") or {}), **(mine.get("spec") or {})}}
            yml = {**yml, **(yml.get("SPEC_SEGMENTS") or {}).get(part, {})}  # this part's SPEC and COEFFICIENTS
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
        self._find_files()
        self._name_columns()
        if self.over.get("mode"):
            self._read_mode_preprocessor()
        else:
            self._read_preprocessor()
        got = self._merged_segments() if self.segments else self._translate(self.csv, self.coefs)
        if self.over.get("destination") is not None:
            self._destination(got)
        if self.over.get("logsum") is not None and self.part:
            self._tdd_logsum(got)
        self._count(self.csv.name, got.rows, got.skipped, got.unavailable)
        self._share_columns()
        self._add_prepare(got)
        self._wire(got)
        if got.skipped or self.skipped:
            got.yaml["not_imported"] = _reasons([*self.skipped, *got.skipped])
        got.write(self.folder, self.label)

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
        (self.folder / f"{self.label}.yaml").write_text(
            "# from ActivitySim's accessibility.csv\n" + imp.dump_yaml(spec)
        )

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
            result = self.tables.preprocess(pre_csv, self.unit, yml.get("CONSTANTS"))
            derived = {**result.columns, **derived}
            skipped = result.skipped
            self._count(pre_csv.name, result.rows, skipped)
        (self.folder / src.name).write_bytes(src.read_bytes())
        out: dict = {"model": self.label, "unit": self.unit}
        if derived:
            out["prepare"] = {"derived": derived}
        out["probabilities"] = {"table": src.name, **{k: v for k, v in spec.items() if k in ("match", "between")}}
        if skipped:
            out["not_imported"] = _reasons(skipped)
        (self.folder / f"{self.label}.yaml").write_text(
            f"# from ActivitySim's {src.name}\n" + yaml.dump(out, sort_keys=False, width=110)
        )
        self.line.note = f"{src.name} copied as the table of shares"
        self.line.with_ = {k: yml[v] for k, v in (spec.get("with") or {}).items() if v in yml}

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
        names = {**self.tables.names_for(self.unit), **(over.get("names") or {})}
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
            made = self.tables.preprocess(alts_csv, "tdd_alts", yml.get("CONSTANTS"), adds=["duration"])
            self.tables.need("tdd_alts", made.columns)
            names |= {c: f"alt.{c}" for c in made.columns}
            self.report.add_rows(self.asim, str(alts_pre["SPEC"]), made.skipped)
        alt_file = cfgs.path(over.get("alternative_columns"))
        if alt_file is not None:  # an alternatives table: its columns are the alternative's
            names |= {c.strip(): f"alt.{c.strip()}" for c in alt_file.read_text().splitlines()[0].split(",")}
        self.names = names

    def _read_preprocessor(self) -> None:
        """The preprocessor's rows as columns of the chooser."""
        over, yml = self.over, self.yml
        pre = yml.get("preprocessor") or yml.get("PREPROCESSOR") or {}  # ARC's trip_departure_choice writes it so
        csv = self.cfgs.path(pre.get("SPEC"))
        if csv is None:
            return
        windows = over.get("windows") or {}
        zones = self.cfgs.path("accessibility.csv")
        result = self.tables.preprocess(
            csv,
            self.unit,
            yml.get("CONSTANTS"),
            adds=windows.get("adds", []),
            skim_ends=tuple(over["skim_ends"].values()) if over.get("skim_ends") else None,
            skim_pairs={k: (v[0], v[1]) for k, v in (over.get("skim_pairs") or {}).items()},
            skip={*windows.get("skip", []), *(over.get("skip") or [])},
            periods=Periods.read(self.cfgs),
            accessibility=set(targets(zones)) if zones else set(),
        )
        self.prepare = result.columns
        links = self.tables.names_for(self.unit)
        for column in result.derived:  # a column that the preprocessor makes hides the person's of the same name
            if column in links and self.names.get(column) == links[column]:
                del self.names[column]
        self._count(csv.name, result.rows, result.skipped)
        self.skipped += result.skipped

    def _read_mode_preprocessor(self) -> None:
        """A mode choice's preprocessor: its rows are attributes that read the skims' zones."""
        mode, tours = self.over["mode"], self.unit == "tours"
        self.flags = {
            "_DF_IS_TOUR": tours,
            "_HAVE_PARENT_TOURS": tours,
            "reindex:land_use:df[dest_col_name]": "dest",
            "reindex:land_use:df[orig_col_name]": "orig",
            "has:tour_category": tours,
            "has:start": tours,
            "has:end": tours,
            "has:land_use.access_dist_transit": "access_dist_transit" in self.tables.columns.get("zones", []),
            "lognormal_sd_zero": True,  # waits are their means, as the starter does
            **mode.get("flags", {}),
        }
        csv = self.cfgs.path((self.yml.get("preprocessor") or {}).get("SPEC"))
        reach: dict[str, str] = {}
        if csv is not None:
            translator = Translator(
                self.constants,
                {**self.names, **mode.get("names", {})},
                flags=self.flags,
                coefficients=self.coefs.expressions(),  # ARC's reads some
            )
            made = imp.import_preprocessor(csv, translator, mode.get("skip", []))  # skip: the prepare: block gives them
            if tours:
                self.tables.not_tour.update(made.not_tour)
            self._count(csv.name, len(made.attributes) + len(made.skipped), made.skipped)
            self.skipped += made.skipped
            self.attributes, reach = made.attributes, made.reach
        self.prepare = {**reach, **(mode.get("prepare") or {})}
        if "value_of_time" not in self.tables.all_columns("persons"):  # ARC has none
            if "person.value_of_time" in self.prepare.get("value_of_time", ""):
                del self.prepare["value_of_time"]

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
            flags=self.flags,
            od=(self.over.get("mode") or {}).get("od"),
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
            (self.folder / f"{self.model}_sample.yaml").write_text(sample.text())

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
            sample.coefficients.write_csv(self.folder / f"{self.model}_sample.csv")
        return corrected

    def _zone_destination(self, got: imp.Imported, sample: imp.Imported | None) -> bool:
        """A person's or a tour's destination: the size term and the tour mode choice's logsum of each zone. Returns
        whether it corrects for its sample."""
        cfgs, yml = self.cfgs, self.yml
        if yml.get("DEST_CHOICE_LOGSUM_COLUMN_NAME"):
            self.tables.dest_logsum[self.label] = str(yml["DEST_CHOICE_LOGSUM_COLUMN_NAME"])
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
        """A mandatory tour's logsum, computed for each start and end hour (tdd)."""
        self.tables.need("tdd_alts", scheduling.tdd_columns(self.cfgs, list(self.over["parts"])))
        has_segments = self.cfgs.path(scheduling.SEGMENTS_FILE) is not None
        if not scheduling.logsum(got, self.yml, str(self.part), segments=has_segments):
            return
        block, _ = self._logsum_chooser(self.over["logsum"])
        if (tours := self.yml.get("TOUR_SPEC_SEGMENTS")) and any(k != v for k, v in tours.items()):
            univ = next(k for k, v in tours.items() if k != v)  # university students use the school spec
            block["tour_purpose"] = f"where(tour_type == '{tours[univ]}' and person.is_university, '{univ}', tour_type)"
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
        windows = over.get("windows") or {}  # columns a python hook makes (the time windows' overlaps)
        block: dict = {k: windows[k] for k in ("python", "adds") if k in windows}
        derived = {**self._household_columns(got), **(over.get("prepare") or {}), **self.prepare}
        if derived:
            block["derived"] = derived
        if block:
            got.insert({"prepare": block})

    def _wire(self, got: imp.Imported) -> None:
        """What wiring.yaml says of the spec: its origin zone, its alternatives' names, the keys no config file holds
        (filter, files, sequence ...), and the files those keys name, copied beside the spec."""
        over, unit = self.over, self.unit
        if "orig." in str(got.yaml) and "od" not in got.yaml and unit in self.origins:
            got.insert({"od": {"orig": self.origins[unit]}})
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
        if src is not None:
            (self.folder / name).write_bytes(src.read_bytes())
        elif name in scheduling.GENERATED:  # ActivitySim's python makes it, not a config file
            scheduling.GENERATED[name](self.cfgs).write_csv(self.folder / name)
        else:
            self.report.notes.append(f"{self.asim}: {name} (wiring.yaml {key}:) is not in the configs folders")


def _reasons(skipped: list) -> list[str]:
    """The rows that were not converted, for not_imported: in a spec, on which lint fails."""
    return [f"{label}: {why}" for label, _expr, why in skipped]


def _bracketed(test: str) -> str:
    """A condition, to put an `and` beside."""
    return f"({test})" if " or " in test else test


def _wiring_text(cfgs: Configs) -> str:
    """wiring.yaml, whose {period:column} is the skim period of the hour in that column."""
    text = (resources.files(__package__) / "wiring.yaml").read_text()
    periods = Periods.read(cfgs)
    if not periods.ends:
        periods = MTC
    return re.sub(r"\{period:(\w+)\}", lambda m: periods.expression(m[1]), text)


def _replace_text(node, old: str, new: str):
    """The yaml structure with `old` replaced by `new` in every string."""
    if isinstance(node, dict):
        return {k: _replace_text(v, old, new) for k, v in node.items()}
    if isinstance(node, list):
        return [_replace_text(v, old, new) for v in node]
    return node.replace(old, new) if isinstance(node, str) else node


def _insert_after(d: dict, key: str, new: dict) -> dict:
    out: dict = {}
    for k, v in d.items():
        out[k] = v
        if k == key:
            out.update(new)
    return out


def _stub(path: Path, model: str, unit: str, why: str) -> None:
    path.write_text(yaml.dump({"model": model, "unit": unit, "not_imported": [why]}, sort_keys=False, width=110))


def _by_name(models: Path, step: dict) -> str:
    """The name package.yaml lists a step by. What the step says beyond its name goes to the top of
    models/<name>.yaml: the model's spec, or a file of the step's own."""
    model = str(step["use"]).partition(".")[2]
    body = extension_yaml("models.yaml")["models"].get(model) or {}
    spec = Path(str(step.get("spec", ""))).stem
    name = spec if spec and "filter" not in body else model  # as core.decl.StepDecl.label
    head = {
        **({"use": model} if name != model else {}),
        **({"spec": f"{spec}.yaml"} if spec and spec not in (name, body.get("spec")) else {}),
        **({"with": step["with"]} if step.get("with") else {}),
    }
    if head:
        file = models / f"{name}.yaml"
        text = file.read_text() if file.exists() else ""
        file.write_text(yaml.dump(head, sort_keys=False, width=110) + ("\n" + text if text else ""))
    return name


def _write_project(
    out: Path,
    name: str,
    tables: Tables,
    steps: list,
    cfgs: Configs,
    report: Report,
) -> None:
    data = out / "packages" / "activitysim"  # the tables' columns add to the extension's entities.yaml
    data.mkdir(parents=True, exist_ok=True)
    _store_destination_logsums(data / "models", tables, steps)
    _discover_inputs(data / "models", tables)
    _complete_chooser_columns(data / "models", tables)
    entities = tables.entities(report)
    (data / "entities.yaml").write_text(
        "# columns of the input tables (settings.yaml input_table_list) and what models write on them\n"
        + yaml.dump({"entities": entities}, sort_keys=False, width=110)
    )
    (data / "package.yaml").write_text(
        "# ActivitySim's models in the imported project's order. A step's settings and spec are in models/<step>.yaml.\n"
        + yaml.dump(
            {"steps": {"models": [_by_name(data / "models", step) for step in steps]}}, sort_keys=False, width=110
        )
    )
    project: dict = {
        "name": name,
        "run": ["activitysim"],
        "method": "monte_carlo",
        "inputs": tables.inputs,
    }
    taz = cfgs.yaml("network_los").get("taz_skims")
    omx = taz.get("omx") if isinstance(taz, dict) else taz
    if isinstance(omx, str) and "*" in omx:  # a pattern: the files of the example's data folder that it matches
        found = (
            sorted(f.name for f in (cfgs.dirs[0].parent / "data").glob(omx))
            if (cfgs.dirs[0].parent / "data").is_dir()
            else []
        )
        if found:
            project["skims"] = {"store": "skims", "omx": found}
            report.notes.append(
                f"network_los taz_skims is the pattern {omx}: it matched {', '.join(found)} next to the configs"
            )
        else:
            report.notes.append(
                f"network_los taz_skims is the pattern {omx}: name the skims files under skims: in project.yaml"
            )
    elif isinstance(omx, str):
        project["skims"] = omx
    los = cfgs.yaml("network_los")
    if int(los.get("zone_system") or 1) == 2:
        _two_zone(project, tables, cfgs, los, out, report)
    elif int(los.get("zone_system") or 1) != 1:
        report.notes.append(
            f"network_los.yaml has `zone_system: {los['zone_system']}`, which choicegraph does not have: the project "
            "reads one set of zones"
        )
    (out / "project.yaml").write_text(
        f"# imported from ActivitySim configs {', '.join(str(d) for d in cfgs.dirs)}; import_report.md says what is left\n"
        + yaml.dump(project, sort_keys=False, width=110)
    )


TWO_ZONE_ADAPTER = '''"""The two zone system of network_los.yaml (zone_system: 2): the first run writes the skim stores, one between large
zones (TAZs) and one for the pairs of small zones (MAZs) that the maz_to_maz tables list (docs/two-zone.md)."""

from __future__ import annotations

from choicegraph.twozone import write_two_zone_store


def write_skims(world, table, *, inputs_dir, skims_dir, zone_skims, ignore_skims, pair_skims):
    """The land use as it is; and the skim stores, when they are not made yet or a file changed."""
    write_two_zone_store(
        skims_dir / "skims",
        table["zone_id"].to_numpy(),
        table["TAZ"].to_numpy(),
        sorted(p for pattern in zone_skims for p in inputs_dir.glob(pattern)),
        {inputs_dir / name: names for name, names in pair_skims.items()},
        ignore=ignore_skims,
    )
    return table
'''


def _two_zone(project: dict, tables: Tables, cfgs: Configs, los: dict, out: Path, report: Report) -> None:
    """A two zone system: the zones table writes both skim stores on the first run (adapters.py), and the skims
    are read by ActivitySim's rule for two zones (the pair's own value, else the large zones')."""
    taz = los.get("taz_skims")
    omx = taz.get("omx") if isinstance(taz, dict) else taz
    data = cfgs.dirs[0].parent / "data"
    pairs: dict[str, list[str]] = {}
    for name in (los.get("maz_to_maz") or {}).get("tables") or []:
        header = (data / name).open().readline().strip().split(",") if (data / name).exists() else []
        pairs[name] = [c for c in header if c not in ("OMAZ", "DMAZ")]
        if not pairs[name]:
            report.notes.append(
                f"maz_to_maz table {name}: name its skim columns under pair_skims in inputs.zones.args of project.yaml"
            )
    if (los.get("maz_to_maz") or {}).get("max_blend_distance"):
        report.notes.append("maz_to_maz max_blend_distance is not applied: choicegraph reads a pair's own value")
    zones = tables.inputs["zones"]
    zones["python"] = "adapters.py:write_skims"
    zones["args"] = {
        "zone_skims": [omx] if isinstance(omx, str) else list(omx or []),
        "ignore_skims": [],
        "pair_skims": pairs,
    }
    project["skims"] = {"store": "skims/large", "small_zones": "skims/small"}
    (out / "adapters.py").write_text(TWO_ZONE_ADAPTER)
    report.notes.append(
        "two zone system: the zones' TAZ column says each small zone's large zone; the first run writes both skim "
        "stores from the skims files and the maz_to_maz tables (adapters.py)"
    )


_READS = (  # (table, how a written spec names a column of it)
    ("zones", re.compile(r"\b(?:dest|orig)\.(\w+)")),
    ("persons", re.compile(r"\bperson\.(\w+)")),
    ("households", re.compile(r"\b(?:person\.)?household\.(\w+)")),
)


def _store_destination_logsums(models: Path, tables: Tables, steps: list) -> None:
    """A location model's DEST_CHOICE_LOGSUM_COLUMN_NAME, when a later spec reads it (MWCOG's work from home reads
    workplace_location_logsum): the step stores the model's logsum there (with: logsum_as:)."""
    if not tables.dest_logsum:
        return
    texts = {p.name: p.read_text() for p in models.glob("*.yaml")}
    for step in steps:
        label = Path(str(step.get("spec", ""))).stem
        name = tables.dest_logsum.get(label)
        if name is None:
            continue
        reads = any(re.search(rf"\bchooser\.{re.escape(name)}\b", t) for k, t in texts.items() if k != f"{label}.yaml")
        if reads:
            step.setdefault("with", {})["logsum_as"] = name
            unit = (load_yaml(texts.get(f"{label}.yaml", "")) or {}).get("unit")
            if unit and name not in tables.written.get(unit, []):
                tables.written.setdefault(unit, []).append(name)
            tables.done.setdefault(str(unit), set()).add(name)


def _discover_inputs(models: Path, tables: Tables) -> None:
    """Columns the written specs read of an input table whose settings list no columns (MWCOG's files have
    whatever the file has): they are the file's, and entities.yaml declares them."""
    if not tables.open:
        return
    later: list[tuple[str, str]] = []  # a model's chooser.X: its table's own column, or a parent's
    for path in sorted(models.glob("*.yaml")):
        text = path.read_text()
        spec = load_yaml(text) or {}
        prepare = spec.get("prepare") or {}
        # a python hook's columns (the time windows' overlaps) are the step's own, not the input file's
        made = set(prepare.get("derived") or {}) | set(prepare.get("adds") or []) | set(spec.get("names") or {})
        reads: list[tuple[str, str]] = []
        for table, pattern in _READS:
            reads += [(table, c) for c in pattern.findall(text)]
        unit = spec.get("unit")
        if unit in tables.open:
            later += [(unit, c) for c in re.findall(r"\bchooser\.(\w+)", text) if c not in made]
        for table, column in reads:
            if table in tables.open and column not in tables.all_columns(table) and not column.startswith("_"):
                tables.discovered.setdefault(table, []).append(column)
    later.sort(key=lambda read: read[0] in LINKS)  # a person's last: its household may be found to have the column
    for table, column in later:
        found = column in tables.all_columns(table) or tables.through(table, column)
        if not found and not column.startswith("_"):
            tables.discovered.setdefault(table, []).append(column)


def _logsum_columns_of(spec: dict, specs: dict) -> dict[str, str]:
    """The columns the specs of a model's logsums make for their own choosers (a prepare: column, or an attribute
    that reads the zones the logsum's od: names), written for the model's chooser. ActivitySim's logsum calculation
    leaves them on the chooser's table, where a spec after it reads them (destination_in_cbd)."""
    made: dict[str, str] = {}
    for logsum in (spec.get("logsums") or {}).values():
        other = specs.get(str(logsum)) or {}
        if other.get("unit") != spec.get("unit"):
            continue
        made.update(((other.get("prepare") or {}).get("derived")) or {})
        od = other.get("od") or {}
        zones = {"orig": od.get("orig"), "dest": od.get("dest")}
        for name, expr in (other.get("attributes") or {}).items():
            text = str(expr)
            for ns, source in zones.items():
                if source is None or not str(source).startswith("chooser."):
                    continue
                text = re.sub(rf"\b{ns}\.", f"{str(source)[len('chooser.') :]}.", text)
            if re.search(r"\b(orig|dest|od|do)\.", text) or re.search(r"\b(alt|p|c)\.", text):
                continue  # reads the pair of zones, an alternative or a coefficient: not a column of the chooser
            made.setdefault(name, text.replace("chooser.", ""))
    return made


def _complete_chooser_columns(models: Path, tables: Tables) -> None:
    """A spec, and the specs of the logsums it computes, read `chooser.X` for columns that ActivitySim's merged
    tables have on the chooser (a tour's person's age, its household's size): the columns are prepare: columns
    that reach them through the links, when the chooser's own table has no such column."""
    texts = {p.name: p.read_text() for p in models.glob("*.yaml")}
    specs = {name: load_yaml(text) or {} for name, text in texts.items()}
    members = {  # the specs a joint model reads its members' utilities from: they have no prepare:, so a column they
        # need of the household is read through the link (household.hht)
        str(f)
        for spec in specs.values()
        if spec.get("type") == "activitysim.joint"
        for f in (spec.get("member_model"), spec.get("overflow_model"))
        if f
    }
    for name, spec in specs.items():
        unit = spec.get("unit")
        if not isinstance(unit, str) or unit not in CHOOSER_PARENTS or name.endswith("_sample.yaml"):
            continue
        derived = dict(((spec.get("prepare") or {}).get("derived")) or {})
        own = tables.all_columns(unit) | set(derived)
        reads = set(re.findall(r"\bchooser\.(\w+)", texts[name]))
        fixed: dict[str, dict[str, float]] = {}  # a person's logsum has what the preprocessor sets for non-tours
        for key, logsum in (spec.get("logsums") or {}).items() if unit == "persons" else ():
            for c in set(re.findall(r"\bchooser\.(\w+)", texts.get(str(logsum), ""))) & set(tables.not_tour):
                fixed.setdefault(key, {})[c] = tables.not_tour[c]
        if fixed:
            logsum_inputs = {k: dict(v) for k, v in (spec.get("logsum_inputs") or {}).items()}
            for key, values in fixed.items():
                logsum_inputs.setdefault(key, {}).update(values)
            spec = _insert_after(
                {k: v for k, v in spec.items() if k != "logsum_inputs"}, "logsums", {"logsum_inputs": logsum_inputs}
            )
        for logsum in (spec.get("logsums") or {}).values():  # what the logsum's own spec reads of this chooser
            given = {c for inputs in (spec.get("logsum_inputs") or {}).values() for c in inputs}
            reads |= {c for c in re.findall(r"\bchooser\.(\w+)", texts.get(str(logsum), ""))} - given
        add = {}
        borrowed = _logsum_columns_of(spec, specs)
        for c in sorted(reads - own):
            if (
                c == "tour_type" and "tour_purpose" in derived
            ):  # a location choice's logsum reads its purpose as tour_type
                add[c] = derived["tour_purpose"]
                continue
            if c in borrowed:  # a column the logsum's preprocessor makes, which ActivitySim leaves on the chooser
                add[c] = borrowed[c]
                continue
            if reach := tables.through(unit, c):
                add[c] = reach
        if not add and not fixed:
            continue
        if name in members:
            text = texts[name]
            for column, through in add.items():
                text = re.sub(rf"\bchooser\.{column}\b", through, text)
            (models / name).write_text(text)
            continue
        head = "".join(line + "\n" for line in texts[name].splitlines() if line.startswith("#"))
        if add:
            prepare = dict(spec.get("prepare") or {})
            prepare["derived"] = {**derived, **add}
            if "prepare" in spec:
                spec["prepare"] = prepare
            else:
                spec = _insert_after(spec, "od" if "od" in spec else "unit", {"prepare": prepare})
        (models / name).write_text(head + imp.dump_yaml(spec))
