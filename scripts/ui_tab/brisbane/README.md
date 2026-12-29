# A small Brisbane

South East Queensland, small enough to run inside a browser tab. The models are those of the
[Brisbane example](https://cg.amarin.dev/dev/brisbane.html) of choicegraph, estimated on a travel survey and calibrated. The rest is cut down:

| | Here | In the example |
| --- | --- | --- |
| Zones | 327 suburbs | 2,121 zones |
| Homes | 5,000 | 1.5 million |
| Traffic | none: the times by car stay as they are | the cars of a run go on the roads, and change the times |
| Estimations | 2, on 5,000 homes of the survey | 9, on 31,864 homes |

**Too few people walk here:** 5 of 100 tours, and 7 with the small zones. A suburb is too large for a short walk to show. The other modes stay
within about 1 of 100.

Do not use it for a forecast or a decision. `inputs/README.md` says whose data these are, and their licences.

```
choicegraph ui           # the app, on your computer
choicegraph run          # saves to runs/base
choicegraph estimate long_term
```
