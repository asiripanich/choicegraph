"""The settings of the configs that the import leaves out, a line of the report for each file that has some.

One rule finds them. A yaml keeps the keys that the import asked it for (configs.Settings). A key that was not asked for
is named, unless it is in HARMLESS, or its value is one of those in SAME, which choicegraph's step does as it comes.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from .configs import Configs, Settings, cut_rows
from .report import Report

HARMLESS = {
    # the name of a table, a column or a file that ActivitySim writes or passes on
    *("DEST_CHOICE_SAMPLE_TABLE_NAME", "MODE_CHOICE_LOGSUM_COLUMN_NAME", "WRITE_OUT_ALTS_FILE", "name", "DF", "TABLES"),
    *("CHOOSER_TABLE_NAME", "SHADOW_PRICE_TABLE", "MODELED_SIZE_TABLE", "SAVED_SHADOW_PRICE_TABLE_NAME"),
    *("TOURS_MERGED_CHOOSER_COLUMNS", "REDUNDANT_TOURS_MERGED_CHOOSER_COLUMNS", "SIMULATE_CHOOSER_COLUMNS"),
    *("LOGSUM_CHOOSER_COLUMNS", "CHOOSER_COLS_TO_KEEP", "land_use_columns", "JOINT_TOUR_USEFUL_COLUMNS"),
    # how ActivitySim runs the model, not what it chooses
    *("sharrow_skip", "compute_settings", "explicit_chunk", "source_file_paths", "ESTIMATION_SAMPLE_SIZE"),
    *("read_skim_cache", "write_skim_cache", "network_cache_dir", "skim_dict_factory", "zarr", "h5_tablename"),
    *("zarr-digital-encoding", "zarr_digital_encoding"),
    # what ActivitySim does not read either
    *("trip_scheduling.COEFFICIENTS", "initialize_landuse.rename_columns", "initialize_households.rename_columns"),
    "trip_destination.DEST_CHOICE_LOGSUM_COLUMN_NAME",  # a column of the trips, which no model reads
}
_WORK = {"work": "workplace_zone_id", "school": "school_zone_id"}
SAME: dict[str, tuple] = {  # a setting's usual values, which are what choicegraph's step does
    "FAILFIX": ("choose_most_initial",),
    "logic_version": (1,),
    "scheduling_mode": ("departure",),
    "FREE_PARKING_ALT": (0,),
    "WORK_FROM_HOME_ALT": (0,),
    "WORK_FROM_HOME_ITERATIONS": (1,),
    "FORCE_PARTICIPATION": (False,),
    "COMPUTE_TRIP_MODE_CHOICE_LOGSUMS": (False,),
    # the zones of a tour, a trip or a person, and the hour of a trip
    "DEST_CHOICE_COLUMN_NAME": tuple(_WORK.values()),
    "DESTINATION_FOR_TOUR_PURPOSE": ("destination", _WORK, {**_WORK, "univ": "school_zone_id"}),
    "ORIG_ZONE_ID": ("workplace_zone_id",),
    "PRIMARY_ORIGIN": ("origin",),
    "TRIP_ORIGIN": ("origin",),
    "TRIP_DESTINATION": ("destination",),
    "TRIP_DEPARTURE_PERIOD": ("depart", "trip_period"),
    "CHOOSER_ID_COLUMN": ("person_id",),
    # school_escorting.yaml: how many children and chauffeurs, their persons' columns, and the choice of a household
    # without a child to escort
    "NUM_ESCORTEES": (3,),
    "NUM_CHAPERONES": (2,),
    "PERSONTYPE_COLUMN": ("ptype",),
    "GENDER_COLUMN": ("sex",),
    "AGE_COLUMN": ("age",),
    "no_escorting_alterative": (1,),
    "FORCE_ESCORTEE_CHAUFFEUR_MODE_MATCH": (True, False),  # asked for where there is school escorting
    # network_los.yaml: the minutes of a day, and of what its periods count
    "time_window": (1440,),
    "period_minutes": (60, 30),
}
OF_PERSONS = ("workplace_location", "school_location")
# settings.yaml's own keys that change what a run chooses, beside those that the import reads
OF_THE_RUN = (
    *("disable_destination_sampling", "hh_ids", "omx_ignore_patterns", "sample_method", "offset_preprocessing"),
    "bias_location_choice_logsums_for_poisson_sampling",
)


def _left(model: str, yml: Settings, path: str = "") -> Iterator[str]:
    """The settings of a yaml, `key: value`, that the import did not ask for."""
    # CLEANUP drops the trips that found no destination: trip_purpose_and_destination does, trip_destination alone leaves
    # them. The logsums of a person's zones have the preprocessor for choosers that are no tours
    of_model = {
        "CLEANUP": (model == "trip_purpose_and_destination",),
        "LOGSUM_PREPROCESSOR": ("nontour_preprocessor" if model in OF_PERSONS else "preprocessor",),
    }
    for key, value in yml.items():
        if key in yml.asked:
            yield from _inside(model, value, f"{path}{key}.")
        elif (
            not {key, f"{model}.{key}"} & HARMLESS
            and value not in (None, {}, [])
            and value not in {**SAME, **of_model}.get(key, ())
        ):
            yield f"`{path}{key}: {' '.join(str(value).split())[:60]}`"


def _inside(model: str, value: Any, path: str) -> Iterator[str]:
    """What the import did not ask for in a setting that it did ask for: if it asked for no key of it, it read it whole."""
    for one in value if isinstance(value, list) else [value]:
        if isinstance(one, Settings):
            yield from _left(model, one, path) if one.asked else _whole(model, one, path)


def _whole(model: str, yml: Settings, path: str) -> Iterator[str]:
    for key, value in yml.items():
        yield from _inside(model, value, f"{path}{key}.")


def notes(cfgs: Configs, models: dict[str, Settings], report: Report) -> None:
    """Add a line to the report for the settings in each of these models' yamls that the import leaves out, for the rows
    that a # cuts, and for shadow pricing."""
    others = ("initialize_landuse", "initialize_households", "network_los")
    failed = {line.model for line in report.models if line.note.startswith("not imported")}  # all of it is left out
    for model, yml in [*models.items(), *((name, cfgs.yaml(name)) for name in others)]:
        if model not in failed and (left := list(dict.fromkeys(_left(model, yml)))):
            report.notes.append(f"{model}: the import does not read {', '.join(left)}")
    settings = cfgs.yaml("settings")
    if left := [f"`{key}: {settings[key]}`" for key in OF_THE_RUN if settings.get(key)]:
        report.notes.append(f"settings.yaml: the import does not read {', '.join(left)}")
    for name, path in cfgs.read.items():
        if path.suffix == ".csv" and (lines := cut_rows(path)):
            report.notes.append(
                f"{name}, line {', '.join(lines)}: a # that is not in quotes ends the row, for ActivitySim too, so the "
                "cells after it are not read"
            )
    if settings.get("use_shadow_pricing"):
        shadow = cfgs.yaml("shadow_pricing")
        priced = ", ".join(map(str, (shadow.get("shadow_pricing_models") or {}).values())) or "the location models"
        report.notes.append(
            f"settings.yaml has `use_shadow_pricing: True` (method `{shadow.get('SHADOW_PRICE_METHOD', 'ctramp')}`), "
            f"which the import does not carry over: {priced} run without shadow prices until their specs have a "
            "`shadow_pricing:` block"
        )
