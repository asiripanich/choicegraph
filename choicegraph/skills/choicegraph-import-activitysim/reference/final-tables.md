<!-- Copied from docs/extensions/activitysim/final-tables.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Final tables

ActivitySim ends a run with `write_tables`, a step in its model list that writes `final_households.csv`, `final_persons.csv`,
`final_tours.csv`, `final_trips.csv` and the rest. choicegraph does the same with a step of the same name:
a run writes its tables only when its `run:` includes the step, and nothing else writes them.

```yaml
# package.yaml
steps:
  outputs: [write_tables]
```

The files go to `outputs/<package>/` in the run's folder (`outputs/activitysim/` when the step is in the `activitysim` package), flat beside the trip matrices, one file per table. A project that does not want them leaves the step out
of its `run:` (or drops the `outputs` stage); one that wants other columns edits its package's `models/write_tables.yaml`
(a project that `extends:` a starter copies that file into its own package's `models/` first).

The step's file, `models/write_tables.yaml`, is the list of tables. It writes Parquet; `with: {format: csv}` at the top
of the file writes CSV, and `chunk_mb:` under `with:` sets how much it writes at a time.

## The file of tables

```yaml
persons:
  file: final_persons          # outputs/activitysim/final_persons.parquet (default: the table's name)
  columns:                     # written in this order: the id columns first, then the rest
    - person_id                # a column: stored, derived, or made by a step
    - household                # a link: written as household_id
    - age_16_p                 # a derived column, by name
    - workplace_location_logsum: logsum(workplace_location)   # a model's logsum, from the choice log
  only: true                   # write just the columns listed (default false: every other column follows)
trips:
  columns:
    - trip_id
    - household_id: person.household           # a link hop: the household of the trip's person
    - origin_id: origin        # a link under the name the file gives (zone links are written with _id)
```

- **Id columns come first.** A table's own key goes first, then its parent keys nearest to farthest (a trip: its tour, its person, its household), then any other id column such as a zone. The other columns follow.
- **Column names.** A link is written under its name with `_id` after it (`household` as `household_id`), the way ActivitySim
  names a column that holds an id; a link whose name ends in `_id` already (`home_zone_id`, `workplace_zone_id`) is written as it is.
  A link is named the same way: `{destination_id: destination}` writes the zone link as `destination_id`. Every link gets the `_id` suffix.
- **`fill(column, -1)`** is the column with its empty values replaced by the number: ActivitySim writes -1 for a person with no
  workplace or school, where the link is empty.
- **`logsum(model)`** is the logsum the choice log holds for the chooser of that model; the table must be the model's choosers.
- **Every column is written by default**, as ActivitySim writes every column a table holds: the stored ones (attributes, links, a weight, columns a step made), then the derived ones. `columns:` only says which come first (the id columns, in the order above). `only: true` writes just the ones listed. Derived columns are formulas, worked out for one chunk of households at a time, and a table with many of them takes more time and memory than one with few; `only: true` skips the ones it does not name.

## Memory

The households are dealt out in chunks of `chunk_mb` (default 256 MB of working memory), the derived columns and link hops are
worked out for one chunk at a time, and each chunk is written before the next is made, so a table is never held whole.
The exception is a table with a column worked out from the rows of other households, such as the number of homes in the
zone: it is worked out whole, as those may be in another chunk. What a row reads of a person of another household, through a link
such as `persons.friend`, is empty when that household is in another chunk: a `chunk_mb` that holds every household at once fills it.
In a run in blocks (`--blocks`, `--workers`) every block writes its own households' files in the blocks phase, and the combine phase puts the files one
after another; a table of no household (zones) is written once. Rows are in key order within a block, not across blocks.

`choicegraph check` reports a table that is not declared, a column the table does not have and a link hop that does not follow the links.
