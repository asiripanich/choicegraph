# School escorting

ActivitySim's school escorting picks, for each household with children to take to
school, who takes which child and how, three times: on the way there
(`activitysim.school_escorting_outbound`), on the way back
(`activitysim.school_escorting_inbound`), and on the way there again knowing the way
back (`activitysim.school_escorting_outbound_cond`). A step the extension ships,
`activitysim.school_escort_participants`, runs first and links each household to its children to escort
(`child1` to `child3`: students under 16 with a mandatory day, youngest first) and to the
adults who could take them (`chauf1`, `chauf2`), as ActivitySim's
determine_escorting_participants ranks them. Each choice is an `escort_alts` row
(ActivitySim's school_escorting_alts.csv: which bundle each child is in and who
takes each child: 0 nobody, 1 or 3 a ride share with chauffeur 1 or 2, 2 or 4 a pure escort tour of chauffeur 1 or 2),
linked as `households.school_escorting_outbound`, `school_escorting_inbound` and `school_escorting_outbound_cond`.
Later stages read earlier choices through those links (`school_escorting_outbound.chauf1`).

The MTC specs come from `benchmarks/activitysim/scripts/asim_school_escorting.py`, which
turns ActivitySim's preprocessor into each spec's `prepare:` block. It reproduces two
things ActivitySim does by accident: child 1's school start hour is an 8-bit number in
ActivitySim, so the hour times 60 wraps around past 127, and `chauf % 2 == 0` also counts
0 (no chauffeur) as a pure escort. On ActivitySim's own choosers over 4 seeds, every
prepare column matches ActivitySim's preprocessor and every probability matches
ActivitySim's utilities to within 1e-7. In our own runs about 212 of 437 households
choose to escort on seed 1, against ActivitySim's 201 of 429.

Five more steps the extension ships then build what ActivitySim builds from these choices
(its school_escort_tours_trips.py):

- `activitysim.school_escort_tours` (after `school_escorting_outbound_cond`, `drop_off_order:` and `pick_up_order:` under
  `with:` name the persons columns that order the children in a bundle, the car time from home to school in the
  morning and in the evening on MTC) makes
  an `escort_bundles` row per bundle, adds a pure escort tour for each pure escort bundle,
  tags the chauffeur's and children's tours (`school_esc_outbound`, `school_esc_inbound`,
  `num_escortees`), moves their start or end to the school times and marks the persons'
  time windows.
- `activitysim.renumber_tours` (after `non_mandatory_tour_frequency`) numbers every person's
  tours again in creation order, as ActivitySim's recompute_tour_count_statistics does.
- `activitysim.school_escort_trips` (after `stop_frequency`) replaces the generated trips on each escorted
  half tour with the bundle's drop-off or pick-up trips (`trips.school_escort`,
  `escort_participants`, `num_escortees`, linked to the bundle) and sets the tours'
  `stop_frequency` again.
- `activitysim.school_escort_tour_modes` (after `tour_mode_choice`) and `activitysim.school_escort_trip_modes` (after
  `trip_mode_choice`) give escorted children their chauffeur's tour and trip mode.

`stop_frequency` sets `school_escort` false on the trips it makes, and trip purpose,
destination and scheduling skip escort trips. The MTC specs take prototype_mtc_extended's
escort terms: pure escort tours skip non-mandatory destination choice and keep their
fixed time in scheduling, escorted half tours get no stops, and drive alone (and shared
ride 2) are not available with one (two) or more children in the car.

A pure escort pick-up tour of several children takes the first school as its destination, so
the chauffeur's trips join up: home, first school, next school, home (ActivitySim uses the
last school, so its way out ends at a school the pick-ups do not start from; about 28,000 tours
in a full MTC run). Three more things differ on purpose: an escorted tour's duration is worked
out again from its new start and end, a child escorted only home starts that trip at school
(not at the chauffeur's last stop), a trip's `num_escortees` counts the children in the
car (ActivitySim gives every trip 1, so drive alone is never available on its trips).

Who is escorted, and by whom, can be changed. These are the numbers that `school_escort_participants` has when its file
does not give them, under the names of ActivitySim's `school_escorting.yaml` in small letters. The two adults of a
household with the highest sum of the three weights are its chauffeurs:

```yaml
# models/school_escort_participants.yaml
with:
  escortee_age_cutoff: 16     # a child to escort is younger
  chaperone_age_cutoff: 18    # a chauffeur is older
  person_weight: 100          # times ptype
  gender_weight: 10           # times 1 for a man, 2 for a woman
  age_weight: 1               # for one over 25
```

**Models of your own can choose instead.** The steps that make the tours and trips read only which `escort_alts` row each household is linked to, on the way there and back. In
[the Brisbane example](../../brisbane-lifts.md) two models choose for one child after another who drives, before the hours of work, so that a parent's work fits around the school.
