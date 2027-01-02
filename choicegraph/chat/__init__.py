"""`choicegraph mcp`: the open projects, or one, for an AI chat on the same computer, over the Model Context Protocol.

An AI assistant (the Claude desktop app, Claude Code, an editor) starts the command and talks to it over its standard input and
output, so there is no address, no key and no sign-in. `choicegraph ui --mcp` gives the same tools at an address of this computer, for
as long as the app runs. An assistant gets a few tools, and each answers with a short text:

    connect.py   what the command does when it starts: it serves the tools, or tells a person how to connect an AI assistant
    serve_address.py  the tools at an address of this computer, which the app starts and stops
    open_projects.py  every project that is open in the app, behind one connection: which of them a question is about
    claude_desktop.py the settings file of the Claude desktop app: the entry of choicegraph, put in or taken out
    who_asked.py      which assistants came and when, for the page Connect to AI of the app
    server.py    the tools as the protocol wants them (the only module that needs choicegraph[mcp])
    answers.py      what is behind the tools, one method each, and what they share: the project as the app reads it
    project_summary.py     what a scenario can change, the scenarios and runs that are there, the coefficients of a model
    new_scenario.py    a new scenario from a list of changes, checked before it is written
    results.py   the totals and shares of a run, beside another, as sentences and as what the chart draws
    privacy_limits.py    what no answer has, and how one says so
    shared_surveys.py   which surveys are shared record by record
    calibrate_and_estimate.py      a calibration or an estimation that the person has set up: starting it, how far it is, and what it found
    network.py   what the roads or the transit lines carry, as sentences and as the map in the chat has it
    open_app.py       the app, opened from the chat on the results of a run
    maps.py      which of the app's maps it opens on, from what a person asks for: a road, a line, a table
    chart.html   the chart that a chat app shows with results: it holds all that it needs, and asks nothing of the network
    map.html     the map that it shows with network_map. map_page.py puts the parts of the app into it that draw a map

What an answer holds, and what it never does. It holds names, settings and totals. It never holds a household, a person or a zone,
a row of a survey that the person does not share (shared_surveys.py), a count so small that it tells of a handful of people, a path on this computer or the project's name (privacy_limits.py). The tools write new files of
scenarios/ and new runs, and never change a model, a setting or a file that is there. Runs with several seeds, which run_scenario
makes when asked, have folders of their own (NAME_seeds), so that a run with one seed stays. The one that
opens the app never tells its address: it holds the token that lets a page change the project.
"""
