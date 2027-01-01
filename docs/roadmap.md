# Roadmap

**First results you can trust, then a model that can forecast.** No release has a date: each one waits for a test.
0.5, 0.6, 0.7 and 0.8 are out.

![Four releases in order. 0.7, out: try more, rerun less: a scenario reruns only what it changes, and road traffic and all of Brisbane run in the no-install version; every test passes on Windows, macOS and Linux.
0.8, out: check and explore: validate a model, and calibrate and estimate from Python and an AI chat; every test passes on Windows, macOS and Linux.
0.9, ready to forecast: Brisbane with census jobs, calibrated to counts; it meets counts it was not calibrated to.
1.0, safe to build on: file formats and names stop changing; a model is built from these docs alone](_static/roadmap.svg)

| Release | What it brings | What it means for you |
| --- | --- | --- |
| [0.5](https://github.com/asiripanich/choicegraph/milestone/4), out | [The app](ui.md) does the whole job, from a project's data to [who gains](who-gains.md) from a policy, with [future years](future-years.md) beside today. A [range](how-sure.md) on every forecast, answers in [an AI chat](ai-chat.md), and [traffic of its own](brisbane-roads.md) for Brisbane | You can set up, change, run and compare a model in your browser, and a forecast says how far chance could move it |
| [0.6](https://github.com/asiripanich/choicegraph/milestone/8), out | A [scenario](scenarios.md) can change something for one group of people only, such as free fares over 65, change each number of a coefficient, or bring its own copy of a model. [Estimation](estimation.md) compares several specifications, and [calibration](calibration.md) can aim at traffic counts. In the [Brisbane example](brisbane.md), a parent who takes a child to school really drives there. Quieter maps in [the app](ui.md), and roads and transit lines on a map in an [AI chat](ai-chat.md). Then every page, picture and video of these docs, made again where it is behind | You can try a policy that is not for everybody, see where it matters, and what you see in the docs is what you get when you install it |
| [0.7](https://github.com/asiripanich/choicegraph/milestone/6), out | A [scenario](scenarios.md) reruns only the steps from its change on. A run in [blocks](workers-memory-chunks.md) carries on from its checkpoints and can keep every pass of its loop. Commands say [how long a run takes](performance.md), find how many blocks to run at once and free the disk that runs take, and regions whose travel times do not fit in memory run faster. [The no-install version](in-your-browser.md) runs a Bay Area example with [road traffic](in-your-browser.md#traffic-on-the-roads) and [Brisbane with all its zones](in-your-browser.md#brisbane-all-zones). An [AI chat](ai-chat.md#who-gains-and-which-change-did-what) says who gains and which change did what, and ActivitySim's Michigan and Washington examples have maps of their zones | You wait less for a scenario, you can look into a loop pass by pass, and more can be tried with nothing to install |
| [0.8](https://github.com/asiripanich/choicegraph/milestone/9), out | [Validate](validation.md) the base run against data that nothing was fitted to, by command or in [the app](ui.md). Explore a [calibration](calibration.md) or an [estimation](estimation.md) from Python and an [AI chat](ai-chat.md), compare runs and studies [from Python](api/compare.md), and [check the input data](ui-project.md#check-the-data) in the app. Explain draws [car trips on the roads](ui-roads.md#one-households-car-trips), and Brisbane's roads have traffic lights | You can check how far to trust a model, and reach more of it from Python and a chat |
| [0.9](https://github.com/asiripanich/choicegraph/milestone/10) | Brisbane gets its jobs from the census, as its people are already, is tested on traffic counts it has not seen, and is then calibrated to others. A child's school follows where a parent works, and teachers work at schools | An example of a model that you can forecast with |
| [1.0](https://github.com/asiripanich/choicegraph/milestone/5) | File formats and names stop changing, and [estimation](estimation.md) and [the app](ui.md) are no longer experimental | A project you write keeps working in every later 1.x version |

[Status](status.md) says what works today, and [What's new](whats-new/index.md) shows what each release
brought, with videos.

## Not planned

- **Our own road assignment.** choicegraph is for choice models, and [AequilibraE](extensions/aequilibrae.md) assigns the traffic.
- **Running on graphics cards.** It would be a large rewrite, for speed that is not what is missing.
- **Three-zone transit.** ActivitySim itself has removed it.
- **Translating a region's own Python** in an ActivitySim import. The region [writes its own steps](models/write-your-own-step.md) instead.
