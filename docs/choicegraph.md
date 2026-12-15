# choicegraph: reference prototype

A small, working sketch of the layered discrete choice API proposed for the STM
refactor. It exists to test the API design, not to run the STM.

Stack: Polars for tables, NumPy for the reference engine, Numba for the
compiled destination x mode kernel, dense (memory-mappable) arrays for skims.
No pandas.

```
choicegraph/
  spec.py      model specification layer: YAML spec -> one immutable IR
               (p. parameters, indexes, templates, attributes)
  data.py      data layer (Polars): schemas with dtype checks, derived variables
               as Polars expressions, ID-column lookups, memory-mapped skims
  engine.py    NumPy reference engine: compile, bind, utilities, probabilities,
               logsums, simulate (Monte Carlo or explicit error terms), enumerate,
               explain, design_matrix, and branch / expected / aggregate for
               fractional runs
  fused.py     Numba kernel: destination x mode straight into OD matrices, with
               utility terms sorted into od / segment / mixed
  logsum_plan.py   a model's logsum as a plan a backend can compile: every value sorted
               into per chooser, per zone, skim cell or pair, and the arrays a kernel reads
  logsum_numba.py  the plan as a Numba kernel: generated source, compiled once and kept
               in the cache folder; scores a location model's logsums pair by pair
  shadow.py    shadow price table (segment x zone), update rule, Parquet I/O
  rng.py       keyed random streams: draw = f(seed, step, agent id, index);
               pick / pick_counts turn draws into choices (inverse CDF)
  _pick.py     Numba kernel for large pick / pick_counts: one binary search per draw
  pipeline.py  orchestration: steps return result tables, contexts are replaced,
               checkpoints written as Parquet; the shadow price loop and the
               appraisal treatments for destination steps
examples/
  specs/*.yaml, coefficients/*.csv   tour mode, work destination, car ownership,
                                     tour frequency; work_destination_sp.yaml adds
                                     a shadow_price block (jobs by income group)
  specs/tour_mode_wtp.yaml           7 modes: WTP space, constants by income
                                     group, a PT template, Box-Cox walk
  specs/user_draft*.yaml             the draft as received, and with the fixes
                                     that make it load
  toy_data.py                        synthetic data: individuals (build_context)
                                     or weighted segments (build_fractional_context)
  run_example.py                     end to end, micro-simulation
  run_fractional.py                  fractional chain checked against 10 micro runs
  run_shadow_pricing.py              shadow pricing, then a project run under each
                                     appraisal treatment
  bench_fused.py                     NumPy path vs Numba kernel at growing zone counts
  inspect_spec.py                    what the parser made of a spec
tests/                               tests: api, data, fractional, fused,
                                     shadow, spec
```

Run:

```
uv sync
uv run pytest
cd examples
uv run python run_example.py
uv run python run_fractional.py
uv run python run_shadow_pricing.py
uv run python bench_fused.py 8 50 100 150 400 1000
NUMPY_MAX_ZONES=100 uv run python bench_fused.py wtp 8 50 100 400 1000
uv run python inspect_spec.py specs/user_draft.yaml
```

The first kernel call compiles it (a few seconds); the result is cached on disk.

## Specs

A spec lists its alternatives and one list of terms under `utilities:`, the same
for every alternative. Parameters carry a `p.` prefix and can be indexed by data and
by alternative: `p.asc[person.income_group, alt]`. `[alt]` reads a column per
alternative of the coefficients file, and a blank cell leaves the term out of that
alternative. Data that differs by alternative goes under `attributes:` (data only),
under `for alt in <set>` for a set, where `od[alt].fare` means the skim
`<alt>_fare`. Functions include `clamp` and `boxcox`.

The parser rewrites every utility as a sum of
`effective coefficient x data expression`. An effective coefficient is an
expression of parameters, so willingness-to-pay space
`p.b_cost * (cost + p.wtp * time)` becomes `b_cost x cost + (b_cost*wtp) x time`.
Parameters inside a data transform (`boxcox(od.dist, p.lambda_walk)`) are fixed
when the model is bound. Utilities stay linear in effective coefficients, so
tracing, the design matrix and the compiled kernel all keep working.

The coefficients file has columns `name, index, value` and one per alternative; a
row fills `value` or alternative columns. index joins one value per data key with `/`
(`low/work`); `*` matches anything in its position, `a|b` lists values, a lone `*`
matches any index, and the most specific row wins.

## Data layer

Tables are Polars DataFrames with an explicit ID column per table
(`DataContext.ids`); relations look rows up by ID, not by position.
Derived variables are Polars expressions, and their inputs are read from the
expression itself:

```python
derived("households", "income_k", (pl.col("income") / 1000).clip(10, 250))
```

Skims stay dense arrays. `Skims.save(folder)` writes one `.npy` per matrix and
`Skims.open(folder)` memory-maps them read-only.

## Return legs

Tour models need both legs of the tour. `od.X` is looked up at
(orig, dest, period); `do.X` at (dest, orig, back_period), with
`back_period` set in the spec's `od` block:

```yaml
od: {orig: chooser.origin, dest: chooser.destination,
     period: chooser.out_period, back_period: chooser.in_period}
```

`do[alt].X` works in set templates like `od[alt].X`. In destination
models (`alternatives_from`) every leg is read with each alternative zone
as the destination. The fused kernel refuses `do.`.
The earlier names `skim.` and `skim_back.` are rejected with an error
that names `od.` or `do.`.

Two more legs cover tolls that are charged in one direction only, as in
ActivitySim's MTC bridge tolls:

| namespace | from | to | period |
|---|---|---|---|
| `od.X` | orig | dest | period |
| `do.X` | dest | orig | back_period |
| `od_back.X` | orig | dest | back_period |
| `do_out.X` | dest | orig | period |
| `dp.X` | dest (each candidate in a destination model) | od `primary` | period |

`dp.` is the second leg of a detour: trip destination choice in ActivitySim
scores each candidate stop by the trip origin -> stop (`od.`) plus stop ->
primary destination of the tour leg (`dp.`); set `primary:` in the `od` block.

`ov.` `vd.` `dv.` `vo.` are the legs through `via:` in the `od` block (orig -> via
and via -> dest at the period, dest -> via and via -> orig at back_period), for a
park and ride lot. `via: alt` makes each alternative zone the via zone; see
[the spec reference](models/spec.md).

`allow_stranded: true` on a compiled model keeps choosers with no available
alternative (logsum -inf, all probabilities 0) instead of raising, for models
where ActivitySim lets such rows fail and handles them afterwards (trip
destination). Parameters indexed by several keys (thousands of rows, e.g.
probability tables) are now looked up by exact match first and memoised.

## Alternatives table columns

In a model with `alternatives_from: <table>`, `alt.X` reads column X of that
table for every alternative (one row per alternative). For zones this is the
same as `dest.X`; it also works for non-zone tables, such as tour frequency
or time-of-day alternatives. Format-2 specs (`utilities:` with `p.`) now accept
`alternatives_from` too.

A spec can also build its own alternatives table, so time-of-day and similar
choices need no Python to make one:

```yaml
alternatives: [tdd]
alternatives_from:
  grid: {start: 5..23, end: start..23}   # every (start, end) with end >= start
  columns: {duration: end - start}
```

Each grid entry is a list of values or a range `a..b` (both ends included) whose
ends are numbers or earlier grid columns. Rows come in grid order, first column
slowest, numbered from 0 in an id column named after the template alternative
(`tdd` here). The example gives ActivitySim's 190 MTC departure-duration
alternatives in the same order. `columns:` adds columns as expressions over the
grid columns.

## Fractional runs

- `branch(weight, into, values)` splits each row into one row per alternative,
  weight x probability, with the outcome in a new column for later models.
- `expected(values)` gives an expected value per row (e.g. tours per person).
- `aggregate(weight, by)` sums weight x probability by keys.
- `fused.compile_fused(dest, mode).run(ctx, weight)` does destination x mode in
  one compiled pass straight into OD matrices.

A relation set to `"chooser"` means the attributes sit on the row itself, so
`hh.cars` reads a households table in micro-simulation and the segment row in
a fractional run. Specs do not change.

## Shadow pricing

A destination spec (`alternatives_from`) can carry a `shadow_price` block:

```yaml
shadow_price:
  target: dest.jobs          # a formula over the zone's columns (dest.), which may
                             # read the chooser's segment and p. coefficients
  segment: hh.income_group   # optional; one price per zone and segment
```

- **Engine.** The price `shadow_price[zone, segment]` is added to each
  destination utility as its own named term, so `explain` shows it on its own
  row. `bind(ctx, shadow=prices)` takes a `ShadowPrices` table;
  `attractions(weight, by)` sums weight x probability by zone.
- **Data.** `DataContext.shadow_targets` scales the target column to the
  modelled total of each segment. Zones with a zero target get a price of
  minus infinity, so they are unavailable.
- **Loop.** `solve_shadow_prices(model, ctx, weight)` repeats
  `sp += damping * ln(T / A)` until the largest relative error over zones with
  a target is under 0.5% (`tol`), and can `save` the prices to Parquet.
  `start=` warm-starts from earlier prices. `result.report()` lists target,
  modelled attractions, price and error per segment and zone.
- **Two passes in the kernel.** Mode logsums do not change between iterations,
  so with `kernel=compile_fused(dest, mode)` the loop runs the kernel once and
  stores each row's destination utilities without prices (rows x zones;
  `dtype=np.float32` halves the memory). Each iteration is then a compiled
  softmax and sum. `kernel.run(ctx, weight, shadow=prices)` builds OD matrices
  with the prices added inside the kernel.
- **Appraisal switches.**
  1. Count the price in logsums: `result.logsums(shadow=True)`.
  2. Strip it: `result.logsums(shadow=False)` (zero-target zones stay out).
  3. Freeze base prices in a project run:
     `run_destination(..., base=base, treatment="freeze_prices")`, or
     `apply_shadow_prices(model, ctx, prices)`. Prices stay as they were and
     `report()` shows the target misses.
  4. Freeze base locations: `treatment="freeze_locations"` reuses the base
     run's destination rows, so only later models see the project.

  `treatment="solve"` (the default) re-solves, warm-started from the base.

In the example project (in-vehicle times to zone 105 halved), re-solving keeps
zone 105 within 0.5% of its target; frozen prices let it overshoot by about 9%.

### Capacity for any chooser

`choicegraph.core.capacity.balance` is the same idea for any chooser and any
alternatives (households and dwellings, firms and floorspace), given a
chooser-by-alternative utility matrix, each chooser's demand and each
alternative's supply. `balance: target` is shadow pricing as
before (demand matches supply shares, `c += ln(T/A)`). `balance: shadow` treats
supply as a ceiling (constants stay at or below 0). `balance: price` does the same
and converts each constant into a price rise through the price coefficient, so a
step can post next year's rents.

## Kernel limits

The kernel refuses (FusedSpecError) mixed terms that are not a product of an
od factor and a segment factor, zone-level transforms whose parameter varies
by chooser, availability conditions that mix the two,
nests deeper than one level, destination availability, and logsum terms other
than `coef * logsum.<mode model>`. Those models use the NumPy path.

## Specs are YAML only

Specs are written in YAML only (decided 2026-12-12). The Python spec builder was
removed: on ActivitySim's full MTC tour mode model a Python front end gave
the same compiled model as the YAML, but the YAML read more directly for people who
don't write Python. Python stays for steps, not for specs.

There is one YAML layout (decided 2026-12-12). The original layout, with bare
coefficient names, a mapping of alternatives with `utility:` and `segment_by:`,
was retired; a parameter that varies by segment is written `p.b_ivt[chooser.purpose]`.

Not in the prototype:
estimation export for models with parameters inside data
transforms, JAX backend, sampling of alternatives, explicit error
terms for nested logit, logsums by car level, OMX/Zarr readers, multiprocess runs.

## The general core

`choicegraph.core` puts travel, land use and demography on one data model.
Each package declares the entities and links it uses; the world holds them all,
dated.

**Entities** are declared per package in `entities.yaml` with a key, attributes,
derived attributes (an expression, or a link path such as
`person.household.home_zone`) and an optional weight. Packages that declare the
same entity must agree on its key; their attributes are merged. Every row has a
weight (1 when not declared), so a micro population and STM segments are the
same table.

A derived attribute can read a skim with `skim('NAME', 'PERIOD', origin, destination)`,
where origin and destination are columns or link paths:

```yaml
derived:
  distance_to_school: skim('DIST', 'MD', household.home_zone, school_zone)
  roundtrip_auto_time_to_school: skim('SOV_TIME', 'MD', household.home_zone, school_zone) + skim('SOV_TIME', 'MD', school_zone, household.home_zone)
```

A row with no origin or destination (null or negative) gets null. The skim name and
period are written out, so `choicegraph graph` draws which skims each table reads and
no Python needs to name a skim (ActivitySim's annotate steps become YAML).

A derived attribute can also sum up related rows with `count`, `sum`, `any` or `mean`.
The rows are a link to many rows from this entity, or the `back:` name of a link that
points at it. Two links into one table need different `back:` names (`members`,
`vehicles`):

```yaml
entities:
  persons:
    links: {household: {to: households, back: members}}
  tours:
    links: {participants: {to: persons, many: true}}
  households:
    derived:
      n_workers: count(members, worker)          # persons whose household is this one
      has_child: any(members, age < 18)
  tours:
    derived:
      n_participants: count(participants)
      mean_age: mean(participants, age)
```

The expression inside reads the related rows' columns and link paths. With no
related rows, `count` and `sum` give 0, `any` gives false and `mean` gives null.
Lint checks the rows name and the columns read inside. Aggregates over the same rows are worked
out together, so forty counts of a household's members join and group the persons once.

Derived columns are worked out one at a time, so the two tables can lean on each
other: households can count persons by a person column while persons read
`household.n_workers`. Only a column that ends up reading itself is an error.

**Links** (`to`, `dated`, `many`, `back`) join entities: a person's `household`, a
household's `home_zone`, a firm's `building`. Each is declared under the entity that
holds it (`persons: {links: {household: {to: households}}}`), and its name only has
to be unique within that entity, so persons and vehicles can each have a
`household`. In Python a link is called by entity and name, `persons.household`.
A link with one target per source reads as a column in a snapshot.

Name a link after the thing it points to, not a verb, so a path reads as plain
English: `tour.person.household.cars`. When two links from one entity point at the
same table, the name says the role (`home_zone`, `work_zone`). A link to many rows
takes a plural (`participants`). A link's name must not clash with an attribute of
its entity, because it reads as a column there.

**Time is a column.** Entity rows and links are versions valid from one year to
another. `world.snapshot(2031)` is the world as of 2031; a move closes one link
and opens another, a rent rise adds a version of the building row. Only changed
rows are stored, so a 15-year run stays close to the size of one year: after
2026–2040 in `examples/urban` the world for 3,000 households and 2,000 firms
takes 2.7 MB, most of it the yearly work tours.

**The choice log** has one row per choice (micro) or per chooser and option
(fractional): run, year, model, chooser, key, option, prob, logsum, weight, margin. A
reasons table holds, per chosen option and term, the term's value at the chosen
option minus its probability-weighted mean. Outputs such as tour mode are views:
`log.view("tour_mode", year=2031)`. `log.where(model=..., year=..., chosen_zone=412)
.explain()` reads the chosen building's zone from the world as of that year and
gives a line such as "18 firms chose zone 412; top reasons: access +1.5, rent -1.1".

**Projects.** A project folder holds `project.yaml` (packages, base year, seed,
the function that builds base-year data, and the run order) and one folder per
package. `choicegraph.open(folder)` loads it; `simulate()` runs the base-year
packages, then each year's packages in order; `save()` and `choicegraph.load()`
keep a run for later queries. `examples/urban` is a synthetic city with three
packages: demography (survival, births, starting work, moving home and choosing
a zone against vacant dwellings), land use (firms deciding to move and choosing
a building, with rents balancing floorspace) and travel (work tours, tour mode
choice and accessibility published as `travel.logsum` by zone and purpose, which
the other two read). It runs 2026–2040 in about 2 seconds
(`python examples/urban/run_examples.py`). Travel alone runs micro or fractional
(`segment_size=50` makes weighted household rows, as STM segments).

**Steps.** A package runs its steps in order. A model step logs its choices; `as:`
makes the choice a column for the rest of the year (stored in the world when the
chooser's entity declares the column, so derived columns such as
`count(members, cdap_activity == 'H')` can read it), `link:` moves the chooser to
the chosen entity, `then:` calls a Python hook. Python steps get the year's
tables and can attach columns for that year, update the world and publish
measures (such as `travel.logsum` by zone and purpose) for other packages.

**Entity choice grammar.** Choosing among entities is written with the chooser
and the alternatives, their filters and capacity:

```yaml
model: firm_location
chooser: firms[relocating]
alternatives: buildings[vacant_floorspace > 0]
utility:
  - p.access * travel.logsum(zone, purpose=work)
  - p.rent   * price
capacity: {supply: vacant_floorspace, demand: space_need, balance: price}
parameters: {access: 0.8, rent: -0.006}
```

It compiles to the same IR and engine as destination choice.

**Lint and graph** read the project without data: declarations, model specs,
chooser and alternative attributes, links named by `link:`, measures read and
published, and python steps (read with `ast`, not run).
`choicegraph graph` draws entities, links (dashed when dated), models with their
choosers and alternatives, python steps, published measures and skims, in package
lanes in run order. The SVG layout is built in, so it needs no Graphviz or
network; `--format dot` and Mermaid are there for other tools.

## Scheduling: timetables

Scheduling models pick a start-end alternative per tour from an alternatives
table (`alternatives_from: tdd_alts`). `choicegraph.timetable.Timetable` keeps one
window per owner (person, joint tour, parent tour) with ActivitySim's period
states and exposes chooser x alternative features to specs under a namespace
registered in `DataContext.timetables`, for example `tt.fits` (use it as the
availability), `tt.adjacent_before`, `tt.adjacent_after`, `tt.ends_at_start`,
`tt.begins_at_end`, `tt.remaining` and `tt.longest_free`. `schedule_rounds(...)` chooses round by
round (first tours, then second tours), writes each choice into the windows,
and fills `<col>_previous` for the next round. Joint tours read the union of
their members' windows and write to all of them.

In a project, a `sequence:` block runs the rounds, so no project writes its own loop:

```yaml
alternatives: [tdd]
alternatives_from:
  grid: {start: 5..23, end: start..23}
  columns: {duration: end - start}
availability:
  tdd: tt.fits
sequence:
  rounds: tour_num          # tour 1 for everyone, then tour 2, ...
  timetable: person         # a link from the choosers: whose windows each choice reads and fills
  carry: [start, end]       # the next round sees start_previous and end_previous
  # previous_by: person     # whose last choice fills <col>_previous; defaults to timetable
```

The alternatives need `start` and `end` columns; they can be a grid or a declared table
the inputs load (`alternatives_from: tdd_alts`). The windows last for the year:
every sequence model with the same timetable owner and alternatives table reads and
fills the same windows, so joint and non-mandatory scheduling see the mandatory tours,
as in ActivitySim. They also continue the same chains: a step's first round reads
`<col>_previous` from the last choice an earlier step made on the chain (the same
`previous_by` over the same choosers and alternatives), so a work step and then a
school step order a person's work and school tours as one model with segments would. Each round draws from the model's own random stream, keyed by
chooser, and the rounds are logged together as one record of the model. Lint accepts
the `<col>_previous` columns and checks that `rounds` and `timetable` exist.

Three more keys cover the rest of ActivitySim's scheduling:

- `keep: [start, end]` writes the chosen alternative's columns onto the choosers for
  the year, so later steps (and `inside:`) can read them. Steps that keep the same
  columns for different rows add to each other.
- A `timetable:` link to many rows (participants) schedules joint tours: each tour
  reads the union of its participants' windows and the choice fills all of them. It
  needs `previous_by:` (for example the tour's household), since a chain can't follow
  many people.
- `inside: [start, end]` schedules at-work subtours: `timetable: parent_tour` with
  only the parent's span, read from its kept `start` and `end`, free.

```yaml
sequence: {rounds: tour_num, timetable: participants, previous_by: household, keep: [start, end]}
sequence: {rounds: tour_num, timetable: parent_tour, inside: [start, end], keep: [start, end]}
```

`keep:` columns that the chooser entity declares as attributes are stored in the
world from that year (a lasting property, like a vehicle's type); the others are
kept for the year only (a tour's start and end).

A sequence without `timetable:` chooses one round at a time with no windows, as
ActivitySim's vehicle type choice does for a household's first, second and third
vehicle. Each round makes the choosers' `prepare:` columns afresh and stores its
`keep:` columns before the next round, so the next round's formulas and aggregates
see the choices before it:

```yaml
alternatives_from: vehicle_types
prepare:
  derived: {has_van: hh_vans > 0}   # vehicles: hh_vans = household.n_vans = count(vehicles, ...)
sequence: {rounds: vehicle_num, keep: [body_type, fuel_type]}
```

`previous_by:`, `carry:` and `inside:` read windows, so they need `timetable:`.

`logsum_inputs` evaluates a sub-model's logsum once per distinct alternative
attribute instead of once per alternative:

```yaml
logsum_inputs:
  tour_mode: {out_period: alt.out_period, in_period: alt.in_period}
```

A column can also take one value for every chooser, when the sub-model should see
the choice as if it had it, whatever the chooser's own column says. ActivitySim's
non-mandatory destination models do this: a tour's mode logsum is worked out for
a tour of no duration, however long the tour turns out to be:

```yaml
logsum_inputs:
  tour_mode_choice: {duration: 0, number_of_participants: 1}
```

Lint takes the columns `logsum_inputs` names as given to the sub-model, so the
choosers need not have them.

Scheduling stays a micro-simulation step: each choice changes the windows the
next one sees, so there is no fractional version.

## Joint choices over group members (CDAP)

`type: activitysim.joint` chooses one alternative for every member of a group at once,
for example a household's daily activity pattern (M/N/H per person) or which
members join a joint tour. Joint alternatives are generated as combinations of
member alternatives. Member utilities come from an ordinary member-level model;
interaction terms are data rules (`{alt, types, coef}` or
`{alt, all_members, coef}`); members beyond `max_members` get their
alternative from a separate overflow model; an optional `constraint` removes
combinations that break a rule. See `choicegraph/extensions/activitysim/joint.py` for the spec.
A fractional version needs household rows (up to 3^5 = 243 branches per
household), so CDAP is run as micro simulation in the ActivitySim port.

In a project, a joint spec is a model step that names `kind: activitysim.cdap`. `group:` names a link
from the members to the group, `member:` is the members' key, and `member_model:`
and `overflow_model:` are spec files beside it:

```yaml
model: cdap
type: activitysim.joint
group: household             # link from persons to households
member: person_id            # the persons key
order: cdap_rank
member_type: ptype
member_alternatives: [M, N, H]
max_members: 5
member_model: cdap_indiv.yaml
overflow_model: cdap_extra.yaml
coefficients: cdap.csv
interactions:
  - {alt: H, types: [1, 1], coef: coef_H_11}
```

```yaml
- model: models/cdap.yaml
  as: cdap_activity          # each member's alternative, for later steps
  kind: activitysim.cdap
  with: {workers: [1, 2], children: [6, 7, 8]}
```

The choice log has one row per member: its alternative, its marginal probability
of that alternative, and the household's logsum. It runs in micro mode only. Lint
checks that the group is a link or column of the members, that `member:` is their
key, and the member models' references.
