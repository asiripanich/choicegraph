<!-- Copied from docs/ui-start.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Open or make a project in the app

**`choicegraph ui`, in a folder that holds no project, opens on a page that lists your projects and makes new ones: from a starter, from a project of yours,
or from ActivitySim's configs.** With this page, the only command to type is the one that starts [the app](ui.md).


![The first page of the app: at the left the projects opened on this computer, at the right a new project from the MTC starter, and one from ActivitySim's configs](https://cg.amarin.dev/stable/_images/ui-start.png)

From a project that is open, **Projects**, beside its name at the top, leads here.

| You want to | Do this |
|---|---|
| go on with a project | click it in the list |
| open one that is not listed | press **Another folder…**, go to its folder, then **Open this project** |
| start a new region | [make one from a starter](#a-new-project) |
| bring a model from ActivitySim | [import its configs](#from-activitysim) |

The list holds the last 12 projects that you opened on this computer. The × takes one off the list, and its folder stays as it is.

## A new project

Pick **MTC**, **SANDAG** or **A project of mine** to start from. Give it a name, and the folder that it goes in.

| It holds | Good for |
|---|---|
| **Only what you change** | most projects. The rest is read from the starter each time, with its later fixes |
| **A copy of every file** | a model of your own that no update should touch |

**Make it** opens the new project on the Run tab, which says what data it still needs ([your data files](ui-project.md)).

## From ActivitySim

Name the **configs folder**, the one that holds `settings.yaml`. If your `activitysim run` has several `-c` folders, add the others in the same order. Then give the project
a name, and press **Import it**. ActivitySim itself is not needed, and your configs stay as they are.

![After an import: 31 steps, and all 4,046 rows came over](https://cg.amarin.dev/stable/_images/ui-start-import.png)

The page says how many rows of the specs came over. It names each row and model that did not, with the reason, for you to write by hand. All of it is in `import_report.md`,
in the project's folder, too. [Import your ActivitySim configs](https://cg.amarin.dev/stable/import-activitysim.html) says what becomes what, and how to check that the project chooses the same.

## The data

A new project has no data yet. The **Run** tab names each file that is missing, and [**Get it**](ui-run.md#when-the-button-is-grey) downloads the ones that the project knows a source of.

## Several projects at once

Each project has an address of its own, so two can be open in two tabs of the browser. A run that you started goes on while you look at another project.

## Good to know

- **The list is a file on your computer**: `~/.config/choicegraph/recent.json`, or `%APPDATA%\choicegraph\recent.json` on Windows. No project holds it.
- **Open only projects that you trust.** A project may hold Python code, and the app runs it, as `choicegraph run` does.
- **The app [in your browser](https://cg.amarin.dev/stable/in-your-browser.html)** shows one of eight examples, and not this page.

## In a terminal

[`choicegraph new`](https://cg.amarin.dev/stable/cli.html#new) and [`choicegraph import activitysim`](https://cg.amarin.dev/stable/import-activitysim.html) do the same.
