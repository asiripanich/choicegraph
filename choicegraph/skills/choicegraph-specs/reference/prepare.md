<!-- Copied from docs/models/prepare.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Preparing data for a model

Each column lives in one place, chosen by who uses it:

| who uses it | where it goes | example |
|---|---|---|
| only one model | that model's `prepare:` block | `cars_per_worker`, `dist_band` |
| several models, and it's a formula | the entity in `entities.yaml` | `age_group: age // 10` |
| several models, and it needs code or makes rows | a [step](https://cg.amarin.dev/stable/models/steps.html) with `reads:` and `writes:` | `make_tours`, `number_tours` |
| a model chose it | that model's choice fills it | `households.cars` from car ownership |

So when you read a column's name you can find where it comes from.

**Coming from ActivitySim:** a model's preprocessor becomes its `prepare:` block, and an annotate file becomes
derived columns of the entity in `entities.yaml`. The importer does both
([how](https://cg.amarin.dev/stable/import-activitysim.html#what-becomes-what)).

## The `prepare:` block

```yaml
# tour_mode.yaml
unit: tours
prepare:
  derived:
    income_scale: clip(hh.income_k / 100, 0.3, 3.0)
  python: steps.tour_mode_prep      # optional, for logic a formula can't say
  adds: [worker_rank]               # the only columns the function may return
alternatives: [drive_alone, shared_ride]
utilities:
  # ...
  - p.b_income[alt] * chooser.income_scale
  - p.b_second_worker[alt] * (chooser.worker_rank > 1)
```

- Columns made in `prepare:` exist only while that model runs. They are never saved
  to the table, so no column can appear on `tours` from another model's preparation.
  A logsum model that this model reads sees them too, since it computes utilities for the same choosers.
- A formula reads the chooser's columns, link paths such as `household.cars`, and
  the block's other columns, in any order.
- **A formula can count or add up the rows that link to the chooser**, with `count`, `sum`, `mean` and `any`, as one in `entities.yaml` can:
  a model for households reads its adults as `n_adults: count(members, age >= 18)`. `members` is the `back:` name of a link, or a
  link [to many rows](https://cg.amarin.dev/stable/concepts/entities.html#links-to-many-rows). After the comma stands a formula over those rows' own columns and links, not over the block's columns.
- **A column with the name of one the table has hides it** from this model, and only from this model: `income: hh.income / 1000`
  is what `chooser.income` reads here, and the table keeps its own `income`. The block can't make the table's key, a link or `weight`,
  and a formula can't read the column it hides (`age: age + 1`): give the new one another name. `check` says so.
- A formula can call `log`, `log1p`, `isnull`, `exp`, `abs`, `sqrt`, `sin`, `cos`, `min`, `max`,
  `clip`, `where`, `boxcox`, `left`, `to_number` and `skim(...)`; the functions are the ones specs use
  (`choicegraph/expressions.py`).
- The Python function is `def tour_mode_prep(step, choosers)`. It returns the
  choosers' key plus the `adds:` columns, nothing else, so it can't touch other
  tables. It runs once for the step, on the
  table's own columns (not the `derived:` ones), and works out its columns for every row.
  Formulas that read its columns run after it.
- Formulas, link paths and a `probabilities:` lookup are worked out one chunk of choosers at
  a time (the step's `chunk_mb`), so a formula must give a row the same value whatever rows are
  next to it. A model that chooses in rounds (`sequence:`) prepares one round's rows a chunk at a
  time as well; the Python function runs once for the step with a timetable, and once for each
  round without one (which stores its `keep:` columns after every round).
- `choicegraph check` checks every name and path a formula reads, and that the
  function exists.
- The spec's [`attributes:`](spec.md#attributes) block is different: it names values the
  utilities read, which can differ by alternative, so it can read `dest.`, `od.` and `alt.`.

`choicegraph trace tours.cars` says where a column comes from (input file, formula, step or
choice) and which steps use it.
