<!-- Copied from docs/models/coefficients.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Coefficients

Estimated values live in a CSV beside each spec, named by the spec's
`coefficients:` key. These are for a tour mode spec like the one on
[the specs page](spec.md), where `drive_alone` is the base:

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

**A blank cell in an alternative's column means the term does not enter that
alternative.** Above, `drive_alone` has no constant and only it has `b_one_car`. An
explicit `0` keeps the term, with a coefficient of 0.

In an index:

- `*` matches any value of its key: `*/work` is work at every income. A lone `*`
  matches any index.
- `a|b` matches either value: `work|school` is two rows in one.
- When several rows match, the most specific one wins: the one with the fewest
  `*`. So `asc,low` overrides `asc,*` for low-income households.
- Each alternative takes the most specific matching row that has a filled cell for
  it, so a row may give only the columns that differ.
- Two rows that match the same index equally well, such as `work/*` and `*/0` for
  `work/0`, are an error unless a row such as `work/0` settles it. So are two rows
  that give the same index.
- An index that no row matches is an error, also for a parameter that should be 0.

A key with declared [`values:`](spec.md#keys) is checked in full by lint.

`choicegraph lint` checks these: rows that tie, and a row for every alternative a
parameter is read at. Keys that come from data (an income group) are checked when
the model runs, as only then are their values known. `choicegraph coefficients
SPEC NAME` prints a parameter as a table of keys by alternatives, the values the
model uses (see [the command line](https://cg.amarin.dev/cli.html#coefficients)).

The CSV holds estimated values only. Fixed numbers, such as a cost per kilometre, are
[constants](https://cg.amarin.dev/models/inputs.html#constants), read in the spec as `c.name`. Calibration writes to the
coefficients file and never to a constant.
