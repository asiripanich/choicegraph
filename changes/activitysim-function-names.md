### ActivitySim

- **The functions that an imported spec asks for are named in full.** Under `python:`, a spec writes `time_window_overlaps.household_overlaps` and `ride_hail_waits.ride_hail_draws`, which were `windows.` and `waits.`. A project that was made with an earlier version needs the new names in its specs, or a new import ([Tours](docs/extensions/activitysim/tours.md)).
