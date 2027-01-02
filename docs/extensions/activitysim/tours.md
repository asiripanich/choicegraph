# Tour scheduling, cross-border and joint tours

## Scheduling

`activitysim.mandatory_tour_scheduling` picks each mandatory tour's start and end hour
from the `tdd_alts` table (ActivitySim's tour_departure_and_duration_alternatives.csv,
which the MTC inputs load), on the persons' time windows. ActivitySim segments the
model by purpose, so the MTC project uses it twice, a work spec and then a school
spec. The school step continues the work step's windows and tour order, so a
work_and_school person's school tour starts after the work tour ends, as in ActivitySim.
Each spec's `prepare:` block gives the tour the person's columns and what the tour mode
logsum reads; `logsum_inputs` evaluates that logsum once per pair of periods.
`tdd_alts` holds the periods and the logsum's durations by purpose as derived columns.
The tour's own values, such as cars, age and income, are looked up once for the tour and used
for every pair:

![What the logsum of one tour reads for each of 15 pairs of periods: the periods and hours of each pair, and the tour's cars, age
and income, looked up once and copied](../../_static/period-pairs.svg)

Over 4 seeds on the full MTC sample, start, end and duration shares by purpose were
within noise of ActivitySim 1.6.0 (77 cells, 4 over 2 se, none over 3).

## Cross-border tours

SANDAG's cross-border model (ActivitySim's prototype_sandag_xborder, last shipped with
ActivitySim 1.2) starts from tours, not households: each tour gets its start and end,
then its origin, a port of entry, together with its destination. Two models do this.

`activitysim.tour_scheduling_probabilistic` draws each tour's start and end from a table
of observed shares (ActivitySim's tour_scheduling_probs.csv, one row per purpose_id and
one column per `<start>_<end>`). The project's spec is that file, unchanged, as a
`probabilities:` spec; the [start_end kind](kinds.md#start_end) sets the tours' start, end and
duration.

```yaml
# models/tour_scheduling_probabilistic.yaml
unit: tours
probabilities: {table: tour_scheduling_probs.csv, match: [purpose_id]}   # PROBS_JOIN_COLS
```

`activitysim.tour_od_choice` chooses each tour's origin and destination together. The
project's spec is a destination model from the origin in a chooser column, written as
any other location model (`orig.x` reads the origin zone, such as its port of entry
number or the population it reaches in Mexico); the [od kind](kinds.md#od) runs it from every
origin and the tour chooses among all the pairs. The project marks the origins with a
zones column, its version of `ORIG_FILTER: original_MAZ > 0`, and its own package
declares the tours link `origin` (`tours: {links: {origin: {to: zones}}}`), which the
household models leave out because they start every tour from home:

```yaml
# models/tour_od_choice.yaml
unit: tours
alternatives_from: zones
od: {orig: chooser.origin, period: AM}
logsums: {tour_mode_choice: tour_mode_choice.yaml}
sample: {size: 30}                          # SAMPLE_SIZE
utilities:
  - log(1 + dest.size_term)
  - orig.colonia_pop_accessibility
  - p.otay_mesa[chooser.is_mandatory] * (orig.poe_id == 1)
  # ...
  - p.mode_logsum * logsum.tour_mode_choice
```

```yaml
# models/tour_od_choice.yaml, at its top
with: {origins: is_port_of_entry, home: home_zone_id}
```

Neither has run against ActivitySim's own cross-border example, which needs SANDAG's
extension code; both are checked on a small project (the pairs' shares against the
logit worked out by hand, the start and end shares against the table).

## Joint tours

`activitysim.joint_tour_frequency` lets each household with two or more travel-active
members choose its fully joint tours, after mandatory scheduling. Its tours belong to
the household's point person (ActivitySim takes PNUM 1, which the MTC project declares
as `households.point_person`). The spec reads how long members are free together, as
ActivitySim's hh_time_window_overlap gives it, from a prepare function the extension
supplies:

```yaml
prepare:
  python: time_window_overlaps.household_overlaps
  adds: [time_window_overlap_adult, time_window_overlap_child, time_window_overlap_adult_child]
```

A member is free in an hour unless it lies strictly inside one of their tours, over the
hours of `tdd_alts`. For each pair of members the overlap is the longest run of hours
both are free, and the household takes the longest among adult pairs, child pairs and
adult-child pairs (0 with no such pair). It reads `persons.adult`. The members-by-pattern
counts (`cdap_home_full_max3` and the rest) are household formulas in the MTC project.
Over 4 seeds on the full MTC sample, the choice shares were within noise of ActivitySim
1.6.0 (largest gap 1.5 se, on 1_Eat).

`activitysim.joint_tour_composition` then picks each joint tour's party: adults,
children or mixed (`tours.composition`). Its spec names `time_window_overlaps.tour_overlaps`, the
same overlaps for the household of the tour's person. ActivitySim's spec compares
`tour_type` with `'eat'` and `'disc'`, which never match its purposes (`eatout`,
`othdiscr`); the MTC spec keeps those terms as written, so it runs as ActivitySim does.
Over 4 seeds the shares were within noise (454 and 421 joint tours; largest gap 1.1 se).

`activitysim.joint_tour_frequency_composition` does both at once, as SANDAG ABM3 does:
each household chooses its joint tours and their parties in one choice among the 150
alternatives of `jtfc_alts`. Each alternative lists up to two tours, one slot each: a
purpose code (`purpose1`, `purpose2`) and a party code (`party1`, `party2`). The MTC
project carries SANDAG's spec, coefficients and alternatives; to run it, list
`joint_tour_frequency_composition` in package.yaml in place of the two above. There is no alternative without a tour,
since SANDAG's households choose only when CDAP gave them a joint tour
(`has_joint_tour`, from CDAP's joint tour option, see [cdap](kinds.md#cdap)); the MTC step, which
runs CDAP without that option, uses `participates_in_jtf_model` instead.
`shopping_accessibility` and `othdiscr_accessibility` come from disaggregate
accessibility. The MTC project leaves that step off (see [Disaggregate accessibility](location-models.md#disaggregate-accessibility)), and
the spec sets them to 0, as it was when checked against ActivitySim. A few of SANDAG's
terms read a column other than their name says (the spec's header lists them); they are
kept as written. On 2,000 MTC households over 3 seeds, the utilities matched those
ActivitySim 1.6.0 works out from SANDAG's files to 1e-12, and the tours made from the
choices matched ActivitySim's create_joint_tours row for row.

`activitysim.joint_tour_participation` decides who goes, with the `participation` kind.
Each member of the household of the tour's person is a candidate (adults only or children
only rule the others out), as a `joint_tour_participants` row keyed `tour_id * 100 + PNUM`,
linked to its tour and person. The project's spec has unit `joint_tour_participants` and names
`time_window_overlaps.participant_overlaps`, each candidate's longest overlap with the rest of their
household by kind. A tour's draw stands once its party fits: two or more people, and for
a mixed tour at least one adult and one child. The other tours draw again, from the same
probabilities, up to `max_iterations` times.

Afterwards the rows are the participants (`participant_num` 1.. within each tour), the
tour's person is participant 1, `tours.number_of_participants` counts them and
`tours.participants` links the tour to them. Generation sets `number_of_participants: 1`
on mandatory tours. Over 4 seeds, parties averaged 2.47 people here and 2.41 in
ActivitySim; for each household size the mixed tours took the same number of people.

`activitysim.joint_tour_destination` then picks each joint tour's destination zone and
sets `tours.destination`. ActivitySim runs its non-mandatory destination spec here, one
segment per tour type, so the MTC spec indexes the distance and size coefficients by
`chooser.tour_type` (`non_mandatory_tour_destination.csv`) and draws 30 zones with the
same utility without its logsum. ActivitySim's mode choice logsum sees only
the tour person's columns, not the tour, so it is worked out for a tour that is not
joint, has one participant, leaves and returns in the midday period and lasts no time;
the spec fixes the last two with `logsum_inputs`. Over 4 seeds the mean distance from
home was 0.93 miles here and 0.90 in ActivitySim (0.9 se), within noise for every tour
type.

`activitysim.joint_tour_scheduling` then picks each joint tour's start and end hour. Its
`sequence:` block runs tour 1 of every household before tour 2 (`previous_by: household`,
a prepare: column from the tour's person) and names `participants` as the timetable, so a
tour sees the union of its participants' windows, which mandatory scheduling filled, and
its choice fills each of them. As in ActivitySim there is no mode choice logsum here.
Over 4 seeds the mean start was 12.3 here and 12.4 in ActivitySim and the mean duration
2.56 hours and 2.49 hours, both within noise.

`activitysim.non_mandatory_tour_frequency` then gives each person who goes out that day
(cdap M or N) their non-mandatory tours. The spec chooses among the 96 alternatives of
`nmtf_alts` (ActivitySim's alternatives file, loaded as a table), with every coefficient
indexed by `chooser.ptype` in place of ActivitySim's eight segment files, and the step's
`extend:` adds ActivitySim's extra escort and other tours. `max_window` comes from
`time_window_overlaps.person_windows`: the person's longest run of free hours, counting the joint
tours they go on. Over 4 seeds the share of choosers with a non-mandatory tour was 48.3%
here and 47.6% in ActivitySim (about 2 se), and tours per chooser 0.669 and 0.658; the
spec, coefficients, chooser columns and windows match ActivitySim's, so the [40-seed
comparison](coverage.md) rechecks it.

`activitysim.non_mandatory_tour_destination` then picks each non-mandatory tour's
destination zone with the same spec, coefficients, sample and `logsum_inputs` as the
joint tour destination step, filtered to `chooser.tour_category == 'non_mandatory'`.
Over 4 seeds the mean distance from home was 0.927 miles here and 0.922 in ActivitySim
(1.1 se), every tour type within noise, and 7.6% and 7.7% of tours stayed in the home
zone.

`activitysim.non_mandatory_tour_scheduling` then picks each non-mandatory tour's start and
end hour. Its `sequence:` block runs each person's first tour before their second on the
person's own windows, which mandatory and joint scheduling filled, and `tt.remaining`
gives ActivitySim's remaining unscheduled hours. As in ActivitySim there is no mode choice
logsum here. Over 4 seeds the mean start was 12.82 here and 12.77 in ActivitySim (1.4 se)
and the mean duration 2.80 hours in both, every tour type within noise.

`activitysim.tour_mode_choice` then picks each tour's main mode with the nested logit in
`tour_mode_choice.yaml`, the spec the location and scheduling models already read for
their logsums. For the step itself the spec's `prepare:` block adds the tour's columns:
its purpose, its out and in skim periods from the scheduled hours, and the flags and
person columns of ActivitySim's preprocessor. Given ActivitySim's own tours (destination,
hours, person and household columns), the logsum here matched ActivitySim's
`mode_choice_logsum` to within 1e-6 on all 36,297 tours of 4 seeds, and ActivitySim's
chosen modes were within noise of the probabilities here (chi-square p = 0.29).

`activitysim.atwork_subtour_frequency` picks each work tour's at-work subtours among the
six alternatives of `atwork_subtour_frequency_alternatives.csv` and makes the eat,
business and maint tours, each linked to its work tour (`parent_tour`) and its person and
numbered within the work tour as ActivitySim numbers them. The spec's `prepare:` block
reads the person's tour counts, the joint tours the person goes on by purpose
(`num_joint_discr` and `num_joint_maint_shop_eat` in the region's persons columns) and
the home zone's retail accessibility, as ActivitySim's persons_merged gives it. Over 4
seeds and about 14,000 work tours, every alternative's share was within noise of
ActivitySim's (no subtours 80.4% here and 80.3% there, one eat subtour 15.7% and 16.0%,
all |z| < 1.2).

`activitysim.atwork_subtour_destination` then picks each subtour's zone from the
person's workplace with `atwork_subtour_destination.yaml`: distance, the atwork size term
(0.742 RETEMPN + 0.258 HEREMPN) and the tour mode logsum, among 30 zones drawn without
the logsum. As in ActivitySim, the logsum's choosers carry the person's columns and the
atwork purpose but no parent tour. Over 4 seeds the mean distance from the workplace was
0.70 miles here and 0.71 in ActivitySim (1.4 se), with 11.9% and 11.2% in the workplace
zone.

`activitysim.atwork_subtour_scheduling` gives each subtour its start and end hours with
`sequence: {rounds: tour_num, timetable: parent_tour, inside: [start, end]}`: only the
parent work tour's hours are free, so the first subtour fits inside the work tour and the
second around the first. Its `prepare:` block reads the off-peak auto time from the
workplace to the subtour's destination and back. Over 4 seeds no subtour fell outside its
work tour, and the mean start was 11.75 here and 11.71 in ActivitySim (0.8 se), with mean
duration 0.83 and 0.81 hours.

`activitysim.atwork_subtour_mode_choice` runs the project's `tour_mode_choice.yaml`
again, with the extension's filter `chooser.tour_category == 'atwork'`, while
`activitysim.tour_mode_choice` keeps the other tours. The spec's `prepare:` block sets
the atwork purpose, the workplace as origin and the parent tour's mode for subtours. On
ActivitySim's own subtours over 4 seeds, the mode logsum matched ActivitySim's within
3.3e-7 on all 2,772. In full runs walk took 83.7% of subtours in both, and the other
mode shares differed by noise (chi-square 9.7 on 10 degrees of freedom).
