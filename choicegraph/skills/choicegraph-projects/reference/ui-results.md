<!-- Copied from docs/ui-results.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Results and Explain

**The Results tab of [the app](ui.md) shows what a saved run gave, and puts several runs beside each other. The Explain tab shows why its people chose what they did.**

| You want to know | Go to |
|---|---|
| what a run gave | [Results](#results) |
| what a scenario changes, and for whom | [Overview](#compare) |
| how far people go | [Distance bands](ui-location.md) |
| where it changes something | [Map](ui-map.md) |
| the effect of each change | [Effect of each change](https://cg.amarin.dev/stable/what-did-what.html) |
| who gains, in dollars and minutes | [Who gains](https://cg.amarin.dev/stable/who-gains.html) |
| which roads are full | [Roads and transit](ui-roads.md) |
| why few people take the bus | [What people could choose](#what-people-could-choose) |
| how long each step took, and what an edit makes out of date | [Run details](#run-details) |
| whether a calibration met its targets | [The report of a calibration](#the-report-of-a-calibration) |
| why one person chose this | [Explain](#explain) |
| why few choose an alternative | [A whole model](ui-whole-model.md) |

## Results


![One saved run: the list of runs with a box for each and one of them ticked, what to look at of the whole run, the choice models, who is counted, and the run's own numbers](https://cg.amarin.dev/stable/_images/ui-results.png)

The list at the left says what you look at, from the top:


| At the left | What it has |
|---|---|
| **Saved runs** | the runs to tick |
| **Whole run** | **Overview**, **Roads**, **Transit**, **Who gains** and **Run details**, each where a run has it |
| **Choice models** and **Summaries** | one table at a time, with tabs for how to look at it |

A choice model has the tabs that can show it: **Choices**, [**Alternatives**](#what-people-could-choose), [**Map**](ui-map.md), [**Effect of each change**](https://cg.amarin.dev/stable/what-did-what.html) and [**Shadow pricing**](ui-location.md#shadow-pricing).

**Tick the runs that you want to see**: one for its own results, or two and more for what each changes, in its own colour.

- **Click the name of a run** to see that run and no other.
- **Each scenario stands beside the one it starts from**, if that is ticked too: [a policy of 2050](https://cg.amarin.dev/stable/future-years.html#in-the-app) beside 2050. The others stand
  beside the project. **Compared with** puts them all beside one.
- **A run that failed or was stopped has no box to tick.** Click its name to see its message and the steps it got through.
- **A run of several seeds** is one run in the list. Click its name to have its seeds under it.

The address holds all you picked.

## Overview: every number at once

![a scenario beside its base for poorer households of two counties: the runs and the choice models on the left, what is counted at each level, and the headline figures](https://cg.amarin.dev/stable/_images/ui-compare.png)

1. Tick the runs.
2. Under **Who and what to count**, add filters to look at a part of the population.
3. Read the headline figures, then the panel of each choice model, in run order or the biggest change first.

With two runs or more, the line above the headline figures has the [`choicegraph compare`](https://cg.amarin.dev/stable/cli.html#compare) command that prints the same numbers, and **Save these tables** writes the
tables that it writes.

### Filters and segments

**+ Filter** has a box for each level: households, people, tours and trips. Tick values, give a from and a to, or write the expression yourself, as in
the `where:` of a summary. The columns come from the inputs, from the zones (such as the county a household lives in), and from the models, where each run
uses its own.

![the filter on the counties that households live in: a tick for each county, with how many households live there](https://cg.amarin.dev/stable/_images/ui-compare-filter.png)

A filter keeps the rows on its own level and what belongs to them on the next ones. One on trips keeps all households.

**Save as segment** gives the filters a [name](https://cg.amarin.dev/stable/segments.html) for the command line too, and [**Change**](https://cg.amarin.dev/stable/ui-summaries.html#save-a-group) renames or deletes it.
A study can show everyone, and the segments saved before its runs.

Where a scenario changes something [for one group of people](https://cg.amarin.dev/stable/one-group.html), a line names the group, and **See these people** counts them alone.

### The panels

![the choice models with the biggest clear changes first, each by its nests: a dot for each run beside a line at zero, with its range](https://cg.amarin.dev/stable/_images/ui-compare-panels.png)

- **Change** draws a dot for each run: how far a share moved, in percentage points, or a count, in percent. The line is its
  [range](https://cg.amarin.dev/stable/how-sure.html#chance-shown-by-itself). One run alone has no change to show.
- **A filled dot** is a change whose range leaves out zero. **A hollow dot** could be chance.
  About 1 change in 20 looks clear by chance.
- **Faded** changes are of fewer than 500 rows.
- **Values** draws the base and each run as bars, and **Table** gives the numbers.
- **Open** shows one choice model with all its alternatives, as a click on its name at the left does.
- **+ New summary**, under **Summaries** at the left, [adds a table of your own](https://cg.amarin.dev/stable/ui-summaries.html).

At the foot of the overview are the totals of the roads, transit and the matrices, and the summary tables with every column. They are for
everyone: no filter reaches them. Only [several seeds](https://cg.amarin.dev/stable/how-sure.html#when-to-run-several-seeds) give the first three a range. A run of another sample or another seed than the
base is shown only after you press **Compare anyway**.

### How sure the numbers are


For how far the coefficients and the inputs could move a result, tick a [study](https://cg.amarin.dev/stable/studies.html), or several. Read **What is uncertain** before the ranges: it says what each study takes as unsure, and how far its runs went from the
project's own value. A study that varies less has narrower ranges, and is no surer for it.

![two studies side by side: one varies the cost of driving, the fares and the weight of travel time, the other only the cost of driving](https://cg.amarin.dev/stable/_images/ui-compare-uncertain.png)

In the panels, the line of a study is how far the uncertain inputs move a number, with the input that moves it most under it. It leaves out
chance, as every draw has the same random numbers. A filled dot goes the same way in every draw (in nearly every
one, where there are 20 or more), and a hollow one up in some and down in others.

![tour_mode_choice, open, with two studies: the range of the project as it is and of free transit in each, and the input that moves each mode most](https://cg.amarin.dev/stable/_images/ui-compare-study.png)

<details>
<summary>Every run behind a number</summary>

Click a row of an open model to see **every run** behind it, a dot for each draw or seed. **What moves it** has a bar for each input of a
study: how far the result goes when that input goes from low to high, and its share of the ups and downs.

![the transit row, open: a dot for each draw of two studies, with and without free transit, and bars for the inputs that move it](https://cg.amarin.dev/stable/_images/ui-compare-runs.png)

</details>

## Alternatives: what people could choose

Few people take the bus. Is there none for them, or do they prefer something else? Click a choice model at the left, then **Alternatives**. The light
bar is how many an alternative was **available** to, and the dark bar on it how many **chose** it.

![tour_mode_choice by person type: for each mode, a light bar for the tours it was available to and a dark one for those that chose it, for everyone and for each group](https://cg.amarin.dev/stable/_images/ui-could.png)

- **A short light bar**: the alternative was not there for most of them. Look at its `availability:` in the model, or at the times and distances it reads.
- **A long light bar with a short dark one**: they could, and chose something else. Look at the coefficients.
- **Chosen when available** is the share of those with the alternative who chose it.

An alternative can be available and still too slow or dear. Under **Count alternatives with a probability of**, pick **5%+** to count only those the model gave 5% or more (**1%+** where there are many):

![the same tours, with only the alternatives counted that had a probability of 5% or more: the light bars of cycling and transit are much shorter](https://cg.amarin.dev/stable/_images/ui-could-likely.png)

**Group by** splits the choosers by any column of their own, or of their person or household. Filters work here too; buttons pick the run.

This takes some seconds.

<details>
<summary>Its limits</summary>

- Of more than 100,000 households it reads 100,000, evenly picked, and says so.
- When a later step changed what a choice had read, a line counts the choices that do not fit any more.
- Some models have no **Alternatives** tab: a choice of a zone, as every zone has its own answer (follow it on [Explain](#explain)), one with more than
  64 alternatives, and one that chooses several times for the same chooser.
- A fractional run, and one saved without its tables, have none either.

</details>

## Run details

![Three runs side by side: when each ran, how long it took, its memory and disk, how many of its steps are out of date, and the seconds of every step with the difference from the base](https://cg.amarin.dev/stable/_images/ui-results-how.png)

- **One run**: under **Since this run**, the steps that an edit made since makes out of date, and [**Run only what changed**](ui-run.md#run-only-what-changed). Then the time,
  rows and peak memory of every step.
- **Several runs**: a column for each. The small number beside a step is the difference from the base.
- **A run of several seeds** has the average of its seeds for each step, and the highest peak.

A line under the title says when an edit has made a run out of date, or [what looks wrong](run-output.md#a-run-that-looks-wrong) in it.

## The report of a calibration

![the report of a calibration: 24 of 27 target rows met, 16 before, the three that are still off, a button that accepts the new numbers, and every row before and after beside its target](https://cg.amarin.dev/stable/_images/ui-calibration.png)

A run made by a [calibration](https://cg.amarin.dev/stable/calibration.html) opens on its report. The targets shown are made up.

- **The answer first**: how many target rows are met, which are still off, by how much, and why the calibration ended.
- **What to do next**: where the new numbers are, a link that compares them with the base, and a button that makes them your project's own. Your
  project does not change until then.
- **Before and after**: a line for each row, from where it was (hollow) to where it is (filled). The green band is the tolerance.
- **Sample**: how many observations the row itself has, such as the 7 tours by taxi of the 2,124 in a survey. Yellow marks a target that
  [few observations](https://cg.amarin.dev/stable/calibration-targets.html#how-sure-is-a-target) make unsure, and a frame one that rests on far too few.

**Click a row** to see what moved it, by about how much, and what its sample did to its tolerance. It also says when nothing that the calibration may
change moves a row that is still off:

![one row opened: from 3.1% to 0.9% against a target of 1.2%, a target that rests on 2 of 190 observations, which makes the tolerance wider, and the shifts that moved it, each with a bar](https://cg.amarin.dev/stable/_images/ui-calibration-row.png)

<details>
<summary>What it changed: each shift, and how sure it is</summary>

**What it changed** lists each shift, a number added to a group of coefficients. Click one for its coefficients before and after.
**could be off** says [how far the shift could go](https://cg.amarin.dev/stable/calibration-targets.html#does-anything-hold-this-shift) before the targets showed it. A shift that hardly any target holds, or
that rests on few observations, is named under the table:

![the shifts of the calibration as bars, one opened to its two coefficients, before and after](https://cg.amarin.dev/stable/_images/ui-calibration-changed.png)

Below it are the targets that were only reported, the watched summaries and the passes.

</details>

**Calibrate again** goes back to [the Run tab](ui-run.md#a-calibration).

### Accept its coefficients

**Accept these coefficients** writes them in your project, as [`--accept`](https://cg.amarin.dev/stable/calibration.html#5-keep-it) does. Each one is then in the changes list of the **Models** tab, with **Undo**, and can still
be changed there:

![the changes list after a calibration was accepted: each coefficient before and after, with Undo, and Revert all](https://cg.amarin.dev/stable/_images/ui-calibrate-accepted.png)

When a coefficient is no longer what the calibration started from, the page says which, and writes nothing.

## Explain

![The day of a household of three: a map with a line for each trip, a timeline with a row for each person, and a panel that says what each of them does at 7:29 and which choices of the day were the least likely](https://cg.amarin.dev/stable/_images/ui-household.png)

<span id="households"></span>The **Explain** tab follows one simulated household through its day. Look at a few before you trust a run.
In a terminal, use [`choicegraph explain`](explain.md).


- **The bar** counts adults and, by the child with a balloon, children. Point at it for words.
- **The map** has a line for each trip, in its person's colour, and can put [car trips on roads](ui-roads.md#one-households-car-trips).
- **The timeline** has a row for each person: a dark block is a trip, a pale one a stay, and an upright line joins those who go out together. **Play the day** moves everybody.
- **The panel** says what each person does at that time, and which choices were the least likely.
- **Click a person** for their day alone, and a place or a trip to see why it was chosen.

[Try it in your browser](https://cg.amarin.dev/stable/in-your-browser.html), with 5,000 households to click through. The family in these pictures is household 1747146 in a run of the [MTC starter](quickstart.md) with `method: eet`.

<details>
<summary>What is only drawn, and why more cars can be out than a household owns</summary>

**What is only drawn.** A run knows the zones of a trip and the hour in which it begins. The minutes inside the hour and the straight lines are the page's. Under the map lie [streets](inputs.md#streets-under-the-map).
A parent and the children in the car leave and arrive at the same minute.

**2 cars out, owns 1** is no mistake of the page: each person chooses how to travel without asking who else has the car, unless the model
lets a household [share its cars](https://cg.amarin.dev/stable/extensions/activitysim/household-cars.html). The row counts
only trips that take a car of the household for certain, as when someone drives alone.

**A run made again under its name** shows what its households do now a few seconds after it has finished.

</details>

### Find a household


![The list of households, the least likely choices first: each row has the people, the place they live in, the choice it is listed for with its probability, the trips and the cars](https://cg.amarin.dev/stable/_images/ui-household-find.png)

**Find a household** takes a number or a part of a place's name. The list has three orders: **Least likely** (the least
likely choice of each kind first), **Most trips** and **Number**.

**Random**, the button with a die, opens any household.

<details>
<summary>What the least likely choices tell you, and what a random household does</summary>

**The first of a list are there because they are unusual.** A few random households show what an ordinary day in your run looks like. Each is as likely as the others, so some stay at home. **‹** goes back to the one before.

**Rare means rare for its kind.** A choice is set beside all others that the same model made in the run. One in 100 is always among the least likely 1%, so a single
one says little. When many of one kind look odd in the same way, look at that model.

</details>

### One person

![The woman's day: her trips on the map, a line each for walking and transit, and her 36 choices in order](https://cg.amarin.dev/stable/_images/ui-household-person.png)

Every choice is listed in the order it was made, with its probability. An orange diamond marks the least likely 1% of its kind. Grey means no real alternative, mostly because of
earlier choices. This woman works in zone 19, the 22nd likeliest of 25: click it to see why.

**How has a line for each mode**, drawn as on the map, so a short trip says how it was made. This woman walks to three places, takes transit to work and back, and walks again. On a busier day:

![A day with 14 trips, each on the line of its mode: walk, transit, car or taxi](https://cg.amarin.dev/stable/_images/ui-household-modes.png)

### One choice


![Where the woman goes to work: the map with the probability of every zone, dark around her home, and her work outside of it; the panel with the zone she chose, highest in total utility, and bars for the other sampled zones](https://cg.amarin.dev/stable/_images/ui-household-choice.png)

- **The box at the top** says how likely the choice was. A run [samples some zones](https://cg.amarin.dev/stable/models/spec.html#sampling-alternatives), here 13, and chooses among these.
- **What was available** shows each sampled zone's utility as a bar: the deterministic part, then the random draw. The bar that ends furthest right was chosen,
  also where another zone was likelier. Click one to set it beside the chosen one, and **prob.** to sort by probability.

![Why zone 19 and not zone 2: a bar for each part of the utility and one for the random draw, then small maps of what the probability is made of, with distance on the large map](https://cg.amarin.dev/stable/_images/ui-household-why.png)

- **Why this and not** another one: each bar is a part of the utility, and how far it favours one side. The jobs favour zone 2, and the random draw for
  zone 19. The draw stands for all that the model does not know about the woman.
- **What the probability is made of** has a small map for each part. Click one to see it on the large map.
- **If only income changed** draws the probabilities for other incomes, or [another thing that you pick](ui-whole-model.md#if-only-one-thing-changed).

A choice of **when** has a table of hours, and one of **how** a bar for each alternative.

<details>
<summary>How to read the bars</summary>

- **vs chosen** is how far an alternative's total is below the chosen one. A utility has no zero, so only these differences count, not the length of a bar.
- **A negative draw** takes from the deterministic utility: it is hatched, and the mark is the total.
- **The random draw** is the error term of the utility: what the model does not observe. The run draws one for each alternative.
- **Sample correction**, a part of the utility of a sampled zone, makes up for zones that are drawn more often than others.
- **Zones that the run did not sample** have no draw, so **Every zone** on the map lists them by probability.

</details>

<details>
<summary>A choice that a later step changed</summary>

![This boy went to school in a shared car, says the box, as a parent drove the child. Below a line: alone, the child would have chosen the school bus, with a 90% probability](https://cg.amarin.dev/stable/_images/ui-household-changed.png)

The box begins with what it became and why. What was chosen first is below the line, and the rest of the panel explains that.

</details>

### What a run must have

<details>
<summary>Which runs the Explain tab lists, and what it says of each</summary>

The tab lists the runs that kept their tables, as every run does without `save: {state: false}`. Without the [skims](inputs.md) it shows the day, but not why. A
run with `--mode fractional` has no single day to show. The bars of utility need the random draw of each alternative, which a run keeps with `method: eet`, as the project of
[the no-install version](https://cg.amarin.dev/stable/in-your-browser.html) does. With `method: monte_carlo`, as in the MTC and SANDAG starters, the list is of probabilities.

</details>

### Keys

<details>
<summary>Every key of the Explain tab</summary>

Tab goes to everything that you can click, with a way past the timeline to the panel, and to these:

| On | Keys |
| --- | --- |
| the time | left and right arrow for five minutes, Page Up and Page Down for an hour, Home and End for the ends of the day |
| the map | the arrows move it, `+` and `-` zoom, and `0` goes back to the whole day |
| a list of what was available | the arrows, Page Up and Page Down for ten rows, Home and End, and Enter to set a row beside what was chosen |
| the table of hours | the arrows |

</details>

### What a project can tell the page

<details>
<summary>Shapes of the zones, names of places, minutes and cars</summary>

The page needs none of these, and says more with them:

| Where | What it says | Without it |
| --- | --- | --- |
| `map:` in `project.yaml` | the [shapes of the zones](inputs.md#the-shapes-of-the-zones) | each zone is a dot, at its `x` and `y` or `lon` and `lat` in the zones table. With neither there is no map, and the page says what to add or has **Get it** |
| a column of text among the `attrs:` of the zones table | the name of each place; the first such column counts | *zone 614* |
| `looks:` in a [`words.yaml`](ui.md#plain-names) | how a mode is drawn: `walk`, `bike`, `car`, `taxi` or `transit` | the page goes by its plain name, such as *Walk to bus*, and for a mode without one by the nest that it is in |
| `asks:` in a [`words.yaml`](ui.md#plain-names) | what Explain calls a step, such as *School location* | the [plain name](ui.md#plain-names) of the step |
| `changes:` in a [`words.yaml`](ui.md#plain-names) | why a step changes a choice, such as *A parent drove the child.* | the name of the step |
| `labels:` in a model | the [parts of its utility](https://cg.amarin.dev/stable/models/spec.html#labels), for the bars and the small maps | a part for each coefficient, with its plain name |
| `minutes`, a derived column of the trips | how long each trip takes | every trip is drawn ten minutes long |
| `uses_car`, a derived column of the trips | whether a trip takes a car of the household for certain; `tour.car > 0` where a household [shares its cars](https://cg.amarin.dev/stable/extensions/activitysim/household-cars.html) | no row for the cars |
| `escort_participants`, a column of the trips | the children in the car, the same on the driver's trip and on theirs. The [school escorting steps](https://cg.amarin.dev/stable/extensions/activitysim/school-escorting.html) write it | driver and children leave at different minutes of the hour |
| `clock`, a derived column of the trips | the hour at which a period begins, where the periods are not hours | no times and no timeline: the trips are a list, and [a schedule's page](ui.md#reading-a-model) numbers its periods |

The steps and modes of ActivitySim have their words already. For a step or a mode of your own, write them in `packages/activitysim/words.yaml`:

```yaml
asks:
  bike_parking: Bicycle parking location
names:
  WALK_BRT: Rapid line
looks:
  WALK_BRT: transit
changes:
  share_a_bike:
    why: A friend had a bike to share.
    first: Alone, they would have chosen
```

The three columns stand in `packages/activitysim/entities.yaml`, and no model reads them:

```yaml
entities:
  trips:
    key: trip_id
    derived:
      # by car in the middle of the day
      minutes: skim('SOV_TIME', 'MD', origin, destination)
      uses_car: trip_mode in ['DRIVEALONEFREE', 'DRIVEALONEPAY']
      # half hours, the first of them at 3 in the morning
      clock: 3 + (depart - 1) / 2
```

The MTC and SANDAG starters have the columns that they need, and so has a project that extends one or is
[imported from ActivitySim](https://cg.amarin.dev/stable/import-activitysim.html#what-becomes-what).

A change of `map:` or of `words.yaml` shows at once, also for the runs that you have. The others are read from the run's own copy of the
project, so run it again after you change one.

</details>
