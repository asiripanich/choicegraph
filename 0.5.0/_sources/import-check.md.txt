# Check that it chooses the same

**`choicegraph compare activitysim` lists every choice your project makes that ActivitySim did not.** It reads the output
folder of one finished ActivitySim run. Use it once your [imported project](import-activitysim.md) runs. It needs
neither ActivitySim nor pandas.

```{raw} html
:file: _generated/showcase/video-switching.html
```

```{raw} html
:file: _generated/showcase/asim-compare.html
```

For each ActivitySim step the command takes ActivitySim's own tables from just before that step, runs your project's step on them
with the random numbers ActivitySim drew, and compares the choices and the columns that the step changed. So no difference is
chance, and one in an early model does not spread to the models after it.

## Run ActivitySim for the comparison

Run ActivitySim 1.6 once with these lines in the `settings.yaml` of its first configs folder. A few thousand households are
enough for most models:

```yaml
households_sample_size: 5000
checkpoints: True             # keep the tables after every step
checkpoint_format: parquet
multiprocess: False
use_shadow_pricing: False
use_explicit_error_terms: False
```

Keep `activitysim.log` in the output folder: some things [only the log says](#what-it-does-not-compare).

The command refuses a run made with several processes, without the tables of every step, or with explicit error terms, and says
which setting to change.

## Compare

Give the command ActivitySim's output folder and your project, which must read the same input files:

```console
$ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR
24 of 25 models choose what ActivitySim chose, for 200 households.
1 of ActivitySim's 27 models was not compared, for the reasons below.
All 161 columns that both sides have hold the same values.
What differs comes from faults of ActivitySim's own, named below: nothing to correct in what was compared.

model                          choices  differ  logsums off by
school_location                     55       0           4e-07
workplace_location                 158       0           1e-07
auto_ownership_simulate            200       0
...
stop_frequency                     380       4                  first: tour 171019444, 2out_1in in ActivitySim (we give it 0.0044), 2out_0in here
                                                                4 of these: ActivitySim counts the shopping and maintenance tours of the household whose number is the person's
...
Few choices to go by, compare more households to be sure of: school_location (55), joint_tour_frequency (68), ...

Differ: stop_frequency (4 of 380)

Not compared:
  trip_purpose_and_destination: nobody had this choice to make in the run
  how many chose in each model, whether several processes shared the run, whether it chose with explicit error terms, whether it used shadow prices: only the run's activitysim.log says it, and ASIM_OUTPUT has none that does
  write_trip_matrices, summarize: it writes files, which this command does not read

All differences: compare-activitysim/differences.csv
```

That is prototype_mtc's import on the 200 households of the test data. The table is shortened, and the run was kept without its
log.

A comparison takes far less than the ActivitySim run it reads. With 10,000 households of the whole MTC region (1,454 zones) the
MTC starter's 28 models took under a minute and 3.5 GB on four cores, against ActivitySim's 5.9 minutes and 8.4 GB. The first
comparison also compiles the project's kernels and converts its skims.

### In the browser app

```{raw} html
:file: _generated/showcase/video-find-the-model-that-differs.html
```

The [app](ui.md) does the same: on the **Results** tab, press **Against ActivitySim**. Name the output folder and press **Check**.
Here one coefficient of the car ownership model was typed with two digits swapped, and that model alone is marked:

![Against ActivitySim: 23 of 25 models choose what ActivitySim chose, and auto_ownership_simulate differs in 30 of its 200 choices](ui-against.png)

Click a model for its first choices that differ. **See why the first ones differ** shows the utilities behind them, term by term,
and **Open the model** leads to the numbers to correct:

![A household that has no car in ActivitySim and one here, with each term of the two utilities](ui-against-model.png)

A comparison that you started from a terminal in the project's folder shows there too.

## Read the report

The first lines are the answer: how many models make all of ActivitySim's choices, how many were not compared, how many columns
(of the input files, the annotate files and the preprocessors) hold the same values, and whether there is something to look
into. Then come a line per model, what differs, and what was not compared and why.

The exit code says whether something is left for you to do:

| Exit code | Meaning |
| --- | --- |
| 0 | Nothing. All that was compared is the same, but for rounding and faults of ActivitySim's own that the command recognises. Read "Not compared" too: what it names was not checked |
| 1 | Something to look into: a choice, a logsum or a column that differs, a choice that others had to make, a model that your project lacks or that could not run, a step of your own that changes what ActivitySim's models left or what a compared model reads, or steps in another order |
| 2 | The two cannot be compared, and the message says why: such as a run without the tables of every step, or persons or zones that only one side has |

**The same choices prove little for a model with few choices.** A wrong coefficient moves a few choices in a hundred, so a model
with 41 choices often makes all of them right with a wrong sign in its spec. The report names the models with fewer than 100
choices, usually the joint tours. Run ActivitySim on more households, all of them if need be, before you rely on those. In the
same way, a wrong column that your project alone has shows only once it changes a choice.

Three files in `compare-activitysim/` have the details, with ActivitySim's own fault where the command recognises one:

| File | A row for | Holds |
| --- | --- | --- |
| `differences.csv` | each choice that differs | both choices, the probability your project gives each, the random number, and how far it lies from the edge of ActivitySim's choice: a small distance is a small difference in a utility. A choice that one side alone made has nothing on the other side |
| `columns.csv` | each value that differs in a column | both values |
| `report.json` | | what the command prints, for the app and for programs of your own |

## Find the cause of a difference

1. Correct the columns that differ before the models that read them.
2. Take the first model that differs, and compare it alone. `--model` prints the terms of your project's utilities for the first
   three choices that differ:

   ```console
   $ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR --model stop_frequency
   ```

3. To see ActivitySim's side of one, run it again with `trace_hh_id:` set to the `household` in `differences.csv`, and compare the
   terms one by one.

| What the report says | What it usually means |
| --- | --- |
| a model differs in many choices | a coefficient, a rule of availability or a term of its spec is not ActivitySim's |
| only a model's logsums differ, or its choices and logsums both | the mode choice spec it reads, or what the model gives it (`logsum_inputs:`), such as the period |
| `Differ and read the logsums of ...` | the fault is in the model whose logsums they read: correct that one first |
| `N persons had this choice to make in ActivitySim, as its log says, and M here`, or `N of these had a choice in ActivitySim and none here`, or the reverse | who makes the choice: the model's `filter:` |
| `pay or no choice in ActivitySim` | fewer had the choice to make in ActivitySim, whose table holds the same for one who chose to pay and for one who had nothing to choose: look at the `filter:` first |
| a column differs | its row of an annotate file. The models after it are compared with ActivitySim's values, so it is counted once |
| `persons.household`, `households.home_zone_id` or another link differs | the input files, or the column of them that your project reads |
| `To look into, as the project keeps them from being compared` | your project has no step for a model that ActivitySim ran, or a step of its own that changes ActivitySim's columns or what a compared model reads. The line says which |
| `Run in another order than ActivitySim's` | the order of the steps in the package's `package.yaml`: a model then reads columns before they are worked out, or after a later step changed them |
| `N of these: ActivitySim ...` | [a fault of ActivitySim's own](#faults-of-activitysims-own): nothing to correct in your project |
| `N more by rounding` | nothing: the random number lies within a millionth of the edge between two alternatives |
| rows made by one side alone | the step makes other tours or trips, so look at the choice that makes them |
| nearly every choice differs | ActivitySim's run had an `rng_base_seed`: give it with `--base-seed`. Or it chose with explicit error terms, and its log, which says so, is not there |

### Numbers in fewer bits

ActivitySim keeps some numbers in fewer bits than choicegraph, which works with 64, so the two can choose differently where the
project's spec is right:

<details>
<summary>Which numbers, and what they do</summary>

| In ActivitySim | What it does to the choices |
| --- | --- |
| the hours of a tour in 8 bits, which hold -128 to 127 | `(df.duration ** 2) / 100` in a tour scheduling spec is wrong there from 12 hours on. The import's report names a row that asks for 8 bits itself (`.astype(np.int8) * 5`) |
| the logarithm of a column of small whole numbers in 16 bits, such as ARC's `np.log1p(time_window_overlap_adult)`: 2.83398 for the logarithm of 17, which is 2.83321 | a choice differs now and then, where the random number is within a thousandth of the edge |
| sums of skims in 32 bits | a choice differs now and then, where a sum comes out exactly at a limit of the row (a detour of 2.00 miles, and `< 2`) |

</details>

## What it does not compare

The report lists each of these under "Not compared", so that nothing is passed over in silence:

| Not compared | Why, and what is |
| --- | --- |
| location models with shadow prices | run ActivitySim with `use_shadow_pricing: False` to compare them. The other models are compared either way |
| destinations sampled among two-zone small zones (PSRC, SEMCOG, SANDAG) | ActivitySim draws a sample of large zones and then a small zone in each, choicegraph draws small zones at once, so the samples hold other zones. Who has a destination to choose is compared |
| a model that nobody in the run had to choose in | there is nothing to compare |
| disaggregate accessibilities | ActivitySim works them out on made-up households |
| a step that only your project has | only where it changes no column that ActivitySim has, none that such a column is worked out from, and none that a compared model reads |
| files, such as trip matrices and summaries | only the tables are read |
| choices that a later part of the same step replaces | school escorting sets the stops and the modes of its tours after they were drawn, and ActivitySim's tables keep the last value only. The model's line says how many |
| a mode choice with too few choices to tell how many random numbers ActivitySim drew before it | who chooses is compared |
| columns that only number rows | they say nothing of a choice |
| a workplace that ActivitySim's `work_from_home` empties and your project keeps | the value from before is compared, and the line says for how many persons |

For these, compare counts over several seeds of whole runs: a gap that stays over every seed is a real difference.

**Without `activitysim.log`** the report can't say how many chose in each model, or whether the run had several processes,
explicit error terms, shadow prices or matched modes of children and drivers. The tables hold the same for a person who chose to
pay for parking and for one who had nothing to choose, so only the log's number shows that your project left the first one out.
The same goes for those who chose not to work from home, no joint tours or no other tours. For `trip_scheduling_choice`
ActivitySim logs no number, and its table holds the same for a tour that got no time for its stops and for one without stops.

## What is left in ActivitySim's examples

The examples were imported and compared with ActivitySim 1.6.0 on 2,000 households each (prototype_mtc_extended on 5,000,
production_semcog on 3,000), and the MTC starter on 10,000 households of the whole region:

```{raw} html
:file: _generated/showcase/asim-compare-examples.html
```

| Example | Models that choose the same | What differs, all by faults of ActivitySim's |
| --- | --- | --- |
| prototype_mtc | 24 of 25 | `stop_frequency`, 39 of 3,970 choices |
| prototype_mtc_extended | 26 of 28 | `stop_frequency`, 108 of 9,303; `trip_mode_choice`, 97 of 26,998; and 5 of 202 columns of escort tours and trips |
| prototype_arc | 25 of 26 | `stop_frequency`, 82 of 6,388 |
| prototype_mwcog | 27 of 29 | `stop_frequency`, 34 of 3,397; `non_mandatory_tour_scheduling`, 2 of 1,409 |
| placeholder_psrc | 18 of 19 | `stop_frequency`, 75 of 5,890 |
| production_semcog | 22 of 23 | `stop_frequency`, 124 of 7,025 |
| the MTC starter | 24 of 28 | 1,885 choices of three models, 1,876 of them in `trip_mode_choice`; the same 5 of 192 columns |

The command ends with 0 for each example, and with 1 for the starter because of one logsum of 15,174 in
`non_mandatory_tour_destination`. It is 0.007 off, as a random number of its sample lies on the edge between two zones, and is no
fault of ActivitySim's.

Not compared were:

- the six destination models of placeholder_psrc and production_semcog, which are sampled among two-zone small zones;
- production_semcog's four university models, which ActivitySim ran without;
- `trip_purpose_and_destination`, as nobody had this choice in any example;
- the disaggregate accessibilities of prototype_mtc_extended.

**Where trips park:** prototype_arc was compared once more with `parking_location` switched on, for 1,000 households and with
made-up parking zones, as the example has none. All 4,207 trips that park do so in the same zone, and the 172 that ActivitySim
gives no zone get none here. On the same trips its 70 trip matrices are the same too, but for the evening's: ARC's preprocessor
tests the hours with `|` where the evening does not run over midnight, so in ActivitySim they hold the trips of the whole day. The
project's hold the evening's.

### Faults of ActivitySim's own

The command writes each of these faults of ActivitySim 1.6 beside the choices or the column it changes. It names one only where
the run shows it: your project makes ActivitySim's choice once it has the same fault, or ActivitySim's value is the one that the
fault gives and your project's is the right one.

| Model | The fault |
| --- | --- |
| `stop_frequency` | It looks up a household's shopping and maintenance tours by the person's number ([issue 429](https://github.com/asiripanich/choicegraph/issues/429)) |
| `trip_mode_choice` | It is to give the children in a car the mode of their driver, and never does. The driver gets the mode drawn for the last child whose trip comes after the driver's in the trips table. Where the driver's trip comes last, everyone keeps their own. The command names this one only if the log says that ActivitySim matched the modes (`FORCE_ESCORTEE_CHAUFFEUR_MODE_MATCH`) and the tables show it |
| `trip_scheduling` | It holds a trip back that found no hour to the last trip out when it tries again, but only as long as some tour of the run has a trip out left to place. So another household decides its hour |
| `joint_tour_frequency`, `non_mandatory_tour_frequency` and the other models that read a person's free hours | They take the hours a tour had before school escorting moved it for busy still |
| `non_mandatory_tour_scheduling` | It multiplies a count of tours by an hour in 8 bits, where 8 times 16 is -128. It concerns a person with six or more escort tours, or with three or more tours where the day has 48 periods |
| `school_escorting` | It leaves a tour that it moved its old `duration`, gives a tour that picks several children up the last school as its `destination`, not the first, and gives an escorted university student's trips the purpose school. The `origin` of an escorted child's first trip home is home, until `trip_destination` puts it right |

[Coverage](extensions/activitysim/coverage.md) lists the other known differences.
