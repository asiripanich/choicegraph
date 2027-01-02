"""A whole ActivitySim configs folder -> a choicegraph project folder, and a report of what was left.

    choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...]

settings.yaml's `models:` is the run order. Each model with a step in ../models.yaml becomes
`use: activitysim.<model>` with its spec and coefficients imported (model.py); the others
are listed in the report. Rows the importer could not convert are named under `not_imported:`, in
a step's spec or on the table in entities.yaml whose annotate file has them, so `choicegraph check`
fails until they are written by hand: the report (import_report.md) lists each row with the reason.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from importlib import resources
from pathlib import Path

from choicegraph._yaml import load_yaml, to_yaml
from choicegraph.core.new import often_changed
from choicegraph.core.packages.extensions import find_step
from choicegraph.errors import SpecError

from . import disaggregate, escorting, park_and_ride, scheduling, shadow_pricing, unused_settings, vehicles
from .configs import NOT_FOUND, Configs, Settings, extension_yaml, header, read_table
from .day_columns import add_day_columns
from .model import Import, Model, Planned
from .models_folder import ModelsFolder
from .outputs import STEPS as OUTPUTS, add_outputs, add_trip_columns
from .periods import MTC, Periods, by_value
from .report import ModelLine, Report
from .tables import After, read_tables
from .translate_expressions import UNREADABLE, ImportError_


def import_project(config_dirs: list, out: str | Path, name: str | None = None) -> Report:
    cfgs = Configs(config_dirs)
    out = Path(out)
    settings = cfgs.yaml("settings")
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
    run = Import(cfgs, tables, report, load_yaml(_wiring_text(cfgs)), ModelsFolder())
    plan = _plan(settings, run)
    models = [p for p in plan if p.shipped is None]
    run.lots = park_and_ride.chosen(models)

    tables.models_write(_written(models))
    tables.links = _written(models, links=True)
    _add_vehicles(plan, run)
    _add_amounts(models, run)
    assigns = {p.asim: _add_annotate_files(p, run, models[i + 1 :]) for i, p in enumerate(models)}
    tables.run_annotate_files(cfgs, settings, report)

    steps: list[dict] = []
    for i, p in enumerate(plan):
        steps += _steps_of(p, {m.model for m in models}, run)
        tables.assigned |= assigns.get(p.asim, set())  # a model's preprocessor runs before its own annotate files
        tables.links = _written([m for m in plan[i + 1 :] if m.shipped is None], links=True)
    steps = [*run.first, *steps]
    plan += _logsums_alone(run)
    first = cfgs.dirs[0]
    name = name or re.sub(r"\W+", "_", (first.parent if first.name == "configs" else first).name)
    entities = _write_project(out, name, steps, run)
    unused_settings.notes(
        cfgs, {p.asim: p.yml for p in plan}, report
    )  # of a model that is several steps, the last has it whole
    shadow_pricing.notes(cfgs, run.folder.priced, report)
    report.constants = cfgs.constants.finish(out)  # constants.yaml: the numbers the written files read as c.name
    add_outputs(out, entities, cfgs, settings, tables, report)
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
        elif asim in wiring["left_out"]:
            left = wiring["left_out"][asim]
            run.report.models.append(ModelLine(asim, "", 0, 0, f"not imported, on purpose: {left['why']}"))
            for column in filter(None, map(cfgs.yaml(asim).get, left.get("writes", []))):
                run.tables.absent[column] = asim
                run.report.notes.append(f"{asim} is not imported, so the column {column} that it writes reads as blank")
        elif asim in wiring["split"]:
            try:
                plan += _split(asim, cfgs.yaml(asim), known, run)
            except UNREADABLE as exc:
                run.tables.leave_out("households", asim, exc, run.report)
        elif asim in shipped:
            step = dict(shipped[asim])
            plan.append(Planned(asim, cfgs.yaml(step.pop("yaml", asim)), step))
        elif model not in known:
            run.report.models.append(ModelLine(asim, "", 0, 0, "no choicegraph step for this model yet"))
        else:
            over = wiring["models"].get(model, {})
            yml = cfgs.yaml(over.get("yaml") or asim) or cfgs.yaml(asim) or cfgs.yaml(model)
            plan.append(Planned(asim, yml, model=model, entry=known[model], over=over))
    return plan


def _split(asim: str, yml: Settings, known: dict, run: Import) -> list[Planned]:
    """School escorting: the steps of the one model."""
    wired = run.wiring["split"][asim]
    choices = [
        Planned(asim, given, model=model, entry=known[model], over=over)
        for model, given, over in escorting.stages(yml, run.cfgs, wired.get("stages") or {})
    ]
    before, after = ([Planned(asim, yml, dict(step)) for step in wired[when]] for when in ("before", "after"))
    if who := escorting.participants(yml):
        before[0].shipped = {**wired["before"][0], "with": who}
    for model, steps in (wired.get("then") or {}).items():
        run.then.setdefault(model, []).append(steps)
    for model, more in wired["models"].items():  # what the escort tours change in the wiring of a later model
        over = run.wiring["models"][model]
        spec = {**over["spec"], "sequence": {**over["spec"]["sequence"], **more["sequence"]}}
        run.wiring["models"][model] = {**over, "spec": spec, "prepare": {**over.get("prepare", {}), **more["prepare"]}}
    run.tables.done.setdefault("tours", set()).update(wired["writes"]["stored"])
    run.tables.need("tours", wired["writes"]["derived"])
    run.report.notes.append(f"{asim}: {wired['note']}")
    return [*before, *choices, *after]


def _add_vehicles(plan: list[Planned], run: Import) -> None:
    """What the expressions say of the households' vehicles, in a project with the models that choose them."""
    given = run.wiring["vehicles"]
    ymls = {p.model: p.yml for p in plan if p.model in given["models"]}
    if types := ymls.get("vehicle_type_choice"):
        run.tables.fleet = vehicles.fleet(given, types, ymls.get("vehicle_allocation"))
        run.tables.stored |= run.tables.fleet.columns


def _add_amounts(models: list[Planned], run: Import) -> None:
    """The numbers that the alternatives of a model stand for (telework_duration's hours), from its yaml's ALTS, as a
    column of its choosers: 0 for the others."""
    for p in models:
        if not (given := p.over.get("amounts")):
            continue
        name, amount = p.yml.get("ALT_NAME_COLUMN", "alt"), p.yml.get("ALT_DURATION_COLUMN", "duration_hours")
        try:
            file = run.cfgs.file(p.yml.get("ALTS") or f"{p.asim}_alts.csv")
            assert file is not None
            rows = read_table(file, name, amount).unique(name, keep="first", maintain_order=True)
        except ImportError_ as exc:
            run.report.notes.append(f"{p.asim}: {given['column']} is not made, as {exc}")
            continue
        cases = [(str(alt), repr(float(value))) for alt, value in rows.select(name, amount).iter_rows()]
        run.tables.need(p.entry["choosers"], {given["column"]: by_value(given["of"], [*cases, ("", "0.0")])})


def _written(models: list[Planned], links: bool = False) -> dict[str, list[str]]:
    """Table -> the columns that these models write, or the links (but a tour's destination, which ActivitySim's tours have
    from the start)."""
    written: dict[str, list[str]] = {}
    for p in models:
        columns = written.setdefault(p.entry["choosers"], [])
        link = [str(p.entry["link"])] if "link" in p.entry and p.entry["choosers"] != "tours" else []
        given = link if links else p.writes
        columns += [c for c in given if c not in columns]
    return written


def _add_annotate_files(planned: Planned, run: Import, later: list[Planned]) -> set[tuple[str, str]]:
    """The annotate files that a model's own yaml names. Returns the (table, column) pairs that they assign. later: the
    models after it."""
    makers = [m.asim for m in later if (m.entry.get("with") or {}).get("makes") == "tours"]
    again = any(m.over.get("same_as") == planned.model for m in later)
    after = After(_written(later), _written(later, links=True), makers[0] if makers else "", again)
    made: set[tuple[str, str]] = set()
    for key, table in (
        ("annotate_persons", "persons"),
        ("annotate_households", "households"),
        ("annotate_tours", "tours"),
    ):
        made |= run.tables.add_annotate(table, (planned.yml.get(key) or {}).get("SPEC"), run.cfgs, run.report, after)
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
        if step["use"] == disaggregate.STEP:
            try:
                step["with"] = disaggregate.settings(planned.yml, run.cfgs, run.tables, models)
            except UNREADABLE as exc:
                run.tables.leave_out("households", asim, exc, report)
                return []
        found = find_step(step["use"])
        assert found is not None, step["use"]  # wiring.yaml names the extension's own steps
        report.models.append(ModelLine(asim, step["use"], 0, 0, "a step the extension ships: " + found.description))
        return [step]
    same = over.get("same_as")
    if same in models:  # one spec for both, as ActivitySim runs one yaml twice
        report.models.append(ModelLine(asim, model, 0, 0, f"uses the spec of {same}"))
        # ActivitySim's at-work subtours choose a lot inside the choice of their mode, if the yaml says so
        at_work = run.lots is not None and run.cfgs.yaml(same).get("run_atwork_pnr_lot_choice")
        return [
            *([dict(park_and_ride.AT_WORK)] if at_work else []),
            {"use": f"activitysim.{model}", "spec": f"models/{same}.yaml"},
        ]
    steps = [dict(step) for step in over.get("before", [])]
    unit = planned.entry["choosers"]
    parts: list[scheduling.Part] = []  # a model ActivitySim segments into specs: one step each
    failed: Exception | None = None
    if over.get("tours"):
        try:
            parts, notes = scheduling.parts(over, planned.yml, run.cfgs)
            report.notes += [f"{asim}: {note}" for note in notes]
        except UNREADABLE as exc:
            failed = exc
    for part in (*parts,) or (None,):
        label = f"{model}_{part.name}" if part else model
        line = _convert(planned, run, label, failed, part, parts)
        run.tables.done.setdefault(unit, set()).update(planned.writes)
        step = {"use": f"activitysim.{model}", "spec": f"models/{label}.yaml", **(over.get("step") or {})}
        if line.with_:
            step["with"] = {**line.with_, **step.get("with", {})}
        steps.append(step)
    then = (more for more in run.then.get(model, []) if planned.yml.get(more.get("setting", ""), True))
    return [*steps, *(dict(step) for more in then for step in more["steps"])]


def _convert(
    planned: Planned,
    run: Import,
    label: str,
    failed: Exception | None = None,
    part: scheduling.Part | None = None,
    parts: Sequence[scheduling.Part] = (),
) -> ModelLine:
    """Write the files of a model, or of a part of its tours, <label>.yaml first. Returns its line of the report, which
    says why if it cannot be converted. failed: why, if that is known before."""
    line = ModelLine(planned.asim, label, 0, 0)
    try:
        if failed:
            raise failed
        Model(run, planned, line, part, parts).convert()
    except UNREADABLE as exc:
        stub = {"model": label, "unit": planned.entry["choosers"], "not_imported": [str(exc)]}
        run.folder.add(label, stub, folded=True)
        line.note = f"not imported: {exc}"
    run.report.models.append(line)
    return line


def _logsums_alone(run: Import) -> list[Planned]:
    """The mode choices that a LOGSUM_SETTINGS names and settings.yaml does not run, each a spec without a step."""
    known, alone = extension_yaml("models.yaml")["models"], []
    for name, unit in run.folder.missing_logsums().items():
        model = "trip_mode_choice" if unit == "trips" else "tour_mode_choice"
        over = run.wiring["models"][model]
        planned = Planned(name, run.cfgs.yaml(name), model=model, entry=known[model], over=over)
        there = run.cfgs.path(f"{name}.yaml") is not None
        line = _convert(planned, run, name, None if there else ImportError_(f"{name}.yaml {NOT_FOUND}"))
        if not line.note:
            line.step = ""
            line.note = f"a spec that only logsums read (models/{name}.yaml): settings.yaml does not run it"
        alone.append(planned)
    return alone


def _wiring_text(cfgs: Configs) -> str:
    """wiring.yaml, whose {period:column} is the skim period of the hour in that column."""
    text = (resources.files(__package__) / "wiring.yaml").read_text(encoding="utf-8")
    periods = Periods.read(cfgs)
    if not periods.ends:
        periods = MTC
    return re.sub(r"\{period:(\w+)\}", lambda m: periods.expression(m[1]), text)


def _write_project(out: Path, name: str, steps: list[dict], run: Import) -> dict[str, dict]:
    """The project's files. Returns the tables of its entities.yaml."""
    if run.tables.fleet is not None:
        run.tables.stored |= run.tables.fleet.columns
    names = run.folder.complete(run.tables, steps)
    entities = run.tables.entities()
    add_trip_columns(entities, run.cfgs)
    add_day_columns(entities, run.cfgs, run.folder.spec("trip_mode_choice"), run.report)
    if any(step["use"] == disaggregate.STEP for step in steps):
        given = run.cfgs.yaml("disaggregate_accessibility")
        for file, rows in disaggregate.templates(given, run.cfgs, run.tables, entities, run.report).items():
            run.folder.add_file(file, rows)
    package = out / "packages" / "activitysim"
    run.folder.write(package / "models")
    _name_time_terms(package)
    _write(
        package / "entities.yaml",  # its columns add to the extension's entities.yaml
        "columns of the input tables (settings.yaml input_table_list) and what models write on them",
        {"entities": entities},
    )
    _write(
        package / "package.yaml",
        "ActivitySim's models in the imported project's order. A step's settings and spec are in models/<step>.yaml.",
        {"steps": {"models": names}},
    )
    project: dict = {"name": name, "run": ["activitysim"], "method": "monte_carlo", "inputs": run.tables.inputs}
    if (skims := _skims(out, run)) is not None:
        project["skims"] = skims
    configs = ", ".join(str(d) for d in run.cfgs.dirs)
    about = f"imported from ActivitySim configs {configs}; import_report.md says what is left"
    _write(out / "project.yaml", about, project, often_changed(project))
    return entities


def _name_time_terms(package: Path) -> None:
    """Write the app's words for `coef_ivt` in models whose cost has a coefficient of its own.

    The extension's words call it travel time and cost, as in ActivitySim's MTC models. Beside a `coef_cost` it is the
    time alone. An alternative's own coefficient keeps its number: `coef_ivt_2` is Travel time 2, beside Cost 2."""
    terms: dict[str, str] = {}
    for path in sorted((package / "models").glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        if re.search(r"\bp\.coef_cost\b", text):
            for coef, n in re.findall(r"\bp\.(coef_ivt(?:_(\d+))?)\b", text):
                terms[f"{path.stem}.{coef}"] = f"Travel time {n}".strip()
    if terms:
        _write(
            package / "words.yaml",
            "plain words for the app (`choicegraph ui`): the cost has a coefficient of its own in these models",
            {"terms": terms},
        )


def _write(path: Path, comment: str, body: dict, end: str = "") -> None:
    path.write_text(f"# {comment}\n" + to_yaml(body) + end, encoding="utf-8")


def _skims(out: Path, run: Import) -> str | dict | None:
    """project.yaml's skims:, from network_los.yaml. A two zone system's come with an adapter that writes them."""
    los, report = run.cfgs.yaml("network_los"), run.report
    data = run.cfgs.dirs[0].parent / "data"  # where ActivitySim's examples have their files
    taz = los.get("taz_skims")
    omx = taz.get("omx") if isinstance(taz, dict) else taz
    named = [omx] if isinstance(omx, str) else [str(name) for name in omx or []]
    files: list[str] = []
    for name in named:
        if "*" not in name:
            files.append(name)
            continue
        # a pattern: the files of the data folder that it matches
        found = sorted(f.name for f in data.glob(name)) if data.is_dir() else []
        says = f"it matched {', '.join(found)} next to the configs"
        if not found:
            says = "name the skims files under skims: in project.yaml"
        report.notes.append(f"network_los taz_skims is the pattern {name}: {says}")
        files += [file for file in found if file not in files]
    skims: str | dict | None = {"store": "skims", "omx": files} if files else None
    if files == named and len(files) == 1:
        skims = files[0]
    system = int(los.get("zone_system") or 1)
    if system == 2:
        (out / "adapters.py").write_text(TWO_ZONE_ADAPTER, encoding="utf-8")
        return _two_zones(los, named, data, run)
    if system != 1:
        report.notes.append(
            f"network_los.yaml has `zone_system: {los['zone_system']}`, which choicegraph does not have: the project "
            "reads one set of zones"
        )
    return skims


TWO_ZONE_ADAPTER = '''"""The two zone system of network_los.yaml (zone_system: 2): the first run writes the skim stores, one between large
zones (TAZs) and one for the pairs of small zones (MAZs) that the maz_to_maz tables list (docs/two-zone.md)."""

from __future__ import annotations

from choicegraph.two_zone_skims import write_two_zone_store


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


def _two_zones(los: Settings, taz_files: list[str], data: Path, run: Import) -> dict:
    """The skims: of a two zone system: the zones table writes both skim stores on the first run (adapters.py), and the
    skims are read by ActivitySim's rule for two zones (the pair's own value, else the large zones')."""
    report, maz = run.report, los.get("maz_to_maz") or Settings({})
    pairs: dict[str, list[str]] = {}
    for name in maz.get("tables") or []:
        columns = header(data / name) if (data / name).is_file() else []
        pairs[name] = [c for c in columns if c not in ("OMAZ", "DMAZ")]
        if not pairs[name]:
            report.notes.append(
                f"maz_to_maz table {name}: name its skim columns under pair_skims in inputs.zones.args of project.yaml"
            )
    if maz.get("max_blend_distance"):
        report.notes.append("maz_to_maz max_blend_distance is not applied: choicegraph reads a pair's own value")
    run.tables.inputs.setdefault("zones", {}).update(
        python="adapters.py:write_skims",
        args={"zone_skims": taz_files, "ignore_skims": [], "pair_skims": pairs},
    )
    report.notes.append(
        f"two zone system: the zones' TAZ column says each small zone's large zone, as {los.get('maz')} does for "
        "ActivitySim; the first run writes both skim stores from the skims files and the maz_to_maz tables (adapters.py)"
    )
    return {"store": "skims/large", "small_zones": "skims/small"}
