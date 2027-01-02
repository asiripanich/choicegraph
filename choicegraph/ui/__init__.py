"""`choicegraph ui`: the app, a local server and its page over a project's files.

The app has no state of its own. What it shows is read from the project's files (`project_view.py`), and every
change it makes is an edit of those files, shown as the lines it writes. The command line stays: the app
is a face on it, and nothing can be done only in the app.

    server.py     the HTTP server on 127.0.0.1: a token on every request, the static files
    open_apps.py    the apps that run now, so that an AI chat opens the one that is there
    answers.py    what it answers the page, in JSON: the routes, one method for a question and one for an order
    project_view.py  what the screens show: the run order, a step, its model, whether it fits
    spec_reader.py      a model spec read for the page: its terms with their lines and tokens, its coefficient rows
    spec_parts.py      the rest of a spec (attributes, availability, nests, prepared columns), and what a name in it is
    formula_names.py every name that a formula can read, for the list that opens while one is written, and how each shows in it
    model_table.py      the model as one table: its columns, its rows, and which number stands in each cell
    schedule_hours.py      which hours a term of a schedule holds for
    step_description.py       a step's sentence, what it reads and writes, its settings
    plain_names.py      plain words for names: words.yaml of an extension, else made from the name
    spec_edits.py      the edits to a spec's terms and a CSV's rows, the copy of a starter's file, what the app wrote
    formula_edits.py   the edits to the rest of a spec: its formulas, its options and the groups of them, its nests, and what a household gains
    model_numbers.py    which file a changed number goes to: where it stands, or a row of its own over a starter's
    project_coefficients.py      the numbers that coefficients: of project.yaml gives, as values and in CSVs of changed rows, and writing them
    step_edits.py a step's settings and place: a line of steps: in project.yaml, or its own package.yaml in place
    loop_settings.py      what a loop is told: its most passes, the share of demand it stops under, the skims it keeps, in run: of project.yaml
    add_step.py   a step that the project does not run yet, put in the run: a ready one, a copy, or a new one
    arrange.py    the order of the run, what its loops repeat, and its flows: run: of project.yaml
    list_entries.py    an entry put into a list of a settings file, or taken out, every other line as it is
    settings.py   the settings files of a project: one key set, or a whole file, and a setting as a row of the page
    settings_pages.py      the pages of settings, each a few groups of rows: Constants and options, Choice simulation, Run size and speed, Saved outputs
    connect_to_ai.py  the page that connects an AI assistant to the project, and the address that the app serves one at
    tables.py     the tables and what each column holds, entities.yaml: rows of the page, and one edit over the starter's
    data_page.py  the page of the data: the file of each table, the skims, the maps, and what is missing
    match_columns.py   which column of a file is which column of its table, the likely ones, and how an entry of inputs: says it
    scenario_sheet.py  every scenario side by side: what each changes, a cell of it, and making, copying and renaming one
    scenario_numbers.py  a coefficient with several numbers as one row of it: one value for all of them, or each its own
    scenario_files.py  what the files that they read hold, and the folders of a year that a scenario can be made from
    scenario_merge.py  what a deleted one changes, written into those that started from it, so that their numbers stay
    scenario_runs.py   which of their saved runs an edit has put out of date
    promote_in_app.py       making a scenario the project: what the page asks, the press, and one Undo
    promote.py         the tree turned, a step at a time down to the scenario, for the page and for `choicegraph promote`
    swap_with_project.py         the project and a scenario that starts from it with their values exchanged, in the lines of their files
    swap_coefficients.py    the same for rows of coefficients: which are written, and which come out
    numbers_read.py    what every scenario reads, to compare before and after, and the rows that make up a difference
    promote_runs.py    the saved runs that go along, under their new names and up to date
    open_folder.py      the folder of the project, opened in Finder or what the computer has for it, or its path to copy
    scenario_as_project.py     a scenario saved as a project of its own, with the input files or without
    removed_steps.py   the steps that were taken out of an owned package.yaml, by the app's own note, and how each goes back
    files.py      files as they are written: line ends, marks, and lines that others changed since
    file_changes.py    what differs between two versions of a file, one number or entry at a time, and taking it back
    settings_changed.py  what differs in the settings files, one key at a time, and taking it back
    change_history.py    what the project changes in each step and setting: undo one, revert a model, a page or all, bring it back
    find.py       a search for the value at which a result is what a person wants: its form, its runs, keeping the answer
    commands.py   the commands that the Run form stands for, and what they would make: the project, scenarios, studies
    run_queue.py     starting, watching and stopping them, one after the other (progress.jsonl, run.json)
    one_run_results.py    one saved run: its steps, its summaries, what is stale
    calibration_results.py  the report of a calibration: its target rows, what moved each, and what it changed
    calibration_list.py the calibrations the project can run, and what each would do
    calibration_setup.py  setting one up: the model's own shares beside the targets, which numbers may move, what a goal needs
    calibration_edit.py   every edit of a calibration's files, and accepting what one found
    estimation_setup.py   setting one up: the surveys beside the project, the models a survey can tell of, what a fit found
    estimation_edit.py    every edit of an estimation's file, and accepting what one found
    specifications.py     the specifications of an estimation: the list, two beside each other, and writing one to the project
    specification_terms.py  the terms of one, on a page like that of a step
    without_commands.py    a message that names a command to type, as the app says it: what the button of the page starts
    background_command.py              starting, watching and stopping a command that is no run: an estimation, a comparison, a data check
    run_estimation.py         `choicegraph estimate` from the app
    compare_activitysim.py            `choicegraph compare activitysim` from the app, and what the last one found
    data_check.py           `choicegraph check --data` from the app, and what it found
    summary_edit.py       what the page of a summary asks, its table while you choose, and every edit of it
    study_cells.py        a study as a column of the Scenarios sheet: the text of a range, and what typing it writes
    run_study.py           a study on the Run screen: what it would run, and how far it is
    settings_folders.py  what the edits of a calibration and of an estimation share: a folder of the project's own, copied when it is inherited
    target_rows.py  the CSV of a target, with a row changed, added or taken out
    list_entries.py    an entry of a list or a block in a YAML file, put in or taken out, with the comments around it kept
    compare_results.py  runs beside a base under filters: the numbers of core.compare_results, and the segments it saves
    households.py one household of a run: its people's day and every choice behind it, in plain words (core.explain)
    network.py    what the roads and the transit lines carry, on the map of the zones
    static/       the page: plain ES modules and vendored Preact + htm, no build step
"""
