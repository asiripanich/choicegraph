# Agent skills

**Ask an AI agent for what you want, and it knows how choicegraph works.** A skill is a folder of instructions that an agent, such
as Claude Code, reads when your question needs it. choicegraph ships four, and one command puts them in your project:

```console
$ choicegraph skills install myregion
```

Then open the agent in that folder and ask in your own words. You don't have to name a skill.

To ask questions of a project from a chat, with no files to edit, see [Ask from an AI chat](ai-chat.md).

![Four questions, the skill that the agent reads for each, and what came back: a scenario with 1.7% fewer vehicle miles, a new term that takes the bike tours of people over 65 from 63 to 7, a new column in the households table, and an imported project where 24 of 25 models choose what ActivitySim chose](_static/agent-skills.svg)

## What each one does

An agent (Claude) worked these four examples with the skills, on ActivitySim's 25-zone San Francisco example (5,000 households).
The numbers are from its runs. The answers are shortened, and an agent words them differently each time.

### choicegraph-projects

Makes a project, brings in your data, runs it and reads the results. It also writes scenarios and studies, calibrates and estimates.

> **You:** What if driving cost 25 cents a mile?
>
> **Agent:** I wrote the scenario `dearer_driving` (the base has 18.29 cents) and ran both five times, with the same seeds.
> Vehicle miles fall by **1.7%** (between 0.9% and 2.4%). Tours stay as they were. The change in bike trips may be
> chance, so don't report it.

<details>
<summary>What it wrote and ran</summary>

`scenarios/dearer_driving.yaml`:

```yaml
description: driving costs 25 cents a mile
constants: {costPerMile: 25}
```

```console
$ choicegraph check . --scenario dearer_driving
$ choicegraph run . --seeds 5
$ choicegraph run . --scenario dearer_driving --seeds 5
$ choicegraph compare dearer_driving
```

[Scenarios](scenarios.md) explains the files and how to read the comparison.

</details>

### choicegraph-specs

Writes or changes a model: its terms, availability, nests and coefficients.

> **You:** People of 65 and over should hardly cycle. Add that to tour mode choice, with -2 for now.
>
> **Agent:** I added one term and one coefficient, and `check` passes. Over all 5,000 households, bike tours of people of 65
> and over go from **63 to 7**. Everyone else's stay at 251. Eight other models read this file too, for their logsums. The
> -2 is a placeholder: estimate or calibrate it before you use the results.

<details>
<summary>What it wrote and ran</summary>

That project extended the starter, so `choicegraph copy tour_mode_choice` first put the model's two files in it; a project
with models of its own has them. In `tour_mode_choice.yaml`, a line under `utilities:`

```yaml
- p.coef_age65p_multiplier[alt] * (chooser.age >= 65)
```

and in `tour_mode_choice.csv` a row with `-2` in the column `BIKE` and the rest blank, so that no other mode has the term. Then

```console
$ choicegraph spec show packages/activitysim/models/tour_mode_choice.yaml
$ choicegraph check .
$ choicegraph run . --name after
$ choicegraph explain runs/after tour_mode_choice --shares
```

[Writing a model](models/index.md) explains the two files.

</details>

### choicegraph-own-step

Adds what no shipped model does: a step in Python, a summary, or a new kind of model.

> **You:** Give each household its cars per worker, in the final table.
>
> **Agent:** I added a step, `cars_per_worker`, that runs after the models and before the tables are written. The column is in
> `final_households.parquet` for all 5,000 households, with **0.31** cars per worker on average. A household with no workers
> is divided by one: tell me if you want it blank instead.

<details>
<summary>What it wrote and ran</summary>

A package `mysteps` with the function in `steps.py`, what it reads and writes in `models/cars_per_worker.yaml`, and its place in the
run order in `project.yaml`:

```yaml
run: [activitysim, mysteps, activitysim.outputs]
```

[Write your own step](models/write-your-own-step.md) goes through these files.

</details>

### choicegraph-import-activitysim

Turns ActivitySim configs into a project, finishes what the import could not convert, and checks the choices.

> **You:** Bring our ActivitySim model over, and check that it chooses the same. The configs are in `configs/`, and our last run in
> `output/`.
>
> **Agent:** All 31 steps came over, with no row left to convert. On your run's 200 households, **24 of 25 models choose what
> ActivitySim chose**. The other, stop frequency, differs in 4 of 380 choices, from a fault in ActivitySim that I did not
> copy. Compare a run of a few thousand households next: some models had very few choices here.

<details>
<summary>What it ran</summary>

```console
$ choicegraph import activitysim configs myproject
$ choicegraph check myproject
$ choicegraph compare activitysim output myproject
```

[Import your ActivitySim configs](import-activitysim.md) says what is converted, and [Check that it chooses the
same](import-check.md) how the comparison works.

</details>

## Install them

| Your agent | Command, in the project's folder |
| --- | --- |
| Claude Code, Cursor, GitHub Copilot | `choicegraph skills install` (into `.claude/skills`) |
| Codex, and others that read `.agents/skills` | `choicegraph skills install --dir .agents/skills` |
| Claude Code, for all your projects | `choicegraph skills install --user` (into `~/.claude/skills`) |

`choicegraph skills list` shows what is installed. Every option is under [`skills`](cli.md#skills) on the Command line page.

## Install them again after an upgrade

The skills come with choicegraph itself, not from a website, so they name the commands and files of **the version you have**.
Each copy carries that version. After an upgrade, `check` and `run` say so when the copies in the project's `.claude/skills` are from another
version:

```console
$ choicegraph check .
warning: the agent skills in .claude/skills are from choicegraph 0.6.0, this is 0.7.0:
         run `choicegraph skills install .`
```

Installing again replaces the four and leaves your other skills alone.

## What to check yourself

An agent can be wrong. The skills tell it to run `check` after every change, to try it on a small run, never to make up a coefficient, and to
say what it did not check. Read the files that it changed before you use the results: they are plain YAML and CSV, so
`git diff` shows every edit.
