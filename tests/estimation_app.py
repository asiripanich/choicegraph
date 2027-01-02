"""The estimations of `choicegraph ui`, asked and told as the page does."""

import json
import shutil
import sys
from pathlib import Path

import pytest

from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ui_tab"))
import app_in_tab  # found on the path set above


class App:
    """The app's answers, as the page gets them."""

    def __init__(self, root):
        self.root, self.answers = root, Answers(Workspace(root))

    def ask(self, route, **query):
        said = {k: v if isinstance(v, str) else json.dumps(v) for k, v in query.items()}
        return self._read(self.answers.to_question(f"estimation/{route}", said))

    def do(self, op, name="modes", **body):
        return self._read(self.answers.to_order("estimation", {"op": op, "name": name, **body}))

    def send(self, route, **body):
        return self._read(self.answers.to_order(route, body))

    @staticmethod
    def _read(answer):
        status, text = answer
        json.loads(text, parse_constant=pytest.fail)  # no NaN, which a browser can't read
        said = json.loads(text)
        return said if status == 200 else said["error"]


class Tab(App):
    """The app inside a browser tab, and the workers that do its runs and fits. Each begins with the project and its survey as the
    page came with them, but for the saved runs."""

    def __init__(self, root, worker, monkeypatch):
        self.first, self.worker, self.asked = worker / "first", worker / "now" / root.name, []
        shutil.copytree(root.parent, self.first, ignore=shutil.ignore_patterns(worker.name, "runs"))
        self.app = app_in_tab.App(str(root), lambda **more: self.asked.append(more))
        self.root, self.answers = root, self.app.answers
        for name in ("stdout", "stderr"):
            monkeypatch.setattr(sys, name, getattr(sys, name))  # which a command changes, as it does the folder
        monkeypatch.chdir(root)

    def work(self):
        """Do what the app asked for last, as the page has the worker do it."""
        order, here = self.asked[-1], str(self.app.runner.root)
        shutil.rmtree(self.worker.parent, ignore_errors=True)
        shutil.copytree(self.first, self.worker.parent)
        argv = [a.replace(here, str(self.worker)) for a in order["argv"]]
        heard = lambda **said: self.app.runner.heard(order["run"], said)
        app_in_tab.run(str(self.worker), argv, order["gone"], heard, order["files"])
