"""The app, opened from a chat: the one that runs on the project, or one that runs inside `choicegraph mcp`."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from urllib.parse import quote, urlencode

from ..errors import SpecError
from ..machine import interrupt
from ..ui import open_apps
from ..ui.open_tabs import GOES_IN
from ..ui.project_view import Workspace
from ..ui.server import App
from .at_work import Teller

BY_HAND = "The person can type `choicegraph ui .` in the project's folder."
CHECKS_IN = 60.0  # seconds that the app has to check an edit: of a large project on a slow disk it reads every spec
OPENS_IN = 30.0  # seconds that the computer has to open its browser
# In a process of its own, as a browser may write to standard output, which here belongs to the protocol. The address holds the
# app's token, so it goes in over standard input: the arguments of a process can be read by all who use the computer.
OPEN = "import sys, webbrowser; sys.exit(not webbrowser.open(sys.stdin.read()))"


class Opened:
    """The app of one project. It is started when it is first asked for, and ends with the command."""

    def __init__(self, workspace: Workspace) -> None:
        self.root, self.flow = workspace.root, workspace.flow
        self._lock = threading.Lock()
        self._app: App | None = None
        self._serves: threading.Thread | None = None
        self._teller = Teller(self._tell)

    def address(self) -> tuple[str, bool]:
        """Its address, and whether it is one that runs in here, which ends with the AI assistant."""
        with self._lock:
            if self._app is None:
                if there := open_apps.find(self.root, self.flow):
                    return there.url, False
                # a project read for itself, so that stop_run knows the runs of the chat from those that a person starts in the app
                project = Workspace(self.root, flow=self.flow)
                try:
                    self._app = App(project)
                except OSError as exc:  # such as an AI assistant that lets what it starts open no port
                    raise SpecError(
                        f"the app can't start from here, as no port of this computer can be opened ({exc.strerror}). {BY_HAND}"
                    ) from None
                self._serves = threading.Thread(
                    target=self._serve, args=(self._app,), name="choicegraph-ui", daemon=True
                )
                self._serves.start()
            return self._app.url, True

    def front(self) -> dict | None:
        """The page that the person has open (ui/open_tabs.py); None where no app of the project runs, or none of its tabs is open."""
        there = open_apps.find(self.root, self.flow)
        page = there.ask("there") if there else {}
        return page if page.get("open") else None

    def move(self, place: str) -> str:
        """Take the open tab to a place: "" once it is there, loading while it is not drawn yet, else why not, as
        open_tabs.OpenTabs.go says it."""
        return self._order({"place": place})[0]

    def point(self, at: str, note: str) -> tuple[str, list[dict]]:
        """Put rings around things on the open page, with a semicolon between their names, and a note beside them: why not, and for each {name,
        out, near}, as ui/static/chat-pointer.js says them."""
        why, said = self._order({"point": at, "note": note})
        return why, json.loads(said) if said else []

    def zoom(self, place: str) -> tuple[str, str]:
        """Take the map on the open page to a place, or to all, in or out (ui/static/map-places.js): why not, and the names."""
        return self._order({"zoom": place})

    def press(self, what: str) -> tuple[str, str]:
        """Press a button that only changes what is shown (ui/static/chat-view.js): why not, and its name."""
        return self._order({"press": what})

    def note(self, question: str, text: str, figure: dict | None = None) -> str:
        """Show a note of the AI in a corner of the open app, with a chart (note_figure.py) or none: "" once it is there, else why not."""
        return self._order({"note": text, "question": question, "figure": figure})[0]

    def at_work(self, word: str, **more: object) -> None:
        """Say what the AI does now, for the mascot of the app. It does not wait for the app."""
        self._teller.say(word, **more)

    def _tell(self, order: dict[str, object]) -> None:
        if there := open_apps.find(self.root, self.flow):
            there.ask("at_work", order)

    def propose(self, edit: dict[str, object]) -> dict:
        """Put an edit of a model on its page of the app, where the person decides (ui/proposed_edits.py): the proposal, or `refused`."""
        there = open_apps.find(self.root, self.flow)
        if there is None:
            raise SpecError(f"the app does not run. {BY_HAND}")
        return there.ask("propose", edit, within=CHECKS_IN)

    def proposal(self) -> dict:
        """The edit that was proposed last, and how it stands; {} where there is none, or no app runs."""
        there = open_apps.find(self.root, self.flow)
        try:
            said = there.ask("proposal", within=CHECKS_IN) if there else {}
        except SpecError:  # an app of another version
            return {}
        return said if said.get("number") else {}

    def _order(self, order: dict[str, object]) -> tuple[str, str]:
        there = open_apps.find(self.root, self.flow)
        if there is None:
            return "none", ""
        said = there.ask("go", order, within=GOES_IN + open_apps.ANSWERS_IN)
        return str(said.get("why") or ""), str(said.get("name") or "")

    @staticmethod
    def _serve(app: App) -> None:
        with open_apps.noted(app):
            app.serve_forever()

    def close(self) -> None:
        with self._lock:
            if self._app is not None and self._serves is not None:
                self._app.shutdown()
                self._serves.join()
                self._app.server_close()
            self._app = self._serves = None


def results_page(run: str, base: str) -> str:
    """The Results screen with a run beside its base (ui/static/compare-state.js); a run that is its own base stands alone."""
    return "#results?" + urlencode({"base": base, **({"runs": run} if run != base else {})})


def run_page(run: str) -> str:
    """The Run screen with the times of one run (ui/static/app.js)."""
    return f"#run?of={quote(run)}"


def in_browser(url: str) -> bool:
    """Open an address in the person's browser; whether there is one."""
    asked = [sys.executable, "-I", "-c", OPEN]
    quiet = subprocess.DEVNULL
    try:
        return not subprocess.run(
            asked, input=url, text=True, stdout=quiet, stderr=quiet, timeout=OPENS_IN, **interrupt.apart()
        ).returncode
    except (OSError, subprocess.TimeoutExpired):
        return False
