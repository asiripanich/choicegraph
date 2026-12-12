# Coefficients

Estimated values live in a CSV beside each spec, named by the spec's
`coefficients:` key:

```text
name,index,value,note
asc_sr,low,-1.5,
asc_sr,*,-1.9,mid and high income
asc,train|low,0.1,
asc,train|*,-0.2,
asc,bus|*,-0.1,
b_cost,,-0.35,per dollar of generalised cost
wtp_ivt,train,0.20,dollars per minute
mu_pt,,0.6,nest scale
```

| column | meaning |
|---|---|
| `name` | the parameter, written `p.name` in the spec |
| `index` | the index values joined with `\|`, matching `p.name[alt, hh.income_group]`; empty for a single value |
| `value` | the number |
| `note` | free text, such as units or the source |

`*` matches anything in its position, and a lone `*` matches any index. When
several rows match, the most specific one wins, so `asc_sr,low` overrides
`asc_sr,*` for low-income households.

The CSV holds estimated values only. Fixed numbers, such as a cost per kilometre,
are [constants](inputs.md#constants). Calibration writes to the coefficients file.
