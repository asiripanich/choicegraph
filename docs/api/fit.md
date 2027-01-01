# Calibrate and estimate

`choicegraph.Calibration` and `choicegraph.Estimation` are for a notebook or a script of your own. Both go through the same five steps, and every step returns a table.

![Five steps: choose a model and its targets or a survey, look at what people did beside the model, agree on what may change and how far, try several ways and compare them, and check whether the numbers make sense. The model runs in the fourth step only, and you may look again and try another way](../_static/five-steps.svg)

```python
import choicegraph as cg

# 1 choose: open one of the project, or write a new one
work = cg.Calibration(
    "myregion",
    "work_modes",
    survey="survey",
    targets={
        "modes": {
            "summary": {
                "from": "tours",
                "where": "tour_type == 'work'",
                "share_of": "tour_mode",
                "within": ["car_group"],  # for each group by itself, as the coefficients are
            },
            "tolerance": 0.01,
        }
    },
    parameters=[
        {"rows": {"tour_mode_choice": "ASC_*[work/WALK|BIKE]"}, "group": "alt", "move": [-1, 1], "name": "active"}
    ],
)

# 2 look: what the survey's people chose beside the saved base run
work.misses()  # by which columns the model is furthest from them
work.look("car_group")  # and by one of them

# 3 agree on what may move
work.targets()  # how far each target is now
work.moves()  # how far each shift may go, also in minutes of travel

# 4 try: each way has a name
work.calibrate()
work.calibrate("by_cars", parameters=[{"rows": {"tour_mode_choice": "ASC_*[work/WALK|BIKE]"}, "group": "name"}])
work.compare()  # the first one is called "as set up"
work.look("car_group", run="work_modes.by_cars")  # what a try left, and what it made worse

# 5 check, and keep one
done = work.result("by_cars")
done.warnings  # what makes no sense
done.accept()  # this changes the project's own files
```

**Nothing runs before the fourth step, and nothing of the project changes until you call `accept()`.** Until then the new coefficients are a
[scenario](../scenarios.md).

**choicegraph tells the facts of your model, not which values are usual elsewhere.** `moves()` and `coefficients()` give what a number is worth in minutes of riding, which you
can compare with published models. An [AI chat](../ai-chat-fit.md) can look those up for you.

**Look again after a try.** One that meets every target for all people can be further off for a group, such as homes without a car. A target `within` that
group keeps it in sight.

An estimation goes the same way. A try is there a [specification](../compare-specifications.md), which you can write without touching its files:

```python
modes = cg.Estimation("myregion", "modes")
modes.misses()  # where a new term has something to explain
modes.coefficients()  # each one: its kind, its value, and what it is worth in minutes of riding

modes.estimate()  # the project's own model
modes.estimate(
    "short_walk",
    attributes={"short": "od.DIST < 1"},
    add=["p.b_short[alt] * short"],
    start={"b_short[WALK]": 0},
)
modes.compare()  # a lower BIC is better
modes.compare("project", "short_walk")  # and how sure the survey is of it
```

A fitted coefficient that stands for several numbers gives them all **one value**. To keep what differs, such as the constants of each car group, give each a
number of its own (`"group": "name"`). A term can read only what is known when the choice is made: not what a later step fills.

| To | Call |
| --- | --- |
| open a result again, without running | `work.result()`, `work.result("by_cars")` |
| open the calibrated run, with its tables and choices | `done.load()` |
| carry on with a calibration that was stopped | `work.calibrate(resume=True)` |

A calibration that misses some targets, or a fit that did not settle, is a result and no error: look at `done.met`, `done.reason` and
`fit.settled`. A base run from before you changed the project gives a Python warning: run it again, or you look at the model as it was. A mistake in what you write raises an error, and no file is left behind.

`survey=` is the folder of the [survey project](../estimation.md), seen from where you are, from your project or from the folder beside it.

The tables are [Polars](https://pola.rs) data frames. `.to_pandas()` makes one for pandas.

```{eval-rst}
.. autoclass:: choicegraph.Calibration
   :members:
.. autoclass:: choicegraph.CalibrationResult()
   :members:
   :exclude-members: folder, seconds
.. autoclass:: choicegraph.Estimation
   :members:
.. autoclass:: choicegraph.EstimationResult()
   :members:
   :exclude-members: folder, seconds
```
