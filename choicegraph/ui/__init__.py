"""`choicegraph ui`: a local browser app over a project's files.

The app has no state of its own. What it shows is read from the project's files (`workspace.py`), and every
change it makes is an edit of those files, shown as the lines it writes. The command line stays: the app
is a face on it, and nothing can be done only in the app.

    server.py     the HTTP server on 127.0.0.1: a token on every request, JSON in and out, the static files
    workspace.py  what the screens show: the run order, a step, its model, whether it fits
    model.py      a model spec read for the editor: its terms with their lines and tokens, its coefficient rows
    edits.py      the edits to a spec's terms and a CSV's rows, the copy of a starter's file, undo
    step_edits.py a step's settings and place: a line of steps: in project.yaml, or its own package.yaml in place
    runner.py     starting, watching and stopping `choicegraph run` from the app (progress.jsonl, run.json)
    results.py    one saved run (steps, summaries, what is stale), or two side by side as `choicegraph compare`
    static/       the page: plain ES modules and vendored Preact + htm, no build step
"""
