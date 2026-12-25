"""The settings of the configs that the import leaves out, a line of the report for each file that has some.

A key counts as left out unless it is in READ, which the import reads or which names a table, a column or a file, or
its value is the one in SAME, which choicegraph's step does as it comes.
"""

from __future__ import annotations

from choicegraph.extensions.activitysim.escorting import WHO

from .configs import Configs, cut_rows
from .report import Report

READ = {
    # read by the import
    *("CONSTANTS", "SPEC", "SPECIFICATION", "SAMPLE_SPEC", "COEFFICIENTS", "COEFFICIENT_TEMPLATE", "NESTS"),
    *("LEGACY_COEFFICIENTS", "INDIV_AND_HHSIZE1_SPEC", "INTERACTION_COEFFICIENTS", "FIXED_RELATIVE_PROPORTIONS_SPEC"),
    *("PERSON_TYPE_MAP", "preprocessor", "PREPROCESSOR", "nontour_preprocessor", "LOGSUM_PREPROCESSOR"),
    *("ALTS_PREPROCESSOR", "annotate_persons", "annotate_households", "annotate_tables", "PROBS_SPEC"),
    *("SPEC_SEGMENTS", "TOUR_SPEC_SEGMENTS", "SEGMENT_COL", "SEGMENTS", "SEGMENT_IDS", "SAMPLE_SIZE", "LOGIT_TYPE"),
    *("SIZE_TERM_SELECTOR", "MODEL_SELECTOR", "CHOOSER_SEGMENT_COLUMN_NAME", "CHOOSER_FILTER_COLUMN_NAME"),
    *("LOGSUM_SETTINGS", "LOGSUM_TOUR_PURPOSE", "DESTINATION_FOR_TOUR_PURPOSE", "IN_PERIOD", "OUT_PERIOD"),
    *("CHOOSER_ORIG_COL_NAME", "ORIG_ZONE_ID", "ALT_DEST_COL_NAME", "PRIMARY_DEST", "MAX_ITERATIONS"),
    *("DEST_CHOICE_LOGSUM_COLUMN_NAME", "DEPART_ALT_BASE", "ALTERNATIVE_FILTER_COLUMN_NAME", "PROBABILITY"),
    *("annotate_tours", "SIMULATION_TYPE", "VEHICLE_TYPE_DATA_FILE", "FLEET_YEAR", "combinatorial_alts"),
    *("COLS_TO_INCLUDE_IN_VEHICLE_TABLE", "OCCUPANCY_LEVELS", "FROM_TEMPLATES", "CREATE_TABLES", "KEEP_COLS"),
    *(
        "ORIGIN_SAMPLE_SIZE",
        "DESTINATION_SAMPLE_SIZE",
        "ORIGIN_WEIGHTING_COLUMN",
        "NEAREST_METHOD",
        "NEAREST_ZONE_SKIM",
    ),
    *("MERGE_ON", "annotate_proto_tables"),
    *("ALTS", "preprocessor_outbound", "preprocessor_inbound", "preprocessor_outbound_cond"),
    *(f"{way}_{what}" for way in ("OUTBOUND", "INBOUND", "OUTBOUND_COND") for what in ("SPEC", "COEFFICIENTS")),
    *(key.upper() for key in WHO),
    # the name of a table, a column or a file that ActivitySim writes or passes on
    *("DEST_CHOICE_COLUMN_NAME", "DEST_CHOICE_SAMPLE_TABLE_NAME", "MODE_CHOICE_LOGSUM_COLUMN_NAME"),
    *("CHOOSER_TABLE_NAME", "SHADOW_PRICE_TABLE", "MODELED_SIZE_TABLE", "SAVED_SHADOW_PRICE_TABLE_NAME"),
    *("TRIP_ORIGIN", "TRIP_DESTINATION", "TRIP_DEPARTURE_PERIOD", "DESTINATION_SPEC", "DESTINATION_SAMPLE_SPEC"),
    *("TOURS_MERGED_CHOOSER_COLUMNS", "REDUNDANT_TOURS_MERGED_CHOOSER_COLUMNS", "SIMULATE_CHOOSER_COLUMNS"),
    *("LOGSUM_CHOOSER_COLUMNS", "land_use_columns", "WRITE_OUT_ALTS_FILE"),
    # how ActivitySim runs the model, not what it chooses
    *("sharrow_skip", "compute_settings", "explicit_chunk", "source_file_paths"),
}
SAME = {  # a setting whose usual value is what choicegraph's step does
    "FAILFIX": "choose_most_initial",
    "logic_version": 1,
    "FREE_PARKING_ALT": 0,
    "WORK_FROM_HOME_ALT": 0,
    # school_escorting.yaml: how many children and chauffeurs, their persons' columns, and the choice of a household
    # without a child to escort
    "NUM_ESCORTEES": 3,
    "NUM_CHAPERONES": 2,
    "PERSONTYPE_COLUMN": "ptype",
    "GENDER_COLUMN": "sex",
    "AGE_COLUMN": "age",
    "no_escorting_alterative": 1,
}


def notes(cfgs: Configs, models: dict[str, dict], report: Report) -> None:
    """Add a line to the report for the settings in each of these models' yamls that the import leaves out, for the rows
    that a # cuts, and for shadow pricing."""
    for model, yml in models.items():
        left = [
            f"`{key}: {' '.join(str(value).split())[:60]}`"
            for key, value in yml.items()
            if key not in READ and value not in (None, {}, []) and not (key in SAME and value == SAME[key])
        ]
        # CLEANUP drops the trips that found no destination: trip_purpose_and_destination does, trip_destination alone
        # leaves them
        usual = model == "trip_purpose_and_destination"
        left = [k for k in left if k != f"`CLEANUP: {usual}`"]
        if left:
            report.notes.append(f"{model}: the import does not read {', '.join(left)}")
    for name, path in cfgs.read.items():
        if path.suffix == ".csv" and (lines := cut_rows(path)):
            report.notes.append(
                f"{name}, line {', '.join(lines)}: a # that is not in quotes ends the row, for ActivitySim too, so the "
                "cells after it are not read"
            )
    if cfgs.yaml("settings").get("use_shadow_pricing"):
        shadow = cfgs.yaml("shadow_pricing")
        priced = ", ".join(map(str, (shadow.get("shadow_pricing_models") or {}).values())) or "the location models"
        report.notes.append(
            f"settings.yaml has `use_shadow_pricing: True` (method `{shadow.get('SHADOW_PRICE_METHOD', 'ctramp')}`), "
            f"which the import does not carry over: {priced} run without shadow prices until their specs have a "
            "`shadow_pricing:` block"
        )
