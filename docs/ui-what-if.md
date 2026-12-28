# What if, and ask in plain words

**At the top of the Scenarios tab of [the browser app](ui.md) you say what should change, and get a scenario to run. Pick a change from a list, or type
a question and let a language model of your own draft it.** You see every number before it runs, and the answer comes in sentences with the numbers of the run.

![The What if list: six changes that are ready, and under them the picked one, Driving costs 50% more, which takes the cost per mile from 18.29 to 27.435](ui-what-if.png)

**Coming from ActivitySim:** this is what you would do by finding the right constant in `constants.yaml`, or by scaling matrices in an OMX file.

```{raw} html
:file: _generated/showcase/video-ask-in-plain-words.html
```

## Pick a change

1. **Press one that is ready**, such as *Driving costs 50% more*. **Something else...** lists every constant and the skims that have a name in words.
2. **Set how much**: a button, a share such as `+10%`, or a number. The old value and the new one stand beside it.
3. **Change something more** adds a second change to the same scenario.
4. **Run it**, or **Keep it for later**. Either makes the scenario, which then has its column in [the sheet](ui-scenarios.md).

What a run would not read is refused with the reason: a name that is not there, one thing changed twice, or a travel time of zero where a formula takes 0
for *no service*.

## Read what came out

Once the scenario has run, **What came out** under its name tells it beside the newest run of the project as it is, or of
the scenario that it [starts from](future-years.md).

![What if buses were free? Four sentences, such as: the share of trips by any kind of transit went from 28.2% to 34.5%, 6.2 points more](ui-ask-answer.png)

Every number is of the two runs. A change that chance alone could have made is left out, or says so. **See all results** opens both runs on the
[Results tab](ui-results.md).

## Ask in your own words

Once you [name a language model](#set-a-model-up), a box stands over the list. Type a question and press Enter. It can draft what the project has
constants and skims for, so some projects answer more questions than others.

![A question with two parts: the fares of buses are drafted at a third off, and the draft says that parking in the city centre can't be changed, because the project has no price of parking](ui-ask.png)

- **Not in this draft** is what the project can't say. A scenario changes a constant or a skim for everybody, everywhere and all day, so a fare for one
  group or one hour is not in it.
- **Taken for granted** is how the model read what your question left open. Read it before you run.
- The changes are the same as those of the list: change them, take one out, or drop the draft.

A language model can misread a question, and the check only sees that a draft *can* run, not that it is what you meant. So nothing runs before you press the button.

### What is sent, and what never is

![You ask, your own language model gets the question with the names and values of constants, skims and scenarios and sends back a draft, you check and run it; then the model gets the totals and writes sentences, and choicegraph puts the numbers in](_static/ask-flow.svg)

**See all of it** under the box shows the whole text before you send it.

The model answers with names and numbers alone. A draft can't hold a formula, code or a file, and can't start a run.

### Set a model up

choicegraph has no language model and pays for none. **Ask is off until you name one**, under **This machine** on the [Project tab](ui-project.md#this-machine) or in
[`local.yaml`](cli.md#local-yaml), and it needs one more library: `pip install "choicegraph[ask]"`.

**On your own computer**, nothing leaves it. Any server that takes requests in the form of Claude's API will do, such as [Ollama](https://docs.ollama.com/api/anthropic-compatibility):

```yaml
ask:
  model: MODEL        # its name there
  address: http://localhost:11434
```

First try some questions whose answer you know: small models misread more of them.

**With Claude**, the questions go to api.anthropic.com, and your account pays for them. Sign in once with `ant auth login`, or set `ANTHROPIC_API_KEY`:

```yaml
ask:
  model: claude-opus-5-6
```

A key can stand in `local.yaml` as `key:`. That file is not in Git, and the key is in no run, no log and no page of the app but the file itself. A server at an
`address:` gets that key alone, and nothing that your environment holds for Claude.

## Your own ready changes

The list comes from `words.yaml` in a package folder, over the one of the starter ([which file counts](ui.md#plain-names)):

```yaml
skims:                          # what skims are, in words; a|b names two patterns
  "*_FERRY_*FAR": Fares of ferries
what_if:                        # the changes that are ready
  free_ferries: {says: Ferries are free, skims: {"*_FERRY_*FAR": 0}}
  dearer_parking: {says: Parking costs twice as much, constants: {parking_cost: +100%}}
  higher_tolls: null            # leaves out one of the starter
```

One is offered only where the project has all that it changes. A constant has the words of the comment behind it in `constants.yaml`.

## What it writes

A file like any [scenario](scenarios.md#write-one), with the question on top:

```yaml
# Asked: What if buses were free?
description: 'Fares of local buses and fares of express buses: zero'
skims:
  times:
    '*_LOC_*_FAR|*_EXP_*_FAR': 0
```

## Read next

- [Scenarios side by side](ui-scenarios.md): change the scenario further, a coefficient for example.
- [Run and calibrate in the app](ui-run.md): what **Run it** opens.
- [Skills for AI agents](agent-skills.md): for changes to the model itself, let a coding agent work on the files.
