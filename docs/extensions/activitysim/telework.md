# Telework

Two models say which workers do some of the day's work at home, and for how long. ActivitySim added them to its main version
after 1.6.0 (as `telework_arrangement` and `telework_duration`). Both are optional, and the starters don't use them.

```{raw} html
:file: ../../_generated/showcase/video-telework.html
```

```{raw} html
:file: ../../_generated/showcase/telework.html
```

The picture is a run of ActivitySim's 5,000 example households with made-up coefficients. ActivitySim ships none for these
models: yours come from your own survey.

They are not the only models of work at home. Each answers another question:

| Model | Question |
| --- | --- |
| `work_from_home` | Is home this person's usual place of work? |
| `telecommute_frequency` | How many days a week does the person telecommute? |
| `telecommute_status` | Does the person telecommute on the simulated day? |
| `telework_arrangement` | Does the person work at home for some hours of the simulated day? |
| `telework_duration` | For how long? |

## What they write

| Column of persons | From | Holds |
| --- | --- | --- |
| `has_in_home_work_activity` | `telework_arrangement` | true for a worker who chose `has_in_home`, false for everyone else. In an imported project it is blank for those who are not workers, as its `entities.yaml` lists the column under `attrs:` |
| `telework_duration_category` | `telework_duration` | the range of hours, by its name in your spec, blank for everyone else |
| `telework_duration_hours` | a derived column, which you or the import write | the hours that the range stands for, 0 for everyone else |

**No other model reads them by itself**, as in ActivitySim. For fewer trips to work, add a term to a later model, such as
`mandatory_tour_frequency`: `p.coef_wfh_hours[alt] * chooser.telework_duration_hours`.

## Use them in a project

List both in `package.yaml`, after the daily activity pattern or wherever the models that read them come next:

```yaml
steps:
  daily_pattern: [cdap, telework_arrangement, telework_duration]
```

The first is a logit. Its alternative for work at home must be called `has_in_home`:

```yaml
# models/telework_arrangement.yaml
model: telework_arrangement
type: mnl
unit: persons
filter: chooser.is_worker
coefficients: telework_arrangement.csv
alternatives: [has_in_home, no_in_home]
utilities:
- p.coef_asc[alt]
- p.coef_full_time[alt] * (chooser.ptype == 1)
```

The second draws from a table of shares, one row for each group of people and one column for each range of hours. It can be a
logit instead, with `utilities:` like the first:

```yaml
# models/telework_duration.yaml
model: telework_duration
unit: persons
filter: chooser.has_in_home_work_activity
probabilities:
  table: telework_duration_probs.csv   # columns: ptype, short, long
  match: [ptype]
```

The hours are a derived column of persons, in your package's `entities.yaml`. A derived column reads only what its table
declares, so `attrs:` names the category that the second model writes:

```yaml
# entities.yaml
entities:
  persons:
    key: person_id
    attrs: [telework_duration_category]
    derived:
      telework_duration_hours: >
        where(telework_duration_category == 'short', 4, where(telework_duration_category == 'long', 8, 0))
```

## From ActivitySim's configs

[The import](../../import-activitysim.md) writes all of this from `telework_arrangement.yaml` and `telework_duration.yaml`:

| ActivitySim's setting | Here |
| --- | --- |
| `CHOOSER_FILTER_COLUMN_NAME` | `filter:` |
| `HAS_IN_HOME_WORK_ACTIVITY_ALT` | the alternative at that place, from 0, is called `has_in_home` |
| `CHOICE_MODEL: PROBABILISTIC` (the default), `PROBS_SPEC`, `PROBS_JOIN_COLS` | `probabilities:` |
| `CHOICE_MODEL: LOGIT`, `SPEC`, `COEFFICIENTS`, `NESTS` | a logit |
| `ALTS`, `ALT_NAME_COLUMN`, `ALT_DURATION_COLUMN` | the derived column `telework_duration_hours` |

**Checked against ActivitySim.** Its main version of December 2026 (`7a1b2a47`) ran on its 5,000 example households with
these models, and `choicegraph compare activitysim` made each choice again with the same random numbers: all 4,361 choices of
`telework_arrangement` and all 1,374 of `telework_duration` were the same. So were all choices with a logit for the hours.
