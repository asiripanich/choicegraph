# Who takes the children to school?

**In Brisbane someone of the home drives seven of ten children to school.** In this model that is a person too: a parent whose work has to fit
the school's hour, and whose car is gone for that time.

```{raw} html
:file: _generated/showcase/video-brisbane-lifts.html
```

![The day of a home of the run with one car, two parents who work and two children: who is out at each hour, who drives the children, and where the car is](_static/brisbane/school-run.svg)

*A home of the run, in Wilston, with names that we made up.* At 8:00 Ann takes both children to school in Grange and drives on to work. At 14:30 she
fetches them on her way home. Ben would like the car too, but the home gains more when Ann has it, so he takes the bus.

## How a home decides

![A child's hours at school come first. Then the home chooses who drives the child there: the first or the second parent, on the way to work or only for it, or nobody of the home. The next child often goes along. The parent's day fits around it: work begins after the school, and the car is out with that parent](_static/brisbane/who-drives.svg)

1. **The school says when.** When a child leaves for school and for home is chosen before anything that a parent does.
2. **Each child gets one of five answers**, the youngest first: one parent or the other, on the way to work or only for it, or nobody of the home. Then the same for
   the way home.
3. **Children with the same parent share the car.** It leaves in the half hour of the youngest, and those of one school get out together.
4. **Work fits around it.** Who drops a child on the way chooses among the times of work that begin with that. A drive only for the child is a tour of its own.
5. **The car is out with that parent**, and [the home shares its cars](brisbane-cars.md) with that known. In a home with one car, only one parent can drive.

"Nobody of the home" is a child who walks, cycles, takes the bus, or rides with somebody else's parent. How the child goes then is
[chosen as for everyone](brisbane-estimates.md).

## What decides it

Two models choose, one for the way there and one for the way home. They are [fitted to 9,400 children](brisbane-estimates.md) of the survey.

| What counts | How much, all else the same |
| --- | --- |
| **The way round by the school** | each 10 minutes more for a parent makes it a third less likely that they take the child on the way to work |
| **The hour** | a child who leaves before eight is twice as likely to be taken on the way to work as one who leaves from eight to nine, and one who leaves later is less than half as likely |
| **Brothers and sisters** | a child of the same school nearly always goes along with the younger one |
| **Work** | who works that day seldom drives only for the child |
| **Mothers and fathers** | a mother is twice as likely as a father to take the child on the way to work |
| **Age** | under 10, few go without someone of the home |
| **How well the child gets there without a parent** | a school nearby or a quick bus leaves the car at home |

The last line lets a better bus change the parent's day too, though not by much: [faster transit](#what-a-planner-can-try) below says how far.

## What a planner can try

**A policy for schools reaches further than the children.** Where a child needs no lift, the parent can leave at another hour, and the car is free for
someone else. Each row below is [a scenario](scenarios.md) of one or two lines. The same homes choose with the same luck, so all that differs is the policy.

| Policy | In the scenario | What follows, in the whole region |
| --- | --- | --- |
| **Pupils who live near their school walk, cycle or take the bus** | `walk_to_school_km: 2` | Nobody of the home drives 41 of 100 children to school, where it was 28. In the busiest half hour, from 8:00, one car in ten fewer sets out, and 3% fewer in the whole day. Of the parents who no longer take a child on their way, two in three leave for work earlier. The kilometres driven hardly change (0.2% fewer), as a drive to a school so near is only 1.6 km long |
| **High schools start and end 30 minutes later** | `high_schools_later: 30` | 71 of 100 pupils of 12 to 17 leave home from 8 on, where it was 53. So 29% more cars set out between 8:30 and 9:00. The three half hours before lose 4% to 10%, the busiest one, from 8:00, among them |
| **Buses, trains and ferries a fifth faster** | [`faster_transit`](brisbane-reproduce.md) | A fifth more children go to school by transit, and a fifth more people to work. But few parents are freed by it: nobody of the home drives 28 of 100 children, where it was 27. The kilometres driven fall by 1.6% |

![Cars that set out in each half hour of a school day, today and with each of two policies: pupils near their school walk or cycle, and high schools that start 30 minutes later](_static/brisbane/school-policies.svg)

**In the home in Wilston, the whole day changes when the children walk.** The school is 1.4 km away. Now Ben has the car. Ann walks to work at 5:30, and with nobody
to drop or to fetch she works a longer day.

![The day of the same home when the children walk to school: Ben is out with the car from 7:30 to 16:30, Ann goes on foot from 5:30 to 15:00](_static/brisbane/school-run-walk.svg)

This is how the second policy is written:

```yaml
# calibrated/scenarios/high_schools_later.yaml
description: high schools start and end 30 minutes later
constants:
  high_schools_later: 30
```

The constants are `walk_to_school_km`, `primary_schools_later` and `high_schools_later`: 0 in the project, and numbers to type on the Scenarios tab of
[the browser app](ui-scenarios.md). For some schools only, give the minutes of each zone in a file of your own, and name it in the scenario:

```yaml
inputs:
  school_times: some_schools_later      # some_schools_later.csv: zone_id, primary, high
```

What to keep in mind:

- **The first policy is assumed, not predicted.** It says that no pupil of five or older who lives so near goes by car, and asks what follows. Somebody walks with
  the small ones, and the model doesn't count that parent's time.
- **[Who gains](who-gains.md#what-only-another-choice-reads) can't weigh the two policies for schools.** It counts what changes for a trip as it picks its mode, and they change who drives and when school starts.
- **A school day moves in steps of 15 minutes, up to an hour, start and end together.** The model counts in half hours, so 30 minutes move everybody who starts with the bell by one, and 15 minutes move those who leave late in theirs. At which minute pupils leave today is from the survey. A whole hour rests
  on little evidence: hardly any pupil leaves at nine today, so how homes manage then is barely known.
- **The roads are worked out for the whole morning at once, 6 to 9.** So the run says how many more cars set out in a half hour, but not how much slower the roads
  are in it.
- **The kilometres are told beside a run in which nothing changes.** A scenario goes on from where the [loop with the roads](brisbane-roads.md) of the base ended, and two
  more rounds with nothing changed already add 0.2% to the kilometres.

## Does it agree with the survey?

![Who drives the children: the share driven by a parent on the way, by a parent only for it, and by nobody of the home, to school and home, in the survey and in the run](_static/brisbane/rides.svg)

**Yes, to about 5 points.** These households were kept aside: no number was moved to fit them. And when a child rides to school or home, someone of the home
is on the road in that half hour for 92 of 100 rides. In the survey it is 96.

## Two models and the school runs of ActivitySim

The two models are ordinary ones. Only the first lines are special: `sequence:` lets the children choose one after another, and each reads what the younger one got.

```yaml
# models/school_ride_there.yaml
type: mnl
unit: persons
filter: chooser.run_rank > 0 and chooser.school_zone_id >= 0
logsums: {tour_mode_choice: tour_mode_choice.yaml}   # how well the child gets there without a parent
sequence: {rounds: run_rank, keep: [ride_there]}
alternatives_from: ride_alts
```

What they choose becomes the parents' tours, stops and trips by the steps that ActivitySim has for
[school escorting](extensions/activitysim/school-escorting.md). What stands between the two is [a file of Python](https://github.com/asiripanich/choicegraph/blob/main/examples/brisbane/project/packages/activitysim/school_runs.py):
who may drive whom, and which children share a car.

## What it leaves out

- **Other lifts.** A parent who takes a child to sport, to a friend or to a shop still makes a tour of their own, not paired with the child's.
  [The TASHA way](brisbane-tasha.md) pairs those too.
- **Other people's children.** A child driven by a neighbour or a grandparent who lives elsewhere rides with somebody whom the model doesn't know.
- **A walk with a parent.** Only drives are modelled. A child who walks to school does it alone here.
- **A few drives by the home.** 3 of 100 children go with a grandparent who lives with them, with a parent on the way to a shop or to a class, or as the fourth child in
  the car. None of the five answers says that, so they were left out of the fit.
