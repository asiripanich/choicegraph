# MWCOG: Washington, DC

**The Metropolitan Washington Council of Governments' ActivitySim model, on 53 zones around the National Mall: an example of a dense centre, with Metrorail apart from the buses and extra models for how people work.**

```{raw} html
:file: ../_generated/showcase/asim-model-mwcog.html
```

<p><b>Nothing to install:</b> <a class="reference external" href="../in-your-browser/index.html?example=mwcog">open Washington in the app, online</a>, with some of its homes.</p>

## Get it and run it

From a clone of the repository:

```console
$ uv sync
$ uv run python examples/activitysim/build.py mwcog WORK
$ uv run choicegraph run WORK/mwcog --sample 2000
```

The run ends like this, after 5 to 15 seconds and at most 0.4 GB of memory on a cloud machine with 4 cores. The first run also
compiles, about a minute and a half there.

```{literalinclude} ../activitysim_models_output/mwcog.txt
:language: text
:start-at: "done in"
```

<details>
<summary>Every step of the run</summary>

```{literalinclude} ../activitysim_models_output/mwcog.txt
:language: text
```

</details>

## What is special here

### Four models about work and passes come first

Before a person's day is planned, the model says who works from home, whose employer pays for a transit pass, who owns one
and who telecommutes on some days. Later models read the answers.

![In the sample's run, 87 of 1,717 workers work from home, the employer pays the pass of all 1,717, 1,227 of 2,706 people own a pass and 327 of the 1,630 who go to work telecommute some days](../_static/activitysim-models/mwcog-before-the-day.svg)

Every worker gets a paid pass here because of the example's data. This term of `transit_pass_subsidy` adds up the parking cost
of the home zone, which ActivitySim's spec calls dollars:

```yaml
# packages/activitysim/models/transit_pass_subsidy.yaml
- p.coef_pkcost[alt] * (chooser.PRKCST + chooser.OPRKCST)
```

The zones hold 104 to 127 in `PRKCST` and 100 to 200 in `OPRKCST`, which look like cents, so this one term outweighs all the
others. ActivitySim chooses the same.

### Metrorail is a mode of its own

Transit is split by what you ride: `AB` is bus only, `MR` Metrorail only, `BM` both and `CR` commuter rail. Each comes with
walking, park and ride, and kiss and ride. In these 53 zones the bus and the Metrorail each serve almost every pair,
so a rider rarely needs both, and no commuter train runs.

![Morning service: bus only and Metrorail only reach 2,756 of 2,809 zone pairs, bus and Metrorail together 46, commuter rail none. Walk-to-transit trips in the run: 587 by Metrorail and 215 by bus](../_static/activitysim-models/mwcog-transit.svg)

### Six models time the other tours

Escort, shopping, other errands, other leisure, eating out and visiting each have their own scheduling model, with its own terms
and coefficients. Times are in half hours.

![When the tours of the six purposes start: escort tours in the morning and afternoon, eating out at lunch and in the evening, shopping all day](../_static/activitysim-models/mwcog-start-times.svg)

```yaml
# packages/activitysim/models/non_mandatory_tour_scheduling_escort.yaml
filter: (chooser.tour_category == 'non_mandatory') and chooser.tour_type == 'escort'
```

### Trip matrices as a road model wants them

A run writes 16 files, one for each kind and period (`AM`, `MD`, `PM`, `NT`), each with a matrix for each mode:

| File | Matrices |
| --- | --- |
| `auto_trips_*.omx` | drive alone, shared by 2, shared by 3 or more |
| `trn_trips_*.omx` | the transit modes, by way to and from the stop |
| `nm_trips_*.omx` | walk, bike |
| `sb_trips_*.omx` | school bus |

## Try a change

What if more people worked from home? The project comes with a scenario that raises the constant of `work_from_home`:

```{literalinclude} ../../examples/activitysim/mwcog/scenarios/more_home_working.yaml
:language: yaml
```

```console
$ uv run choicegraph run WORK/mwcog --sample 2000 --scenario more_home_working
$ uv run choicegraph compare more_home_working WORK/mwcog --models
```

Of its answer, these parts tell the story. Workers at home rise from 5% to 13%:

```{literalinclude} ../activitysim_models_output/mwcog/more_home_working.txt
:language: text
:start-at: "work_from_home (share)"
:end-before: "cdap (share)"
```

Trips to work fall by 9%, while other purposes hold or rise:

```{literalinclude} ../activitysim_models_output/mwcog/more_home_working.txt
:language: text
:start-at: "trips_by_purpose_count"
:end-before: "changes are in percent"
```

Metrorail loses a little of its share of all tours. A `?` marks a change that may be chance:

```{literalinclude} ../activitysim_models_output/mwcog/more_home_working.txt
:language: text
:start-at: "tour_mode_choice (share)"
:end-before: "SCHOOL_BUS"
```

<details>
<summary>The whole answer</summary>

```{literalinclude} ../activitysim_models_output/mwcog/more_home_working.txt
:language: text
```

</details>

## How far it matches ActivitySim

27 of 29 models choose what ActivitySim chose; `stop_frequency` and 2 choices of `non_mandatory_tour_scheduling` differ by
faults of ActivitySim's. [What is left in ActivitySim's examples](../import-check.md#what-is-left-in-activitysims-examples) says how.

## With 100,000 households

```{include} ../_generated/showcase/asim-model-mwcog-larger.md
```

## What it is not

A small cut of the region: 53 zones and 29,972 households, of which this page runs 2,000. Its numbers say nothing
about Washington. Traffic times stay fixed, as nothing assigns the trips to roads.
