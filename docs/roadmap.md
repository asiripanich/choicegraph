# Roadmap

**First results you can trust, then a model that can forecast.** No release has a date: each one waits for a test.

![Four releases in order. 0.3, the next release: Brisbane, a new city, simpler settings files, and households on a map; runs in blocks choose
the same as in one piece. 0.4, results you can trust: repairs and checks, with no new kinds of model; no known fault that gives no message.
0.5, a model that can forecast: Brisbane on census jobs and its own traffic; it meets counts it was not calibrated to. 1.0, safe to build on:
file formats and names stop changing; a model is built from these docs alone](_static/roadmap.svg)

| Release | What it brings | What it means for you |
| --- | --- | --- |
| [0.3](https://github.com/asiripanich/choicegraph/milestone/2) | A model of Brisbane made only from open data, simpler settings files, more ways to [calibrate](calibration.md) with a new solver, a Households tab in the [browser app](ui.md) with a household's day on a map and a timeline, a view on Compare of what people could choose against what they chose, [`explain`](explain.md) for more models, and fixes across the code | A whole example to follow, from downloads to a calibrated run. You can follow a household through its day and ask why. The settings files change here for the last time before 1.0, so expect to edit your project once |
| [0.4](https://github.com/asiripanich/choicegraph/milestone/3) | Repairs, with no new kinds of model. Speed and the match with ActivitySim are measured again, and a whole region is run on Windows | A known fault no longer gives a wrong result without a message, and the published speed and comparisons are up to date |
| [0.5](https://github.com/asiripanich/choicegraph/milestone/4) | Brisbane gets its jobs from the census, as its people are already, and its road times from its own trips, and is then tested on traffic counts it has not seen | A forecast comes with a range, and a map shows what a policy changes |
| [1.0](https://github.com/asiripanich/choicegraph/milestone/5) | File formats and names stop changing, and [estimation](estimation.md) and the [browser app](ui.md) are no longer experimental | A project you write keeps working in every later 1.x version |

Work on 0.5 can start before 0.4 is out. [Status](status.md) says what works today, and [What's new](whats-new/index.md) shows what each release
brought, with videos.

## Not planned

- **Our own road assignment.** choicegraph is for choice models, and [AequilibraE](extensions/aequilibrae.md) assigns the traffic.
- **Running on graphics cards.** It would be a large rewrite, for speed that is not what is missing.
- **Three-zone transit.** ActivitySim itself has removed it.
- **Translating a region's own Python** in an ActivitySim import. The region [writes its own steps](models/write-your-own-step.md) instead.
