<!-- Copied from docs/new-base.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Make a scenario the project

**When 2050 is what you work from, make it the project. What the project was stays, as the scenario `today`. Every scenario keeps its numbers, and no saved run has to run again.**
Or save 2050 as a project of its own, in a folder beside this one.



**Coming from ActivitySim:** there, a new base is a merge by hand: the configs of the scenario go over those of the base, and every other scenario is then checked again.

## Which of the two?

| You want | Then |
| --- | --- |
| new scenarios to start from 2050, and to compare them with it | [make it the project](#make-it-the-project) |
| a better calibration under all your scenarios | [make it the project](#make-it-the-project), and let the others follow it |
| to give 2050 to somebody else, or to change its model and not today's | [save it as a project of its own](#save-it-as-a-project-of-its-own) |
| only to try a policy in 2050 | neither: [start a scenario from 2050](future-years.md#write-a-policy-of-that-year) |

## Make it the project

On the Scenarios tab of [the app](https://cg.amarin.dev/stable/ui.html), open the **⋯** menu of 2050 and pick **Make it the project…**. You see the tree as it is and as it will be, before anything changes:

![Make 2050 the project? Two trees side by side: now, 2050 with its two policies and dearer_driving start from the project; then, 2050 is the project, its policies and the scenario today start from it, and dearer_driving starts from today. Under them, the name of the project as it is now, and the choice for dearer_driving to keep its numbers](https://cg.amarin.dev/stable/_images/ui-new-base.png)

**Undo**, in the bar at the bottom, takes all of it back, until you change or run something. The command does the same:

```console
$ choicegraph promote 2050 --keep-as today
2050 is the project now, and what the project was is the scenario today
  start from the project   2050_dearer_driving, 2050_fast_transit, today
  start from today         dearer_driving
  saved runs               2050 is base now, base is today now
every scenario kept its numbers, so no saved run has to run again
the way back: choicegraph promote today --keep-as 2050
```

| What | What becomes of it |
| --- | --- |
| **What 2050 changes** | lines of `project.yaml`, `constants.yaml` and the other files of the project. What they said before is in `scenarios/today.yaml` |
| **A scenario that started from 2050** | one that starts from the project |
| **A scenario that started from the project** | one that starts from `today`, so it keeps its numbers. With **follow the new project**, or `--others follow`, its changes go on top of 2050, and it needs a new run |
| **The saved runs** | the run `2050` is called `base`, and `base` is called `today`. `choicegraph status` finds nothing out of date |
| **A study with 2050 in it** | one with `today` in its place. The study's own saved runs are of the project as it was, so it makes them again |
| **A calibration or an estimation** | stays as it is. But what was observed is of today, and the project is 2050 now: calibrate first, or make `today` the project again for it |

A scenario may be any number of steps down: with `choicegraph promote 2050_fast_transit --keep-as today`, 2050 starts from the project, and `today` from 2050.

**The model itself does not move.** Steps and packages are the same in every scenario, and a scenario with [terms of its own](other-terms.md) can't become the project. Another model is [a project that extends this one](scenarios.md#scenario-or-a-project-of-its-own).

## Save it as a project of its own

**Save as a project of its own…** is in the same menu. Your project stays as it is, and from then on the two know nothing of each other:

![Save 2050 as a project of its own: its name, bay_area_2050, a tick to take along the two scenarios that start from it, and the choice to leave the input files where they are or to copy them](https://cg.amarin.dev/stable/_images/ui-own-project.png)

```console
$ choicegraph new ../bay_area_2050 --from . --scenario 2050
made ../bay_area_2050: the project, as 2050 is in bay_area
  scenarios     2050_dearer_driving, 2050_fast_transit
  input files   read where they are, in ~/bay_area/inputs, by both projects (local.yaml)
  not in it     the scenario dearer_driving, the runs
```

- **To send it, copy the input files into it** with `--with-inputs`: the files that this project reads, and no others.
- `--alone` leaves out the scenarios that start from 2050.
- [In the no-install version](https://cg.amarin.dev/stable/in-your-browser.html) it is downloaded as one zip file, with its input files.

## Say what your project is

**What is it?**, under **Project** in the first column of the sheet, takes a few words, such as *today* or *2023, as counted*. They are `description:` in `project.yaml`. A single word is
also the name that the project is offered when a scenario takes its place.

## Read next

- [Future years](future-years.md): one project with today, 2050 and the policies of both.
- [Scenarios side by side](https://cg.amarin.dev/stable/ui-scenarios.html): the sheet, and its other menu items.
- [Changing a project](https://cg.amarin.dev/stable/concepts/changing-a-project.html): what a project may take from another one.
