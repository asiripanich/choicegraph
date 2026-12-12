# Coefficients

Estimated values live in a CSV beside each spec, named by the spec's
`coefficients:` key. These are for the tour mode spec on
[the specs page](spec.md), whose base alternative is `drive_alone`:

```text
name,index,value,note
asc,low/shared_ride,-1.5,
asc,*/shared_ride,-1.9,mid and high income
asc,low/train|bus,0.2,
asc,*/train,-0.2,
asc,*/bus,-0.1,
asc,*/ferry|walk|bike,0,
b_cost,,-0.35,per dollar of generalised cost
wtp_ivt,train,0.20,dollars per minute
mu_pt,,0.6,nest scale
```

| column | meaning |
|---|---|
| `name` | the parameter, written `p.name` in the spec |
| `index` | one value per key, in the order the spec writes the keys, joined with `/`: `low/train` for `p.asc[hh.income_group, alt]`; empty for a single value |
| `value` | the number |
| `note` | free text, such as units or the source |

In an index:

- `*` matches any value of its key: `*/bike` is bike at every income. A lone `*`
  matches any index.
- `a|b` matches either value: `low/train|bus` is two rows in one.
- When several rows match, the most specific one wins: the one with the fewest
  `*`. So `asc,low/shared_ride` overrides `asc,*/shared_ride` for low-income
  households, and a lone `*` loses to every other row.
- Two rows that match the same index equally well, such as `work/*` and `*/walk`
  for `work/walk`, are an error unless a row such as `work/walk` settles it. So
  are two rows that give the same index.
- An index that no row matches is an error, also for a parameter that should be
  0: write `*,0` (or `*/bike,0`) rather than leaving it out. The alternative named
  by the spec's `base:` is the exception: its `[alt]` coefficients are 0 without a
  row, even when a `*` row would match it.

`choicegraph lint` checks these: rows that tie, and a row for every alternative a
parameter is read at. Keys that come from data (an income group) are checked when
the model runs, as only then are their values known. `choicegraph coefficients
SPEC NAME` prints a parameter as a table of keys by alternatives, the values the
model uses (see [the command line](../cli.md#coefficients)).

The CSV holds estimated values only. Fixed numbers, such as a cost per kilometre,
are [constants](inputs.md#constants). Calibration writes to the coefficients file.
