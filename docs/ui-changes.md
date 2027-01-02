# Your changes, and new defaults

**The bar at the bottom of [the app](ui.md) counts what your project changes. Show changes lists it, to look through, to take back, or to make the new defaults of the project.**

![The list of changes over the app: four coefficients of two models, each with the old value, the new one and Undo. The bar under it counts them](ui-edit.png)

## What counts as a change

**A change is a difference from the starter**, in a project that [extends](concepts/changing-a-project.md#extending-another-project) one. In a project that owns its
files, it is what changed since its [change log](ui-project.md#change-log) began. Changes made by hand are in the list too.

At the top of the list, show only **this page**, or type a name to find a change. **History** shows who made each change and when, and
[goes back](ui-project.md#go-back).

## Undo and revert

| Button | Takes back |
|---|---|
| **Undo**, in the bar | your last edit of this page, whole. **Redo** makes it again |
| **Undo**, beside a change | that one |
| **Revert this model** | all changes of a step |
| **Revert all…** | every change of the project. It asks first |
| **Bring my changes back**, or **Undo the last revert** | the revert itself |

<details>
<summary>What a revert takes back, and what it leaves</summary>

- **The order of the terms** does not change the utility, so it is no change. **Undo** takes a move back, and so does **Revert all**.
- **The order of the steps** in a package.yaml of your own is one change, under **Run order**. **Revert the order** changes only which steps run and
  where: their settings, and the steps you added by hand, stay.
- **A step that you added** by hand under `steps:` in project.yaml is no change. What you then change of it in the app is one.
- **Comments** on a step's lines, and right above them, go and come back with the step.
- A revert that cannot be done exactly, or that would leave a project that does not load, is refused with the reason.

</details>

## New defaults

**When your changes are how the project should be, make them its defaults.** The list then starts again from there, and **Revert all** goes back to them.

```{raw} html
:file: _generated/showcase/video-new-defaults.html
```

![The list of changes: the two of tour_mode_choice stand out and the other five are pale. Under it the app asks whether to make these 2 the new defaults, with a box for a name](ui-new-defaults.png)

1. Press **Show changes**. Tick the changes to take, or none for all.
2. Press **Make … the new defaults…**, give them a name if you like, and press **Make default**.

No value changes, and no run has to be made again. It is a line in the history, where you can still go back to before it. **the start of the log**, in
the box at the top of the list, shows all that changed since the beginning.

Some changes belong together, such as a new term and its coefficient. Tick one, and the app adds the other and says so.
