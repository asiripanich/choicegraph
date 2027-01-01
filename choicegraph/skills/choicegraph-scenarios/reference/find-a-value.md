<!-- Copied from docs/find-a-value.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Goal seek

**What should driving cost per mile, so that there are 5% fewer car trips?** Name one number to change, one result to watch and what that is to be.
choicegraph runs the model until the result is there, and gives the value with the range that chance leaves it.


![A search that has ended: costPerMile at 33.3 gives 5% fewer car trips. Its curve goes through the project as it is and the four runs, numbered as they were made, with the goal as a dashed line](https://cg.amarin.dev/stable/_images/ui-find.png)

This is 50,000 households of the Bay Area on a machine with 4 cores. Four runs were enough:

1. **Three values at the same time**, spread evenly between the lowest and the highest that you allow.
2. **Then one at a time.** A curve through the results says which value to try next.
3. **It ends when the result is near enough**, or after 10 runs.

The answer is a value that the model has run, never a guess between two runs. You keep it as an ordinary [scenario](scenarios.md).

## In the app

On the [Scenarios tab](https://cg.amarin.dev/stable/ui-scenarios.html), press **Goal seek**. The button is there once the project has a finished run, which a search starts from. [The no-install version](https://cg.amarin.dev/stable/in-your-browser.html)
has no such button, because a search needs several runs at once.

![The form: change costPerMile, until the trips by car of the trip mode choice model are 5% fewer, between 18.29 and 73.16](https://cg.amarin.dev/stable/_images/ui-find-ask.png)

| Box | What goes in |
|---|---|
| **Change** | a [constant](https://cg.amarin.dev/stable/models/inputs.html#constants), or skims by name, which are then [read times the number](scenarios.md#scale-skims) |
| **Until** | a table of the [Results tab](https://cg.amarin.dev/stable/ui-results.html): what a model chose, or a summary. Then its rows, which are added up |
| **Is** | a change from now, `-5%` or `+2,000`, or the value itself, `330,000` |
| **Between** | the lowest and the highest value to try |

**Start the search** goes to a page that draws each run as it ends. You can leave it and come back. **Keep it as a scenario** writes the value to `scenarios/`.

## On the command line

```console
$ choicegraph find costPerMile --between 18.29 73.16 --until 'trip_mode_choice[AUTO]' --is -5% --keep fewer_car_trips
costPerMile, now 18.29, between 18.29 and 73.16
until trip_mode_choice[AUTO] (count) is -5%: 332,097, from 349,576 in base; 174.8 more or less will do

3 runs at once (2.3 GB each estimated, in 14.2 GB), 1 of 4 cores each; 3 to go
   costPerMile-54.87: finished in 65 s
   costPerMile-36.58: finished in 68 s
   costPerMile-73.16: finished in 70 s
  costPerMile 36.58: 328,299 ± 597, -6.09%
  costPerMile 54.87: 307,247 ± 893.2, -12.11%
  costPerMile 73.16: 287,211 ± 1,159, -17.84%
   costPerMile-33.3: finished in 39 s
  costPerMile 33.3: 332,079 ± 534.2, -5.01%

costPerMile 33.3 gives 332,079, -5.01%
by chance alone it could be from 32.83 to 33.74
4 runs, 116 s, in runs/find-costPerMile
kept as scenarios/fewer_car_trips.yaml: choicegraph run --scenario fewer_car_trips
```

`--until` names a table and, in brackets, its rows: `*` is any text, `a|b` is either, and a nest is all its alternatives. [`choicegraph find`](https://cg.amarin.dev/stable/cli.html#find) lists the options.

The runs are in `runs/find-costPerMile/`. A search that was stopped goes on from them, and another goal for the same number uses them again, so it needs fewer new ones.

## How sure is the value?

A run draws random numbers, so the result at each value is a little uncertain, and the value found is too. The range says where it could be **by
[chance](how-sure.md#chance-shown-by-itself) alone**: it holds the value that many runs would give on average, 95 times in 100.

- **It is wide** where the result hardly moves with the number, or where few households make it. Run more households for a closer answer.
- **It does not cover the doubt about the model itself**, as with every forecast. A [study](studies.md) shows how much the coefficients matter.

## When no value gives it

| It says | What to do |
|---|---|
| **The nearest is ...** | nothing between your two values gives it. Allow a wider range, or ask for less |
| **More than one value gives it** | the result rises and falls again. Every crossing is listed, and none is chosen for you: search again on the side that you want |
| **The result jumps over it** | a small step of the number makes a large one of the result, as with a rule that switches at a limit |
| **Not there in 10 runs** | allow more with `--runs`, and it goes on from those that are there |

## With a road loop

It works the same for a [project whose roads and trips take turns](https://cg.amarin.dev/stable/mtc-loop.html). Each run starts from the travel times that the project's own run ended on, so it needs fewer
passes. A loop stops a little before it has settled, so choicegraph runs the project once more, sees how far the result moves by that alone, and does not ask for a closer one.

The search above, with the roads: 33.31 cents, from 32.80 to 33.75 by chance. Four runs took 16 minutes, after 4 minutes for running the project once more.

A skim that the loop makes itself, such as the time by car, can't be the number to change.

## This is not calibration

| | Goal seek | [Calibration](https://cg.amarin.dev/stable/calibration.html) |
|---|---|---|
| The question | what policy gets us there? | does the model match what was counted? |
| It moves | one number that you could decide: a toll, a fare, a cost | coefficients of the model |
| It aims at | one result | many targets at once |

## Read next

- [Scenarios](scenarios.md): run the value that you kept, with others beside it.
- [How sure is a forecast?](how-sure.md): what the ranges hold.
