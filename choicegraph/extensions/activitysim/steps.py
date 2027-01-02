"""The steps the activitysim extension ships whole: ActivitySim's code between its models.

A package lists one by name, with its settings under `with:` in models/<step>.yaml, and gives no reads:, writes: or skims:: the step
says them, from its settings (core.packages.extensions, "Extension steps"). Check checks the settings before a run:

    # models/school_escort_tours.yaml
    with: {drop_off_order: time_home_to_school, pick_up_order: time_home_to_school_pm}

| step | ActivitySim's | module |
| --- | --- | --- |
| initialize_vehicles, scale_operating_cost | initialize_vehicles, adjust_auto_operating_cost (ABM3) | vehicles |
| school_escort_participants, school_escort_tours, renumber_tours, school_escort_trips, school_escort_tour_modes, school_escort_trip_modes | school_escorting and what it does to later models | escorting |
| trip_purpose_and_destination | trip_purpose_and_destination | trips |
| parked_trip_ends, write_trip_matrices | write_trip_matrices | matrices |
| trip_distances | summarize's trip distances | summaries |
| disaggregate_accessibility | disaggregate accessibility | disaggregate |
| nearest_external_station | ABM3's external station lookup | external |
| write_tables | the final tables a run writes | tables |

Each module's doc says what its step does and the settings it takes.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from choicegraph.extend import ExtensionStep, SpecError

from . import (
    disaggregate_accessibility,
    escorting,
    external_travel,
    settings,
    summaries,
    trip_purpose_and_destination,
    vehicles,
    write_trip_matrices,
)
from .write_tables import WRITE_TABLES

Find = Callable[[str], Path | None]


def _settings(
    name: str, allowed: tuple[str, ...] = (), needs: tuple[str, ...] = (), says: str = "", names: tuple[str, ...] = ()
) -> Callable:
    """A check of a step's with: that allows `allowed` keys and needs `needs`; `says` says what they are. names: those
    that give one name, such as a column's."""

    def options(given: dict, find: Find, where: str) -> dict[str, Any]:
        try:
            settings.takes(given, allowed, says, needs)
            for key in names:
                if key in given:
                    settings.name(f"with: {key}:", given[key])
        except SpecError as exc:
            raise SpecError(f"{where}: activitysim.{name} {exc}") from None
        return dict(given)

    return options


def _scale_options(given: dict, find: Find, where: str) -> dict[str, Any]:
    opts = _settings("scale_operating_cost", ("mean",), ("mean",), "mean:, the cost per mile the skims assume")(
        given, find, where
    )
    mean = opts["mean"]
    if isinstance(mean, bool) or not isinstance(mean, int | float) or mean <= 0:
        raise SpecError(f"{where}: activitysim.scale_operating_cost: mean: is a number above 0, not {mean!r}")
    return opts


def _escortees_options(given: dict, find: Find, where: str) -> dict[str, Any]:
    try:
        escorting.participants_options(given)
    except SpecError as exc:
        raise SpecError(f"{where}: activitysim.school_escort_participants {exc}") from None
    return dict(given)


def _tries_options(given: dict, find: Find, where: str) -> dict[str, Any]:
    opts = _settings(
        "trip_purpose_and_destination",
        tuple(trip_purpose_and_destination.KEYS),
        (),
        "purpose: and destination: (the labels of those two steps, trip_purpose and trip_destination if left out) "
        "and max_iterations: (5 if left out)",
        ("purpose", "destination"),
    )(given, find, where)
    opts = {"purpose": "trip_purpose", "destination": "trip_destination", **opts}
    tries = opts.setdefault("max_iterations", 5)
    if isinstance(tries, bool) or not isinstance(tries, int) or tries < 1:
        raise SpecError(
            f"{where}: activitysim.trip_purpose_and_destination: max_iterations: is 1 or more, not {tries!r}"
        )
    return opts


def _distance_options(given: dict, find: Find, where: str) -> dict[str, Any]:
    opts = _settings("trip_distances", ("columns",), ("columns",), summaries.SAYS)(given, find, where)
    columns = opts["columns"]
    ok = isinstance(columns, dict) and columns and all(isinstance(m, dict) and m for m in columns.values())
    if not ok or not all(summaries.skim_of(s) for m in columns.values() for s in m.values()):
        raise SpecError(f"{where}: activitysim.trip_distances: {summaries.SAYS}")
    return opts


def _skims_of_nearest(options: dict) -> list[str]:
    return [str(options["nearest"]["skim"])]


def _nearest_options(name: str, allowed: tuple[str, ...], needs: tuple[str, ...], says: str) -> Callable:
    check = _settings(name, allowed, needs, says, tuple(key for key in ("stations",) if key in allowed))

    def options(given: dict, find: Find, where: str) -> dict[str, Any]:
        opts = check(given, find, where)
        if not isinstance(opts["nearest"], dict) or "skim" not in opts["nearest"]:
            raise SpecError(
                f"{where}: activitysim.{name}: nearest: names the skim and its period, {{skim: ..., period: ...}}"
            )
        for key, value in opts["nearest"].items():
            if value is not None or key == "skim":
                settings.name(f"{where}: activitysim.{name}: nearest: {key}:", value)
        return opts

    return options


def _accessibility_options(given: dict, find: Find, where: str) -> dict[str, Any]:
    opts = _nearest_options(
        "disaggregate_accessibility",
        disaggregate_accessibility.KEYS,
        disaggregate_accessibility.NEEDS,
        f"{', '.join(k + ':' for k in disaggregate_accessibility.KEYS)} (see its doc)",
    )(given, find, where)
    link = opts["origins"].get("link") if isinstance(opts["origins"], dict) else None
    if not isinstance(link, str) or "." not in link:
        raise SpecError(
            f"{where}: activitysim.disaggregate_accessibility: origins: link: names a link such as households.home_zone_id"
        )
    where = f"{where}: activitysim.disaggregate_accessibility"
    for key, takes in {"origins": ("link", "size", "weight"), "nearest": ("skim", "period")}.items():
        _inner_keys(f"{where}: {key}:", opts[key], takes)
    columns = opts["columns"]
    if (
        not isinstance(columns, dict)
        or not columns
        or not all(isinstance(how, dict) and "step" in how for how in columns.values())
    ):
        raise SpecError(f"{where}: columns: maps each households column to {{step: ...}}")
    if opts.get("merge_on"):
        settings.names(f"{where}: merge_on:", opts["merge_on"])
    if (weight := opts["origins"].get("weight")) is not None:
        settings.name(f"{where}: origins: weight:", weight)
    for at, number in {
        "origins: size:": opts["origins"].get("size"),
        "destinations:": opts.get("destinations"),
    }.items():
        if number is not None and (isinstance(number, bool) or not isinstance(number, int | float) or number < 0):
            raise SpecError(f"{where}: {at} is a number, 0 or more, not {number!r}")
    for column, how in columns.items():
        _inner_keys(f"{where}: columns: {column}:", how, ("step", "where"))
        settings.name(f"{where}: columns: {column}: step:", how["step"])
        for name, value in (how.get("where") or {}).items() if isinstance(how.get("where"), dict) else ():
            settings.one_value(f"{where}: columns: {column}: where: {name}:", value)
        if not isinstance(how.get("where") or {}, dict):
            raise SpecError(f"{where}: columns: {column}: where: maps a column to its value, {{tour_type: shopping}}")
    if not isinstance(opts["templates"], dict) or not opts["templates"]:
        raise SpecError(f"{where}: templates: maps a table to its csv file, not {opts['templates']!r}")
    for table, file in opts["templates"].items():
        settings.name(f"{where}: templates: {table}:", file)
    return opts


def _inner_keys(at: str, given: dict, takes: tuple[str, ...]) -> None:
    for wrong in settings.not_among(at, given, takes, "a setting of it"):
        raise SpecError(wrong)


def _accessibility_writes(options: dict) -> list[str]:
    table = options["origins"]["link"].partition(".")[0]
    return [f"{table}.{column}" for column in options["columns"]]


STEPS = {
    "initialize_vehicles": ExtensionStep(
        vehicles.initialize_vehicles,
        _settings("initialize_vehicles"),
        lambda options: [f"households.{vehicles.CARS}"],
        lambda options: ["vehicles"],
        "one vehicle per car each household owns, for the run",
    ),
    "scale_operating_cost": ExtensionStep(
        vehicles.scale_operating_cost,
        _scale_options,
        lambda options: ["vehicles"],
        lambda options: ["vehicles.auto_operating_cost"],
        "scale what a mile costs in each vehicle to the mean the skims assume",
        meets=lambda options: "a mean of all vehicles",
        summed=True,
    ),
    "school_escort_participants": ExtensionStep(
        escorting.participants,
        _escortees_options,
        lambda options: [f"persons.{c}" for c in escorting.READS],
        lambda options: escorting.PARTICIPANT_LINKS,
        "the children to escort to school and the adults who could take them, for the run",
    ),
    "school_escort_tours": ExtensionStep(
        escorting.tours,
        _settings(
            "school_escort_tours",
            tuple(escorting.ORDERS.values()),
            tuple(escorting.ORDERS.values()),
            "drop_off_order: and pick_up_order:, the persons columns that order the children in a car",
            tuple(escorting.ORDERS.values()),
        ),
        escorting.tours_reads,
        lambda options: ["escort_bundles", "tours"],
        "the escort bundles, the pure escort tours, and the escorted tours moved to the school hours",
    ),
    "renumber_tours": ExtensionStep(
        escorting.number_tours,
        _settings("renumber_tours"),
        lambda options: ["tours.tour_type"],
        lambda options: [f"tours.{c}" for c in escorting.TOUR_COUNTS],
        "each person's tours numbered again, the pure escort tours among them",
    ),
    "school_escort_trips": ExtensionStep(
        escorting.trips,
        _settings("school_escort_trips"),
        lambda options: list(escorting.TRIPS_READS),
        lambda options: ["trips", "tours.stop_frequency"],
        "the school escort trips in place of the escorted half tours' trips",
    ),
    "school_escort_tour_modes": ExtensionStep(
        escorting.tour_modes,
        _settings("school_escort_tour_modes"),
        lambda options: ["escort_bundles", "tours.tour_mode"],
        lambda options: ["tours.tour_mode"],
        "escorted children's school tours take their chauffeur's tour mode",
    ),
    "school_escort_trip_modes": ExtensionStep(
        escorting.trip_modes,
        _settings("school_escort_trip_modes"),
        lambda options: ["escort_bundles", "trips.school_escort", "trips.escort_participants", "trips.trip_mode"],
        lambda options: ["trips.trip_mode"],
        "escorted children's school escort trips take their chauffeur's trip mode",
    ),
    "trip_purpose_and_destination": ExtensionStep(
        trip_purpose_and_destination.trip_purpose_and_destination,
        _tries_options,
        lambda options: ["trips", "log"],
        lambda options: ["trips", "log"],
        "another try for the legs whose stops found no zone; what still fails is dropped",
        check=trip_purpose_and_destination.check,
        micro="it tries again the stops that found no zone",
    ),
    "parked_trip_ends": ExtensionStep(
        write_trip_matrices.parked_trip_ends,
        write_trip_matrices.ends_options,
        lambda options: [f"trips.{c}" for c in write_trip_matrices.ENDS_READS],
        lambda options: [f"trips.{c}" for c in write_trip_matrices.ENDS],
        "the zones the matrices count each trip between: a trip that parks ends at its parking zone",
    ),
    "write_trip_matrices": ExtensionStep(
        write_trip_matrices.write_trip_matrices,
        write_trip_matrices.options,
        lambda options: [f"od_matrices.{options['matrices']}"],
        lambda options: [],
        "the trip matrices as OMX files in the package's folder of the run's outputs",
        check=write_trip_matrices.check,
    ),
    "trip_distances": ExtensionStep(
        summaries.trip_distances,
        _distance_options,
        lambda options: ["trips.trip_mode", "trips.depart_period"],
        lambda options: [f"trips.{c}" for c in options["columns"]],
        "each trip's distance by its mode, from the skims",
        check=summaries.check,
        skims=summaries.skims_of,
    ),
    "disaggregate_accessibility": ExtensionStep(
        disaggregate_accessibility.accessibility,
        _accessibility_options,
        lambda options: ["zones", "households"],
        _accessibility_writes,
        "destination choice logsums of made-up households in each zone, averaged onto the households",
        check=disaggregate_accessibility.check,
        skims=_skims_of_nearest,
        runs_models=True,
    ),
    "nearest_external_station": ExtensionStep(
        external_travel.nearest_station,
        _nearest_options(
            "nearest_external_station",
            ("stations", "nearest"),
            ("stations", "nearest"),
            "stations: (the zones column above 0 at a station) and nearest: {skim: ..., period: ...}",
        ),
        lambda options: ["zones"],
        lambda options: ["zones.closest_external_zone", "zones.dist_to_external_zone"],
        "each zone's nearest station on the region's edge",
        skims=_skims_of_nearest,
    ),
    "write_tables": WRITE_TABLES,
}
