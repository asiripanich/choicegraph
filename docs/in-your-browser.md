# Try it in your browser

**Everything runs on your own computer or phone, and nothing is uploaded.** Open one page, change a coefficient and run a real model, without installing anything.

The page only downloads: the app itself, Python and the data of an example. A map also asks openfreemap.org for the streets of the place you look at, unless you press the layers button of the map and pick **None** under **Base map**, and **? Help** gets its pictures and videos from this site and GitHub.

<p><a class="reference external" href="in-your-browser/index.html"><b>Try it in your browser</b></a>, or go
<a class="reference external" href="in-your-browser/index.html?example=brisbane"><b>straight to Brisbane</b></a> (it downloads about 40 MB and starts in some
10 seconds)</p>

The short address of the app is **[cg.amarin.dev/app](https://cg.amarin.dev/app/)**, and **cg.amarin.dev/app/?example=brisbane** starts with Brisbane.
It opens the same version of the app as [cg.amarin.dev](https://cg.amarin.dev) does of these pages.

<a href="in-your-browser/index.html"><picture><source media="(prefers-reduced-motion: reduce)" srcset="_static/in-your-browser.png"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/2b7ea1ccf6eff22404b65df9ba7581f648d8ae70/gif/in-your-browser.gif" width="100%"
  alt="Three steps in the browser version: change the constant for bikes in tour_mode_choice, start the run, and read the change beside base, where bike gains 6.6 percentage points"></picture></a>

This is the no-install version. It is [the installed app](ui.md) that `choicegraph ui` opens on a computer with choicegraph installed, with an example project. A saved run, `base`, is there to look at first.

```{raw} html
:file: _generated/showcase/video-in-your-browser.html
```

(meet-gumbel)=
## Meet Gumbel

**Gumbel, the choicegraph mascot, greets you while the app starts.** In [the installed app](ui.md) your AI assistant works with you through Gumbel. This page has no
server that an assistant could reach, so here Gumbel shows you a recorded demo: press **See a recorded demo** in the corner.

![The recorded demo over the app: free transit beside base in the Results tab, a ring around the row Transit, and Gumbel below it says that transit gains 9.2 points of all tours](_static/in-your-browser-gumbel.png)

- **The demo is a recording.** An AI assistant's tools were called on the Bay Area example, and the pictures are of the app as it followed. It doesn't touch the model in your tab.
- **Get it on your computer** lists the steps. [Connect your AI assistant](ai-chat-connect.md) explains them.
- **Hide Gumbel** sends it away, and this browser remembers. To have it back, open <a href="in-your-browser/index.html?gumbel">the page with `?gumbel`</a>.

(two-examples)=
## Nine examples

Pick one from the list **Example** on the black bar. The page fetches the data of that one alone. Two are there to start with, [one is
Brisbane with all its zones](#brisbane-all-zones), [one has traffic on its roads](#traffic-on-the-roads), and [five more are ActivitySim's](#activitysims-examples).

| | San Francisco Bay Area | Brisbane |
| --- | --- | --- |
| **What it is** | ActivitySim's example | South East Queensland, [from open data](brisbane.md) |
| **Zones and homes** | 25 zones, 5,000 made-up homes | 327 suburbs, 5,000 made-up homes |
| **To try** | 45 steps that ActivitySim has too | [who drives the children to school](brisbane-lifts.md), and [estimating](estimation.md) on 5,000 homes of a travel survey |

```{raw} html
:file: _generated/showcase/video-brisbane-tab.html
```

**This Brisbane is small, so use it to learn and not to forecast.** Its zones are whole suburbs, where the [example itself](brisbane.md) has 2,121 small ones, and its cars
stay off the roads, so no trip gets slower. **Too few people walk:** 5 of 100 tours, and 7 in the whole example, because a suburb is too large for a short walk to show. The share of
every other mode stays within about 1 of 100.

To estimate there, open **Run**, **Estimate it**, pick `long_term` or `rides`, and press **Start the fit**. Each takes about 15 seconds. The example's other seven estimations are left
out: that of the modes had not ended after two and a half minutes in a browser.

(brisbane-all-zones)=
### Brisbane with all its zones

**The same models, on the small zones of the whole example.** On a computer, pick <a href="in-your-browser/index.html?example=brisbane-all-zones">Brisbane, all zones</a>.

```{raw} html
:file: _generated/showcase/video-brisbane-all-zones.html
```

| | Brisbane | Brisbane, all zones | [Installed](brisbane.md) |
| --- | --- | --- | --- |
| **Zones** | 327 suburbs | 2,121 | 2,121 |
| **Homes** | 5,000 | 20,000 | 1.5 million |
| **Traffic on the roads** | none | none | the run's own cars |
| **Tours on foot** | 5 of 100 | 7 of 100 | 7 of 100 |
| **One run** | 25 seconds | 2 minutes | about an hour |

![Who gains, in the no-install version: with quicker buses and trains a household gains 3.2 minutes a day on average, and one of four people or more gains 6.7](_static/in-your-browser-gains.png)

**Try it:** open **Run**, tick `faster_transit`, where every bus, train, tram and ferry is 20% quicker, and press **Start the run**. Then open **Who gains** under **Results**.

- **It downloads 57 MB of data,** from [the repository of our example data](https://github.com/asiripanich/choicegraph-data). Your browser keeps them, so the next visit doesn't download them again.
- **It takes about 3 GB of memory** in Chrome while a run goes. **A phone gets the small Brisbane** in its place.
- **The travel times are rounded** to a tenth of a minute, which makes them small enough to download.
- **A project that you take home is 152 MB,** nearly all of it travel times.
- **It can't forecast either:** no trip gets slower when more people drive, and [the example itself](brisbane.md) says what else is missing.

(traffic-on-the-roads)=
### Traffic on the roads

**See what the traffic does to people's choices, and what they do to the traffic.** <a href="in-your-browser/index.html?example=bay-area-roads">San Francisco Bay Area, with road traffic</a>
is the first example with its car trips on real roads. Full roads get slower, the slower times go back to the models, and people choose again: three times in one run, until the trips settle.

```{raw} html
:file: _generated/showcase/video-roads-tab.html
```

![The Results tab in the no-install version, on a map of downtown San Francisco in the morning peak, when driving costs more: roads with fewer vehicles than in the saved run are orange](_static/in-your-browser-roads.png)

**Try it:** open **Run**, tick `dearer_driving`, where a mile costs 25 cents in place of 18, and press **Start the run**. Then open **Roads** under **Results**
([how to read the map](ui-roads.md)).

- **A run takes about 2 minutes on a computer,** and 2.3 GB of memory in Chrome or 3.4 GB in Safari's engine. The page downloads 15 MB for this example, and 18 MB more with its first run.
- **A phone shows the saved run and starts none**, as it has too little memory. [Car trips on the roads](ui-roads.md#one-households-car-trips) work there too.
- **The traffic is made up.** The 5,000 homes would leave the roads empty, so each car trip counts as 1,170. It says nothing about San Francisco.
- **Transit lines are left out:** they need more memory than a tab has. [The same example on a computer](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop) has them, and
  [the loop with the roads](mtc-loop.md) shows the whole region.

The roads are those of the [Metropolitan Transportation Commission](https://github.com/BayAreaMetro/TM1_2015_Base_Network). [AequilibraE](https://www.aequilibrae.com) puts the cars on them, as it does
[on a computer](extensions/aequilibrae.md): name it in work that you make with this example, as its licence asks.

(activitysims-examples)=
### ActivitySim's examples

**Open the model that is most like your region's.** Each is one of [ActivitySim's own examples](activitysim-models.md), turned into a choicegraph project as
[`choicegraph import activitysim`](import-activitysim.md) does it, with a policy to try.

```{raw} html
:file: _generated/showcase/video-agencies-tab.html
```

| | Homes | One run | Maps | Look here for |
| --- | --- | --- | --- | --- |
| <a href="in-your-browser/index.html?example=mtc-extended">San Francisco, with vehicles</a> | 5,000 | 27 s | yes | [a type for every car, and the school run](activitysim-models/mtc-extended.md) |
| <a href="in-your-browser/index.html?example=arc">Atlanta</a> | 2,000 | 1 min 3 s | yes | [a day in half hours](activitysim-models/arc.md) |
| <a href="in-your-browser/index.html?example=mwcog">Washington, DC</a> | 2,000 | 18 s | yes | [working from home, and transit passes](activitysim-models/mwcog.md) |
| <a href="in-your-browser/index.html?example=psrc">Seattle</a> | 2,000 | 29 s | yes | [small zones within large ones](activitysim-models/psrc.md) |
| <a href="in-your-browser/index.html?example=semcog">Southeast Michigan</a> | 2,000 | 35 s | by large zone | [small zones and half hours together](activitysim-models/semcog.md) |

![Washington in the no-install version: a map of the zones around the National Mall, darker where more people work at home than in the saved run, 173 more in all](_static/in-your-browser-washington.png)

**They say nothing about the region.** ActivitySim cut its data to a small part of each, to try the model, and we keep some of those homes. ActivitySim's data don't say where the
zones are, so [the shapes come from the agencies](activitysim-models.md#where-the-maps-come-from). Michigan's is of its large zones, because the shapes of its small ones are not published. In Seattle nobody takes transit until you run `boardings_as_count`, as the data count boardings in hundredths.

[SANDAG's model](activitysim-models/sandag.md) is not here: its travel times alone are a download of 180 MB. It runs on a computer.

<details>
<summary>Whose data the two Brisbanes are made from</summary>

All of it was changed on the way: sampled, repeated and, for the small one, joined to suburbs.

| Data | Publisher | Licence |
| --- | --- | --- |
| Travel survey, and the timetable of Translink | © State of Queensland (Department of Transport and Main Roads) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Census of 2021 and its areas | Australian Bureau of Statistics | CC BY 4.0 |
| People in 2025 | Queensland Government Statistician's Office | CC BY 4.0 |
| Jobs by suburb | Brisbane City Council | CC BY 4.0 |
| Roads and paths, behind the times by car and on foot | © OpenStreetMap contributors, through the Overture Maps Foundation | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), and so are the travel times made from them |
| Schools, shops and other places | Overture Maps Foundation | [CDLA Permissive 2.0](https://cdla.dev/permissive-2-0/) |

[sources.csv](https://github.com/asiripanich/choicegraph/blob/main/examples/brisbane/sources.csv) has every address, and `small_brisbane.py` and `browser_version.py` in
[examples/brisbane](https://github.com/asiripanich/choicegraph/tree/main/examples/brisbane) cut the two versions from the whole one.

</details>

## A change, start to finish

1. **Change a coefficient.** Under **Models**, open any step and click a value, such as the one for bikes in `tour_mode_choice`.
2. **Run it.** Under **Run**, press **Start the run**. Every household chooses again, in about half a minute in most examples.
3. **Compare.** Under **Results**, tick your run beside `base`: who changed, and to what. For a scenario, [**Who gains**](who-gains.md) says it in money or minutes, after some seconds the first time.
4. **Ask why.** Under **Explain**, follow one household through its day on a map, and click a trip to see why it was chosen.
5. **Keep it.** Press **Download this project** on the black bar.

## Which version you are on

Beside the name of the app stands its version: the number of a release, or **dev** and the commit that the page was built from. Click it to open the same page of another version.

<img src="_static/in-your-browser-versions.png" width="520"
  alt="The top of the app with its version menu open: dev, which is this one and not yet released, then 0.6.0, the latest release, and 0.5.0. Below them: each opens in a new tab, so your changes stay in this one">

Each opens in a new tab, with the example as that version has it. Your changes stay in the tab where you made them. An installed app shows its version in the same place; to change it,
[install](install.md) another one.

(download-this-project)=
## Take your model home

```{raw} html
:file: _generated/showcase/video-download-this-project.html
```

![In the no-install version you change the model. Download this project gives myregion.zip, with the project and all your changes. Unzipped on your
computer it is the same project, and makes the same choices](_static/in-your-browser-download.svg)

**Download this project** is on the black bar, and under **Project**, **Settings files**. The zip has every file of the project as you left it, with the models and coefficients of the MTC starter that the Bay Area examples are made from, 1 to 13 MB in all, or 152 MB for Brisbane with all its zones. On a computer with
[choicegraph installed](install.md):

```bash
unzip myregion.zip          # or double-click it
choicegraph ui myregion
```

The saved runs are not in it, so run the project again: it makes the same choices as in the tab. One scenario can leave as a
[project of its own](new-base.md#save-it-as-a-project-of-its-own), also as a zip. On an iPhone or iPad, Safari asks first and then puts the zip in **Files**, under
Downloads. Send it to your computer from there.

## What runs where

![In one browser tab, the page asks a worker that holds the app and the project's files. When you start a run, that worker hands the files to a second
worker, which does the run and sends its progress and results back. Stopping the run ends the second worker.](_static/in-your-browser.svg)

## Which one to use

| | No-install version | [Installed app](install.md) |
|---|---|---|
| **Good for** | trying your own changes | your own region |
| **Results** | worked out in the page | worked out on your computer |
| **What you can change** | everything the app can change | everything |
| **To start** | about 40 MB, some 10 seconds | an install |
| **One run of an example** | about half a minute, or 2 minutes with roads or all of Brisbane's zones | about 10 seconds, after the first |

## What to know

- **A reload forgets.** Your changes and runs last as long as the page is open. To keep your changes, [download the project](#download-this-project).
- **It needs memory:** while a run goes, about 1.4 GB in Chrome and 2.2 GB in Safari, and more [with roads](#traffic-on-the-roads) or [all of Brisbane's zones](#brisbane-all-zones). Use a recent Chrome, Edge, Firefox or Safari.
- **On a phone or a tablet** the app takes less, about 1 GB in Chrome and 1.7 GB in Safari, and waits while a run goes: the black bar names the step it is at, and a run can't be stopped.
  We tried the Bay Area on an iPhone, and Brisbane only at the size of a phone, where it took less memory. A phone ends a page that takes too much memory, so an older one may not finish a run.

  <img src="_static/in-your-browser-phone.png" width="520" alt="The Run screen on a phone: while a run goes, the black bar names the step it is at; after it, run-2 is finished, and each step has its time">

- **The choices are the same** as those of an installed choicegraph: a test holds every share of all 45 steps to them.
- **What is left out:** a run uses one core, so the form has no **Memory, cores, checkpoints**. Some things that make many runs need choicegraph on a computer: studies,
  [the value that meets a goal](find-a-value.md), and the effect of each change of a scenario. The project is one of the nine examples; you can't bring your own files yet.

## Several seeds, for a range

```{raw} html
:file: _generated/showcase/video-browser-seeds.html
```

Type a number in **Runs with other seeds** and each thing that you tick is run that many times, one run after the other. **Results** then pairs the seeds and shows the range of each change, also
for [what one run gives no range](how-sure.md#when-to-run-several-seeds).

The form takes any number. Under the button it says about how long the runs take, and it warns when the runs would take much of the tab's memory, sooner on a phone and in Safari. A run of the Bay Area takes
about half a minute, so 4 seeds of two scenarios take about 4 minutes. Keep the tab open: a reload forgets the runs.

<details>
<summary>How it is made</summary>

Python, NumPy and Polars are those of [Pyodide](https://pyodide.org), which the page fetches from the network of jsDelivr. A browser has no Numba, no threads and no Parquet
there, so NumPy works out the utilities and tables are kept as Arrow. `python scripts/ui_tab/build.py` makes the page, and the docs site makes it again at every build, with the models as they are then. The small Brisbane's
data come from one file, the larger one's are fetched by your browser from the site of our example data, and the models and data of ActivitySim's examples from its source package on PyPI, whose checksums the build compares. If a file can't be
fetched then, the build stops and the page stays as it was. If your browser can't fetch the file of an example, the black bar says so.

**AequilibraE here is our own build of it.** Its makers publish version 2.0.0 for computers and none for browsers, so
[a script](https://github.com/asiripanich/choicegraph/tree/main/scripts/ui_tab/aequilibrae_wasm) takes their source from PyPI, changes three lines and compiles it on GitHub's machines. The three lines are about whole
numbers, which are shorter in a browser. In our tests its traffic is the same as that of the installed one. This site serves it as `aequilibrae.zip`, with
[its licence](https://github.com/AequilibraE/aequilibrae/blob/develop/LICENSE.TXT), and only the example with roads fetches it. If something is wrong with it, tell us and not them.

</details>
