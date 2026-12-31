"""The videos of the docs: one table, from which conf.py makes each page's player, the list on videos.md and the clips of "What's new".

The files are not on main, because every clone would then download them. A video goes through the pull request that adds
it: one commit adds videos/NAME.mp4, the next removes it, and the pull request is squashed into main. GitHub keeps the
commits of a pull request, so the address by commit goes on working after its branch is deleted. Push both commits
together, put the first one's full id in the table, and never rewrite the branch after that.
The pictures shown before a video plays are in docs/_static/video/.

Every video also plays under "What's new", beside the feature it explains: `{clips} NAME NAME` on a page of docs/whats-new/.
The build stops when one is on none of those pages, is not played on its own page, or has no picture.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

RAW = "https://raw.githubusercontent.com/asiripanich/choicegraph/"
DECEMBER = "eddbd8c5d8fec2533a942c59e2fb5a592dc55fcc"  # the commit that holds the videos of December 2026
CHECKED = "ab5fd6ff8199e1c049457f20a5bf41bc6afd2ddb"  # that holds the ten made again for the docs of 0.6
REMADE = "8b123a9422e5c7336ec3f9d90b6ec69420333ff7"  # that holds read-a-model
SCREENS = "28b3b51b4431e15ceb25c5117e5f90501fb191ae"  # that holds the videos with the screens of 0.6


@dataclass(frozen=True)
class Video:
    name: str  # of the file, of its picture, and of the player: _generated/showcase/video-NAME.html
    title: str
    length: str
    page: str  # the page that plays it, without .md
    about: str
    recorded: str = "Recorded with the development version, December 2026"
    commit: str = DECEMBER  # that holds the file
    section: str = ""  # of the page, where it does not play near the top
    group: str = "videos"  # the list on videos.md that it stands in: _generated/showcase/GROUP.html

    @property
    def src(self) -> str:
        return f"{RAW}{self.commit}/videos/{self.name}.mp4"


# Videos have no numbers, on screen or spoken, because a page plays one on its own. A new one goes where it is best found.
VIDEOS = (
    Video(
        "promo",
        "Who wins? choicegraph in 90 seconds",
        "1:32",
        "index",
        "Halve the fares and make driving dearer across the Bay Area: how fast it runs, who gains, how sure that is.",
        "Made in December 2026, with choicegraph 0.6",
        commit="c2708471dc0a9e60ac0d89bb3098634d0853859e",
    ),
    Video(
        "getting-started",
        "Getting started",
        "1:31",
        "quickstart",
        "Install it, open the app, make a project from an example, run it, follow a household through its day, and try a change.",
        commit="f16be691fc0eb77f993704b8c42e86394033d728",
    ),
    Video(
        "import",
        "Bring your ActivitySim model",
        "2:37",
        "import-activitysim",
        "One command converts a configs folder; then read the report, run it and check it.",
    ),
    Video(
        "scenarios",
        "Scenarios",
        "2:12",
        "scenarios",
        "Double the transit fares in a small file, compare with the base run, and see how sure the answer is.",
    ),
    Video(
        "future-years",
        "Future years",
        "1:08",
        "future-years",
        "2050 is a scenario with its own homes, people, land use and roads. A policy starts from it, and is compared with it.",
        "Recorded with the development version, December 2026, with a made-up 2050",
        commit="e5c7568ba68fda6e239dc8b9cc843cdcde3ee684",
    ),
    Video(
        "range-on-forecasts",
        "A range on every forecast",
        "1:37",
        "how-sure",
        "How far chance could move a result, what a survey leaves open, and a forecast for Brisbane with its range.",
        commit=SCREENS,
    ),
    Video(
        "studies",
        "How sure is a forecast?",
        "1:51",
        "studies",
        "Say which numbers are uncertain, run the project many times, and see how far each result moves and what moves it most.",
        commit="66815069a2cf8f7d0bbc67bc02f5e29bb5f4551b",
    ),
    Video(
        "read-a-model",
        "Read and change a model",
        "2:21",
        "models/spec",
        "Open the car ownership model, read one line of it, and change a few numbers.",
        commit=REMADE,
    ),
    Video(
        "explain",
        "Why did they choose that?",
        "2:04",
        "explain",
        "Ask why one person drove, what everyone who drove has in common, and what would have changed it.",
    ),
    Video(
        "explain-more",
        "Explain choices that hang together",
        "1:14",
        "explain",
        "Why a teenager stays at home when the others do, and four more models that explain answers for.",
        commit=CHECKED,
        section="#choices-that-hang-together",
    ),
    Video(
        "whole-region",
        "A whole region, on one machine",
        "2:03",
        "workers-memory-chunks",
        "2.9 million households on 4 cores: say how much memory the run may use, look at the plan, and run.",
        "Recorded on a cloud machine with 4 cores and 16 GB, December 2026",
    ),
    Video(
        "tune",
        "Find the best setting for your computer",
        "0:52",
        "workers-memory-chunks",
        "choicegraph tune times a few numbers of blocks at once and keeps the fastest for your project.",
        "Recorded on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="854553136e793cffc0d56d2c3309b89561a32974",
        section="#find-the-best-number-for-your-computer-tune",
    ),
    Video(
        "benchmark",
        "Measure a run on your computer",
        "1:09",
        "cli",
        "choicegraph benchmark times whole runs on your computer and says how much memory they need, the same way every time.",
        "Recorded on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="55c6d316f4028922cd9b51da2b7c10dcacd86237",
        section="#benchmark",
    ),
    Video(
        "every-core",
        "Every core, with nothing to set",
        "1:07",
        "workers-memory-chunks",
        "A run looks at the cores, the memory and the households, and picks its blocks. What it saves, and how to overrule it.",
        "Measured on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="3625bfb758f5aef2113ae4f56e321389cdfa4763",
        section="#what-a-run-picks",
    ),
    Video(
        "carry-on-in-blocks",
        "Carry on a large run from the middle",
        "0:59",
        "models/call",
        "The blocks of a run save checkpoints as they go. After an edit, another run takes the steps before it from there, in any number of blocks.",
        "Measured on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="ff8ee6f6fba3e95868c3a1bcb549c98d7d54ffdb",
        section="#checkpoints-of-a-run-in-blocks",
    ),
    Video(
        "blocks-per-step",
        "Choose the blocks for each step",
        "1:13",
        "workers-memory-chunks",
        "One step on every household together, the next in blocks of its own number: how to say it, how to see the plan, and what it costs.",
        "Measured on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="28d5ad525af1cff9fb8145963c146975e2ebdc0a",
        section="#blocks-for-one-step-blocks",
    ),
    Video(
        "loop",
        "Demand and roads in a loop",
        "1:49",
        "mtc-loop",
        "The models and the roads take turns until they agree.",
        "Recorded on a cloud machine with 4 cores, December 2026, so it takes longer there than in the figures on this page",
    ),
    Video(
        "choice-draws",
        "Choose how a choice is drawn",
        "1:40",
        "concepts/micro-fractional",
        "Explicit error terms or Monte Carlo draws: what each does to one person, and who moves among 1,000 when the bus gets better.",
        commit="c519507ba8da4fe725d2c5ecbdbcebf529fd0a13",
        section="#how-a-micro-choice-is-drawn",
    ),
    Video(
        "own-step",
        "Write your own step",
        "1:44",
        "models/write-your-own-step",
        "A few lines of Python become a step of the run, and lint checks them.",
    ),
    Video(
        "switching",
        "Does it choose the same?",
        "2:12",
        "import-check",
        "Compare every choice with your own ActivitySim run, find a wrong sign, and see how six example regions do.",
        commit=CHECKED,
    ),
    Video(
        "terminal-colours",
        "What the colours in the terminal mean",
        "1:06",
        "cli",
        "Green, red, yellow, light blue and dim mean the same in every command, and a file gets plain text.",
        commit=CHECKED,
        section="#colours",
    ),
    Video(
        "choice-log",
        "The choice log",
        "1:55",
        "concepts/choice-log",
        "What a run keeps of every choice, and what that is good for: ask why, carry on, see who is better off.",
    ),
    Video(
        "faster-loop",
        "Each pass starts from the last one",
        "1:14",
        "extensions/aequilibrae",
        "Roads go on from the last pass, and transit is worked out again only where buses changed.",
        "Measured on a cloud machine with 4 cores, December 2026",
        commit=CHECKED,
        section="#in-a-loop",
    ),
    Video(
        "bay-area",
        "Calibrate a region to its surveys",
        "1:43",
        "bay-area",
        "The Bay Area's models meet 182 survey targets, and the traffic counts test the result.",
        "Made with the development version, December 2026",
    ),
    Video(
        "policies",
        "Test policies on a whole region",
        "1:52",
        "bay-area-policies",
        "Close a bridge, charge cars downtown, build a rail line, move jobs and homes: six answers beside what a planner expected.",
        "Runs of all 2.9 million households on a laptop with 36 GB of memory, December 2026",
        commit="15bce1be94c535e5235124888b9fdacd3e34b0f6",
    ),
    Video(
        "brisbane",
        "A model of Brisbane, from open data",
        "2:54",
        "brisbane",
        "From a travel survey, a map and a timetable to a calibrated model of a whole region, tested on what it has not seen.",
        "Recorded on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="d0d7bc4df562ced42513eca97b832310e04db68a",
    ),
    Video(
        "own-traffic",
        "A city that makes its own traffic",
        "1:17",
        "brisbane-roads",
        "The cars of a run fill the roads of Brisbane, and everybody chooses again with the new travel times, until they agree.",
        "Recorded on a cloud machine with 4 cores and 16 GB, December 2026",
        commit=SCREENS,
    ),
    Video(
        "brisbane-tasha",
        "Brisbane, the TASHA way",
        "7:19",
        "brisbane-tasha",
        "A home plans its day together: what they do, who has the car, and who drives whom. How it works, step by step, and how close it comes.",
        "Made on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="8a84f41de841ae24fb6ad459787b10feda91d4e1",
    ),
    Video(
        "how-sure-is-a-target",
        "How sure is a calibration target?",
        "1:41",
        "calibration-targets",
        "Say how many observations are behind each share of a survey: one from a few people then pulls less, and you are warned.",
        commit="df886ce2940287f59335cf55f252055f6955b3b5",
        section="#how-sure-is-a-target",
    ),
    Video(
        "can-you-trust",
        "Can you trust a calibrated number?",
        "1:18",
        "calibration-targets",
        "Every target can be met and a number still be wrong. A calibration says how far off each could be.",
        commit=CHECKED,
        section="#does-anything-hold-this-shift",
    ),
    Video(
        "calibrate-to-your-survey",
        "Calibrate to your survey",
        "1:32",
        "calibration-targets",
        "Name the survey, and choicegraph works out the targets from it, counted the way the run is.",
        commit=CHECKED,
        section="#targets-from-a-survey",
    ),
    Video(
        "calibrate-to-any-number",
        "Calibrate to any number a run gives",
        "1:40",
        "calibration-targets",
        "Count a number that no model's probabilities give, such as the households where everybody stays at home, and calibrate to it.",
        commit="126a43bac658f85a60278656f80b76be9decc1f0",
        section="#any-number-a-run-gives",
    ),
    Video(
        "calibrate-to-counts",
        "Calibrate to traffic counts",
        "1:20",
        "calibration-counts",
        "Move a few constants until the model has as many cars on the roads as were counted, and look at counts that were kept back.",
        commit="41a3e113249c5bee45f53a2967ff2cff201151d6",
    ),
    Video(
        "carry-on-a-calibration",
        "Carry on a calibration that stopped",
        "1:05",
        "calibration",
        "A calibration stopped by Ctrl-C, a full disk or a shutdown goes on from its last pass, and ends in the same constants.",
        commit="03a666e9108db8ef00ce0385acf2a55f48ea1934",
        section="#carry-on-a-calibration-that-stopped",
    ),
    Video(
        "shadow-prices",
        "Shadow prices come over too",
        "1:09",
        "import-activitysim",
        "The import writes ActivitySim's shadow pricing settings into each location model, and the zones fill as well.",
        commit=CHECKED,
        section="#shadow-prices",
    ),
    Video(
        "telework",
        "Two telework models",
        "0:59",
        "extensions/activitysim/telework",
        "Who does some of the day's work at home, and for how long, with the same choices as ActivitySim.",
        "Made with the development version, December 2026",
        commit=CHECKED,
    ),
    Video(
        "park-and-ride",
        "Park and ride",
        "1:26",
        "extensions/activitysim/park-and-ride",
        "Three choices that know the lots: where to go, which lot and which mode, and what happens at a full lot.",
        commit="6ef9ace79234972fed42b4c8808ab40113480f6f",
    ),
    Video(
        "household-cars",
        "Cars of a household",
        "1:29",
        "extensions/activitysim/household-cars",
        "One car, two adults: who gets it, what the other one does, and a home from Brisbane in the app.",
        commit="94b859c02a663f1985fc70653a1eb4c6d3150263",
    ),
    Video(
        "brisbane-cars",
        "Whose car is it?",
        "1:06",
        "brisbane-cars",
        "A home near Brisbane with two drivers and one car: who takes it, how it comes home, and what the survey says.",
        commit="7d01e70e854c7757123cbb0187a65de2e7dc6b75",
    ),
    Video(
        "brisbane-lifts",
        "Who takes the children to school?",
        "2:05",
        "brisbane-lifts",
        "A home in Brisbane with one car and two parents who work: who drives the children, what the survey says, and what a policy for schools changes.",
        "Made on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="8a84f41de841ae24fb6ad459787b10feda91d4e1",
    ),
    Video(
        "half-hours",
        "A day in half hours",
        "1:04",
        "brisbane-estimates",
        "What a whole hour hides, how closely the models of Brisbane follow the survey by the half hour, and which half hours a later school start fills.",
        "Made on a cloud machine with 4 cores and 16 GB, December 2026",
        commit="7ead8124d26244dea6e6ee9c67e5cd6c3ade7b09",
        section="#the-day-counts-in-half-hours",
    ),
    Video(
        "estimate-day",
        "Fit a whole day to your survey",
        "1:48",
        "estimation-models",
        "Day patterns, joint tours, tour times and stops, each fitted to what its turn in a run would see.",
        commit=CHECKED,
        section="#tours-in-rounds",
    ),
    Video(
        "estimate-vehicles",
        "Fit the vehicles of your survey",
        "1:30",
        "estimation-models",
        "The types of vehicle a household owns, chosen one by one, and the vehicle each tour uses.",
        commit=CHECKED,
        section="#vehicles",
    ),
    Video(
        "app-read",
        "Read a model on one page",
        "1:07",
        "ui",
        "One table shows every term, alternative and coefficient, with what each name means.",
        section="#reading-a-model",
        group="videos-app",
        commit=SCREENS,
    ),
    Video(
        "app-edit",
        "Change a model, and take it back",
        "0:53",
        "ui",
        "Type a new number, add a term, and undo what you did not mean.",
        commit=SCREENS,
        section="#editing-a-model",
        group="videos-app",
    ),
    Video(
        "write-a-formula",
        "Write a formula in the app",
        "1:12",
        "ui-model",
        "Every name is a pill in plain words, and a list shows what fits as you type.",
        commit=SCREENS,
        section="#write-a-formula",
        group="videos-app",
    ),
    Video(
        "many-numbers",
        "Change many numbers at once",
        "1:05",
        "ui-model",
        "Drag over them and multiply, fill, or paste them back from a spreadsheet, and take it back whole.",
        commit=SCREENS,
        section="#change-many-numbers-at-once",
        group="videos-app",
    ),
    Video(
        "term-lines",
        "Move, copy and switch off terms",
        "1:02",
        "ui-model",
        "Drag a term by its name, copy it with a number of its own, or switch it off and see what it does.",
        commit=SCREENS,
        section="#move-copy-and-switch-off-terms",
        group="videos-app",
    ),
    Video(
        "project-settings",
        "Change the settings of your project",
        "1:04",
        "ui-project",
        "The four groups of the Project tab, a setting for this computer only, a constant, and what a run saves.",
        commit="3cda3baa16459e269430dbc1f884597ea56f5d94",
        group="videos-app",
    ),
    Video(
        "your-own-data",
        "Bring your own data",
        "0:44",
        "ui-project",
        "Pick a household file whose columns have other names, match them, and run it.",
        commit="bdcdc2aad5e85f3ea2fc5043889d98353e8a91f6",
        section="#input-tables",
        group="videos-app",
    ),
    Video(
        "project-files",
        "See and edit the files of your project",
        "0:43",
        "ui-project",
        "Every line that the app wrote, and a whole file changed as text, checked before it is saved.",
        commit="7af846b11c3f6865d354822ad5ced7e0cbafcb94",
        section="#settings-files",
        group="videos-app",
    ),
    Video(
        "app-model",
        "Change the rules, nests and options of a model",
        "0:53",
        "ui-model",
        "Change when an alternative can be chosen, make a nest, and add an alternative that starts from another one.",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "app-arrange",
        "Arrange the run",
        "0:48",
        "ui-model",
        "Move a stage into a loop, and give the project a second flow without it.",
        section="#the-order-of-the-run",
        commit="cab51c06761de525e3f76291068a970b38ef7119",
        group="videos-app",
    ),
    Video(
        "app-household",
        "What a household does together",
        "0:41",
        "ui-model",
        "Add what a worker and two children gain by staying home together, which the model had no number for.",
        section="#what-a-household-does-together",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "app-step-settings",
        "Settings of a step",
        "0:48",
        "ui-model",
        "Sample more zones, change how shadow prices are found, and give a step memory of its own, each with a control.",
        section="#settings-of-a-step",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "app-tables",
        "Tables and columns",
        "0:47",
        "ui-model",
        "Say what a column holds: its limits, its codes and its unit, and add a check that every row has to pass.",
        section="#tables-and-columns",
        commit="da79ac912043d57b5aa76dfd9fc4417076e7f2c4",
        group="videos-app",
    ),
    Video(
        "app-add-step",
        "Add a step",
        "0:50",
        "ui-model",
        "Add a new yes or no model, give it a term and a rule, and run it, with no file opened.",
        section="#add-a-step",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "loop-limits",
        "How long a loop runs",
        "0:45",
        "ui-run",
        "Set the most passes of a demand and supply loop, and when it stops early, on the loop's page.",
        commit=SCREENS,
        section="#the-limits-of-a-loop",
        group="videos-app",
    ),
    Video(
        "scenarios-side-by-side",
        "Scenarios side by side",
        "0:51",
        "ui-scenarios",
        "See what every scenario changes in one sheet, type in a cell, and make a new scenario and run it.",
        commit="8487e6ecf8230e834f2b278822d6c8c7047fb873",
        group="videos-app",
    ),
    Video(
        "numbers-of-a-coefficient",
        "Change each number of a coefficient",
        "0:55",
        "ui-scenarios",
        "On the Scenarios tab, open the row of a coefficient with several numbers: type in the ones that differ, change a whole column at once, or paste a block.",
        "Recorded with the development version, December 2026, with a small copy of the Bay Area example",
        commit="6c5a1a9c7d514292d600cc45b6faceb8db787689",
        section="#the-numbers-of-one-coefficient",
        group="videos-app",
    ),
    Video(
        "a-tree-of-scenarios",
        "A tree of scenarios",
        "1:01",
        "ui-scenarios",
        "Make a scenario of a year from its folder, see which scenario starts from which, and what follows when you change one.",
        "Recorded with the development version, December 2026, with a made-up 2050",
        commit="8487e6ecf8230e834f2b278822d6c8c7047fb873",
        section="#read-it",
        group="videos-app",
    ),
    Video(
        "new-base",
        "Make a scenario the project",
        "1:10",
        "new-base",
        "When 2050 is what you work from: the tree turns, every number and every saved run stays, and one Undo takes it back. Or 2050 goes into a folder of its own.",
        "Recorded with the development version, December 2026, with a made-up 2050",
        commit="37345c138980b7a841c381df3404ffd0237fa8d5",
    ),
    Video(
        "policy-beside-its-year",
        "Compare a policy with its own year",
        "1:23",
        "future-years",
        "Dearer driving in 2050 seems to bring more traffic, until you put it beside 2050 and not beside today. The Results tab and the command do so by themselves.",
        "Recorded with the development version, December 2026, with a made-up 2050",
        commit="b5a6b5356f1545ed7be93a44e8421ff39f7d672f",
        section="#in-the-app",
    ),
    Video(
        "scenario-groups",
        "A scenario for one group of people",
        "1:19",
        "one-group",
        "Free transit from age 65: name the group, say what changes for it, and see who changes and who does not among 50,000 households of the Bay Area.",
        commit="480e89cbbfcb46ea77e2213131b9abead5b36f6e",
    ),
    Video(
        "compare-specifications",
        "Compare model specifications",
        "1:13",
        "compare-specifications",
        "Copy a model, change the copy, and fit both to the same survey. The app shows which one explains best what people chose, and writes it to the project in one of two ways.",
        commit="d3aba23f8baddf06952a2cdad52f8d61490a0eb3",
    ),
    Video(
        "other-terms",
        "A scenario with terms of its own",
        "1:02",
        "other-terms",
        "Put a changed copy of a model beside a scenario, run it without touching the project, and compare a policy on one model: faster transit in the Brisbane example.",
        commit="8976c068f08cbcaa1c38a56a658fbfd82aea5642",
    ),
    Video(
        "pick-a-group",
        "Choose who a change is for",
        "0:53",
        "one-group",
        "On the Scenarios tab, click For everybody and pick a group: it gets a number of its own. Results then counts these people alone.",
        "Recorded with the development version, December 2026, with ActivitySim's example data",
        commit="3851cf085fef89b20d2eae0709a12e669d66d469",
        section="#in-the-app",
        group="videos-app",
    ),
    Video(
        "who-gains-by-group",
        "Who gains when a policy is for some",
        "0:48",
        "one-group",
        "Dearer transit that is free from age 65 and half price for low incomes: what each group gains or loses, what each change did, and how to ask in an AI chat.",
        "Recorded with the development version, December 2026, with ActivitySim's example data",
        commit="42f97fde6864100f8683bf1380adc9686bdd1d4b",
        section="#who-gains-and-what-each-change-did",
    ),
    Video(
        "how-sure-is-your-forecast",
        "How sure is your forecast?",
        "0:54",
        "ui-studies",
        "Type how far off a number may be, run the model many times, and see how far each result can move.",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "run-tab",
        "Run your model and see where the time goes",
        "1:08",
        "ui-run",
        "Start a run, and each step of the model shows its time: in blocks, in the passes of a loop, and when a run fails.",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "run-in-one-go",
        "Run the project and its scenarios in one go",
        "1:05",
        "ui-run",
        "Tick the project, two scenarios and a study. They run one after the other, and one click puts them side by side.",
        commit="0e693c02af3e911a481c8a0ae1c09f1da7fa02af",
        section="#start-a-run",
        group="videos-app",
    ),
    Video(
        "find-the-model-that-differs",
        "Find the model that differs",
        "1:13",
        "import-check",
        "Compare a project with a finished ActivitySim run in the app: which model differs, and which term is behind it.",
        commit="cc5702a9143361b1be763833dc8c3d51768d8f59",
        group="videos-app",
    ),
    Video(
        "save-as-a-page",
        "Save as a page",
        "0:41",
        "ui-model",
        "The graph of a model, or what its tables hold, becomes one file that opens in any browser, for someone who has no choicegraph.",
        commit="5fabd93045db39b5149950633593f4538dce0948",
        section="#save-as-a-page",
        group="videos-app",
    ),
    Video(
        "rarely-needed",
        "What few runs need",
        "0:42",
        "ui-run",
        "The fold More settings: a scenario that starts from another run, probabilities in place of simulated choices, and a calibration that is carried on.",
        commit="027663bf68cd671c91ac3a7f06e7aaaca2215f29",
        section="#rarely-needed",
        group="videos-app",
    ),
    Video(
        "get-the-data",
        "Get the data",
        "0:44",
        "ui-run",
        "Get it downloads the files that a new project needs, after one more question, and says when they are there.",
        commit="010bbf6372eff8f725490fecbc34ca7dd98b2eb8",
        section="#when-the-button-is-grey",
        group="videos-app",
    ),
    Video(
        "start-without-a-terminal",
        "Start without a terminal",
        "0:51",
        "ui-start",
        "Open a project, make one from a starter, or import one from ActivitySim: the app's first page does it.",
        commit="da7d3b0e2719f93a155ab8286df5de913a6f957d",
        group="videos-app",
    ),
    Video(
        "run-only-what-changed",
        "Run only what changed",
        "0:50",
        "ui-run",
        "Change a number of one model. Twelve of 45 steps run again, and the others are taken from the run you have.",
        commit="053178c08274b9cd5facdbc06d3af1f5f909337a",
        section="#run-only-what-changed",
        group="videos-app",
    ),
    Video(
        "fit-a-model-to-a-survey",
        "Fit a model to a survey in the browser",
        "1:33",
        "ui-estimate",
        "Pick a survey and a model, fit its numbers, see how sure each one is, and keep them: as a scenario, or as your model's own.",
        "Recorded with the development version, December 2026, with a made-up city and survey",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "what-to-press-next",
        "What to press next",
        "0:51",
        "ui-estimate",
        "To fit a model takes five steps. A box at the top says where you are, and has the one button to press next.",
        commit="16ad1cc1ad9ba13a5a365b51feebd87a29487cd3",
        group="videos-app",
    ),
    Video(
        "choose-the-numbers",
        "Choose the numbers that a survey fits",
        "0:47",
        "ui-estimate",
        "Read the table of a model's numbers, and say with a tick which of them the survey fits and which keep their value.",
        commit="c0ea73385d78e9419a821b99693e2f043bc1ed84",
        group="videos-app",
    ),
    Video(
        "ask-your-own-question",
        "Ask your own question of a run",
        "0:57",
        "ui-summaries",
        "Add a table that every run reports, and save a group of people to look at. Saved runs show both at once.",
        "Recorded with the development version, December 2026, with a made-up city",
        commit="62f55c9b0696aebaa7ef0fef39823a8bfe58e33f",
        group="videos-app",
    ),
    Video(
        "app-calibrate",
        "Calibrate in the browser",
        "1:36",
        "ui-run",
        "Type what the model should match, pick the coefficients to adjust, run it, read the report, and accept the new coefficients.",
        "Recorded with the development version, December 2026, with made-up targets",
        commit=SCREENS,
        section="#a-calibration",
        group="videos-app",
    ),
    Video(
        "app-results",
        "Read your results in the browser",
        "1:38",
        "ui-results",
        "Tick one run for its results, or two to put them side by side: what changed and how surely, who is counted, and what people could choose.",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "app-map",
        "See where a scenario changes something",
        "1:09",
        "ui-map",
        "Each suburb in the colour of its change, on the streets of the city: who gained tours by bike, where they go, and what could be chance.",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "what-did-what",
        "What did what?",
        "1:17",
        "what-did-what",
        "A scenario changes three things at once: how much of the result did each of them do?",
        commit="27ea6318b01e6489010b7b77890427b111495df6",
        group="videos-app",
    ),
    Video(
        "app-gains",
        "Who gains, and how much",
        "1:17",
        "who-gains",
        "What a scenario is worth to people, in dollars, in minutes and as a share of income, by group and on a map.",
        commit="f304a1d5a956be46d071b0a48106f3ecb86fe113",
        group="videos-app",
    ),
    Video(
        "app-roads",
        "See what the roads and transit lines carry",
        "1:13",
        "ui-roads",
        "Every road of the Bay Area as wide as its traffic and as dark as it is full, every transit line by its riders, and what a scenario changes on them.",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "app-who",
        "See who uses each road and transit line",
        "1:09",
        "ui-roads",
        "Where people with a low income drive and ride more than their usual share, and who is on one road, by income and purpose.",
        commit=SCREENS,
        section="#who-uses-it",
        group="videos-app",
    ),
    Video(
        "share-range",
        "How sure is a road's share?",
        "1:09",
        "ui-roads",
        "A road's card says who drives there, and where each share likely is: many sampled trips give a narrow range, few a wide one.",
        commit="82e02ad35513e36b603c5da0cf2571d7539908d6",
        section="#who-uses-it",
        group="videos-app",
    ),
    Video(
        "app-homes",
        "See where the people on a road live",
        "1:05",
        "ui-roads",
        "The homes of the people who drive on one road or ride one transit line, on a map, for everybody or one group.",
        commit=SCREENS,
        section="#where-they-live",
        group="videos-app",
    ),
    Video(
        "compare-studies",
        "Compare uncertainty studies in the browser",
        "1:24",
        "ui-results",
        "Two studies side by side: what each takes as uncertain, the range of a result, and every run behind it.",
        commit=SCREENS,
        section="#how-sure-the-numbers-are",
        group="videos-app",
    ),
    Video(
        "explain-a-whole-model",
        "Explain a whole model",
        "0:58",
        "ui-whole-model",
        "Few tours drive alone: what sets them apart, and how many more would if parking counted half. A slider makes the choices again.",
        commit="86c4dd343e23ce3bb7dbdc266fd283a4131c69d1",
        group="videos-app",
    ),
    Video(
        "households",
        "Follow a household through its day",
        "1:47",
        "ui-results",
        "One family of a run on a map: where each of them goes and how, how likely each choice was, and why a girl has her school so far away.",
        commit=SCREENS,
        section="#explain",
        group="videos-app",
    ),
    Video(
        "find-a-value",
        "Find the value that meets a goal",
        "0:51",
        "find-a-value",
        "What must driving cost, so that there are 5% fewer car trips? The model runs until it is there, and the value is kept as a scenario.",
        commit="b074bfbac301b76dd88d0ab06bcab876f2723c02",
        group="videos-app",
    ),
    Video(
        "ask-from-an-ai-chat",
        "Ask your model from an AI chat",
        "1:51",
        "ai-chat",
        "What if transit cost half as much? An AI chat writes the scenario, runs the model on your computer and shows the chart.",
        commit="187e30dfe8039c96ad1ef6ad720ecb2e43b1dd01",
        group="videos-app",
    ),
    Video(
        "chat-map",
        "Roads and transit lines on a map, in your AI chat",
        "1:01",
        "ai-chat",
        "Ask which lines gain riders if fares are halved, and the map comes into the chat: zoom it, click a line, or go on in the app.",
        commit="c6c05422da530fff4652574e547adf043ae73631",
        group="videos-app",
        section="#roads-and-lines-on-a-map",
    ),
    Video(
        "chat-who-gains",
        "Ask your AI chat who gains",
        "0:57",
        "ai-chat",
        "Half fares and dearer driving: the chat says what each income group gains a day, and how much of the change each of the two did.",
        "Recorded with the development version, December 2026, with ActivitySim's Bay Area example",
        commit="cc0a3bfecc2a9f6e217db9781cb9638d1aa36837",
        group="videos-app",
        section="#who-gains-and-which-change-did-what",
    ),
    Video(
        "in-your-browser",
        "Run a model in your browser",
        "1:14",
        "in-your-browser",
        "The app, online: change a coefficient, run the 45 steps and compare, with nothing to install.",
        commit=SCREENS,
        group="videos-app",
    ),
    Video(
        "browser-seeds",
        "Run several seeds in your browser",
        "0:37",
        "in-your-browser",
        "In the app, online, run the project and a scenario with 4 seeds each, and see the range of each change.",
        commit="c8a6d5db1e7073329ad23ff5e0727872e3fb6fa4",
        section="#several-seeds-for-a-range",
        group="videos-app",
    ),
    Video(
        "new-from-example",
        "Start from any example",
        "0:46",
        "ui-start",
        "Pick an example on the app's first page, such as Brisbane with road traffic: the project is made and its data arrives by itself.",
        commit="dc455845d6628e9218832430165df4fafff37084",
        section="#a-new-project",
        group="videos-app",
    ),
    Video(
        "brisbane-tab",
        "Try Brisbane in your browser",
        "1:10",
        "in-your-browser",
        "Pick Brisbane in the app, online: follow a home's day, try a later start for high schools, and estimate on a travel survey.",
        commit="e1e06004548799ef74d69aaa9560e93864812d67",
        section="#two-examples",
        group="videos-app",
    ),
    Video(
        "brisbane-all-zones",
        "Brisbane with all its zones, in your browser",
        "1:08",
        "in-your-browser",
        "In the app, online, on a computer, pick Brisbane with all 2,121 zones and 20,000 homes: follow a home's day, make transit quicker, and see who gains.",
        commit="acee167cad834cc376e5bade73db292fc39233aa",
        section="#brisbane-all-zones",
        group="videos-app",
    ),
    Video(
        "roads-tab",
        "Traffic on the roads, in your browser",
        "1:06",
        "in-your-browser",
        "Pick the example with road traffic in the app, online, make driving dearer, and see which roads get quieter.",
        commit="2f9dafbbd0c8ef245d064c9e1917d092252d7e28",
        section="#traffic-on-the-roads",
        group="videos-app",
    ),
    Video(
        "agencies-tab",
        "ActivitySim's models in your browser",
        "1:02",
        "in-your-browser",
        "Pick one of ActivitySim's five examples in the app, online, read Washington's model, and run its policy.",
        commit="d229fee087f8eb63cea2b598f9b5fe028101fc32",
        section="#activitysims-examples",
        group="videos-app",
    ),
    Video(
        "download-this-project",
        "Take your model home from the browser",
        "0:50",
        "in-your-browser",
        "What you changed in the app, online, as a zip that opens on your computer and makes the same choices.",
        commit=SCREENS,
        section="#download-this-project",
        group="videos-app",
    ),
    Video(
        "zone-map",
        "Bring your own map",
        "1:01",
        "models/inputs",
        "Name the file with your zones, a shapefile, GeoPackage, GeoParquet or GeoJSON, and the app has a map.",
        commit=SCREENS,
        section="#the-shapes-of-the-zones",
        group="videos-app",
    ),
    Video(
        "base-map",
        "A quiet map under your results",
        "0:59",
        "ui-base-map",
        "Lay a map of the place under a result, light or dark.",
        commit="8ebd1324a735ddb0fc57b2e14bf53b1fe3133808",
        group="videos-app",
    ),
    Video(
        "results-sidebar",
        "Find your way in Results",
        "1:01",
        "ui-results",
        "The list says what you look at, the whole run or one choice model, and the tabs say how.",
        commit="2d50cf225010658a3c3df89f49d7ebbc2e538a76",
        section="#results",
        group="videos-app",
    ),
    Video(
        "help-on-every-screen",
        "Help on every screen",
        "0:47",
        "ui-help",
        "Click Help or press the question mark key: what you can do on the open screen, with its video and a link to the docs.",
        commit="186486767146a70f26e743e83d78e32e43bccf33",
        group="videos-app",
    ),
    Video(
        "project-data",
        "Get a project's data with one command",
        "0:49",
        "models/inputs",
        "Name where a project's data files are, and bring them with choicegraph fetch: the download is checked, and another file is refused.",
        section="#say-where-the-files-come-from",
        commit="beb4da7a1d4ec629ed1e4f7b68185788fdb8b1b4",
    ),
    Video(
        "loop-passes",
        "Keep each pass of a loop",
        "1:31",
        "models/loops",
        "Debug a demand and supply loop: keep every pass, see what still changes, and ask why one person's choice moved.",
        section="#look-inside-each-pass",
        commit="e55d57e679eea22e63d9b338e8f228a77b012632",
    ),
    Video(
        "list-constants",
        "Give a list of codes a name",
        "0:41",
        "models/inputs",
        "A list in constants.yaml, asked with in and not in: change it in one place or in a scenario. Imported ActivitySim models keep their lists' names.",
        section="#lists",
        commit="ed0a4027e7ee2afb56a37d7bea22be4526b12c8d",
    ),
)


def build(out: Path) -> None:
    """Write video-NAME.html for each page, and the lists of videos.md: videos.html, and videos-app.html for the app."""
    lists: dict[str, list[str]] = {}
    for v in VIDEOS:
        up = "../" * v.page.count("/")  # from the page to the top of the site
        player = f"""<figure class="cg-video">
<video controls playsinline preload="metadata" width="1280" height="720" poster="{up}_static/video/{v.name}.jpg"
 src="{v.src}" aria-label="Video: {escape(v.title)}, {v.length}"></video>
<figcaption><strong>Video, {v.length}.</strong> {escape(v.about)} {escape(v.recorded)}; the voice is computer-generated,
and every sentence is also on screen. <a href="{up}videos.html">All videos</a></figcaption>
</figure>
"""
        (out / f"video-{v.name}.html").write_text(player, encoding="utf-8")
        lists.setdefault(v.group, []).append(f"""<a class="cg-video-card" href="{v.page}.html{v.section}">
<img src="_static/video/{v.name}.jpg" alt="" width="1280" height="720" loading="lazy">
<strong>{escape(v.title)}</strong> <span>{v.length}</span>
<p>{escape(v.about)}</p></a>
""")
    for name, cards in lists.items():
        (out / f"{name}.html").write_text(f'<div class="cg-video-grid">\n{"".join(cards)}</div>\n', encoding="utf-8")


def clips(names: list[str], up: str) -> str:
    """Several videos side by side, for a page with many: each is a picture, and its file is asked for only when it is clicked
    (docs/_static/clips.js). Without JavaScript the picture leads to the page that plays the video. `up` leads from the page to the top."""
    known = {v.name: v for v in VIDEOS}
    drawn = []
    for name in names:
        v = known[name]
        drawn.append(f"""<figure class="cg-clip">
<a href="{up}{v.page}.html{v.section}" data-video="{v.src}" aria-label="Play the video: {escape(v.title)}, {v.length}">
<img src="{up}_static/video/{v.name}.jpg" alt="" width="1280" height="720" loading="lazy"></a>
<figcaption><strong>{escape(v.title)}</strong> <span>{v.length}</span></figcaption></figure>
""")
    return f'<div class="cg-clips">\n{"".join(drawn)}</div>\n'


def check(docs: Path) -> None:
    """Raise when a video has no picture to show before it plays, is not played on its page, or is on no page of "What's new"."""
    if missing := [v.name for v in VIDEOS if not (docs / "_static" / "video" / f"{v.name}.jpg").exists()]:
        raise RuntimeError(f"docs/_static/video/ has no picture for {', '.join(missing)}: add NAME.jpg")
    for v in VIDEOS:
        if f"video-{v.name}.html" not in (docs / f"{v.page}.md").read_text(encoding="utf-8"):
            raise RuntimeError(f"docs/{v.page}.md does not play {v.name}: add _generated/showcase/video-{v.name}.html")
    pages = docs / "whats-new"
    text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(pages.glob("*.md")))
    shown = {name for line in re.findall(r"^```\{clips\} (.+)$", text, re.M) for name in line.split()}
    if missing := [v.name for v in VIDEOS if v.name not in shown]:
        raise RuntimeError(
            f"docs/whats-new/ does not play {', '.join(missing)}: add ```{{clips}} NAME beside the feature, on the page of its release"
        )


def setup(app: Any) -> None:
    """Called by conf.py: the directive `clips`, for the pages of "What's new"."""
    from docutils import nodes  # here, because the scripts that read the table run without Sphinx
    from sphinx.util.docutils import SphinxDirective

    class Clips(SphinxDirective):
        required_arguments = 1
        final_argument_whitespace = True

        def run(self) -> list[nodes.Node]:
            names = self.arguments[0].split()
            if unknown := sorted(set(names) - {v.name for v in VIDEOS}):
                raise self.error(f"no video in docs/_videos.py is called {', '.join(unknown)}")
            self.env.note_dependency(__file__)  # so that a change of the table makes the page again
            return [nodes.raw("", clips(names, "../" * self.env.docname.count("/")), format="html")]

    app.add_directive("clips", Clips)
    app.add_js_file("clips.js")
