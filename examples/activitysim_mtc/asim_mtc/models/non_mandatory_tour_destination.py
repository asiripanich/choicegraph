"""Non-mandatory tour destination: non_mandatory_tour_destination.yaml/.csv/coefficients, imported via
_tourdest (segment = tour_type, size selector non_mandatory, origin home zone, periods 14/14).
The escortkids/escortnokids spec columns are not used by ActivitySim's SEGMENTS and are not imported."""

from asim_mtc.models._tourdest import TourDest

STEP = "non_mandatory_tour_destination"
TYPES = ["shopping", "othmaint", "othdiscr", "eatout", "social", "escort"]
TD = TourDest(
    STEP,
    "non_mandatory_tour_destination.yaml",
    "non_mandatory",
    "non_mandatory",
    {t: t for t in TYPES},
    "home_zone_id",
    "non_mandatory_tour_frequency",
)
build, run, check = TD.build, TD.run, TD.check

if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped, getattr(m, "rewritten", None))
    print(check())
