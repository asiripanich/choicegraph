"""A problem check found: its text, and what it is about.

    for p in choicegraph.core.check.graph.describe("my_project").problems:
        print(p)                    # packages/activitysim/package.yaml:12: activitysim.steps[3]: ...
        p.step, p.file, p.line      # "s:activitysim:3", "packages/activitysim/package.yaml", 12

A Problem is a string, the one `choicegraph check` prints. A tool that wants a step's problems, or where to open the
editor, reads the fields (or `SystemGraph.problems_of(step)`), and never searches the text.
"""

from __future__ import annotations

import re
from typing import Any

_LOCATED = re.compile(r"(\S+\.(?:ya?ml|csv|py))(?::(\d+))?: ")


class Problem(str):
    """The text of a problem, with the `step` it is about (the id of its node in the graph) and the `file` (as the
    text shows it) and `line` to mend it in; each None where it is not known."""

    step: str | None
    file: str | None
    line: int | None

    def __new__(cls, text: str, step: str | None = None, file: str | None = None, line: int | None = None) -> Problem:
        self = super().__new__(cls, text)
        self.step, self.file, self.line = step, file, line
        return self

    def of(self, text: str | None = None, **known: Any) -> Problem:
        """The same problem with another text, or with more known of it."""
        return Problem(str(self) if text is None else text, **{**vars(self), **known})

    def located(self, at: str = "") -> Problem:
        """With the file and line to mend it in at the front, where editors and terminals look for them: those its
        text names, such as a model spec's, else `at`, the place of its step (package.yaml:12)."""
        text = str(self)
        if at and not _LOCATED.search(text):
            text = f"{at}: {text}"
        m = _LOCATED.search(text)
        if m is None:
            return self
        return self.of(
            f"{m.group(0)}{text[: m.start()]}{text[m.end() :]}",
            file=m.group(1),
            line=int(m.group(2)) if m.group(2) else None,
        )
