"""The browser app inside a tab, with no server (scripts/ui_tab), in a real browser: Python starts there, a run is started, watched and
stopped, and its choices are those of a run outside. Python comes from Pyodide's address on the web, or from the folder that the
variable PYODIDE names. What needs no browser is in tests/test_ui_tab.py."""

import os
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import day_project

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ui_tab"))
import build  # found on the path set above

pytestmark = pytest.mark.browser

SECONDS = 1000  # Playwright counts in milliseconds
SAME = """async (run) => {
  const said = await (await fetch(`/api/dashboard?base=base&runs=${run}&filters=${encodeURIComponent("{}")}`)).json();
  if (!said.panels) return [0, said];
  const rows = said.panels.flatMap((p) => p.alternatives.map((a) => [p.name, a.label, a.values[""] ?? 0, a.values[run] ?? 0]));
  return [rows.length, rows.filter(([, , was, now]) => Math.abs(was - now) > 1e-9)];
}"""


class Quiet(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript"}

    def log_message(self, format, *args) -> None:
        pass


@pytest.fixture
def opened(browser, tmp_path):
    """Gives a function that opens a project's page and waits for Python. The test fails if the page had an error."""
    site = tmp_path / "site"
    site.mkdir()
    pyodide = build.PYODIDE
    if own := os.environ.get("PYODIDE"):
        (site / "pyodide").symlink_to(Path(own).resolve())
        pyodide = "../pyodide/"
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    window = browser.new_context(viewport={"width": 1440, "height": 900})
    page = window.new_page()
    page.set_default_timeout(20 * SECONDS)
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(f"error: {e}"))
    page.on("console", lambda m: wrong.append(f"console: {m.text}") if m.type == "error" else None)

    def go(project: Path):
        build.build(site / "app", project, pyodide)
        page.goto(f"http://127.0.0.1:{server.server_port}/app/index.html")
        page.wait_for_selector(".in-tab:has-text('Everything runs in this tab'), .in-tab.wrong", timeout=120 * SECONDS)
        assert "Everything runs in this tab" in page.inner_text(".in-tab")
        page.wait_for_selector(".app")
        return page

    yield go
    print(page.url, page.inner_text("body"), sep="\n")  # pytest shows it when the test failed
    window.close()
    server.shutdown()
    server.server_close()
    assert wrong == []


def start(page) -> None:
    page.evaluate("location.hash = 'run'")
    page.click("text=Start the run")


def test_a_model_is_run_changed_and_stopped_inside_the_tab(opened, tmp_path):
    project = day_project.make(tmp_path / "project")
    day_project.run(project)
    page = opened(project)
    start(page)
    page.wait_for_selector("text=/runs.run-2/ >> visible=true")
    page.wait_for_selector("text=Saved runs >> xpath=.. >> text=/run-2\\s*finished/", timeout=90 * SECONDS)
    rows, other = page.evaluate(SAME, "run-2")
    assert (rows > 10, other) == (True, [])

    page.evaluate(
        "location.hash = 'households'"
    )  # a map, a day and the choices behind it, worked out from the saved run
    page.wait_for_selector("text=Play the day")

    page.evaluate("location.hash = 'travel.trip_mode_choice'")
    page.wait_for_selector("main h1:text-is('trip_mode_choice')")  # until it is read, the step before is still there
    cell = page.locator(".sheet input.num").first
    cell.fill("-3")
    cell.press("Enter")
    page.wait_for_selector("text=/1 change/")
    start(page)
    page.click("text=Stop runs/run-3")  # while its Python begins
    page.wait_for_selector("text=/runs.run-3\\s*stopped/")
    start(page)
    page.wait_for_selector("text=Saved runs >> xpath=.. >> text=/run-3\\s*finished/", timeout=90 * SECONDS)
    assert page.evaluate(SAME, "run-3")[1]  # it chose otherwise


def test_the_page_of_the_docs_runs_the_whole_starter(opened, tmp_path, request):
    if request.config.getoption("--browser") not in ("chrome", "chromium"):
        pytest.skip("one browser is enough for the 45 steps of the starter")
    project = tmp_path / "myregion"
    build.make_project(project, Path(own) if (own := os.environ.get("MTC_INPUTS")) else None)
    build.run(project)
    page = opened(project)
    start(page)
    page.wait_for_selector("text=Saved runs >> xpath=.. >> text=/run-2\\s*(finished|failed)/", timeout=180 * SECONDS)
    rows, other = page.evaluate(SAME, "run-2")
    assert (rows > 100, other) == (True, [])
