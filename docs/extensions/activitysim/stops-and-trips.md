# Stops and trips

```{raw} html
:file: ../../_generated/showcase/tour-trips.html
```

Stop frequency makes a tour's trips, and trip purpose, trip destination, trip scheduling and
trip mode fill them in, in that order. The sections below take them in turn.

`activitysim.stop_frequency` picks how many stops each tour makes out and back (16
alternatives, up to 3 each way) and makes the `trips` table: one trip per stop and one
more in each direction, numbered within the direction (`trip_num`, `trip_count`), each
linked to its tour and person. Until trip destination picks the stops, an outbound trip
runs from the tour's origin to its destination and an inbound trip the other way.
ActivitySim keeps one spec and coefficient file per primary purpose; the MTC project has
one `stop_frequency.yaml` whose coefficients are indexed by `chooser.primary_purpose`,
written by `choicegraph/extensions/activitysim/importer/segments.py` from the ten converted
specs. Its probabilities match the ten specs' within 1e-15. `primary_purpose` is a tours
column in the MTC package (univ for a university student's school tour, atwork for a
subtour), so the trip models can read it too.

ActivitySim's preprocessor counts the household's shopping and maintenance tours but looks
the count up by the tour's person id, not its household id, so most tours read another
household's count or 0. The MTC project counts the tour's own household. On ActivitySim's
own tours over 4 seeds, the spec with ActivitySim's lookup predicts ActivitySim's choices
within noise (chi-square 19.5 on 15 degrees of freedom), and with the household's own
count it expects 0.6 points more tours without stops (75.4% against 74.8%).

`activitysim.trip_purpose` gives each stop its purpose. As in ActivitySim, the last trip
of each direction has no choice to make: stop frequency gives it the tour's
`primary_purpose` on the way out and `return_purpose` on the way back (home, or work for
an at-work subtour; the stop frequency spec's `prepare:` names it). The other trips draw
from ActivitySim's `trip_purpose_probs.csv`, unchanged, as a
[probability table](../../models/spec.md#probability-tables) matched on the tour's primary
purpose, the direction, the person type and the tour's start hour. On ActivitySim's own
15,519 intermediate trips over 4 seeds, the table predicts ActivitySim's purposes within
noise (chi-square 1.4 on 7 degrees of freedom), and every last trip gets ActivitySim's
rule.

`activitysim.trip_destination` picks each stop's zone with the
[stops kind](kinds.md#stops): one trip number at a time, so each stop starts where the one before
it ended. The MTC spec is ActivitySim's `trip_destination.csv` with one coefficient
segment per primary purpose: the detour's distance, the trip purpose's size term and the
trip mode logsums of both legs (origin to stop, stop to the half tour's end), among 30
zones drawn from the sample model. Both logsums use `trip_mode_choice.yaml`, the trip mode
spec, under two names; the second sets the trip's origin to each zone with
`logsum_inputs:`. The trip columns the two specs share (the tour's mode, the person's
value of time, the half tour's end, the origin's density) are in the MTC package's
`entities.yaml`. ActivitySim's spec swaps the work coefficients of its two distance rows
and reads stop-to-home distance on different legs in the sample and main specs; the MTC
spec keeps both as they are.

On ActivitySim's own 15,519 stops over 4 seeds, with ActivitySim's origins, the trip mode
logsums and the sample probabilities match ActivitySim's saved sample within float32
rounding, and given ActivitySim's drawn zones the spec predicts its choices within noise
(chi-square 15.1 on 24 degrees of freedom, seed 1). The stops of our own runs land in the
same zones as ActivitySim's (chi-square 7.7 on 12 degrees of freedom by zone, 49.8 on 58
by purpose and zone). Neither run has a failed stop on MTC, so the next step,
`activitysim.trip_purpose_and_destination`, has nothing to do there. Where a stop does fail, it
gives the stop's leg (the trips of the same tour and direction) another try, as
ActivitySim's trip_purpose_and_destination does: the purposes again with the project's
`trip_purpose` step, then the zones with its `trip_destination` step, up to
`max_iterations` times (5 on MTC), each try with random numbers of its own and logged
as `trip_purpose.retry1`, `trip_destination.retry1` and so on. The tries run on the trips of
the legs that failed and nothing is written to the world until the last try, so the whole
trips table is built once for all the tries, not again after each. What still fails after the
last try is dropped as ActivitySim's cleanup_failed_trips drops it: the rest of the leg is
numbered again, and each trip but the first out starts where the trip before it in the
tour ended.

```yaml
# models/trip_purpose_and_destination.yaml
with: {max_iterations: 5}     # purpose: and destination: name the two steps, if they are not trip_purpose and trip_destination
```

`activitysim.trip_scheduling` picks the hour each trip leaves with the
[departures kind](kinds.md#departures). The first trip out leaves when the tour starts, the last
trip back when it ends, and an at-work subtour's trips at its own start and end. The other
trips draw from ActivitySim's `trip_scheduling_probs.csv`, unchanged, as a
[probability table](../../models/spec.md#probability-tables) matched on the primary purpose,
the direction, the tour's hour and the trip number. Each draw keeps only the hours its
tour leaves open after the trip before it, and a direction with a trip that has no hour
left draws again, up to 100 times, as in ActivitySim's departure mode. In the last try a
trip with no hour leaves at the first hour it may (`choose_most_initial`). ActivitySim's
version 1 rule that a trip back can't leave before the last trip out is kept, with its
quirk: a tour with no trip out to draw gives its trips back no hour, so they fail every
try and leave at the tour's end. In ActivitySim they do so only while some other tour of the
run still has a trip out to place. Here they always do, so that the hours of a household do
not depend on the others.

On ActivitySim's own 93,657 trips over 4 seeds, 20 of our draws predict ActivitySim's
hours within noise: chi-square 14.7 on 16 degrees of freedom out, 15.2 on 18 back, and
145.8 on 142 by primary purpose; every fixed trip leaves at ActivitySim's hour. In our
own runs the drawn trips leave at the same hours as ActivitySim's (chi-square 18.5 on 18
degrees of freedom). By primary purpose the hours differ beyond noise, but so do the tour
hours the trips start from (chi-square 248 on 162), so the gap comes from the tours
before this step.

Two of ActivitySim's modes are ported: the departure mode with `choose_most_initial`, used here, and the relative mode,
which SANDAG's ABM3 uses ([`relative: true`](kinds.md#departures)). `drop_and_cleanup` and the stop duration mode are not.

ARC times trips in two stages instead, and the MTC project carries both specs, converted
from ARC's files, to put in place of `trip_scheduling` (the step list shows how).
`activitysim.trip_scheduling_choice` picks how many hours each tour with stops spends on
its stops out and back, among `schedule_alts`, and links the choice as
`tours.leg_schedule`; ARC's rows of -999 that rule out impossible splits are the spec's
`availability:`. `activitysim.trip_departure_choice` then gives each trip its hour with the
[leg_departures kind](kinds.md#leg_departures). The tour counts of stops by purpose, the zones
where the main leg starts and ends, and the sine and cosine of the start hour are formulas
in the MTC tours' `entities.yaml` and the spec's `prepare:` block. Two quirks of ARC's
files are kept: the cosine and sine terms divide the start hour by 48, ARC's half hours,
and the departure spec rules out more hours at a stop than the hours out, for trips back
as well.

On ActivitySim's own tours over 4 seeds (about 2,400 a seed with stops, 700 legs with
trips in between), both specs give ActivitySim's utilities for every alternative within
3e-14, and given ActivitySim's chosen splits every trip leaves at ActivitySim's hour. In
our own runs over 4 seeds the hours out and back match ActivitySim's within each tour
duration (chi-square 162.5 on 164 degrees of freedom), and the trips in between leave
at the same hours into their legs (45.3 on 35).

`activitysim.trip_mode_choice` then picks each trip's mode with `trip_mode_choice.yaml`,
the spec trip destination reads for its logsums. For the step itself the spec's
`prepare:` block gives the skim period of the hour the trip leaves. Given ActivitySim's
own 93,657 trips over 4 seeds, the logsum here matched ActivitySim's
`mode_choice_logsum` within 5.2e-7 on every trip, and ActivitySim's chosen modes were
within noise of the probabilities here (chi-square 6.8 on 11 degrees of freedom, 65.3 on
88 by primary purpose). In our own runs the trip modes match ActivitySim's within each
tour mode (chi-square 54.3 on 54); overall shares differ a little (walk 65.8% here
against 66.3%) because the tour modes of the trips do, upstream.
