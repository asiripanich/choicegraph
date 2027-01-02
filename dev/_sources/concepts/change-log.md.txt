# The change log

**Every change of a project's settings is one entry in its folder `history/`: when, who, what, and the value before.** You do nothing for it. The log begins the first time
you open the project in [the app](../ui.md) or run it.

Somebody changed the seed in the app, and this line was added:

```json
{"id": "d2ff83af10", "after": "498433cb52", 
 "at": "2027-01-09T03:47:05Z", "by": "Ana", "how": "app",
 "changes": [{"of": "project", "name": "seed", "was": "0", "now": "7"}],
 "files": {"project.yaml": [{"line": 4, "was": ["seed: 0"], "now": ["seed: 7"]}]}}
```

| Part | Says |
| --- | --- |
| `at` | the time, in UTC |
| `by` | the name that is set in Git (`git config user.name`), else the computer's user |
| `how` | `app`, `by hand`, `calibration accepted`, `estimation accepted`, `AI chat`, `went back`, and so on |
| `changes` | what changed, by name. A long entry names the first 50, and `more` counts the others |
| `files` | the lines that differ, comments and all |

To see it and to go back, open [Project › Change log](../ui-project.md#change-log) in the app.

**New defaults are an entry too**, with `how: new defaults`. It changes no file. The app's list of changes [starts again from it](../ui-changes.md#new-defaults), for everyone who has
the project.

## What is in it

| Logged | Not logged |
| --- | --- |
| `project.yaml`, `constants.yaml` and the other settings files | `local.yaml`, which is for your computer alone |
| the models, their coefficients and your own Python code | the inputs, the skims and the runs |
| scenarios, studies, calibrations and estimations | the scenario in which a calibration or an estimation keeps what it found. Accepting it is logged |

**A change outside the app is logged too.** The files are compared with the log when the app is open, before each of its edits, and as a run starts. What differs is one entry,
`by hand`.

**A run says which settings it had.** `change_log` in its [`run.json`](../run-output.md) is the last entry as the run began.

The log stays small: 1,000 changes of one value each are about 0.4 MB. Of a file over 1 MB it keeps only a fingerprint, so it can say that the file changed but not how.

## With Git

**Put `history/` in Git with the rest of the project.** Each person has a file of their own for each month, so two people don't write the same one. When Git has
brought their work together, the next look at the files adds one entry that follows both:

![Ana and Ben change the project side by side, and one entry, joined, follows both](change-log-join.svg)

If both changed the same value, Git asks which one stays, as always. The entry `joined` then names it.

If you worked on two branches yourself, both have lines in your one file, and Git keeps them all. Only a merge on GitHub's website may ask: keep the lines of both sides.

## What it is not

The log is a text file, so it can be altered by hand. Where nobody may be able to, keep the project in Git, on a server that protects its history.
