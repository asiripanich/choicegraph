# Household dynamics

`choicegraph.extensions.demography` runs the household events of a demographic
microsimulation such as [dymium](https://github.com/dymium-org): partners meeting,
couples splitting with the children staying with one parent, and young adults leaving
home. It works like the ActivitySim extension: the extension supplies the tables
(`entities.yaml`), the models (`models.yaml`) and the kinds that run them, and a project
owns every spec, coefficients file and the order of its steps.

```yaml
# packages/demography/package.yaml in a project
steps:
  - model: models/partner_search.yaml          # a plain choice: who looks this year
    as: {seeking: search}
  - use: demography.partner_match              # a two-sided match
    spec: models/partner_match.yaml
    with: {household: new, children_under: 18}
  - use: demography.separation                 # who moves out, if anyone
    spec: models/separation.yaml
    with: {outcomes: {together: none, she_leaves: chooser, he_leaves: partner}}
  - use: demography.leave_home
    spec: models/leave_home.yaml
    with: {moves: [leave]}
```

`projects/toy` in the extension is that project on a made-up population, to copy.

## Tables

| table | columns | links |
| --- | --- | --- |
| households | derived `size`, `children` (members under 18) | |
| persons | `birth_year`, `female`; derived `age`, `partnered`, `with_parent`, `kids` | `household` (dated), `partner` (dated, set both ways), `mother`, `father` |

A project adds its own columns to either table. A household that an event makes starts
as a copy of the household its first member came from, columns and links, so the
project needs no code for its own columns; a later step (residential location, say)
can move it.

## Models and kinds

| model | kind | what happens |
| --- | --- | --- |
| `partner_match` | `couple` | The spec is a choice among persons with `match:` ([matching](../models/spec.md)). Each matched pair gets partner links both ways and one household: a new one, the chooser's or the alternative's (`household:`). Children under `children_under` who live with either partner come along. Households left empty end. |
| `separation` | `separate` | The spec's choosers are one partner of each couple, and each alternative says who moves out (`outcomes:` none, chooser or partner). The partner links end, the one who moves out starts a household of their own, and the children stay with the one who stays, so one choice covers separation and custody. |
| `leave_home` | `move_out` | Those who choose an alternative in `moves:` each start a household of their own. |

The moves themselves live in one module, `households.py` (`form`, `join`, `couple`,
`uncouple`, `children`, `drop_empty`), which every kind uses and which keeps the tables
consistent: partner links both ways, everyone in one household, no household without
members.

## How dymium's household events map

| dymium event | on choicegraph | gap |
| --- | --- | --- |
| Partner matching (`MatchingMarketOptimal`, Gale–Shapley on both sides' scores) | `match:` on a choice among persons: both sides' utilities plus a keyed Gumbel draw each, stable matching, `by:` splits the market | One-to-one between two sets that don't overlap, so a same-sex market needs its own model; no stochastic matching (dymium's `MatchingMarketStochastic`) |
| Marriage of a cohabiting couple | a plain choice by one partner, `as:` a column | No marital status column in the extension yet |
| Marriage or cohabitation of singles | `partner_search` (plain choice) then `partner_match` with `household: new` | Marriage vs cohabitation is one more column the project adds |
| Separation and breakup, with custody | `separation`: one choice says who moves out; children stay | Children always stay with the one who stays; no split custody |
| Divorce (separated to divorced) | a plain choice, `as:` a column | Needs the marital status column |
| Leaving home (alone) | `leave_home` | |
| Joining a group household (dymium's household type and size choice) | a choice among households with `capacity:` (vacancies) and `link: household` | Not in the extension or the toy project yet |
| Births, deaths, ageing | plain choices plus `world.add` / `world.remove` in a `then:` step, as in `examples/urban` | Not in this extension |
| Migration | `world.add` / `world.remove` in an input adapter or step | Not in this extension |
