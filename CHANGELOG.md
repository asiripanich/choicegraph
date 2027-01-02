# Changelog

All notable changes to choicegraph are listed here. This is an early release: interfaces
can change between releases, and no compatibility shims are kept.

## Unreleased

### Validation

- **Keep some survey homes aside.** `keep_aside: 1/3` in a survey's `project.yaml` leaves a third of its homes out of `estimate` and `calibrate`, and `validate` reads those alone, with how far the rest of the survey is from them ([Keep some survey homes aside](docs/validation.md#keep-some-survey-homes-aside)).

### The app

- **A time of day that a model sets itself reads as a word.** Where level of service is read, MD is now **Midday** with a clock, grey as it is the same for everyone, and shows the same while you edit it. After it, the box offers the other times of day, not × + − /.

## 0.8.0 (2027-01-02)

### Results that change

- **The SANDAG starter's trip destination reads the times of day of its trips.** Its two mode choice logsums read the evening skims for every trip, because they took the period from a departure time that a trip does not have yet. **Results change** in SANDAG projects: with the 100,000 households of our test, 3% of the
  stops move, and vehicle miles fall by 0.2%. A full copy of the starter needs the same change in its own `trip_mode_choice.yaml`: `chooser.trip_period` in `od:`, and that column under `prepare: derived:`. The MTC starter was right.
- **People who work outside the SANDAG region no longer count as working downtown.** Their workplace is a station at the edge of the region, whose area type of 0 passed for downtown's. **Results change** in SANDAG projects, very little: of 54,000 work tours in the same test, 33 to 41 get another set of trips out from work.

### Calibrate and estimate

- **Calibrate and estimate from Python.** `cg.Calibration("myregion", "work_modes")` and `cg.Estimation("myregion", "modes")` open one of the project or write a new one, and go through five steps, each with a table: `look` and `misses` set the survey beside the saved base run,
  `moves` and `coefficients` say what may change, how far, and what it is worth in minutes of travel, `calibrate` and `estimate` run it, `compare` sets several tries beside each other, and `accept()` of a result keeps it ([Calibrate and estimate](docs/api/fit.md)).
- **Calibrate and estimate with an AI chat.** `choicegraph mcp` has seven more tools for the same steps: `look`, `what_may_move`, `write_calibration`, `write_estimation`, `calibrate`, `estimate` and `compare_tries`. The AI is asked to look up published values by itself, each with its link, and to agree on targets, tolerances and ranges with the person before anything runs. Only the person can accept a result.
  The chat gets no row of a survey, nothing by zone, road or id, and nothing that fewer than 20 people stand behind, and it is told why ([Calibrate and estimate with an AI chat](docs/ai-chat-fit.md)).
- **A calibration can have tries**: `calibrations/NAME/tries/TRY.yaml` holds only what differs from `calibration.yaml`. `choicegraph calibrate NAME.TRY` runs one, and `choicegraph calibrate NAME --compare` lists them all ([Try it in several ways](docs/calibration.md#try-it-in-several-ways)).
- **Look before you run.** `choicegraph calibrate NAME --look` and `choicegraph estimate NAME --look` say by which columns the saved base run is furthest from the survey, and `calibrate NAME --moves` and `estimate NAME --coefficients` what may change and what it is worth in minutes of travel.
- **Warnings for numbers that make no sense.** A calibration and an estimation now say when a coefficient has an odd sign, a nest has a scale above 1, or a constant moved by more than an hour of travel, and write `warnings.csv`. A warning stops nothing ([When a number makes no sense](docs/ai-chat-fit.md#warnings)).
- **A specification can say what is fitted.** `specification.yaml` takes `parameters:` and `fixed:`, in place of those of `estimation.yaml` ([Compare specifications](docs/compare-specifications.md#in-the-terminal)).

### Python

- **Compare runs and run a study from Python, with tables as the result.** `cg.compare("my_city", ["dearer_driving", "free_transit"])` puts saved runs beside their base and gives every table of `choicegraph compare` as a Polars data frame, all runs in one.
  `cg.study("my_city", "fuel_and_time")` makes the runs of a study, or those that are missing, and gives its ranges, effects and values; `cg.load_study` opens one that ran ([Compare runs and run a study](docs/api/compare.md)).

### Commands

- **`choicegraph validate` compares the base run with data that nothing was fitted to.** You write, in `validation/validation.yaml`, shares from a census or a survey and traffic counts, each with your own limit: a tolerance, a share of rows inside it,
  the RMSE of the counts or a GEH. It runs no model and writes a report that says how many independent measures are inside their limits. Data that a calibration or an estimation used is shown apart and not counted, and a
  scenario's run is refused. `choicegraph check --validation` finds mistakes in the file, and `choicegraph promote` keeps the file reading the base year ([Validation](docs/validation.md)).
- **The app sets up and shows a validation.** **Validate it** on the Run tab: add shares, totals, traffic counts or a survey project, by area too, set each limit, compare, and read **Validation** in Results. The page that sets it up shows no number of the model.
  A measure with shares by area or traffic counts has a **Map**: blue where the model is too high, orange where it is too low, strong only outside the limit, with a list of the furthest outside.
  The tabs of the Run form are in the order of the work: Run the model, Estimate it, Calibrate it, Validate it.
- **`choicegraph benchmark` samples a run's memory while it counts the skims.** With skims larger than memory the count takes seconds,
  and a short peak of the run's own memory could be missed meanwhile.

### The app and the AI chat

- **Explain shows one probability for a choice.** Where a later step of a run had changed what a model read, Explain gave the probability that the run used and, beside it, others worked out from the run's end. For such a choice it now shows the run's alone and says why, and `choicegraph explain` of one choice does the same. In Brisbane these are rides to and from school; with shadow prices of the `simulation` method, some choices of work and school places. Brisbane's ride models also find a parent's work after the tours are numbered again, which had shown the parent as not working that day. **Choices do not change**.
- **The "If only" chart of one choice changes only what is theirs.** Explain gave the new value to everyone of the home, so "if only age changed" also set the parent's age to the child's, and the dot marked "as it is" could differ from the probability beside it by tens of points. A number of a zone now changes only at their zone. The dot also has a point of its own, where it sat on the nearest one. **Choices do not change**.
- **Check the input data before a run.** **Check the data** on Project › Input tables and Skims does what `choicegraph check --data` does, and lists the problems, warnings and notes. A scenario with other data can be picked, and the Run tab leads there ([Check the data](docs/ui-project.md#check-the-data)).
- **The maps have less on them.** One layers button, at the top right, holds the base maps and **Car trips on roads**. The button that shows all of the map comes once you have moved it, and the credits take one line, with the rest behind **ⓘ**. Explain's map has no clock or hint any more, as the timeline under it says the time. On a phone, pinch or tap twice to come nearer.
- **An AI chat runs several seeds.** Ask how sure a forecast is, and `run_scenario` runs the model several times on each side with other random numbers, in `runs/base_seeds` and `runs/NAME_seeds`, and gives each change the range of those runs ([How sure is it?](docs/ai-chat.md#how-sure-is-it)).
- **An AI chat keeps the runs of several seeds that you made.** When `runs/base` held several seeds, asking the chat for a scenario replaced it with one run. Now the scenario is run with the same seeds, and `about_project` says how many households such a run holds.
- **You can let an AI chat see records of a survey.** `choicegraph mcp PROJECT --share-survey NAME` gives it at most 50 records of that survey to a question, without ids or zones, and its shares of any group; it is off unless you say so, and on for the open survey of the Brisbane example ([Records of a survey](docs/ai-chat-fit.md#records-of-a-survey)).
- **An AI chat is not told of single households, persons or places, and says why.** A group that goes by an id or a zone, a group of fewer than 20, a row, road or line with fewer than 20 behind it, a smallest or largest value and the folders of your computer stay on your computer. The answer says what was left out and why, the chart in the chat says it too, and the app shows all of it. Before, some of these reached the chat ([What the AI sees](docs/ai-chat.md#what-the-ai-sees)).
- **The agent skills are six, and say how to treat people's records.** `choicegraph-projects` is now three: `choicegraph-projects` to set up and run, `choicegraph-scenarios` for what-if questions and studies, and `choicegraph-calibrate` to calibrate, estimate and validate. A small job loads far less, and "When a run fails" comes early. An agent is asked to read only the columns it needs of a survey, to show no rows, and to agree on targets and ranges with you before it calibrates or estimates. Run `choicegraph skills install` again to get them ([Agent skills](docs/agent-skills.md)).

### Scenarios

- **Another shadow pricing method on a model's page starts from its own defaults.** It kept the settings before that both methods take, so MTC's 10 iterations of Simulation held Expected demand to 10 instead of 200. Values that you set yourself stay.
- **The app picks a scenario's shadow pricing method.** On Scenarios, press Change something else, then Shadow pricing, and pick the method in the scenario's column, with no file to edit ([Try another method](docs/models/shadow-pricing.md#try-another-method)).
- **Many scenarios fit on the Scenarios page.** From seven on, a list beside the sheet has the tree of all of them. It folds and can be searched, and only the scenarios that are ticked have a column. Rows that none of them changes are one line. With fewer, **Choose scenarios** opens the list ([Many scenarios](docs/ui-scenarios.md#many-scenarios)).
- **On a phone, the first tap on Make it counts.** The button beside the name of a new scenario or study moved from under the tap.
- **The app offers every shadow pricing method of the extension in a project that extends no starter.** Its step settings had Expected demand alone there.

### Roads and transit

- **Explain can draw car trips on the roads.** In a run that assigns its trips, **Car trips on roads**, in the layers button of the map, puts a household's car trips on the most used roads between their zones, and a click on a trip shows the other ways with their shares of the drivers. It works in the no-install version and without AequilibraE too ([One household's car trips](docs/ui-roads.md#one-households-car-trips)).
- **Turns can take time or be banned.** `turns: {minutes: ..., banned: ...}` in `aequilibrae.assign` and `aequilibrae.free_flow` names columns of a new table, `turns`, such as the wait to turn across the traffic. Drivers choose their paths by it, and the time skims have it ([Turns](docs/extensions/aequilibrae.md#turns)).
- **A line can take other minutes in each period.** With a column `minutes_<period>` in `transit_segments`, the transit skims and the transit assignment use it in place of `minutes`.
- **Brisbane's roads have traffic lights.** Cars wait at 2,561 junctions that OpenStreetMap says have lights, longer by day than in the evening, and 2,908 right turns wait for an arrow of their own. The waits come from a handbook. Buses take the minutes of their time of day, and a run now says who rides each line. **Results change** in this example ([Who waits at the lights](docs/brisbane-roads.md#who-waits-at-the-lights)).
- **An empty road can take another time in each period.** `{period}` works in the column names of `links:` and `bpr:` too, such as `time: "time_{period}"`.

### Running

- **The memory estimate counts the skim values that a run keeps.** When the skims do not fit in memory, each process keeps the values of its trips, which the estimate left out: for the whole of San Diego it said 21.8 GB and the run used 28.2 GB. Such a run now says how much each process keeps, and may pick more blocks or fewer at once. **Choices do not change**.

## 0.7.0 (2027-01-01)

### Results that change

No starter chooses otherwise than with 0.6.0. A `method:` of shadow prices that a project names now starts from its own defaults, not from the settings of the spec's method, so such a project can choose otherwise.

### Scenarios and large runs

- **A scenario runs only the steps from its change on.** It takes the ones before from the run that it starts from, `runs/base` or that of the scenario it extends, with the same results as a run of every step. The first line says so, such as `taking 33 of 45 steps from runs/base`.
  When the inputs, the skims, the project's Python or choicegraph changed since, every step runs and the line says why. `--cold` runs every step. Studies, goal seek and What did what take steps in the same way ([What a scenario takes from its base](docs/scenario-reuse.md)).
- **A scenario can find shadow prices by another method.** `steps: {school_location: {shadow_pricing: {method: expected}}}` in a scenario's file, as in project.yaml, so two methods can be compared in one project. Studies, blocks and scenarios that extend it follow. `choicegraph compare`, the app and the AI chat say that
  two runs used different methods, and Who gains refuses them. A scenario changes nothing else of a step, and the app shows the setting without editing it ([Try another method](docs/models/shadow-pricing.md#try-another-method)).
- **A `method:` of shadow prices starts from its own defaults.** In `steps:`, a `shadow_pricing:` that names its method used to keep the settings of the spec's own method, so `method: expected` alone was refused in the MTC starter for its `fail_threshold`. **Results can differ** in a project that names the method the spec has and leaves out its other settings: write those too, or leave `method:` out.
- **The project's own run saves checkpoints after each stage by default**, and so does the run of a scenario that another one extends: `save: {checkpoints: auto}`. It takes some disk space; `none` turns it off. `stages` is new beside `all` and a list of steps ([Checkpoints as the run goes](docs/models/call.md#checkpoints-as-the-run-goes)).
- **A run in blocks makes checkpoints, and carries on from one.** A run with `--checkpoint`, or `save: {checkpoints: all}`, uses every core as any other. `choicegraph run --from` and **Only what changed** in the app carry on in any number of
  blocks, whatever the number of the run that they start from, with the same choices as a whole run. `--workers`, `--blocks` and `--memory` go with both ([Checkpoints of a run in blocks](docs/models/call.md#checkpoints-of-a-run-in-blocks)).
- **A run can keep each pass of a loop, to find why it does not settle.** `save: {passes: all}` (or a list, or `{last: N}`; `--option save.passes=all` for one run) saves each pass in `state/passes/<k>/`, with its tables, choices, trips and road times, and writes
  `outputs/loop_changes.csv`, the share of each model's choices that changed from the pass before, and `loop_trips_moved.csv`. `choicegraph explain RUN MODEL --pass K` explains a choice as that pass made it. It works in blocks too ([Look inside each pass](docs/models/loops.md#look-inside-each-pass)).
- **A run whose skims do not fit in memory waits far less for the disk.** Every chunk of a step used to look up its few cells in every matrix again, one page of the disk after another. A step now reads each matrix once and keeps the values that its own trips need, in at most `chunk_mb` more memory for each process.
  Scheduling and mode choice gain most. The choices are the same, and so are runs whose skims fit in memory ([Chunks](docs/workers-memory-chunks.md#chunks-chunk_mb)).
- **A run learns how much memory a block of your project takes.** A finished run in blocks keeps what its busiest block took, and the next run uses that and 15% more in place of the figure from the MTC region, which is well above what many projects take. So a small machine may run fewer and larger blocks ([Memory](docs/workers-memory-chunks.md#memory-memory)).
- **Explicit error terms are drawn faster where a choice has many alternatives.** Before working out an alternative's error term, a check sees whether it could still beat the second best, and skips it where it cannot. The choices and margins are the same. In our test, drawing alone was about twice
  as fast from 190 alternatives, and a whole run about 1% faster at best. Thanks to Pedro Camargo (#939).
- **A large machine runs more than 8 blocks at once.** With nothing set, a run takes up to half the logical processors, and never fewer than 8 or more than there are: 16 on 32, 25 on 50. Each block has the others' share as
  threads, and a small run takes fewer. Up to 17 logical processors nothing changes. No machine with more than 11 cores has been timed, so the gain is calculated ([What a run picks](docs/workers-memory-chunks.md#what-a-run-picks)).
- **A model step works in chunks of 512 MB, not 256 MB, unless `chunk_mb` says another.** Runs are a little faster and hold a little more memory at their peak. The choices are the same.

### Commands

- **A run that looks wrong says so.** choicegraph finds people crowded into a few zones by shadow prices on a small sample, a loop that stopped before it settled and households left out, and says what to do. `run` and `compare` print it as a warning, Results shows a line under the title,
  and an AI chat is told it before the numbers. A run that finds nothing says nothing. `state/shadow_prices/` has a column `balance`, and `outputs/loop.parquet` a column `until` ([A run that looks wrong](docs/run-output.md#a-run-that-looks-wrong)).
- **`choicegraph check --data` checks your data before a run.** It loads the input tables and skims as a run does, runs no model, and reports everything at once: rows that break `entities.yaml`, links to nothing, zones that the skims lack, and NaN, infinite or negative skim values that a run would not look at.
  It also names the columns that models read and nothing declares ([Check the data](docs/cli.md#check-the-data)).
- **A run stops on an infinite value.** A column with a type that held `inf` or `-inf` passed the input checks unless a `min:` or `max:` caught it. It now fails them.
- **`choicegraph lint` is now `choicegraph check`.** It checks the same things. The old name is gone. In Python, `choicegraph.core.lint` is `choicegraph.core.check`.
- **`choicegraph prune` frees the disk that runs take.** It lists what can go and what you lose with it, and deletes only what you ask for: failed runs, checkpoints, the tables and choices of finished runs, or whole runs.
  The space it says is the space it frees, counting files that runs share once. In the app it is the **Disk space** page of the Project tab ([Free disk space](docs/run-output.md#free-disk-space)).
- **`choicegraph benchmark` says how long a run of your project takes on your computer, and how much memory it needs.** It times whole runs, three by default, and reports the time, the run's own memory and the skims in memory. It refuses a computer on battery or busy ([benchmark](docs/cli.md#benchmark)).
- **`choicegraph tune` finds how many blocks to run at once on your computer.** It times a few numbers in some minutes and saves the best as `max_workers:` in local.yaml, a ceiling: small runs stay small and `--workers N` still orders N. Runs made at once share it, and on another number of cores it is not used ([Find the best number for your computer](docs/workers-memory-chunks.md#find-the-best-number-for-your-computer-tune)).
- **`choicegraph fetch` brings data files only.** Links and files whose name begins with a dot are left out, and to a folder outside the project it writes only files of data, such as `.csv`, `.parquet`, `.omx` and `.geojson`. It names what it
  leaves out ([fetch](docs/cli.md#fetch)).
- **A list can be a constant.** `constants.yaml` takes a list of numbers or words, such as `nonmotorized: [WALK, BIKE]`, and a formula asks `trip.mode in c.nonmotorized` or `not in`. The app's **Add a constant** and a scenario's box take a list with or without its brackets. A scenario can give it another list, and `choicegraph status` marks the steps
  that read it. `choicegraph import activitysim` keeps the names of the lists that its specs and formulas ask about, such as `TRANSIT_MODES` and `HHT_FAMILY`, where it wrote their members out ([Lists](docs/models/inputs.md#lists)).

### The app and the AI chat

- **The maps have less on them.** One layers button, at the top right, holds the base maps and **Car trips on roads**. The button that shows all of the map comes once you have moved it, and the credits take one line, with the rest behind **ⓘ**. Explain's map has no clock or hint any more, as the timeline under it says the time. On a phone, pinch or tap twice to come nearer.
- **Explain shows why a group chose an alternative more than others, for every model.** **A whole model** lists the share of each alternative and the groups that chose it most, by what the model goes by, such as income, cars or the hour. Click a group, and bars go from the share of everyone to its own, part by part of the utility, each with its coefficients.
  It works for every kind of run, not only with `method: eet`. The slider that made one part count for more or less is gone from the app; `choicegraph explain --what-if` still answers it ([Explain a whole model](docs/ui-whole-model.md)).
- **Explain draws the shares if only one thing changed.** The curve beside **Income**, or another number that the model goes by, gives everyone the same value, keeps all else as it was, and asks the model again. Rings show what each group chose in the run. One choice of one person has the same curve
  ([If only one thing changed](docs/ui-whole-model.md#if-only-one-thing-changed)).
- **A group of one whole number is called by it.** In Results, a first group with nobody but those with 0 said **Under 1**. It now says **0**.
- **The app opens the folder of your project.** The folder button beside the project's name opens it in Finder, File Explorer or the file manager of Linux, from any screen. **Settings files** has **Open folder** too, beside the path. Where the app runs on another computer, it gives you the path to copy
  ([Open the project's folder](docs/ui-project.md#open-the-projects-folder)).
- **The Run tab shows a study as one.** **Times of** lists a study once, with whether it is running, how many of its runs are done and **Stop**. A single run of it could stay picked, which said **finished** beside the study's count while its other runs still ran.
- **The map of Results stays where you moved it.** Choosing another **By zone of**, **Show** or choice model used to draw the whole region again. It now keeps your zoom and position, on the map of Who gains too.
- **Explain shows why the likeliest alternative was not chosen.** In a run with `method: eet`, **What was available** draws each alternative's utility as its deterministic part and its random draw, highest total first, with how far each
  is below the chosen one. **prob.** sorts by probability. A choice of a sampled zone opens on the sampled zones. **What would have changed it** is gone from the app; `choicegraph explain --what-if` still answers it ([One choice](docs/ui-results.md#one-choice)).
- **Explain opens a random household.** **Random**, beside **Find a household**, opens any household of the run, each as likely as the others, to see what an ordinary day in it looks like. The words of both buttons are now level with their icons ([Find a household](docs/ui-results.md#find-a-household)).
- **What people could choose counts alternatives from the probability that you pick.** One row, **Count alternatives with a probability of**: **any** (all that were available), **1%+**, **5%+**, **10%+** or **20%+** ([What people could choose](docs/ui-results.md#what-people-could-choose)).
- **The lines under How look like those on the map.** In one person's day in Explain, the line of walk is dotted, of bike dashed, of car solid and of transit double, as the map draws those trips. On a phone, "chosen later" beside the hours is no longer cut off.
- **The app says what a first run waits for, and Explain brings its own map.** While a first run gets the models ready, which can take a minute or two, the Run tab says so. Where the shapes of the zones are not on this machine, Explain has **Get it** beside the reason. A download that
  ended within half a second could leave its note standing, and no longer does.
- **A new project can start from any example, and downloads its data by itself.** The first page of the app and `choicegraph new --from` offer Brisbane with road traffic,
  estimations and calibrations, the MTC loop and ActivitySim's examples beside the two starters. In the app the button says the size, and the download starts when the project is made.
  `choicegraph fetch --all --run` does it from a terminal ([A new project](docs/ui-start.md#a-new-project)).
- **The card of a road shows which piece of the list's row it is.** A row of the list of Roads adds up the links that join under one name, and a click opens one of them, so a road could show -8.8% in the list and -17.7% on its card without a word.
  The card now draws the small shape of them all, with the picked piece in black and the others in green, and says the number of both. The map marks them in the same colours ([Click a road or a line](docs/ui-roads.md#click-a-road-or-a-line)).
- **The top of the app takes two rows on a phone, whatever the project is called.** With a name as long as `brisbane`, "No problems" and Help fell to a row of their own. Help now stands beside the name, a long name is
  shortened, and problems are counted there only when there are some. A long name no longer cuts off Help in a window 1,280 pixels wide.
- **The app says to open only projects that you trust** where you pick a folder, as a project can run code. [SECURITY.md](https://github.com/asiripanich/choicegraph/blob/main/SECURITY.md) says how to report a weakness in private.
- **The range of a change says what it holds.** It holds the average change of many runs 95 times in 100. `compare`, the app, the AI chat and the docs used to say so of the change in any other run, which falls in it less often, about 86 times in 100 in a test. No range is
  worked out otherwise. Where no household changed a row, it says `none changed` in place of a range with no width. [How sure is a forecast?](docs/how-sure.md#how-to-read-it) explains the method with a picture and a test of 40 seeds.
- **The app that `choicegraph ui` opens is called the installed app, and the one on this site the no-install version.** The docs, Help and the messages used to say "the browser app" and "in a browser tab". The first lines of
  [Try it in your browser](docs/in-your-browser.md) say that everything runs on your own computer. The command, the settings and the addresses of the pages are the same.
- **The Project tab of the app is grouped by what you came to do.** Its pages stand under Inputs, Model, Runs and Files. The number of households, the memory and the cores are on one page, constants are beside options, and a folder is beside the files that it holds.
  A setting that stays on this computer has a badge that says so ([Project settings](docs/ui-project.md)).
- **The list at the left of Results says what to look at, and a choice model has tabs for how.** **Whole run** has Overview, Roads, Transit, Who gains and Run details, each where a run has it. Roads and Transit say how much more or less is driven, and how many more or fewer
  get on, over the whole day. Choice models and Summaries stand under it, and each has only the tabs that can show it: Choices, Options, Map and Effect of each change. Network is no longer a tab, and **Who and what to count** stands above the tabs. The addresses of the views are
  the same ([Results](docs/ui-results.md#results)).
- **The app, its Help, the docs and the AI chat use the words of activity-based modelling.** Coefficients (were numbers), alternatives (options), choice models (decisions), Individual and Interactions (Each person and Together), Multinomial logit and Nested logit (Plain and
  With nests), Shadow pricing and Zone capacity (Make everyone fit and Places in a zone), Checkpoints (Places to carry on from), Volume / capacity (How full), Effect of each change (What did what), New uncertainty study, Goal seek (Find a value). A calibration has Targets, Coefficients to adjust and
  Method. The switch over a model has Labels, Names and YAML. A run gives simulated choices or probabilities, and Explain names each choice by its model. `asks:` in a `words.yaml` still gives such a name. No setting, command or file is renamed.
- **Who uses a road or a line, with a likely range.** The card of a road or a transit line that you pick has a range beside each group's share, as **39%, likely 26 to 54%**: the range holds the share that a run of every
  household would give, about 95 times in 100 ([Who uses it](docs/ui-roads.md#who-uses-it)).
- **Who uses it says when there are too few sampled trips to tell.** Where no road has enough at the time shown, the key and the list say so, and offer the whole day if that has enough. In the dark look, such roads are no longer
  nearly black on the map and nearly white in the key ([Who uses it](docs/ui-roads.md#who-uses-it)).
- **Explain lists every choice in the order it was made.** Those with no real alternative, a chance of nearly 100%, stood folded at the end of their group. Each now stands in its place, in grey
  ([One person](docs/ui-results.md#one-person)).
- **An AI chat says who gains, and which change did what.** Ask who is better or worse off, and `choicegraph mcp` answers with dollars and minutes a day for each group. Ask which of a scenario's changes mattered, and it makes the runs that tell them apart and gives each its share. Both come with a chart ([Ask from an AI chat](docs/ai-chat.md#who-gains-and-which-change-did-what)).
- **One page shows what each way in can do.** [What you can do, and where](docs/features.md) has a row for each thing to do, and says for Python, the command line, the app and the AI chat whether it can, cannot yet, or is meant not to.

### Try it in your browser, and the examples

- **The no-install version runs several seeds.** **Runs with other seeds** is in its Run form, with no limit: the runs go one after the other, and Results pairs them and shows their range.
  Before they start, the form says about how long they take. A saved run there takes about a tenth of the memory that it took ([Several seeds, for a range](docs/in-your-browser.md#several-seeds-for-a-range)).
- **Brisbane with all its zones runs in the no-install version.** On a computer, the list of examples has **Brisbane, all zones**: 2,121 zones and 20,000 homes, without road traffic. Its 57 MB of data come from [choicegraph-data](https://github.com/asiripanich/choicegraph-data),
  and the browser keeps them for the next visit. A phone gets the small Brisbane ([Brisbane with all its zones](docs/in-your-browser.md#brisbane-all-zones)).
- **The no-install version has an example with road traffic.** On a computer, **San Francisco Bay Area, with road traffic** puts the car trips on MTC's 2015 roads with AequilibraE, and gives the slower times back to
  the models until the trips settle. A phone shows its saved run. Its traffic is made up. The docs site serves AequilibraE 2.0.0 for it, compiled from the source on PyPI with three lines changed
  ([Traffic on the roads](docs/in-your-browser.md#traffic-on-the-roads)).
- **A map can be of larger zones, when nobody has the shapes of the zones.** `of:` under `map:` in `project.yaml` names the column that says which larger zone each zone is in. The maps of the app draw the larger zones, colour
  them by all their zones together, and say so. ActivitySim's Southeast Michigan example has its map this way ([The shapes of the zones](docs/models/inputs.md#the-shapes-of-the-zones)).
- **ActivitySim's Washington example has a map with the shapes of its zones**, from the District of Columbia's open data, where the app had a dot for each ([Where the maps come from](docs/activitysim-models.md#where-the-maps-come-from)).
- **The MTC starter's data comes from ActivitySim 1.6.0**, not from its newest version of the day. The files are the same today.

### Repairs

- **Help keeps the word that you type as it opens.** A word typed in its box the moment that the panel appeared could be lost, as the panel then moved the keyboard to its heading.
- **The app no longer stops for a moment at a word with many spaces after it** in the box of a formula, and a coefficient's name with many spaces is read at once.
- **The app checks the name of a page file before it looks for it**, which matters on Windows.
- **The app no longer loses a click when an answer comes in the middle of it.** The answer could move the button away before the click ended. It now waits until the button is let go, for a second at most.
- **Who gains no longer names a file that is the same in both runs.** Where the base came from another computer, or from the examples of the no-install version, it could say "Windows.py is not in these numbers", though the scenario
  changed no such file.
- **The numbers under the colours of a zone map no longer run into each other.** From a thousand on the key writes them short, as `+2.5k`, `+10k` or `+1.5M`. The list beside the map and the map's own values are written in full, as before.

## 0.6.0 (2026-12-30)

### Results that change

No starter chooses otherwise than with 0.5.0. This does:

- **The Brisbane example.** A parent really drives the child to school, the day counts in half hours, the four ways by car are in one nest, and the mode of a trip knows what its tour is for. All its models are
  estimated and calibrated again. So is [the one that follows TASHA](docs/brisbane-tasha.md).

### Scenarios

- **A scenario can change something for one group of people.** `groups:` in its file names a [segment](docs/segments.md) of the project, and the skims times a number and the constants that these
  people read in place of everybody's: free transit from age 65, or cheaper driving for poorer households. It works for every model that reads them for a person, a tour or a trip, with no change
  to a spec and no copy of the skims, and nobody outside the group gets another number. `choicegraph lint` names the steps that go on with everybody's, and `choicegraph config` lists each
  number of a group ([For one group of people](docs/one-group.md)).
- **The Scenarios tab of the browser app changes a number for one group of people.** **For everybody**, under the name of a skim or a constant, lists the groups of the project. The one that you pick gets a row of its own,
  which says who has the number of another group and which steps go on with everybody's. Results names the group of a scenario, and **See these people** counts them alone
  ([For one group of people](docs/one-group.md#in-the-app)).
- **Who gains, What did what and the AI chat know the groups of a scenario.** `choicegraph compare NAME --benefits` and **Who gains** start with a line for each group and one for everybody else (`--by groups`).
  `--parts` and **What did what** take each number of a group as a change of its own. In an AI chat, a change can be for a group, and the new tool `name_group` adds one to `segments.yaml`
  ([For one group of people](docs/one-group.md#who-gains-and-what-each-change-did)).
- **The Scenarios tab of the browser app changes each number of a coefficient.** A coefficient with several numbers, such as one for each purpose, is one row: type one value for all of them, or open the row and
  type in the ones that differ. Where the numbers differ by two things, such as purpose and mode, they open as a table: a value or `×0.9` for a whole column, line or block, and copy and paste with a spreadsheet
  ([The numbers of one coefficient](docs/ui-scenarios.md#the-numbers-of-one-coefficient)).
- **One number of a coefficient can differ from the value for all**, in a scenario and in `project.yaml`: `coef_ivt[*]: -0.02` with `coef_ivt[work]: -0.03`. The more exact one counts, and so does a row of the CSV beside them.
  It stopped with "given twice" ([Changing a few coefficients](docs/concepts/changing-a-project.md#changing-a-few-coefficients)).
- **A scenario can bring its own copy of a model.** `specs: car_nest` names a folder beside the scenario's file, laid out as the project's `packages/`, with the specs and coefficients that the run reads in place of the
  project's: another term, another nest or another attribute. Every step and logsum that reads the model gets it, the saved run keeps it, and a scenario that starts from it has it too, so a policy is compared on the
  same model. The steps stay the project's ([With terms of its own](docs/other-terms.md)).

### Estimation and calibration

- **Several ways to write a model can be fitted to one survey and compared, and one of them made the project's.** A *specification* is a copy of a model with other terms, nests or attributes, in
  `estimations/NAME/specifications/`. `choicegraph estimate NAME --new SPEC` makes one, `--specification SPEC` fits it, and `--compare` says which explains better what people chose, with BIC and a test (a likelihood ratio when one is a
  special case of the other, else Vuong's test). `--specification SPEC --accept` puts it in place of the project's model, keeps the old one, and lists what to fit, calibrate and run again. `--keep-as SCENARIO` makes it a scenario.
  The estimation page of the app does all of it under **Specifications**, and tries one in a run first ([Compare specifications](docs/compare-specifications.md)).
- **A calibration of schedules solves about three times as fast.** For a model that chooses in rounds, such as one that schedules the tours of a person one after another, each step of the solve also worked out why every tour chose as it did, and
  threw that away. A step for the half hours of Brisbane's tours took 4.6 seconds and takes 1.5 (20,000 homes, 4 cores). The probabilities are the same.
- **`choicegraph calibrate` can aim at traffic counts**: `counts: FILE.csv` under a target, with a row for each link and period, stands beside the vehicles that the road
  assignment puts there. `by:` adds the rows up, such as over a line across several roads, `error` says how sure a count is, and `objective: false` keeps some counts back to see whether the
  model came nearer to them too ([Calibrate to traffic counts](docs/calibration-counts.md)). Tried on made-up counts only so far.

### The browser app and the AI chat

- **The browser app has a short address, [cg.amarin.dev/app](https://cg.amarin.dev/app/).** `cg.amarin.dev/app/?example=brisbane` starts with Brisbane. The long addresses still work ([Run a model in your browser](docs/in-your-browser.md)).
- **The heading of a household on the Explain tab is shorter.** A figure with a number stands for the adults, a child with a balloon for the children, and the place follows, so more of its people fit beside it. A pointer over it, and a screen reader, get the whole sentence, such as *3 adults and 2 children in zone 13* ([Explain](docs/ui-results.md#explain)).
- **The browser app says No problems found when `choicegraph lint` finds nothing wrong**, in place of Every step fits, which read like the fit of an estimation. A step says No problems or how many it has ([The browser app](docs/ui.md)).
- **Help on every screen of the browser app.** **? Help** at the top right, or the `?` key, opens a panel beside the work. It says what you can do on the screen that is open, in a few short lines, with its video, which plays large over the page, and
  a link to its section of the docs. Its box searches all screens. Pictures and videos come from the docs' site and from GitHub, and only while the panel is open ([Help](docs/ui-help.md)).
- **Estimate and Calibrate say what to press next.** A box at the top of their pages has the five steps, where you are in them, one line on what to do now, and one button for it: **Start the fit**, for example, and then **Run with them**.
  **Show me where** goes to what is still empty. **Make the estimation**, **Make the calibration** and **Start the calibration** moved there from the end of their pages ([Estimate in the app](docs/ui-estimate.md)).
- **Point at a name in a formula to see how the model works it out.** A term such as `jobs_auPkRetail` is only a name, and its formula, under `attributes:` or `prepare:`, showed once the row was opened. In the browser app such a name now has
  a dotted line under it, and its formula shows beside it when you point at it, or tap it on a phone. Where options have their own, it says which has what. **Find a term** looks in these formulas too ([Reading a model](docs/ui.md#reading-a-model)).
- **The browser app writes the whole utility of each option in one line.** On the **Attributes** tab, Brisbane's *Reach by car* read `by_car = places`, and the car minutes that count against those places were in the term, on the **Utility** tab.
  Under each option the app now shows *places × exp(−minutes by car / 10)*: its terms added up, the numbers in place of the names of the coefficients, and nothing of a term that is 0 for it. A long one shows its first terms, and all of them when asked
  ([The whole utility of an option](docs/ui-model.md#the-whole-utility-of-an-option)).
- **The browser app has a dark look.** It is light or dark as the computer is, and the half circle beside **? Help** picks one for good: **As this device**, **Light** or **Dark**. On a phone the choice is at the foot of the Help panel. Tables, charts, the graph
  and the maps have colours of their own for it, in `choicegraph ui` and in a browser tab. **Quiet** under **Base map** is as the app is, and the other look of it is beside it ([Light or dark](docs/ui-look.md)).
- **The browser app says which step uses a number.** A model's page listed every row of its coefficients file that none of its terms names under *numbers no term uses*, also one that another step reads from the same file, such as the two walking
  numbers that the peak accessibility step shares with the off-peak one. Such a number is now listed apart, with **Used by** and the step, and has no **Delete** button, which would have broken that step. *No term uses* is now only for numbers
  that nothing in the project reads ([The browser app](docs/ui.md)).
- **ActivitySim's Atlanta and Seattle examples have maps of their zones.** Their data give each zone a number and no place, so the browser app had no map for them. `examples/activitysim/build.py` and the
  examples in the browser tab now get the shapes from the agencies that drew them, and check them against the sizes in the zones table ([Where the maps come from](docs/activitysim-models.md#where-the-maps-come-from)).
- **The browser app shows the logo of choicegraph** at the top left, on the first page too, where a plain square in its colours stood. It has the mark of the docs' logo, one for a light page and one for a dark one.
- **The numbers that an estimation fits are a table.** The Estimate page listed them by the names of the files, such as *School_location: \*: Km 0 2, 0, -*. Each model now has a table: a row for each number in words, a column for each segment
  or option by its name, and a tick for what is fitted. Without a tick, a number keeps its value, so one part of the page does what two did. A model imported from ActivitySim opens sooner: 0.5 seconds in place of 5 for five models of
  its MTC example, as a file that names thousands of numbers one by one is read much faster, in `choicegraph estimate` too. The Brisbane example has words for its numbers ([Estimate in the app](docs/ui-estimate.md#say-which-numbers-are-fitted)).
- **An edit on the Estimate page shows at once.** On a project as large as the Brisbane example, **Take out**, **Earlier**, **Later** and every other edit of an estimation took about 14 seconds to show, with no sign that the press was taken, as the whole
  project was read again several times. What is taken out, put in or moved now shows in less than 0.1 seconds, and the rest of the page follows within half a second. An edit that is refused is put back, with the reason in sight wherever the page
  stands. An edit of a calibration no longer has the project read again either. The **Name** box of **Another specification** holds a whole name.
- **A quiet map under every map of the browser app.** It is there at first, where the zones say where on the earth they are, and asks openfreemap.org for the place in sight; pick **None** and nobody is asked. **Base map** takes the place of **Streets** and offers five: none, a quiet map in light or dark, OpenStreetMap, or the address of a map
  of your own. The quiet one is painted from OpenFreeMap's open tiles for any place, with more streets and names as you zoom in. It works in a browser tab, on a phone and in the map of an AI chat too, and needs the internet
  while you look.
  No result changes ([A map under the results](docs/ui-base-map.md)).
- **An AI chat shows roads and transit lines on a map.** Ask which roads are full or which lines gain riders, and a map comes into the chat of a program that can show one: zoom it, click a road or a line, and pick
  another time of day. It has the look of the browser app's own, and no numbers by zone or of fewer than 20 vehicles or riders ([Roads and lines on a map](docs/ai-chat.md#roads-and-lines-on-a-map)).
- **An AI chat opens the browser app straight on a map.** Ask it for a road, a transit line or where people change, and the app opens on that map, close to the road or line, in the time of day that you named
  ([Straight to a map](docs/ai-chat.md#straight-to-a-map)).
- **The page that runs in your browser has a second example, Brisbane.** The list **Example** on the black bar picks it: 327 suburbs and 5,000 homes, with the calibrated models of `examples/brisbane`, three policies to
  try, and two estimations on 5,000 homes of the travel survey. It leaves out the traffic on the roads, and too few people walk there ([Seven examples](docs/in-your-browser.md#two-examples)).
  `python examples/brisbane/small.py` cuts its data from the whole example.
- **Estimate it works in that page.** An estimation could not start inside a browser tab, where no program starts another. It now runs beside the app, as a run does. A CSV file of 1 MB or more stopped the app there, and is read.
- **Who gains works in that page**, for the scenarios of both examples, with the numbers of an installed choicegraph. It said "emscripten does not support processes", as it starts a second Python on a computer. In a narrow window
  the black bar no longer takes half of the page.
- **The page that runs in your browser has five of ActivitySim's own examples.** The list **Example** on the black bar has San Francisco with vehicles, Atlanta, Washington, Seattle and Southeast Michigan, each with 2,000 or 5,000 homes and
  a policy to try. Each is a small part of its region and says nothing about the whole ([ActivitySim's examples](docs/in-your-browser.md#activitysims-examples)).
- **The Explain tab of the browser app begins with what a choice became, where a later step changed it.** A child whom a parent drives to school stood under the heading **School bus**, the mode that the child's own trip had chosen,
  while the timeline showed a car. The heading is now **Shared car, 2**, with why it changed, and below it stands what the child would have chosen alone, with its chance. It is the same for a place, an hour or a number of stops,
  and a trip leads to the choice of its place also where that was changed. A project says why its own step changes a choice under `changes:` of its `words.yaml` ([One choice](docs/ui-results.md#one-choice)).
- **`choicegraph explain` says what a choice became, where a later step changed it.** It said that this child took the school bus, and nothing of the car. The answer now begins with what the run ended with and the step that did it. An answer
  about many choices, `--shares` too, has a note with how many of them a later step changed ([When a later step changed the choice](docs/explain.md#when-a-later-step-changed-the-choice)).
- **A parent and the children in the car are drawn together under Explain.** A run knows the hour of a trip, and the page picks the minute. It did so for each person alone, so a mother left at 6:05 and the son she
  drives to school at 6:40. They now leave and arrive at the same minute on the timeline, on the map and as the day plays, also in the runs that you have. No result changes.
- **The browser app says which version it is, and the app in your browser opens the others.** Beside its name stands the number of a release, or `dev` and the commit, linked to it on GitHub. In the app in your browser a click on it
  lists the releases that have that page. Each opens in a new tab, so what you changed stays ([Which version you are on](docs/in-your-browser.md#which-version-you-are-on)).
- **A schedule that counts in half hours shows the clock in the browser app.** With a derived column such as `clock: depart / 2` on the trips, the page of a scheduling model writes 8, 8:30 and 9 over its columns, and says
  "for each half hour later" ([Schedules](docs/ui.md#schedules)).
- **What picks a segment and what changes how formulas show no longer look the same in the browser app.** The buttons over a model's table say what they pick, such as **Purpose** or **Person type**, and the chosen one is violet.
  **Words**, **Names** and **Text** are a small grey switch in the head of the table, beside **Term**, and stay in sight as the table scrolls. What the colours mean stands in the bar under the table. On a phone each kind of
  segment is one row that scrolls sideways ([Reading a model](docs/ui.md#reading-a-model)).
- **A skim has a picture of its own in a formula:** two pins and the way between them, as it says something of the way from one zone to another. It had a clock, also where it is a distance or a cost.

### The examples

- **In the Brisbane example a parent really drives the child to school.** Each child under 18 goes with a parent on the way to work, with a parent who drives only for it, or with nobody of the home,
  there and back. Two new models choose it, after the hours of the school and before the hours of work, so work fits around it, brothers and sisters share the car, and the car is out with that parent. For 92 of 100 rides of children to and from school someone of the home is on the road at that time. It was 37, and the survey has 96.
  The example is estimated and calibrated again, with a stage of its own for these rides ([Who takes the children to school?](docs/brisbane-lifts.md)).
- **The Brisbane example counts its day in half hours, and its mode choice is better in two ways.** A tour leaves in one of 40 half hours, and a school that starts 30 minutes later moves the whole
  morning by one of them. Whoever takes a child home fetches the child after dropping them off: before, a few rides had it the other way round. The four ways by car are in one nest, so whoever can't have the car rides
  with somebody more often than they take the bus. And the mode of each trip knows what the tour is for, in six groups. Each of these explains the survey clearly better. All the models are estimated and calibrated again
  ([The day counts in half hours](docs/brisbane-estimates.md#the-day-counts-in-half-hours), [The ways by car are in a nest](docs/brisbane-estimates.md#the-ways-by-car-are-in-a-nest)).
- **Two policies for schools to try in Brisbane.** `walk_to_school_km` keeps the pupils who live nearer than that out of the car, and `primary_schools_later` and `high_schools_later` move the school day of these schools by 15 minutes to an hour.
  A file of zones, `school_times`, moves it for some schools only. `calibrated/scenarios/` has one of each ([What a planner can try](docs/brisbane-lifts.md#what-a-planner-can-try)).
- **ActivitySim's models can be read in the repository.** `examples/activitysim/NAME/model/` has the converted specs, coefficients and settings of
  MTC, MTC extended, ARC, MWCOG, PSRC and SEMCOG, without any data ([Read a model without building it](docs/activitysim-models.md#read-a-model-without-building-it)).
- **The four MTC examples are in one folder, `examples/mtc`.** `mtc_small` is now `examples/mtc/loop`, `mtc_region` is `examples/mtc/loop-region`, `mtc_estimation` is `examples/mtc/estimate`
  and `mtc_segments` is `examples/mtc/shares`. The new [`examples/README.md`](https://github.com/asiripanich/choicegraph/tree/main/examples#readme) says which example to open for what. A run of the small loop is now of a project named
  `loop`, and of the fractional one `shares`. No choice changes.
- **The mandatory tour steps have a group of their own.** In the Brisbane example and the MTC and SANDAG starters, how many work and school tours a person makes, and when, moved from the stage `daily_pattern` to
  `mandatory_tours`; `daily_pattern` holds the day pattern (`cdap`) alone, so a `run:` that names `activitysim.daily_pattern` by itself runs only that. No result changes.
- **`choicegraph fetch` downloads a project's data.** An entry of `fetch:` in `project.yaml` can give the address of an archive (`from:`) and its checksum (`sha256:`) in place of a command. `choicegraph fetch` and **Get it** in the browser app
  bring the files that are missing, go on with a download that broke off, and refuse a file with another checksum. `choicegraph lint` says when the files on this computer are of an older archive than the project names
  ([Say where the files come from](docs/models/inputs.md#say-where-the-files-come-from)). The data of the
  Brisbane example come this way, ready-made, from [a repository of their own](https://github.com/asiripanich/choicegraph-data).
- **The accessibility model of the Brisbane example is one formula.** Its three options, by car, by transit and on foot, share `places * exp(-travel / p.reach[alt])`, and each says how far a place is for it, where each had a formula of its own
  and an attribute that switched it on. The coefficients `car_minutes`, `transit_minutes` and `walk_km` are now the columns of `reach`. The choices are the same.

### Installing

- **choicegraph needs Polars 2.2 or later, below 3.** It accepted 1.36.1 and later, while its tests run on 2.2.0. The choices are the same. A run of 500,000 households of the MTC starter took 4.2 GB
  at its highest with Polars 2.2.0, and 7.2 GB with 1.36.1.

### Repairs

- **A choice among tens of thousands of zones no longer takes more memory with each chunk of choosers.** Each chunk kept a list of every zone until the step ended. The parking location of the
  whole of SANDAG has 24,333 zones and 14,000 chunks, so that came to 2.7 GB for each process, and the run stopped there.
- **Processes that compile the same loop at the same moment no longer mix up what Numba keeps.** The kept machine code of a skim lookup could then stand under the types of another, and every run that used it stopped with
  `can't unbox array from PyObject into native value` until the cache folder was deleted. This was rare. A cache that is mixed up already mends itself: what does not fit is compiled again.
- **`choicegraph compare NAME --benefits` says which way the money goes and which way the minutes.** Where some gain and others lose, all together can lose money and gain time, as money is worth less to those
  who have more of it. It said "lose $0.01 a day on average, worth 1.2 minutes" where they gain 1.2 minutes. The page **Who gains** of the browser app had the sign right, and now says it in words too.
- **Who gains names what its amounts don't count.** They come from the mode choice of trips, so a policy that acts on another choice alone, such as Brisbane's `walk_to_school` (who may be driven) and `high_schools_later` (when school
  starts), read "Households neither gain nor lose". The page and `choicegraph compare NAME --benefits` now say that this can't be told, and which change it is. A scenario that also changes a cost or a time keeps its amounts, with
  a line above them for what is left out ([What only another choice reads](docs/who-gains.md#what-only-another-choice-reads)).
- **A calibration can count a person's tours without those that an earlier step made**, such as a parent's tours only to take a child to school (`isnull(school_escort_direction)`). It said that no model writes a column that the
  count reads ([All limitations](docs/calibration-file.md#all-limitations)).
- **A calibration whose passes run a loop** with the calibrated model as its first step stopped after the first pass: "stopped inside a loop before ...". It runs.
- **A calibration stopped with Ctrl-C at an unlucky moment can always be carried on.** Stopped in the instant that it wrote the scenario of a pass, it left an empty `scenarios/NAME.yaml`. Every later calibration of that name,
  and `--resume`, then said that the project has a scenario of its own there, until the file was deleted.
- **A model of persons can read the logsum of a model of tours for each of its alternatives.** With `logsums:` and an input that differs by alternative it stopped with `KeyError: 'tours'`.
- **What they could choose opens on the decision with the most rules on who has an option.** A rule that holds for many options counts once. It counted the options, so a model such as `stop_frequency`, with fifteen options
  under three rules, came before the choice of a mode.
- **What an edit wrote shows in the browser app with its answer, not before it.** A new nest could show while the options that it was made of were still picked, so that the next move took them along and was refused.
- **An edit in the browser app no longer gives way for a moment to what was read before it.** On a slow machine, an older answer could come after the next edit: the number that had just been typed jumped back, and an **Undo**
  pressed then said "the change is not there any more".
- **A click made right after an edit is not lost in the browser app.** On a slow machine the keyboard could go back to what was edited while the next button was being pressed, such as **Delete**: its form
  closed and nothing happened.
- **A click on a grey decision says why it can't be shown.** In **What they could choose**, **On a map** and **What did what** of the browser app the reason was only in the small text that shows when the mouse rests on the name
  ([What people could choose](docs/ui-results.md#what-people-could-choose)).
- **The panel of a person on Explain always says the time that the clock shows.** A time set in the instant that the panel opened was missed: the clock said 4:00, and the panel where the person is at 8:44, until the clock moved
  again.
- **Getting a project's files in the browser app no longer warns of files that the project doesn't read.** After a good build of Brisbane's data, the app said that `tours`, `trips` and `joint_tour_participants` were still not there:
  `examples/brisbane/survey` reads them, and the project that was open does not. It now names only a file that the open project lacked before the command and still lacks.
- **A map of the browser app that came up empty in Safari is drawn again.** Safari can end the process that holds what a map shows, above all on a phone while another page is open, and the map was empty until somebody moved it. It now
  comes back as soon as the page is in sight.
- **The browser app says "Taken out of the run" only of a step that you took out.** A project that looked like the MTC starter, such as Brisbane, had steps of that starter there which it never had. They are under
  **Add a step**, now also those that need no file, such as `school_escort_tour_modes`. The app keeps a note of what it took out of a package of your own (`.choicegraph/taken_out.json`), so **Put back** is there after a
  restart, with the place that the step had ([Settings and run order](docs/ui.md#settings-and-run-order)).
- **The browser app edits a run order that is one list on one line.** In a package with `steps: [a, b, c]`, taking a step out or moving one stopped with `IndexError`. The step goes, moves and comes back in that line now.
- **The browser app opens a model whose alternatives are a grid of numbers**, such as `trip_departure_choice` of ActivitySim's model for Atlanta (`alternatives_from: {grid: ...}`). Its page said only `TypeError: unhashable type: 'dict'`.
- **The app no longer answers with an error while a file of the project changes.** On Windows it now and then said "Internal Server Error", as it read a file in the instant in which an edit, an undo or a fit replaced it or took it out. It now looks again.
- **Roads and transit has its map also where the network is much larger than the model.** `examples/mtc/loop` has 25 zones of downtown San Francisco and the roads of the whole Bay Area, and the browser app said that the nodes
  "are not where the zones are", as most of them are far from any zone. It now asks whether the zones have nodes near them, so a file in other coordinates is still refused.
- **Two specifications beside each other on the page of an estimation no longer stop now and then with an error.** The page asks for the list and for a pair at the same moment, and one could read the kept comparison while the other was still
  writing it. It is now written beside its place and put there whole.
- **A term can be dragged to the top of the table in Firefox.** Held over the head of the table, it found no row to land before, for a head whose height is no whole number of pixels.
- **A new number of a model gets the name that was typed.** Where half of the model's names begin with the same word, the list put that word in front. In MTC's workplace location `p.same_county` was offered as `dist_same_county`, and **Save**
  wrote `same_county`. A name that the app makes up begins with `coef_` where the others do, and no longer with `dist_` or `size_`.
- **The small buttons under a formula that is being written show all of their word.** Under **Go on with**, ×, +, − and / were cut off on the right, and `and` and `or` read `a..` and `o`.
- **`choicegraph list` shows the sample of the runs behind a question**, such as `choicegraph compare NAME --parts`. It said `all` also where they had 1,000 households.
- **A press on Replace the model is no longer lost.** Within two seconds of a fit, the page asks again what the replacement would write, and the button was off for that moment, so that a press just then did nothing and said nothing. The press now waits
  for the answer. **Make the scenario** and **Start the run** of a specification do the same.
- **The Estimate and Calibrate pages keep the reason why an edit was refused.** When the answer to the edit before it arrived later, the message went away, and the page took the edit back with nothing said.
- **The browser app tells the way there from the way back in an accessibility model.** `od.SOVTOLL_TIME + do.SOVTOLL_TIME` read "minutes by toll road + minutes by toll road". It now says "there" and "back", as in the other models, and
  the box that a formula is written in offers the columns of the zones and the skims there.
- **? Help is whole in a window about 1,150 pixels wide.** The header of the browser app was cut off at the right there.

## 0.5.0 (2026-12-29)

### Results that change

No starter chooses otherwise than with 0.4.0. These do:

- **A scenario with a `skims: times:` of its own**, in a project that has one too: the project's own scaling holds for the skims that the scenario does not name.
  Run the scenario again.
- **A calibration of a tour mode choice whose park and ride lots fill up**: it goes by what the run ends with, so it moves the coefficients to other values.
- **The Brisbane example**, which has its own traffic and shares its cars, and is estimated and calibrated again.
- **The rows of a large run's tables** can come in another order, as the run divides its households into blocks by itself. What each row says is the same.
- **The final tours of an ActivitySim project** have two more columns, `car_available` and `car`, which are blank without `with: {cars: ...}`.
- **The SANDAG starter** writes more columns in its final tables, and more summaries. It chooses the same.

### A range on every forecast

- **`choicegraph compare` gives every change its range from one run of each side.** Other random numbers, and other households like these, would leave the change in it
  95 times in 100. `?` marks a change that may be chance, and `*` a number that the households alone can't tell, such as traffic: run both sides with `--seeds 4` for its
  range. The range is in the Results tab of the browser app and in the CSVs too, as `<value>_low` and `<value>_high`, and `compare.json` says under `ranges` what it is worked out from. On 5,000 households
  93 to 95 of 100 changes lay in it, also with a road loop and with shadow prices ([How sure is a forecast?](docs/how-sure.md)).
- **`choicegraph estimate` writes `covariance.csv`**: how far each coefficient may be from its estimate, and which of them go together. `--accept` keeps it in the project, in
  `estimations/NAME/`.
- **A study can draw the coefficients that an estimation fitted**, all together and by the errors of the fit: `vary: {estimations: [modes, destinations]}`
  ([more](docs/studies.md#coefficients-that-you-estimated)). Its results have them as one input, *estimated coefficients*.
- **A study, or several scenarios or seeds, that was stopped could leave a run behind**: one that was just starting, on Windows or when `kill` reached the command alone, or
  those that took more than 3 s to stop in the browser app. The command that carried on then met that run in its folder, and said that one of its runs had failed.

### Scenarios and future years

- **The browser app has a Scenarios tab**: every scenario side by side in one sheet, a row for each constant, coefficient, skim, table or option that one of them changes. A cell is
  typed in, and emptied to have the project's value again. Scenarios are made, copied, renamed and deleted there, and comments in their files stay. A scenario that a run
  would not read says why ([Scenarios side by side](docs/ui-scenarios.md)).
- **A scenario can start from another one**, with `extends: 2050` in its file, and holds only what it changes. So a future year with its own people, land use and roads is one scenario, and each policy of
  that year is another. `choicegraph config` names the file of every value. A run starts from the road times and shadow prices of the run of the scenario that its own starts from, `choicegraph compare` puts it beside
  that run, and several at once go in that order ([Future years](docs/future-years.md)).
- **The Scenarios tab of the browser app draws the tree of scenarios over its columns**, and each value as a band, from the scenario that sets it over all that take it. After an edit it says which scenarios follow, and how many saved runs
  are out of date. A new scenario can take its data from a folder, such as `inputs/2050/`: each table gets the file of its name there. The rows of the input files say how many rows each has, and those of skim files how many matrices. A
  scenario can start from another one later on, be copied under another, and be deleted while others start from it: they keep their numbers, or go too ([Scenarios side by side](docs/ui-scenarios.md)).
- **Each run is compared with that of the scenario it starts from, also when there are several.** `choicegraph compare 2050,2050_dearer_driving` puts 2050 beside today and its policy beside 2050, in one table. So do the Results tab of the
  browser app, with its map, **Who gains** and the roads, **Compare them** after a run, and a study that runs both, draw by draw. `--base RUN`, or **Compared with** in the app, puts them all beside one run,
  and a run that was told to start from another one (`choicegraph run --base`) stands beside that one ([Future years](docs/future-years.md#run-and-compare)).
- **A comparison says when a scenario has other households**, such as a future year, and how many: "2050 has other households than base, 65,000 instead of 50,000". Totals hold that difference; shares, and numbers per household or person, do not.
  `run.json` says how many `households` a run had.
- **`choicegraph lint` and `choicegraph run` say when `sample:` is a number and the scenario has households of its own**: 5,000 is another share of them than of the project's, and `choicegraph compare` refuses such a pair. A percent, such as 10%, is the same share of both.
- **A scenario can be made the project**: `choicegraph promote 2050 --keep-as today`, or **Make it the project…** in the menu of a scenario in the browser app, with one Undo. What the project was is the scenario `today` then, and every
  scenario keeps its numbers: what each reads is compared before and after, and nothing is written when a number would be another one. The saved runs go along under their new names, so none has
  to run again, and a study runs `today` in place of 2050. The scenarios that started from the project start from `today`, or go on from the project with `--others follow` ([Make a scenario the project](docs/new-base.md)).
- **A scenario can be saved as a project of its own**: `choicegraph new ../bay_2050 --from . --scenario 2050`, or **Save as a project of its own…** in the same menu. The new folder has the project as 2050 is, with the scenarios that
  start from it. It reads the input files where they are, or gets a copy of those that it reads with `--with-inputs`. In a browser tab it is downloaded as a zip.
- **`description:` in `project.yaml`** says what the project is, over its column in the Scenarios tab. A description may be a whole number, such as `2050`, there and in a scenario.
- **A scenario's `skims: {times: ...}` goes over the project's own one skim at a time.** It took the place of all of it, so a scenario with faster transit lost what the project scales. A scenario that names its own skims still leaves the project's
  `times:` out.
- **A study runs a scenario whose name is a number**, such as `scenarios: [2050]`. It refused the number.
- **A study is made, run and read in the browser app.** It is a column of the Scenarios tab whose cells are ranges, such as `-20% to +50%`, `15 to 25, likely 18` or `sd 10%`, with
  the number of runs and the scenarios that it runs too. The Run tab starts it, says how many runs are done and about how long the others take, stops it, and carries on from the
  runs that are there ([Studies in the app](docs/ui-studies.md)).

### Who gains, what did what, and which value meets a goal

- **Who gains from a scenario, in dollars and minutes a day.** `choicegraph compare NAME --benefits` says what a scenario is worth to the households, for everyone and by income,
  or by any other column of the households and people with `--by`. The Results tab of the browser app has it as **Who gains**, by group and on a map, where a model has `benefits:`. It is the change of the
  logsum of the trip mode choice by the rule of a half, needs `method: eet`, and says what it leaves out ([Who gains, and how much](docs/who-gains.md)).
- **`benefits:` in a spec says how much utility a dollar and a minute are**, and `choicegraph lint` checks it by raising the skims that `check:` names. The trip mode choices of
  the MTC and SANDAG starters have it, and that of `examples/brisbane` in minutes ([Say what a dollar is worth](docs/who-gains.md#say-what-a-dollar-is-worth)).
- **`--option keep_shadow_prices=true` gives a scenario the shadow prices of its base run**, as they are, so that nobody changes where they work for the prices alone
  ([Keep the shadow prices](docs/who-gains.md#keep-the-shadow-prices)).
- **`cg.model(name, under=other_run)`** computes a model's utilities for one saved run's people with the skims, constants and coefficients of another
  ([The same people under another run](docs/models/call.md#the-same-people-under-another-run)).
- **How much each change of a scenario did.** When a scenario changes several things at once, `choicegraph compare NAME --parts` and **What did what** on the Results tab of the browser app
  make the few runs that tell the changes apart, and give each its share of the result with the range that chance leaves it. `parts:` in the scenario's file names the changes and
  puts some together ([What did what?](docs/what-did-what.md)).
- **`choicegraph find` finds the value of one number at which a result is what you want**: `choicegraph find costPerMile --between 18 73 --until 'trip_mode_choice[AUTO]' --is -5%`.
  Three values run at the same time, then one after another, each nearer. The answer has the range that chance leaves it, and `--keep` writes it as a scenario. Every run is
  kept, so a search that was stopped goes on, and another goal uses them again. **Find a value**, on the Scenarios tab of the browser app, does the same with a form and a curve that
  grows with each run ([Find a value](docs/find-a-value.md)).
- **`choicegraph compare STUDY` prints the columns of several scenarios a few at a time**, so that a table fits the screen, and leaves out the tables in which nothing changed.

### Ask from an AI chat

- **Ask from an AI chat, with `choicegraph mcp`.** The Claude desktop app, Claude Code or another program that speaks the Model Context Protocol can read a project on the same
  computer, write a scenario, with a constant, skims or coefficients changed, run it and read the results beside the project's own run. A program that supports MCP Apps shows them as a chart in
  the chat, and "open it in the app" opens the browser app on that run. The chat never changes the project itself, and its answers hold totals only: no household, no person, no zone. It needs `pip install "choicegraph[mcp]"`.
  With `--name brisbane` one chat can use several projects, and every answer and chart says whose it is
  ([Ask from an AI chat](docs/ai-chat.md)).

### Results, on charts and maps

- **One Results tab in the browser app for one run and for several.** Tick one saved run to see its results, or more to put them side by side; the name of a run shows that run
  only. How long each step took, its memory and its engine stand side by side too, a run of several seeds shows the average of its seeds, and a study stands beside its own run of
  the project ([Results and Explain](docs/ui-results.md)). The Compare tab is gone, and its addresses `#compare` with it: use `#results?base=NAME&runs=NAME,NAME`.
- **The Households tab of the browser app is called Explain**, as `choicegraph explain` is: it shows how each person of a household travelled, and why the model chose that. Its
  addresses begin with `#explain` ([Explain](docs/ui-results.md#explain)).
- **See where a scenario changes something, on a map.** The Results tab of the browser app has a new part, **On a map**: each zone, or each larger area that a column of the
  zones makes (a suburb, a county), in the colour of its change in one option of a decision or in a summary that adds up. The zone is that of the home, the workplace, or the
  start or end of a tour or trip. A change that could be chance is pale: the seeds say so, or with one run beside one the households that changed. It follows
  the filters and segments, needs shapes or coordinates of the zones, has the **Streets** button of the map on the Explain tab, and shows a run's own numbers when nothing stands beside it
  ([Where it changes, on a map](docs/ui-map.md)).
- **See what every road and every transit line carries, on a map.** The Results tab of the browser app has a new part, **Roads and transit**, for runs that assign their
  trips: a road is as wide as its vehicles and as dark as it is full, a transit line as wide as its riders, at each time of day or over the whole day, in one run or as the change from
  the base. Beside the map are the longest full stretches, the busiest lines or the largest changes, and a click on a road or a line gives its numbers in both runs
  ([The roads and the transit lines, on a map](docs/ui-roads.md)).
- **See who uses each road and each transit line.** With `by: {income: person.household.income_segment}` an `od_matrices` step also keeps its trips split by who makes them,
  the new step `aequilibrae.road_users` puts each group on the paths of the last road assignment, and `aequilibrae.transit_assign` puts each on the lines. **Who uses it**, in the
  app's Roads and transit, draws where one group is more or less than its usual share, and the card of a road or a line has a bar for each group. `examples/mtc_small` splits
  its trips by income and purpose ([Who uses each road and line](docs/extensions/aequilibrae.md#who-uses-each-road-and-line)).
- **See where those live who use a road or a transit line.** **Show where they live**, on the card of a road or a line in Roads and transit, shades the homes of the people on it,
  by zone or by larger areas, for everybody or one group. AequilibraE's select link follows the run's trips over the road, and its strategies those on the line, when it is asked:
  no run gets slower for it. An extension's own assignment can do the same (`follow` of its `ExtensionStep`)
  ([Where they live](docs/ui-roads.md#where-they-live)).
- **`map:` in `project.yaml` takes `nodes:`**, a CSV or Parquet file with the place of each node of the network, in degrees or in the coordinates of the zones' file. The map of the
  roads needs it, and no run reads it. A column `name` in the files of the links and the transit lines says what the app calls them. The scripts of the Bay Area's
  network write both.
- **The Explain tab of the browser app explains a whole model**, as `choicegraph explain` does: what sets those who took an option apart from those who could have and did not, and
  how many would switch if a part of the utility, such as parking or a fare, counted for more or less, with a slider. Filters keep one group of people. A choice of one person and
  an option under What people could choose link to it ([Explain a whole model](docs/ui-whole-model.md)).
- **Every trip in a person's day shows its mode.** On the Explain tab, **How** has a line for each mode that the person uses, with its icon at the left and its name on the
  line, so that a trip of a few minutes is as clear as a long one. The hours of one person's day are wider, by a tenth on a laptop and by a quarter on a phone, as they
  no longer share their width with names ([One person](docs/ui-results.md#one-person)).
- **A summary is made in the browser app.** **+ New summary** on the Results tab asks which rows to count and what to show of them, shows the table while you choose, and writes a
  line of `models/summaries.yaml`. **Change** on a summary's table changes it or takes it away
  ([Your own summaries and groups](docs/ui-summaries.md)).
- **Runs that are already made have a new or a changed summary at once**, in the browser app and in `choicegraph compare`: it is counted from the tables that the run kept,
  and nothing runs again.
- A summary's `description:` is shown on its table on the Results tab.
- **A saved segment can be changed, renamed and taken out in the browser app**, and the comments of `segments.yaml` stay.
- **The Results tab keeps still while new numbers are worked out.** A new filter took the line with the command away and pushed the charts down, and the answer brought both back, so
  a click made at that moment could be lost. The line and the old charts now stay in place, dimmed, until the new numbers are there, and the title says at once whom they are for.
  A study that is ticked lists its scenarios at once, not seconds later with its numbers, which moved the runs below it. In the bar at the bottom, **Show changes** no longer
  moves when an edit has been saved.
- **`compare` no longer says that the skims changed** beside a scenario that only takes them times a number, in a project with several files of skims.

### Change a model in the browser app

- **A formula is written in the browser app where it stands, with a list of what fits.** Each name in it is a pill in plain words, with a colour for whose data it is. `p.` lists the
  numbers of the model with their values, `hh.` what is known of the household, and a word every name that has it. A new term gets a number of its own at 0, and a misspelt name is
  underlined, with what it may be. Rules, attributes and prepared columns are written the same way. A project gives its own short words in `words.yaml`, under `pills:` and `whose:`
  ([Write a formula](docs/ui-model.md#write-a-formula)).
- **Many numbers of a model change at once in the browser app.** They are chosen by dragging, with Shift, or by a row's number or a column's name, and then multiplied, added to, set
  or filled, in the bar under the table or by typing `×0.9`. What is copied goes to a spreadsheet, and comes back to the rows and columns of its names. Ctrl+Z takes back the
  last edit of a page as a whole. A phone has number keys with a minus
  ([Change many numbers at once](docs/ui-model.md#change-many-numbers-at-once)).
- **A term is moved, copied and switched off in the browser app.** It is dragged by its name, or moved with Alt and the arrow keys. A copy gets coefficients of its own, which start
  with the numbers of the first. A term that is switched off stays in the spec as a comment, and its coefficients in the CSV, until it is switched on again or deleted. One that was
  commented out by hand shows the same way ([Move, copy and switch off terms](docs/ui-model.md#move-copy-and-switch-off-terms)).
- **Every number of a model can be changed in the browser app, also after a calibration.** A model with numbers that `coefficients:` in project.yaml changes, as
  `choicegraph calibrate --accept` leaves it, could only be read there. A number now changes where it stands: as a value in project.yaml, in the CSV of changed rows that it
  names, or in the project's own CSV.
- **The browser app writes a changed number of a starter as a row of `coefficients/<model>.csv`**, as `--accept` does, and no longer copies the model's whole CSV into the
  project. So the starter's later changes to its other numbers still arrive. A blank cell that gets a number, or a number made blank, still copies the CSV
  ([Which file an edit goes to](docs/ui.md#which-file-an-edit-goes-to)).
- **The formulas, options and nests of a model can be changed in the browser app**, not only its terms and numbers. Availability rules, attributes, prepared columns and who
  makes the choice open in the editor that terms have. An option can be added like another one, with its coefficients, rules and nest, or taken out. Options and nests are dragged
  from nest to nest, and a new nest starts at a scale that changes no choice ([Build a model in the app](docs/ui-model.md)).
- **A step can be added in the browser app**: one that the starter has ready, one of another starter, whose files are copied into the project, or a new one. A new one is a yes or
  no, one of a list, one of the zones, shares from a table, or a Python function, and starts with a file that runs. The app says what of a ready one would not fit before it is
  added, and Undo takes the files that it made away again ([Add a step](docs/ui-model.md#add-a-step)).
- **The order of the run is arranged in the browser app.** Its stages are one list, moved by arrows or dragged, and a loop is a box around those it repeats: a stage goes in
  or out over its edge. Loops and flows are added and taken out there too. All of it is written to `run:` in project.yaml, each comment staying with its line
  ([The order of the run](docs/ui-model.md#the-order-of-the-run)).
- **Every setting of a step has a control in the browser app**, with a sentence on what it does and where its value comes from: how many zones are sampled, how shadow prices
  are found, time windows, blocks and memory of its own, and what each kind of step takes. They were boxes of YAML for `with:` and `shadow_pricing:` alone. The bar of changes
  lists `blocks:`, `chunk_mb:` and the other keys of `steps:` too ([Settings of a step](docs/ui-model.md#settings-of-a-step)).
- **The browser app offers every setting inside `pnr:`** of a tour mode choice step, each with what holds without it. It showed only those that the step already gave.
- **What each column of a table holds can be changed in the browser app**, under Tables and columns on the Project tab: its type, limits, codes, unit and meaning, the columns worked
  out by a formula, the links and the checks. A project gets only what differs from its starter ([Tables and columns](docs/ui-model.md#tables-and-columns)).
- **A project's `entities.yaml` goes over its starter's key by key**: `age: {max: 130}` changes that limit and nothing else, `null` takes out what the starter says, and `level: none`
  ends a check. Two files that said different things of a column stopped the run, so a project could not change one
  ([Changing a project](docs/concepts/changing-a-project.md#package-files)).
- **What the members of a household gain by doing the same can be added in the browser app**, for two or three people of some types or for the whole household, and the choice that all
  of them make at once has its settings there ([What a household does together](docs/ui-model.md#what-a-household-does-together)). So does how many versions of the skims a loop
  keeps, and what the loop is for ([The limits of a loop](docs/ui-run.md#the-limits-of-a-loop)).
- **Save as a page, in the browser app**: the graph of the Run tab, or what every table holds, as one file that opens in any browser without a network. The page of the tables is
  new, for the command too: `choicegraph tables -o tables.html` ([Save as a page](docs/ui-model.md#save-as-a-page)).
- **What is typed in a number of a model stays whole when its row moves meanwhile**, as when a term above it is deleted: of 12.75 the app could save 1. It is also saved, in every
  browser, when one goes back a page before pressing Enter.
- **The browser app no longer moves the keyboard away from a box that somebody types in**, when an answer arrives: of 12.75 it could save 1.
- **A new name for a term whose formula takes several lines was not saved** in the browser app.
- In a model's table, a click on the number that Enter had opened put the caret in it, so typing 5 over 3.5401 gave 35.5401. The first click takes the whole number now.
- In the browser app, a rule or an attribute for an option called `yes` or `no` could not be written.
- The box of a formula is as tall as the formula, and no browser underlines its names as spelling mistakes. The notes on its columns wrap, where their end was cut off.
- **The browser app asked whether to leave a form that it was saving**, as if that were not saved. It did so each time when a table was added, and on a slow machine for a new option, group, nest, setting,
  constant, column, formula or link, when something else was clicked before the answer came. A form that is refused is still asked about.

### Set up a project in the browser app

- **The browser app has a first page that opens and makes projects.** `choicegraph ui` in a folder without a project opens on it: it lists the projects opened on this computer, makes one
  from a starter or from a project of yours, and imports ActivitySim's configs, naming each row that is left to write by hand. **Projects**, at the top of an open project, leads
  there, and several projects can be open at once ([Open or make a project](docs/ui-start.md)). The command said `no project folder given` there before.
- **Bring your own data files in the browser app.** The Project tab opens on a new page, **Data**: the file of each table, and beside each column that the models need the column
  of the file that fills it, with some of its values. Those that look right are taken with one button, and `project.yaml` gets the file with its `rename:` and `links:`. The page also names what is not
  there yet with the command that brings it, and sets the skims (files, stores over one another, `times:`), the files of the maps, a `data:` function and the commands of `fetch:`
  ([Data](docs/ui-project.md#data)).
- **A file over another project's inputs may name the column of a link under `links:` alone.** `lint` and the run asked to take the `rename:` of the project below for that link out first.
- **The browser app gets missing input files.** **Get it** beside a command of `fetch:` runs it after one more question, says how much has come, and can be stopped. What a command
  that stopped half way left can be removed, so that no run reads half a file. A command that installs a Python package is only shown
  ([When the button is grey](docs/ui-run.md#when-the-button-is-grey)).
- **The browser app has a Project tab, for the settings that hold for every run.** Its pages are the constants, with the models that read each one; how it runs (the method, the
  seed, the households, what happens to someone with no possible choice, and the options of the project's own code); what a run keeps; this machine (its memory, its cores and its
  folders, in `local.yaml`); and the files themselves, each with the lines that the app changed or that a starter's file has otherwise. **Edit as text** changes one as a whole: a text that
  does not load is refused with its line, and so is one whose file changed since it was opened. A row says whether the value is the starter's, the project's own or the standard one. A change is listed with those of the models, and goes back
  with Undo ([Project settings in the app](docs/ui-project.md)).
- **The app in a browser tab gives you the project as a zip.** **Download this project**, on the black bar and on the Files page, has every change that you made. Unzip it on a
  computer with choicegraph and open it with `choicegraph ui`: it makes the same choices. Saved runs are not in it
  ([Take your model home](docs/in-your-browser.md#take-your-model-home)).

### Runs

- **A run uses every core with nothing set.** It counts the households, the cores and the free memory, and picks one number of blocks for the whole run: as many at once as
  the cores (up to 8) and the memory allow. 500,000 households of the MTC starter take 139 s on 4 cores, where one piece takes 294 s, and 4.3 GB of memory, where one piece takes 2.9 GB. The choices
  are the same. The first lines of the run say what it picked and why ([What a run picks](docs/workers-memory-chunks.md#what-a-run-picks)).
  - It is in one piece when blocks would save little time (under about 33,000 households on 4 cores), and when they could change a result: a mean or a rank that the project's own Python works out
    from every row, rows of an input that link two households, or `save: {checkpoints: ...}`.
  - `--workers`, `--blocks`, `--memory` and `--cores` still overrule it. `--workers 1` runs one block at a time.
- **The memory that a run in blocks is expected to take is higher on macOS**, where a process keeps large blocks of memory that it has freed. The whole MTC region took 23% more
  than was expected there.
- **The Run tab of the browser app is the graph of the model, and each step on it has its time**, while a run goes and after it. A step that runs is yellow, one in a
  run in blocks says how many of them have done it (`2/4`), and a failed one is red, with the reason beside it. Each pass of a loop has a button with its time and how much of the
  demand it moved. Several runs at once have a button each, and any saved run can be picked, also from the Results tab. The Graph tab is part of it
  ([Run in the app](docs/ui-run.md)).
- **The Run tab of the browser app starts several things in one go.** Tick the project as it is, its scenarios and its studies. They go one after the other, the project as it is first,
  and scenarios several at once where they fit. The panel lists them, each with its time and a Stop of its own, and **Compare them** opens Results on them when all are over
  ([Start a run](docs/ui-run.md#start-a-run)).
  - The form has the households, the seed, runs with other seeds, the runs and blocks at once, the cores and the places to carry on from. An empty box shows what the project says.
  - Before anything starts it says how many runs that makes, which saved ones they replace, and the commands that do the same. A study says how many of its runs are there already,
    and what changed when they are of an older project.
- **The browser app runs only what changed.** Its Run form carries on from a saved run that kept checkpoints, as `choicegraph run --from` does: it says what an edit changed, marks the
  steps that run again on the graph and takes the others from the run. A run that failed is carried on from where it got to. The run.json of such a run says which one it
  carries on from, under `carried_on` ([Run only what changed](docs/ui-run.md#run-only-what-changed)).
- **The Run form of the browser app has what few runs need, under one fold**: the run that scenarios start from, or a start afresh (`--base`, `--cold`), shares in place of single
  choices (`--mode fractional`), and other values for the project's own options (`--option`). A calibration takes its cores and options there too, and one that was saved under
  another name can be carried on ([Rarely needed](docs/ui-run.md#rarely-needed)).
- **A click on Start is no longer lost** in the browser app when a file of the project changed just before. The button was off for a moment then, and now it waits for the check and starts the run. The same holds for Start the calibration and Start the search.
  Nor is a click or a key lost when the graph beside the form is read again after an edit.
- **`progress.jsonl` has a line for each pass of a loop that ended**: its seconds, how much demand moved, and whether that settled the loop. The lines of a run in blocks say
  how many blocks there are.
- **`--checkpoint all` works with several scenarios or seeds at once.** Each run was also given a share of the memory, which it refuses beside `--checkpoint`, so all of them stopped.
- **`run --scenario` takes a list of any length.** Names of more than 255 letters in all stopped with `File name too long`.
- **A run no longer writes `graph.html` into its folder.** `choicegraph graph PROJECT -o page.html` makes the same page, and the Run tab of
  `choicegraph ui` has the drawing ([The interactive page](docs/cli.md#the-interactive-page)).
- **A model's `prepare:` can count and add up related rows**, such as `n_adults: count(members, age >= 18)` for a household. `choicegraph lint` passed such a formula, and the run
  then stopped with `unable to find column "count(members, age >= 18)"`. It gives what the same formula gives in `entities.yaml`, and lint checks the rows and columns it names
  ([Preparing data for a model](docs/models/prepare.md#the-prepare-block)).
- **`probabilities:` with `match: []`, the same shares for every row, stopped the run**, though lint passed it. It draws from the one row of the table now.
- **A warning in a run's output is a note.** It is one line, `note: ...`, as the commands print their other notes, and no longer names the line of choicegraph's code that
  gave it. `explain --shares --analytic` printed such a warning twice.
- **A saved run is no longer called stale when its coefficients CSV has the same numbers in another order of rows**, or written another way. A run saved before this is called stale once.
- **`choicegraph status` no longer calls a run stale when a setting says the same in other words**: the patterns of `times:` or the keys of `rename:` in another order, or a skim times 1. A run
  saved before this is called stale once.
- **Ctrl-C twice no longer leaves a calibration's last result half put back.** A calibration that is stopped puts its last result back. A second Ctrl-C at that moment, or a second ask of the
  browser app, left `runs/NAME` half deleted, with the last result in `runs/NAME.before`. It waits until the result is back now. The same holds for a run that stops before its first step.

### Calibration and estimation

- **A calibration is set up in the browser app.** **+ New calibration** on the Run tab shows what the model gives now, with a box for the target of each row beside it, suggests
  which numbers may move, and writes the files of `calibrations/NAME/`. The same page changes a calibration that the project has, and comments in its files stay. A target from
  a survey can be set there too ([Set one up](docs/ui-run.md#set-one-up)).
- **A calibration is accepted in the browser app.** **Accept these numbers** on its report writes what `choicegraph calibrate NAME --accept` writes, and each number is then in the
  changes list, with Undo ([Accept its numbers](docs/ui-results.md#accept-its-numbers)).
- **An estimation is set up, fitted and accepted in the browser app.** **Estimate it** on the Run tab picks the survey, the models and which of their numbers are fitted, starts
  the fit, and shows what it found: how much better the choices are explained, the share of each option in the survey and in the model before and after, and how sure each number
  is. **Accept these numbers** writes what `choicegraph estimate NAME --accept` writes, and each number is then in the changes list, with Undo.
  The numbers that stay are listed too, those that an import from ActivitySim holds (`constrain` T) among them, and **Fit it** lets one go
  ([Estimate in the app](docs/ui-estimate.md)).
- **`choicegraph estimate` writes `shares.csv`**, the share of each option in the survey, in the model as it was and in the model as fitted ([its files](docs/estimation.md)).
- **A calibration of tour modes goes by the cars that the tours got.** Where a home shares its cars, or a park-and-ride lot fills up, the tours that find none choose again. `choicegraph calibrate` counted
  what they would choose with a car for everyone, so the run it saved ended off its targets: 64% of Brisbane's tours to work by people driving alone, where the target is 67%. Now it calibrates the values that the
  run ends with, as it does with shadow prices found by simulation. The kind of a step says who chooses again, with `Kind.chooses_again`
  ([All limitations](docs/calibration-file.md#all-limitations)).
- **A calibration moves the coefficients of a model that only the code of another step runs** (`step.other_step`). It said that the run has no such model
  ([All limitations](docs/calibration-file.md#all-limitations)).

### Cars of a household

- **A household shares its cars, so that none is in two places at once.** `with: {cars: {modes: [...]}}` on the tour mode choice of the ActivitySim extension says which modes take a car. Every
  tour first chooses as if one were there. Where a home has too few, the cars go to the tours that together gain the most by them, error terms included, and the others choose again without one.
  `tours.car_available` and `tours.car` say who had which. It needs `method: eet`. `choicegraph estimate` works out whether a car was left for a tour, so the survey need not say it
  ([Cars of a household](docs/extensions/activitysim/household-cars.md)).
- **A package can take `atwork_subtour_mode_choice` without `tour_mode_choice`**, whose spec it shares, when that file has `with:` too. It did not load, as nothing read those settings.
- **`Kind.fills` of an extension's kind** names the columns that its `on_survey` works out from what everybody took, and `on_survey` is given the columns that hold it, as a third argument
  ([A kind](docs/develop/extensions.md#a-kind-kinds)).
- **The day of a household in the browser app draws a car once when one person hands it to another within the hour.** The minutes of a trip are the page's own, and they could put the car in two places.

### What `lint` and the editor find

- **`choicegraph lint` names each model that reads the logsum of a later one, where that one reads a column that only its own step fills.** The run stopped at them one by one, as the column is blank until
  then.
- **`choicegraph lint` reads the file of every scenario**, also without `--scenario`, and reports one that can't be read or that starts from a scenario that is not there.
- **`choicegraph lint` refuses a count of other rows in a summary's `where:` or `value:`**, which stopped a run at its end. It says to make it a derived column of the table.
- **A name under a spec's `labels:` that no term reads is a note of `choicegraph lint`.** It stopped the model from loading, also when the term that read it was only taken out
  ([Labels](docs/models/spec.md#labels)).
- **`choicegraph lint` checks a model with the numbers that `coefficients:` gives**, of project.yaml or of a scenario, as a run reads them. A nest's scale above that of the nest around it
  passed there, and stopped the run.
- **`choicegraph schema` says in plain words what each key of a step and a model does**, for the editor that reads it.

### Speed and memory

- **Models of a project with two zone levels run in compiled code.** Those that read skims, such as mode choice and the zones of trips, were computed with NumPy. With 10,000 of PSRC's households the zones of
  trips take 4 s in place of 69, and every choice is the same. `choicegraph compile` makes the code for them ahead ([Two zone levels](docs/develop/skims.md#two-zone-levels)).
- **Accessibility with two zone levels takes a tenth of the time.** What is between large zones is worked out once for each pair of them, not of small zones, with the same numbers. SEMCOG's, with 28,637 small zones, took
  16 minutes and takes 1 ([Two zone levels](docs/develop/skims.md#two-zone-levels)).
- **Skims larger than the memory wait less for the disk.** Before a compiled model computes a chunk of choosers, choicegraph asks for the parts of the skims that the chunk reads, so that the disk brings them in
  together, and no longer reads whole matrices that cannot stay in memory. On the whole of SANDAG, whose skims are 50 GB, a machine of 17 GB with four blocks at once computes a chunk of the scheduling of work tours in about 5 s in place of 50. The results are the same. Not on Windows
  ([Skims larger than the memory](docs/develop/skims.md#skims-larger-than-the-memory)).
- **`activitysim.disaggregate_accessibility` divides its work among the processes of a run.** Each of them worked out every origin zone, so four processes took four times the memory, and the whole of SANDAG stopped in this step
  with the default settings. Each takes a share of the origins now, and the nearest origin zone is looked up only for homes in a zone that is none. The results are the same.
- **A large run on a Mac no longer stops at its end with "Concurrent access has been detected".** Every run of the whole Bay Area that we made there did, once its results were written: the figures
  of its dashboard look skims up on several threads at once, in tables of over 200,000 rows, and Numba ended the process. The browser app could stop the same way. Such look-ups wait for each other now.
  Releases 0.3.0 to 0.4.0 have the fault.

### ActivitySim's regions

- **The browser app shows any ActivitySim region as it shows the Bay Area**, as the next five lines say. No model chooses otherwise.
- **A project says how each mode is drawn**: `looks:` in its `words.yaml` has `walk`, `bike`, `car`, `taxi` or `transit` for a mode
  ([What a project can tell the page](docs/ui-results.md#what-a-project-can-tell-the-page)). A mode without words goes by the nest that it is in, and the transit modes of
  ARC and MWCOG have their names, so that a walk to a train is no longer drawn as a walk.
- **A project imported from ActivitySim shows a household's day**: the import gives its trips the hour at which they leave, how long they take and whether they take a car of the
  household (`clock`, `minutes`, `uses_car`), and its report says what they assume. Import a project again to have them.
- **People have their names** (*Woman, 43*, *Full-time worker*) where the project has ActivitySim's codes and does not say what they mean.
- **The Results tab shows half hours as times**, *7:30 am* where it had the number 10, in a project whose trips have a `clock`. The hours in which ARC's trips leave no longer have
  the labels of how long a stop lasts.
- **The SANDAG starter has the summaries of the MTC starter**, among them the distance driven per person, and its trips have their length. Its final tables
  hold every column of the project, so they have new ones: 13 of trips, and one each of tours and persons.
- **The browser app says whether each model chooses what a finished ActivitySim run chose**, as `choicegraph compare activitysim` does. Press **Against ActivitySim** on the Results
  tab and name the run's output folder. A model that differs opens on its first differing choices, with the utilities behind them term by term. The command also writes
  `report.json`, which holds all that it prints, and says on stderr which step it is at
  ([Check that it chooses the same](docs/import-check.md#in-the-app)).
- **ActivitySim's models of six regions as an example**, `examples/activitysim`: MTC, MTC extended, ARC, MWCOG, PSRC, SEMCOG and SANDAG. One command downloads a model and its
  data from the source and makes a project that runs with no edit ([ActivitySim's models](docs/activitysim-models.md), with a page and a scenario to try for each).
  With `--larger`, `build.py` takes the data that ActivitySim publishes for more of the region, for all but SANDAG, and the docs give the time and memory of
  [a run of 100,000 households](docs/activitysim-models.md#with-100000-households) of each.

### Examples

- **The Brisbane example makes its own traffic.** The cars of a run of `examples/brisbane/calibrated` go on the roads, with vans, trucks and cars from the towns around
  the region, and everybody chooses again with the new travel times, until under 1% of the car trips change. The whole region, 3.78 million
  people, takes 33 minutes and 4.0 GB on 4 cores, and a car trip then takes as long as in the travel survey, to about a minute at every distance.
  Its models are calibrated again on those times. `--flow models` runs them once without the roads
  ([Its own traffic](docs/brisbane-roads.md)).
- **In the Brisbane example a home shares its cars, and every car comes home.** A passenger has a tour mode of their own, `RIDE`, from what the survey says of who drove. A tour by park and ride leaves
  its car at one station and comes home by it (`STATION` in the travel times). The roads get one car for each trip that somebody drives, to a station too, in place of the people divided by 2 or 3.33.
  Adults without a licence go out less than others. Of 1,000 people, those with a job make 2.7 tours to class a day, and 1.0 to 1.5 in the survey. They made many more, as class was available only to people
  whose school the survey knows, and it knows only those who went.
  The example is estimated and calibrated again, and `check.py` compares who takes the car where a home has too few ([Whose car is it?](docs/brisbane-cars.md)).
- **Brisbane has a study ready to run**, `how_sure`: how sure is what faster transit changes, with the errors of every model that it fitted and travel times up to 10% off, which is our guess
  ([its forecast with its range](docs/how-sure.md#brisbane-a-forecast-with-its-range)).
- **An example of a home that plans its day together**, `examples/brisbane/tasha`: the people of the Brisbane example, modelled the way of TASHA, the model of Toronto. They choose what to do, the
  activities are put into the day one after another, the cars go to the tours for which the utility of the whole home is largest, and who has none may get a lift from someone who really
  drives ([Brisbane, the TASHA way](docs/brisbane-tasha.md)).
- **Seventeen projects and policies to try on the whole Bay Area**: `examples/mtc_region/policies.py` writes them as scenarios (tolls, fares, a rail line, a closed bridge, more
  and fewer jobs), and `check_policies.py` sets each result beside what a planner would expect ([the cases](docs/bay-area.md#try-projects-and-policies-on-it)).
  A docs page shows what [six of them do to all 2.9 million households](docs/bay-area-policies.md), on charts and maps.
- **An example for fractional runs**, `examples/mtc_segments`: the 5,000 households of prototype_mtc as 1,477 weighted segments, each with the probability
  of every number of cars, and the expected households by zone ([Micro and fractional runs](docs/concepts/micro-fractional.md#try-it-car-ownership-by-segment)).

### The browser app on a phone, in a browser tab and on Windows

- **The Run tab of the browser app fits a phone.** What a run prints takes the place of the graph, where its lines were drawn over the details of the run and could not be closed again. The details
  leave half of the room to the graph, every table of the legend shows, and the time of a step is a line under its name.
- On a phone, the ranges of Results stay inside their cards, the explanation above the charts scrolls away with the page, and on Explain the hours of a tour are no longer covered by one made
  from it, such as lunch from work.
- **The browser app has one set of text sizes**: one for titles, one for headings, one for text and one for what is said beside it. It had 21. A phone no longer makes the text of a
  wide line larger, or zooms into a box that is typed in and leaves the page too wide.
- On a phone, the title and the command at the top of Results use the whole width.
- In the browser app, a project with no saved run had no button to start one on a phone, and a **Start the run** that waits for something could not be read.
- In a browser tab, Results warned that a run made there came from an unknown choicegraph. A run records the version of the code that made it now, from any folder.
- The black bar over the app in a browser tab stays closed once it is closed, also through a run. Only something that went wrong brings it back.
- When a download of the app in a browser tab fails, the bar at its top says so. It said `app is undefined`.
- On Windows, the browser app no longer shows an empty line after each line that a run prints.
- On Windows, a page of the browser app no longer shows `PermissionError` when it reads a file in the instant in which an edit replaces it.
- **A taxi has an icon of its own** in the browser app: it had the one of a car.
- In the browser app, the bar with **Revert all** jumped down as a model opened, so a quick click could miss it, and an answer from before a revert could put the reverted
  changes back on the page until the next edit.
- In the browser app on a slow machine, the question that **Revert all** asks and the editor of a filter on the Results tab could close by themselves, when they were opened just as
  the page changed.
- **`skills install` and `skills list` find the project** from a folder inside it, as the other commands do. They took the folder they were given in.

## 0.4.0 (2026-12-28)

### Results that change

No starter and no example but Brisbane chooses otherwise than with 0.3.1. These do:

- **A run on a skim store that was copied over an older one**, or on two-zone skims after an edit to `pair_skims:` or `ignore_skims:`: run again.
- **A run made with `run --from`** after an edit to an alternatives file or to a column's `draw:`: run again.
- **A project whose `coefficients:` change a CSV that a logsum spec in another folder reads too**: that spec now takes the changes.
- **A project imported from ActivitySim, once it is imported again**, where its configs copy a column and then change it, take the whole number of a
  column with fractions, add up columns of true and false, or cut a column that has blanks into bins with no upper end.
- **A calibration to targets for codes such as `01`**, whose rows were left out.
- **Shares of a group that nobody is in**, in Compare and studies: no value, where they were 0.
- **The Brisbane example**, which is fitted and calibrated again.

### Blocks for each step

- **A step can run in blocks of its own, or on every household together.** `blocks:` on a step, in its file or under `steps:` in `project.yaml`, says how many
  blocks of households it runs in when the run is in blocks: `activitysim.tour_mode_choice: {blocks: 1}` has every household together, `{blocks: 4}` four blocks, and the steps
  without it run in the run's number. The choices are those of a run in one piece
  ([Blocks for one step](docs/workers-memory-chunks.md#blocks-for-one-step-blocks)).
- **A Python step that needs a mean, a rank or a count of all households runs in a run in blocks**: give it `blocks: 1`. A block gives it the number of its own rows, and
  a step that writes such a count to the zones is refused in one. The message says so.
- **A step where households meet after the tours are made no longer holds the whole run up**, such as a tour mode choice with park and ride lots that fill up.
  It runs on every household together between blocks, and the steps before it run in blocks. They ran on one process: with 500,000 households of the MTC region
  on 4 cores the run takes 202 s, not 273 s, and that process 1.3 GB, not 2.1 GB, with the same 30 million choices.
- **In a run in blocks, a step reads the choices of every model before it from `step.log`.** Those of the models before the first block were not there, and such a step was refused.

### A map of your zones, and a model in a browser tab

- **`map:` in `project.yaml` reads the zones' shapes from a shapefile, GeoPackage or GeoParquet file too**, beside GeoJSON, in degrees or in the metres or
  feet of a flat map. GDAL is not needed. `layer:` under `map:` names the layer of a GeoPackage that has several. A file that says no coordinate
  system, or is of another kind, gets a clear message ([The shapes of the zones](docs/models/inputs.md#the-shapes-of-the-zones)).
- **The MTC starter and the MTC loop examples have a map.** `map:` of the starter names the shapefile of MTC's zones, and `choicegraph lint` shows the
  command that downloads it. The Households tab of `choicegraph ui` then draws the zones, also for the runs that you have.
- **Streets under the map of the Households tab.** A button lays the zones over OpenStreetMap, in pale colours. It is off until you turn it on, and only then does the browser
  ask openstreetmap.org for pictures of the place you look at. It works for zones in degrees and in the coordinates of web maps; other flat maps, such as UTM and State Plane, need
  pyproj (`pip install pyproj`), and the map says so ([Streets under the map](docs/models/inputs.md#streets-under-the-map)).
- **Run a model in your browser, with nothing to install and no server.** A page of the docs holds the whole browser app: change a number, run the 45 steps of the MTC
  example (25 zones, 5,000 households) in about half a minute, compare, and follow a household. Python runs in the page and nothing is sent anywhere
  ([Run a model in your browser](docs/in-your-browser.md)). On a phone the app and a run share one Python, to take less memory.
  The recorded demo of the app is gone from the docs, and its address leads to this page.
- **choicegraph runs where Numba does not exist**, such as in a browser tab. NumPy then computes everything and the choices are the same; the run says so.
  With `kernels=require` it is an error. Numba is still installed with choicegraph, and a large run needs it for its speed.
- **Polars 1.36.1 is the oldest that choicegraph installs with**: older ones stop at a GeoParquet file as GeoPandas writes it.
- **A GeoJSON file whose shapes are only numbered 0, 1, 2, ... no longer gives zones the shape of another zone.** With no `id:` under `map:`, the numbers that
  GeoPandas' `to_json` gives the rows were taken for the zones' own. The app now says which property has them.
- **A zone that was deleted from a shapefile in an editor is no longer drawn.** The editor leaves its old shape in the file with a mark, which was not looked at. A
  column with a name such as `NÚMERO` is found too when the file is not in UTF-8.
- **Lint says when a GeoJSON file for `map:` is not in degrees**, as its map has no scale then.

### Runs

- **A chooser with no round number stops the run.** With `sequence: {rounds: tour_num}`, a tour whose `tour_num` was empty made no choice, and nothing said so. The
  message names the column and for how many it is empty. A chooser that the model's `filter:` leaves out may have none.
- **A skim store copied over an older one is read whole.** After `rsync -a`, `cp -a` or an unzip, which keep the time each file
  was made, a destination model could go on reading the old store's skims for the way back (`do.`), and nothing said so. If you
  have done that, run again.
- **Two-zone skims are made again when `pair_skims:` or `ignore_skims:` changes**, as in the SANDAG project (`pairs` and `ignore` of
  `write_two_zone_store`). The run went on reading the skims as they were first made, and nothing said so.
- **`choicegraph run --from` reads an edited alternatives file.** After an edit to a table that a spec names under `files:`, such as the
  vehicle types or the hours of a tour, `status` listed the right steps, but `run --from` and `choicegraph.resume` made them again with the table as it
  was, and said nothing.
- **`choicegraph run --from` refuses an edit to `entities.yaml` that only a new run can take in**: another `draw:` of a column, where the
  steps were made again with the old random numbers and nothing said so, and a new column of the inputs that a step reads, which stopped the run
  with an error of Polars.
- **`status` and `run --from` see an edited alternatives file that a Python step reads.** A step that reads such a table (`files:` of a spec)
  without naming its file was not listed as stale, and `run --from` kept what it had made of the old table, and said nothing.
- **A note says where a Python step of your own gets a block's mean, total or rank in place of that of all households.** `choicegraph lint`, and a run in
  more than one block before it starts (also when choicegraph picks the blocks), name the file and line and what to do instead. Nothing said so
  ([A number from all the rows](docs/models/write-your-own-step.md#a-number-from-all-the-rows)).
- **The docs say what a Python step gets when it works out a mean, a total or a rank of all the households in a run in blocks**: that of its own block. Work
  it out in the `python:` function of the input, which gets the whole table ([Blocks and chunks](docs/models/write-your-own-step.md#5-blocks-and-chunks)).
- **A run that has just started is no longer listed as "unreadable".** `choicegraph list` and the browser app could read `run.json` while it was
  being written for the first time.
- **`explain` answers for a model that chooses in rounds before the households are divided**, such as SANDAG's vehicle type choice, also after a run in
  blocks. It said that a later step had changed the rounds, which none had. A run in blocks that you have needs to run again.
- **`explain` names the options of a model that chooses in rounds, such as vehicle type choice, also when one block of the run had nobody to choose.** It
  gave bare numbers (`took 8` for `took kind 8`), and in a loop a pass with no choosers beside one with some stopped the run.
- **A run of the SANDAG starter in which nobody makes a joint tour goes on**, such as one of a few households or a small block. It stopped at
  `joint_tour_scheduling` with "cannot write 'Object' datatype". So did any project whose step makes rows with `slots:`.
- **A run of the SANDAG starter in more blocks than its few households fill goes on.** A block with no persons stopped at `cdap` with "'NoneType' object
  has no attribute 'select'".
- **`cg.model(...)` on a finished run also warns when the model's own step changed what the model reads**, after the choice: the prices that a
  `then:` sets, or the link of the chosen row. It gave the probabilities at the new prices, and said nothing.
- **`cg.model("trip_destination")` on a project stopped before that step is refused**, with what to do, as for the scheduling models. The second stop of a leg started
  where the leg does, not at the first stop, so its probabilities were not those of any run, and nothing said so.
- **`choicegraph explain --what-if` says where its count for everyone is not what a run gives**: in models whose choices hang on each other, such as the day
  pattern of a household (`cdap`), the tours of a person that are scheduled one after the other, and places with shadow prices. Each choice is made again with the
  others as they were. For one change of the MTC starter's `cdap` it said that 554 of 2,442 persons would choose another day, and a run gave 708.
- **`skims: {store: skims.omx}` says what to write instead**: `store:` names a folder. The message was that `inputs/skims.omx` is missing, with the
  file there.
- **`choicegraph list | head -3` ends without a Python traceback**, and so does every other command whose output is cut off by what reads it.

### Windows, and speed

- **A whole region was run on Windows**: 2.9 million households in 25 minutes and 4.4 GB on 4 cores, or 93 minutes and 6.0 GB
  with the roads in three passes, with the choices of Linux ([figures](docs/performance.md#windows)).
- **On Windows a run's memory is what it holds in RAM**, as on Linux. The memory columns, the `memory:` line and `run.log` also counted memory that
  libraries ask for and never use, about 0.3 GB for each process, so a small run seemed to need twice what it does on Linux. A Windows
  from before September 2023 cannot tell the two apart and still shows the larger figure.
- **`examples/mtc_region/build.py` waits for a busy server** and asks it again for some minutes, where it stopped before, and on Windows it no longer
  needs the right to make symbolic links.
- **Converting the skims of a small region takes a Mac under a second, not 25** (826 matrices of 25 zones). A matrix of up to 128 zones stays in
  memory until the store is written, where it had up to three files of its own on the way. The store is the same byte for byte, and bigger matrices
  are converted as before. In Python, `SkimStoreWriter.filling`, a `with` block, is in place of `SkimStoreWriter.target`.

### Compare and studies

- **A share within a group that nobody is in has no value**, in Compare, `choicegraph compare`, `compare --segment` and the tables of a study. Where nobody walks
  in a scenario, the walkers' shares by hour (`within: [mode]`) fell "from 66.7% to 0.0%", and that was named as the biggest change. They are "none" now, `-` in what
  is printed and empty in the CSV, and are never named as a change. Counts are 0 as before.
- **Compare: a filter that is being written counts in the run that is compared with now.** When another run was picked under "Compared with", the open
  editor kept "Keeps … tours", the columns and the numbers beside the values of the run before. It asks again now, and it closes when you go back to
  other filters.
- **Compare: "Every run" of a row waits for its new numbers when a run was made again.** The dots of the run as it was stayed under the numbers of the
  run as it is, until the answer came.
- **Compare: "Saved to …" is said only of the tables that were saved.** When other filters or runs were picked while the tables were written, it
  appeared under those.
- **Compare: the list of decisions no longer says "Nothing changed." when something did.** A change that rounds to 0.0 points, such as one tour of
  40,000, and one in the tables by zone alone, are now said to be that.

### The browser app

- **Households in the browser app: "Sampled" names the zones a run drew for a choice**, and each button that shades the map of a choice of a
  place (every zone, sampled, neighbours) says what it shows when you point at it or reach it with the keyboard.
- **Households: a run that is made again under its name is shown as it is now.** While the page stayed open, a household kept the choices of the run
  before, and a click on one of them could open that of the new run.
- **The browser app fits a phone.** The list of the steps on Models, and of the runs and decisions on Compare, folds into a bar that opens it, the numbers of a model
  stand beside their names without scrolling, and Run and Results are one column.
- **A number typed over one that was just put in a blank cell is saved whole.** In the browser app's tables, `-0.7` typed while the number before was
  still being saved could end in the file as `-0`. The same happened over a cell that was just emptied, and in a row whose
  numbers had just become equal, which the table then drew as one.
- **A number like `1e-3` can be typed for a setting in the browser app.** It was refused ("the edit did not read back as meant"), though the
  files take it.
- **The browser app says what to do when a model's terms are written between `[` and `]`** (`utilities: [p.a * x, p.b * y]`): give each a line of its
  own to change them there. Before, it showed a Python error.
- **Codes that start with a zero show as they are in the Results tab.** A summary by county showed `06075` as 6,075; the saved CSV was right.

### Calibration and estimation

- **A target for a code such as `01` finds its row.** A code of text that reads as a number (a county's `001`, a class called `1.50`, `True`) was read
  as that number, so every run set its rows beside a model value of 0, and a calibration left them out as misspelt.
- **A calibration to a mean leaves out a row for a group that the data has none of**, as the guide says and as it did for shares and counts. It stopped
  at the first pass with "the run has no rows".
- **A summary under a calibration's `watch:` that counts in whole numbers stands before beside after.** One in Python with `pl.len()` had its count taken
  for the name of the row, so the file and the report had two half empty rows for each group.
- **The last line of `choicegraph calibrate` counts the rows that it calibrated to**, as every pass and the report do. With rows left out it could say
  "21 of 28 target rows inside (every calibrated target row is inside its tolerance)".
- **`choicegraph calibrate` goes on without the choosers that a run goes on without**: those with no available alternative in a model with `allow_zero_probs: true`, and
  the households that `skip_failed_households:` leaves out. It stopped at the first pass, where `choicegraph run` went on.
- **`choicegraph calibrate NAME --resume` sees a summary that `watch:` or `objective: false` names only now, or that was changed.** The first pass had not run far enough
  to show it, so the report left it out, or gave it no values before, without a word. The calibration now starts over from the best shifts, and says so.
- **A calibration that was started with a larger `--passes` than its file allows, and stopped, carries on where it was.** `--resume` alone, which the
  command and the app's "Carry on" button named, goes by the file's `passes:`, so it made no other pass when more than those were done. Both now give the
  number of passes too.
- **A calibration that ends because the limits leave the shifts too little to win says so.** It said "a shift is at its limit" of shifts that had not moved at all.
- **`where: worker` works on a column that holds 0 and 1**, as a CSV often has it: in a summary, in a calibration's targets worked out
  from a survey, and as `firms[relocating]` in a choice among entities. It stopped with an error from Polars, while a model's
  `filter:` took it.
- **`choicegraph estimate --help` says where `--accept` writes**: into the project's CSV, where the value stands in one. It named only `project.yaml`.

### Settings files, and what `lint` finds

- **`coefficients:` in `project.yaml` or a scenario reaches every model that reads the CSV, from whatever folder.** A logsum spec in a folder or a package
  of its own that names the CSV as `../tour_mode_choice.csv` kept the old values without a word. A model whose CSV is in a folder below was
  refused with "there is no coefficients file", and now takes changes too. A value that the CSV beside it (`file:`) gives as well is refused.
- **`choicegraph lint` names a CSV of coefficients that nothing reads and a misspelt folder of `packages/`** in a project that `extends:` another, with the
  name it was probably meant to have. Such a copy (`tour_mode_choce.csv`, `packages/activitysm/`) changed nothing, and lint said that all was well.
- **A `null` that takes nothing out is refused**, in `inputs:` and `coefficients:` as it was in `steps:`. With a misspelt name (`persosn: null`) the setting
  of the project that yours extends stayed, and nothing said so.
- **Lint notes a key that is probably misspelt in a table of `constants.yaml`.** In a project that extends another, `fare: {bsu: 0}` adds `bsu` to the
  parent's table and `bus` keeps its fare. That is allowed, as a new key can be meant, and lint now asks "did you mean 'bus'?".
- **`save.state`, `save.reasons`, `save.margin`, `kernels` and `skip_failed_households` are refused under `options:`** of a scenario, `project.yaml` or `local.yaml`. A run takes
  them from its own `--option` alone, so there they did nothing, and nothing said so. The message says where to write them.
- **`choicegraph lint` says which scenarios it did not check.** Without `--scenario NAME` it checks the project as it is, and "no problems" could be taken to be
  about the scenarios too. A line now names them. Whether lint passes does not change.
- **A spec under `logsums:` that has a `sample:` of its own is refused by `choicegraph lint` and before the run**, with what
  to do. It passed lint and stopped in the middle of the run. A logsum that another model reads is worked out over
  every alternative.
- **A coefficient or a constant indexed by a column of the alternative is refused by `choicegraph lint`**, such as `p.b[dest.area_type]`
  in a destination model, and the message shows how to write it. It passed lint and stopped the run with an error from Python.

### Coming from ActivitySim

- **`choicegraph import activitysim` looks in the data files for the columns that have fractions and those of true and false**, when they are
  next to the configs. `persons.wage.astype(int)` kept 10.9 where ActivitySim has 10, and two columns of true and false that a row adds up were counted,
  where pandas makes them `or`. Without the files the report says so.
- **Import from ActivitySim: a row that changes a column counts, also where an earlier row of the same file copies that column** (`age, persons.age`, then
  `age, np.where(...)`). The project kept the data file's values and said nothing. Import such configs again.
- **Import from ActivitySim: `pd.cut(...).astype(float)` of a blank stays a blank**, as in pandas. Where the last bin has no upper end, the project gave it the
  last bin's label.
- **Import from ActivitySim: an annotate file may give a column again from a temporary of its own first value** (`x`, `_keep = x`, `x = _keep + 1`). The project
  did not load ("derived columns read each other in a loop").
- **The report of `choicegraph import activitysim` names the columns of ActivitySim's final tables that the project does not write**, such as
  `sample_rate` of the households, `tdd` of the tours and `destination_logsum` of the tours and trips. They were left out and nothing said so.
- **Import from ActivitySim: `final_tours` has each tour's park and ride lot (`pnr_zone_id`) and `final_trips` each trip's parking zone (`parking_zone_id`)**, -1 for
  none, as ActivitySim writes them. The tables were written without them, and the report did not say so.
- **`compare activitysim` scales the park and ride lots of a run on a sample of the households**, as ActivitySim does. It took every lot
  at its full size, so tours that ActivitySim sent off a full lot were reported as choices of the project that differ.

### The Brisbane example

- **The Brisbane example is fitted and calibrated again, and `build.py --estimate --calibrate` gives the values in the repository again.** They were
  fitted on transit times from before a correction to them. And in the survey's file of 2020-21, places of which only the suburb was known counted as
  exact ones, because it spells that answer with a small letter: 6% of the workplaces. The new values are close to the old: 7 of 1,300 estimates
  moved by more than a standard error. The calibrated run meets 398 of its 424 targets, as before, has 607,000 boardings on a weekday, and
  8.6% of tours on foot (7.8% before).
- **The Brisbane example counts everyone who boards.** `check.py` sets a run's boardings of transit beside the tickets that were sold, and counted the
  trip of a family of three as one passenger. Now each of them boards, and the run has 3% more than the tickets say, where the page said 2%.
- **The Brisbane example's page on travel times said that they include 3 minutes to get in and out of the car.** The travel times that the models read
  do not: only the chart adds them. The page now says so.

## 0.3.1 (2026-12-27)

- **Compare, "What they could choose", always shows the numbers of the button that is pressed.** When a click was taken back just as its answer
  arrived, the table could take the answer of the other button and stay faded, until something else on the screen was changed. It was seen in WebKit, the
  engine of Safari, and could happen in any browser on a slow machine.

## 0.3.0 (2026-12-27)

### A new example: Brisbane

- **A model of South East Queensland, made only from open data** (`examples/brisbane`): a travel survey, the map,
  the timetable and the census. It builds the zones, the network and the tables, estimates the models, runs households that add up to the
  census, and calibrates to the newest survey. No data is in the repository or the package: `build.py` downloads each file from its owner,
  and warns and goes on when a file is newer. [Brisbane, step by step](docs/brisbane.md) says what was done at each step, and what the model
  cannot do yet.

### Runs

- **A smaller choice log**, with the same choices: 59% less on the disk for the whole Bay Area under `method: eet` (3.26 GB, now 1.34 GB), and
  39% less under `method: monte_carlo` (50,000 households). It keeps seven digits of `prob`, `logsum` and `margin`, and a run in blocks leaves
  one file for each model, not one for each block.
- **A run in blocks (`--blocks`, `--workers`, `--memory`) gives what the run in one piece gives** in five more cases. `od_matrices` from a table that
  belongs to no household, such as trucks, counted its trips once for every block. A road assignment in a loop did not see what the pass had
  written to the zones. Tours scheduled in the blocks forgot the person's tours scheduled before them. Choices made by zones were logged once
  for every block. A step or a `then:` hook that wrote a count of the choice log to the zones wrote one block's count: it is now refused, with the way out.
  A step that waits for every block also reads the whole log in a run with `--no-save`.
- **A run in blocks keeps what it lost.** The rounds of the shadow prices of every pass are in the log after a loop (`shadow_rounds`), a measure
  that a pass publishes stands in the next one, and `run.json` has the project's git commit. `steps.csv` lists the road assignment once a pass, with
  the time that the last steps really took. A run that failed in its last steps stays failed when it is loaded and saved.
- **What a block cannot do is refused before the run**, in place of a file or a number that went missing: a step that runs in every block and writes to
  `step.outputs`, or gives a loop's pass a number with `step.report`. A column that is text in some blocks and numbers in others stops the run with its name.
  A run in blocks that fails says what its blocks left on the disk.
- **Two machines or containers that share a folder never mix two runs of one name.** A run looks before every step whether the folder is still its own, and
  stops when another run took it. The unfinished run of another machine is no longer replaced: wait for it, or remove its folder. The same holds for a
  run of `--seeds` that still goes after its command was killed.
- **`runs/NAME` may be a link to a folder on another disk.** A rerun keeps the link, and sets the old run aside on that disk. Before, it wrote the new run to the
  project's disk. A folder where a disk is mounted is refused with the way out.
- **From Python, `save()` of a project opened with a scenario or another flow writes to that name's folder**, as the command does. It replaced `runs/base`.
- A run carried on from a checkpoint keeps the checkpoint's shadow prices, also when the checkpoint's folder is written again before it ends. A run's name
  does not end in `.before`, where the run that is being replaced waits.
- **`status` lists two more kinds of stale steps**: one whose Python reads a constant that changed, and one that reads a table whole whose derived columns follow
  another table. `lint` no longer says that nothing reads such a constant.
- **The log's `margin` column is empty unless a run asks for it** with `save: {margin: true}`, or `--option save.margin=true`: how far ahead of
  the runner-up each choice came, under `method: eet`. `explain` works without it. For a model that reads what a later step changed, `--what-if` can
  make fewer choices again than with it.
- **A run says at once what is not on this machine.** When an input file, the skims or a Python package that a step needs is not there, `run` stops before
  its first step and names it with the command that brings it. `lint` lists the same and still passes, and the browser app shows it on the Run tab with the
  command to copy. Before, a run could go on for a while and then stop at the step that read the file. A misspelt step in `--until` stops it at once too.
- **`fetch:` in `project.yaml`** holds the command that brings a project's data files, for these messages. choicegraph shows it and never runs it.
  The MTC starter, `examples/mtc_small` and `examples/brisbane` have theirs ([Say where the files come from](docs/models/inputs.md#say-where-the-files-come-from)). A step of an extension
  names the packages it needs with [`libraries`](docs/develop/extensions.md).
- **When two steps write skims, a model reads the newest of each.** With road times from one step and transit times from another, models went back to
  the first step's skims of the store once the second had run. This holds for a scenario that starts from its base run's times too.
- **`--sample` works in every project**, also where a `data:` function that has no `sample` argument makes the households. It was ignored there.
- **A small sample or a small block no longer stops where nobody has a tour or a trip**, in steps that make rows, allocate vehicles or look up
  probabilities.
- **A full disk.** A run that cannot write its first files puts the run it would have replaced back. Later, a run log that cannot be written no longer
  stops the run or hides the error that did, and `run.json` still says that the run failed. A run folder that a program on a network drive
  holds open is said, as on Windows.
- **`--mode fractional` is refused before the run** when a step needs one choice for each chooser, with the names of those steps and why. The run used to
  get as far as the first of them. An extension's kind of model says so with [`micro`](docs/develop/extensions.md).
- **`status` of a run that failed or was stopped** compares its latest checkpoint. After `--until` a step inside a loop, `run` no longer offers a
  command that is then refused, and a run whose process died is said to have stopped, not to be running.
- `steps.csv` of a run in blocks has the pairs that every block computed, and the engine of the block that had most.
- **`explain` and `cg.model` answer for the scheduling models of every finished run**, also when a later step numbered the tours again or changed
  the time windows, as school escorting does. The run keeps what these models read ([the choice log](docs/concepts/choice-log.md#on-disk)), 3% more log. Asked
  about one household, a call goes through the rounds of that household only: 0.2 s, was 9 s, for work tours in a run of 100,000 households.
- **`explain` and `cg.model` answer for five more kinds of model**: the daily activity pattern, joint tour participation, stops, trip scheduling and vehicle
  allocation. A person's day is explained with [the rest of the household](docs/explain.md#choices-that-hang-together), a trip's hour among those that the
  trips around it left open. They were refused. The other models of the day are now explained on the free hours they
  saw, not on those that the later tours left. In a run of 30,000 households of Brisbane, all 27 models give back the logged chance of every choice.
- `explain --where option=17` works for trip scheduling, whose options are hours.
- **A saved run has the files that a spec names outside its package**, such as a `probabilities:` table in `inputs/`. `explain` stopped without them.
- **A `prepare:` column with the name of a column that the table has hides it from that model**, in `lint`, the run and the saved run alike. The saved run
  refused it. A name of the key, a link or the weight, and a formula that reads the column it hides, are errors that `lint` reports.
- `skip_failed_households` also skips a household whose trip destination or origin has blank utilities. It stopped the run.
- **`choicegraph status` sees an edit wherever a column is declared**: a derived column, a link or a `draw:` in another package's `entities.yaml`, or
  in a `package.yaml`. It lists the steps that read the column, and what follows them. It called such a run up to date, or listed every step
  of the package that held the file. A step with a `prepare: python:` function, or one that runs the models of other steps, counts as reading every
  table: an edit to what any table declares makes it stale, and so does any stale step before it that writes something. A comment, a unit, limits or
  a check there no longer makes anything stale. A run saved by 0.2.0 has one hash of each `entities.yaml`: after an edit to one, `status` lists every step
  of that package and every step that reads a table the file declares. What such a run kept nothing of, `status` names as `not checked`, also after
  `run --from` carried it on.
- **A step that runs the models of other steps** (`step.sandbox()`, `step.other_step()`, `activitysim.disaggregate_accessibility`) is stale when a spec, a
  coefficients file or a constant of those models changes. `status` called it up to date and `run --from` kept its old result. A calibration that moves
  such a coefficient starts its passes at that step, so it may give other shifts than in 0.2. The models that count are those the code names in
  `sandbox.model` or `step.other_step`, itself, by a constant or a loop, or from its `with:`, and every model when it does not say which.
- **`status` sees a package added to `run:`** and lists its steps as `new step`, and `run --from` runs them, or says to run the project from its start when the
  package declares a table or a column that the checkpoint lacks. They said `up to date` and `nothing to rerun`. `status` also works after a package was
  taken out and its folder deleted, and no longer lists the steps of another flow of `run:` as new.
- `choicegraph status` also lists the steps that read a column that an edited step no longer writes, as after a change of its `as:`.
- **A run carried on with `--from` is refused** when a constant changed that a step already run reads through a derived column, or when a loop was
  put over steps that already ran. It mixed the old value with the new one, or finished without the loop. `--seed 0` with `--from` is refused too, as
  any other seed is: it was ignored.
- `choicegraph trace households.income` also names the steps that read the column through a derived one, and says through which.
- `--option draw=007` keeps the value as it is typed, and so does `2020_10`, so an input file with such a name is found. They became 7 and 202010.
- A study can vary a coefficient that its scenario changes with one row for several keys (`low|high/bus`). It was refused as "changed twice".
- **`choicegraph compare` and the Compare tab match a summary's rows when one run has a label more**, such as 2+ beside 0 and 1, or 2.5 beside 1
  and 2. They could show a row twice or compare it with the wrong one. `compare` no longer stops when nobody is in a table of shares in
  one of the runs, and says which run that is.
- **An empty link stops the run.** A person with no household, or a tour with no person, went on without a word: the inputs check now names the rows
  before the first model. Where a link may be empty, such as the work zone of who doesn't work, write `missing: ok` at it in entities.yaml. The tables of the
  ActivitySim extension say so already; **a project with links of its own may have to add it.** A link that no row has a value for is one that a model fills, except the
  link to the household.
- **A run in blocks keeps the rows that belong to no household.** Where `missing: ok` allows a person with an empty household, that person was missing from a run with `--blocks`,
  `--workers` or `--memory`, with all tours and trips. They are in the first block now. A trip that names its tour and no person goes with the tour's
  household, where it was missing too, also when `skip_failed_households:` skips the household or `save: {reasons: ...}` keeps its reasons.
- **Firms with shadow prices choose the same with `--workers N` as in one piece.** Their demand was counted once for every process, so the prices, and the
  zones they chose, were others. Such a step now runs in one process, and the plan says so.
- **New households, tours and trips no longer get one key in two blocks.** `step.world.new_keys` counts on from the last key, and each block has its own, so the
  first new household of every block was one household. A run in blocks now refuses it for a table that the blocks divide, and stops when two blocks gave
  a row the same key in another way. Make the key from the row it is for, with `step.new_keys`, or as `10**9 + person_id` for a person who moves out.
  New persons that a `data:` function numbers with `world.new_keys` have the keys of one piece with `--workers` too, or the run stops as the tables load.
- **`step.new_keys` stops the run when a row of the table has one of the keys**, such as a household of the file with the number that a new household would get. The new row
  took its place without a word. Use `10**9 + person_id` there.
- **Rows that a step makes from the zones, such as the trips of trucks, count once in a run in blocks.** Every block made them all, and the run held each once
  per block. Make them in a step of their own: one that also reads persons, tours or trips now stops such a run at its end.
  The tours that a model of firms makes count once too, and tours that a step adds for persons it knows are in the block of the person.
- With `--workers`, a household that a step makes before the blocks is no longer lost, with its persons, and a column or link that only a few rows
  have a value of no longer stops the run. When persons of several households move to one new household before the blocks, the run stops and names it, where it
  lost them: `--blocks 1` runs it, as it now does any project that blocks cannot run.
- **A `data:` function may add persons to the households of a file, also with `--workers` and `--sample`.** Both stopped the run. The persons of households
  that are not in the run, or in another process, go.
- **A sample holds every member of its households.** A person of a file whose other link leads to a household or a person out of the sample was left out. That
  person now stays, with that link empty. A row of another table that links to two households or persons, such as a lift, is in the sample only when both are,
  as before.
- **`write_tables` counts the homes or the people of a zone over all households.** It works through the households a chunk at a time, and counted those of the
  chunk only, without a word: with the default settings, in a run of 1.4 million persons. The same for a column of the zone that `columns:` reaches by a path.
- `status` lists `write_tables` when the end of a path in its file changes, such as `household.home_zone`. It called the step up to date when the file wrote no
  table of households.
- A table with `only: true` has the same rule for its columns whether or not a path or a logsum is among them: a column that no input and no step fills is
  refused before the run. Beside a path it was written empty. In runs saved before this, `status` lists such a `write_tables` step as changed.
- **A key that an input file has twice stops a run with `--workers` as the tables load**, with the message of a run in one piece. The run went on when two
  processes held the two rows.
- **`--sample FILE` works in a project whose `data:` function takes `sample`**: the function gets the list of the ids in the file. It got the file's name, and the
  run stopped. The ids may be written `3.0`, as pandas writes a column with a gap, and a blank row is left out.
- A Python step that reads the choices of a model from the shared phase is refused in blocks however it names the model: in a constant at the top of
  `steps.py`, in a function that it calls, or in a loop over `step.log.models`, and also when it takes the log whole (`step.log.choices()`,
  `step.log.frame`) and picks no model. It could read no choices, or one block's, without a word. Any ordinary filter on `model` counts as picking
  one, and the message says what to write. `status` lists such a step when any model changes.
- **A sample of households takes everything below its persons along.** A table in `inputs:` that links to persons, and not to households, stopped every run
  with `--sample`.
- **`skip_failed_households: 5%` is 5% of the households by weight.** With household weights the skipped ones were counted, and then compared with the
  weight of all, so a run went on far past its limit. A limit given as a number still counts households.
- Ids that a file holds as `1.0, 2.0`, as pandas writes a column with one missing, load like whole numbers. An id with a fraction is an error that names
  the table and the column.
- A CSV may have a hundred whole numbers before its first decimal: a scenario's coefficients, the probabilities of `extend:`, a links file and the pairs of
  a two-zone store were refused. A changed row of coefficients with an empty value is an error that names the row, not a Python traceback.
- **In a container with a memory limit, the cache of files counts as free.** After one run little looked free, and the next was cut into many small
  blocks: 50,000 households took 9 minutes in a test, now 40 seconds, with the same choices.
- **A run held to some of the cores uses those**, on Linux: `--workers auto` under `taskset`, a batch scheduler or a container's set of cores
  (`docker run --cpuset-cpus`) started a block for every core of the machine. A container's limit on processor time (`docker run --cpus 2`) is not
  seen: give `--cores 2` there.
- **`check(by=)`, `shares(by=)` and `choicegraph explain --by`** take any column of the choosers, also one that the model does not read. The choosers with an
  empty cell are a group of their own. A column with the name of one of the result's own, such as `alternative`, is refused with a message that says what to do.

### Python steps

- **What a step writes to a declared column with `step.attach` is stored**, so derived columns and counts over it follow. They kept the old values.
- **A table step sets a link** that it names under `writes:` and returns as a column. A changed link that it does not name is an error, as are a table that
  a step or a `then:` hook returns where nothing reads it, and text for some rows of a column of numbers.
- **A model that a step made ready with `step.prepare` stops** when the step has changed a table that it reads, in place of mixing old and new values.
- **A call on a scheduling model of a run that 0.2 saved stops** when a later step has numbered the tours again, and names that step. It gave wrong
  probabilities.
- `log.choices("tour_mod")` and `log.reasons_for` refuse a model that has no choices, with the nearest name. They gave an empty table.
- `save_coefficients` makes the folder it writes to. Rows with a weight can be added to a table that stores none, whatever the order of their columns.
- `step.team.divide(name, n, fn)` in a Python step or a kind of model works out an array for `n` zones, a share in each process.
- `np.log(x)`, `math.log(x)` and `pl.col("x").log()` in a step are a logarithm. A name before `.log` made lint and the check before a run ask for `log` under `reads:`.
- For kinds of your own: `ctx.every_row(table)` gives every row of the choosers' table where `ctx.table(table)` gives the chunk's, and `ctx.with_choosers(...)`
  puts other rows of the choosers in a context.

### Calibration

- **How sure a target is.** With an `n` column in a target's CSV, the observations behind each row, choicegraph works out the row's sampling
  error, holds the row no tighter than twice that error, and shows `n` and the row's own `count` in the report. So a target from few observations pulls less.
  A row with a `tolerance` of its own keeps it, and `widen: false` turns this off. **A calibration whose CSV has an `n` already may
  give other shifts than in 0.2.**
- `choicegraph lint --calibration` and `calibrate` warn of rows with an error of 25% of the target or more, and more strongly over 50% (`warn:` sets
  other levels), and of a shift that rests on such rows. They stay in use: `no` in a `use` column leaves a row out, and the results still show it.
- **Targets from a survey.** With `survey:` in calibration.yaml, the survey project that `choicegraph estimate` reads, a target with no `file:` is
  worked out from the survey's own tables with the same summary as the run's, with weights if it has them, and comes with its `n` and `count`.
- **Any number a run gives can be a target**: a Python summary, a `min` or a `max`, or a choice whose probabilities a calibration cannot
  work with. Name the shift that moves it, with `link:`, and each pass runs the models again, counts the number and learns how strongly the shift
  pulls. These were refused before.
- **How far off a shift could be.** At the end a calibration measures how far each shift could go, the others making up for it, before the
  targets showed it, writes it to `shifts.csv` and the report, and warns of a shift that the targets barely hold
  ([Does anything hold this shift?](docs/calibration-targets.md#does-anything-hold-this-shift)).
- **A closer fit when targets pull apart.** While a row is outside its tolerance, the `newton` method measures again before it says that nothing helps
  any more. It measures with a nudge of 0.001 in place of 0.1, which was too large for a coefficient of minutes or miles. On 80 test problems with
  targets that cannot all be met, the sum it lowers ended up to 4.9% above the lowest there is, and now at most 0.3%. And when the smallest sum leaves a
  row outside, it takes other shifts that have every row inside, if it finds any. **A calibration may give other shifts than in 0.2**,
  most where its targets cannot all be met.
- **A nest's scale stays valid by itself.** A shift of `mu[NEST]` goes no lower than 0.01 and no higher than the scale of the nest around it. Before, a calibration
  that went past stopped with an error unless the entry had limits. The docs now say
  [which targets and limits](docs/calibration-targets.md#coefficients-other-than-constants) coefficients other than constants need.
- **Carry on a calibration that stopped**: `choicegraph calibrate NAME --resume` goes on from the last pass, after Ctrl-C, a failure or a killed
  process, and ends in the same coefficients as one that never stopped. With `--passes` it gives more passes to one that used them up. When a target
  has changed since, it starts from the best shifts so far.
- A calibration that stopped at one of its `bounds:` can be run again after `--accept`. The rounding of the shift could leave a coefficient less than
  a millionth over the bound, and the next `lint` or `calibrate` then refused it.
- **A calibration whose shifts reach their limits gets nearer its targets.** When some shifts ended at the limits of `move:`, the others could stop
  well short of the best result within them. Such a calibration may give other shifts than before, and takes some more model calls.
- **A calibration keeps the pass that met every target.** It could keep an earlier pass with a row still outside.
- **Several shifts for numbers counted from each rerun work together.** A higher constant for the train takes trips from the bus, and each pass now
  learns that too. Such a calibration could drift away from its targets.
- A calibration to a Python summary goes on when nobody chooses a rare alternative in a later pass: that row is then 0, when the target's
  `value:` is a column named `count`, `sum` or `share`. It stopped with an error.
- With `--sample`, the counts and sums of a target with `objective: false` are compared with the sample's share of the target, as the calibrated ones
  are. They looked far outside. The line on a target also names the rows that the run has no value for.
- **A target for bins of equal width finds its bins**, in every pass. With `bins: {start: 0, width: 0.1}`, a target row written `0.2,0.3` was set beside 0, since the
  computer's edge is 0.30000000000000004. A calibration to such a target may give other shifts than in 0.2.
- `calibrate --resume` that starts over, because a target has changed, reports the values from before its own first pass, not those of the calibration
  that stopped.

### Estimation

- **A nest that holds every alternative is fitted rightly in any order.** `choicegraph estimate` gave the probabilities to the wrong alternatives when
  such a nest listed them in another order than `alternatives:`, and reported wrong coefficients as settled. Fit such a model again.
- **Coefficients that settle a choice between them are no longer reported as fitted.** When everyone below some distance walks and no one above it
  does, the constant and the distance came out in the thousands with a t of 30. One of them is now held at its value, and the report
  says why ([What is held](docs/estimation.md#what-is-held)).

### Settings files

- **`choicegraph new` copies every file of the starter**, yours to change: each model with its coefficients beside it, and a `README.md`.
  `--extends STARTER` makes a project that holds only what you change ([`new`](docs/cli.md#new)).
- **A model's file says less.** `model:`, `coefficients:` and `alternatives:` are needed only where they add something, and a sample of zones
  needs no spec of its own ([Sampling alternatives](docs/models/spec.md#sampling-alternatives)). Models choose as before.
- **A few coefficients can stand in `project.yaml` or a scenario**, without a CSV
  ([Changing a few coefficients](docs/concepts/changing-a-project.md#changing-a-few-coefficients)).
- **`inputs:` and `constants.yaml` of a scenario, and of a project that extends another, hold only what changes.** The rest stays, and `null`
  takes a key or a table out.
- **`estimate NAME --accept` writes the fitted values into the CSV beside the model** when that file is the project's own, as
  `calibrate --accept` does.
- **Smaller things:** a mistake in `local.yaml`, `calibration.yaml` or `estimation.yaml` names its line, `choicegraph schema --vscode` checks
  the first two as you type, a new `project.yaml` shows the common settings as comments, a `rename:` of a column that the file lacks no longer
  stops a run when the file has the table's own name for it, and `1e-3` is a number.

### The browser app

- **The Households tab follows one household of a saved run through its day**, on a map and a timeline, with the chance of every choice. Open
  a choice to see what else was available, why it was not taken, and what would have changed it. The list of households begins with the least
  likely choices of the run ([Households](docs/ui-results.md#explain)). The demo in the docs has the tab too, with nine households.
- **`map:` in `project.yaml` names a GeoJSON file with the shapes of the zones**, and the map of the tab draws them. Without it each zone is a dot.
  No run reads the file, and the runs that you have show the shapes too ([The shapes of the zones](docs/models/inputs.md#the-shapes-of-the-zones)).
- **What a run needs for the tab:** its tables, so not `save: {state: false}`, and whole choices, so not `--mode fractional`. With
  `method: monte_carlo` the tab does not say what would have changed a choice. Three derived columns
  of the trips, which no model reads, tell it more: `minutes`, how long a trip takes; `uses_car`, whether it takes a car of the household; and
  `clock`, the hour at which a period begins that is not an hour long. The MTC starter now has `minutes` and `uses_car`, the SANDAG starter
  `uses_car` and `clock` ([What a project can tell the page](docs/ui-results.md#what-a-project-can-tell-the-page)).
- **A loop has its own page**, opened by clicking it in the run order, where its two limits are edited: its most passes (`max_iterations`) and the share of demand it stops under
  (`until: {demand_change}`, typed in percent). The numbers are changed where they stand in `run:` of project.yaml, listed with your other
  changes, and undone like them.
- **Start a calibration** in `choicegraph ui`: **Calibrate it** on the Run tab shows what a calibration will move, which steps it runs again and
  which targets it aims at, before it starts. Each pass then shows how many target rows it met. One that stopped, or used up
  its passes, has a button that carries it on.
- **The report of a calibration** in `choicegraph ui`: open its run on the Results tab. It says how many target rows are met and which are still
  off, draws every row before and after beside its target, and shows what the calibration changed. Click a row to see which changes moved it, and
  by how much. The sample behind each target is beside it, marked where it is small.
- **What people could choose**, beside what they chose: a switch on the Compare tab shows, for each option of a decision and each group of its
  choosers, how many it was available to and how many chose it. Count only the options with a 5% chance or more, group by any column of
  the choosers, their person or their household, and narrow it with the filters of the tab
  ([What people could choose](docs/ui-results.md#what-people-could-choose)). It is worked out from a saved run, so nothing has to be run again.
- **Compare uncertainty studies** on the Compare tab: a card says what each study takes as uncertain, side by side, and the Values view shows
  the range of every value, over the draws of a study or over seeds. Click a row of an open decision to see each run as a dot, and what moves it.
- **What you type is what is kept.** A setting typed over while the one before was being saved could write a number nobody typed (7 and then 20 gave 70), and
  going back to the old value was lost. A skim and its multiplier typed one after the other lost the first of them, and a mode just added to a class of trip
  matrices got no people per vehicle.
- **Compare and Results keep up.** A run made again under its name shows its new numbers in an open Compare page a few seconds after it has finished, and an
  open Results page says so when an edit makes its run stale. A filter in Compare keeps its `>` or `<` when its other end is changed.
- **Revert all** and **Revert this model** also put back what was changed in a step before it was taken out.
- The app opens and edits a YAML file with a tab before a comment, and a CSV of coefficients whose notes have a line break. `calibrate --accept` and
  `estimate --accept` could cut such a note and leave a CSV that did not load.
- The app starts and carries on a calibration after the summary of a target from a survey was edited, such as with another `within:`. It refused the target's
  old CSV, though the command worked it out again. When the survey itself fails, the app names the step that failed.

### Transit

- **Riders ride a line before they get off it.** Between zones that share a stop, the transit skims could show a trip with no minute on board, and riders whom
  no line serves were assigned all the same. Such riders now ride a line or are counted as having no transit. **Transit skims can differ from those of 0.2.**
- Transit takes networks that stopped it or gave a skim of 0 before: zones in any order in the skim store, a walk to a stop that goes one way only, and a
  period in which none of a class's lines run. Of two walk links between the same nodes, riders take the shorter, not both.

### Coming from ActivitySim

- **Park and ride.** The import of ActivitySim configs now takes `park_and_ride_lot_choice.yaml` and all of its settings: who can use a lot, full
  lots, lots for tours from work, and lots in the logsums. On ActivitySim's example with made-up lots all 5,000 households choose
  what they choose in ActivitySim, and `choicegraph compare activitysim` compares these models too
  ([Park and ride](docs/extensions/activitysim/park-and-ride.md)).
- **Parking location is imported rightly.** With `parking_location` switched on, as ARC's configs allow, the import took the spec's segments for
  the alternatives, and `lint` refused the model. It is now a [choice among the parking zones](docs/import-activitysim.md#where-a-trip-parks). In
  ActivitySim 1.6.0 and here, all 4,207 trips of an ARC run park in the same zone.
- **The trip matrices count a car to its parking zone** where `parking_location` runs, and from there on the way back, as ActivitySim's do. The new step
  [`parked_trip_ends`](docs/extensions/activitysim/location-models.md#cars-that-park-in-the-trip-matrices) does so in any project. On ARC's example
  the matrices are the same as ActivitySim's, but for its evening ones, which hold the trips of the whole day there. Import again to get the step.
- The import takes every skim file that `network_los.yaml` lists. It left them out when there were several. Its report names the coefficient without a
  value and its file, and shows an expression that it cannot read as it is written.
- `choicegraph compare activitysim` no longer counts it as a difference when neither side makes a choice for someone with nothing open to them, such as
  a trip with no parking zone in reach.
- **Import a folder again to get these fixes**: a project that an earlier version imported keeps its old specs.
- **The import reads blanks as pandas does in more places.** A comparison with a blank is false also inside another comparison and in a test of four or more
  conditions, and a person with a blank is among the others that a row counts. The import now sees `pd.isna(x)`, `np.isnan(x)` and `df['x']`, follows
  the columns that it names itself and those that a row makes from one with blanks, and looks for empty cells in the data files in the `data` folder next to
  the configs. All of this holds for -999 rows too, also those of CDAP and those on a column that a mode choice's own preprocessor makes: such a row
  stopped the run at the first blank. The report names the files that are not there.
- **A yes or no that a model gives its choosers only is a no for everyone else**, as in ActivitySim: `as: {work_from_home: work_at_home}` leaves no blank in a column
  that entities.yaml declares, as it already did in one that it does not. An annotate file, a spec or a final table that asked for the no left those persons out.
- A -999 row that fills a blank (`df.m.fillna(0) < 30`, where a preprocessor makes `m`) closes the alternative to those with a blank. It stayed open to them.
- `&` and `|` in a spec's row without `@` join whole comparisons inside every pair of brackets, as in pandas: `time * (a > 1 & b > 2)` became another term.
- A row that one segment's spec has twice adds twice. It counted once. Columns of 0 and 1 made with `isin` or with several conditions add up: the sum of two was
  at most 1.
- A label with two spaces in a row keeps them. It matched nothing in the data.
- **A short `models:` list imports a project that loads.** The mode choice that a `LOGSUM_SETTINGS` names is imported as a spec without a step when
  `settings.yaml` does not run it. The location models named a file that was not there, and the report did not say so.
- A destination choice with a blank `LOGSUM_SETTINGS`, or none, is imported without logsums, and a row that reads one reads 0. The model could not load.
- A row that gives a value to the keys a constants table lacks (`df.area_type.map(WAIT).fillna(0)`) gives that value, a size-term segment whose weights are all
  0 has no zone to choose, and any number can be a coefficient in a segment's spec. The first two stopped the run, and the last the import of the model.

### Model specs

- **Numbers in a spec's utilities, attributes and availability rules are float64.** `//` and `%` by zero, products past 9e18, and `exp`, `log`, `sqrt`, `sin`,
  `cos` and `log1p` of a true/false value could differ between a small run and a large one, or were right to a few digits only. Columns under `derived:` and
  `prepare:` keep whole numbers whole.
- A `grid:` of alternatives keeps decimals (1.5) that come after 100 rows of whole numbers. They were cut to whole numbers.
- The error of a model behind a logsum says that `skip_failed_households` and `allow_zero_probs` do not reach into it.
- **Errors that name the mistake.** Text where a number belongs is said with the term, the column and the text. An empty CSV of coefficients, a row
  with no name and a file that is not UTF-8 say so. A name that an attribute cannot have says what it already means. A missing logsum or
  sample spec is said with the model that names it, also from Python. Constants and quoted text are shown as the spec writes them.
- When no alternative is left, the error of a model with a sample counts over the zones each chooser drew, and names every chooser with nothing to draw.
- A derived column finds row `1` of a constants table for the value 1.0 also in a column that has a 1.5.
- `logsum_via: lots.yaml` in a mode choice spec: where another model reads its logsum, a lot is drawn for each destination with that spec, and
  the logsum goes through it. So destination choice sees how near a lot makes a place. `via.X` reads a column of the lot.
- In a spec with `od: {via: alt}`, `od.`, `do.` and `dest.` now read the chooser's own trip. Before, lint refused them.
- **A true/false column counts as 1 and 0 in every formula.** Under `derived:` and `prepare:`, a sum of flags minus a flag could give 4294967295, and a
  product, a difference, a minimum or the negative of flags stopped the run. `x in [1, 2]` works there on a column of any kind of number too.
- An empty cell of a true/false column that a formula adds or multiplies stops the run with the message about blank utilities, which names the model, the
  choosers and the term. A comparison by size (`chooser.flag > 0`) is false for it and the run goes on, as for a column of numbers. Both were a Python error.
- **Two empty cells of a text or a true/false column are not equal in a spec.** `chooser.a == chooser.b` held for a person with neither value, and `!=` did not. It
  is now as for columns of numbers and as in pandas, so a term with such a comparison can change its results. `isnull(chooser.a)` asks for an empty cell.
  The first letters of an empty cell, `left(x, 2)`, are an empty cell too: they were an empty text, equal to each other. `<` and `>` of a text column are
  false for an empty cell, where the run stopped.
- **`left(x, 2)` and `to_number(x)` work in a model that chooses among the rows of a table** (`alternatives_from:`), and on a text column whose first cell is
  empty. Both stopped the run with an error of Polars that named no term.
- **A difference of two columns of unsigned 64-bit integers may be below 0.** It came out as about 18 quintillion and gave wrong choices.
- **Text in quotes is compared as it is written**, also with two spaces in a row, such as `'20  to 30'`, in a spec, in `checks:` and in a choice among the
  rows of a table, and the browser app writes it back so. It was read with one space and never matched.
- **Two rows of a coefficients file that match equally well are an error** also when the file has a row with a lone `*`. One of them was taken without a word.
- A row with a lone `*` and a value for each alternative covers a coefficient with several keys, such as `p.asc[income, purpose, alt]`. The run asked for
  the very row that was there.
- In a choice among entities, a filter can read through a link (`chooser: firms[home.cbd == 1]`); it passed lint and stopped the run. `status` and `trace`
  know what it reads, and lint names a path that leads nowhere and a filter that counts other rows. A missing demand or supply in `shadow_pricing:`
  stops with its column and ids.
- **A sample of zones on the way (`via: alt`) in a two-zone project** read the alternative's zone where the spec names the chooser's own destination,
  `dest.`, so it was drawn with wrong weights. **Such a model gives other results than in 0.2.** `choicegraph estimate` no longer takes such a term for
  the size of a zone.
- `availability:` works in a spec of the ActivitySim `accessibility` kind: a destination it rules out adds nothing to the column, and a zone with no
  destination left has 0. The column was not a number before, or the run stopped.
- `isnull(x)` in a spec takes a column of text too, and whole-number alternatives are written in `nests:` as in `alternatives:`, without quotes.
- **A spec can read a column through a link from a table to itself** (`friend.age`, `parent_tour.mode`), whatever `chunk_mb` is. The run stopped with
  "keys have no match".
- **Zones that choose among the zones see all of them.** A model with `unit: zones` and `alternatives_from: zones` that ran in more than one chunk chose, without
  a word, among the zones of each chunk only. Its results change where it did.

### What `lint` finds

`choicegraph lint`, and the check before a run, now find these mistakes. Each of them ran without a word and gave other results than were meant:

- In a spec: a function given too many or too few values (`exp(a, b)`), nests that hold each other, and a nest with the name of an alternative.
- In `project.yaml`: a changed coefficient row with a key that no row of the CSV has (`lwo` for `low`) is noted, and so it is by
  `with_coefficients`. Under `steps:`, a `null` for a setting the step does not have is refused, and `chunk_mb: null` now gives the step all its rows at once.
- `as:` with the name of a derived column, a link, the weight or the key of the table.
- A column that a derived column or a step reads before any step has made it, and a skim, or a period of one, that a derived column reads and no store holds.
- The coefficients of a model that is only used for a logsum or a sample, a misspelt column under `rename:`, a `sample:` that a run refuses, and
  a top-level key of an extension's `models.yaml`.
- A mode that no trip can have, in `od_matrices`, in `trip_distances` and in the `pnr:` settings of tour mode choice.
- In other settings of the extensions: a vehicle allocation `column:` that the spec's `prepare:` does not make, unknown settings inside
  `disaggregate_accessibility` (and a run warns when its `where:` matches nothing), person types of the daily pattern that are not lists of
  whole numbers, and a road assignment's `scale:`, `gap:`, `algorithm:`, `periods:`, `max_iterations:`, `cores:` and `pce:`.
- A scheduling model that stores nothing: its `sequence:` has a `timetable:` and no `keep:`, though its tours have columns for the start and the end. Those
  columns stayed empty and later models read blanks. The example in the docs had this mistake.

Its messages improved too. A mistake in `entities.yaml`, `run:`, `sample:` or `steps:` has the file and line of the key to change, in the project that wrote it
when that is a parent, and the nearest name. A `steps.py` that is not Python, and an extension whose code fails, are one line with the place in place of a
traceback. A list, a number or a blank where a setting of an extension takes a name is refused. `add`, `remove` and `update` on a list or a set of
your own are no longer read as writes to a table.

### Speed

- Work and school tour scheduling take about a sixth less time: a tour's own values are looked up once for its mode choice logsums, not again
  for every pair of periods. Models choose as before.
- School and workplace location with `ctramp` or `daysim` shadow prices read the mode choice logsum of a zone that a person draws again from the
  round before. Over 10 rounds for 500,000 MTC households the two steps took 132 s in place of 190 s, and 141 s in place of 160 s with
  `method: monte_carlo`. The choices are the same. An extension's kind that runs its model in rounds can do so too, with `KeptLogsums`.
- `choicegraph estimate` fits a scheduling model in about a quarter less time and a vehicle type model in about a sixth less, with the same estimates.
- With Numba before 0.68, compiled kernels are kept for the next run too. Each run compiled them again.
- **Less work in every run**, with the same choices. A step works out only the counts and sums of a table that it reads, the check for missing values in
  `availability:` works out only the rules that one may decide, and a model is not measured again for each round to cut its chunks. On 50,000 households of
  the MTC project, the counts and sums take 1.5 s in place of 2.9 s, and the check 0.7 s in place of 1.8 s, of a run of about 30 s.
- **`--workers` takes less work.** The processes of the shared phase divide the zones of an ActivitySim `accessibility` step, where each worked out all of
  them, and the blocks of a project opened by a relative path (`choicegraph run .`) no longer read every spec again: about 2 s of processor time a
  block for the ActivitySim starter.
- In the browser app, a click on a saved run of the MTC starter takes about 0.22 s of processor time in place of 0.56 s, and typing a number 10 to 20% less.
- `choicegraph import activitysim` takes 16 to 27% less processor time on three of ActivitySim's examples.
- A project that changes thousands of coefficient rows, as an accepted estimation can, loads and lints at once: with 12,000 changed rows `lint`
  took 18 seconds, now 2. The time went with the square of the rows.

## 0.2.0 (2026-12-26)

Calibration, estimation, uncertainty studies, a browser app (experimental), `explain` in plain sentences, a comparison with
ActivitySim choice by choice, Windows, a faster demand and supply loop, and a review of the whole code: bugs put right, faster
start and lookups, and modules in folders. Models choose as they did in 0.1.0, except where a fix below says otherwise. The
first run after the update compiles the kernels once more.

**Run your base again after the update.** `explain` and `compare` may not read a run that 0.1.0 saved: a run of the MTC starter
they refuse, as a setting of its school escorting changed. Import ActivitySim configs again too, to get the import's fixes.

### Studies and scenarios

- **The Compare screen** of `choicegraph ui`: any number of saved runs beside a base, a chart for every model and every summary, with
  the range over seeds. Filters on households, people, tours and trips, also by the county a zone is in or by what a model chose, narrow the
  whole page, and need no new run. A study is one entry: each number with its range and the input that moves it most.
- Segments: `segments.yaml` names parts of the population, such as `low_income: {households: income < 50000}`. The Compare screen saves its
  filters there, `choicegraph compare --segment low_income` prints and writes the same tables, and `lint` checks the filters.
- `choicegraph compare a,b,c` puts several runs in one table, and `choicegraph compare STUDY` a study's results with their ranges, with what
  every model chose. `--models` does so for one run, which is otherwise printed the same way: the totals, then the summaries that changed most.
- A run that keeps its results only (`save: {state: false}`), and each run of a study, works out these tables as it ends, for everyone and for each
  segment, and keeps them in `outputs/panels.parquet`.
- `choicegraph ui PROJECT` (experimental): the project in your browser. Each model is one table, a row for a term and a
  column for an option, with every number to edit in place. Tabs show its nests as a tree, availability and attributes, and a
  **Match by** strip says where the keys of a table of shares come from. Undo one change, revert a model or all of them. It
  also changes settings and the run order, starts and follows runs, and compares them. An extension's `words.yaml`
  gives its names in plain words.
- **The Graph tab** of `choicegraph ui`: the whole model on one page, a card for each stage and every step by name. Click a step to see what
  feeds it and what it feeds, **All the way** for all that a change to it can reach, or a table to see which steps write and read it. A step opens
  from there to edit it, and **Show in the graph** in its menu leads back.
- The page of `choicegraph graph -o page.html`, also the `graph.html` of a run, has the same drawing. It opens on a phone too, and is a third of the
  size (240 KB, was 700 KB), as it no longer carries vis-network.
- **Try the app** in the documentation: a demo of the browser app to click through with nothing installed. Change a number, run it and compare. Its
  results are prepared: the docs site records them from the app at every build.
- A saved run's folder has `progress.jsonl`: a line as each step starts and ends, also in each pass of a calibration, for a
  program that follows the run.
- `choicegraph study NAME` runs `studies/NAME.yaml`: which constants, skims, coefficients and options are uncertain, and by how much. It
  runs the project as it is and once with every draw, for its scenarios too, as many at once as fit in memory, and says how far each result can
  move and which input moves it most: printed, as a page (`report.html`) and as CSVs. The same command carries on after a stop, and
  a higher `--runs` adds runs.
- A scenario can read some of the project's skims times a number, `skims: {times: {"*_FAR": 1.2}}`, without another skim file: the store
  stays shared, and skims kept as codes cost no memory. `choicegraph schema` writes a schema for scenario files too, and `lint` checks them with it.
- `save: {state: false}` (or `--option save.state=false`) keeps a run's results only: a finished run has nothing in `state/` but the shadow
  prices. It used to leave the skim versions of its loops, hundreds of MB with a road assignment, and other files that only a loaded run
  reads. What such a run can't do says so, and why.
- `--scenario` takes the path of a scenario file too, one that ends in `.yaml` and need not be in the project's `scenarios/`. So do
  `choicegraph.run`, `open`, `lint`, `config` and `status`. `run.json` keeps the path under `scenario_file`.
- `choicegraph run --scenario S --base RUN` (and `base=` in `choicegraph.run`) starts the scenario from the final road times and shadow
  prices of that run, a name or a folder, instead of `runs/base`. `run.json` keeps it under `base_run`, and `compare` uses it.
- A scenario's loop that starts from the base run's road times links to the base's files instead of copying them.
- `choicegraph compare` matches a Python summary whose text repeats (a mode for each zone) on its whole numbers too; it paired
  every row with every other of the same text.
- `choicegraph compare` no longer lists a coefficients file as edited when the scenario changes that file and a later model reads its
  logsum. A scenario file called `base.yaml` needs `--name`, as `runs/base` is the project's own run.

### Explain

- `choicegraph explain` answers in plain sentences. For one choice it says what was taken, how likely that was, and what spoke for and
  against it beside the likeliest other option, and whether the random draw decided it. For one option it says how many took it, how
  many the model expected, and what sets them apart from those that could have taken it and did not. For a whole model it lists every
  option beside what the model expected. `--detail` prints every part of the utility side by side. `Project.explain` returns the same.
- `explain --what-if` says what would have changed a choice: the choices are made again with the same random draws and one part of the
  utility that counts for more or less. `--what-if parking=2` makes one change and says who switches. In Python:
  `project.explain(..., what_if={"parking": 2})`.
- The answers of `explain` have colours on a terminal: one for the option taken, one for the others, green and red for what speaks for and
  against, and one for the random draw. A file or a pipe gets plain text; `NO_COLOR` and `FORCE_COLOR` are read.
- `explain --shares` and `--shares --analytic` print the same kind of table as the other answers, with shares in percent.
- `labels:` in a spec gives the parts of a utility plain names for `explain`, such as parking or fare, also where one coefficient
  multiplies a sum of several things. The MTC starter's mode, destination and car ownership models have them.
- `explain` works for nearly every workplace and school location choice, and for the school escorting models, without reasons kept in the run.
  Where the saved tables do not give the probabilities the run logged it counts those choices, and it says plainly which models it
  can't explain.
- `explain --where key=...` with a key that made no choice is an error; it said that 0 choosers chose.
- `explain --top` lists 3 reasons for and 3 against (it listed 2 in all).
- `skims:` in project.yaml may list several stores, each laid over the ones before it, so that a small file of matrices adds to a big
  one that every scenario shares ([skims](docs/skims.md)). A run saved by an earlier version starts again, not from its checkpoint.
- A class of `aequilibrae.assign` takes trips from the skims with `trips:`, in vehicles, such as trucks or traffic from outside the
  region. The `volume` of links.parquet now counts vehicles in every class; `volume_to_capacity` still uses `pce:`.
- `examples/mtc_region/build.py --other-traffic` puts trucks, commercial vehicles, cars from outside the region, ride hail and taxis on
  the roads, and [a new page](docs/bay-area-counts.md) sets the whole Bay Area beside the traffic counts of 2015.
- `examples/mtc_region/build.py --calibrated` makes the region's project with models calibrated to the targets of its surveys, and
  [a page](docs/bay-area-calibration.md) shows the roads, the transit riders and the commuters before and after. The three calibrations are in the
  example, and `examples/mtc_region/targets.py` fetches the targets of the Metropolitan Transportation Commission for them.
- The docs have [a section on the Bay Area](docs/bay-area.md), from the raw data to the calibrated models, with a video.
- `choicegraph study` says again that a project without `skims:` has none to vary; it complained about the skim's name instead.

### Roads and transit in a loop

- Each road assignment starts from the volumes that the last pass ended with, and AequilibraE goes on from there. The first pass, whose
  trips the second replaces, stops at 10 times `gap:` (0.01 at most). The Bay Area's roads with 50,000 households need 17 and 8
  iterations in the third and fourth pass, where they needed 54 and 48.
- `skim_again:` under `transit:` keeps a period's transit skims until some line on the roads takes this many minutes more or less than
  when they were made. The MTC examples set it to 1. With the roads' start it takes a whole run with transit from 41 minutes to 32.
- `aequilibrae.transit_assign` finds only what it needs when a class has `key:` lines: 284 s for those riders, where it took 415 s.
- A transit search no longer waits for the thread of AequilibraE's progress bar, which sleeps half a second at a time.
  `examples/mtc_small` takes 71 s, where it took 91 s.
- A road assignment frees its matrices before the next one starts. A run of 50,000 households peaks at
  2.6 GB with transit and 1.5 GB without, where it was 3.8 and 2.0 GB.
- The `aequilibrae` extra takes AequilibraE 2.0 only, not a later 2.x, until the start has been tried with it.
- For steps: `step.keep(value)` keeps something for the step's next pass of a loop, `step.kept()` gives it back, and `step.goes_on` says
  whether this is the first pass of a loop that may run more.

### Checked against ActivitySim, choice by choice

- `choicegraph compare activitysim ASIM_OUTPUT PROJECT` lists every choice a project makes that ActivitySim did not, model by
  model. It runs each model from a finished ActivitySim 1.6 run's own tables with ActivitySim's random numbers, so no
  difference is chance, and it names ActivitySim's own faults where they are the cause
  ([how](docs/import-check.md#check-that-it-chooses-the-same)).
- It ends with 0 only when nothing is left to look into: all that was compared is the same, but for rounding and faults of ActivitySim's
  own, and the first lines say how many models were not compared. So a script can check an import after each change.
- It ends with 1 also for a model that the project lacks, a step of the project's own that changes ActivitySim's columns or what a compared
  model reads, steps in another order, a chooser that only one side has, and a home, household or other link that differs. It refuses
  persons or zones that only one side has.
- It holds the number of choosers against the one in ActivitySim's log, and who chooses against the tables in models whose choices it cannot
  compare, such as destinations among two-zone small zones. Without the log it says what is not known of the run.
- It names a fault of ActivitySim's own only where the run shows it: the project makes ActivitySim's choice once it has the same fault, or
  ActivitySim's value is the one that the fault gives and the project's is the right one. It names the models with too few choices to be
  sure of.
- The children that one car picks up at school are ordered by the evening's car times, as in ActivitySim, not by the morning's.
  `activitysim.school_escort_tours` takes `with: {drop_off_order: ..., pick_up_order: ...}` instead of `with: {order: ...}`.

### Shadow prices

- `balance: ceiling` in a choice among entities (households choosing dwellings) gives back a price that is lower than the supply asks
  for. In a loop such a choice starts from the prices of the iteration before, and it took them for settled wherever no alternative was
  over its supply, so an earlier, larger demand left its prices behind.
- With `balance: ceiling` a run finds its way back from saved prices that are far too low, such as those of a base run with fewer jobs than
  workers. There every price went down round after round, and a scenario with enough jobs used all of its rounds to bring them back, and
  warned. The highest price of each segment is now always 0, as the same added to every price moves nobody. A zone whose price
  left it with no workers at all kept that price, and gets a new one.
- `balance: match` settles when no chooser can take some of the supply, because it is unavailable or ruled out by a utility such as -999.
  The expected method and a choice among entities aimed at the whole supply, so they never settled and ran every round; the others now
  get all of the demand.
- No shadow price of the expected method or of a choice among entities brings a chooser to an alternative that a utility such as -999
  rules out for them. A price grew until it did, wherever a few choosers could take an alternative and its target was more than they are,
  and the run called that settled.
- No prices fit an alternative that should have more than all who can take it, nor a zone model with `balance: ceiling` and fewer places
  than choosers. The rounds now stop at the nearest that prices come to, and the warning says why; they ran all of their rounds.
- A choice among entities warns when its shadow prices have not settled after `max_iterations` rounds, as a zone model does. When its
  demand is more than the supply that the choosers can take, the message says how much of the supply that is.

### Import from ActivitySim

- **Every -999 of a model with a coefficient template is made an `availability:` rule.** A -999 under a name that the template does not have stayed a term, so a
  trip with no possible mode was given one. Import the project again to get the rules.
- `write_trip_matrices` refuses two periods with one file name, which kept only the last period.
- `choicegraph import activitysim` converts every row of ActivitySim 1.6's prototype_mtc_extended and production_semcog, and both
  projects run every step on the data that ActivitySim ships. The import now writes the vehicle type and allocation models, school
  escorting with its steps, and the disaggregate accessibilities with their templates. SEMCOG's four university models are left out on
  purpose, and the report says what each of them does and which column stays blank without it.
- Shadow prices come over too: with `use_shadow_pricing: True` the import writes `shadow_pricing.yaml` as a `shadow_pricing:` block in the
  specs of the location models, for all three of ActivitySim's methods. It left them out and said so in a note.
- Two new models of work at home during the day, `telework_arrangement` (who) and `telework_duration` (for how long), as in ActivitySim's
  main version after 1.6.0. The import writes them, with the hours as the column `telework_duration_hours`. On ActivitySim's 5,000 example
  households all 5,735 choices were the same ([Telework](docs/extensions/activitysim/telework.md)).
- `left(x, 2)` and `to_number(x)` in expressions: the first letters of a text code, and the number that it is.
- `activitysim.school_escort_participants` takes the cut-off ages and the weights of ActivitySim's `school_escorting.yaml` under `with:`,
  and the import writes them. The other settings of that file that differ from ActivitySim's own numbers are in the report.

Import a folder again to get the changes below: a project that an earlier version imported keeps its old specs.

- The import reads the tour scheduling spec that ActivitySim reads for each kind of tour (ARC's and MWCOG's university tours have one of
  their own), whatever TOUR_SPEC_SEGMENTS calls it and however many tour types share it, and a mandatory tour's logsum reads the
  coefficients of its own purpose.
- Terms on hours that overlap a chooser's other tours are counted as ActivitySim counts them, also where a preprocessor divides them
  (MWCOG) or takes `&` of a flag and a count of free hours (PSRC).
- A count of a household's other persons covers only those that the preprocessor's table holds (ARC, MWCOG).
- The logsum of a destination reads what ActivitySim's choosers hold at that point: a person's columns and not the tour's, and at a stop
  the trip's own origin and the half tour's end for both legs.
- The composition of a joint tour reads its household's columns, not those of the same name of its person (ARC).
- A person who works from home has no workplace for the models after the one that decides it (MWCOG, SEMCOG).
- `choicegraph lint` and a run fail for every row that was not converted. A row of an annotate file, of the made-up households, of CDAP's
  spec or of a preprocessor of the hours was in the report only, and the project ran without it.
- A row whose call holds a keyword or an argument that the import does not read is left out with that reason. The import dropped it
  before, and the row ran with another meaning: `.str.contains('van', case=False)`, `.sum(min_count=1)`.
- Rows that came out different from pandas now give its values: `.fillna(9)` of a household's count of tours, `pd.cut` of a value outside
  its bins, a comparison with a blank, flags made numbers and added up, a person's row that counts the tours of the household, a whole
  number divided by 0 (`df.cars // df.workers`), and `&` beside a comparison without brackets in a mode choice's preprocessor. `&`, `|`
  and `~` on numbers are left out with a reason.
- A row or a file that the import cannot read no longer stops it: the report says why, and lint fails for it. Such are a row of the
  made-up households that reads land use, a file that a YAML names and no configs folder has, and a table without its columns.
- `inherit_settings` works in every YAML of the configs, as in ActivitySim. It worked in `settings.yaml` alone, and the rest of another
  YAML's settings were lost.
- The CSV files are read as ActivitySim reads them: the byte order mark that Excel writes is no part of the first column's name, a `#`
  outside quotes ends the row, and a row whose description is in quotes and starts with `#` counts.
- ARC's and MWCOG's projects run as they are imported, without the edit that each needed. A column that annotate starts at a number and
  a model writes later (ARC's `auto_ownership` of 0) is `auto_ownership_input` for the models before it, and a new name that
  `rename_columns` has for a column that the data file beside the configs lacks is left out, as ActivitySim does.
- A region's configs that say a thing in another way than the examples now convert, or the report says what is left out. The import
  took the examples' values before, without a word. This holds for the older names of settings (`hours:`, `SPECIFICATION`,
  `DESTINATION_SPEC`), a list of preprocessors, a `nontour_preprocessor` of its own, the columns that pick a row of a shares file, the
  segments of a location model, a spec sheet with its columns in another order, and cells such as `NA` and `-coef_x`.
- The report names every setting in the YAML of a model, and in `network_los.yaml`, that the import did not read, except for those that
  it knows to change no choice and those with the value that the project has anyway. It had a list of the settings to name before, and
  a setting that was not in the list was left out without a word (`ORIG_ZONE_ID`, `LOGSUM_PREPROCESSOR`, a nested key). `column_map`
  of `annotate_tables`, which gives columns other names, now fails lint, and `SEGMENTS` that leave out some of the size terms are in the
  notes. `NESTS` without `LOGIT_TYPE: NL`, and the other way round, are refused for that model, as ActivitySim stops at them.
- The sample of a destination model has a spec and a coefficients file of its own (`school_location_sample.csv`). A coefficient that both
  of ActivitySim's sheets name with different values had the value of the final choice in the sample.
- In CDAP, an interaction's coefficient that has the name of a coefficient of another term keeps its own value.
- `FORCE_ESCORTEE_CHAUFFEUR_MODE_MATCH` is read from `tour_mode_choice.yaml` and `trip_mode_choice.yaml`, where ActivitySim has it. The
  import looked for it in `school_escorting.yaml`, so `False` did nothing.
- Tours are made and numbered in the order of the columns of the alternatives file. A type of tour that the step does not make is in
  the report, and lint fails for it.
- An annotate row reads each column as ActivitySim does. `persons.age` and `df.age` are the column from before the file, also after a row
  of the file gave `age` again; a plain `age` is what the file gave. `'x' in persons.columns` is false for a column that a later model
  makes, and `'start' in df.columns` depends on whether the chooser is a tour or a person. Where the settings do not say which columns a
  table has, the row is left out with a reason. A column that a later model writes has its earlier value under another name. A count of
  all of a person's tours while later models make more is left out with a reason, and so is a column that a later file gives again when a
  model reads it before that file.
- A random draw in a mode choice (`rng.lognormal_for_df`) is its mean only where every deviation is 0. With another deviation the row is
  left out with a reason; the import took the mean, without a word.
- The notes of the report name the rows that convert but may not do what they seem to: the number of a zone in a row
  (`home_zone_id < 10`) when ActivitySim numbers the zones itself (`recode_pipeline_columns: True`), numbers of 8 bits that overflow in
  ActivitySim, and a row with a coefficient and an empty Expression, which ActivitySim leaves out too (the telecommute rows in six of
  MWCOG's `stop_frequency` files). Such notes were lost for a sample, a shares file, CDAP and the accessibilities.
- `df.tour_type.shift(-1)` in a tour scheduling spec is the tour's own type, as in ActivitySim, whose table there has a row for each start
  and end of a tour (SEMCOG). The import read it as the type of the person's next tour, which it is in a preprocessor only (MWCOG).
  Anywhere else it is refused, as are `max(df.x)`, one number for the whole table, and `df.index`.
- A row that was not converted is reported under the file that it is in. For a model with a spec for each purpose it was reported under the
  first of these files.
- `.isin([])` is false, as in pandas; the row converted before and stopped the run.
- Settings of `settings.yaml` that a project does another way (`hh_ids`, `disable_destination_sampling`) are in the report, and so is a
  trip matrix whose name the file uses twice.

### Windows

- choicegraph runs on Windows. The tests of each change run on Linux and Windows, and on macOS once it is merged, but on Windows without about 20 of some 4,500, which
  test what only Unix has, such as the owner of a file or a bash script. With the same seed a run chooses the same as on Linux: compared on the MTC starter and
  ActivitySim's 5,000 households, in one process and in four blocks. What differs: a run
  cannot replace one that another program has open, paths of over about 250 characters need long paths turned on, a run holds more memory,
  and with Python 3.11 and 3.12 a larger `--workers` is cut to 60 blocks at once.
- `list`, `status` and a new run no longer stop their own process, which was how Python on Windows answered whether an earlier run is alive.
- The memory columns, the `memory:` line, `--memory` and `--workers auto` work on Windows.
- Ctrl-C stops a run in blocks, several scenarios at once and a run with `--cores` on Windows, with every process they started. The browser
  app stops a run there too, also one that another terminal started.
- Every text file is read and written as UTF-8, whatever the machine's own encoding, and what a run prints is UTF-8 in each of its processes.
- A project on another drive than its parent, or than the current folder, works. run.json and the messages about a file of a project (a spec,
  a coefficients file) write its path with `/`; the folder of a run is printed as Windows writes it, `myregion\runs\base`.
- `status`, a resume, `compare` and `study` take a file for unchanged when only its line ends differ, as git changes them on Windows.
- Skims and runs that another program still reads no longer stop a run or a study that deletes them, on Windows: what can't be deleted
  stays. So do the road times of a run in Python with `save: {state: false}`, until its project is gone.
- Skims that a run still reads can't be made again on Windows: choicegraph stops with a message before it changes them, so the run can go
  on. On every system, small zones made again leave the old ones to a run that reads them; before, its skims changed under it.
- Two runs started together with kernels that were never compiled no longer stop each other on Windows.

### Added

- Every command prints in colour on a terminal, and a colour means the same in each: green is good or more, red is bad or less, yellow
  asks you to look, light blue is what to type or open next, and dim text can wait. A file, a pipe and `run.log` get plain text, and
  `NO_COLOR=1` turns the colours off. The docs show the output in the same colours.
- Targets: `targets:` in a package's `models/summaries.yaml` gives a summary the values it should have (a CSV with
  the summary's group columns and `target`, and a tolerance). Every run prints how many target rows are inside and
  writes `outputs/<package>/targets/<name>.csv`.
- `choicegraph calibrate NAME` moves the coefficients `calibrations/NAME/calibration.yaml` names until its targets are
  met, several models together, and keeps the result as the scenario `NAME`. The one file holds the targets, what may
  move (`parameters:`), where a pass stops (`run:`) and the method (`newton`, the default; `log_ratio`; or `spsa`).
  `--accept` makes the result the project's own: cells of the project's CSV are written where they stand, and rows of a
  parent's or an extension's CSV go to `coefficients/<model>.csv`, named under `coefficients:` in project.yaml.
  `choicegraph lint --calibration NAME` says what it will do (docs/calibration.md). A target row no choice can give
  (a misspelt name, a group the data has none of) is named and left out; a count or a sum on a `--sample`
  run is held to the sample's share of its target. Models that choose in rounds (time of day) are calibrated from each
  round's probabilities, tours per person or by purpose from the frequency model that makes them, trips per tour
  from stop frequency (a tour whose trips school escorting replaced counts as the run left it), and the day
  pattern (CDAP) from each member's own probabilities. A target that reads what two models choose for the same rows
  (hours by mode, distance by mode) is worked out from the last of them, each earlier one counting as drawn and
  weighted by its chance of that choice. `--accept` takes the values the scenario holds, and a calibration that is
  stopped or fails puts the last result back (its saved run waits in `runs/NAME.before`, as any replaced run's does), one killed outright has its scenario put back by the next calibration (until then `run --scenario` and `--accept` refuse its pass's trial), and a calibration of a name still running is refused. `--accept` reads a calibration that a stopped run of its scenario set aside.

- Experimental: `choicegraph estimate NAME` fits coefficients of plain and nested logit models to what a survey's people
  chose. `estimations/NAME/estimation.yaml` lists the models and `parameters:` the coefficients (for an ActivitySim import,
  the `.parameters.yaml` beside each spec). The model as it runs computes what each coefficient multiplies. The result is a
  report with household-robust standard errors and a scenario; `--accept` makes it the project's own. `--bundle-only`
  writes the data and fits nothing. `choicegraph lint --estimation NAME` checks the files without data. Models are fitted
  in the order listed, a destination with the logsum of the tour mode values fitted before it. Destinations are fitted over
  every zone, in memory that does not grow with the survey, or to a sample of zones for each chooser (`sample: 200`),
  corrected for the draws, for regions with tens of thousands of zones. Models that choose in rounds (tour scheduling,
  trip destination) see the hours that were free at their turn, and a household's day patterns and the party of a joint tour are fitted
  as one choice. Each vehicle of a household sees only those before it, as in a run, and needs only what says its type: its range and
  cost come from the table of types. The vehicle a tour used is fitted at the number of people who were in it. An extension's kind that
  runs its model several times for each row says how a survey holds those choices: `Kind.seen` and `Kind.seen_in`.
  `examples/mtc_estimation` fits 24 models to the
  survey of ActivitySim's estimation example and compares the answers with ActivitySim's.
- `--accept` is the same code for `calibrate` and `estimate`: both write to the same files in the same way, say which rows of each
  file changed, and put every file back when the project does not read as it should with them.
- `choicegraph schema` writes schemas for `estimation.yaml` and `<spec>.parameters.yaml` too.
- The skills that `choicegraph skills install` gives an AI agent cover calibration, estimation, `explain`, the browser app
  and telework. Install them again after the update.
- `models/summaries.yaml` of a project and of the package or project it extends merge by name (a summary of the
  same name replaces the parent's, `name: null` removes it); a project's file no longer replaces the parent's whole.
  `summaries: {}` takes none of the parent's. A parent's summary that the project's run cannot work out (it reads
  a column no step of the run makes) is left out, with a note in lint and in the run's output, instead of stopping
  lint. Lint warns when a project writes again a summary that a parent's Python summary takes.
- The MWCOG starter is gone. It held seven of prototype_mwcog's models and needed a file of workplaces from an ActivitySim run. `choicegraph
  import activitysim` now makes a project of the whole example, which chooses what ActivitySim chooses. A project that says
  `extends: activitysim/mwcog` needs its files: make it from the import, or copy the starter from 0.1.0.

### Results that change

- A demand and supply loop ends a little apart from where 0.1.0's did, within what the loop leaves open: each road assignment
  starts from the last one ([above](#roads-and-transit-in-a-loop)). On the Bay Area with 50,000 households 0.2% of the car
  trips differ with roads only and 0.3% with transit, where the loop stops while up to 1% still move.
- Runs in blocks (`--workers`, `--blocks`, `--memory`) with loops: a loop before the one that runs in passes is iterated (it ran
  once); skims and trip matrices made in the shared phase count in the same pass; a scenario's loop starts from the base run's
  road times. The choices are now those of the run in one piece.
- `activitysim.allocation` logs each tour's logsum over the vehicles; it logged 0.
- A column that Polars works out (`derived:`, `where:`, a summary) is a missing number where it is 0 / 0, `x % 0` or the log or root of a
  negative number. It was NaN, which Polars takes to be more than any number, so `a / b > 1` held for it.
- A column declared with `draw:` holds its draws on rows a step makes (tours, trips, vehicles); it was empty.
- The od kind no longer stops at a tour that can go nowhere from one origin: the tour chooses a pair with another origin.
- The later tries of `trip_purpose_and_destination` read derived columns worked out from where the trips start in that try.
- A derived column that reads a skim (`skim('SOV_TIME', 'AM', ...)`) has the times that a road assignment wrote for every step after it;
  it could keep the old times until a table was written.
- When two `sequence:` steps for one table name different columns in `keep:`, the second no longer empties those of the first.
- When several models with the same `as:` column choose for different rows, or Python steps attach a column for some rows each, the
  column keeps what each of them made. Unless the table declared the column, the last one emptied the others' rows (a flag read False there).
- A coefficient, constant or shadow price segment indexed by a column of whole-number codes finds its row when another cell of the column
  is empty. The code 1 was looked up as `1.0`, so choosers took the value of the `*` row, or the run stopped when there was none. For the
  same reason the terms in `interactions:` of a joint model (CDAP) dropped out, `where:` of `disaggregate_accessibility` left its column
  empty, and `mode_column:` of `od_matrices` dropped the trips. `1` and `1.0` are now one code in a CSV, a changed row and a key's
  `values:` too, and a file with a row for each is refused.
- A coefficient row for `true` is found by a true or false column, as one for `True` is; its choosers took the value of the `*` row.
- Shadow prices that 0.1.0 saved for a segment `1.0` are not found, as the segment is now `1`: find them again once, without the
  `shadow_prices` option.
- `activitysim.scale_operating_cost` in a run in blocks scales to the mean of all vehicles, as in one piece; each block scaled to its own mean.
  With `--workers N` the processes add the mean up together.

### Fixed

- A project's own Python file (`steps.py`, an adapter of `data:`) that two threads load at once reaches both whole. The second
  could get half a module, and say that it had no such function.
- Ctrl-C, and the browser app's Stop, end the step that runs also when they come as Python clears an object away. Now and then the run went on to the end of the step.
- Ctrl-C is no longer lost in a run after a step used AequilibraE: a library that comes with it answers Ctrl-C in its own way.
- Where two models read one coefficients CSV, a scenario's changed rows could be overridden without a word by the project's
  rows under the other model, and a child's by its parent's. The nearest now wins.
- Changed rows inherited from a parent also count when the child does not list their model, which was an error.
- A changed row for several keys (`a|b`) no longer crashes, and one with a lone `*` is no longer refused.
- `choicegraph compare` no longer calls a scenario's changed coefficients an edit of the project when another step reads the
  same file, as destination choice does for its logsum.
- Location models: a sample with nothing to draw, or a logsum with nothing to choose, names who and why.
  `skip_failed_households` and `allow_zero_probs` work for the sample, with one zone level and with two; a logsum still stops the run.
- A model of trip destinations no longer stops at a derived column of its table that it does not read.
- `status`, `--from` and a resume see a file that was edited while the run was going, and a changed constant that only the logsum of
  a logsum or of a sample reads. After a loop in blocks they no longer call its steps stale.
- Runs in blocks keep a column that a Python step attached in only some of the blocks, and the files and skims that a step of the
  shared phase wrote.
- A run carried on from a checkpoint ends with the files of a run that never stopped: the households skipped before the checkpoint and
  their count for `skip_failed_households`, the outputs already written, their rows in `steps.csv`, the summed trip matrices, and the
  start of a scenario's loop and shadow prices. `--option save.reasons` and `kernels` hold after a resume, and in every block.
- A checkpoint keeps the skims its steps read, and one saved over another replaces it. Checkpoints are also made after a loop.
- A scenario carried on from a checkpoint warns when the base run it started from was run again since or is gone. `checkpoint_to` a
  folder with an earlier run's checkpoints replaces them, and called again in a run it keeps those the run made; the folder held a mix
  of two runs. `--until` in a project with
  `save: {state: false}` saves a checkpoint that `--from` can carry on from.
- A resume warns when the skim store is not the one that the steps before the checkpoint read. `run --from` keeps to `cores:` of the
  run's project.
- `run_until` a step of a loop gives the skims that step read, whatever `keep_versions:` says; their files could be gone.
- A save writes `finished` into run.json as its last file, in a run in blocks too. After a save that failed or was killed, the next run in
  that folder took the half run for a finished one and could delete the good run kept beside it.
- A run that `choicegraph.load` gave says so, by an error, when its folder has since been written again or removed. Its log gave the choices
  of the new run beside the old run's tables, or none.
- A run that is killed while it deletes the run it replaced, or whose folder is a link to another disk, no longer stops the later runs of
  that name. A run killed in a container is replaced when the container starts again.
- A run made with `sample=` can be loaded when the project's `data:` function takes no `sample`.
- `choicegraph.open`, `load`, `resume` and `run` keep to the folders they were given when the working folder changes later (`os.chdir`). The run was
  written to a folder of that name in the new place, and a loaded run had no choices.
- `choicegraph.load(run).save()` saves the run where it is, with the name, times, memory and git commit it had; it deleted the run's
  `config/`, after which the run could not be opened.
- `Project.save(folder)` refuses a folder with files that are no saved run, and a resumed run is not saved over the checkpoint it came from.
- `run --scenario a,b` and `--seeds` leave every earlier run in place when the command is refused, for a wrong `--memory` too, and wait
  for the runs still going when another cannot start. `--no-save` in blocks no longer writes a step's files into `runs/base`.
- `--workers auto --blocks B` runs B blocks, as many at once as fit the memory; when the run did not fit in one piece, B was ignored.
  The estimate of how many fit counts the shared phase, which runs on as many processes.
- `choicegraph compare` takes a run's folder from outside a project, as `status` does, and says how to compare two runs when it is
  given two run folders; it ignored the second.
- A derived column may end a link path at the key of the linked table (`z: origin.zone_id`), and may read `weight` when every weight is 1.
  Both passed `lint` and then failed.
- A `step.snapshot` that a Python step holds while it writes goes on giving the tables, links and skims of before the write (skims for as
  long as `keep_versions:` keeps their version), and nothing it works out reaches later steps; it could mix rows and derived columns of
  before and after.
- `explain` shows a term by the names it is written with where one attribute is another (`cost: fare`), and with brackets around a
  comparison or a sum: `b * (age > 16)`, not `b * age > 16`. `explain --shares` lists options of equal weight by name.
- `cg.model` on a finished run: scheduling models with `inside:` and `carry:` start from the right times, and vehicle type models
  work when vehicles were added after the step ran.
- `lint` checks codes in the attributes of every alternative, and accepts an `activitysim.allocation` step without `prefix:`.
- The counts that `activitysim.generation` reads may be derived columns; `lint` accepted them and the step failed. A count that a Python
  step attaches is named in that step's `writes:` (`mtf_alts.twice`, not only `mtf_alts`), as for any column that a model reads.
- Text that a Python step puts in the place of a flag made by `as: {column: label}` can be read; every later read of the table failed.
- A constant can be read in the `supply:` of `shadow_pricing:`. Two different expressions of coefficients in one spec, such as
  `p.a / (p.b * p.c)` and `p.a / p.b * p.c`, no longer share a value.
- `choicegraph import activitysim` reports a model it cannot convert and writes the rest, where it stopped with a traceback; it
  skips commented-out rows everywhere, and reads a person, household or tour column as the annotate files leave it.

### Checks

- Errors for links and periods with no match name the first of them, and `lint` says where it looked for a skim file
  when neither it nor its store is there.
- A value of the wrong type in a project's YAML (`entities: [a]`, `reads: 3`) is named with its file, line and key, what was
  found and what is expected, by every command that loads the file.
- `lint` checks the settings under `with:` and `shadow_pricing:` of every ActivitySim kind, and the columns they name. A mistake in what
  project.yaml's `steps:` changes in a step is placed at its line, in the project.yaml that made it.
- A column that is made for some rows cannot be text there and numbers, true/false or lists in the other rows: the error names the table
  and the column. The later values replaced the whole column.
- Derived columns that read each other in a loop are refused by `lint`, with the way round; before, they failed during the run.
- A mistake in an extension's models.yaml is named with its file, line and key.
- When a step fails because a column is missing, the message no longer blames a column that is there, and names every table that has the
  column and could be meant. For a `then:` hook it says what to add to its `reads:`.
- A coefficients file that is not there is named with the spec and the line that names it. An error in the model of a logsum, a sample or
  a joint choice points at its own file.
- A coefficient read both as `p.x[alt]` and by an alternative's name (`p.x['bus']`) is refused whichever alternative is listed first; with
  `bus` first it was accepted.
- `lint` and the refusals of a run in blocks name columns, tables and packages in the same order in every run.
- `as:` with more than one column, or none, is an error; only the first column was made. In project.yaml's `steps:` a change of the
  column takes the old one out with null: `as: {old: null, new: label}`.
- `as:`, `link:` and `then:` on a python step, and `choosers:` on a model step, are errors; they did nothing. So is a whole number
  written as text or as 5.0 in the settings of an ActivitySim kind.

### Faster

- `choicegraph lint` takes about a third of the time (the MTC starter: 5.6 s to 1.8 s); `status` and the start of a run are faster too.
- Derived columns that follow links: 0.1 s in place of 0.8 s for 1.4 million tours with five link paths.
- Finding the rows of ids, coding text columns, storing a column of a large table, trip matrices, shadow price rounds, vehicle
  allocation, the transit assignment's graph, and `explain` on a model with many alternatives.
- Derived columns that no step will read again are let go when a step ends: the MTC starter ends with 0.9 KB held per household in place
  of 3.4 KB.
- With `skip_failed_households:`, steps after the first skipped household no longer walk every table again.
- `choicegraph import activitysim` takes about a quarter to a third of the time.

### Python

- For steps and kinds: `step.record(result, name)` logs choices (`step.log.record` is gone, and in a step `lint` and the run say so), and `step.team`, `step.streams`,
  `step.declarations`, `step.key(table)`, `step.outputs`, `step.rederive(...)`, `step.other_step(name)`, `step.sandbox()`,
  `step.table(name, columns)` and `step.world.add_rows(name, rows, links)` are new. `step.run` has no `entity=`: the
  model's `alternatives_from:` says it.
- For extensions: a `Kind` checks its settings in `options(model, given, decl)`, and one without `options` takes no `with:`. The
  `check` of an `ExtensionStep` takes `(options, decl, known)`, and its new `meets(options)` says why households meet in the step, so that a
  run in blocks runs it on all of them together. Either one whose `step.team` adds up what the households meet over says `summed=True`:
  without it one process runs the step with `--workers N`. `choicegraph.extend` has `Evaluator` in place of `BoundModel`, and also
  `Declarations`, `OdMatrices`, `ShadowTargets`, `key_text`, `key_texts`, `positions` and `softmax`; `expr` and `same_targets` are gone.
  `as_coef_table` takes the model's name second.
- `load_spec` is in `choicegraph.spec_files`, the parts of an expression in `choicegraph.spec_tree`, and what moves OMX files in
  `choicegraph.omx`. Other modules moved into `kernels/`, `machine/` and the folders of `core/`. A project copied
  from the MWCOG starter (`choicegraph new --from mwcog --copy`) imports `input_file` and `read_input` in its `adapters.py`: from
  `choicegraph.core.world.inputs` now, not `choicegraph.core.inputs`.
- `run_dir=` of `choicegraph.open`, and `into=` of `choicegraph.resume`, is the run's own folder, as `--out` is of the command's: a run that
  is there is set aside as NAME.before until the new one is saved, a folder with other files is refused, and so is saving the run to a
  folder that holds it. An earlier run's files stayed among the new ones. Of two projects opened with one `run_dir`, the first stops
  with an error at its next step, model call or save; they wrote over each other.
- `finish()` and `run_until()` refuse a checkpoint opened with `choicegraph.load`; `choicegraph.resume` checks it against the project and
  runs on.
- `Snapshot.path_values` takes all the link paths at once and returns `{path: values}`.
- `choicegraph.spec_files.forget()` drops the specs, compiled models and expressions that a session keeps for the files it read.
- `ShadowPrices(..., expected=True)` says that the expected method found the prices; it was `in_sample=False`.
- `log.choices(model, run=..., columns=[...])` reads only the run and the columns named.
- Removed, as nothing used them: `access=` and `memory_plan` of `SkimStore`; `dtype=` of `SkimStoreWriter`; `dtype=`, `sep=` and
  `check_precision=` of `convert_omx`; `sep=`, `compression=` and `dtype=` of `export_omx`; `compression=` of `write_omx`; `IndexedSkims`;
  `ShadowPrices.max_relative_error`; `Timetable.copy`; and `schedule_rounds`.

## 0.1.0 (2026-12-25)

First release on PyPI. Python 3.11 and newer, tested on 3.11 to 3.14.

### Projects

- A project is a folder of YAML and CSV files. `project.yaml` needs only `run:` (the packages, and loops over them) and
  `inputs:` (which file in `inputs/` fills which table); `local.yaml` holds what is about the machine: memory, cores, folders.
- `choicegraph new NAME --from mtc` makes a project that extends a starter and holds only what you change (`--copy` gives it
  every file). `choicegraph copy STEP` brings one step's files into the project, to edit them there.
- A project changes one step with `steps:`, single coefficient rows with `coefficients:`, and named numbers in
  `constants.yaml`, with no copy of the starter's files.
- Starters for ActivitySim's prototype_mtc and SANDAG's ABM3, and for the models that prototype_mwcog adds.
- `choicegraph import activitysim CONFIGS_DIR OUT_DIR` makes a project from an ActivitySim configs folder, with a report of
  what it could not convert.

### Models

- A model is a YAML spec and a CSV of coefficients: utilities, attributes, availability, nests, samples and segments.
- Every ActivitySim 1.6 model of prototype_mtc, with ActivitySim's final tables, trip matrices and summaries at the end of a run.
- Utilities are computed in Numba kernels made from the spec, with a NumPy engine as the reference.
- Shadow prices for school and work places, by simulation, by expected choices, or by ActivitySim's DaySim and CTRAMP methods.
- A demand and supply loop: road assignment and transit skims with AequilibraE (the `aequilibrae` extra), repeated until
  the trips settle.
- Runs of individuals (`micro`) or of weighted segments (`fractional`).
- Your own steps, in Python: a function in the project, or a pip package that imports from `choicegraph.extend`.

### Runs

- `--memory 16` keeps a run inside a memory budget by running households in blocks, and `--workers N` runs N blocks at
  once. The choices are the same as in one piece.
- `--sample 1000` runs some of the households. `--checkpoint`, `--from` and `--resume-after` carry on from a saved step.
- Scenarios: `scenarios/NAME.yaml` holds what differs, `run --scenario a,b` runs them and `compare` puts one beside the
  base run. `--seeds N` repeats a run with other draws, and `compare` then gives the range of each change. Runs go side by
  side when they fit in memory, and share the skims.
- A run draws one live screen on a terminal, and keeps everything it did in `run.log`. A run that fails names the step,
  the file and the line.
- `choicegraph.run(folder)` runs a project from Python as the command does, with the project's own options in `options={...}`;
  `choicegraph.load` opens a saved run. Every error it raises on purpose is a `choicegraph.ChoicegraphError`.

### Checks and questions

- `lint` checks a project without its data and gives the file and line of each mistake, with the nearest name.
- `explain` says why choosers chose what they chose, from a saved run.
- `config`, `trace`, `graph`, `status`, `list`, `tables` and `spec show` say where a setting or a column comes from, how
  the steps depend on each other and what an edit made stale.
- `schema` lets an editor check the YAML, and `choicegraph skills install` gives an AI agent the skills to write it.

### Known limits

- Early release: names and file formats may change without backward compatibility. Not yet a production model.
- Used on Linux and macOS. Not tried on Windows.
- Road assignment needs AequilibraE, which has no macOS wheels, so on a Mac it is compiled while installing, after
  `brew install libomp`.
- The whole region has run with the models alone, and the road assignment loop with 50,000 households.
- The MWCOG starter has no workplace location yet: it needs each worker's work zone from another run.
