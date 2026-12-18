<!-- Copied from docs/models/spec.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Choice model specs

A choice model is one YAML file with its coefficients in a CSV beside it. This page
uses the tour mode model of the small test city, `tests/data/city`, which is shorter than the
MTC example's models (they are written the same way).

```yaml
model: tour_mode
type: nested_logit
unit: tours
od: {orig: chooser.home_zone, dest: chooser.dest_zone, period: chooser.period}
coefficients: tour_mode.csv

alternatives: [drive_alone, shared_ride, train, bus, ferry, walk, bike]
sets:
  pt: [train, bus, ferry]
  auto: [drive_alone, shared_ride]

attributes:
  drive_alone: {cost: od.car_cost + dest.parking_cost, car_time: od.car_time}
  shared_ride: {cost: 0.5 * od.car_cost, car_time: od.car_time}
  for alt in pt: {cost: "od[alt].fare", ivt: "od[alt].ivt", wait: "od[alt].wait"}

utilities:
  - p.asc[hh.income_group, alt]
  - p.b_cost * (cost + p.wtp_auto_time * car_time + p.wtp_ivt[alt] * ivt + p.wtp_wait * wait)
  - p.b_one_car[alt] * (hh.cars == 1)
  - p.b_walk_dist[alt] * boxcox(od.dist, p.lambda_walk)

availability:
  drive_alone: person.licensed_adult and hh.cars > 0
  for alt in pt: od[alt].ivt < 999
  walk: od.dist <= 3

nests:
  auto: auto
  pt: pt
```

## The header

| key | meaning |
|---|---|
| `model` | the model's name, used in the choice log and by other models' logsums |
| `type` | `mnl`, `nested_logit` or an extension's own type such as `activitysim.joint` (see [group choices](https://cg.amarin.dev/models/group-and-scheduling.html)) |
| `unit` | the entity that chooses |
| `coefficients` | the CSV of parameter values, beside the spec |
| `od` | which chooser columns hold the origin, destination and periods for skim lookups |
| `logsums` | the models whose logsums the utilities read, each by its spec file beside this one: `logsums: {tour_mode: tour_mode.yaml}`; one spec may serve under two names (`logsums: {mode_out: trip_mode.yaml, mode_back: trip_mode.yaml}`) |
| `files` | tables the model reads from files beside the spec, each read into its table before the run: `files: {tdd_alts: tour_departure_and_duration_alternatives.csv}`; models that read one table name the same file |
| `sample` | in a model with `alternatives_from:`, choose among a sample of alternatives: `sample: {size: 30, spec: work_sample.yaml}` (see below) |
| `probabilities` | draw from a table of probabilities in place of `utilities:` (see below) |
| `reasons` | whose reasons this model's choice log keeps, over `log: reasons:` in `project.yaml`: `all`, `none`, a percent such as `1%`, or `{households: [1001]}` (see [the choice log](https://cg.amarin.dev/concepts/choice-log.html#whose-reasons-are-kept)) |

## Utilities

`utilities:` is one list of terms, the same for every alternative. An
alternative's utility is the sum of the terms that enter it.

```yaml
utilities:
  - p.asc[alt]                        # a coefficient per alternative
  - p.b_time * time                   # one coefficient; time is an attribute
  - p.b_workers[alt] * hh.workers
  - p.b_income[hh.income_band, alt]
```

`p.name[alt]` reads a different coefficient for each alternative, from that
alternative's column of the [coefficients CSV](coefficients.md). **A blank cell
leaves the term out of that alternative**, so a term for only some alternatives is
a term with only their cells filled, and a base alternative is one whose cells are
blank. Data that differs by alternative goes in [`attributes:`](#attributes),
which also leave out a term that comes to 0.

`alt` is only the last index of a parameter. A test on which alternative it is, or
a skim named by it, is written as an attribute.

- A term may hold a sum inside brackets or a function, as the fare term above does,
  but not at its top: `p.asc + p.b * x` is two terms, so two items. A spec that puts
  two in one item stops with the file and line of that item.
- A long term stays one item. YAML's `>-` lets it run over several lines.
- To subtract, put the minus on the term: `- -p.b_cost * od.toll`.
- Write the list as a block list (`- term` lines): in YAML's `[...]` form, the
  brackets of `p.asc[alt]` break the list.
- `utility:` in a choice among entities, and `match: reply:`, take the same kind of
  list.
- A model with `alternatives_from:` has one utility for every row of its table, so
  it takes no `[alt]`.
- Shadow pricing is not a term in the list. A destination model with a
  `shadow_price:` block gets each zone's price added to its utility when it runs.
- `availability:` conditions, `derived:` names and `prepare:` formulas are single
  expressions, not lists.

Mark an alternative that cannot be chosen with `availability:`, not with a coefficient of
-999. A -999 term still computes the alternative's utilities and reads its skims, and a chooser
whose every alternative has one gets a choice silently, where availability stops the run and
says why. `choicegraph lint` notes each used coefficient at or below -999 so you can look at it;
a calibrated value that low (a target share, say) is fine.

When a chooser has no available alternative, the run stops and says why: each clause of
the availability (the conditions joined by `and`) is worked out on its own for the
choosers that fail, and the error lists the clauses that matter most, for example
`tt.fits leaves 0 of 190; the other clauses together leave 6`, with up to five chooser
ids and their households. Every stranded chooser and clause is written to
`<run folder>/no_alternative/<model>.parquet`.

A blank (NaN) utility stops the run the same way. A term that reads a column with no value
for a chooser (a null, or the log of a negative number) would otherwise become probability 0
and the first alternative would be picked, so the error names the model, up to five chooser
ids and the first term that is blank for them, for example
`coef_access_to_workplaces * chooser.workplace_location_logsum reads persons.workplace_location_logsum, empty for 434`.
Only an alternative the chooser can have counts: a blank term of an unavailable alternative
is not an error. Every blank chooser and term is written to
`<run folder>/blank_utilities/<model>.parquet`.

A model that should leave such a chooser without a choice, as ActivitySim's `allow_zero_probs` does
(a trip with no parking zone within walking distance parks nowhere), says `allow_zero_probs: true` in its
spec. Those choosers are left out of that model's choice: no link or column is set for them, and the
rest choose as they would have. Blank utilities still stop the run.

To go on without them, set `skip_failed_households:` in `project.yaml`, or
`--option skip_failed_households=0.01%` for one run. It is `none` (stop, the default), a
number of households (`10`) or a share of the households by weight (`0.01%`; on a small
test a share rounds to 0, so use a count). A household with a chooser that has no
available alternative or blank utilities is then left out of that step, and out of every table from then on
(its persons, tours, trips and the rest). Each is written to `<run folder>/outputs/skipped_households.parquet`:
the household, the model and chooser, the clauses that left nothing, and a command that
runs the household alone. A run that would skip more than the limit stops with the error
above, checked after every chunk. Nothing is scaled up for the missing households: the
run's last line and `run.json` say how many were skipped and their share, and a
comparison of two scenarios should leave out the households either one skipped. The
skipped households are not a random sample (they have tight schedules), so a share above
a few hundredths of a percent says the spec needs fixing, not a bigger limit.

Each term is worked out once where it is the same for every alternative, then
multiplied by each alternative's coefficient. Explain output names a term at each
alternative as `term @ alternative`: the choice log's reasons, which
`choicegraph explain` lists, by coefficient (`b_workers[alt] @ two`), and
`BoundModel.explain` by whole term (`b_workers[alt] * hh.workers @ two`). Each line
traces to its CSV row. No alternative may be named `alt`, `name`, `index`, `value`
or `note`, which are CSV columns.

`choicegraph spec show SPEC` prints the joined model: one row per term, one column
per alternative, with the coefficient's value in each cell and a blank where the
term does not enter.

## Keys

A coefficient indexed by data names the column each time: `p.b_ivt[chooser.tour_purpose]`.
`keys:` gives it a name once:

```yaml
keys:
  purpose: chooser.tour_purpose
  autos: {from: hh.autos, values: [none, deficient, sufficient]}
utilities:
  - p.b_ivt[purpose] * time
  - p.asc[autos, purpose, alt]
```

- A key is a data reference of the chooser (`chooser.x`, or a linked entity's
  `hh.x`). Its name stands for it inside a parameter's `[...]`, in utilities, nest
  scales and `shadow_price:`, and nowhere else.
- With `values:`, the list of every value the data takes, `choicegraph lint` checks
  the coefficients file before any data is read: each value needs a matching row,
  with a cell for every alternative that has the term, and no row may name another
  value. A `*` row covers the values it matches.
- Without `values:`, a missing row is found when the model runs.
- A key and an attribute can't share a name.

## Nests

`nests:` makes the model a nested logit. A nest is its members, as a list or as
the name of a set; members are alternatives or other nests:

```yaml
nests:
  root: [auto, walk]                    # optional: what is in no other nest
  auto: [drive, shared_ride]
  drive: [drive_free, drive_pay]
  shared_ride: shared                   # the members of sets.shared
```

A nest's scale is the parameter `p.mu[<nest>]`, one row per nest in the
coefficients CSV (`mu,auto,0.72`). `root:` changes nothing; when given, lint checks
that it lists exactly the alternatives and nests that are in no other nest.

Scales are absolute, each relative to the root (the Daly form):

- every scale is in (0, 1]; 1 makes the nest flat, the same as a multinomial logit;
- a nest inside another nest has a scale no larger than its parent's.

An alternative's probability within its nest, and a nest's inclusive value over its
members, are

$$
P(\text{alt} \mid \text{nest}) = e^{(U - IV)/\mu},
\qquad
IV = \mu \log \sum_{\text{child}} e^{\text{child}/\mu}
$$

where a member's value is its utility $U$ or its own inclusive value, and $\mu$ is the
nest's scale (`mu`). The logsum is the log of the sum at the root.

ActivitySim writes each nest's coefficient relative to its parent, so its scale here
is the product of the coefficients down the path: `coef_nest_AUTO` 0.72 and
`coef_nest_AUTO_DRIVEALONE` 0.35 make `mu,AUTO` 0.72 and
`mu,DRIVEALONE` 0.252. The ActivitySim importer does this, and the two
give the same probabilities. `choicegraph lint` refuses a scale outside (0, 1] or above
its parent's. A scale has one value; it cannot vary by segment.

## Probability tables

Some models are tables of observed shares, not logits: the purpose of a stop by tour
purpose, direction and person type, say. `probabilities:` takes the place of
`utilities:` and `coefficients:`:

```yaml
model: trip_purpose
unit: trips
prepare:
  derived:
    person_type: person.ptype_name
probabilities:
  table: trip_purpose_probs.csv          # beside the spec
  match: [primary_purpose, outbound, person_type]
  between: {start: [depart_range_start, depart_range_end]}
```

Each chooser takes the one row of the table with the same values in the `match:`
columns, and, for each `between:` column, a value from the row's low column to its
high column, both included. A chooser that matches no row, or more than one, stops
the run with the first such chooser's values. The alternatives are the table's other
columns, or those listed under `alternatives:`, and each row is scaled to sum to 1.

Before the model runs, each chooser gets its row as columns `probability_<alternative>`,
and each alternative's utility is the log of its probability (unavailable where it is
0). So the draw, fractional mode, `as:` and the choice log work as for any logit, and
the log keeps each choice's probability. `prepare:` makes the columns to match on,
and `filter:` picks the choosers, as for other models. Only the choosers the filter
keeps need a row in the table.

## Sampling alternatives

With many zones, working out a mode logsum for every zone and every chooser is the
slow part of a destination model. `sample:` makes each chooser draw `size`
alternatives, with replacement, from the probabilities of a simpler model (usually
the same utility without the logsum), and choose among the ones drawn, as ActivitySim
does:

```yaml
model: work_location
unit: persons
alternatives_from: zones
logsums: {tour_mode: tour_mode.yaml}
sample: {size: 30, spec: work_location_sample.yaml}
alternatives: [zone]
utilities:
  - p.dist * od.DIST
  - p.mode_logsum * logsum.tour_mode
```

The sample model chooses among the same alternatives for the same choosers, reads the
columns this model's `prepare:` makes, and has no `prepare:` or `sample:` of its own.
It can share this model's coefficients file. A chooser never draws more often than
there are alternatives. With `cap_at_available: true`, they also draw no more often
than the number of alternatives the sample model makes available to them, as
ActivitySim does when it drops zones with no size before it sets the sample size: a
student with two high schools to choose from then draws twice, whatever `size` says.
So few draws can give a result that differs from a choice among every alternative, so
use it to match ActivitySim. Each drawn alternative's utility gains `min(log(pick_count / prob), 60)`,
the correction for sampling (`pick_count` is how often it was drawn, `prob` its
probability in the sample model); alternatives not drawn are unavailable, and logsums
are worked out for drawn pairs only. `correction: false` leaves the correction out. The
sample model's own preferences then count twice, so the choices no longer match a choice among
every alternative: use it only to match an ActivitySim model whose spec has no such row. The draws come from the model's own random
stream, so they depend only on the chooser.

The sample model computes utilities for every zone, but once for the choosers that get the same utilities: those with
the same value of every chooser column it reads, such as the home zone and the income
segment. The model itself then holds only the zones each chooser drew, 30 numbers a
chooser where every zone would be 1,454 on the full MTC region. A sample model that
reads a column almost every chooser has their own value of (a distance to work, an
income in dollars) computes utilities for almost every chooser, which is as slow as it was before.
A run in chunks keeps the sample model's rows from one chunk to the next, up to 128 MB of
them, so a group has its utilities computed once in the run.
Results by zone (`attractions()`, `branch()`, `probabilities_frame()`) are spread back
over every zone.

The logsums of the drawn pairs come from a compiled kernel: choicegraph writes one
function for the logsum model from its spec, and Numba compiles it. For each chooser and
zone it reads each skim once and works out the utilities in the order the NumPy engine
does, so the logsums are the engine's, and on the full MTC region they take about 0.7
microseconds a pair on one core, where NumPy took about 6. The kernel is compiled once
on a machine (about 10 s for a 21-mode nested logit) and kept in `~/.cache/choicegraph`,
or the folder `CHOICEGRAPH_CACHE` names, for the user alone (see [install](https://cg.amarin.dev/install.html)).
A logsum model the kernel does not cover is
computed with NumPy as before: one with `alternatives_from:`, a `sample:` or `logsums:`
of its own, legs through a third zone (`dp.`, `ov.` and the like), or
[two zone levels](https://cg.amarin.dev/two-zone.html). So is a model with fewer than 4,096 pairs to compute.
A run says which it was: each model step's row in `steps.csv` has `engine` (`kernel`,
`numpy` or `mixed`) and, when a kernel was refused, `kernel_note` with the reason;
`choicegraph lint` lists the models that have no plan, and `--option kernels=require`
turns a refusal into an error.

The sample model itself is a kernel too, when its utilities read no sub-model's logsum
and no timetable (those NumPy works out for a kernel, and a run with them computes the
sample model in the utility kernel instead). For each group of like choosers it works out
the utilities over every zone, their softmax and the draws of each chooser in the group in
one pass, and keeps only the zones drawn, so nothing of size choosers by zones is held:
the working memory is a few arrays of one chooser's zones per core. Each draw is the
engine's own (the same probabilities, running total and search), so the sample is the one
NumPy would draw. Three things keep it quick on a big zone system. A size term or an
availability rule that reads only the chooser's segment and the zone (`log(1 + p.size_X[purpose] * dest.X + ...)`)
is worked out once for each distinct segment and each zone, not for each chooser. A skim from each zone to
the chooser's own (the distance from a drawn stop to the tour's end, `dp.DIST`) is read along a row of a
transposed copy of the matrix, which the skim store keeps in a file next to the matrix
(`transposed/<NAME>__<PERIOD>.npy`) and every scenario on the store shares through the page cache, so
the walk down a column that would touch a cache line for each zone is gone. And a model with
shadow prices, or one that samples by `method: poisson`, computes its sample model as above.

`method: poisson` samples another way: each alternative is in a chooser's sample on its
own draw, with the probability it had of being drawn at least once,
`q = 1 - (1 - prob) ** draws`, and its utility gains `-log(q)`. `draws` is the number of
draws the chooser would have made: `size`, or fewer as described above. The draw belongs
to the chooser and the alternative, so a zone stays in or out of a chooser's sample when
other zones change, where draws with replacement reshuffle the whole sample. That keeps a
scenario's differences down to what the scenario changed, which is why a micro model step
in a project with `method: eet` samples this way unless the spec says
`method: replacement`. A chooser whose sample comes up empty takes the alternatives the
sample model likes best, as many as they would have drawn; with 30 draws that all but
never happens.

How close each method comes to a choice among every zone depends on the sample model.
When it is the model itself, drawing with replacement is exact and the Poisson sample is
a little off: up to 1.5 percentage points on a zone's share with 4 draws among the 8
zones of the test data, and under a tenth of a point on aggregate shares with 30 draws
among 300 zones, though a chooser with one dominant zone can still be most of a point off
for that zone. When the sample model differs from the model, as it usually does, neither
method is consistently closer.

The two methods put a sampled model's logsum on different scales. With replacement the
logsum sits about `log(draws)` above the logsum over every alternative, as ActivitySim's
does; a Poisson sample's logsum estimates the logsum over every alternative itself. On
MTC's workplace location (30 draws among 25 zones) the first is 3.2 too high and the
second within 0.02. A model that reads such a logsum with a coefficient fitted to one
scale shifts when the method changes, so check the models downstream of a sampled
logsum before switching a project to `method: eet`, or keep `method: replacement` on
that spec.

The origin and destination kind (`activitysim.od`) draws its pairs with replacement
whatever the project's method, and refuses `method: poisson`.

## Names in expressions

| name | reads |
|---|---|
| `p.name`, `p.name[hh.income_group, alt]` | a parameter from the coefficients CSV, indexed by data (a row per key) and by alternative (a column each) |
| `chooser.x` | a column of the chooser |
| `hh.x`, `person.x` | a column of a linked entity, by the short name its entity declares with `as:` |
| `dest.x` | a column of the destination zone |
| `alt.x` | a column of the alternatives table, in a model with `alternatives_from:` |
| `od.x`, `do.x` | a skim on the outbound or return leg (below) |
| `od[alt].x` | the skim `<alt>_x`, or `<prefix>_x` with a [skim set](#skim-sets), inside `for alt in <set>` |
| `x` | the attribute `x` of the alternative (see [attributes](#attributes)) |
| `logsum.tour_mode` | another model's logsum, from the spec named under `logsums:`; in a model with `alternatives_from:` it is worked out for each alternative, with that alternative as the other model's `od` destination |
| `p.name[purpose]` | a parameter indexed by the data a [key](#keys) names |
| `c.name`, `c.name[chooser.area]`, `c.name[alt]` | a named constant of `constants.yaml`: a number, or a table of numbers by code or by alternative (see [constants](https://cg.amarin.dev/models/inputs.html#constants)) |

Functions: `log`, `exp`, `log1p`, `isnull` (a missing number), `sin`, `cos`, `abs`, `sqrt`, `min`, `max`,
`clip`, `where` and `boxcox`; `min` and `max` take any number of values. The same functions work in entity
expressions (`prepare:`, filters, derived attributes) and in the compiled kernels; they
are one table, `choicegraph/expressions.py`, and a test runs each through every evaluator.
Arithmetic is `+ - * / ** // %`. Use `and`, `or` and `not` for conditions; a comparison such as
`hh.cars == 1` counts as 1 or 0 in a utility. `x in [6, 7, 8]` and `x not in [...]`
test a list of values: `p.b_child * (person.ptype in [6, 7, 8])`.

## `for alt in`

`for alt in pt:` writes one availability condition, or one block of attributes, for
every alternative in the set `pt`. Inside it, `alt` is the alternative's name, so
`od[alt].ivt` picks that alternative's skim.

## Skim sets

Skims are rarely named after the alternatives. `skim_sets:` says once which skims
each alternative reads, as the start of their names:

```yaml
sets:
  transit: [WALK_LOC, DRIVE_LOC]
skim_sets:
  WALK_LOC: WLK_LOC_WLK
  DRIVE_LOC: {od: DRV_LOC_WLK, do: WLK_LOC_DRV}   # drive to the train, drive home
attributes:
  for alt in transit:
    ivt: od[alt].TOTIVT + do[alt].TOTIVT
```

For `WALK_LOC`, `od[alt].TOTIVT` reads the skim `WLK_LOC_WLK_TOTIVT`. A skim set
is one prefix, or `od:` and `do:` prefixes for the two legs, given by alternative or
for every alternative of a set (`for alt in ridehail: HOV2TOLL`). `od_back:` and `do_out:`
name the prefixes of `od_back[alt]` and `do_out[alt]`. A trip model reads both halves of a
tour from the trip's origin to its destination, so it gives `{od: DRV_LOC_WLK, od_back:
WLK_LOC_DRV}` and picks one with `where(chooser.outbound, od[alt].TOTIVT, od_back[alt].TOTIVT)`. A leg with no
prefix, and an alternative with no skim set, use the alternative's name.
[`choicegraph lint`](https://cg.amarin.dev/cli.html) checks the names against the skim stores.

## Willingness-to-pay space

Utilities stay linear in parameters, even when written in willingness-to-pay space.
`p.b_cost * (cost + p.wtp * time)` is read as `b_cost x cost + (b_cost x wtp) x
time`, so explain, the design matrix and the compiled kernel all keep working.
Parameters inside a data transform, such as `boxcox(od.dist, p.lambda_walk)`, are
fixed when the model is bound to data.

## Skims: `od.` and `do.`

A tour has two legs. `od.X` reads skim X from origin to destination in the outbound
period; `do.X` reads it from destination to origin in the return period. Name the
return period in the `od` block:

```yaml
od: {orig: chooser.origin, dest: chooser.destination,
     period: chooser.out_period, back_period: chooser.in_period}
```

| name | from | to | period |
|---|---|---|---|
| `od.X` | orig | dest | period |
| `do.X` | dest | orig | back_period |
| `od_back.X` | orig | dest | back_period |
| `do_out.X` | dest | orig | period |
| `dp.X` | each candidate destination | the `primary` destination in the `od` block | period |
| `ov.X` | orig | via | period |
| `vd.X` | via | dest | period |
| `dv.X` | dest | via | back_period |
| `vo.X` | via | orig | back_period |

**A fixed period.** A skim name that ends in `__PERIOD`, as in the OMX file, is that skim at that period
whatever the model's own periods are: `od.SOV_TIME__MD` is the midday time from origin to destination
for every chooser, and `do.SOV_TIME__AM` the morning time back. Use it for a lookup the model does not
make at the tour's period (an accessibility, a distance that a period does not change). A model whose
legs are all fixed needs no `period` in its `od` block, and lint reports a period the store lacks.

`od_back` and `do_out` cover tolls charged in one direction only. `dp` computes utilities for the
second leg of a detour in stop location choice. The four via legs go through a zone
on the way, such as a park and ride lot: `via:` in the `od` block is a chooser column
(the tour's lot, in tour mode choice), or `alt` when each alternative zone is the via
zone (choosing the lot). With `via: alt`, `od.`, `do.`, `dp.` and `dest.` have no
alternative to read, so lint stops them; the lot's own columns are `alt.X`. A matrix stored without a period
serves every period. See [the skim store](https://cg.amarin.dev/skims.html) for how skims are stored.

The earlier names `skim.X` and `skim_back.X` (and `skim[alt]`) are not accepted. A spec
that still uses one fails with an error that names the replacement (`od.` or `do.`). This
error is the one exception to the project's "no shims, no aliases" rule: it only
reports, it never reads the old name.

## Choosing among entities

When the alternatives are rows of a table, such as zones, the model names the table
with `alternatives_from:` and has one utility for every row. ActivitySim's workplace
location on MTC, with most of its terms left out and its availability shortened:

```yaml
model: workplace_location
unit: persons
filter: chooser.is_worker
alternatives_from: zones
od: {orig: chooser.home_zone_id, period: MD}
coefficients: workplace_location.csv
logsums: {tour_mode_choice: tour_mode_choice.yaml}
sample: {size: 30, spec: workplace_location_sample.yaml, cap_at_available: true}
shadow_price:
  segment: chooser.income_segment
  target: dest.TOTEMP * 0.9

alternatives: [zone]
utilities:
  - p.dist_0_1 * clip(od.DIST, 0, 1)
  - p.dist_5_15 * clip(od.DIST - 5, 0, 10)
  - p.mode_logsum * logsum.tour_mode_choice
availability:
  zone: dest.TOTEMP > 0
```

- `dest.x` is a column of the zone being looked at, `od.x` a skim from the worker's
  home to it, and `logsum.tour_mode_choice` the mode choice logsum to it.
- `sample:` has each worker choose among 30 zones drawn from a simpler model
  ([Sampling alternatives](#sampling-alternatives)).
- `shadow_price:` balances the workers each zone gets against its jobs, by income
  segment ([location models](https://cg.amarin.dev/extensions/activitysim/location-models.html)).

`coefficients:` names a CSV beside the spec, as for any other model. The model has one
utility for every zone, so the CSV has one `value` column and no alternative columns:

```csv
name,index,value
dist_0_1,,-0.8428
dist_5_15,,-0.1285
mode_logsum,,0.3
```

Values are never written in the spec itself (there is no `parameters:` key); a
utility that uses `p.` names without a `coefficients:` file is an error.

<details>
<summary>Choosers and alternatives from any entity, with capacity</summary>

A model can also name its chooser and its alternatives as entities with filters, and
balance demand against a column of the alternatives:

```yaml
model: residential_location
chooser: households[moving]
alternatives: zones[vacant_dwellings > 0]
utility:
  - p.access * travel.logsum(zone, purpose=work)
  - p.size   * log(dwellings)
capacity: {supply: vacant_dwellings, balance: shadow}
coefficients: residential_location.csv
```

`capacity` balances demand against supply:

- `balance: target` matches demand to supply shares (shadow pricing),
- `balance: shadow` treats supply as a ceiling,
- `balance: price` does the same and turns each balancing constant into a price
  change through the price coefficient, so a step can post the new prices.

`available:` keeps only the alternatives a chooser can take, in the same words as
the utility: `available: zone != chooser.home_zone`.

</details>

### Matching

`match:` pairs choosers with alternatives that choose them back: partners,
flatmates, a worker and a vacancy. Each alternative goes to one chooser at most,
and only if both sides accept the pair:

```yaml
model: partner_match
chooser: persons[seeking and female]
alternatives: persons[seeking and not female]
utility:
  - p.age_gap * abs(chooser.age - age)
available: household != chooser.household
match: {reply: [p.reply_age_gap * abs(chooser.age - age)], by: [region]}
coefficients: partner_match.csv
```

- `utility:` is the choosers' view of each alternative. `reply:` is the
  alternatives' view of each chooser, written the same way round: `chooser.x` is
  the one replying and bare names are the one it looks at. Without `reply:` both
  sides use `utility:`.
- `available:` must hold both ways for a pair to be possible.
- Each side adds a Gumbel error drawn for the pair, keyed by both keys, and the
  pairs are a stable matching: no chooser and alternative would both rather have
  each other than the partners they got. The choosers propose, so each gets the
  best partner a stable matching can give them; anyone left without an
  acceptable partner stays unmatched.
- `by:` splits the market into groups with the same values on both sides, so the
  pairs are worked out a group at a time.

The log holds one row per pair, keyed by the chooser, with the alternative's key
as the option, so `link: partner` on the step links each chooser to its match.
`prob` is the chooser's logit probability of that partner before the match. A
match runs in micro mode, on rows of weight 1.

A model that chooses from a table of alternatives, such as time-of-day options,
names it with `alternatives_from:` and reads its columns as `alt.x`.

## Attributes

`attributes:` gives each alternative its own values under shared names, so a term is
written once even when every alternative reads different data:

```yaml
alternatives: [car, bus, rail]
sets:
  transit: [bus, rail]
attributes:
  wait_weight: 2                     # every alternative
  car: {time: od.car_time, cost: od.car_cost}
  for alt in transit:
    time: od[alt].ivt + wait_weight * od[alt].wait
    cost: od[alt].fare
utilities:
  - p.b_time * time
  - p.b_cost * cost
```

- A name with an expression is the same for every alternative. A mapping under an
  alternative, or under `for alt in <set>`, gives those alternatives their own.
- Entries add up. Where two give the same name, an alternative's own entry wins over
  a set's, and a set's over a value given for every alternative. `choicegraph lint`
  lists each override of a set's value. Two sets giving one alternative the same
  name is an error.
- **An attribute an alternative does not have is 0 for it.** A term that comes to 0
  this way is left out of that alternative, so it needs no coefficient row there.
  `lint` notes an attribute that only one alternative has, as that is often a
  misspelt name, and `choicegraph spec show SPEC` prints the grid of alternatives by
  attributes, where a blank is such a gap.
- An attribute may read skims, chooser and zone columns, numbers and other
  attributes, in any order; not parameters.
- `utilities:` and `availability:` read any attribute. `filter:` and `shadow_price:`
  are worked out once per chooser, so they read only names given for every
  alternative.
- An attribute can't have the name of a `prepare:` column.

A model with `alternatives_from:` has one utility for every alternative, so its
`attributes:` is names and expressions only, which can read `dest.`, `od.` and `alt.`.

[`prepare:`](prepare.md) is for values that are one per chooser; `attributes:` for
values per chooser and alternative.

> **Planned for the grammar: `bands()` and `cut()`,
> aggregates over related rows such as `count(members, worker)`, and errors
> that name the alternative and line with a "did you mean" suggestion.
