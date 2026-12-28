# Try the app

Click through [the browser app](ui.md) without installing anything. The demo is the app itself, with the results of a small
model computed beforehand.

<p><a class="reference external" href="demo/index.html"><b>Open the demo</b></a></p>

<a href="demo/index.html"><img src="_static/ui-demo.png" width="100%"
  alt="The demo after a change was run: the Compare screen shows 2.6 points more tours by bike than in the project as it was, under a black bar that says this is a demo"></a>

## A change, start to finish

```{raw} html
:file: _generated/showcase/video-try-the-app.html
```

The strip at the top of the demo leads you through these three steps, in about a minute:

1. **Change a number.** Make cycling more attractive in `tour_mode_choice`, for households with a car for every worker.
2. **Run it.** The steps go by at the speed they had on the machine that ran them.
3. **Compare.** The new run stands beside the project as it was: how many more tours go by bike, and which modes lose them.

The strip then leads to **one household's day**, of somebody who now goes by bike. A map and a timeline show where they are at each
minute. Click a trip or a place to see why it was chosen, and what else was available. The menu at the top right shows the same day
without your change.

Then look around: every step under **Models**, the whole model on one page under **Graph**, dearer driving and free transit as
scenarios under **Run**, and people on a low income, without a car or going to work as segments under **Compare**.

## What your changes do

| In the demo | What happens |
|---|---|
| change a number of a model, undo, revert | works as in the app, in your browser only |
| start a run | plays back a recorded run: of the change in step 1, of a scenario, or of the project as it is |
| start a run after any other change | is refused, because no result was prepared for it; the message says which one there is |
| see what people could choose under Compare | works as in the app, for each saved segment, with one way to group them for each decision |
| look at a household under Households | works as in the app, for a few of the 5,000 households, the same ones in every run |
| look for any other household | is refused; the message says which ones there are |
| add a term, move a step, write your own filter, save a table | is refused, and the message says so |
| reload the page | brings back the project as it was |

To run changes of your own, still with nothing to install, [run a model in your browser](in-your-browser.md).

Nothing is sent anywhere, unless you turn on the [streets under the map](models/inputs.md#streets-under-the-map), and nobody else sees what you change. To open the same screens on a project
of yours, [install choicegraph](install.md); the [quickstart](quickstart.md) says where to get the data for a run:

```console
$ choicegraph new myregion --from mtc
$ choicegraph ui myregion
```

The model is ActivitySim's example for the San Francisco Bay Area, cut to 25 zones and 5,000 made-up households. It shows
how the app works and says nothing about the real region. The shapes of the zones are those of the
[Metropolitan Transportation Commission](https://github.com/BayAreaMetro/travel-model-one).

<details>
<summary>How the demo is made</summary>

`python scripts/ui_demo/record.py` runs the app on that project, asks it all that a visitor of the demo can ask, and keeps the
answers as files. The pages are the app's own, so the demo changes with the app. The docs site records it again at every build, in about
six minutes. A test holds the demo's answers to those of the running app.

</details>

```{toctree}
:hidden:

in-your-browser
```
