"""The estimations of `choicegraph ui`, asked and told as the page does."""

import json

import pytest

from choicegraph.ui.answers import Answers
from choicegraph.ui.workspace import Workspace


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
