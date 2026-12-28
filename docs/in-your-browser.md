# Run a model in your browser

Open one page, change a number and run a real model, without installing anything. Python itself runs in the page, so there is no server and
nothing you do is sent anywhere.

<p><a class="reference external" href="in-your-browser/index.html"><b>Open choicegraph in your browser</b></a> (it downloads about 40 MB and starts in some
10 seconds)</p>

<a href="in-your-browser/index.html"><img src="_static/in-your-browser.png" width="100%"
  alt="The Compare screen inside a browser tab, under a black bar that says that everything runs in this tab: a run with a change beside the run without it"></a>

It is [the browser app](ui.md) as you would have it on your computer, with ActivitySim's example for the San Francisco Bay Area: 25 zones, 5,000 made-up
households and 45 steps. A saved run, `base`, is there to look at first.

```{raw} html
:file: _generated/showcase/video-in-your-browser.html
```

## A change, start to finish

1. **Change a number.** Under **Models**, open any step and click a number, such as the one for bikes in `tour_mode_choice`.
2. **Run it.** Under **Run**, press **Start the run**. Every household chooses again, in about half a minute.
3. **Compare.** Under **Compare**, put your run beside `base`: who changed, and to what.
4. **Ask why.** Under **Households**, follow one of them through its day on a map, and click a trip to see why it was chosen.

## What runs where

![In one browser tab, the page asks a worker that holds the app and the project's files. When you start a run, that worker hands the files to a second
worker, which does the run and sends its progress and results back. Stopping the run ends the second worker.](_static/in-your-browser.svg)

## Which one to use

| | [The demo](demo.md) | In your browser | [Installed](install.md) |
|---|---|---|---|
| **Good for** | a first look | trying your own changes | your own region |
| **Results** | prepared | worked out in the page | worked out on your computer |
| **What you can change** | any number, and one change has a result | everything the app can change | everything |
| **To start** | at once | about 40 MB, some 10 seconds | an install |
| **One run of this example** | played back | about half a minute | about 10 seconds, after the first |

## What to know

- **A reload forgets.** Your changes and runs last as long as the page is open.
- **It needs memory:** while a run goes, about 1.4 GB in Chrome and 2.2 GB in Safari. Use a recent Chrome, Edge, Firefox or Safari.
- **On a phone or a tablet** the app takes less, about 1 GB in Chrome and 1.7 GB in Safari, and waits while a run goes: the black bar names the step it is at, and a run can't be stopped.
  We tried it on an iPhone. A phone ends a page that takes too much memory, so an older one may not finish a run. The Models and Compare screens are easier to read on a computer.

  <img src="_static/in-your-browser-phone.png" width="520" alt="The Run screen on a phone: while a run goes, the black bar names the step it is at; after it, the finished run is under the form">

- **The choices are the same** as those of an installed choicegraph: a test holds every share of all 45 steps to them.
- **What is left out:** a run uses one core, so Memory and Workers stay empty, and there is no road assignment. The project is the example; you can't bring your
  own files yet.

<details>
<summary>How it is made</summary>

Python, NumPy and Polars are those of [Pyodide](https://pyodide.org), which the page fetches from the network of jsDelivr. A browser has no Numba, no threads and no Parquet
there, so NumPy works out the utilities and tables are kept as Arrow. `python scripts/ui_tab/build.py` makes the page, and the docs site makes it again at every build.

</details>
