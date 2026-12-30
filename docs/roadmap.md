# Roadmap

**First results you can trust, then a model that can forecast.** No release has a date: each one waits for a test.
0.5 and 0.6 are out.

![Four releases in order. 0.5, out: work in the browser: set up, change, compare, with a range on forecasts; every test passes on Windows, macOS and Linux.
0.6, out: finer scenarios and more maps: change one group of people, one number or one model at a time; every test passes, and nothing in the docs shows an older version.
0.7, ready to forecast: Brisbane with census jobs, calibrated to counts; it meets counts it was not calibrated to; road traffic and all of Brisbane in a browser tab are built already.
1.0, safe to build on: file formats and names stop changing; a model is built from these docs alone](_static/roadmap.svg)

| Release | What it brings | What it means for you |
| --- | --- | --- |
| [0.5](https://github.com/asiripanich/choicegraph/milestone/4), out | The [browser app](ui.md) does the whole job, from a project's data to [who gains](who-gains.md) from a policy, with [future years](future-years.md) beside today. A [range](how-sure.md) on every forecast, answers in [an AI chat](ai-chat.md), and [traffic of its own](brisbane-roads.md) for Brisbane | You can set up, change, run and compare a model in your browser, and a forecast says how far chance could move it |
| [0.6](https://github.com/asiripanich/choicegraph/milestone/8), out | A [scenario](scenarios.md) can change something for one group of people only, such as free fares over 65, change each number of a coefficient, or bring its own copy of a model. [Estimation](estimation.md) compares several specifications, and [calibration](calibration.md) can aim at traffic counts. In the [Brisbane example](brisbane.md), a parent who takes a child to school really drives there. Quieter maps in the [browser app](ui.md), and roads and transit lines on a map in an [AI chat](ai-chat.md). Then every page, picture and video of these docs, made again where it is behind | You can try a policy that is not for everybody, see where it matters, and what you see in the docs is what you get when you install it |
| [0.7](https://github.com/asiripanich/choicegraph/milestone/6) | Brisbane gets its jobs from the census, as its people are already, is tested on traffic counts it has not seen, and is then calibrated to others. A child's school follows where a parent works, and teachers work at schools. The [browser app](in-your-browser.md) runs a Bay Area example with [road traffic](in-your-browser.md#traffic-on-the-roads) and [Brisbane with all its zones](in-your-browser.md#brisbane-all-zones). An [AI chat](ai-chat.md#who-gains-and-which-change-did-what) says who gains and which change did what, ActivitySim's Michigan and Washington examples have maps of their zones, and a run can keep every pass of its loop | An example of a model that you can forecast with, more that you can try with nothing to install, and a loop that you can look into pass by pass |
| [1.0](https://github.com/asiripanich/choicegraph/milestone/5) | File formats and names stop changing, and [estimation](estimation.md) and the [browser app](ui.md) are no longer experimental | A project you write keeps working in every later 1.x version |

[Status](status.md) says what works today, and [What's new](whats-new/index.md) shows what each release
brought, with videos.

## Not planned

- **Our own road assignment.** choicegraph is for choice models, and [AequilibraE](extensions/aequilibrae.md) assigns the traffic.
- **Running on graphics cards.** It would be a large rewrite, for speed that is not what is missing.
- **Three-zone transit.** ActivitySim itself has removed it.
- **Translating a region's own Python** in an ActivitySim import. The region [writes its own steps](models/write-your-own-step.md) instead.
