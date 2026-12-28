<!-- Copied from docs/reactions.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Does it react like real life?

**A model can match today and still react wrongly to a change.** Make driving 10% dearer, or raise fares by 10%, and see how strongly its people react. For some
of these changes we know from real life what to expect.


![Transit fares are 10% higher. The same people choose again, and transit trips go from 39,419 to 38,149, 3.2% fewer: an elasticity of -0.34. On a scale from -1 to 0 the model's dot lies within the band that was seen in real life, -0.9 to -0.2](https://cg.amarin.dev/stable/_images/reactions.svg)

An **elasticity** says how strongly one thing reacts to another. At −0.34, fares that are 10% higher lose about 3% of the trips. At 0 nothing happens, and at
−1 a result falls by about as much as the price goes up.

## Try it

You need a [finished run](run-output.md). The [MTC and SANDAG starters](https://cg.amarin.dev/stable/extensions/activitysim/) have their tests ready.

**In [the browser app](ui.md):** open **Results**, tick the run, and press **Does it react like real life**. **Run 3 tests** makes the small runs.

![The tests of a Bay Area run as a table: what changes, what reacts, its elasticity, and a bar with the range from real life and the model as a dot. Transit trips and car trips are inside their range](https://cg.amarin.dev/stable/_images/ui-react.png)

**On the command line:**

```console
$ choicegraph react

how the model reacts, beside the run base
when                           what reacts    elasticity       by chance    in real life
Driving costs 10% more a mile  car miles           -0.21  -0.22 to -0.20  -0.35 to -0.15  range is for fuel
                               car trips           -0.06  -0.07 to -0.06        no range
Transit fares are 10% higher   transit trips       -0.34  -0.37 to -0.32  -0.90 to -0.20  inside
Driving takes 10% longer       car trips           -0.07  -0.07 to -0.06   -0.75 to 0.00  inside
                               car miles           -0.22  -0.24 to -0.20        no range

an elasticity of -0.20: 10% more makes it about 2% less
  car miles: UK Department for Transport, TAG unit M2.1 (November 2025), table 6
  transit trips: UK Department for Transport, TAG unit M2.1 (November 2025), table 6
  car trips: UK Department for Transport, TAG unit M2.1 (November 2025), table 6
dearer_driving: the range is about fuel alone; say in reactions.yaml which part of costPerMile that is, as dearer_driving: {share: 0.6}
```

For 50,000 households the three runs took 2 minutes on 4 cores, at 0.9 GB each, and left 7 MB. They stay in `runs/base-reactions/`, so the next look takes seconds.

## Read the answer

| You see | It means |
| --- | --- |
| **inside** | the model reacts about as strongly as was seen in real life |
| **outside** | it reacts more or less strongly than was seen. Look for the reason before you trust a forecast of such a change |
| **range is for fuel** | the range is about a part of what the test changes. [Say how large that part is](#a-range-for-fuel-alone), and it can be compared |
| **no range yet** | the test names none. The number is still worth a look: is its sign right, and is its size what you would expect? |

- **By chance** is how far the elasticity could move with other households and other random numbers ([how it is worked out](how-sure.md#chance-shown-by-itself)). When it is wide,
  run more households before you judge.
- **These are long-run reactions.** In each test everybody chooses everything again that your run chooses: where to work, how many cars to have, where to go and how.
  Real people take a year or more for that, and react less in the first months.
- **A road loop or shadow prices** run on in every test, so the roads get emptier as people drive less. The project is then run once more as it is, `base_again`, and the tests
  are set beside that run.

### Inside is no proof

A range is what was seen in some places and years. A good model of another place can lie outside it, and a poor one inside. Use it as a first question to ask of a model,
next to [its targets](calibration.md), not as a mark.

## Where the ranges come from

The starters use the ranges that the UK Department for Transport gives to people who build models like this one: [TAG unit
M2.1](https://www.gov.uk/government/publications/tag-unit-m2-1-variable-demand-modelling), November 2025, table 6.

| When this goes up | this reacts | by |
| --- | --- | --- |
| the cost of fuel | miles by car | −0.35 to −0.15 |
| fares | public transport trips | −0.9 to −0.2, for changes that last longer than a year |
| car travel time | car trips | no stronger than −0.75 |

They are British. **Put in the ranges of your own region** when you know them, and name who published them. That needs no new run.

## Change the tests

Press **Change the tests and the ranges for my region** under the table. Every setting has a box, **Add a test** makes a new one, and what the starter says can be left out and
brought back.

![The settings of the test on transit fares: what changes, the skims, by how much, the table to look at, its rows, and the range from real life](https://cg.amarin.dev/stable/_images/ui-react-test.png)

The app writes `reactions.yaml` in your project. It goes over the starter's file, so it holds only what differs:

```yaml
# reactions.yaml
dearer_transit:
  reacts:
    transit_trips: {range: [-0.6, -0.3], source: our fare change of 2023}
dearer_parking:                       # a test of your own
  description: Parking costs a fifth more
  by: 1.2
  constants: [parking_price]          # a constant of your model
  reacts:
    car_trips: {summary: trip_mode_choice, rows: [AUTO]}
slower_driving: null                  # left out
```

| Key of a test | What it says |
| --- | --- |
| `constants:` | the [constants](inputs.md#constants) that change |
| `skims:` | the skims that change, by name without the period: `*` for any text, `a\|b` for either |
| `by:` | what they are read times. 1.1, the default, is 10% more |
| `share:` | the part of the constants that changes, such as 0.6 |
| `reacts:` | the results to look at, each by a name of your own |

| Key of a result | What it says |
| --- | --- |
| `summary:` | a table of the Results tab: a [summary](https://cg.amarin.dev/stable/models/summaries.html), or a model |
| `rows:` | which rows are added up: values, or nests such as `TRANSIT`. Without it, all |
| `value:` | the column, where it is not the count |
| `range:` | the lower and the higher elasticity |
| `range_for:` | the part of the constants that the range is about |
| `source:`, `link:`, `note:` | who published the range, where, and what else to know |

**Keep a change small.** 10% is a good size: large enough to rise above chance, and small enough that the answer is about the model as it stands.

### A range for fuel alone

In the MTC starter `costPerMile` is all that a mile costs, tyres and repairs included, but the range is about fuel. Click **car miles**, and say which part is fuel. Then only
that part gets dearer in the test:

```yaml
dearer_driving:
  share: 0.6     # 60% of the cost of a mile is fuel
```

Look the part up for your region and its year. The starter leaves it open, as we found no published number that fits its data.

## For a part of the population

Do poorer households react more strongly to fares? Save them as a [segment](segments.md) before you test, then pick it under **Who and what to count**, or type:

```console
$ choicegraph react --segment low_income
```

A test run keeps its results for everyone and for each saved segment, not its households. For a segment that you saved later, test again.

## The command

| option | meaning |
| --- | --- |
| `--test NAME` | only this test (repeatable) |
| `--base RUN` | the finished run to test, instead of `base` |
| `--segment NAME` | a part of the population |
| `--plan` | say which tests have their run already; run nothing |
| `--again` | make every run again |

The rest is on [its place in the command line page](https://cg.amarin.dev/stable/cli.html#react). A test whose changes a saved run has already is not run again: the answer is read from that run.
