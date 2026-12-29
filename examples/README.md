# Which example to open

Every folder here is a project that runs from a clone of the repository (`git clone`, then `uv sync`). The `README.md` in a
folder has its commands, and [the docs' examples page](../docs/examples.md) says what each one prints.

| you want to | open | data it downloads |
|---|---|---|
| see demand and supply loop until they agree, small enough to change and run again | [`mtc/loop`](mtc/loop): 25 zones, 5,000 households | 22 MB |
| run the same loop on a whole region | [`mtc/loop-region`](mtc/loop-region): the Bay Area, 50,000 households or more | 1 GB |
| get shares for groups of households instead of a choice for each | [`mtc/shares`](mtc/shares): a fractional run of car ownership | 4 MB |
| fit coefficients to a survey | [`mtc/estimate`](mtc/estimate): ActivitySim's estimation example | 97 MB |
| run another region's ActivitySim model | [`activitysim`](activitysim): MTC, ARC, MWCOG, PSRC, SEMCOG and SANDAG | ActivitySim's sample of the region |
| build a city that has no model, from open data | [`brisbane`](brisbane): South East Queensland | 430 MB |
| add a Python step or a new kind of model | [`own_code`](own_code): the MTC models with code of their own | 4.7 MB |

The four in `mtc/` all use the MTC models:

```mermaid
flowchart TD
    starter["the MTC starter<br/>(activitysim/mtc)"] --> loop["mtc/loop<br/>+ a road and transit loop"]
    loop --> region["mtc/loop-region<br/>the same on every zone"]
    starter --> shares["mtc/shares<br/>car ownership as shares"]
    survey["ActivitySim's estimation example"] --> estimate["mtc/estimate<br/>coefficients fitted to its survey"]
```

To start a project of your own, use a starter instead: `uv run choicegraph new NAME --from mtc` (or `sandag`) makes one with
every file of the starter, yours to change.
