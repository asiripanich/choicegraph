# Preparing data for a model

Each column lives in one place, chosen by who uses it:

| who uses it | where it goes | example |
|---|---|---|
| only one model | that model's `prepare:` block | `cars_per_worker`, `dist_band` |
| several models, and it's a formula | the entity in `entities.yaml` | `age: year - birth_year` |
| several models, and it needs code or makes rows | a [step](steps.md) with `reads:` and `writes:` | `make_tours`, `number_tours` |
| a model chose it | that model's choice fills it | `households.cars` from car ownership |

So when you read a column's name you can find where it comes from.

## The `prepare:` block

```yaml
model: tour_mode
unit: tours
prepare:
  derived:
    income_scale: clamp(hh.income_k / 100, 0.3, 3.0)
  python: steps.tour_mode_prep      # optional, for logic a formula can't say
  adds: [worker_rank]               # the only columns the function may return
utilities:
  shared_ride: ... + p.b_second_worker * (chooser.worker_rank > 1)
```

- Columns made in `prepare:` exist only while that model runs. They are never saved
  to the table, so no column can appear on `tours` from another model's preparation.
- The Python function gets the choosers and returns their key plus the `adds:`
  columns, nothing else. It can't touch other tables or replace a column the table
  already has.

:::{note}
**Planned:** the `prepare:` block, and `choicegraph trace tours.cars`, which will
say where a column comes from (input file, formula, step or choice) and which
models use it. Today a spec puts its model-level formulas in a top-level
`derived:` block.
:::
