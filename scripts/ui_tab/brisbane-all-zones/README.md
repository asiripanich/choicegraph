# Brisbane, all zones

South East Queensland inside a browser tab, with every zone of the
[Brisbane example](https://cg.amarin.dev/dev/brisbane.html) of choicegraph and its models, estimated on a travel survey and calibrated.
Some of it is cut down:

| | Here | In the example |
| --- | --- | --- |
| Zones | 2,121 | 2,121 |
| Homes | 20,000 | 1.5 million |
| Traffic | none: the times by car stay as they are | the cars of a run go on the roads, and change the times |
| Travel times | to 0.1 of a minute | to 0.01 |
| Estimations | 2, on 5,000 homes of the survey | 9, on 31,864 homes |

For a quicker try, write 5,000 under **Households** on the Run screen.

Do not use it for a forecast or a decision. `inputs/README.md` says whose data these are, and their licences.

```
choicegraph ui           # the app, on your computer
choicegraph run          # saves to runs/base
choicegraph estimate long_term
```
