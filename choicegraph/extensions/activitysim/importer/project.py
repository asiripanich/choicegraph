"""A whole ActivitySim configs folder -> a choicegraph project folder, and a report of what was left.

    choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...]

settings.yaml's `models:` is the run order. Each model with a step in ../models.yaml becomes
`use: activitysim.<model>` with its spec and coefficients imported (spec.py); the others
are listed in the report. A step whose spec has rows the importer could not convert carries
`not_imported:`, so `choicegraph lint` fails until those are written by hand: the report
(import_report.md) lists each row with the reason.
"""

from __future__ import annotations

import atexit
import copy
import re
import shutil
import tempfile
from importlib import resources
from pathlib import Path

import polars as pl
import yaml

from choicegraph.core.extensions import find_step
from choicegraph.spec import SpecError

from . import accessibility, annotate, cdap, location, scheduling, segments, ties, unread
from . import spec as imp
from .configs import Configs
from .outputs import STEPS as OUTPUTS
from .outputs import add_outputs
from .report import ModelLine, Report
from .tables import TABLES, Tables, identity_targets, read_tables, self_reads, targets

PARENTS = {
    "persons": {"households": "household"},
    "tours": {"persons": "person"},
    "trips": {"tours": "tour", "persons": "person"},
}  # a chooser table -> the tables its links reach, by link name


def _data(name: str) -> dict:
    return yaml.safe_load(resources.files("choicegraph.extensions.activitysim").joinpath(name).read_text())


def outputs(entry: dict) -> list[str]:
    """The columns a model writes on its choosers (models.yaml `as:`)."""
    as_ = entry.get("as")
    if isinstance(as_, dict):
        return [str(k) for k in as_]
    return [str(as_)] if as_ else []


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
    wiring = yaml.safe_load(_wiring_text(cfgs))
    ext = _data("models.yaml")["models"]
    name = name or re.sub(
        r"\W+", "_", cfgs.dirs[0].parent.name if cfgs.dirs[0].name == "configs" else cfgs.dirs[0].name
    )
    tables = read_tables(cfgs, settings, report)

    plan: list[tuple[str, str]] = []  # (ActivitySim's name, the extension's model)
    for asim in settings.get("models") or []:
        if asim in OUTPUTS:  # made last (add_outputs)
            continue
        if asim in wiring["covered"]:
            report.models.append(ModelLine(asim, "", 0, 0, f"covered: {wiring['covered'][asim]}"))
            continue
        model = wiring["aliases"].get(asim, asim)
        if asim in (wiring.get("extension_steps") or {}):  # a step the extension ships whole, not a spec
            plan.append((asim, ""))
            continue
        if model not in ext:
            report.models.append(ModelLine(asim, "", 0, 0, "no choicegraph step for this model yet"))
            continue
        plan.append((asim, model))

    written: dict[str, list[str]] = {}  # table -> the columns models write
    for _, model in plan:
        if not model:
            continue
        table = ext[model]["choosers"]
        written.setdefault(table, []).extend(c for c in outputs(ext[model]) if c not in written.get(table, []))
    for table, columns in written.items():  # an input column that a model also writes is that model's input
        decl = tables.inputs.get(table)
        for column in columns:
            if decl is None or column not in tables.columns.get(table, []):
                continue
            if table not in tables.open and column not in tables.input_columns.get(table, set()):
                continue  # the settings keep a list of columns and this one is not in it: the file's is never read
            original = next((a for a, b in decl.get("rename", {}).items() if b == column), column)
            decl.setdefault("rename", {})[original] = f"{column}_input"
            tables.columns[table] = [c if c != column else f"{column}_input" for c in tables.columns[table]]

    assigns: dict[str, set[tuple[str, str]]] = {}  # model -> the (table, column) pairs its own annotate files give
    for asim, _model in plan:  # annotate_persons: and annotate_households: blocks of a model's yaml
        if not _model:
            continue
        yml = cfgs.yaml(asim) or cfgs.yaml(_model)
        for key, table in (("annotate_persons", "persons"), ("annotate_households", "households")):
            csv = cfgs.path((yml.get(key) or {}).get("SPEC"))
            if csv is not None:
                tables.annotate.setdefault(table, []).append((str(yml[key]["SPEC"]), str(csv)))
                have = tables.columns.setdefault(table, [])
                have += [t for t in targets(str(csv)) if t not in have]
                assigns.setdefault(asim, set()).update((table, t) for t in targets(str(csv)))
    notes = annotate_tables(cfgs, settings, tables, report, written)

    models_dir = out / "packages" / "activitysim" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    steps = []
    before: set[tuple[str, str]] = set()
    for asim, model in plan:
        tables.assigned |= before  # a model's preprocessor runs before its own annotate files
        before = assigns.get(asim, set())
        if not model:  # extension_steps: in wiring.yaml; max_iterations is the model's MAX_ITERATIONS setting
            pstep = copy.deepcopy(wiring["extension_steps"][asim])
            tries = (cfgs.yaml(asim) or {}).get("MAX_ITERATIONS")
            if tries is not None and "max_iterations" in (pstep.get("with") or {}):
                pstep["with"]["max_iterations"] = int(tries)
            shipped = find_step(pstep["use"])
            assert shipped is not None, pstep["use"]  # wiring.yaml names the extension's own steps
            report.models.append(
                ModelLine(asim, pstep["use"], 0, 0, "a step the extension ships: " + shipped.description)
            )
            steps.append(pstep)
            continue
        same = ((wiring.get("models") or {}).get(model) or {}).get("same_as")
        if same and any(m == same for _, m in plan):  # one spec for both, as ActivitySim runs one yaml twice
            report.models.append(ModelLine(asim, model, 0, 0, f"uses the spec of {same}"))
            steps.append({"use": f"activitysim.{model}", "spec": f"models/{same}.yaml"})
            continue
        over = (wiring.get("models") or {}).get(model, {})
        for part in _parts_of(over, cfgs.yaml(over.get("yaml") or asim) or cfgs.yaml(asim) or cfgs.yaml(model)) or [
            None
        ]:  # a model ActivitySim segments into specs: one step each
            line = import_model(asim, model, ext[model], cfgs, tables, wiring, models_dir, report, part=part)
            report.models.append(line)
            tables.done.setdefault(ext[model]["choosers"], set()).update(outputs(ext[model]))
            label = f"{model}_{part}" if part else model
            step: dict = {"use": f"activitysim.{model}", "spec": f"models/{label}.yaml"}
            if line.with_:
                step["with"] = line.with_
            steps.append({**step, **(over.get("step") or {})})
    _write_project(out, name, tables, written, steps, cfgs, notes, report)
    unread.notes(cfgs, [asim for asim, _ in plan], report)
    report.constants = cfgs.constants.finish(out)  # constants.yaml: the numbers the written files read as c.name
    add_outputs(out, cfgs, settings, tables, written, report)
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


def import_model(
    asim: str,
    model: str,
    entry: dict,
    cfgs: Configs,
    tables: Tables,
    wiring: dict,
    folder: Path,
    report: Report,
    part: str | None = None,
) -> ModelLine:
    """One model's spec and coefficients into folder/<model>.yaml and .csv. A model whose yaml lists a
    spec per tour type (SPEC_SEGMENTS: work, school) is imported once per `part`, as <model>_<part>."""
    unit = entry["choosers"]
    over = (wiring.get("models") or {}).get(model, {})
    yml = cfgs.yaml(over.get("yaml") or asim) or cfgs.yaml(asim) or cfgs.yaml(model)
    if "SPEC" not in yml and "SPECIFICATION" in yml:  # ARC's trip_departure_choice names it so
        yml = {**yml, "SPEC": yml["SPECIFICATION"]}
    label = model
    if part:
        label = f"{model}_{part}"
        mine = _parts_of(over, yml)[part] or {}
        over = {**over, "spec": {**(over.get("spec") or {}), **(mine.get("spec") or {})}}
        yml = {**yml, **(yml.get("SPEC_SEGMENTS") or {}).get(part, {})}  # this part's SPEC and COEFFICIENTS
    step = ModelLine(asim, label, 0, 0)
    why = None
    spec_csv = cfgs.path(yml.get("SPEC")) if yml.get("SPEC") else None
    if over.get("cdap"):
        constants = {**cfgs.yaml("constants"), **(yml.get("CONSTANTS") or {})}
        try:
            indiv, n_inter, withs = cdap.import_cdap(
                yml, cfgs, constants=constants, names=column_names(unit, tables), folder=folder
            )
        except (imp.ImportError_, KeyError, ValueError, TypeError) as exc:
            _stub(folder / f"{label}.yaml", label, unit, f"{exc}")
            step.note = f"not imported: {exc}"
            return step
        step.rows, step.unconverted = indiv.rows, len(indiv.skipped)
        report.add_rows(asim, str(yml["INDIV_AND_HHSIZE1_SPEC"]), indiv.skipped)
        step.note = f"{n_inter} interaction rows; cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv"
        step.with_ = withs[0]
        _parameters(indiv, folder, "cdap", Path(str(yml["COEFFICIENTS"])).name, report)
        return step
    if over.get("accessibility"):
        constants = {**cfgs.yaml("constants"), **(yml.get("CONSTANTS") or {})}
        csv = cfgs.path("accessibility.csv")
        if csv is None:
            _stub(folder / f"{label}.yaml", label, unit, "accessibility.csv not found")
            step.note = "not imported: accessibility.csv not found"
            return step
        spec, skipped_rows, step.rows = accessibility.import_accessibility(
            csv, cfgs.constants.plain_for(constants, "accessibility"), model=label
        )
        step.unconverted = len(skipped_rows)
        report.add_rows(asim, csv.name, skipped_rows)
        if skipped_rows:
            spec["not_imported"] = [f"{t}: {why}" for t, _expr, why in skipped_rows]
        (folder / f"{label}.yaml").write_text("# from ActivitySim's accessibility.csv\n" + imp.dump_yaml(spec))
        return step
    if over.get("probabilities"):
        return _import_probabilities(asim, label, unit, yml, over, cfgs, tables, folder, report, step)
    seg_col = yml.get("SEGMENT_COL")
    seg_list = yml.get("SPEC_SEGMENTS") if isinstance(yml.get("SPEC_SEGMENTS"), list) and seg_col else None
    if over.get("column_segments"):  # one spec whose columns are the segments (ARC's outbound and inbound)
        seg_col = over["column_segments"]["by"]
        seg_list = [{seg_col: value, "NAME": column} for value, column in over["column_segments"]["columns"].items()]
    if seg_list and spec_csv is None:  # a spec file per segment: the first names the model's rows in the report
        spec_csv = cfgs.path(seg_list[0].get("SPEC"))
    if spec_csv is None:
        why = "no single SPEC csv (segmented or kind-specific models are imported with their wiring)"
    elif missing := [
        yml[k]
        for k in ("COEFFICIENTS", "COEFFICIENT_TEMPLATE", "LEGACY_COEFFICIENTS")
        if yml.get(k) and cfgs.path(yml[k]) is None
    ] + [e["COEFFICIENTS"] for e in seg_list or [] if e.get("COEFFICIENTS") and cfgs.path(e["COEFFICIENTS"]) is None]:
        why = f"{', '.join(missing)} not found in the configs folders (a folder that this one inherits from? --configs-dir)"
    elif (yml.get("COEFFICIENT_TEMPLATE") or yml.get("LEGACY_COEFFICIENTS")) and not over.get("segment"):
        why = "a coefficient template needs the column that segments it (wiring.yaml segment:)"
    if why:
        _stub(folder / f"{label}.yaml", label, unit, why)
        step.note = f"not imported: {why}"
        return step
    assert spec_csv is not None
    coef_csv = cfgs.path(yml.get("COEFFICIENTS")) if yml.get("COEFFICIENTS") else None
    coefs = imp.read_coefficients(coef_csv) if coef_csv else {}
    constants = {**cfgs.yaml("constants"), **(yml.get("CONSTANTS") or {})}
    constants |= {f"setting:{k}": v for k, v in cfgs.settings().items() if isinstance(v, (int, float, str, bool))}
    template = None
    if yml.get("COEFFICIENT_TEMPLATE"):
        template = imp.read_template(cfgs.path(yml["COEFFICIENT_TEMPLATE"]))
    elif yml.get("LEGACY_COEFFICIENTS") and cfgs.path(yml["LEGACY_COEFFICIENTS"]) is not None:
        # ARC's coefficient file: one column of numbers per segment, read by name inside an `@` expression
        template = imp.read_template(cfgs.path(yml["LEGACY_COEFFICIENTS"]))
    links = column_names(unit, tables)
    names = {**links, **(over.get("names") or {})}
    if yml.get("ALT_DEST_COL_NAME"):  # a destination choice's spec reads the alternative zone by this column name
        names.setdefault(str(yml["ALT_DEST_COL_NAME"]), "alt.zone_id")
    if over.get("mode"):  # a mode choice is also computed for a person's or a trip's chooser, which has no `person`
        # of its own: the columns of the merged tables are the chooser's (the callers' prepare: gives them)
        # Their zone columns are the home zone's: an at-work subtour starts at the workplace, so orig. is not that zone.
        names = {k: f"chooser.{k}" if re.match(r"(person|household|tour|orig)\.", v) else v for k, v in names.items()}
    alts_pre = yml.get("ALTS_PREPROCESSOR") or {}  # columns of the alternatives (tdd_alts) that the spec reads
    if part in alts_pre:
        alts_pre = alts_pre[part]
    elif "SPEC" in alts_pre:
        pass
    else:  # the tours' parts share one alternatives table: a part with no preprocessor reads what another part's makes
        alts_pre = next((v for v in alts_pre.values() if isinstance(v, dict) and "SPEC" in v), {})
    if alts_pre and cfgs.path(alts_pre.get("SPEC")) is not None:
        alts_state = annotate.State(
            constants={**tables.constants, **(yml.get("CONSTANTS") or {})},
            columns={"tdd_alts": {"start", "end", "duration"}},
        )
        alts_result = annotate.Annotated()
        annotate.translate_file(str(cfgs.path(alts_pre["SPEC"])), "tdd_alts", alts_state, alts_result)
        tables.alt_derived.setdefault("tdd_alts", {}).update(alts_result.derived)
        names |= {c: f"alt.{c}" for c in alts_result.derived}
        report.add_rows(asim, str(alts_pre["SPEC"]), alts_result.skipped)
    alt_file = cfgs.path(over.get("alternative_columns"))  # an alternatives table: its columns are the alternative's
    if alt_file is not None:
        names |= {c.strip(): f"alt.{c.strip()}" for c in alt_file.read_text().splitlines()[0].split(",")}
    skipped: list = []
    pre = yml.get("preprocessor") or yml.get("PREPROCESSOR") or {}  # ARC's trip_departure_choice writes it in capitals
    prepare: dict = {}
    if pre.get("SPEC") and not over.get("mode"):
        pre_csv = cfgs.path(pre["SPEC"])
        if pre_csv is not None:
            state = annotate.State(
                constants={**tables.constants, **(yml.get("CONSTANTS") or {})},
                columns={t: set(c) for t, c in tables.known.items()},
                renames=tables.renames,
                open=tables.open,
                discovered=tables.discovered,
                aliases=tables.aliases,
                skim_ends=tuple(over["skim_ends"].values()) if over.get("skim_ends") else None,
                skim_pairs={k: (v[0], v[1]) for k, v in (over.get("skim_pairs") or {}).items()},
                assigned=set(tables.assigned),
                skip=set((over.get("windows") or {}).get("skip", [])) | set(over.get("skip") or []),
                periods=_periods(cfgs),
                accessibility=set(targets(str(cfgs.path("accessibility.csv"))))
                if cfgs.path("accessibility.csv")
                else set(),
            )
            result = annotate.Annotated()
            state.columns.setdefault(unit, set()).update((over.get("windows") or {}).get("adds", []))
            annotate.translate_file(str(pre_csv), unit, state, result)
            prepare = {**state.implied.get(unit, {}), **result.derived}
            for column in result.derived:  # a column that the preprocessor makes hides the person's of the same name
                if column in links and names.get(column) == links[column]:
                    del names[column]
            for (
                parent,
                aggs,
            ) in result.aggregates.items():  # counts the preprocessor reads off the tour's person or household
                tables.agg_derived.setdefault(parent, {}).update(aggs)
            report.add_rows(asim, pre_csv.name, result.skipped)
            skipped += result.skipped
            step.rows += result.rows
            step.unconverted += len(result.skipped)

    mode = over.get("mode")
    flags: dict = {}
    mode_derived: dict = {}
    reach: dict[str, str] = {}  # chooser columns a preprocessor row reads from the chooser's person or tour
    if mode:  # a mode choice: the preprocessor's rows are attributes that read the skims' zones
        flags = {
            "_DF_IS_TOUR": unit == "tours",
            "_HAVE_PARENT_TOURS": unit == "tours",
            "reindex:land_use:df[dest_col_name]": "dest",
            "reindex:land_use:df[orig_col_name]": "orig",
            "has:tour_category": unit == "tours",
            "has:start": unit == "tours",
            "has:end": unit == "tours",
            "has:land_use.access_dist_transit": "access_dist_transit" in tables.columns.get("zones", []),
            "lognormal_sd_zero": True,  # waits are their means, as the starter does
            **mode.get("flags", {}),
        }
        pre_csv = cfgs.path((yml.get("preprocessor") or {}).get("SPEC"))
        if pre_csv is not None:
            # a mode choice's logsum is also computed for a person's or a trip's chooser, which has no `person` of its
            # own: the columns of the merged tables are the chooser's (the callers' prepare: gives them)
            chooser_names = {
                k: f"chooser.{k}" if re.match(r"(person|household|tour|orig)\.", v) else v for k, v in names.items()
            }
            mode_derived, mode_skipped = imp.import_preprocessor(
                pre_csv,
                constants=constants,
                names={**chooser_names, **mode.get("names", {})},
                flags=flags,
                skip=set(mode.get("skip", [])),  # rows that the prepare: block below gives
                reach=reach,
                not_tour=tables.not_tour if unit == "tours" else None,
                coef_values=imp.coefficient_values(coefs, template),  # ARC's preprocessor reads coefficients
                segment=over.get("segment"),
            )
            report.add_rows(asim, pre_csv.name, mode_skipped)
            skipped += mode_skipped
            step.rows += len(mode_derived) + len(mode_skipped)
            step.unconverted += len(mode_skipped)
        prepare = {**reach, **(mode.get("prepare") or {})}
        persons_have = tables.known.get("persons", set())
        prepare = {  # a person column the wiring gives that these configs never make (ARC has no value_of_time)
            k: v
            for k, v in prepare.items()
            if not (k == "value_of_time" and "value_of_time" not in persons_have and "person.value_of_time" in v)
        }

    def run_segments() -> imp.Imported:
        """A spec per value of a chooser column, merged into one with coefficients indexed by that column."""
        assert seg_list and seg_col
        specs, frames, parts = {}, {}, []
        named: dict = {}
        if over.get("column_segments"):  # the columns hold numbers: each row's number is a coefficient of its own
            assert spec_csv is not None
            tmp = Path(tempfile.mkdtemp())
            atexit.register(shutil.rmtree, tmp, ignore_errors=True)
            named_csv, named = imp.name_cells(spec_csv, [e["NAME"] for e in seg_list], tmp)
        for e in seg_list:
            value = str(e.get(seg_col, e.get(seg_col.upper(), e.get("NAME"))))
            column = e.get("NAME") if over.get("segment_columns") else None  # the spec column that is this segment's
            one = run(
                named_csv if named else cfgs.path(e.get("SPEC") or yml.get("SPEC")),
                named[e["NAME"]]
                if named
                else imp.read_coefficients(cfgs.path(e["COEFFICIENTS"]))
                if e.get("COEFFICIENTS")
                else {},
                [column] if column else None,
            )
            if named:  # the import made the names: ActivitySim has numbers, one for each segment
                one.sources = one.sources.with_columns(source=pl.lit(""), held=pl.lit(True))
            if column:  # every segment's column is the one alternative, alt
                one.yaml["alternatives"] = ["alt"]
                if "availability" in one.yaml:
                    one.yaml["availability"] = {"alt": next(iter(one.yaml["availability"].values()))}
                one.coefficients = one.coefficients.rename(
                    {column: "alt"} if column in one.coefficients.columns else {}
                )
                one.sources = ties.rename_alts(one.sources, {column: "alt"})
            if len({e2.get("COEFFICIENTS") for e2 in seg_list}) > 1 and e.get("COEFFICIENTS"):
                # each segment has a coefficients file of its own: a name in two files is two coefficients
                stem = Path(str(e["COEFFICIENTS"])).stem
                one.sources = one.sources.with_columns(
                    pl.when(pl.col("source") != "").then(pl.col("source") + f" ({stem})").otherwise(pl.col("source"))
                )
            specs[value], frames[value] = one.yaml, one.coefficients
            parts.append(one)
        merged, table, from_ = segments.combine(
            specs, frames, f"chooser.{seg_col}", {v: o.sources for v, o in zip(specs, parts)}
        )
        values = [int(v) if re.fullmatch(r"-?\d+", v) else v for v in specs]
        merged["keys"] = {seg_col: {"from": f"chooser.{seg_col}", "values": values}}
        skipped_rows: list = []
        for o in parts:  # the rows a segment could not convert, each once
            skipped_rows += [s for s in o.skipped if s not in skipped_rows]
        return imp.Imported(
            merged,
            table,
            skipped_rows,
            rows=sum(o.rows for o in parts),
            unavailable=[u for o in parts for u in o.unavailable],
            header=parts[0].header,
            sources=from_,
        )

    def run(csv: Path | None, coefficients: dict | None = None, alts: list | None = None) -> imp.Imported:
        assert csv is not None
        return imp.import_spec(
            csv,
            coefficients if coefficients is not None else coefs,
            alternatives=alts,
            model=label,
            unit=unit,
            constants=constants,
            names=names,
            nests=yml.get("NESTS"),
            template=template,
            segment=over.get("segment"),
            header=f"from ActivitySim's {csv.name}",
            derived=mode_derived or None,
            flags=flags or None,
            od=mode.get("od") if mode else None,
        )

    try:
        got = run_segments() if seg_list else run(spec_csv)
        sample = None
        sample_csv = cfgs.path(yml.get("SAMPLE_SPEC"))
        if over.get("destination") is not None and sample_csv is not None:
            sample = run(sample_csv)
    except (imp.ImportError_, NotImplementedError, KeyError, ValueError, TypeError) as exc:
        _stub(folder / f"{label}.yaml", label, unit, f"{exc}")
        step.note = f"not imported: {exc}"
        return step
    try:
        if (over.get("destination") or {}).get("trips"):  # a stop's destination: the trip's purposes and two logsums
            corrected = location.trip_destination(got, yml, cfgs)
            top = location.trip_top_keys(yml, model)
            if any(
                "ov." in u for u in got.yaml.get("utilities", [])
            ):  # ARC's op_skims: origin to the primary destination
                top["od"]["via"] = top["od"]["primary"]
            got.yaml = _insert_after(got.yaml, "unit", top)
            got.yaml = _insert_after(
                got.yaml, "logsums", {"logsum_inputs": {"trip_mode_back": {"origin": "alt.zone_id"}}}
            )
            if sample is not None:
                location.trip_destination(sample, yml, cfgs)
                sample.yaml = _insert_after(
                    sample.yaml, "unit", {k: v for k, v in top.items() if k in ("alternatives_from", "od")}
                )
                sample.yaml["model"] = f"{model}_sample"
                sample.yaml["coefficients"] = f"{model}_sample.csv"  # its rows carry numbers, named by their labels
                sample.coefficients.write_csv(folder / f"{model}_sample.csv")
        elif over.get("destination") is not None:
            if yml.get("DEST_CHOICE_LOGSUM_COLUMN_NAME"):
                tables.dest_logsum[label] = str(yml["DEST_CHOICE_LOGSUM_COLUMN_NAME"])
            # ActivitySim's atwork_subtour_destination sets the selector in its code
            at_work = "atwork" if model == "atwork_subtour_destination" else None
            selector = yml.get("SIZE_TERM_SELECTOR") or yml.get("MODEL_SELECTOR") or at_work
            top = location.top_keys(yml, cfgs, unit=unit, model=model)
            corrected = location.destination(got, yml, cfgs, selector=selector)
            got.yaml = _insert_after(got.yaml, "unit", top)
            if unit in ("persons", "tours"):
                ids = {str(k): str(v) for k, v in (yml.get("SEGMENT_IDS") or {}).items()}
                spec = over["destination"]
                owner = "household" if unit == "persons" else "person.household"
                own = tables.columns.get("households", [])
                extra = _logsum_columns(spec, tables, owner, unit)
                segment = yml.get("CHOOSER_SEGMENT_COLUMN_NAME")
                block, inputs = location.chooser_block(
                    yml, cfgs, spec.get("chooser") or {}, extra, segment, ids, unit=unit
                )
                prepare = {**block, **prepare}
                if unit == "persons" and segment and segment not in tables.columns.get("persons", []):
                    if segment in own:  # a column of the household, as persons_merged has it
                        prepare = {segment: f"household.{segment}", **prepare}
                if inputs:
                    got.yaml = _insert_after(
                        got.yaml, "logsums", {"logsum_inputs": {next(iter(top["logsums"])): inputs}}
                    )
            if sample is not None:
                sample_top = {k: v for k, v in top.items() if k in ("alternatives_from", "od")}
                location.destination(sample, yml, cfgs, selector=selector)
                sample.yaml = _insert_after(sample.yaml, "unit", sample_top)
                sample.yaml["model"] = f"{model}_sample"
                sample.yaml["coefficients"] = f"{model}.csv"
                sample_only = sample.coefficients.filter(~pl.col("name").is_in(got.coefficients["name"].to_list()))
                if not sample_only.is_empty():
                    # a sample spec with rows of its own (ARC's, named by their labels): their numbers go in the file too
                    got.coefficients = pl.concat([got.coefficients, sample_only], how="diagonal_relaxed")
                    got.sources = pl.concat([got.sources, ties.held_cells(sample_only)])
        if over.get("destination") is not None:
            if "sample" in got.yaml and not corrected:
                got.yaml["sample"]["correction"] = False
                report.notes.append(
                    f"{asim}: the spec has no correction for the sample of zones (log(pick_count / prob) with a "
                    "coefficient of 1), so the import writes `correction: false` under `sample:`"
                )
            if sample is not None:
                assert sample_csv is not None
                if sample.skipped:
                    sample.yaml["not_imported"] = [f"{label}: {why}" for label, _expr, why in sample.skipped]
                step.rows += sample.rows
                step.unconverted += len(sample.skipped)
                report.add_rows(asim, sample_csv.name, sample.skipped)
                report.unavailable += [(asim, sample_csv.name, *u) for u in sample.unavailable]
                (folder / f"{model}_sample.yaml").write_text(sample.text())
        if over.get("logsum") is not None and part:  # a mandatory tour's logsum, computed for each tdd
            tables.alt_derived.setdefault("tdd_alts", {}).update(scheduling.tdd_columns(cfgs, list(over["parts"])))
            if scheduling.logsum(got, yml, part, segments=cfgs.path(scheduling.SEGMENTS_FILE) is not None):
                spec = over["logsum"]
                extra = _logsum_columns(spec, tables, "person.household", unit)
                block, _ = location.chooser_block(yml, cfgs, spec.get("chooser") or {}, extra, None, {}, unit=unit)
                if (tours := yml.get("TOUR_SPEC_SEGMENTS")) and any(k != v for k, v in tours.items()):
                    univ = next(k for k, v in tours.items() if k != v)  # university students use the school spec
                    block["tour_purpose"] = (
                        f"where(tour_type == '{tours[univ]}' and person.is_university, '{univ}', tour_type)"
                    )
                prepare = {**block, **prepare}
    except imp.ImportError_ as exc:
        _stub(folder / f"{label}.yaml", label, unit, f"{exc}")
        step.note = f"not imported: {exc}"
        return step
    step.rows += got.rows
    step.unconverted += len(got.skipped)
    report.add_rows(asim, spec_csv.name, got.skipped)
    report.unavailable += [(asim, spec_csv.name, *u) for u in got.unavailable]
    for table, columns in (over.get("promote") or {}).items():  # columns later models read off the table itself
        if isinstance(columns, dict):  # a column of another table that is this one's (a trip's primary_purpose)
            tables.agg_derived.setdefault(table, {}).update(columns)
        else:
            for column in columns:
                if column in prepare:
                    tables.agg_derived.setdefault(table, {})[column] = prepare.pop(column)
    for column in [
        c for c, e in prepare.items() if re.search(r"\b(?:count|sum)\(\s*(?:members|tours|joint_tours|trips)\b", str(e))
    ]:
        # a count over the chooser's children is a column of the table itself, as the starter writes it
        tables.agg_derived.setdefault(unit, {})[column] = prepare.pop(column)
    for table, made in (over.get("aggregates") or {}).items():  # counts of the household's tours a later spec reads
        tables.agg_derived.setdefault(table, {}).update(made)
    prepare = {**_household_columns(got.yaml, prepare, unit, tables), **(over.get("prepare") or {}), **prepare}
    if prepare or over.get("windows"):
        pblock: dict = {}
        if over.get("windows"):  # columns a python hook makes (the time windows' overlaps)
            pblock = {"python": over["windows"]["python"], "adds": over["windows"]["adds"]}
        if prepare:
            pblock["derived"] = prepare
        got.yaml = _insert_after(got.yaml, "od" if "od" in got.yaml else "unit", {"prepare": pblock})
    _finish(got, entry, tables, wiring, over)
    if not yml.get("LOGSUM_SETTINGS") and "chooser.mode_choice_logsum" in yaml.dump(got.yaml):
        # ActivitySim computes mode_choice_logsum only for a model with LOGSUM_SETTINGS; elsewhere the column is not
        # there to read, and a row that reads it can only be evaluated as nothing
        got.yaml = _replace_text(got.yaml, "chooser.mode_choice_logsum", "0")
        report.notes.append(
            f"{asim}: reads mode_choice_logsum without LOGSUM_SETTINGS (ActivitySim does not set it): read as 0"
        )
    _wire(got, over, cfgs, folder, report, asim, tables)
    if (over.get("alternatives_rename") or {}).get("alt") == "tdd":  # tour scheduling reads alt.duration
        tables.alt_derived.setdefault("tdd_alts", {}).setdefault("duration", "end - start")
    if got.skipped or skipped:
        got.yaml["not_imported"] = [f"{label}: {why}" for label, _expr, why in [*skipped, *got.skipped]]
    got.write(folder, label)
    _parameters(got, folder, label, spec_csv.name, report, coef_csv)
    return step


def _import_probabilities(
    asim: str,
    label: str,
    unit: str,
    yml: dict,
    over: dict,
    cfgs: Configs,
    tables: Tables,
    folder: Path,
    report: Report,
    step: ModelLine,
) -> ModelLine:
    """A model that draws from a table of observed shares (trip_purpose, trip_scheduling): there are no
    utilities, so the spec is the preprocessor's columns and a probabilities: block over that table."""
    spec = over["probabilities"]
    name = yml.get(spec["file"]) or spec.get("default")  # a config that leaves the key out gets ActivitySim's file name
    src = cfgs.path(name)
    if src is None:
        _stub(folder / f"{label}.yaml", label, unit, f"{name} is not in the configs folders")
        step.note = "not imported: the probabilities table is missing"
        return step
    derived: dict = dict(spec.get("prepare") or {})
    skipped: list = []
    pre_csv = cfgs.path((yml.get("preprocessor") or {}).get("SPEC"))
    if pre_csv is not None:
        state = annotate.State(
            constants={**tables.constants, **(yml.get("CONSTANTS") or {})},
            columns={t: set(c) for t, c in tables.known.items()},
            renames=tables.renames,
            open=tables.open,
            discovered=tables.discovered,
            aliases=tables.aliases,
        )
        result = annotate.Annotated()
        annotate.translate_file(str(pre_csv), unit, state, result)
        derived = {**state.implied.get(unit, {}), **result.derived, **derived}
        skipped = result.skipped
        step.rows, step.unconverted = result.rows, len(skipped)
        report.add_rows(asim, pre_csv.name, skipped)
    (folder / src.name).write_bytes(src.read_bytes())
    probabilities = {"table": src.name, **{k: v for k, v in spec.items() if k in ("match", "between")}}
    out: dict = {"model": label, "unit": unit}
    if derived:
        out["prepare"] = {"derived": derived}
    out["probabilities"] = probabilities
    if skipped:
        out["not_imported"] = [f"{name}: {why}" for name, _expr, why in skipped]
    (folder / f"{label}.yaml").write_text(
        f"# from ActivitySim's {src.name}\n" + yaml.dump(out, sort_keys=False, width=110)
    )
    step.note = f"{src.name} copied as the table of shares"
    step.with_ = {k: yml[v] for k, v in (spec.get("with") or {}).items() if v in yml}
    return step


def _household_columns(spec: dict, prepare: dict, unit: str, tables: Tables) -> dict[str, str]:
    """A tour's or trip's spec reads its household's columns (hhsize, income) as the chooser's own, as
    ActivitySim's merged tables have them: the link of a link is a prepare: column."""
    if unit not in ("tours", "trips", "joint_tour_participants"):
        return {}
    text = yaml.dump(spec)
    own = set(tables.columns.get(unit, [])) | set(prepare)
    out: dict[str, str] = {}
    if unit == "joint_tour_participants":  # ActivitySim's participants: the persons' columns, merged
        for column in tables.columns.get("persons", []):
            if column not in own and re.search(rf"chooser\.{re.escape(column)}\b", text):
                out[column] = f"person.{column}"
        own |= set(out)
    for column in [*tables.columns.get("households", []), *sorted(tables.done.get("households", set()))]:
        if column not in own and column not in out and re.search(rf"chooser\.{re.escape(column)}\b", text):
            ran = column in tables.done.get("households", set())  # a model has written it: the model's, not the input's
            out[column] = (
                f"person.household.{column}_input"
                if f"{column}_input" in tables.columns.get("households", []) and not ran
                else f"person.household.{column}"
            )
    return out


_MTC_PERIODS = [(5, "EA"), (9, "AM"), (14, "MD"), (18, "PM"), (24, "EV")]


def _wiring_text(cfgs: Configs) -> str:
    """wiring.yaml, with its skim period chains (written for MTC's five periods) made of the configs' own
    network_los.yaml skim_time_periods."""
    text = (resources.files(__package__) / "wiring.yaml").read_text()
    periods = _periods(cfgs)
    if not periods:
        return text
    for column in ("start", "end", "depart"):
        mtc = scheduling._chain(column, [(hi, repr(label)) for hi, label in _MTC_PERIODS], "<=")
        text = text.replace(mtc, scheduling._chain(column, [(hi, repr(label)) for hi, label in periods], "<="))
    return text


def _periods(cfgs: Configs) -> list[tuple[int, str]]:
    try:
        return scheduling.period_edges(cfgs)
    except imp.ImportError_:
        return []


def _logsum_columns(spec: dict, tables: Tables, owner: str, unit: str) -> dict[str, str]:
    """The household and person columns a tour mode logsum reads, as the chooser's own columns."""
    own = tables.columns.get("households", [])
    ran = tables.done.get("households", set())  # a column that a model has written is that model's, not the input's
    extra = {
        c: f"{owner}.{c}_input" if f"{c}_input" in own and c not in ran else f"{owner}.{c}"
        for c in spec.get("household", [])
        if c in own or f"{c}_input" in own
    }
    if unit == "tours":
        extra.update({c: f"person.{c}" for c in spec.get("person", []) if c in tables.columns.get("persons", [])})
    return extra


def column_names(unit: str, tables: Tables) -> dict[str, str]:
    """Plain column name -> `namespace.column`, for the columns a chooser of this table does not hold
    itself: its parent tables by link name (household.income, tour.tour_type) and the zones (orig.TOTHH)."""
    names: dict[str, str] = {}
    entities = _data("entities.yaml")["entities"]
    own = (
        set(tables.columns.get(unit, []))
        | set((entities.get(unit) or {}).get("attrs") or [])
        | tables.done.get(unit, set())
    )
    parents = {  # a parent's columns include what the models before this one wrote to it
        t: (
            link,
            set(tables.columns.get(t, []))
            | set((entities.get(t) or {}).get("attrs") or [])
            | tables.done.get(t, set()),
        )
        for t, link in PARENTS.get(unit, {}).items()
    }
    for table, (link, columns) in parents.items():
        for column in sorted(columns):
            if column not in own and column not in names:
                names[column] = f"{link}.{column}"
    for column in tables.columns.get("zones", []):
        if column not in own and column not in names:
            names[column] = f"orig.{column}"
    return names


def _finish(got: imp.Imported, entry: dict, tables: Tables, wiring: dict, over: dict) -> None:
    """The spec's od: block, when it reads zone columns, and alternatives named by numbers."""
    text = yaml.dump(got.yaml)
    unit = got.yaml["unit"]
    if "orig." in text:
        origin = (wiring.get("origin") or {}).get(unit)
        if origin:
            got.yaml = _insert_after(got.yaml, "unit", {"od": {"orig": origin}})
    strip = over.get("alternatives_strip")
    if strip:
        alts = got.yaml["alternatives"]
        if all(re.fullmatch(rf"{strip}\d+(?:plus)?", a) for a in alts):  # car3plus is 3
            rename = {a: int(re.findall(r"\d+", a)[0]) for a in alts}
            got.yaml["alternatives"] = list(rename.values())
            got.coefficients = got.coefficients.rename(
                {a: str(i) for a, i in rename.items() if a in got.coefficients.columns}
            )
            got.sources = ties.rename_alts(got.sources, rename)
            if "availability" in got.yaml:
                got.yaml["availability"] = {rename.get(k, k): v for k, v in got.yaml["availability"].items()}
            if "nests" in got.yaml:  # NL: the members of a nest are alternatives too
                got.yaml["nests"] = {k: [str(rename.get(m, m)) for m in v] for k, v in got.yaml["nests"].items()}


def _wire(
    got: imp.Imported, over: dict, cfgs: Configs, folder: Path, report: Report, asim: str, tables: Tables
) -> None:
    """What wiring.yaml says about this model: renamed alternatives, the spec keys no config file holds
    (filter, files, sequence ...), and the files those keys name, copied beside the spec."""
    rename = over.get("alternatives_rename") or {}
    if rename:
        got.yaml["alternatives"] = [rename.get(a, a) for a in got.yaml["alternatives"]]
        got.coefficients = got.coefficients.rename({a: b for a, b in rename.items() if a in got.coefficients.columns})
        got.sources = ties.rename_alts(got.sources, rename)
        if "availability" in got.yaml:
            got.yaml["availability"] = {rename.get(k, k): v for k, v in got.yaml["availability"].items()}
    for name in over.get("copy") or []:  # files a step reads that no spec names
        src = cfgs.path(name)
        if src is None:
            report.notes.append(f"{asim}: {name} (wiring.yaml copy:) is not in the configs folders")
        else:
            (folder / name).write_bytes(src.read_bytes())
    for old, new in (over.get("rewrite") or {}).items():  # a name the spec reads that is not a column of anything
        got.yaml = _replace_text(got.yaml, old, new)
    spec = dict(over.get("spec") or {})
    if "{max_duration}" in yaml.dump(spec):  # the longest tour the start-and-end alternatives allow
        spec = _replace_text(spec, "{max_duration}", str(scheduling.max_duration(cfgs)))
    for column, extra in (over.get("exclude") or {}).items():  # a model that ran before this one marks who is left out
        if column in tables.done.get(got.yaml["unit"], set()) and spec.get("filter"):
            spec["filter"] = (
                f"({spec['filter']}) and {extra}" if " or " in spec["filter"] else f"{spec['filter']} and {extra}"
            )
    if not spec:
        return
    wired_av = spec.pop("availability", None)
    if wired_av:
        have = got.yaml.get("availability") or {}
        for alt, expr in wired_av.items():
            if alt in have:
                rest = have[alt]
                rest = f"({rest})" if " or " in rest else rest
                have[alt] = f"{expr} and {rest}"
            else:
                have[alt] = expr
        got.yaml["availability"] = have
    anchor = "od" if "od" in got.yaml else "unit"
    got.yaml = _insert_after(got.yaml, anchor, {k: v for k, v in spec.items() if k not in got.yaml})
    for name in (spec.get("files") or {}).values():
        src = cfgs.path(name)
        if src is None and name in scheduling.GENERATED:  # ActivitySim's python makes it, not a config file
            scheduling.GENERATED[name](cfgs).write_csv(folder / name)
        elif src is None:
            report.notes.append(f"{asim}: {name} (wiring.yaml files:) is not in the configs folders")
        else:
            (folder / name).write_bytes(src.read_bytes())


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


def _parameters(
    got: imp.Imported, folder: Path, name: str, source: str, report: Report, coef_csv: Path | None = None
) -> None:
    """`<name>.parameters.yaml`: which coefficients ActivitySim shares between cells and which it holds fixed."""
    found, notes = ties.write(folder, name, source, got.coefficients, got.sources)
    report.notes += notes
    if found is not None:
        report.ties.append((name, found.names, found.free, found.held))
        if coef_csv is not None:
            report.readers.setdefault((source, coef_csv.name), []).append(name)


def _stub(path: Path, model: str, unit: str, why: str) -> None:
    path.write_text(yaml.dump({"model": model, "unit": unit, "not_imported": [why]}, sort_keys=False, width=110))


def _by_name(models: Path, step: dict) -> str:
    """The name package.yaml lists a step by. What the step says beyond its name goes to the top of
    models/<name>.yaml: the model's spec, or a file of the step's own."""
    model = str(step["use"]).partition(".")[2]
    body = _data("models.yaml")["models"].get(model) or {}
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
    written: dict,
    steps: list,
    cfgs: Configs,
    derived: dict,
    report: Report,
) -> None:
    data = out / "packages" / "activitysim"  # the tables' columns add to the extension's entities.yaml
    data.mkdir(parents=True, exist_ok=True)
    for table, made in derived.items():  # a column annotate starts at a number and a model sets later
        for column, expr in made.items():
            if column in written.get(table, []) and re.fullmatch(r"'?-?\d+(?:\.\d+)?'?", str(expr)):
                report.notes.append(
                    f"{table}.{column}: ActivitySim's annotate starts it at {str(expr).strip(chr(39))} and a model sets it "
                    f"later. choicegraph reads a column that a step reads before it is set from the {table} input file: "
                    f"add a column {column} of {str(expr).strip(chr(39))} to it"
                )
    _store_destination_logsums(data / "models", tables, steps, written)
    _discover_inputs(data / "models", tables)
    _complete_chooser_columns(data / "models", tables)
    entities: dict = {}
    links = {t: set(e.get("links") or {}) for t, e in _data("entities.yaml")["entities"].items()}
    for table, columns in tables.columns.items():
        columns = [*columns, *(c for c in dict.fromkeys(tables.discovered.get(table, [])) if c not in columns)]
        ids = {f"{link}_id" for link in links.get(table, ())} - {
            (_data("entities.yaml")["entities"].get(table) or {}).get("key")
        }
        in_links = links.get(table, set()) | ids | set((tables.inputs.get(table) or {}).get("links", {}).values())
        declared = [
            c
            for c in columns
            if c not in _annotated(tables, table) and c not in in_links and c not in tables.attached.get(table, ())
        ]
        key = declared[0] if declared else None
        attrs: list | dict = [c for c in declared[1:]] + [c for c in written.get(table, []) if c not in declared]
        if table == "households" and tables.draws:
            attrs = {c: {"draw": {"normal": tables.draws[c]}} if c in tables.draws else None for c in attrs}
        entities[table] = {"key": key, "attrs": attrs}
        if derived.get(table):
            entities[table]["derived"] = derived[table]
    for (
        table,
        aggs,
    ) in tables.agg_derived.items():  # columns of a household or person that a model's preprocessor counts
        base = (_data("entities.yaml")["entities"].get(table) or {}).get("key")
        entities.setdefault(table, {"key": base}).setdefault("derived", {}).update(aggs)
    for table, made in tables.alt_derived.items():  # an alternatives table's columns that models read
        entities[table] = {"key": _data("entities.yaml")["entities"][table]["key"], "derived": made}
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


CHOOSER_PARENTS = {  # a chooser's table -> the tables whose columns ActivitySim merges onto it, nearest first
    "households": [("zones", "home_zone_id")],  # persons_merged and the tables after it carry the home zone's columns
    "persons": [("households", "household"), ("zones", "household.home_zone_id")],
    "tours": [("persons", "person"), ("households", "person.household"), ("zones", "person.household.home_zone_id")],
    "trips": [
        ("tours", "tour"),
        ("persons", "person"),
        ("households", "person.household"),
        ("zones", "person.household.home_zone_id"),
    ],
    "joint_tour_participants": [
        ("persons", "person"),
        ("tours", "tour"),
        ("households", "person.household"),
        ("zones", "person.household.home_zone_id"),
    ],
}

_READS = (  # (table, how a written spec names a column of it)
    ("zones", re.compile(r"\b(?:dest|orig)\.(\w+)")),
    ("persons", re.compile(r"\bperson\.(\w+)")),
    ("households", re.compile(r"\b(?:person\.)?household\.(\w+)")),
)


def _store_destination_logsums(models: Path, tables: Tables, steps: list, written: dict) -> None:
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
            unit = (yaml.safe_load(texts.get(f"{label}.yaml", "")) or {}).get("unit")
            if unit and name not in written.get(unit, []):
                written.setdefault(unit, []).append(name)
            tables.done.setdefault(str(unit), set()).add(name)


def _discover_inputs(models: Path, tables: Tables) -> None:
    """Columns the written specs read of an input table whose settings list no columns (MWCOG's files have
    whatever the file has): they are the file's, and entities.yaml declares them."""
    if not tables.open:
        return
    have = {t: set(tables.known.get(t, ())) | set(tables.columns.get(t, ())) for t in tables.open}
    ext = _data("entities.yaml")["entities"]
    for table in tables.open:
        entity = ext.get(table) or {}
        have[table] |= (
            set(entity.get("attrs") or []) | set(entity.get("links") or {}) | set(entity.get("derived") or {})
        )
        have[table] |= set(tables.done.get(table, ())) | set(tables.agg_derived.get(table, {}))
    later: list[tuple[str, str]] = []  # a persons or households model's chooser.X: the table's own, or a parent's
    for path in sorted(models.glob("*.yaml")):
        text = path.read_text()
        spec = yaml.safe_load(text) or {}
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
            if table in tables.open and column not in have[table] and not column.startswith("_"):
                have[table].add(column)
                tables.discovered.setdefault(table, []).append(column)
    parents = {"persons": ("households", "zones"), "households": ("zones",)}
    for table, column in later:
        above = set().union(*(have.get(t, set()) for t in parents.get(table, ())))
        if column not in have[table] and column not in above and not column.startswith("_"):
            have[table].add(column)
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
    specs = {name: yaml.safe_load(text) or {} for name, text in texts.items()}
    entities = _data("entities.yaml")["entities"]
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
        own = (
            set(tables.known.get(unit, ()))
            | set(tables.columns.get(unit, ()))
            | set(tables.done.get(unit, ()))
            | set((entities.get(unit) or {}).get("attrs") or [])
            | set((entities.get(unit) or {}).get("links") or {})
            | set((entities.get(unit) or {}).get("derived") or {})
            | set(tables.agg_derived.get(unit, {}))
            | set(derived)
        )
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
            for parent, link in CHOOSER_PARENTS[unit]:
                have = (
                    set(tables.columns.get(parent, ()))
                    | set(tables.discovered.get(parent, ()))
                    | set(tables.done.get(parent, ()))
                    | set((entities.get(parent) or {}).get("attrs") or [])
                    | set(tables.agg_derived.get(parent, {}))
                )
                if c in have:
                    add[c] = f"{link}.{c}"
                    break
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


def _annotated(tables: Tables, table: str) -> set[str]:
    """Columns the annotate files make (not read from the input file)."""
    made: set[str] = set()
    for _name, path in tables.annotate.get(table, []):
        made |= set(targets(path)) - identity_targets(path)
    return made


def annotate_tables(
    cfgs: Configs, settings: dict, tables: Tables, report: Report, written: dict
) -> dict[str, dict[str, str]]:
    """Every annotate file as the derived columns of its table: {table: {column: expression}}.

    An input column that an annotate file assigns (ActivitySim's pstudent) is read as `<column>_input`."""
    from .annotate import Annotated, translate_file

    constants = {
        **cfgs.yaml("constants"),
        **{f"setting:{k}": v for k, v in settings.items()},
    }
    columns = {t: set(c) | set(written.get(t, [])) for t, c in tables.columns.items()}
    for table, entity in _data("entities.yaml")["entities"].items():  # tours, trips ...: the extension's
        columns.setdefault(table, set()).update(entity.get("attrs") or [])
        columns[table].update(entity.get("links") or {})
    tables.constants, tables.known, tables.renames = constants, columns, {}
    state = annotate.State(
        constants=constants,
        columns=columns,
        renames=tables.renames,
        open=tables.open,
        discovered=tables.discovered,
        aliases=tables.aliases,
    )
    for table, csvs in tables.annotate.items():
        if table in tables.open:  # a column the file has and its annotate file changes: the file's is `<name>_input`
            for _name, path in csvs:
                for column in self_reads(path, {v: k for k, v in TABLES.items()}.get(table, table)):
                    tables.input_columns.setdefault(table, set()).add(column)
                    if column not in tables.columns.setdefault(table, []):
                        tables.columns[table].append(column)
        made = {t for _name, path in csvs for t in targets(path)} - {
            t for _name, path in csvs for t in identity_targets(path)
        }
        for column in sorted(made & tables.input_columns.get(table, set())):
            state.renames.setdefault(table, {})[column] = f"{column}_input"
            decl = tables.inputs[table]
            if f"{column}_input" not in decl.get("rename", {}).values():  # not already read as <column>_input
                original = next((a for a, b in decl.get("rename", {}).items() if b == column), column)
                decl.setdefault("rename", {})[original] = f"{column}_input"
                tables.columns[table] = [c for c in tables.columns[table] if c != column] + [f"{column}_input"]
            columns[table].add(f"{column}_input")
    out: dict[str, dict[str, str]] = {}
    for table, csvs in tables.annotate.items():
        result = Annotated()
        for csv_name, path in csvs:
            before = (len(result.derived), result.rows, len(result.skipped))
            translate_file(path, table, state, result)
            rows = result.rows - before[1]
            bad = result.skipped[before[2] :]
            report.models.append(ModelLine(csv_name, "", rows, len(bad), f"annotate of {table}"))
            report.add_rows(csv_name, csv_name, bad)
        got = {**state.implied.get(table, {}), **result.derived}
        out[table] = got
        for parent, aggs in result.aggregates.items():
            out.setdefault(parent, {}).update(aggs)
        for column, stream in result.draws.items():
            tables.draws[column] = stream
            tables.columns.setdefault("households", []).append(column)
    return out
