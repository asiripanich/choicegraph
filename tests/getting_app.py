"""Asking the browser app for a project's files, and waiting until they are there (test_ui_getting.py, test_fetch.py)."""

import json
import time


def ask(app, route="get", **query):
    return json.loads(app.to_question(route, query)[1])


def send(app, route="get", **body):
    return json.loads(app.to_order(route, body)[1])


def begin(app):
    (one,) = ask(app, "project")["to_get"]
    assert one["get"] == {"name": "the zones", "whose": "project.yaml"}
    return send(app, name=one["get"]["name"], command=one["command"])


def until(app, done):
    for _ in range(300):
        if done(now := ask(app)):
            return now
        time.sleep(0.05)
    raise AssertionError(now)


def ended(app):
    return until(app, lambda now: now["status"] != "running")
