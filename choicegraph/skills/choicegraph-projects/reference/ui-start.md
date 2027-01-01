<!-- Copied from docs/ui-start.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Open or make a project in the app

**`choicegraph ui`, in a folder that holds no project, opens on a page that lists your projects and makes new ones: from a starter, from an example,
from a project of yours, or from ActivitySim's configs.** With this page, the only command to type is the one that starts [the app](ui.md).


![The first page of the app: at the left the projects opened on this computer, at the right a new project from the Brisbane example, with the button Create and download 520 MB, and one from ActivitySim's configs](https://cg.amarin.dev/stable/_images/ui-start.png)

From a project that is open, **Projects**, beside its name at the top, leads here.

| You want to | Do this |
|---|---|
| go on with a project | click it in the list |
| open one that is not listed | press **Another folder…**, go to its folder, then **Open this project** |
| start a new region | [make one from a starter or an example](#a-new-project) |
| bring a model from ActivitySim | [import its configs](#from-activitysim) |

The list holds the last 12 projects that you opened on this computer. The × takes one off the list, and its folder stays as it is.

## A new project


```text
pick one  ──►  name it  ──►  Create and download  ──►  Run tab: the data arrives  ──►  Start the run
```

| Pick | What you get | Downloads |
|---|---|---|
| **Bay Area (MTC)** | ActivitySim's small example of San Francisco, the quickest to run | 8 MB |
| **San Diego (SANDAG)** | SANDAG's model. You bring its data: the Run tab says which files | nothing |
| **Brisbane, with road traffic** | South East Queensland with every home, road traffic in a loop, estimations and calibrations. A whole run takes about an hour | 540 MB |
| **Brisbane, the TASHA way** | To learn from: each home [plans its day together](https://cg.amarin.dev/stable/brisbane-tasha.html) and shares the car. No road traffic | 540 MB |
| **Bay Area, with road traffic** | MTC's small example with its roads and transit lines, in a loop | 22 MB |
| **ActivitySim's examples** | San Francisco with vehicles, Atlanta, Washington, Seattle, Southeast Michigan | 60 to 90 MB |
| **A project of mine** | a copy of, or one that reads from, a project you have | nothing |

**The button says how much it downloads**, and the download starts by itself. A run can start once all of it is there. **Stop** ends a download; the **Run** tab then
names what is missing, with [**Get it**](ui-run.md#when-the-button-is-grey). The two examples with road traffic need AequilibraE, and the page says so when it is not installed.

A project from a starter can hold either of these:

| It holds | Good for |
|---|---|
| **Only what you change** | most projects. The rest is read from the starter each time, with its later fixes |
| **A copy of every file** | a model of your own that no update should touch |

A project from an example always holds every file.

## From ActivitySim

Name the **configs folder**, the one that holds `settings.yaml`. If your `activitysim run` has several `-c` folders, add the others in the same order. Then give the project
a name, and press **Import it**. ActivitySim itself is not needed, and your configs stay as they are.

![After an import: 31 steps, and all 4,046 rows came over](https://cg.amarin.dev/stable/_images/ui-start-import.png)

The page says how many rows of the specs came over. It names each row and model that did not, with the reason, for you to write by hand. All of it is in `import_report.md`,
in the project's folder, too. [Import your ActivitySim configs](https://cg.amarin.dev/stable/import-activitysim.html) says what becomes what, and how to check that the project chooses the same.

## The data

A project that you import, or make from one of yours, has no data yet. The **Run** tab names each file that is missing, and [**Get it**](ui-run.md#when-the-button-is-grey) downloads the ones that the project knows a source of.

## Several projects at once

Each project has an address of its own, so two can be open in two tabs of the browser. A run that you started goes on while you look at another project.

## Good to know

- **The list is a file on your computer**: `~/.config/choicegraph/recent.json`, or `%APPDATA%\choicegraph\recent.json` on Windows. No project holds it.
- **Open only projects that you trust.** A project may hold Python code, and the app runs it, as `choicegraph run` does.
- **[The no-install version](https://cg.amarin.dev/stable/in-your-browser.html)** shows one of nine examples, and not this page.

## In a terminal

[`choicegraph new`](https://cg.amarin.dev/stable/cli.html#new) and [`choicegraph import activitysim`](https://cg.amarin.dev/stable/import-activitysim.html) do the same.
