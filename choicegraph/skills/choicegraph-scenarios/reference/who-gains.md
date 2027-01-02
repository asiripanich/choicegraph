<!-- Copied from docs/who-gains.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Who gains, and how much

**A scenario makes life easier for some people and harder for others. choicegraph says for whom, and by how much, in dollars and in minutes a day.** Press **Who gains**, under
**Whole run** at the left of the Results tab, or type `choicegraph compare SCENARIO --benefits`.


![Who gains from dearer driving, by income: households lose $4.08 a day on average, or 46 minutes. A bar for each of five income groups, with the loss in dollars, in minutes and as a share of a day's income](https://cg.amarin.dev/stable/_images/ui-gains.png)

Here a mile of driving costs half as much again, for 50,000 households of the Bay Area.

| What you read | What it is |
|---|---|
| **In dollars** | what the change is worth to a household on this day: what it would pay to have it, or to be spared it |
| **In minutes** | the same, as time in a car, a bus or a train |
| **Of a day's income** | the dollars beside what the household earns in a day, its yearly income over 365 |
| the thin line on a bar | how far [chance](how-sure.md#chance-shown-by-itself) could move it; a pale bar could be nothing but chance |

Everybody counts, also those who stay at home and lose nothing.

## Read more than the dollars

![What a household loses when a mile of driving costs half as much again, by its income in a year, three times: in dollars and in minutes those with $110,000 and over lose most, and as a share of a day's income those under $20,000 do](https://cg.amarin.dev/stable/_images/who-gains-rulers.svg)

All three are right, and they don't say the same. A model gives a dollar less weight for those who have more of them, so in dollars the wishes of rich people count for more. **A
minute counts the same for everybody.** Look at the minutes and at the share of income before you call a scenario fair.
Where some gain and others lose, all of them together can even lose money and gain time, as with cheaper transit and dearer driving at once. The page and the command then say both.

## Ask for it in a chat

Connect your project to an [AI chat](https://cg.amarin.dev/stable/ai-chat-gains.html#who-gains-and-the-effect-of-each-change), and ask *"who gains from that?"* It answers with the same numbers and draws them by group.

## Pick the groups

1. Tick a run beside the base. With several, buttons above the table pick one.
2. **Group by** takes any column of the households or their people, such as the number of cars or the age. A column with many values is cut into up to five ranges.
   A scenario [for some people alone](one-group.md) starts with a line for each of its groups and one for everybody else.
3. [Filters and segments](https://cg.amarin.dev/stable/ui-results.html#filters-and-segments) keep some of the households or people. A filter on tours or trips is refused, as a gain is of a person's whole day.

**On a map** shows where the people live who gain and lose:

![The same change on a map of 34 districts by where people live: the darkest orange, more than $6 a day, in four districts at the edge of the region, and a list of the largest losses beside it](https://cg.amarin.dev/stable/_images/ui-gains-map.png)

Blue areas gain and orange ones lose, and the darker, the more. [Where it changes, on a map](https://cg.amarin.dev/stable/ui-map.html) says how to pick larger or smaller areas.

## On the command line

```console
$ choicegraph compare dearer_driving --benefits
dearer_driving beside base: what a day is worth to people, year-2000 dollars

Households lose $4.08 a day on average, worth 46 minutes.
The average of many runs lies between -$4.12 and -$4.04, 95 times in 100.
87% of the 50,000 households lose, and none gain. Everyone together: -$204,024 a day.

  households.income   households    a day   minutes   of a day's income
  below 20,000             9,996   -$1.40       -24               -6.1%
  20,000 to 40,000         8,988   -$2.70       -41               -3.4%
  40,000 to 70,000        10,871   -$4.02       -47               -2.7%
  70,000 to 110,000        9,436   -$5.66       -57               -2.4%
  110,000 and more        10,709   -$6.41       -58               -1.2%
  everyone                50,000   -$4.08       -46               -2.0%

If everybody had gone on travelling as before it would be -$4.29, and on the trips they make in dearer_driving alone it is -$3.87.
Not in these numbers: what the scenario costs to build and run, what tolls, fares and fuel tax bring in, crashes and emissions. More on this: https://cg.amarin.dev/stable/who-gains.html
wrote runs/dearer_driving/compare/benefits.csv
```

| Give | For |
|---|---|
| `--by persons.age` | other groups than income |
| `--by groups` | those that the scenario changes something for alone. It starts with these where it has some |
| `--segment low_income` | the people of a [segment](segments.md) |
| `a,b` in place of one scenario | several, one after another |

The table is written to `runs/NAME/compare/benefits.csv`, with the low and high end of each number.

## What a run needs

1. **`method: eet`** in both runs. It gives each person the same [random numbers](https://cg.amarin.dev/stable/concepts/packages.html) for the same option, so that the difference between the runs is the
   scenario's. The MTC and SANDAG starters say `method: monte_carlo`, as ActivitySim does, so put `method: eet` in your `project.yaml`. With `monte_carlo` the benefit would come
   out too low, and choicegraph gives none.
2. **The same households and the same seed** in both runs. A [future year](future-years.md) has other households than today, so ask who gains from a policy of that year: it stands
   beside the year.
3. **A model that says what a dollar or a minute is worth.** The MTC and SANDAG starters do, for their trip mode choice, and the [Brisbane](https://cg.amarin.dev/stable/brisbane.html) example does in minutes.
   For your own, see [below](#say-what-a-dollar-is-worth). The Results tab has **Who gains** only where the base has such a model.

A scenario may change costs, times and constants. [What only other choices read](#what-only-another-choice-reads) is named and not counted. When it changes the coefficients of the mode choice, people like other things than before, and no
amount of money says how much better off that makes them. choicegraph then says which coefficient it is, and gives no number.

## How it is worked out

![The trips of a day as made in the base and as made in the scenario each give what they became worth, with the scenario's costs and times less with the base's. Divided by what a dollar is worth to this person, and halfway between the two, that is dollars a day for each person](https://cg.amarin.dev/stable/_images/who-gains.svg)

The mode choice of a trip has one number for how good all options are together: the [logsum](https://cg.amarin.dev/stable/models/call.html). Each trip is asked for it twice, with the costs and times of the base
and with those of the scenario. The difference, divided by what a dollar is worth to this person, is dollars.

- **Halfway, as people change what they do.** The base's trips alone would say too much of a loss, for some people find a way round it. The scenario's trips alone would say too
  little. The middle is the *rule of a half* of transport appraisal.
- **New trips and trips to other places count** through the same half.
- **One model, never a sum of several.** What a better trip does for the choice of a destination or a tour is in the trip already.

The line under the table is a check that you can follow by hand. *What the trips they still make got worse by* is the length of each trip times the extra cost of a mile, or
its extra fare, added up. The benefit lies between that and the same of the base's trips.

<details>
<summary>The formula, and where to read more</summary>

$$
B_n = \frac{1}{2} \left[ \sum_{t \in T_0} \frac{L_1(t) - L_0(t)}{\mu_n} + \sum_{t \in T_1} \frac{L_1(t) - L_0(t)}{\mu_n} \right]
$$

$T_0$ and $T_1$ are person $n$'s trips in the base and in the scenario. $L_0$ and $L_1$ are the logsums with the costs and times of each, and $\mu_n$ is how much utility a dollar is
to this person (`money:`), or a minute (`minutes:`). De Jong, Daly, Pieters and van der Hoorn (2007), [The logsum as an evaluation
measure](https://eprints.whiterose.ac.uk/2017/), explain the method.

A trip that several people make together is one choice, so it counts once, for the person whose tour it is on.

</details>

## What is not in it

- **What the scenario costs** to build and to run.
- **What tolls, fares and fuel tax bring in.** People lose a toll, and somebody receives it. Look at it beside the benefit.
- **Crashes, noise and emissions.**

So it is one part of the case for a scenario, and not the whole of it.

### What only another choice reads

The amounts come from one model, the mode choice of trips. It counts what changes for a trip: its costs, its times, the ways to go. **What a scenario changes in another choice alone is not in
the amounts**, although people may gain or lose a lot by it:

| The scenario changes | Which choice reads it | In the amounts? |
| --- | --- | --- |
| a fare, a toll, the time on a bus | the mode of a trip | yes |
| who may be driven to school, or when school starts ([Brisbane](https://cg.amarin.dev/stable/brisbane-lifts.html#what-a-planner-can-try)) | the lift, the mode of a tour, the hours | no |
| where jobs and shops are | the destination | no |
| a coefficient of another model | that model | no |

choicegraph finds these by itself, in any project:

- **All of the scenario is like this:** no amount is shown, as a 0 would look as if nobody gained or lost. The page and the command say what was changed instead.
- **Some of it is:** the amounts are of the rest, and a line above them names what is not counted.

```console
$ choicegraph compare walk_to_school --benefits
choicegraph compare: walk_to_school: the benefit counts what changes for trips in trip_mode_choice, and nothing does here: only
other steps read walk_to_school_km. People may still gain or lose by it, so no 0 is shown
```

What people do instead is in the other views of Results: how many children walk, when parents leave, how far people drive.

## Keep the shadow prices

In a model with [shadow prices](https://cg.amarin.dev/stable/models/shadow-pricing.html), a scenario finds prices of its own, so that every workplace fills up again. That moves some people to another job, for no
other reason than the prices, and it blurs who gains. To keep the prices of the base:

```console
$ choicegraph run --scenario dearer_driving --option keep_shadow_prices=true
```

The MTC and SANDAG starters find their prices as ActivitySim does, by closing the zones that are full, and that leaves no prices to keep. So first change how they are found, in
`project.yaml`, and run the base again:

```yaml
steps:
  activitysim.workplace_location: {shadow_pricing: {method: expected}}
  activitysim.school_location: {shadow_pricing: {method: expected}}
```

Both runs must find their prices by the same method, so a scenario that [tries another one](https://cg.amarin.dev/stable/models/shadow-pricing.html#try-another-method) can't be compared here.

To keep the prices in every scenario, put `options: {keep_shadow_prices: true}` there too. Keep them when costs and times change. When jobs or homes move, let the scenario find its own.

## Say what a dollar is worth

A `benefits:` block goes in the spec of one model, the mode choice of trips:

```yaml
benefits:
  money: -p.cost        # how much utility one dollar is to this person
  minutes: -p.time      # and one minute
  check:                # skims that show it
    money: {TOLL: 0.01}   # one of it is a cent
    minutes: {CAR_TIME: 1}
  income: households.income
  prices: year-2020 dollars
```

`money` and `minutes` are above 0 and may differ from person to person, as a formula of the coefficients and the columns of the chooser. They follow from the utilities: with
`p.cost * od.TOLL / 100` in a utility, one dollar is `-p.cost`.

**`check:` finds a wrong one.** A benefit that is 100 times too large looks like any other number. So `choicegraph check` raises each of these skims a little, for made-up people,
and looks whether the utilities fall by as much as `money` and `minutes` say. It names the option that does not fit.

**A model without costs** has minutes only. To have dollars too, give a published value of time, the same for everybody, and say where it is from:

```yaml
benefits:
  minutes: -p.ride
  check: {minutes: {CAR_TIME: 1}}
  value_of_time: 18.4   # an hour
  source: the guide for transport appraisal of your state
```

All of it is in the app as well, under **Settings** of the step.

<details>
<summary>Large runs, seeds, and other limits</summary>

- Of more than 100,000 households it asks 100,000, evenly picked, and says so.
- 50,000 households take about 50 seconds on 4 cores, once: the answers are kept in the run's folder.
- The range comes from how much households differ. Three seeds or more in both runs give it instead.
- A run that kept its results only, or a [fractional](https://cg.amarin.dev/stable/concepts/micro-fractional.html) one, has no answer.
- When the project's coefficients or skims were changed after a run, run it again first.

</details>
