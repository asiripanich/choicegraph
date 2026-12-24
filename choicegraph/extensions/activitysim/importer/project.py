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

from choicegraph._yaml import load_yaml
from choicegraph.core.extensions import find_step
from choicegraph.errors import SpecError

from . import unread
from . import spec as imp
from .annotate import LINKS
from .configs import Configs, extension_yaml
from .model import Import, Model, Planned, parts_of
from .outputs import STEPS as OUTPUTS
from .outputs import add_outputs
from .periods import MTC, Periods
from .report import ModelLine, Report
from .tables import CHOOSER_PARENTS, Tables, read_tables
from .translator import UNREADABLE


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
    tables = read_tables(cfgs, settings, report)
    run = Import(cfgs, tables, report, load_yaml(_wiring_text(cfgs)), out / "packages" / "activitysim" / "models")
    plan = _plan(settings, run)
    models = [p for p in plan if p.shipped is None]

    written: dict[str, list[str]] = {}  # table -> the columns models write
    for p in models:
        columns = written.setdefault(p.entry["choosers"], [])
        columns += [c for c in p.writes if c not in columns]
    tables.models_write(written)
    assigns = {p.asim: _add_annotate_files(p, run) for p in models}
    tables.run_annotate_files(cfgs, settings, report)

    run.folder.mkdir(parents=True, exist_ok=True)
    steps: list[dict] = []
    for p in plan:
        steps += _steps_of(p, {m.model for m in models}, run)
        tables.assigned |= assigns.get(p.asim, set())  # a model's preprocessor runs before its own annotate files
    first = cfgs.dirs[0]
    name = name or re.sub(r"\W+", "_", (first.parent if first.name == "configs" else first).name)
    _write_project(out, name, tables, steps, cfgs, report)
    unread.notes(cfgs, {p.asim: p.yml for p in plan}, report)
    report.constants = cfgs.constants.finish(out)  # constants.yaml: the numbers the written files read as c.name
    add_outputs(out, cfgs, settings, tables, report)
    report.write(out)
    return report


def _plan(settings: dict, run: Import) -> list[Planned]:
    """The models of settings.yaml that become steps, in its order. The others are lines of the report."""
    cfgs, wiring = run.cfgs, run.wiring
    known, shipped = extension_yaml("models.yaml")["models"], wiring["extension_steps"]
    plan = []
    for asim in settings["models"]:
        model = wiring["aliases"].get(asim, asim)
        if asim in OUTPUTS:  # made last (add_outputs)
            continue
        if asim in wiring["covered"]:
            run.report.models.append(ModelLine(asim, "", 0, 0, f"covered: {wiring['covered'][asim]}"))
        elif asim in shipped:
            plan.append(Planned(asim, cfgs.yaml(asim), shipped[asim]))
        elif model not in known:
            run.report.models.append(ModelLine(asim, "", 0, 0, "no choicegraph step for this model yet"))
        else:
            over = wiring["models"].get(model, {})
            yml = cfgs.yaml(over.get("yaml") or asim) or cfgs.yaml(asim) or cfgs.yaml(model)
            plan.append(Planned(asim, yml, model=model, entry=known[model], over=over))
    return plan


def _add_annotate_files(planned: Planned, run: Import) -> set[tuple[str, str]]:
    """The annotate files that a model's own yaml names. Returns the (table, column) pairs that they assign."""
    made: set[tuple[str, str]] = set()
    for key, table in (("annotate_persons", "persons"), ("annotate_households", "households")):
        name = (planned.yml.get(key) or {}).get("SPEC")
        csv = run.cfgs.path(name)
        if csv is not None:
            made |= run.tables.add_annotate(table, str(name), csv)
    return made


def _steps_of(planned: Planned, models: set[str], run: Import) -> list[dict]:
    """A model's steps for package.yaml, with its files written and its lines in the report. models: the extension's
    models that this project has."""
    asim, model, over, report = planned.asim, planned.model, planned.over, run.report
    if planned.shipped is not None:
        step = dict(planned.shipped)
        tries = planned.yml.get("MAX_ITERATIONS")
        if tries is not None and "max_iterations" in (step.get("with") or {}):
            step["with"] = {**step["with"], "max_iterations": int(tries)}
        found = find_step(step["use"])
        assert found is not None, step["use"]  # wiring.yaml names the extension's own steps
        report.models.append(ModelLine(asim, step["use"], 0, 0, "a step the extension ships: " + found.description))
        return [step]
    same = over.get("same_as")
    if same in models:  # one spec for both, as ActivitySim runs one yaml twice
        report.models.append(ModelLine(asim, model, 0, 0, f"uses the spec of {same}"))
        return [{"use": f"activitysim.{model}", "spec": f"models/{same}.yaml"}]
    steps = []
    unit = planned.entry["choosers"]
    for part in parts_of(over, planned.yml) or [None]:  # a model ActivitySim segments into specs: one step each
        label = f"{model}_{part}" if part else model
        line = ModelLine(asim, label, 0, 0)
        try:
            Model(run, planned, line, part).convert()
        except UNREADABLE as exc:
            _stub(run.folder / f"{label}.yaml", label, unit, str(exc))
            line.note = f"not imported: {exc}"
        report.models.append(line)
        run.tables.done.setdefault(unit, set()).update(planned.writes)
        step = {"use": f"activitysim.{model}", "spec": f"models/{label}.yaml"}
        if line.with_:
            step["with"] = line.with_
        steps.append({**step, **(over.get("step") or {})})
    return steps


def _wiring_text(cfgs: Configs) -> str:
    """wiring.yaml, whose {period:column} is the skim period of the hour in that column."""
    text = (resources.files(__package__) / "wiring.yaml").read_text()
    periods = Periods.read(cfgs)
    if not periods.ends:
        periods = MTC
    return re.sub(r"\{period:(\w+)\}", lambda m: periods.expression(m[1]), text)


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
