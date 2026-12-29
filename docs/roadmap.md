# Roadmap

**First results you can trust, then a model that can forecast.** No release has a date: each one waits for a test. After 0.5 they are small, with one to three
main things each, and go out as soon as these are done.

![Five releases in order. 0.5, work in the browser: set up, change, compare, with a range on forecasts; every test passes on Windows, macOS and Linux.
0.6, policies for a group: free fares over 65, and real lifts to school; other homes stay as they are, and lifts match the survey.
0.7, docs that show today: every page, picture, chart and video; nothing in the docs shows an older version.
0.8, ready to forecast: Brisbane with census jobs, calibrated to counts; it meets counts it was not calibrated to.
1.0, safe to build on: file formats and names stop changing; a model is built from these docs alone](_static/roadmap.svg)

| Release | What it brings | What it means for you |
| --- | --- | --- |
| [0.5](https://github.com/asiripanich/choicegraph/milestone/4) | The [browser app](ui.md) does the whole job, from a project's data to [who gains](who-gains.md) from a policy, with [future years](future-years.md) beside today. A [range](how-sure.md) on every forecast, answers in [an AI chat](ai-chat.md), and [traffic of its own](brisbane-roads.md) for Brisbane | You can set up, change, run and compare a model in your browser, and a forecast says how far chance could move it |
| [0.6](https://github.com/asiripanich/choicegraph/milestone/8) | A [scenario](scenarios.md) can change something for one group of people only, such as free fares over 65. And in the [Brisbane example](brisbane.md), a parent who takes a child to school really drives there, on the way to work or only for it. An [AI chat](ai-chat.md) shows roads and transit lines on a map, and opens the app on a map of areas | You can try a policy that is not for everybody. One for the school run changes the parent's day too, and the traffic. And you can ask a chat where |
| [0.7](https://github.com/asiripanich/choicegraph/milestone/6) | Every page, picture, chart and video of these docs checked against the current version, and made again where it is behind. Speed and memory measured again. No new features | What you see in the docs is what you get when you install it |
| [0.8](https://github.com/asiripanich/choicegraph/milestone/9) | Brisbane gets its jobs from the census, as its people are already, is tested on traffic counts it has not seen, and is then calibrated to others | An example of a model that you can forecast with, and a way to calibrate your own to counts |
| [1.0](https://github.com/asiripanich/choicegraph/milestone/5) | File formats and names stop changing, and [estimation](estimation.md) and the [browser app](ui.md) are no longer experimental | A project you write keeps working in every later 1.x version |

[Status](status.md) says what works today, and [What's new](whats-new/index.md) shows what each release
brought, with videos.

## Not planned

- **Our own road assignment.** choicegraph is for choice models, and [AequilibraE](extensions/aequilibrae.md) assigns the traffic.
- **Running on graphics cards.** It would be a large rewrite, for speed that is not what is missing.
- **Three-zone transit.** ActivitySim itself has removed it.
- **Translating a region's own Python** in an ActivitySim import. The region [writes its own steps](models/write-your-own-step.md) instead.
