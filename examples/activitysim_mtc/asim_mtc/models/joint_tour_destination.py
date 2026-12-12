"""Joint tour destination: joint_tour_destination.yaml includes non_mandatory_tour_destination.yaml, so the
spec is the same; choosers are joint tours (merged with the point person's persons_merged row),
inputs at the joint_tour_participation checkpoint."""

from asim_mtc.models._tourdest import TourDest

STEP = "joint_tour_destination"
TYPES = ["shopping", "othmaint", "othdiscr", "eatout", "social", "escort"]
TD = TourDest(
    STEP,
    "non_mandatory_tour_destination.yaml",
    "joint",
    "non_mandatory",
    {t: t for t in TYPES},
    "home_zone_id",
    "joint_tour_participation",
)
build, run, check = TD.build, TD.run, TD.check

if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped)
    print(check())
