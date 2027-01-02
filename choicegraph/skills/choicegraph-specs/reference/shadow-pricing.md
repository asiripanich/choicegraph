<!-- Copied from docs/models/shadow-pricing.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Shadow pricing

A destination model can send more choosers to a zone than the zone can take: more
workers than jobs, more pupils than school places. Shadow pricing fixes that with one
number per zone and segment, the shadow price, added to each zone's utility as the
term `shadow_price`. A negative price makes a full zone less attractive; the method
finds the prices that bring each zone's choosers in line with its supply.


**Coming from ActivitySim:** ActivitySim's three methods (`ctramp`, `daysim` and `simulation`) are here, set in a
`shadow_pricing:` block of the location model's own spec in place of `shadow_pricing.yaml`, which the
[import](https://cg.amarin.dev/stable/import-activitysim.html#shadow-prices) writes for you. A fourth,
`expected`, works for any destination model.

The model's `shadow_pricing:` block sets up the process; the shadow prices are what it
produces. It says **how** to find the prices and **what** to balance:

```yaml
# models/workplace_location.yaml: ActivitySim's simulation method, as the MTC example runs it
shadow_pricing:
  method: simulation
  max_iterations: 10
  segment: chooser.income_segment   # optional: a segment with a supply of its own gets its own prices
  supply: dest.TOTEMP * 0.9         # what each zone can take; may differ by segment
  balance: match                    # match (default) or ceiling
```

Segments whose supply is the same in every zone, as here, compete for the same jobs. The
`simulation` and `expected` methods count them together: a zone's jobs are held to the sum
of the segments, and each segment's own pattern stays what the model says it is. Segments
with supplies of their own (school places by grade) are balanced one by one.

A zone model finds no prices until the block has a `method:`. ActivitySim's three are for its location models
(the `activitysim.location` kind). The core's `expected` works for any destination model.

A project changes how the prices are found, or takes them out, in its project.yaml:

```yaml
steps:
  activitysim.workplace_location: {shadow_pricing: {max_iterations: 20}}   # the other settings stay
  activitysim.school_location: {shadow_pricing: null}                      # no shadow prices
```

A setting alone goes over those that the model has. A `method:` starts from its own defaults, so nothing that was set for another
method is left. Picking another method on the model's page in the app does the same, and keeps the settings that you set yourself.

## Try another method


To compare methods in one project, name the other one in a [scenario](https://cg.amarin.dev/stable/scenarios.html), in the same words:

```yaml
# scenarios/expected_prices.yaml
steps:
  school_location: {shadow_pricing: {method: expected}}
  workplace_location: {shadow_pricing: {method: expected}}
```

```console
$ choicegraph run . --scenario expected_prices
$ choicegraph compare expected_prices
expected_prices beside base
note: expected_prices: shadow prices of school_location: base by simulation, expected_prices by expected
note: expected_prices: shadow prices of workplace_location: base by simulation, expected_prices by expected
```

In [the app](https://cg.amarin.dev/stable/ui-scenarios.html#change-something-else), pick it without writing the file: **Scenarios**, **Change something else**, **Shadow pricing**,
then the method in the scenario's column.


- The run takes the steps before the first of these models from the base run, and finds the prices afresh.
- To test a policy with the new method, write `extends: expected_prices` in the policy's scenario. It is then compared with that run, so
  the method is the same on both sides. [Who gains](https://cg.amarin.dev/stable/who-gains.html) needs that, and refuses two runs of different methods.
- `{shadow_pricing: null}` finds no prices, and `{shadow_pricing: {max_iterations: 20}}` keeps the method. A scenario changes nothing else of a step.
- When a method is to stay, move its `steps:` to project.yaml.

### Which one?

![Students of 10,000 Bay Area households, by method](https://cg.amarin.dev/stable/_images/shadow-methods.svg)

Each bar shows four runs of the Bay Area model that differ only by their seed (choicegraph 0.6.0, all 1,454 zones). The bars on the right are the
students who would have to move for each of 34 districts to have its share of the school places.

- **For a [study](https://cg.amarin.dev/stable/studies.html), or any run on a sample of the households, use `expected`.** With about three school places to a zone, `simulation`
  closes zone after zone, and those who choose last go to whatever is left, far away. Where that is depends on luck, so it moves the results more than
  what the study varies does. `expected` sends a few more students far than `ctramp` and `daysim` do, and keeps closest to the places.
- **To compare with ActivitySim, keep its method.** The Bay Area and San Diego starters keep `simulation` for that.
- **It takes longer.** In our test with 200,000 households, the school and work location steps took about five times as long with `expected` as with `simulation`, and
  six times with `ctramp`.

Balancing probabilities is an established idea: it is how a doubly constrained gravity model is made to fit its trip ends. Here it
is done person by person.

## The methods

![Two ways to find shadow prices](https://cg.amarin.dev/stable/_images/shadow-pricing.svg)

| Method | Where | What it changes | How it counts demand | Use it when |
|---|---|---|---|---|
| `ctramp` | `activitysim.location` | multiplies each zone's size term by a factor | counts the choices made | reproducing an ActivitySim run |
| `daysim` | `activitysim.location` | adds an adjustment, held within two tolerances | counts the choices made | reproducing an ActivitySim run |
| `simulation` | `activitysim.location` | closes full zones; their choosers choose again | counts the choices made | reproducing an ActivitySim run (MTC, SANDAG) |
| `expected` | core, any destination model | adds a price to each zone's utility | adds up each chooser's probabilities | a destination model of your own, or prices that don't move with the seed |

### expected

The expected method computes the utilities once and then works on numbers alone:

1. It computes the utilities of every chooser for each zone the chooser can choose
   (the zones in its sample, when the spec has `sample:`) and keeps them in memory as
   float32.
2. With every price at 0, it turns each chooser's utilities into probabilities and adds
   them up by zone. That sum is the zone's **expected demand**: the number of choosers
   the zone would get on average, with no random draws.
3. It compares the demand with the target and moves each price by
   `damping × ln(target / demand)`. With `balance: match` the target is the zone's
   share of the segment's choosers (the supply scaled to the number choosing); with
   `balance: ceiling` the target is the supply as written, and only a zone over it
   gets a price. Segments that share a supply share the target and the price. Only the
   choosers who can take a zone count for it: no price brings a chooser to a zone that is
   unavailable to them, or that a utility such as -999 rules out (50 or more below their
   best zone). The supply of a zone that no chooser can take is left out of the scaling, as
   nobody can fill it.
4. It repeats 2 and 3 on the held utilities until every zone is within `tolerance` of
   its target, then runs the model once with the prices and makes the choices. No prices
   fit a zone whose target is more than all who can take it, nor `balance: ceiling` with less
   supply than choosers. It then stops at the nearest that prices come to, and warns: that zone
   gets all who can take it, or every zone is over its supply by the same share.

Because the rounds use probabilities, not draws, the prices don't move with the random
seed (without a sample), and a round costs some arithmetic, not a model run. On the MTC
example with 5,000 households, workplace location took 3 rounds and school location 8,
and each zone's share ended about as close to its target as with the simulation
method.

The final run draws the same sample of zones as the rounds: the prices go into the
main model's utilities, not the sample model's. Putting them in the sample model too
would make the sampling correction give back part of each price, and full zones would
stay over their share.

It is not any of ActivitySim's methods, so its choices differ from an ActivitySim run's
on the same seed. Its update is closest to daysim's (a log step on each price), but
daysim counts simulated choices and ActivitySim reruns the model each round.

Its options go beside `method:` in the block:

| Option | Default | Meaning |
|---|---|---|
| `method` | | `expected`, the only core method |
| `max_iterations` | 200 | the most rounds; the step warns if it ends short of the tolerance |
| `damping` | 1.0 | how far each round moves the prices (above 0, at most 1) |
| `tolerance` | 0.005 | the largest gap allowed between a zone's demand and its target, as a share of the target |

Holding the utilities takes memory: a model with no `sample:` whose choosers times zones
needs more than 4 GB per worker stops with an error that suggests a `sample:`.

### ctramp, daysim and simulation

These are ActivitySim's methods, in the `activitysim.location` kind, with ActivitySim's
options and defaults (see [location](https://cg.amarin.dev/stable/extensions/activitysim/kinds.html#location)). Each
round runs the whole model, draws the choices, counts them by zone and adjusts:

- **ctramp** multiplies each zone's size term by a factor, so the spec's size term must
  be `log(1 + target)` with coefficient 1.
- **daysim** adds an adjustment that moves by `log(goal / modelled)`, the goal being the
  target held within two tolerances.
- **simulation** closes zones that are over their share and has their choosers choose
  again. It needs micro mode, and it is what the MTC and SANDAG examples use.

They take `balance: match` only.

In a round of ctramp or daysim everyone chooses again, but part of what a round needs is known from the one before. A
price changes which zones a person looks at, not how easy a zone is to reach. So the mode choice logsum of each zone that
a person draws again is read from the last round, and only the new ones are worked out:

![The zones that one worker draws in three rounds: all five logsums are worked out in round 1, and only that of the one new
zone in rounds 2 and 3](https://cg.amarin.dev/stable/_images/kept-logsums.svg)

How many are drawn again depends on how the run draws (workplace location of 500,000 MTC households, `ctramp` with 10 rounds,
4 cores in the cloud):

| Draws | Zones drawn in the round before | School and workplace location |
|---|---|---|
| explicit error terms (`method: eet`, the default) | 92% in round 2, 99% in round 10 | 190 s → 132 s |
| `method: monte_carlo`, as in ActivitySim | 25% in round 2, 67% in round 10 | 160 s → 141 s |

The choices are the same as when every logsum is worked out again. The step holds the last round's logsums while it runs, about
0.3 KB for a person: with the MTC region's 4 million workers it peaked at 3.6 GB in place of 2.5 GB, less than the steps after it take.

## Crowded zones on a small sample

The `simulation` method closes a zone for good once it has its share. With few households a zone's share is only a few people, so most
zones close early, and the last people who are moved find one or two zones open. All of them go there, however far it is.

![With the simulation method on a small sample, full zones close and stay closed, and the people moved last all go to the one zone still open. With the expected method every zone has a price, and each stays near its share](https://cg.amarin.dev/stable/_images/crowded-zones.svg)

It is luck which zone is last, so a study on a sample can jump from draw to draw. A run says so when
[1% or more of a model's people are in such zones](https://cg.amarin.dev/stable/run-output.html#a-run-that-looks-wrong). In the MTC starter's model on the Bay Area's
data, school location with 10,000 households puts one pupil or student in six in them, and with all 2.9 million households none.

For a study on a sample, use the `expected` method. Setting prices from probabilities, not from drawn choices, is an established way, and it
keeps each zone near its share however small the sample. It takes longer than `simulation`. In project.yaml, or in a
[scenario](#try-another-method) to compare the two:

```yaml
steps:
  activitysim.school_location: {shadow_pricing: {method: expected}}
  activitysim.workplace_location: {shadow_pricing: {method: expected}}
```

Its choices are not those of ActivitySim's method, so keep `simulation` for a run that you compare with ActivitySim.

## Results and saved prices

Every method gives the step's result a `shadow` table with one row per segment and zone:
`segment`, `zone`, `method`, `target`, `modelled`, `value` (the price), `iterations` and
`converged` (for `expected`, whether every zone that some chooser can take came within the
tolerance of its target). A saved run keeps it in `state/shadow_prices/<model>.parquet`, and
a later call of the model adds the saved prices as its `shadow_price` term. Each round's fit
goes to the run log as `log.shadow_rounds` (`zones_off`, `worst_gap`, `converged` by round),
so you can see whether the prices settled or ran out of rounds. [The app](https://cg.amarin.dev/stable/ui-location.html#shadow-pricing) draws both, for
several runs side by side. To check the fit of segments
that share a supply, add up their `modelled` first: one segment alone is not held to a target.

The expected, ctramp and daysim methods start from prices already found: inside a
[loop](https://cg.amarin.dev/stable/models/loops.html) from the iteration before, else from an earlier run named with
`choicegraph run . --option shadow_prices=runs/base`, else, in a
[scenario's run](https://cg.amarin.dev/stable/scenario-reuse.html), from its base run's prices, for each zone whose target
the scenario leaves the same (`--cold` starts afresh). The simulation method always
starts afresh, and leaves no prices to keep. Prices that the base found by another method are not used either: the run
says of which models, and why. With `--option keep_shadow_prices=true` a scenario takes the base run's prices as they
are, for every zone, so that only its own changes move people
([Who gains](https://cg.amarin.dev/stable/who-gains.html#keep-the-shadow-prices)). A choice among entities in a loop starts from the prices of the iteration
before.

## Choices among other entities

A model that chooses among the rows of another entity (`alternatives: zones[...]`,
households choosing dwellings, firms choosing sites) takes the same `shadow_pricing:`
block and the expected method, with `balance: match` or `balance: ceiling`. It has one method, so the
block needs no `method:`. With `ceiling` the step stops when the choosers need more than the supply
of the alternatives they can take, as no prices can fit that.
