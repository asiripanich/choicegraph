"""Write the ActivitySim configs that match the starter MTC project, for parity runs.

    python benchmarks/activitysim/scripts/mtc_reference_configs.py EXAMPLE OUT

EXAMPLE is ActivitySim's prototype_mtc_extended folder (with configs/ and
configs_extended/configs/). The starter project runs prototype_mtc's specs, plus the
models only prototype_mtc_extended has (vehicles, school escorting, vehicle
allocation, disaggregate accessibility, shadow pricing) and the school escort lines
those add to other specs. prototype_mtc_extended itself differs from that in ways
the project leaves out, so its own runs are not the project's reference:

- demonstration rows its files say to remove for a model run: a 4out_3in stop
  alternative (with a new othdiscr stop frequency spec and trip scheduling rows for
  it) and an extra non-mandatory tour frequency alternative;
- re-estimated non-mandatory tour scheduling and destination size terms;
- mode choice costs per allocated vehicle, where prototype_mtc has one cost a mile;
- a bug: its trip mode preprocessor counts every trip as escorting one child
  (len(''.split('_')) is 1), so no trip drives alone.

Both examples share one more bug, fixed here too: the stop frequency preprocessor
looks up the household's shopping and maintenance tour counts by person id
(num_hh_shop_tours, num_hh_maint_tours), so most tours get 0 and their negative
terms drop out, which gives more stops than the specs intend.

Run ActivitySim with `-c OUT -c configs -c configs_extended/configs`: OUT holds
prototype_mtc_extended's settings and shadow pricing, the files whose only change
is school escorting, and prototype_mtc's specs with the school escort rows added.
prototype_mtc's own files come next, then prototype_mtc_extended's new models.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

# prototype_mtc_extended's file, as is: settings, shadow pricing and files whose only
# change is for school escorting
AS_IS = [
    "settings.yaml",
    "shadow_pricing.yaml",
    "annotate_landuse.csv",  # TOTENR_univ, TOTEMP_scaled: the shadow pricing targets
    "non_mandatory_tour_destination.yaml",
    "non_mandatory_tour_scheduling.yaml",
    "non_mandatory_tour_scheduling_annotate_tours_preprocessor.csv",
    "stop_frequency_annotate_tours_preprocessor.csv",
]

# prototype_mtc's file with prototype_mtc_extended's school escort rows added
WITH_ESCORT_ROWS = [
    "stop_frequency_work.csv",
    "stop_frequency_school.csv",
    "stop_frequency_univ.csv",
    "stop_frequency_escort.csv",
    "stop_frequency_coefficients_work.csv",
    "stop_frequency_coefficients_school.csv",
    "stop_frequency_coefficients_univ.csv",
    "stop_frequency_coefficients_escort.csv",
    "tour_scheduling_nonmandatory.csv",
    "tour_scheduling_nonmandatory_coefficients.csv",
    "tour_mode_choice.csv",
    "trip_mode_choice.csv",
    "trip_mode_choice_annotate_trips_preprocessor.csv",
]

# the trip preprocessor's count of children in the car, with an empty list counted as 0
BUGGY = "df.escort_participants.fillna('').apply(lambda x: len(x.split('_')))"
FIXED = "df.escort_participants.fillna('').apply(lambda x: len(x.split('_')) if x else 0)"

# the stop frequency preprocessor's household tour counts, looked up by person id
STOP_FREQUENCY = "stop_frequency_annotate_tours_preprocessor.csv"
STOP_BUGGY = [
    "reindex_i(df[df.tour_type==SHOP_TOUR].groupby('household_id').size(), df.person_id)",
    "reindex_i(df[df.tour_type==MAINT_TOUR].groupby('household_id').size(), df.person_id)",
]


def escort_rows(base: list[str], ext: list[str]) -> list[str]:
    have = set(base)
    keys = ("school escort", "school_escort", "num_escortees", "unavail")
    return [r for r in ext if r not in have and any(k in r.lower() for k in keys)]


def main(argv=None) -> None:
    example, out = (Path(a) for a in (argv or sys.argv[1:]))
    mtc, ext = example / "configs", example / "configs_extended" / "configs"
    out.mkdir(parents=True, exist_ok=True)
    for f in AS_IS:
        shutil.copy(ext / f, out / f)
    text = (out / STOP_FREQUENCY).read_text()
    for buggy in STOP_BUGGY:
        assert buggy in text
        text = text.replace(buggy, buggy.replace("df.person_id)", "df.household_id)"))
    (out / STOP_FREQUENCY).write_text(text)
    for f in WITH_ESCORT_ROWS:
        base = (mtc / f).read_text().rstrip("\n").splitlines()
        add = escort_rows(base, (ext / f).read_text().rstrip("\n").splitlines())
        if not add:
            raise SystemExit(f"{f}: no school escort rows found")
        text = "\n".join(base + add) + "\n"
        if f == "trip_mode_choice_annotate_trips_preprocessor.csv":
            assert BUGGY in text
            text = text.replace(BUGGY, FIXED)
        (out / f).write_text(text)
        print(f"{f}: {len(add)} rows added")


if __name__ == "__main__":
    main()
