# From survey to tables

**A survey says what people did in a day. A model needs what they chose.** This step joins a person's trips into tours, and writes each
choice as a column that [`choicegraph estimate`](estimation.md) can read. It is one file,
[survey.py](https://github.com/asiripanich/choicegraph/blob/main/examples/brisbane/survey.py).

![Households a year from 2017 to 2026. Models are fitted on 2017 to 2024, those of working from home on mid-2020 to 2024, and 2025 and 2026 are kept](_static/brisbane/survey-years.svg)

| Table | Rows | What it holds |
| --- | ---: | --- |
| `households` | 31,695 | size, cars, dwelling, home zone, the day of the diary |
| `persons` | 74,122 | age, work and study, days a week worked from home, how the day went, who drove a child to school |
| `tours` | 73,017 | purpose, place, mode, the half hours it left home and left for home, stops on the way |
| `trips` | 169,655 | each leg of a tour |
| `joint_tour_participants` | 13,410 | who went on a tour together |

The years 2025 and 2026 make the same tables, 5,132 households, in a folder of their own.
They are the base year: two thirds of them are for [calibration](brisbane-calibration.md) and the rest for the test.

## Only days of work and school

A model of an ordinary day learns from ordinary days. The survey has no diary in the school holidays. We also leave out weekends, public holidays,
each council's show holiday where it is the same all over the council, and the days that floods and a cyclone closed the schools. The dates are in
[closed_days.csv](https://github.com/asiripanich/choicegraph/blob/main/examples/brisbane/closed_days.csv).

## Trips into tours

A tour starts at home and ends at home. Its main place is work, else school, else the school that they drive a child of the home to, else where the
person stayed longest. Trips that leave the workplace and come back to it are a tour of their own.

## Who went together

The survey asks each person for their own day, and does not say who went with whom. But two people of a household who left at the same
minute, went to the same places by the same mode and came back at the same minute made one tour together.

![A parent's and a child's day. Both went to the shops by car at the same times, so it is one joint tour. Work and school stay their own](_static/brisbane/joint-tour.svg)

This finds 6,220 joint tours. Two checks say that the rule is right:

- **The mode agrees by itself.** Of the pairs matched on time and place alone, 99.3% also said the same mode.
- **A looser rule finds little more.** Allowing 10 minutes of difference adds 1% more pairs, and in 4 of 10 of those both people drove
  alone, so they were not together.

## Who drove

The survey asks each person whether they were the driver. A tour in a shared car belongs to a driver when they drove on it, and to a passenger when they never did.
Of those with a known mode, 28% are made by a driver who took somebody along, and 17% as a passenger.

A model that keeps the two apart can say [whose car it is](brisbane-cars.md): a driver takes one of the household's, and a passenger takes none.

**And who drove the child?** The survey doesn't say it either, but the clock does. When a child goes to school as a passenger, and somebody of the home drives at the same
minutes, give or take five, that is who drove. So each child has an answer for the way there and for the way home: a parent on the way to work, a parent only
for it, or nobody of the home. [What a model makes of it](brisbane-lifts.md) is a page of its own.

## What to look out for

Every survey has traps like these. Count each thing in two ways before you trust it.

- **The same household in two files.** The files of 2021 to 2024 and of 2023 to 2026 overlap. We count each household once.
- **A code that changes its meaning.** Day 1 is a Monday in the older files and a Sunday in the newer. We take the weekday from the date.
- **Two questions in one column.** In the newest file the kind of dwelling holds answers to another question too, such as `family`. Those homes have an unknown dwelling.
- **"Not asked" is not "no".** Before mid-2020 nobody was asked about working from home. Those years stay empty, so the model of it leaves
  them out by itself. The same goes for the 2,400 workers who were asked and gave no answer.
- **A day that does not close.** Someone who did not start and end the day at home has no tours here, and their household is left out of
  the models that need the whole day.
- **When a tour ends.** For the models it is the half hour in which the last trip home leaves, and not the one in which it gets there.
- **An answer that the day contradicts.** 55 of the 35,000 people who drove alone answered that they have no licence. We believe the day.
- **One answer in two spellings.** Where only the suburb was known, the file of 2020-21 writes `Suburb centroid`, and older ones
  `Suburb Centroid`. Compare words without their capitals, or list every answer that a column has.
- **A place that is only roughly known.** The tour counts for how often people travel, and not for where they go.
