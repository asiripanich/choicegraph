# What you can do, and where

choicegraph has four ways in: **Python** (`import choicegraph as cg`), the **command line**, **the app**
(`choicegraph ui`) and an **AI chat** (`choicegraph mcp`). This page shows which of them does what.

| Mark | Means |
| --- | --- |
| ✅ | it can, with the command, tool, function or screen that is named |
| ○ | not yet |
| ✕ | left out on purpose, and why |

## Start a project

| You want to | Python | Command line | App | AI chat |
| --- | --- | --- | --- | --- |
| Make a project from a starter or an example | ○ | ✅ `new` | ✅ first page, which downloads its data too | ○ |
| Bring in ActivitySim configs | ○ | ✅ `import activitysim` | ✅ first page | ○ |
| Check it against an ActivitySim run | ○ | ✅ `compare activitysim` | ✅ Against ActivitySim | ○ |
| Use your own data files | ✅ `cg.open` | ✅ `run --inputs-dir` | ✅ Project › Input tables | ✕ it never changes the project |
| Download the data that is missing | ○ | ✅ `fetch` | ✅ Project, Run | ○ |

## Look at the model

| You want to | Python | Command line | App | AI chat |
| --- | --- | --- | --- | --- |
| See what the project holds | ✅ `Project`, `Project.plan`, `Project.models` | ✅ `config` | ✅ Project, Models | ✅ `about_project` |
| Open the project's folder | ✕ you gave its path | ✕ you are in it | ✅ beside the project's name, Project › Settings files | ○ |
| Read a model's terms and coefficients | ✅ `load_spec`, `load_coefficients` | ✅ `spec show`, `coefficients` | ✅ Models | ✅ `coefficients` |
| See the tables and their columns | ✅ `Project.view` | ✅ `tables` | ✅ Project › Tables and columns | ○ |
| See what feeds what | ✅ `Project.graph` | ✅ `graph`, `trace` | ✅ Run, Models | ○ |
| Check for mistakes before a run | ○ | ✅ `check` | ✅ Models, Run | ○ |
| Check the input tables and skims before a run | ○ | ✅ `check --data` | ✅ Project › Input tables and Skims | ○ |

## Change the model

| You want to | Python | Command line | App | AI chat |
| --- | --- | --- | --- | --- |
| Change a coefficient or a term | ✕ edit the files | ✕ edit the files | ✅ Models | ✅ `propose_edit`, for a term: you save it in the app |
| Change a constant or a setting | ✕ edit the files | ✕ edit the files | ✅ Project, Models | ✕ in a scenario only |
| Copy a step's files to edit them | ✕ edit the files | ✅ `copy` | ✅ the first edit does it | ✕ it never changes the project |
| Reorder the run, or add a step | ✕ edit the files | ✕ edit the files | ✅ Models › Arrange, Add a step | ✕ it never changes the project |
| See who changed what, and when, and go back | ○ | ○ | ✅ Project › Change log | ✅ `change_log`, to read |
| Make your changes the project's new defaults | ○ | ○ | ✅ Show changes | ○ |
| Write your own step | ✅ `StepContext`, `World`, `Snapshot`, `Project.attach` | ✕ it is Python code | ✕ it is Python code | ✕ it is Python code |
| Write a new kind of model | ✅ `cg.extend`, `Kind`, `ExtensionStep`, `never`, `ChoiceResult` | ✕ it is Python code | ✕ it is Python code | ✕ it is Python code |
| Compute a spec in your own code | ✅ `parse_spec`, `ChoiceModel`, `compile_model`, `CompiledModel`, `BoundModel`, `Evaluator`, `RandomStreams`, `ShadowPrices` | ✕ for your own code | ✕ for your own code | ✕ for your own code |
| Read and write skims | ✅ `SkimStore`, `SkimStoreWriter`, `convert_omx`, `export_omx`, `sync_store`, `store_digest`, `TwoZoneSkims`, `SmallZonesWriter` | ○ | ○ | ○ |

## Run it

| You want to | Python | Command line | App | AI chat |
| --- | --- | --- | --- | --- |
| Run the model | ✅ `cg.run`, `RunResult`, `Project.simulate`, `Project.run_package` | ✅ `run` | ✅ Run | ✅ `run_scenario` |
| Choose the households | ✅ `cg.run` | ✅ `run --sample` | ✅ Run | ✅ `run_scenario` |
| Choose the seed, cores and memory | ✅ `cg.run`, cores in local.yaml | ✅ `run` | ✅ Run | ○ |
| Follow a run, and stop it | ✅ `cg.run` prints each step, and Ctrl-C | ✅ `run`, and Ctrl-C | ✅ Run | ✅ `run_status`, `stop_run` |
| Carry on from the middle of a run | ✅ `run_until`, `finish`, `cg.resume`, `checkpoint_to` | ✅ `run --from` | ✅ Run › Only what changed | ○ |
| Run only the steps that a scenario changes | ✅ `cg.run` | ✅ `run --scenario` | ✅ Run | ✅ `run_scenario` |
| Free the disk that runs take | ○ | ✅ `prune` | ✅ Project › Disk space | ✕ deletes are for you |
| Keep each pass of a loop, to debug it | ✅ `Project` | ✅ `run --option save.passes=all`, `explain --pass` | ✅ Project › Saved outputs | ○ |
| See what an edit put out of date | ○ | ✅ `status` | ✅ Results | ○ |
| Build the kernels before a run | ✕ a run builds them | ✅ `compile` | ✕ stays in the terminal | ✕ a run builds them |
| Find the best number of blocks at once for this computer | ✕ stays in the terminal | ✅ `tune` | ✕ shows the saved number | ✕ stays in the terminal |
| Measure the time and memory a run takes on this computer | ✕ stays in the terminal | ✅ `benchmark` | ✕ stays in the terminal | ✕ stays in the terminal |

## Read the results

| You want to | Python | Command line | App | AI chat |
| --- | --- | --- | --- | --- |
| List, save and reopen runs | ✅ `cg.load`, `Project.save` | ✅ `list` | ✅ Results | ✅ `about_project` |
| Hear when a [finished run looks wrong](run-output.md#a-run-that-looks-wrong) | ✅ `cg.run`, `cg.compare` | ✅ `run`, `compare` | ✅ Results | ✅ `results` |
| Read totals and shares | ✅ `Project.summaries` | ✅ `compare` | ✅ Results | ✅ `results` |
| Compare one run with another | ✅ `cg.compare`, `RunComparison` | ✅ `compare` | ✅ Results | ✅ `results` |
| Look at one group of people | ✅ `cg.compare`, `ChoiceLog` | ✅ `compare --segment` | ✅ Results | ✅ `results` |
| Name a group to use again | ✕ edit the files | ✕ edit the files | ✅ Results | ✅ `name_group` |
| Add a summary table of your own | ✕ edit the files | ✕ edit the files | ✅ Results › New summary | ✕ it never changes the project |
| See who gains, and by how much | ○ | ✅ `compare --benefits` | ✅ Results | ✅ `who_gains` |
| See the effect of each change | ○ | ✅ `compare --parts` | ✅ Results | ✅ `what_did_what` |
| See what roads and lines carry | ✅ `cg.compare` | ✅ `compare` | ✅ Results › Roads | ✅ `network_map` |
| See who uses a road | ○ | ○ | ✅ Results › Roads | ○ |
| See a change on a map of zones | ○ | ✕ needs a screen | ✅ Results › Map | ○ |
| Read every choice of a run | ✅ `ChoiceLog`, `LogQuery`, `Project.sample_rate` | ○ | ✅ Explain | ✕ never a household |
| Follow a household through its day | ○ | ✕ needs a screen | ✅ Explain | ✕ never a household |
| See the roads that a household's car trips take | ○ | ✕ needs a screen | ✅ Explain | ✕ never a household |
| Ask why somebody chose something | ✅ `Project.explain`, `Explanation` | ✅ `explain` | ✅ Explain | ✕ never a household |
| Explain a whole model | ✅ `Project.explain` | ✅ `explain` | ✅ Explain | ○ |
| Ask what if a part of the utility counted more | ✅ `Project.explain` | ✅ `explain --what-if` | ✕ too rarely needed for a screen | ○ |
| See why one group chose differently from everyone | ○ | ○ | ✅ Explain | ○ |
| See the shares if only income changed | ○ | ✕ needs a screen | ✅ Explain | ○ |
| Pick the distance bands of a location choice | ○ | ○ | ✅ Results | ○ |
| See whether shadow prices settled, zone by zone | ✅ `ChoiceLog` | ○ | ✅ Results | ○ |
| Open a chart or a map large, and save it as a picture | ○ | ✕ needs a screen | ✅ every chart | ○ |
| See what people could choose | ✅ `ModelCall` | ○ | ✅ Results | ○ |
| Compute one model without a run | ✅ `Project.model`, `ModelCall` | ○ | ○ | ○ |
| See the time and memory of a run | ✅ `cg.compare`, `RunResult` | ✅ `compare`, `list` | ✅ Results › Run details | ○ |

## Scenarios and forecasts

| You want to | Python | Command line | App | AI chat |
| --- | --- | --- | --- | --- |
| Make a scenario | ✕ edit the files | ✕ edit the files | ✅ Scenarios | ✅ `write_scenario` |
| Run scenarios | ✅ `cg.run` | ✅ `run --scenario` | ✅ Run | ✅ `run_scenario` |
| Choose how a scenario finds shadow prices | ✕ edit the files | ✕ edit the files | ✅ Scenarios | ✕ the person's choice |
| Turn a scenario into a project | ○ | ✅ `promote`, `new` | ✅ Scenarios | ✕ it never changes the project |
| See how sure a forecast is | ✅ `cg.study`, `cg.load_study`, `StudyResult` | ✅ `study`, `run --seeds` | ✅ Scenarios | ✅ `run_scenario`, with several seeds |
| Find the value that meets a goal | ○ | ✅ `find` | ✅ Scenarios › Find | ○ |

## Calibrate, estimate and validate

| You want to | Python | Command line | App | AI chat |
| --- | --- | --- | --- | --- |
| Look at a survey beside the model | ✅ `Calibration.look`, `Estimation.look` | ✅ `calibrate --look`, `estimate --look` | ○ | ✅ `look` |
| Let the chat see records of a survey | ✕ read its files | ✕ set in project.yaml | ✅ Connect to AI | ✅ `survey_records` |
| See what may change, and its worth in minutes | ✅ `Calibration.moves`, `Estimation.coefficients` | ✅ `calibrate --moves`, `estimate --coefficients` | ○ | ✅ `what_may_move` |
| Set up a calibration or an estimation | ✅ `Calibration`, `Estimation` | ✕ edit the files | ✅ Run › Calibrate, Estimate | ✅ `write_calibration`, `write_estimation` |
| Calibrate to targets | ✅ `Calibration.calibrate`, `CalibrationResult` | ✅ `calibrate` | ✅ Run › Calibrate | ✅ `calibrate` |
| Compare several tries of a calibration | ✅ `Calibration.compare` | ✅ `calibrate --compare` | ○ | ✅ `compare_tries` |
| Estimate from a survey | ✅ `Estimation.estimate`, `EstimationResult` | ✅ `estimate` | ✅ Run › Estimate | ✅ `estimate` |
| Compare specifications | ✅ `Estimation.compare` | ✅ `estimate --compare` | ✅ Estimate | ✅ `compare_tries` |
| Validate the base run against data that the calibration did not use | ○ | ✅ `validate` | ✅ Run › Validate, Results | ✅ `validation` reads it |

## Tools around it

| You want to | Python | Command line | App | AI chat |
| --- | --- | --- | --- | --- |
| Open the app | ○ | ✅ `ui` | ✅ this is it | ✅ `open_app` |
| Be guided on the page that is open | ○ | ○ | ✅ Help | ✅ `current_page`, `point_at`, `note_in_app` |
| Zoom the map, switch the view or pick a household by asking | ○ | ○ | ✅ you click | ✅ `zoom_map`, `switch_view`, `household_in_app` |
| Go back from where the AI took the page | ○ | ○ | ✅ Back, beside the mascot | ✅ `switch_view`: back |
| Let the chat read the simulated household on the screen | ○ | ✕ set in project.yaml | ✅ Connect to AI | ✅ `current_page` |
| Connect an AI chat | ○ | ✅ `mcp`, `ui --mcp` | ✅ Connect to AI | ✕ it is connected |
| Have your editor check the YAML | ○ | ✅ `schema` | ✕ stays in the terminal | ✕ for editing files |
| Give an AI agent the skills | ○ | ✅ `skills install`, `skills list` | ✕ stays in the terminal | ✕ for editing files |

```{seealso}
[Command line](cli.md) has every option. [The app](ui.md), [AI chat](ai-chat.md) and [API reference](api/index.md) describe
the other three.
```
