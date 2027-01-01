<!-- Copied from docs/models/coefficients.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Coefficients

**Coming from ActivitySim:** this one CSV holds what ActivitySim splits between a coefficients file and a
template: a row for each parameter, a column for each alternative, and an `index` for segments such as
purpose or income group.

Estimated values live in a CSV beside each spec, with the spec's file name: `tour_mode.csv` for
`tour_mode.yaml`. A spec that shares the CSV of another names it with `coefficients:`. A project or a scenario can
[change a few of them](https://cg.amarin.dev/stable/concepts/changing-a-project.html#changing-a-few-coefficients) without a copy of the CSV. These are for
a tour mode spec like the one on [the specs page](spec.md), where `drive_alone` is the base:

```csv
name,index,value,drive_alone,shared_ride,train,bus,walk,note
asc,low,,,-1.5,0.2,0.2,0.9,
asc,*,,,-1.9,-0.2,-0.1,0.9,mid and high income
b_cost,,-0.35,,,,,,per dollar of generalised cost
wtp_ivt,,,,,0.20,0.16,,dollars per minute
b_one_car,,,-0.4,,,,,
mu,pt,0.6,,,,,,nest scale
```

| column | meaning |
|---|---|
| `name` | the parameter, written `p.name` in the spec |
| `index` | one value per data key, in the order the spec writes the keys, joined with `/`: `low` for `p.asc[hh.income_group, alt]`; empty for a single value |
| `value` | the number, for a parameter the spec reads without `[alt]` |
| a column per alternative | the numbers of a parameter the spec reads as `p.name[..., alt]` |
| `note` | free text, such as units or the source |

A row fills `value` or alternative columns, never both, and a column that is not an
alternative is an error. Leave out the columns no parameter needs.

## Ways to read a coefficient

| in the spec | reads | CSV columns filled |
|---|---|---|
| `p.b_time` | one number | `value` |
| `p.asc[alt]` | one number per alternative | the alternative columns |
| `p.b_cost[purpose, income]` | one number per value of the data | `index` and `value` |
| `p.asc_purpose[purpose, alt]` | one number per value of the data and alternative | `index` and the alternative columns |
| `p.size_emp[purpose]` inside a function | as above, fixed when the model is bound to data | `index` and `value` |

The first four come from one mode spec with car, bus and rail, and two
[keys](spec.md#keys):

```yaml
keys:
  purpose: {from: chooser.purpose, values: [work, school, shop]}
  income: {from: hh.income_band, values: [low, mid, high]}
alternatives: [car, bus, rail]
utilities:
  - p.b_time * time
  - p.asc[alt]
  - p.b_cost[purpose, income] * cost
  - p.asc_purpose[purpose, alt]
```

**1. One number.** `index` is empty and `value` holds it.

```csv
name,index,value
b_time,,-0.03
```

**2. One per alternative.** Each alternative's column holds its number. Car's cell is
blank, so car has no constant: it is the base.

```csv
name,index,value,car,bus,rail
asc,,,,-1.2,-0.8
```

**3. One per value of the data.** `index` gives the values of the keys in the order
the spec writes them, joined with `/`. `*` is any value, and the most specific row wins:
low-income work tours take -0.60, other work tours -0.35, every other tour -0.25.

```csv
name,index,value
b_cost,work/low,-0.60
b_cost,work/*,-0.35
b_cost,*/*,-0.25
```

**4. One per value and alternative.** `index` and the alternative columns together.
`school|shop` is one row for both values.

```csv
name,index,value,car,bus,rail
asc_purpose,work,,,0.4,0.6
asc_purpose,school|shop,,,0.9,-0.2
```

**5. Inside a function.** A destination model's size term reads coefficients inside
`log(...)`. They become fixed numbers when the model is bound to data, and are indexed
the same way:

```yaml
keys:
  purpose: {from: chooser.purpose, values: [shop, othdiscr]}
utilities:
  - p.dist * od.DIST
  - p.size * log(1 + p.size_emp[purpose] * dest.RETEMPN + p.size_hh[purpose] * dest.TOTHH)
```

```csv
name,index,value
dist,,-0.3
size,,1.0
size_emp,shop,1.0
size_emp,othdiscr,0.6
size_hh,shop,0
size_hh,othdiscr,0.4
```

With `values:` declared on the key, a value with no row is an error before any data is
read, for example `no row in the coefficients file for size_hh[othdiscr]`.
`choicegraph coefficients SPEC NAME` prints what each parameter comes to for every value.

## Rules

**A blank cell in an alternative's column means the term does not enter that
alternative.** Above, `drive_alone` has no constant and only it has `b_one_car`. An
explicit `0` keeps the term, with a coefficient of 0.

In an index:

- `*` matches any value of its key: `*/work` is work at every income. A lone `*`
  matches any index, however many keys it has, and is the last to be used: every other
  row that matches wins over it.
- `a|b` matches either value: `work|school` is two rows in one.
- When several rows match, the most specific one wins: the one with the fewest
  `*`. So `asc,low` overrides `asc,*` for low-income households.
- Each alternative takes the most specific matching row that has a filled cell for
  it, so a row may give only the columns that differ.
- Two rows that match the same index equally well, such as `work/*` and `*/0` for
  `work/0`, are an error unless a row such as `work/0` settles it. So are two rows
  that give the same index.
- An index that no row matches is an error, also for a parameter that should be 0.

A key with declared [`values:`](spec.md#keys) is checked in full by `check`.

`choicegraph check` checks these: rows that tie, and a row for every alternative a
parameter is read at. Keys that come from data (an income group) are checked when
the model runs, as only then are their values known. `choicegraph coefficients
SPEC NAME` prints a parameter as a table of keys by alternatives, the values the
model uses (see [the command line](https://cg.amarin.dev/stable/cli.html#coefficients)).

[`choicegraph estimate`](https://cg.amarin.dev/stable/estimation.html) fits these values to a survey.

The CSV holds estimated values only. Fixed numbers, such as a cost per kilometre, are
[constants](https://cg.amarin.dev/stable/models/inputs.html#constants), read in the spec as `c.name`. Calibration changes
coefficients and never a constant. It writes them to a scenario, and
[`choicegraph calibrate --accept`](https://cg.amarin.dev/stable/calibration.html#5-keep-it) puts them in the project.
