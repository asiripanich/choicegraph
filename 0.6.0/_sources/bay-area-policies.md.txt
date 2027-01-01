# Policies tested on the whole Bay Area

**Does the model answer the way a planner would expect?** This page closes a bridge, charges cars downtown, builds a rail line, and moves jobs and homes,
for all 2.9 million households of the Bay Area, with the roads and the transit lines in the loop. For each case we wrote down a range
before the run, from a planner's rule of thumb. **Every result came out inside its range.**

```{raw} html
:file: _generated/showcase/video-policies.html
```

```{image} _static/bay-area/policies-cases.svg
:alt: A table with six cases across and eight figures down. Each cell has the change in percent of the base run, darker for a larger one.
:width: 100%
```

Read down a column for what one case does. Each case is a [scenario](scenarios.md): a few lines of YAML beside the project, run once and
compared with the base run.

## A closed bridge: where do the trips go?

No car can cross between Oakland and San Francisco; the buses still do. The base run has 326,000 vehicles a day on the Bay Bridge. With it closed, the
roads that lead to it empty, and the bridges to the north and to the south fill up.

```{image} _static/bay-area/policies-bridge-map.svg
:alt: A map of the roads around the bay. The Bay Bridge and the roads to it lose traffic, the bridges to the north and to the south gain it.
:width: 90%
```

```{image} _static/bay-area/policies-bridge-ways.svg
:alt: Two bars for each way to travel, the trips a day between the two sides of the bay in the base run and with the bridge closed.
:width: 100%
```

- **Some drive around.** All vehicles together spend 1.5% more hours on the road.
- **Some change to transit.** 46,000 more trips a day cross the bay by BART and 16,000 more by bus or ferry.
- **Many stop crossing.** There are 99,000 fewer trips a day between the two sides, 16% of them all: people choose a shop, a friend or a
  job on their own side. A model that only finds new routes misses this part.

## A charge downtown: who stops driving?

Every car trip into downtown San Francisco between 6 am and 7 pm pays 5 dollars. **Car trips into downtown fall by 23.6%**,
taxis and ride hail included. The lines below are private cars.

```{image} _static/bay-area/policies-charge-hours.svg
:alt: Car trips into downtown by the hour they start. With the charge the line is lower in the hours that pay and the same after 7 pm.
:width: 100%
```

```{image} _static/bay-area/policies-charge-ways.svg
:alt: Two bars for each way to travel, the trips a day into downtown in the base run and with the charge.
:width: 100%
```

- **The effect keeps to its hours.** After 7 pm the two lines are nearly the same. Before 6 am there are a few more cars than in the base run: people who
  leave early enough not to pay.
- **Work stays, other trips don't.** As many people work downtown as before (+0.1%). About a quarter of the car trips that disappear come back by transit, on foot
  or by bike. The rest go somewhere else: 33,000 fewer trips a day end downtown, 5% of them all.

## A rail line: new riders, or the same ones?

A train every 5 minutes under Geary Street takes the place of the 38R bus. **Boardings on Geary grow by 71.7%.**

```{image} _static/bay-area/policies-geary.svg
:alt: The change in boardings on the Geary lines, on the other lines of Muni, on BART, on all other operators, and together.
:width: 100%
```

- **The riders are new on the line, not taken from the other ones.** Geary gains 50,000 boardings a day. Muni's other lines lose 2,400 and BART 1,000.
- **They used to walk or drive.** The region makes 30,000 more transit trips a day, 14,000 fewer car trips and 16,000 fewer on foot or by bike.
- **Traffic doesn't change.** Vehicle miles stay where they were (0.0%): 14,000 car trips are few among the region's 21 million.

## Jobs downtown: more, and fewer

Downtown San Francisco gets a quarter more jobs in one run, and a quarter fewer in another. Nobody moves house, and no one is hired from outside: the
same workers choose again.

```{image} _static/bay-area/policies-jobs.svg
:alt: Two maps of the change in workers by zone. With more jobs downtown gains and the rest of the region loses, and the other way round with fewer.
:width: 100%
```

- **Workers come from everywhere.** 75,000 more people work downtown (+22.6%), a few from each part of the region. With fewer jobs, 77,000 leave (−23.1%) and spread the
  same way.
- **A downtown job is a transit job.** Transit trips go up by 6.0% with more jobs there, and down by 5.7% with fewer. The miles that residents drive move
  the other way, by half a percent.
- **The two runs mirror each other**, on the maps and in the figures, as a quarter more and a quarter fewer should.

## Homes near transit: growth with little more driving

A tenth more households, all of them in the city centres, and a tenth more jobs everywhere. It is a bold case: three times as many people live in the centres
afterwards. The chart shows how people travel in the base run.

```{image} _static/bay-area/policies-homes.svg
:alt: The share of trips by car, taxi, BART, other transit, and on foot or by bike, for people who live in the city centres and for everyone else.
:width: 100%
```

- **Transit takes the growth.** 10% more people make 30% more transit trips, and drive only 2.8% more miles.
- **The new people drive little, like their neighbours.** In the base run a resident of the region drives 19 miles a day. Each new one adds 5 to the total.
- **Downtown gets busier all the same.** Car trips into it go up by 30%, because so many more people live close to it.

## How a run settles

Each pass runs the choices, then the roads and the transit lines, and the next pass reads the new travel times. A run stops when less than 1% of the car
trips move from one pass to the next.

```{image} _static/bay-area/policies-settling.svg
:alt: The share of car trips that moved in each pass, a line for each run, falling to under 1%.
:width: 100%
```

**The size of the shock sets the time.** The rail line needs 2 passes. The closed bridge needs 9, because each pass sends drivers to other roads, which
then fill up. On a laptop with 36 GB of memory (M3 Pro) that is 26 and 83 minutes. The base run took 64.

## Is a trial of 50,000 households enough?

```{image} _static/bay-area/policies-sizes.svg
:alt: For each case, the change in percent from a trial of 50,000 households beside the change from all 2.9 million.
:width: 100%
```

**For the size of an effect, yes.** Every figure came out on the same side, and most within one point: car trips into downtown fall by 23.6% in both. The widest gap is the
boardings on Geary, +77.0% in the trial and +71.7% in the whole region. A single line has few riders in a trial, so chance counts for more.
Use all households for a line, a road or a zone.

All seventeen cases that come with the example ran at that size, with ranges written down before:

![For each policy, the range that a planner expected for one figure, and what the run said, in percent of the base run: every result
is inside its range](_static/policies.svg)

## What these runs can't tell

- **The buses have the closed bridge to themselves.** The case closes it to cars only. A full closure would move more people.
- **More jobs bring no more workers.** Who has a job is part of the households' data, so extra jobs only move workers around. To grow, add households too, as "homes
  near transit" does.
- **Fares and park-and-ride times stay as they were.** The loop works out new times for people who walk to transit. So the gain of the
  Geary line is a low estimate.
- **The ranges are rules of thumb.** They catch a wrong sign or a wild size. They don't show that a forecast is right: for that,
  see the run [beside the traffic counts](bay-area-counts.md).
- **One run is one draw.** [How sure is a forecast?](how-sure.md) says how much of a small change could be chance.

## Try it

You need a clone of the repository (`uv sync --extra aequilibrae`). For all households, plan 36 GB of memory and about an hour for the base run. For a trial, use
`--households 50000`.

```console
$ uv run python examples/mtc/loop-region/build.py WORK --households all --calibrated --shadow-pricing --other-traffic --transit
$ uv run python examples/mtc/loop-region/policies.py WORK
$ uv run choicegraph run WORK/project --name base
$ uv run choicegraph run WORK/project --scenario downtown_charge --option save.state=false
$ uv run python examples/mtc/loop-region/check_policies.py WORK
```

[The cases](https://github.com/asiripanich/choicegraph/blob/main/examples/mtc/loop-region/POLICIES.md) has all seventeen with their ranges.
Once the six runs above are there, `benchmarks/aequilibrae/policy_charts.py WORK CHARTS` draws the charts of this page.
