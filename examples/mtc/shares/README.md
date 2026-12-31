# Car ownership on segments of households

The example for a [fractional run](../../../docs/concepts/micro-fractional.md): ActivitySim's prototype_mtc households (5,000 of them in
25 zones of downtown San Francisco) become 1,477 weighted segments of households that are alike, and each segment gets the
probability of every number of cars. The run ends with the expected number of households with each number of cars, by zone.
It `extends: activitysim/mtc`, so the data and the coefficients are the MTC starter's.

From the repository's folder, the data (4 MB, once) and the run:

```bash
curl -fsSL --create-dirs --output-dir examples/mtc/shares/inputs --remote-name-all \
  "https://raw.githubusercontent.com/ActivitySim/activitysim/v1.6.0/activitysim/examples/prototype_mtc/data/{land_use.csv,households.csv,persons.csv,skims.omx}"
uv run choicegraph run examples/mtc/shares --mode fractional --name base
```

`runs/base/outputs/report/summaries/` then holds `cars.csv` (every zone together) and `cars_by_zone.csv`.

| File | What it does |
| --- | --- |
| `project.yaml` | `run:` the two packages below; the households file goes through `adapters.py` |
| `adapters.py` | makes the segments: one household of each, with the segment's size as its `weight` and its mean income; its persons stay, so the model counts drivers and children as it does for any household |
| `packages/activitysim/package.yaml` | runs accessibility and car ownership only; the starter's other models need one choice for each chooser |
| `packages/activitysim/models/car_ownership.yaml` | the starter's car ownership, less the term for the time a car saves on the way to work, which needs each worker's workplace |
| `packages/report/` | the step that adds up each segment's households times its probabilities by zone, and the two summaries |

The households are grouped by home zone, drivers, workers, children and young adults by age, and income band, which is what the utility of
car ownership tells apart. Grouping changes little: against the same run on every household one by one, no total moves by more
than 1.2 households of 5,000.
