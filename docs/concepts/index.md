# Concepts

**Three ideas explain how choicegraph works, and each replaces something you know from ActivitySim.**
Read them when a page uses a word you want to understand better. You don't need them to run a model.

| Idea | In one line | In ActivitySim |
| --- | --- | --- |
| [Entities and links](entities.md) | the tables of a run (households, persons, tours, zones) and the columns that join them | the pipeline's tables and the id columns you join on |
| [The choice log](choice-log.md) | one record of every choice, which every output and `explain` reads | each model's own output columns, and tracing |
| [Micro and fractional runs](micro-fractional.md) | a model runs on single households, or on weighted groups that get choice shares; the ActivitySim starters run on individuals only | micro simulation only |

How a project is put together (`project.yaml`, packages and extensions) is on
[Projects and packages](packages.md), and how to change one without editing its models on
[its own page](changing-a-project.md). What was changed, when and by whom is in
[the change log](change-log.md). Why the design makes runs faster is on
[Why choicegraph is faster](../why-faster.md).

```{toctree}
:hidden:

entities
choice-log
micro-fractional
```
