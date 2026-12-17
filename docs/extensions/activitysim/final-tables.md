# Final tables

ActivitySim ends a run with `write_tables`, a step in its model list that writes `final_households.csv`, `final_persons.csv`,
`final_tours.csv`, `final_trips.csv` and the rest. choicegraph does the same with a step, `use: activitysim.write_tables`:
a run writes its tables only when its `run:` includes the step, and nothing else writes them.

```yaml
steps:
  - stage: outputs
    use: activitysim.write_tables
    with: {tables: final_tables.yaml, format: parquet}   # format: csv for CSV files
```

The files go to `results/tables/` in the run's folder, one per table. A project that does not want them leaves the step out
of its `run:` (or drops the `outputs` stage); one that wants other columns copies `final_tables.yaml` into its own package
and edits it.

## The file of tables

```yaml
persons:
  file: final_persons          # results/tables/final_persons.parquet (default: the table's name)
  columns:                     # written in this order
    - person_id                # a column: stored, derived, or made by a step
    - household                # a link: written as household_id
    - age_16_p                 # a derived column, by name
    - household_id: person.household           # a link hop: the person's household
    - workplace_location_logsum: logsum(workplace_location)   # a model's logsum, from the choice log
    - origin: origin           # a link kept under its own name
  rest: false                  # true (the default): then every other stored column; false: only the ones listed
```

- **Column names.** A link is written under its name with `_id` after it (`household` as `household_id`), the way ActivitySim
  names a column that holds an id; a link whose name ends in `_id` already (`home_zone_id`, `workplace_zone_id`) is written as it is.
  Name `{origin: origin}` to keep a link's own name.
- **`fill(column, -1)`** is the column with its empty values replaced by the number: ActivitySim writes -1 for a person with no
  workplace or school, where the link is empty.
- **Derived columns** are formulas over the others, and there are often many more of them than stored columns, so `rest`
  leaves them out. Name the ones to write.
- **`logsum(model)`** is the logsum the choice log holds for the chooser of that model; the table must be the model's choosers.
- **`rest`** is true unless the file says false: the stored columns the list does not name (a weight, columns a step made) are written after the named ones. `rest: false` writes only the list. `derived: true` (with `rest`) also writes every derived column the list does not name, after the stored ones, as ActivitySim writes every column a table holds; they are worked out for one chunk of households at a time like the named ones.

## Memory

The households are dealt out in chunks of `chunk_mb` (default 256 MB of working memory), the derived columns and link hops are
worked out for one chunk at a time, and each chunk is written before the next is made, so a table is never held whole.
In a run in blocks (`--blocks`, `--workers`) every block writes its own households' files in part 2, and part 3 puts the files one
after another; a table of no household (zones) is written once. Rows are in key order within a block, not across blocks.

`choicegraph lint` reports a table that is not declared, a column the table does not have and a link hop that does not follow the links.
