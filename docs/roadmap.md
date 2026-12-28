# Roadmap

**First results you can trust, then a model that can forecast.** No release has a date: each one waits for a test.

![Four releases in order. 0.4, released on 28 December 2026: repairs and checks, and a model in a browser tab; no known fault that gives no message.
0.5, a model that can forecast: Brisbane on census jobs and its own traffic; it meets counts it was not calibrated to.
0.6, docs that show today: every page, picture, chart and video; nothing in the docs shows an older version. 1.0, safe to build on:
file formats and names stop changing; a model is built from these docs alone](_static/roadmap.svg)

| Release | What it brings | What it means for you |
| --- | --- | --- |
| [0.3](https://github.com/asiripanich/choicegraph/milestone/2) | A model of Brisbane made only from open data, more ways to [calibrate](calibration.md) with a new solver, a Households tab in the [browser app](ui.md) with a household's day on a map and a timeline, a view of what people could choose against what they chose, [`explain`](explain.md) for more models, and fixes across the code | A whole example to follow, from downloads to a calibrated run. You can follow a household through its day and ask why. |
| [0.4](https://github.com/asiripanich/choicegraph/milestone/3) | Repairs, with no new kinds of model, after a check of everything that 0.3 added. A map from [the zone file that you have](models/inputs.md#the-shapes-of-the-zones), a model that [runs in a browser tab](in-your-browser.md), [blocks for each step](workers-memory-chunks.md#blocks-for-one-step-blocks) of a large run, and a whole region [on Windows](performance.md#windows) | What gave a wrong result without a message now gives the right one, or says so. You can send someone a model as a link. |
| [0.5](https://github.com/asiripanich/choicegraph/milestone/4) | Brisbane gets its jobs from the census, as its people are already, and its road times from its own trips, and is then tested on traffic counts it has not seen | A forecast comes with a range, and a map shows what a policy changes. You change a project's settings in the app, and a run picks its number of blocks by itself |
| [0.6](https://github.com/asiripanich/choicegraph/milestone/6) | Every page, picture, chart and video of these docs checked against the current version, and made again where it is behind. Speed and memory measured again. No new features | What you see in the docs is what you get when you install it |
| [1.0](https://github.com/asiripanich/choicegraph/milestone/5) | File formats and names stop changing, and [estimation](estimation.md) and the [browser app](ui.md) are no longer experimental | A project you write keeps working in every later 1.x version |

[Status](status.md) says what works today, and [What's new](whats-new/index.md) shows what each release
brought, with videos.

## Not planned

- **Our own road assignment.** choicegraph is for choice models, and [AequilibraE](extensions/aequilibrae.md) assigns the traffic.
- **Running on graphics cards.** It would be a large rewrite, for speed that is not what is missing.
- **Three-zone transit.** ActivitySim itself has removed it.
- **Translating a region's own Python** in an ActivitySim import. The region [writes its own steps](models/write-your-own-step.md) instead.
