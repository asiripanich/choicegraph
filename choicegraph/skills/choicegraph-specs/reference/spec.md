<!-- Copied from docs/models/spec.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Choice model specs

A choice model is one YAML file with its coefficients in a CSV beside it. This page
uses the tour mode model of the small test city, `tests/data/city`, which is shorter than the
MTC example's models (they are written the same way).

**Coming from ActivitySim:** one spec YAML replaces a model's settings YAML and its spec CSV. Each row of an
ActivitySim spec sheet becomes one term under `utilities:`, and the coefficient names in its cells become
rows of the coefficients CSV ([how the import converts them](https://cg.amarin.dev/stable/import-activitysim.html#how-a-spec-is-converted)).
An `availability:` rule replaces a -999 term.



For each chooser, `attributes:` gives each alternative its values, `availability:` drops the
alternatives the chooser cannot take, `utilities:` (with the coefficients CSV) adds up the terms
for the rest, `type:` and `nests:` turn utilities into probabilities, and the project's `method:`
draws the choice. The sections below take them in turn.

```yaml
# tour_mode.yaml, with its coefficients in tour_mode.csv
type: nested_logit
unit: tours
od: {orig: chooser.home_zone, dest: chooser.dest_zone, period: chooser.period}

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

**The file's name is the model's.** `tour_mode.yaml` holds the model `tour_mode`, and its coefficients are in
`tour_mode.csv` beside it, so a spec says neither. It has `model:` or `coefficients:` only where the name is another one,
such as a CSV that two models share.

| key | meaning |
|---|---|
| `unit` | the entity that chooses; every spec has it |
| `type` | `mnl` (when left out), `nested_logit` or an extension's own type such as `activitysim.joint` (see [group choices](https://cg.amarin.dev/stable/models/group-and-scheduling.html)) |
| `model` | the model's name, used in the choice log and by other models' logsums; the file's name when left out |
| `coefficients` | the CSV of parameter values, beside the spec; the one of the file's name when left out |
| `od` | which chooser columns hold the origin, destination and periods for skim lookups |
| `logsums` | the models whose logsums the utilities read, each by its spec file beside this one: `logsums: {tour_mode: tour_mode.yaml}`; one spec may serve under two names (`logsums: {mode_out: trip_mode.yaml, mode_back: trip_mode.yaml}`). It is worked out over every alternative, so that spec has no `sample:` |
| `logsum_via` | in a mode choice: the spec that draws the zone on the way (`od: {via: ...}`), such as a park and ride lot, for each row where another model reads this one's logsum ([park and ride](https://cg.amarin.dev/stable/extensions/activitysim/park-and-ride.html#let-destination-choice-see-the-lots)) |
| `files` | tables the model reads from files beside the spec, each read into its table before the run: `files: {tdd_alts: tour_departure_and_duration_alternatives.csv}`; models that read one table name the same file |
| `sample` | in a model with `alternatives_from:`, choose among a sample of alternatives: `sample: {size: 30}` ([below](#sampling-alternatives)) |
| `probabilities` | draw from a table of probabilities in place of `utilities:` (see below) |
| `labels` | what `choicegraph explain` and the Explain tab of the app call the parts of the utility ([below](#labels)) |
| `reasons` | whose reasons this model's choice log keeps, over `save: reasons:` in `project.yaml`: `all`, `none`, a percent such as `1%`, or `{households: [1001]}` (see [the choice log](https://cg.amarin.dev/stable/concepts/choice-log.html#whose-reasons-are-kept)) |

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
  a set's, and a set's over a value given for every alternative. `choicegraph check`
  lists each override of a set's value. Two sets giving one alternative the same
  name is an error.
- **An attribute an alternative does not have is 0 for it.** A term that comes to 0
  this way is left out of that alternative, so it needs no coefficient row there.
  `check` notes an attribute that only one alternative has, as that is often a
  misspelt name, and `choicegraph spec show SPEC` prints the grid of alternatives by
  attributes, where a blank is such a gap.
- **Give an attribute the data that differs, not a switch.** Where the formulas of several alternatives have one shape, give each its
  own `travel: od.CAR_TIME` or `travel: od.WALK_DIST`, and write the formula once: `places * exp(-travel / p.reach[alt])`.
- An attribute may read skims, chooser and zone columns, numbers and other
  attributes, in any order; not parameters.
- `utilities:` and `availability:` read any attribute. `filter:` and `shadow_pricing:`
  are worked out once per chooser, so they read only names given for every
  alternative.
- An attribute can't have the name of a `prepare:` column.

A model with `alternatives_from:` has one utility for every alternative, so its
`attributes:` is names and expressions only, which can read `dest.`, `od.` and `alt.`.

[`prepare:`](prepare.md) is for values that are one per chooser; `attributes:` for
values per chooser and alternative.

> **Planned for the grammar:** `bands()` and `cut()`. An attribute can't count related rows, `count(members, worker)`: make that a column in
> [`prepare:`](prepare.md#the-prepare-block).

## Utilities

`utilities:` is one list of terms, the same for every alternative. An alternative's
utility is the sum of the terms that enter it.

```yaml
utilities:
  - p.asc[alt]                        # a coefficient per alternative
  - p.b_time * time                   # one coefficient; time is an attribute
  - p.b_workers[alt] * hh.workers
  - p.b_income[hh.income_band, alt]
```

`p.name[alt]` reads each alternative's own coefficient from its column of the
[coefficients CSV](coefficients.md). **A blank cell leaves the term out of that
alternative.** With a coefficients file for car, bus and rail, the model joins like
this (`choicegraph spec show SPEC` prints this grid for any spec):

| term | car | bus | rail |
|---|---|---|---|
| `p.asc[alt]` | | -1.2 | -0.8 |
| `p.b_time * time` | -0.03 | -0.03 | -0.03 |
| `p.b_workers[alt] * hh.workers` | 0.4 | | |

- Car is the base alternative: its `asc` cell is blank.
- `b_workers` enters car only: the other cells are blank.
- Data that differs by alternative goes in [`attributes:`](#attributes), which also
  leave out a term that comes to 0.
- [Ways to read a coefficient](coefficients.md#ways-to-read-a-coefficient) shows each
  form (`p.b`, `p.b[alt]`, `p.b[purpose, income]` and more) with its CSV rows.

### Writing terms

| Do | Not |
|---|---|
| `- p.asc` and `- p.b * x` as two items | `- p.asc + p.b * x` (stops with the file and line) |
| a sum inside brackets or a function, in one item | a sum at the top of an item |
| a long term as one item, over several lines with `>-` | a long term split into items |
| `- -p.b_cost * od.toll` to subtract | |
| a block list of `- term` lines | `[...]`, where the brackets of `p.asc[alt]` break the list |
| `alt` as a parameter's last index | `alt` anywhere else: a test on which alternative it is, or a skim named by it, is an attribute |
| `availability:` for an alternative that can't be chosen | a coefficient of -999 |

- `utility:` in a choice among entities takes the same kind of list. A model with
  `alternatives_from:` has one utility for every row of its table, so it takes no `[alt]`.
- Shadow pricing is not a term. A destination model with a `shadow_pricing:` block gets
  each zone's price added to its utility when it runs.
- `availability:` conditions, `derived:` names and `prepare:` formulas are single
  expressions, not lists.
- No alternative may be named `alt`, `name`, `index`, `value` or `note`, which are CSV columns.

<details>
<summary>Why availability and not -999</summary>

A -999 term still computes the alternative's utilities and reads its skims, and a
chooser whose every alternative has one gets a choice silently, where availability
stops the run and says why. `choicegraph check` notes each used coefficient at or below
-999 so you can look at it; a calibrated value that low (a target share, say) is fine.

</details>

### When a chooser can't choose

| case | what happens | written to `<run folder>/` |
|---|---|---|
| no available alternative, or every one left has a utility of minus infinity | the run stops and lists the clauses and terms that left nothing | `no_alternative/<model>.parquet` |
| a blank (NaN) utility on an available alternative | the run stops and names the first blank term | `blank_utilities/<model>.parquet` |
| a blank value that decides an `availability:` rule | the run stops and names the clause and the column | `blank_availability/<model>.parquet` |
| a utility of plus infinity on an available alternative | the run stops and names the first infinite term | `infinite_utilities/<model>.parquet` |
| the spec says `allow_zero_probs: true` | choosers with no available alternative get no choice; the rest choose as before | |
| `skip_failed_households:` is set | the household is left out from then on, up to the limit | `outputs/skipped_households.parquet` |

<details>
<summary>The errors and skipped households in full</summary>

**No available alternative.** Each clause of the availability (the conditions joined by
`and`) is worked out on its own for the choosers that fail, and the error lists the
clauses that matter most, for example `tt.fits leaves 0 of 190; the other clauses
together leave 6`, with up to five chooser ids and their households. The file holds
every stranded chooser and clause (for a logsum or a sample worked out by a compiled
kernel or by large zones, those of the first 1,000 that fail).

A model that reads a logsum also stops when the logsum's own model has no available
alternative or a blank utility: `allow_zero_probs` and `skip_failed_households` do not
reach into it, and the error says so.

**Minus infinity.** `log(dest.size)` of a size of 0 is minus infinity, which closes that
zone to the chooser and leaves the others: it works like an availability clause. When it
closes every zone, the run stops as above and the error names the term. A shadow price
closes a zone with no supply the same way.

**Blank utilities.** A term that reads a column with no value for a chooser (a null, or
the log of a negative number) would otherwise become probability 0 and the first
alternative would be picked. So the error names the model, up to five chooser ids and
the first term that is blank for them, for example
`coef_access_to_workplaces * chooser.workplace_location_logsum reads persons.workplace_location_logsum, empty for 434`.
A blank term of an unavailable alternative is not an error. The file holds every blank
chooser and term. A division by 0 gives a utility of plus infinity, which has no
probability, and stops the run the same way.

Only a blank that reaches the utility as a number is found this way. A comparison with a blank is
false, and `!=` is true, also between two blanks, so `p.b * (chooser.wage < 12)` is 0 for a person
with no wage and the run goes on. Where a blank matters, give it a term of its own:
`p.b_no_wage * isnull(chooser.wage)`.

**Blank values in `availability:`.** A rule that needs a value the chooser (or the zone)
doesn't have can't say yes or no, so it stops the run. Say what a blank means and it
doesn't: `isnull(chooser.x) or chooser.x > 0`, or `chooser.has_x and chooser.x > 0`,
where the first half settles it. An empty link is not a blank in a comparison:
`chooser.workplace_zone_id > 0` is false for a person with no workplace. A blank in a
skim matrix is not looked for here; it does stop the run in a utility.

**`allow_zero_probs: true`** does what ActivitySim's does: a trip with no parking zone
within walking distance parks nowhere. Those choosers are left out of that model's
choice, and no link or column is set for them. Blank utilities still stop the run.

**`skip_failed_households:`** goes in `project.yaml`, or `--option
skip_failed_households=0.01%` for one run.

- Values: `none` (stop, the default), a number of households (`10`), or a share of the
  households by weight (`0.01%`). On a small test a share rounds to 0, so use a count.
- A household with a chooser that has no available alternative, or blank or infinite values, is
  left out of that step and of every table from then on (its persons, tours, trips and
  the rest).
- The file holds the household, the model and chooser, the clauses that left nothing,
  and a command that runs the household alone.
- A run that would skip more than the limit stops with the error above, checked after
  every chunk.
- Nothing is scaled up for the missing households. The run's last line and `run.json`
  say how many were skipped and their share by weight. A comparison of two scenarios should leave
  out the households either one skipped.
- The skipped households are not a random sample (they have tight schedules), so a share
  above a few hundredths of a percent says the spec needs fixing, not a bigger limit.

</details>

### Explain

Each term is worked out once where it is the same for every alternative, then multiplied
by each alternative's coefficient. Explain output names a term at each alternative as
`term @ alternative`, and each line traces to its CSV row:

- the choice log's reasons, by coefficient: `b_workers[alt] @ two`
- `BoundModel.explain` by whole term: `b_workers[alt] * hh.workers @ two`

### Labels

`choicegraph explain` and the [Explain tab](https://cg.amarin.dev/stable/ui-results.html#explain) name a part of the utility by its coefficient, such as `coef_ivt`. `labels:`
gives it plain words:

```yaml
labels:
  parking: [daily_parking_cost]                    # a column
  fare: [FAR]                                      # a skim, or the end of its name: WLK_LRF_WLK_FAR
  cars owned: [ASC_no_auto, ASC_auto_deficient]    # coefficients
  travel time: [coef_ivt]                          # what is left of coef_ivt
```

A label takes every part that reads one of its names: a coefficient, an attribute, a column, a constant or a skim. Where
one term adds up several things, as a generalised cost adds time, fare and parking, each of them finds its own label, so
`explain` can tell parking from time although both share `coef_ivt`. The first label that fits wins, so put the
special ones first. They are also the names that
`explain --what-if parking=2` takes. Labels are read only by these two: they change no utility and cost a run nothing.
`choicegraph check` notes a name that no term reads.

## Names in expressions

| name | reads |
|---|---|
| `p.name`, `p.name[hh.income_group, alt]` | a parameter from the coefficients CSV, indexed by data (a row per key) and by alternative (a column each) |
| `chooser.x` | a column of the chooser |
| `hh.x`, `person.x` | a column of a linked entity, by the short name its entity declares with `as:` |
| `dest.x` | a column of the destination zone |
| `via.x` | a column of the zone on the way, that `via:` in the `od` block names, such as a park and ride lot |
| `alt.x` | a column of the alternatives table, in a model with `alternatives_from:` |
| `od.x`, `do.x` | a skim on the outbound or return leg (below) |
| `od[alt].x` | the skim `<alt>_x`, or `<prefix>_x` with a [skim set](#skim-sets), inside `for alt in <set>` |
| `x` | the attribute `x` of the alternative (see [attributes](#attributes)) |
| `logsum.tour_mode` | another model's logsum, from the spec named under `logsums:`; in a model with `alternatives_from:` it is worked out for each alternative, with that alternative as the other model's `od` destination |
| `p.name[purpose]` | a parameter indexed by the data a [key](#keys) names |
| `c.name`, `c.name[chooser.area]`, `c.name[alt]` | a named constant of `constants.yaml`: a number, or a table of numbers by code or by alternative (see [constants](https://cg.amarin.dev/stable/models/inputs.html#constants)). One that is a list is read after `in` and `not in` |

Functions: `log`, `exp`, `log1p`, `isnull` (a missing value), `sin`, `cos`, `abs`, `sqrt`, `min`, `max`,
`clip`, `where` and `boxcox`; `min` and `max` take any number of values. Of a text code, `left(x, 2)` is the
first two letters and `to_number(x)` the number it is (missing when it is none). Both are missing for an empty
cell. A compiled kernel reads neither, so make them columns in `prepare:` or `derived:`. The same functions work in entity
expressions (`prepare:`, filters, derived attributes) and in the compiled kernels; they
are one table, `choicegraph/expressions.py`, and a test runs each through every evaluator.
Arithmetic is `+ - * / ** // %`. Use `and`, `or` and `not` for conditions; a comparison such as
`hh.cars == 1` counts as 1 or 0 in a utility. So does a column of true and false in arithmetic,
in `min`, `max`, `clip` and `abs`, and beside a number: `person.worker + person.student - person.retired`
goes from -1 to 2. `x in [6, 7, 8]` and `x not in [...]`
test a list of values: `p.b_child * (person.ptype in [6, 7, 8])`. A [list with a name](https://cg.amarin.dev/stable/models/inputs.html#lists), from
`constants.yaml`, is written the same way: `person.ptype in c.child_types`.

## `for alt in`

`for alt in <set>:` writes one availability condition, or one block of attributes, for
every alternative in a set. Inside it, `alt` stands for each alternative's name, so
`od[alt].TOTIVT` reads that alternative's own skim.

A mode choice with two walk to transit modes, local bus and light rail, on MTC's skims:

```yaml
alternatives: [DRIVEALONE, WALK_LOC, WALK_LRF]
sets:
  walk_transit: [WALK_LOC, WALK_LRF]
skim_sets:                       # which skims each one reads (see below)
  WALK_LOC: WLK_LOC_WLK
  WALK_LRF: WLK_LRF_WLK
availability:
  for alt in walk_transit: od[alt].TOTIVT > 0 and do[alt].TOTIVT > 0
attributes:
  DRIVEALONE: {ivt: od.SOV_TIME + do.SOV_TIME}
  for alt in walk_transit:
    ivt: od[alt].TOTIVT + do[alt].TOTIVT
    wait: od[alt].IWAIT + do[alt].IWAIT
utilities:
  - p.asc[alt]
  - p.b_ivt * ivt
  - p.b_wait * wait
```

The two `for alt in` entries expand to one line for each alternative in the set:

| alternative | available when | `ivt` | `wait` |
|---|---|---|---|
| `DRIVEALONE` | always | `od.SOV_TIME + do.SOV_TIME` | (none: the term is left out) |
| `WALK_LOC` | `od.WLK_LOC_WLK_TOTIVT > 0 and do.WLK_LOC_WLK_TOTIVT > 0` | `od.WLK_LOC_WLK_TOTIVT + do.WLK_LOC_WLK_TOTIVT` | `od.WLK_LOC_WLK_IWAIT + do.WLK_LOC_WLK_IWAIT` |
| `WALK_LRF` | `od.WLK_LRF_WLK_TOTIVT > 0 and do.WLK_LRF_WLK_TOTIVT > 0` | `od.WLK_LRF_WLK_TOTIVT + do.WLK_LRF_WLK_TOTIVT` | `od.WLK_LRF_WLK_IWAIT + do.WLK_LRF_WLK_IWAIT` |

Adding drive to transit means adding `DRIVE_LOC` to the set and its skims to
`skim_sets:`; the availability and attributes stay as they are. `choicegraph spec show
SPEC` prints the attribute columns of this table for any spec.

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
[`choicegraph check`](https://cg.amarin.dev/stable/cli.html) checks the names against the skim stores.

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
legs are all fixed needs no `period` in its `od` block, and `check` reports a period the store lacks.

`od_back` and `do_out` cover tolls charged in one direction only. `dp` computes utilities for the
second leg of a detour in stop location choice. The four via legs go through a zone
on the way, such as a park and ride lot: `via:` in the `od` block is a chooser column
(the tour's lot, in tour mode choice), or `alt` when each alternative zone is the via
zone (choosing the lot). The zone's own columns are `via.X`, blank for a chooser without one. With `via: alt` they are
`alt.X`, and with `dest:` in the `od` block too, `od.`, `do.` and `dest.X` read the chooser's own trip. A matrix stored
without a period serves every period. See [the skim store](https://cg.amarin.dev/stable/skims.html) for how skims are stored.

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
  scales and `shadow_pricing:`, and nowhere else.
- So `p.b[dest.area_type]` is refused in a destination model: the zone is what the chooser
  picks. Write a term per value: `p.b_cbd * (dest.area_type == 'cbd')`.
- With `values:`, the list of every value the data takes, `choicegraph check` checks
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
coefficients CSV (`mu,auto,0.72`). `root:` changes nothing; when given, `check` checks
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
give the same probabilities. `choicegraph check` refuses a scale outside (0, 1] or above
its parent's. A scale has one value; it cannot vary by segment.

## Willingness-to-pay space

Utilities stay linear in parameters, even when written in willingness-to-pay space.
`p.b_cost * (cost + p.wtp * time)` is read as `b_cost x cost + (b_cost x wtp) x
time`, so explain, the design matrix and the compiled kernel all keep working.
Parameters inside a data transform, such as `boxcox(od.dist, p.lambda_walk)`, are
fixed when the model is bound to data.

## What a dollar is worth

`benefits:` says how much utility one dollar and one minute are to a chooser, and names skims that `check` checks it with. One
model of a project may have it, the mode choice of trips, and `choicegraph compare NAME --benefits` then says who gains from a
scenario ([how to write it](https://cg.amarin.dev/stable/who-gains.html#say-what-a-dollar-is-worth)).

```yaml
benefits:
  money: -p.cost
  minutes: -p.time
  check: {money: {TOLL: 0.01}, minutes: {CAR_TIME: 1}}
```

## Sampling alternatives

With many zones, computing a mode logsum for every zone and every chooser is the slow
part of a destination model. `sample:` has each chooser draw a few zones from a simpler
model and choose among those, as ActivitySim does. The simpler model is this one without
its logsums, so there is nothing more to write.

![Each chooser draws a few zones from a cheap model, then chooses among those](https://cg.amarin.dev/stable/_images/sampling.svg)

```yaml
# work_location.yaml
unit: persons
alternatives_from: zones
logsums: {tour_mode: tour_mode.yaml}
sample: {size: 30}
utilities:
  - p.dist * od.DIST                       # draws the 30 zones
  - p.mode_logsum * logsum.tour_mode       # is added to choose among them
```

| `sample:` key | what it does |
|---|---|
| `size` | Draws a chooser makes. Never more than there are alternatives. |
| `leave_out` | More terms that the draws do without: each term that reads one of these coefficients. They still count in the choice among the drawn alternatives. `leave_out: [calib_*]` keeps the constants of a calibration, which `*` finds by their name, out of the draws. |
| `spec` | Another spec to draw with, `spec: work_location_sample.yaml`, where the draws need terms of their own. Same choosers and alternatives, reads the columns this model's `prepare:` makes, has no `prepare:` or `sample:` of its own, and can share this model's coefficients file. |
| `cap_at_available: true` | No more draws than the alternatives the sample model makes available, as ActivitySim does: a student with two high schools draws twice, whatever `size` says. Few draws can then differ from a choice among every alternative, so use it to match ActivitySim. |
| `correction: false` | Leaves out the correction for sampling. The sample model's preferences then count twice, so use it only to match an ActivitySim spec that has no such row. |
| `method` | `replacement` or `poisson` (below). Left out, a micro model step in a project with `method: eet` takes `poisson`, and every other step `replacement`. |

**Check that the draws go as far as people do.** Where the logsum holds most of what distance costs, a model without it draws zones far away, and a few draws
hold too few near ones. Brisbane's workers then travel 21.3 km to work, and 19.0 when they choose among every zone. Its `spec:` puts a price on each km in place of the
logsum, and 30 draws give 18.8. Compare with a run without `sample:` on a few thousand choosers.

The draws come from the model's own random stream, so they depend only on the chooser.

### Two ways to draw

| | `replacement` | `poisson` |
|---|---|---|
| How a zone gets in | `size` draws with replacement | each zone on its own draw, with chance `q = 1 - (1 - prob) ** draws` |
| Correction added to its utility | `min(log(pick_count / prob), 60)` | `-log(q)` |
| A scenario changes other zones | the whole sample reshuffles | the zone stays in or out, so differences stay with what the scenario changed |
| Sampled logsum | about `log(draws)` above the logsum over every zone, as ActivitySim's (MTC workplace: 3.2 too high) | estimates the logsum over every zone (MTC workplace: within 0.02) |
| Sample model is the model itself | exact | a little off: up to 1.5 points on a zone's share (4 draws, 8 zones), under 0.1 point on aggregate shares (30 draws, 300 zones) |

- `prob` is the zone's probability in the sample model, `pick_count` how often it was
  drawn, and `draws` is `size` or fewer as `cap_at_available` says.
- When the sample model differs from the model, as it usually does, neither method is
  consistently closer to a choice among every zone.
- A Poisson sample that comes up empty takes the zones the sample model likes best, as
  many as the chooser would have drawn. With 30 draws that all but never happens.
- **Switching method moves a sampled logsum.** A model downstream that reads it with a
  coefficient fitted to one scale shifts too. Check those models before switching a
  project to `method: eet`, or keep `method: replacement` on that spec.
- The origin and destination kind (`activitysim.od`) always draws with replacement and
  refuses `method: poisson`.

<details>
<summary>How sampling stays fast and small</summary>

**Like choosers share one computation.** The sample model computes utilities once for
choosers with the same value of every chooser column it reads, such as the home zone
and the income segment. A sample model that reads a column almost every chooser has
their own value of (a distance to work, an income in dollars) computes utilities for
almost every chooser, which is as slow as before. A run in chunks keeps up to 128 MB of
these rows from one chunk to the next, so a group is computed once in the run.

**The logsums come from a compiled kernel.** choicegraph writes one function for the
logsum model from its spec, and Numba compiles it. It reads each skim once per chooser
and zone and computes utilities in the same order as the NumPy engine, so the logsums
match.

- Speed: about 0.7 microseconds a pair on one core on the full MTC region, where NumPy took about 6.
- Compiled once on a machine (about 10 s for a 21-mode nested logit) and kept in
  `~/.cache/choicegraph`, or the folder `CHOICEGRAPH_CACHE` names, for the user alone
  (see [compiled kernels](https://cg.amarin.dev/stable/performance.html#compiled-kernels)).
- Computed with NumPy instead: a logsum model with `alternatives_from:` or `logsums:`
  of its own, the leg to the primary destination (`dp.`),
  [two zone levels](https://cg.amarin.dev/stable/two-zone.html), or fewer than 4,096 pairs.
- To check: each model step's row in `steps.csv` has `engine` (`kernel`, `numpy` or
  `mixed`) and, when a kernel was refused, `kernel_note` with the reason.
  `choicegraph check` lists the models with no plan, and `--option kernels=require`
  turns a refusal into an error.

**The sample model is a kernel too**, when its utilities read no sub-model's logsum and
no timetable (a run with those computes the sample model in the utility kernel
instead). For each group of like choosers it computes the utilities over every zone,
their softmax and each chooser's draws in one pass, and keeps only the zones drawn. So
nothing of size choosers by zones is held, only a few arrays of one chooser's zones per
core. Each draw is the engine's own, so the sample is the one NumPy would draw.
This holds for draws with replacement and for a Poisson sample, with shadow prices or without.

- A size term or availability rule that reads only the chooser's segment and the zone
  (`log(1 + p.size_X[purpose] * dest.X + ...)`) is computed once per segment and zone,
  not per chooser.
- A skim from each zone to the chooser's own (`dp.DIST`) is read along a row of a
  transposed copy of the matrix, kept next to it as `transposed/<digest>/<NAME>__<PERIOD>.npy`
  and shared by every scenario on the store through the page cache.
- A model with shadow prices, or one that samples by `method: poisson`, computes its
  sample model the same way.

To see the utilities and probabilities of every zone, not only of the zones drawn, call the model:
[`cg.model(NAME).probabilities(keys=[...])`](https://cg.amarin.dev/stable/models/call.html#destination-models).

</details>

## Probability tables

Some models are tables of observed shares, not logits: the purpose of a stop by tour
purpose, direction and person type, say. `probabilities:` takes the place of
`utilities:` and `coefficients:`:

```yaml
# trip_purpose.yaml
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

## Choosing among entities

When the alternatives are rows of a table, such as zones, the model names the table
with `alternatives_from:` and has one utility for every row. ActivitySim's workplace
location on MTC, with most of its terms left out and its availability shortened:

```yaml
# workplace_location.yaml, with its coefficients in workplace_location.csv
unit: persons
filter: chooser.is_worker
alternatives_from: zones
od: {orig: chooser.home_zone_id, period: MD}
logsums: {tour_mode_choice: tour_mode_choice.yaml}
sample: {size: 30, cap_at_available: true}
shadow_pricing:
  segment: chooser.income_segment
  supply: dest.TOTEMP * 0.9

utilities:
  - p.dist_0_1 * clip(od.DIST, 0, 1)
  - p.dist_5_15 * clip(od.DIST - 5, 0, 10)
  - p.mode_logsum * logsum.tour_mode_choice
availability: dest.TOTEMP > 0
```

- `dest.x` is a column of the zone being looked at, `od.x` a skim from the worker's
  home to it, and `logsum.tour_mode_choice` the mode choice logsum to it.
- `utilities:` is the same list for every zone, and `availability:` one condition for them all, so the
  spec has no `alternatives:`.
- `sample:` has each worker choose among 30 zones drawn without the logsum
  ([Sampling alternatives](#sampling-alternatives)).
- `shadow_pricing:` balances the workers each zone gets against its jobs
  ([shadow pricing](shadow-pricing.md)); the income segments share the jobs. It says what each zone
  supplies, how to balance it (`balance: match`, the default, gives each zone its
  share of the workers; `balance: ceiling` treats the supply as a cap) and, with `method:`,
  how to find the prices: `simulation` or another of ActivitySim's methods in its location
  models, or the core's `expected`. With no `method:` the model has no shadow prices.

The coefficients are in a CSV beside the spec, as for any other model. The model has one
utility for every zone, so the CSV has one `value` column and no alternative columns:

```csv
name,index,value
dist_0_1,,-0.8428
dist_5_15,,-0.1285
mode_logsum,,0.3
```

Values are never written in the spec itself (there is no `parameters:` key), and a
utility that uses `p.` names without a CSV is an error.

<details>
<summary>Choosers and alternatives from any entity</summary>

A model can also name its chooser and its alternatives as entities with filters:

```yaml
# residential_location.yaml, with its coefficients in residential_location.csv
chooser: households[moving]
alternatives: zones[vacant_dwellings > 0]
utility:
  - p.access * travel.logsum(zone, purpose=work)
  - p.size   * log(dwellings)
```

A filter reads the columns of its table and, through links, those of others (`households[home_zone.is_cbd == 1]`). A count
or a sum of other rows is a [derived column](https://cg.amarin.dev/stable/concepts/entities.html#links-to-many-rows) first.

Such a model takes a `shadow_pricing:` block too
([shadow pricing](shadow-pricing.md#choices-among-other-entities)).

`available:` keeps only the alternatives a chooser can take, in the same words as
the utility: `available: zone != chooser.home_zone`.

</details>

A model that chooses from a table of alternatives, such as time-of-day options,
names it with `alternatives_from:` and reads its columns as `alt.x`.
