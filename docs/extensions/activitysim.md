# ActivitySim models

`choicegraph.extensions.activitysim` provides the models of ActivitySim's example
model system (MTC) as a choicegraph extension: car ownership, work from home, daily
activity patterns, tour frequency, destination, scheduling, mode choice and the rest.

The extension works like ActivitySim's own list of models. It supplies model kinds,
for the steps that plain choices can't express. A project lists the models it runs,
in order, names the kind for each, and owns every spec, coefficients file and
constant. The extension has no defaults that a project can't see in its own files,
and plain choices (car ownership, work from home, mode choice) need no kind at all.

## Kinds

### generation

A frequency choice that makes new rows, such as tours. Each alternative stands for
counts of row types, read from a CSV beside `package.yaml`:

```text
alt,work,school
work1,1,0
work_and_school,1,1
```

```yaml
- model: models/mandatory_tour_frequency.yaml
  kind: activitysim.generation
  with:
    makes: tours                 # entity of the new rows
    link: person                 # link from the new rows to the choosers
    counts: mandatory_tour_frequency_alternatives.csv
    types: [work, school]        # count columns, in the order rows are numbered
    columns: {type: tour_type, num: tour_num, count: tour_count,
              type_num: tour_type_num, type_count: tour_type_count}
    set: {tour_category: mandatory}
    lasts: year                  # year: the rows are gone next year; forever: they stay
```

`columns:` needs `type`; the numbering columns are optional. In a micro run each
chooser gets the rows of its chosen alternative. In a fractional run a segment gets
the rows of every alternative, each weighted by the segment's weight times the
alternative's probability.

:::{note}
This extension is being built. More kinds, the extension's tables and a starter MTC
project to copy follow, with parity against ActivitySim 1.6.0.
:::
