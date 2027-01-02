"""ActivitySim's disaggregate accessibilities -> the extension's step disaggregate_accessibility.

initialize_proto_population makes households of a few kinds in many zones, compute_disaggregate_accessibility works out
the logsums of their destination choices, and the households of the run read those of their kind in the nearest zone. The
extension's step does all three. Here its settings come from disaggregate_accessibility.yaml, and its templates, one row
for each made-up household, person and tour, are ActivitySim's with the project's names for their columns.
"""

from __future__ import annotations

import re
from typing import Any

import polars as pl

from choicegraph.core.tables.table_formulas import parse, to_polars

from .configs import Configs, expression_rows, read_numbers
from .report import ModelLine, Report
from .tables import KEYS, Tables, entity_of, reasons
from .translate_expressions import UNREADABLE, ImportError_

STEP = "activitysim.disaggregate_accessibility"
LINKS = {"households": {}, "persons": {"household": "households"}, "tours": {"person": "persons"}}
OF_PERSONS = ("workplace_location", "school_location")  # ActivitySim names a column of logsums after the model ...
OF_TOURS = "non_mandatory_tour_destination"  # ... or after the purpose of the tours


def settings(yml: dict, cfgs: Configs, tables: Tables, models: set[str]) -> dict[str, Any]:
    """The step's with:. models: the models that the project has."""
    if yml.get("ORIGIN_SAMPLE_METHOD") or yml.get("NEAREST_METHOD", "skims") != "skims":
        raise ImportError_(
            "disaggregate_accessibility.yaml: the zones are drawn by weight, and the nearest is by a skim"
        )
    if set(yml["MERGE_ON"]) != {"by"}:
        raise ImportError_("disaggregate_accessibility.yaml: MERGE_ON joins by equal columns only (by:)")
    if 0 < (size := yml.get("ORIGIN_SAMPLE_SIZE") or 0) < 1:
        raise ImportError_("disaggregate_accessibility.yaml: ORIGIN_SAMPLE_SIZE is a number of zones here, not a share")
    tours = {table: _template(table, yml, cfgs) for table in LINKS}["tours"].filter(
        pl.col("tour_category") == "non_mandatory"
    )
    for entry in yml.get("annotate_proto_tables") or []:
        _annotate_rows(entry, cfgs)  # `templates` reads them, when it is too late to leave the model out
    columns: dict[str, dict] = {f"{m}_accessibility": {"step": m} for m in OF_PERSONS if m in models}
    if OF_TOURS in models:
        for purpose in tours["tour_type"].unique(maintain_order=True):
            columns[f"{purpose}_accessibility"] = {"step": OF_TOURS, "where": {"tour_type": purpose}}
    if yml.get("KEEP_COLS"):
        columns = {c: how for c, how in columns.items() if c in yml["KEEP_COLS"]}
    tables.stored.setdefault("households", []).extend(columns)
    by = [c for c in yml["MERGE_ON"]["by"] if c != "home_zone_id"]
    return {
        "templates": {table: f"proto_{table}.csv" for table in LINKS},
        "origins": {"link": "households.home_zone_id", "size": int(size), "weight": yml["ORIGIN_WEIGHTING_COLUMN"]},
        "destinations": yml.get("DESTINATION_SAMPLE_SIZE") or 0,
        "columns": columns,
        "merge_on": [f"{c}_input" if f"{c}_input" in tables.columns["households"] else c for c in by],
        "nearest": {"skim": yml.get("NEAREST_ZONE_SKIM", "DIST")},
    }


def templates(
    yml: dict, cfgs: Configs, tables: Tables, entities: dict[str, dict], report: Report
) -> dict[str, pl.DataFrame]:
    """The step's templates by file name, once the columns of the project's tables are known. ActivitySim runs the
    annotate files of the households and persons on them, which are the project's derived columns, and others."""
    out = {}
    for table, links in LINKS.items():
        made = _template(table, yml, cfgs)
        for entry in yml.get("annotate_proto_tables") or []:
            name = entry["annotate"]["SPEC"]
            mains = {path for of, _, path in tables.annotate if of == table}
            if entry["tablename"] != f"proto_{table}" or str(cfgs.path(name)) in mains:
                continue
            rows = _annotate_rows(entry, cfgs)
            got = tables.preprocess([rows], table, None, adds=made.columns)
            for column, text in got.columns.items():
                have = {**(entity_of(table).get("derived") or {}), **(entities[table].get("derived") or {})}.get(column)
                if have == text:
                    continue  # the project works it out for every household, the made-up ones too
                try:
                    if have is not None:
                        raise ImportError_(f"the project works {column} out of {have}, for the made-up {table} too")
                    made = _with_column(made, column, text)
                except UNREADABLE as exc:
                    got.skipped.append((column, dict(rows).get(column, text), " ".join(str(exc).split())))
            report.models.append(ModelLine(name, "", got.rows, len(got.skipped), f"annotate of the made-up {table}"))
            report.add_rows(name, name, got.skipped)
            report.remark(name, got.remarks)
            if got.skipped:
                entities[table].setdefault("not_imported", []).extend(reasons(got.skipped, name))
        attrs = {*entity_of(table)["attrs"], *(entities.get(table, {}).get("attrs") or ())}
        ids = {KEYS[table]: KEYS[table], **{link: KEYS[to] for link, to in links.items()}}
        keep = [pl.col(f"proto_{column}").alias(name) for name, column in ids.items()]
        keep += [pl.col(c).alias(name) for c in made.columns for name in (c, f"{c}_input") if name in attrs]
        out[f"proto_{table}.csv"] = made.select(keep)
    return out


def _annotate_rows(entry: dict, cfgs: Configs) -> list[tuple[str, str]]:
    """The rows of one entry of annotate_proto_tables."""
    csv = cfgs.file((entry.get("annotate") or {}).get("SPEC"))
    return expression_rows(csv) if csv else []


def _with_column(made: pl.DataFrame, column: str, text: str) -> pl.DataFrame:
    """A template with one more column. It holds a row for each kind of household, before they are put in the zones."""
    reads = re.findall(r"[A-Za-z_]\w*\.[A-Za-z_]\w*", text)
    if reads:
        raise ImportError_(
            f"it reads {', '.join(dict.fromkeys(reads))}, which a made-up row has only once it is in a zone"
        )
    made = made.with_columns(to_polars(parse(text), schema=made.schema).alias(column))
    if made[column].dtype.is_float() and (made[column] == made[column].round()).all():
        made = made.with_columns(pl.col(column).cast(pl.Int64))  # a clip of whole numbers, as pandas has it
    return made


def _template(table: str, yml: dict, cfgs: Configs) -> pl.DataFrame:
    """ActivitySim's template of a table. Its tours have no key of their own."""
    given = (yml.get("CREATE_TABLES") or {}).get(f"PROTO_{table.upper()}")
    path = cfgs.file(given) if yml.get("FROM_TEMPLATES") and isinstance(given, str) else None
    if path is None:
        raise ImportError_(
            f"disaggregate_accessibility.yaml: CREATE_TABLES: PROTO_{table.upper()} is not a CSV file of the configs "
            "(FROM_TEMPLATES: True), so there are no made-up households to copy"
        )
    df = read_numbers(path, *(f"proto_{KEYS[to]}" for to in LINKS[table].values()))
    return df if f"proto_{KEYS[table]}" in df.columns else df.with_row_index(f"proto_{KEYS[table]}", offset=1)
