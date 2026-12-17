"""A whole ActivitySim configs folder -> a choicegraph project folder, and a report of what was left.

    choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...]

settings.yaml's `models:` is the run order. Each model with a step in ../models.yaml becomes
`use: activitysim.<model>` with its spec and coefficients imported (spec.py); the others
are listed in the report. A step whose spec has rows the importer could not convert carries
`not_imported:`, so `choicegraph lint` fails until those are written by hand: the report
(import_report.md) lists each row with the reason.
"""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path

import yaml

from . import spec as imp
from .configs import Configs
from .report import ModelLine, Report
from .tables import Tables, read_tables, targets

PARENTS = {"persons": {"households": "household"}}  # a chooser table -> the tables its links reach, by link name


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
    report = Report()
    wiring = yaml.safe_load((resources.files(__package__) / "wiring.yaml").read_text())
    ext = _data("models.yaml")["models"]
    name = name or re.sub(
        r"\W+", "_", cfgs.dirs[0].parent.name if cfgs.dirs[0].name == "configs" else cfgs.dirs[0].name
    )
    tables = read_tables(cfgs, settings, report)

    plan: list[tuple[str, str]] = []  # (ActivitySim's name, the extension's model)
    for asim in settings.get("models") or []:
        if asim in wiring["covered"]:
            report.models.append(ModelLine(asim, "", 0, 0, f"covered: {wiring['covered'][asim]}"))
            continue
        model = wiring["aliases"].get(asim, asim)
        if model not in ext:
            report.models.append(ModelLine(asim, "", 0, 0, "no choicegraph step for this model yet"))
            continue
        plan.append((asim, model))

    written: dict[str, list[str]] = {}  # table -> the columns models write
    for _, model in plan:
        table = ext[model]["choosers"]
        written.setdefault(table, []).extend(c for c in outputs(ext[model]) if c not in written.get(table, []))
    for table, columns in written.items():  # an input column that a model also writes is that model's input
        decl = tables.inputs.get(table)
        for column in columns:
            if decl is None or column not in tables.columns.get(table, []):
                continue
            original = next((a for a, b in decl.get("rename", {}).items() if b == column), column)
            decl.setdefault("rename", {})[original] = f"{column}_input"
            tables.columns[table] = [c if c != column else f"{column}_input" for c in tables.columns[table]]

    models_dir = out / "packages" / "activitysim" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    steps = []
    for asim, model in plan:
        line = import_model(asim, model, ext[model], cfgs, tables, wiring, models_dir, report)
        report.models.append(line)
        steps.append({"use": f"activitysim.{model}", "spec": f"models/{model}.yaml"})
    for table, csvs in tables.annotate.items():
        for csv_name, path in csvs:
            n = len(targets(path))
            report.models.append(ModelLine(csv_name, "", n, n, f"not imported: annotate of {table}, not converted yet"))
    _write_project(out, name, settings, tables, written, steps, cfgs)
    report.write(out)
    return report


def import_model(
    asim: str, model: str, entry: dict, cfgs: Configs, tables: Tables, wiring: dict, folder: Path, report: Report
) -> ModelLine:
    """One model's spec and coefficients into folder/<model>.yaml and .csv."""
    unit = entry["choosers"]
    yml = cfgs.yaml(asim) or cfgs.yaml(model)
    step = ModelLine(asim, model, 0, 0)
    why = None
    spec_csv = cfgs.path(yml.get("SPEC")) if yml.get("SPEC") else None
    over = (wiring.get("models") or {}).get(model, {})
    if spec_csv is None:
        why = "no single SPEC csv (segmented or kind-specific models are imported with their wiring)"
    elif yml.get("COEFFICIENT_TEMPLATE") and not over.get("segment"):
        why = "a coefficient template needs the column that segments it (wiring.yaml segment:)"
    if why:
        _stub(folder / f"{model}.yaml", model, unit, why)
        step.note = f"not imported: {why}"
        return step
    assert spec_csv is not None
    coef_csv = cfgs.path(yml.get("COEFFICIENTS")) if yml.get("COEFFICIENTS") else None
    coefs = imp.read_coefficients(coef_csv) if coef_csv else {}
    constants = {**cfgs.yaml("constants"), **(yml.get("CONSTANTS") or {})}
    template = None
    if yml.get("COEFFICIENT_TEMPLATE"):
        template = imp.read_template(cfgs.path(yml["COEFFICIENT_TEMPLATE"]))
    names = column_names(unit, tables)
    derived: dict = {}
    skipped: list = []
    pre = yml.get("preprocessor") or {}
    if pre.get("SPEC"):
        pre_csv = cfgs.path(pre["SPEC"])
        if pre_csv is not None:
            derived, pre_skipped = imp.import_preprocessor(pre_csv, constants=constants, names=names)
            report.add_rows(asim, pre_csv.name, pre_skipped)
            skipped += pre_skipped
            step.rows += len(derived) + len(pre_skipped)
    try:
        got = imp.import_spec(
            spec_csv,
            coefs,
            model=model,
            unit=unit,
            constants=constants,
            names=names,
            nests=yml.get("NESTS"),
            template=template,
            segment=over.get("segment"),
            derived=derived or None,
            header=f"from ActivitySim's {spec_csv.name}",
        )
    except (imp.ImportError_, NotImplementedError, KeyError) as exc:
        _stub(folder / f"{model}.yaml", model, unit, f"{exc}")
        step.note = f"not imported: {exc}"
        return step
    step.rows += got.rows
    step.unconverted += len(got.skipped) + len(skipped)
    report.add_rows(asim, spec_csv.name, got.skipped)
    _finish(got, entry, tables, wiring, over)
    if got.skipped or skipped:
        got.yaml["not_imported"] = [f"{label}: {why}" for label, _expr, why in [*skipped, *got.skipped]]
    _write(got, folder, model)
    return step


def column_names(unit: str, tables: Tables) -> dict[str, str]:
    """Plain column name -> `namespace.column`, for the columns a chooser of this table does not hold
    itself: its parent tables by link name (household.income) and the zones (orig.TOTHH)."""
    names: dict[str, str] = {}
    own = set(tables.columns.get(unit, []))
    for table, link in PARENTS.get(unit, {}).items():
        for column in tables.columns.get(table, []):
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
        if all(re.fullmatch(rf"{strip}\d+", a) for a in alts):
            rename = {a: int(a[len(strip) :]) for a in alts}
            got.yaml["alternatives"] = list(rename.values())
            got.coefficients = got.coefficients.rename(
                {a: str(i) for a, i in rename.items() if a in got.coefficients.columns}
            )
            if "availability" in got.yaml:
                got.yaml["availability"] = {rename.get(k, k): v for k, v in got.yaml["availability"].items()}


def _insert_after(d: dict, key: str, new: dict) -> dict:
    out: dict = {}
    for k, v in d.items():
        out[k] = v
        if k == key:
            out.update(new)
    return out


def _write(got: imp.Imported, folder: Path, name: str) -> None:
    path = got.write(folder, name)
    text = path.read_text()
    if text.startswith("'# ': "):  # the importer's header key, as a plain comment
        path.write_text("# " + text[len("'# ': ") :])


def _stub(path: Path, model: str, unit: str, why: str) -> None:
    path.write_text(yaml.dump({"model": model, "unit": unit, "not_imported": [why]}, sort_keys=False, width=110))


def _write_project(
    out: Path, name: str, settings: dict, tables: Tables, written: dict, steps: list, cfgs: Configs
) -> None:
    data = out / "packages" / name
    data.mkdir(parents=True, exist_ok=True)
    entities: dict = {}
    links = {t: set(e.get("links") or {}) for t, e in _data("entities.yaml")["entities"].items()}
    for table, columns in tables.columns.items():
        in_links = links.get(table, set()) | set((tables.inputs.get(table) or {}).get("links", {}).values())
        declared = [c for c in columns if c not in _annotated(tables, table) and c not in in_links]
        key = declared[0] if declared else None
        attrs = [c for c in declared[1:]] + [c for c in written.get(table, []) if c not in declared]
        entities[table] = {"key": key, "attrs": attrs}
    (data / "package.yaml").write_text(
        f"package: {name}\ndescription: the tables of the imported ActivitySim configs\nsteps: []\n"
    )
    (data / "entities.yaml").write_text(
        "# columns of the input tables (settings.yaml input_table_list) and what models write on them\n"
        + yaml.dump({"entities": entities}, sort_keys=False, width=110)
    )
    pkg = {
        "package": "activitysim",
        "description": "ActivitySim's models in the imported project's order",
        "steps": steps,
    }
    (out / "packages" / "activitysim" / "package.yaml").write_text(yaml.dump(pkg, sort_keys=False, width=110))
    project: dict = {
        "name": name,
        "packages": [name, "activitysim"],
        "seed": 0,
        "method": "monte_carlo",
        "inputs": tables.inputs,
    }
    omx = (cfgs.yaml("network_los").get("taz_skims") or {}).get("omx")
    if isinstance(omx, str):
        project["skims"] = {"store": "{skim_store}", "omx": "{data_dir}/" + omx}
        tables.options["skim_store"] = "inputs/skims/base"
    project["options"] = tables.options
    project["run"] = ["activitysim"]
    (out / "project.yaml").write_text(
        f"# imported from ActivitySim configs {', '.join(str(d) for d in cfgs.dirs)}; import_report.md says what is left\n"
        + yaml.dump(project, sort_keys=False, width=110)
    )


def _annotated(tables: Tables, table: str) -> set[str]:
    """Columns the annotate files make (not read from the input file)."""
    made: set[str] = set()
    for _name, path in tables.annotate.get(table, []):
        made |= set(targets(path))
    return made
