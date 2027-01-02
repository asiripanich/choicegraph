# What a new feature updates

Read this when your change adds or changes something a user does, reads or types, and before release work.

## Changelog, guides, Help and the features table

A change that a user can see goes in a file of its own, `changes/<short-name>.md`, and in its guide. Never write in `CHANGELOG.md`: a release joins the files (`changes/README.md` shows one, `tests/test_changes.py` holds them to it). A main feature also gets `docs/whats-new/next-<short-name>.md`, one `##` section: what it lets a user do, its video (`{clips} NAME`, from `docs/_videos.py`)
and how to try it. The docs build stops when a video of that table is on none of these pages.

What the Help panel of the app says is in `docs/_help.yaml`: a new screen gets its topics there, and so does a new thing to do: a test asks for a topic for each video about the app. `python scripts/update_help.py` writes them for the app, also after a change of `docs/_videos.py` (`tests/test_help.py`).

`docs/features.md` says what Python, the command line, the app and the AI chat can each do: something new that a user can do gets a row there, or a mark in one.

A test fails for a command, a chat tool, a public Python name or a screen of the app that it lacks (`tests/test_features.py`).

A docs page shows at most 2,500 words outside code and folds (`tests/test_docs_length.py`): split it, and leave `(old-heading)=` where a section was, so that links to it still work.

## Figures and releases

A time or amount of memory on the README or a main page goes in `docs/_figures.yaml` too, with what it was measured on (`tests/test_figures.py`).

A release's description is `.github/release-notes/X.Y.Z.md`, in the layout of `TEMPLATE.md` there (`scripts/release_notes.py check`, held by `tests/test_release_notes.py`). `release-draft.yml` makes
the draft release by itself once the tests and the browser tests of `main` pass; the maintainer presses Publish. Never publish a release for them ([steps](../workflow.md#making-a-release)).

## Agent skills

Agent skills (`choicegraph/skills/<name>/SKILL.md`, in the wheel) are for the agents of people who use choicegraph, not for working on this repo. A change to what a user types
or reads updates the SKILL.md that speaks of it, in the same PR; a test fails for a command that no SKILL.md names. `reference/` holds
the docs pages they read, copied as plain Markdown: never edit it, change `docs/` and run `python scripts/update_skills.py`
(`tests/test_skills.py` fails while it is stale and checks that each spec example checks and each `choicegraph ...` a skill names exists). `.claude/skills/<name>` links to the
package copy, so this repo's agents use the same skills. A SKILL.md holds at most 20,000 bytes, as an agent may lose what comes after that: what every job needs comes first, and detail goes to `reference/`.
