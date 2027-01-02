"""`choicegraph ui` in a real browser: the page is opened, clicked and typed in as a person does, and the files, the runs
and the numbers on the screen are checked. The routes behind it have tests of their own (test_ui*.py). These run in
the browser of `--browser NAME` only (tests/conftest.py)."""

import base64
import json
import math
import re
import shutil
import struct
import sys
import threading
import zlib
from contextlib import contextmanager, suppress
from datetime import datetime
from functools import partial
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import numpy as np
import polars as pl
import pytest
import yaml

import calibration_city
import compared_project
import dashboard_city
import day_project
import filecity
import network_runs
import shadow_project
import toll_city
from activitysim_configs import make_configs
from choicegraph.chat import maps
from choicegraph.chat.answers import Chat
from choicegraph.chat.map_page import page as bundled
from choicegraph.cli import main
from choicegraph.core.calibration import calibrate
from choicegraph.core.check.draw_graph import to_html
from choicegraph.core.check.graph import describe
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.project import Project
from choicegraph.core.saved.runs import process
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.machine.files import insist
from choicegraph.ui import open_folder
from choicegraph.ui.network import Roads
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App
from citydata import copy_city, copy_loop
from projects import write_project
from surveydata import make_city, make_survey

pytestmark = pytest.mark.browser

TILES = "https://tiles.openfreemap.org/"  # what the quiet map asks for: a test answers it
OURS = ("http://127.0.0.1:", "file:", TILES)  # what a page may ask for
# a window whose reader picked None, so that a map has its zones alone
NO_MAP = """try { localStorage.getItem("choicegraph.ground") ?? localStorage.setItem("choicegraph.ground", '{"kind": "none"}'); } catch { }"""
SECONDS = 1000  # Playwright counts in milliseconds
PATIENCE = 30 * SECONDS  # how long a page may take: GitHub's Windows machines stand still for 10 s or more now and then
# what WebKit says of a question to our own server that a reload cuts off
CUT_OFF = re.compile(r"/127\.0\.0\.1:\d+/api/\S+ due to access control checks\.$")
CSV = "packages/travel/models/tour_mode.csv"
CHANGED = "coefficients/tour_mode.csv"


@pytest.fixture
def page(browser):
    """A new window. The test fails if the page had an error, or asked anything of another machine. Name it after the app,
    so that it closes first: an open page keeps asking a server that has gone."""
    from playwright.sync_api import Error as PlaywrightError

    window = browser.new_context(viewport={"width": 1440, "height": 900})
    window.add_init_script(NO_MAP)
    window.route(f"{TILES}**", lambda r: r.fulfill(body=b"", headers={"access-control-allow-origin": "*"}))
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    wrong: list[str] = []

    def heard(message) -> None:
        # with 409 the app says no, as to a run that it can't read: the page shows why, and the browser writes a line by itself
        if message.type == "error" and "status of 409" not in message.text:
            wrong.append(f"console: {message.text} {message.location}")

    went_wrong: list = []  # answers that say why the app itself failed, which the browser's own line does not
    page.on("response", lambda r: went_wrong.append(r) if r.status == 500 else None)
    page.on("pageerror", lambda e: None if CUT_OFF.search(str(e)) else wrong.append(f"error: {e}"))
    page.on("console", heard)
    page.on("request", lambda r: wrong.append(f"asked {r.url}") if not r.url.startswith(OURS) else None)
    yield page
    print(page.url, page.inner_text("body"), sep="\n")  # pytest shows it when the test failed
    for answer in went_wrong:
        with suppress(PlaywrightError):  # the browser may have let go of it
            wrong.append(f"{answer.url} said {answer.text()}")
    window.close()
    assert wrong == []


class Patient(type(Path())):
    """The path of a file that the app writes, for a test to read. Windows refuses a file in the instant in which another
    takes its place, so it is read again, as the app itself does. The app gets plain paths: what it can't read still fails."""

    def read_bytes(self):
        return insist(Path(self).read_bytes, self.parent)

    def read_text(self, *how, **named):
        return insist(lambda: Path(self).read_text(*how, **named), self.parent)


@pytest.fixture
def tmp_path(tmp_path):
    return Patient(tmp_path)


def folder_of(app) -> Path:
    """The folder of the project that the app has open."""
    return Patient(app.answers.workspace.root)


def served(project: Path):
    """The app of a project while a fixture is in use, as `choicegraph ui` serves it. In a folder without one: its first page."""
    project = Path(project)
    server = App(Workspace(project) if (project / "project.yaml").exists() else project, 0, token="t0ken")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def serve():
    """Serves the app of a project that the test makes itself. Name it before the page, so that the page closes before the app stops:
    an open page says each second where it is, and once more as it is left."""
    apps = []

    def start(project: Path) -> App:
        apps.append(served(project))
        return next(apps[-1])

    yield start
    for app in apps:
        next(app, None)


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    return dashboard_city.make(tmp_path_factory.mktemp("browser") / "city")


@pytest.fixture
def city(ran, tmp_path):
    """The test city with two runs: base, and short_walks, where walking is rare. Each test has its own copy, and
    a change log that begins as the app opens it."""
    return shutil.copytree(ran, tmp_path / "city", ignore=shutil.ignore_patterns("history"))


@pytest.fixture
def app(city):
    yield from served(city)


@pytest.fixture(scope="module")
def tolled(tmp_path_factory):
    """The test city as it is, and with a toll on what is driven."""
    root = toll_city.make(tmp_path_factory.mktemp("tolled") / "city")
    toll_city.run(root, "base")
    for name in ("toll", "retired", "both"):
        toll_city.run(root, name, name)
    yield from served(root)


@pytest.fixture(scope="module")
def future(tmp_path_factory):
    """The test city with the runs of a future year and of a policy in it (dashboard_city.years), with a study of both, and with a
    network that carries twice as much in 2050, and a fifth less of that under its policy."""
    root = dashboard_city.years(dashboard_city.make(tmp_path_factory.mktemp("future") / "city"))
    dashboard_city.drawn(root, draws=1, scenarios=["2050", "2050_walks"])
    for run, scale in {"base": 1, "2050": 2, "2050_walks": 1.6}.items():
        network_runs.assigned(root / "runs" / run, scale)
    network_runs.places(root)
    yield from served(root)


@pytest.fixture
def calibrated(tmp_path):
    """The test city with two calibrations run: modes meets its targets, tight does not."""
    yield from served(calibration_city.reported(tmp_path / "city"))


@pytest.fixture
def to_calibrate(tmp_path):
    """The test city with a calibration to run, and none run yet."""
    city = calibration_city.make(tmp_path / "city")
    (city / "local.yaml").write_text("options: {households: 600}\n")
    yield from served(city)


@pytest.fixture
def surveyed(tmp_path):
    """The test city, whose cost coefficient is not the one that the people of the survey beside it chose by."""
    city = make_city(tmp_path / "truth", 600)
    project = Project(ProjectDecl.load(city))
    project.run_package("travel")
    tours = project.view("tours").select("tour_id", "person", "purpose", "period", said="tour_mode")
    city = make_city(tmp_path / "city", 600)
    (city / CSV).write_text((city / CSV).read_text().replace("b_cost,,-0.35", "b_cost,,-0.15"))
    make_survey(tmp_path / "survey", project, tours, ", said")
    yield from served(city)


@pytest.fixture(scope="module")
def starter(tmp_path_factory):
    """A project that extends the MTC starter, as `choicegraph new --extends` makes: every kind of model page is in it."""
    folder = tmp_path_factory.mktemp("starter")
    (folder / "project.yaml").write_text("name: kid\nextends: activitysim/mtc\n", encoding="utf-8")
    yield from served(folder)


def go(page, app, place: str = "models") -> None:
    page.goto(f"http://127.0.0.1:{app.port}/?token={app.token}#{place}")


def words(page, selector: str) -> str:
    return " ".join(page.locator(selector).first.inner_text().split())


def revert_all(page):
    page.get_by_role("button", name="Revert all…").click()
    page.get_by_role("button", name=re.compile(r"^Revert (it|all \d+)$")).click()


def sees(page, text: str, within: str = "body") -> None:
    """Wait until the text is on the screen."""
    page.locator(within).get_by_text(text).first.wait_for()


def shown_alone(page, part) -> str:
    """Open a chart or a map large, close it with Esc, and save it as a picture of at least its own size; the words of the picture."""
    part.locator(".visual-tools").first.wait_for()
    large, save = part.locator(".visual-tools button").element_handles()[:2]
    large.click()
    page.locator("[data-large]").wait_for()
    assert large.evaluate("(e) => !!e.closest('[data-large]')")
    page.keyboard.press("Escape")
    page.locator("[data-large]").wait_for(state="detached")
    assert large.evaluate("(e) => e === document.activeElement")
    with page.expect_download() as saved:
        save.click()
    picture = Path(saved.value.path()).read_bytes()
    assert saved.value.suggested_filename.endswith(".png") and picture[:8] == b"\x89PNG\r\n\x1a\n"
    wide, high = struct.unpack(">II", picture[16:24])
    own = large.evaluate("(e) => { const c = e.closest('[data-visual]'); return [c.offsetWidth, c.offsetHeight]; }")
    assert wide >= 2 * own[0] and high >= 1.5 * own[1]  # a picture has no buttons, so it can be a little lower
    return large.evaluate("""async (e) => {
        const { drawn } = await import("/static/visual-picture.js");
        const svg = new DOMParser().parseFromString(drawn(e.closest("[data-visual]")).svg, "image/svg+xml");
        return svg.documentElement.textContent.replace(/\\u200b/g, "").replace(/\\s+/g, " ");
    }""")


def pick(page, name: str, of: str = "Whole run") -> None:
    """Click a row of the list on the left of Results, which a phone has folded away; of: its part."""
    page.locator(".cwhole").wait_for(state="attached")
    if (fold := page.get_by_role("button", name="Runs and choice models")).is_visible():
        fold.click()
    page.get_by_role("navigation", name=of).get_by_role("button", name=re.compile(rf"\b{name}\b")).click()


def tabs(page) -> list[str]:
    """How the choice model that is picked in Results can be looked at."""
    page.locator(".rlooks").wait_for()
    return page.locator(".rlooks button").all_inner_texts()


def once(page, value, holds=bool):
    """What `value()` gives as soon as it holds: for what no locator can wait for, as what is drawn on a canvas or stands in
    a file. Windows opens no file at the moment that the app replaces it."""
    got = None
    for _ in range(PATIENCE // 100):
        with suppress(PermissionError):
            if holds(got := value()):
                return got
        page.wait_for_timeout(100)
    raise AssertionError(f"still {got}")


def test_every_screen_opens_and_the_address_keeps_the_place(app, page):
    go(page, app, "")  # the first page, when the address names none
    page.get_by_role("button", name="Start the run").wait_for()
    assert page.evaluate("location.hash") == "#run"
    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Models").click()
    sees(page, "No problems found", "header")
    assert words(page, "main h1") == "tour_mode"  # the first model, when the address names no step
    screens = page.get_by_role("navigation", name="Screens")
    screens.get_by_role("button", name="Run").click()
    page.get_by_role("button", name="Start the run").wait_for()
    screens.get_by_role("button", name="Results").click()
    page.get_by_role("heading", name="Who and what to count").wait_for()
    page.reload()
    page.get_by_role("heading", name="Who and what to count").wait_for()
    page.go_back()
    page.get_by_role("button", name="Start the run").wait_for()


def test_a_click_as_the_page_opens_is_not_lost(app, page):
    # the page picks its first model a moment after it has drawn the buttons: here half a second, as on a busy machine
    page.add_init_script("const ring = setTimeout; window.setTimeout = (fn, ms = 0) => ring(fn, ms + 500);")
    go(page, app)
    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Run").click()
    page.get_by_role("button", name="Start the run").wait_for()
    page.wait_for_timeout(700)
    assert page.evaluate("location.hash") == "#run"


def test_the_graph_shows_what_a_step_feeds_and_opens_it(app, page, city):
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="More about this step").click()
    page.get_by_role("button", name="Show in the graph").click()
    panel = page.get_by_role("region", name="What is picked")
    panel.get_by_role("heading", name="tour_mode", exact=True).wait_for()
    assert "accessibility" in panel.inner_text().split("It feeds")[1]
    panel.get_by_role("region", name="Its times").wait_for()  # when they come, they move what is under them
    panel.get_by_role("button", name="make tours").click()  # from one step to the next
    panel.get_by_role("heading", name="make_tours", exact=True).wait_for()
    page.go_back()
    panel.get_by_role("heading", name="tour_mode", exact=True).wait_for()
    # a way back at once, before the page has heard of the click
    link = panel.get_by_role("button", name="make tours")
    link.evaluate("link => { const was = location.hash; link.click(); location.hash = was; }")
    panel.get_by_role("heading", name="tour_mode", exact=True).wait_for()
    page.reload()
    panel.get_by_role("heading", name="tour_mode", exact=True).wait_for()
    find = page.get_by_label("Find a step or table")
    find.fill("tours")
    find.press("Enter")
    panel.get_by_role("heading", name="tours", exact=True).wait_for()
    # as Safari does: the change comes when the box is left, and must not take the click that leaves it
    find.evaluate("box => box.addEventListener('blur', () => box.dispatchEvent(new Event('change')))")
    assert "make tours" in panel.inner_text().split("Written by")[1].split("Only read by")[0]
    panel.get_by_role("button", name="make tours").click()
    panel.get_by_role("heading", name="make_tours", exact=True).wait_for()
    find.press("Enter")  # the same name once more
    panel.get_by_role("heading", name="tours", exact=True).wait_for()
    # a file changes: the drawing follows, and says which step has a problem
    spec = city / "packages/travel/models/tour_mode.yaml"
    spec.write_text(spec.read_text(encoding="utf-8").replace("transit_pass", "transit_past"), encoding="utf-8")
    page.get_by_role("button", name=re.compile("^tour mode,")).get_by_text("!").wait_for()
    page.get_by_role("button", name=re.compile("^tour mode,")).click()
    panel.get_by_role("button", name="Open the step").click()
    assert words(page, "main h1") == "tour_mode"


def test_the_exported_graph_page_opens_on_the_table_of_its_address(page, city, tmp_path):
    file = tmp_path / "graph.html"
    file.write_text(to_html(describe(city)), encoding="utf-8")
    page.goto(f"{file.as_uri()}#trace=tours.tour_mode")
    panel = page.get_by_role("region", name="What is picked")
    panel.get_by_role("heading", name="tours", exact=True).wait_for()
    assert page.get_by_role("button", name="Open the step").count() == 0  # there is no app to open it in
    page.get_by_role("button", name=re.compile("^tour mode,")).focus()
    page.keyboard.press("Enter")
    panel.get_by_role("heading", name="tour_mode", exact=True).wait_for()
    page.keyboard.press("Escape")
    panel.get_by_role("heading", name="The model").wait_for()


def test_the_tables_are_saved_as_a_page_that_needs_no_app(app, page, tmp_path):
    go(page, app, "project/tables/households")
    with page.expect_download() as got:
        page.get_by_role("button", name="Save as a page").click()
    assert got.value.suggested_filename == "city-tables.html"
    got.value.save_as(tmp_path / "city-tables.html")
    page.goto((tmp_path / "city-tables.html").as_uri())
    page.get_by_role("searchbox").fill("income")
    page.get_by_text("income", exact=True).first.wait_for()
    assert 0 < page.locator("tbody tr:visible").count() < page.locator("tbody tr").count()
    page.get_by_role("searchbox").fill("no such column")
    page.get_by_text("Nothing matches.").wait_for()


def test_the_graph_of_a_starter_lights_what_is_linked(starter, page):
    go(page, starter, "run")

    def lit(step: str) -> str:
        return page.locator(".g-cards").get_by_role("button", name=re.compile(f"^{step}(,|$)")).get_attribute("class")

    page.get_by_role("button", name=re.compile("^tour mode choice,")).click()
    assert ("g-in" in lit("auto ownership"), "g-out" in lit("trip mode choice"), "g-off" in lit("school location")) == (
        True,
    ) * 3
    page.get_by_role("button", name="All the way").click()
    assert "g-far-in" in lit("school location")  # through the steps between them
    page.get_by_role("group", name="Tables").get_by_role("button", name="households").click()
    page.get_by_role("region", name="What is picked").get_by_role("heading", name="households", exact=True).wait_for()
    assert ("g-in" in lit("auto ownership"), "g-off" in lit("tour mode choice")) == (True, True)


def test_a_scrollbar_that_comes_with_the_columns_of_the_graph_is_no_error(starter, page):
    """In a narrower graph the steps stand in fewer columns, which may be too high for it: the scrollbar then changes its width
    once more. The browser gives an error for a size that changes while it tells of one."""
    go(page, starter, "run")
    page.get_by_role("button", name=re.compile("^tour mode choice,")).wait_for()
    seen = page.evaluate("""async () => {
      const seen = [], graph = document.querySelector(".g-draw"), bar = document.createElement("style");
      const frames = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(done))));
      const sized = async (width, height) => { Object.assign(graph.style, { width: `${width}px`, height: `${height}px` }); await frames(); };
      addEventListener("error", (e) => seen.push(e.message));
      bar.textContent = ".g-draw::-webkit-scrollbar { width: 15px; }";  // one that takes room, also where they lie over the page
      document.head.append(bar);
      Object.assign(graph.style, { flex: "none", alignSelf: "flex-start" });
      await sized(955, 100);
      const high = graph.scrollHeight;  // of three columns
      for (const less of [10, 30, 50]) for (const width of [1395, 955, 1395]) await sized(width, high - less);
      return seen;
    }""")
    assert seen == []


def test_a_number_that_is_typed_is_in_the_file_until_it_is_undone(app, page, city):
    csv = city / CSV
    was = csv.read_bytes()
    go(page, app, "travel.tour_mode")
    cell = page.get_by_label(re.compile("^Constant, Shared ride"))
    assert cell.input_value() == "-1.5"
    cell.click()
    page.keyboard.type("-1.25")
    page.keyboard.press("Enter")
    sees(page, "1 number changed", ".savebar")
    assert csv.read_bytes() == was.replace(b"asc,low,,,-1.5,", b"asc,low,,,-1.25,") != was
    page.reload()
    assert cell.input_value() == "-1.25"
    page.get_by_role("button", name="Show changes").click()
    page.get_by_role("button", name=re.compile("^Undo ")).click()
    sees(page, "Everything is back as it was", ".savebar")
    assert csv.read_bytes() == was


def test_a_click_on_the_number_that_enter_opened_takes_the_whole_of_it(app, page):
    go(page, app, "travel.tour_mode")
    page.get_by_label(re.compile("^Constant, Shared ride")).click()
    page.keyboard.press("Enter")
    below = page.locator("input.num:focus")
    assert below.input_value() != "-1.5"
    below.click()
    page.keyboard.type("5")
    assert below.input_value() == "5"
    below.click()  # and now a click puts the caret in what is typed
    page.keyboard.type("1")
    assert sorted(below.input_value()) == ["1", "5"]
    page.keyboard.press("Escape")


@pytest.fixture
def changed(city, tmp_path):
    """A project that extends the test city, with one number changed as an accepted calibration leaves it."""
    root = tmp_path / "kid"
    (root / "coefficients").mkdir(parents=True)
    said = "name: kid\nextends: ../city\ncoefficients: {tour_mode: coefficients/tour_mode.csv}\n"
    (root / "project.yaml").write_text(said, encoding="utf-8")
    (root / CHANGED).write_text("name,index,value\nasc,low/shared_ride,-1.4\n", encoding="utf-8")
    yield from served(root)


def test_a_number_of_a_starter_is_changed_in_a_row_of_the_projects_own(changed, page, tmp_path):
    rows, theirs = tmp_path / "kid" / CHANGED, tmp_path / "city" / CSV
    starter = theirs.read_bytes()
    go(page, changed, "travel.tour_mode")
    sees(page, "a coefficient you change goes to coefficients/tour_mode.csv", ".where")
    for label, shown, typed in [("^Constant, Shared ride", "-1.4", "-1.25"), ("^B pass", "0.8", "1.1")]:
        cell = page.get_by_label(re.compile(label)).first
        assert cell.input_value() == shown
        cell.click()
        page.keyboard.type(typed)
        page.keyboard.press("Enter")
    sees(page, "2 numbers changed", ".savebar")
    assert rows.read_text(encoding="utf-8").split() == ["name,index,value", "asc,low/shared_ride,-1.25", "b_pass,,1.1"]
    assert sorted(p.name for p in (tmp_path / "kid").iterdir()) == ["coefficients", "history", "project.yaml"]
    revert_all(page)
    sees(page, "Everything is back as it was", ".savebar")  # the starter's own numbers, and not the accepted ones
    assert not rows.exists() and theirs.read_bytes() == starter
    page.get_by_role("button", name="Bring my changes back").click()
    sees(page, "2 numbers changed", ".savebar")
    assert rows.read_text(encoding="utf-8").split() == ["name,index,value", "asc,low/shared_ride,-1.25", "b_pass,,1.1"]


def test_a_term_that_does_not_fit_is_a_problem_until_it_is_undone(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    was = spec.read_bytes()
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="YAML", exact=True).click()
    page.get_by_text("p.b_pass * transit_pass", exact=True).click()
    page.locator(".sheet textarea").fill("p.b_pass * transit_past")
    sees(page, "There is no transit_past.", ".sheet")
    page.get_by_role("button", name="Save anyway").click()
    found, helps = (page.locator(f"header {name}").first.bounding_box() for name in (".nofit", ".right > button"))
    assert found["y"] < helps["y"] + helps["height"] / 2 < found["y"] + found["height"]  # side by side
    page.get_by_role("button", name="1 problem found").click()
    sees(page, "transit_past", ".pop")
    page.keyboard.press("Escape")
    page.locator(".head").get_by_role("button", name="1 problem", exact=True).click()
    sees(page, "transit_past", ".head .pop")
    assert spec.read_bytes() == was.replace(b"p.b_pass * transit_pass", b"p.b_pass * transit_past") != was
    revert_all(page)
    sees(page, "No problems found", "header")
    sees(page, "No problems", ".head .fits")
    assert spec.read_bytes() == was


def test_the_keyboard_that_an_edit_gives_back_late_takes_no_click(app, page):
    """After an edit the keyboard goes to what was made, in the next frame. On a slow machine a button elsewhere may be pressed by then:
    the keyboard leaves it no more, or the form around it closes between its press and its click."""
    go(page, app, "travel.tour_mode")
    page.get_by_role("navigation", name="Parts of the model").get_by_role("button", name="Attributes").click()
    page.get_by_role("button", name="Add an attribute").click()
    page.get_by_label("Name", exact=True).fill("late")
    page.get_by_role("combobox", name="Formula").click()
    page.keyboard.type("od.dist + 1")
    page.evaluate("""() => {
        window.held = [];
        window.requestAnimationFrame = (f) => held.push(f);
        window.cancelAnimationFrame = () => {};
    }""")
    page.keyboard.press("Enter")
    sees(page, "1 thing changed", ".savebar")
    page.get_by_role("button", name="Edit: late").click()
    page.get_by_role("button", name="Delete", exact=True).hover()
    page.mouse.down()
    page.evaluate("() => { for (const f of held.splice(0)) f(performance.now()); }")
    page.mouse.up()
    page.locator(".savebar:not(.dirty)").wait_for()


def test_each_option_shows_its_whole_utility_with_its_numbers(app, page):
    go(page, app, "travel.tour_mode")
    page.get_by_role("navigation", name="Parts of the model").get_by_role("button", name="Alternatives").click()
    walk = page.get_by_role("group", name="Utility of Walk")
    sees(page, "1.6", '[aria-label="Utility of Walk"]')  # its own number for walking, in the place of the name
    assert "cost" not in words(page, '[aria-label="Utility of Walk"]')  # it has no cost, so no term of cost
    assert walk.locator(".wt").count() == 2  # its constant and the distance walked
    page.get_by_role("group", name="Utility of Drive alone").wait_for()


def test_formulas_are_edited_added_and_taken_out_with_the_names_that_fit(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    was = spec.read_text(encoding="utf-8")
    go(page, app, "travel.tour_mode")
    parts = page.get_by_role("navigation", name="Parts of the model")
    parts.get_by_role("button", name="Availability").click()
    page.get_by_role("button", name="Edit: When Walk is available").click()
    page.keyboard.type(" and person.lic")
    page.get_by_role("option", name="licensed adult").click()
    assert in_the_box(page) == "od.dist <= c.walk_limit and person.licensed_adult"
    page.get_by_role("button", name="Save", exact=True).click()
    sees(page, "1 thing changed", ".savebar")
    assert "  walk: od.dist <= c.walk_limit and person.licensed_adult\n" in spec.read_text(encoding="utf-8")

    parts.get_by_role("button", name="Attributes").click()
    page.get_by_role("button", name="Add an attribute").click()
    page.get_by_label("Name", exact=True).fill("late")
    page.get_by_label("Holds for").select_option(label="Train (train)")
    page.get_by_role("combobox", name="Formula").click()
    page.keyboard.type("distance + 1")
    # late frames, each with its own number: the app gives one up by it, and a timer's could be that of a frame a click waits for
    page.evaluate(
        "() => { const ask = requestAnimationFrame; window.requestAnimationFrame = (f) => ask((at) => setTimeout(f, 300, at)); }"
    )
    page.get_by_role("button", name="Add anyway").click()
    sees(page, "nothing was written", "main .notice")  # and what was typed is still there to be mended, at once
    page.keyboard.press("Control+a")
    page.keyboard.type("od.dist + 1 # A long way")
    page.keyboard.press("Enter")
    sees(page, "2 things changed", ".savebar")
    sees(page, "A long way", ".parts")
    assert "  train:\n    late: od.dist + 1  # A long way\n" in spec.read_text(encoding="utf-8")
    page.get_by_role("button", name="Edit: late, Train").click()
    page.get_by_role("button", name="Delete", exact=True).click()
    sees(page, "1 thing changed", ".savebar")
    revert_all(page)
    sees(page, "Everything is back as it was", ".savebar")
    assert spec.read_text(encoding="utf-8") == was


def test_options_and_nests_are_moved_added_and_taken_out(app, page, city):
    spec, csv = (city / f"packages/travel/models/tour_mode.{ext}" for ext in ("yaml", "csv"))
    go(page, app, "travel.tour_mode")
    parts = page.get_by_role("navigation", name="Parts of the model")
    parts.get_by_role("button", name="Nests").click()
    page.locator(".lf", has_text="Ferry").drag_to(page.locator('[data-nest="auto"]'))
    sees(page, "2 things changed", ".savebar")  # the two nests, which were the names of groups
    text = spec.read_text(encoding="utf-8")
    assert "  auto: [drive_alone, shared_ride, ferry]\n" in text and "  pt: [train, bus]\n" in text
    for name in ("Walk", "Bike"):
        page.locator(".lf", has_text=name).click()
    page.get_by_label("New nest").fill("active")
    page.get_by_role("button", name="Make a nest of them").click()
    page.get_by_label("active, nest scale").wait_for()
    assert "mu,active,1," in csv.read_text(encoding="utf-8")
    page.locator(".lf", has_text="Ferry").click()
    page.get_by_label("Move to").select_option("pt")
    page.locator('[data-nest="active"] .nn').click()
    page.get_by_role("button", name="Take out the nest").click()
    page.locator('[data-nest="active"]').wait_for(state="detached")
    assert "mu,active" not in csv.read_text(encoding="utf-8")

    parts.get_by_role("button", name="Alternatives").click()
    page.get_by_role("button", name="Add an alternative").click()
    page.locator("input:focus").wait_for()  # the form opens ready to be typed in
    page.keyboard.type("e_bike")
    page.get_by_label("Start from").select_option("bike")
    page.get_by_role("button", name="Add", exact=True).click()
    page.get_by_role("button", name="Take out E bike").wait_for()
    assert "  e_bike: od.dist <= 12\n" in spec.read_text(encoding="utf-8")
    page.get_by_role("button", name="Take out Ferry").click()
    page.get_by_role("button", name="Take out Ferry").wait_for(state="detached")
    sees(page, "No problems found", "header")


def test_what_an_edit_wrote_shows_with_its_answer_and_not_before(app, page):
    """Else the options of a new nest are still picked while it shows, and the next move takes them along."""
    go(page, app, "travel.tour_mode")
    page.get_by_role("navigation", name="Parts of the model").get_by_role("button", name="Nests").click()
    for name in ("Walk", "Bike"):
        page.locator(".lf", has_text=name).click()
    page.get_by_label("New nest").fill("active")
    answers = []
    page.route("**/api/edit", lambda route: answers.append((route, route.fetch())))
    with page.expect_response("**/api/step?*"):  # the page sees that the files changed, and reads the step again
        page.get_by_role("button", name="Make a nest of them").click()
    page.evaluate("() => new Promise((go) => setTimeout(go, 100))")
    assert not page.locator('[data-nest="active"]').count()
    ((route, answer),) = answers
    route.fulfill(response=answer)
    page.get_by_label("active, nest scale").wait_for()
    assert not page.locator(".lf.on").count()


def questions(page) -> list[str]:
    """What the page asks before it lets something go, from now on. The answer is always to stay."""
    asked: list[str] = []
    page.on("dialog", lambda question: (asked.append(question.message), question.dismiss()))
    return asked


def test_a_form_can_be_left_while_it_is_saved_but_not_once_it_is_refused(app, page, city):
    asked = questions(page)
    go(page, app, "travel.tour_mode")
    parts = page.get_by_role("navigation", name="Parts of the model")

    def add(option: str) -> None:
        parts.get_by_role("button", name="Alternatives").click()
        page.get_by_role("button", name="Add an alternative").click()
        page.locator("input:focus").wait_for()
        page.keyboard.type(option)
        page.get_by_role("button", name="Add", exact=True).click()

    with held_back(page, "/api/edit"):  # each click comes before the answer to the one before it
        add("e_bike")
        page.get_by_role("button", name="Take out Ferry").click()
        parts.get_by_role("button", name="Nests").click()
        for name in ("Walk", "Bike"):
            page.locator(".lf", has_text=name).click()
        page.get_by_label("New nest").fill("active")
        page.get_by_role("button", name="Make a nest of them").click()
        parts.get_by_role("button", name="Utility").click()
        parts.locator("[aria-current=true]", has_text="Utility").wait_for()
    page.locator(".savebar").get_by_text("saving").wait_for(state="detached")
    said = (city / "packages/travel/models/tour_mode.yaml").read_text(encoding="utf-8")
    for line in ("alternatives: [drive_alone, shared_ride, train, bus, walk, bike, e_bike]", "  active: [walk, bike]"):
        assert f"{line}\n" in said
    assert not asked
    add("bus")  # there is one
    page.get_by_role("alert").wait_for()
    parts.get_by_role("button", name="Nests").click()
    assert asked == ["The alternative you are writing is not saved. Leave it?"]
    assert page.get_by_role("button", name="Add", exact=True).is_visible()


def test_a_new_table_opens_with_no_question(app, page, city):
    asked = questions(page)
    go(page, app, "project/tables/persons")
    page.get_by_role("button", name="Add a table").click()
    new = page.get_by_role("group", name="A new table")
    new.get_by_label("Name").fill("firms")
    new.get_by_label("Key column").fill("firm_id")
    page.keyboard.press("Enter")
    page.wait_for_url("**#project/tables/firms")
    assert not asked and "firm_id" in (city / "packages/travel/entities.yaml").read_text(encoding="utf-8")


def with_settings(city: Path, settings: str) -> Path:
    """Give the step travel.accessibility settings. Returns the file they are in."""
    package = city / "packages/travel/package.yaml"
    step, was = "  - python: steps.accessibility\n", package.read_text(encoding="utf-8")
    assert step in was
    package.write_text(was.replace(step, f"{step}    with: {settings}\n"), encoding="utf-8")
    return package


@contextmanager
def held_back(page, address: str):
    """The answers of this address come after the block."""
    url, waiting = re.compile(address), []
    page.route(url, lambda route: waiting.append(route))  # Playwright takes no built-in function
    yield
    while not waiting:
        page.wait_for_timeout(20)
    for route in waiting:
        route.continue_()
    page.unroute(url)


def first_late(page, address: str) -> list:
    """[(the first request of this address from here on, its answer)] once that is there, for the test to hand over when it
    likes. The later ones get no answer: one that is still being fetched when the test ends would be an error."""
    url, asked, late = re.compile(address), [], []

    def on(route) -> None:
        asked.append(route)
        if len(asked) == 1:
            late.append((route, route.fetch()))

    page.route(url, on)
    return late


def edits_of(app, monkeypatch) -> SimpleNamespace:
    """The values that the page has had written, in order. They wait for `go_on`, as they do for a busy machine."""
    out, edit = SimpleNamespace(go_on=threading.Event(), values=[]), app.answers.workspace.edit

    def late(step, file, op, args):
        assert out.go_on.wait(10)
        answer = edit(step, file, op, args)
        out.values.append(args["value"])
        return answer

    monkeypatch.setattr(app.answers.workspace, "edit", late)
    return out


@pytest.fixture
def written(app, monkeypatch):
    return edits_of(app, monkeypatch)


def settles(page, written, values: list[str]) -> None:
    """Wait until these are written, and no more. Two edits take over 5 s on a busy machine."""
    for _ in range(400):
        if len(written.values) >= len(values) and page.get_by_text("Saving").count() == 0:
            break
        page.wait_for_timeout(50)
    assert written.values == values


def type_over(page, written, box, typed: list[str], first_saved: str) -> None:
    """Type each of these into the box and press Enter. The answer to the first comes while the last is typed."""
    for k, text in enumerate(typed, 1):
        box.click()
        page.keyboard.press("ControlOrMeta+A")
        page.keyboard.type(text[:1])
        if k == len(typed):
            written.go_on.set()
            sees(page, first_saved, ".savebar")
        page.keyboard.type(text[1:])
        page.keyboard.press("Enter")
    settles(page, written, typed)
    assert box.input_value() == typed[-1]


def types_over(app, page, city, monkeypatch, label: str, was: str, typed: str) -> None:
    """Type a number in a cell of the table, and -0.7 over it while the first is being saved: -0.7 is the one kept."""
    go_on, edit = threading.Event(), app.answers.workspace.edit
    monkeypatch.setattr(app.answers.workspace, "edit", lambda *a: go_on.wait(10) and edit(*a))
    go(page, app, "travel.tour_mode")
    cell = page.get_by_label(re.compile(f"^{label}"))
    cell.click()
    assert cell.input_value() == was
    page.keyboard.press("Delete")
    page.keyboard.type(typed)
    page.keyboard.press("Enter")
    cell.click()
    page.keyboard.type("-0")
    go_on.set()
    sees(page, "1 number changed", ".savebar")
    page.keyboard.type(".7")
    page.keyboard.press("Enter")
    once(page, lambda: (city / CSV).read_text(encoding="utf-8"), lambda text: ",-0.7," in text)
    assert cell.input_value() == "-0.7"


@pytest.mark.parametrize("option, was, typed", [("Walk", "", "5"), ("Bike", "-0.35", "")])
def test_a_number_typed_while_its_blank_cell_is_filled_or_emptied_is_the_one_kept(
    app, page, city, monkeypatch, option, was, typed
):
    types_over(app, page, city, monkeypatch, f"B bike dist, {option}", was, typed)


def test_a_number_typed_while_the_one_before_makes_its_row_all_equal_is_the_one_kept(app, page, city, monkeypatch):
    csv = city / CSV
    text = csv.read_text(encoding="utf-8")
    csv.write_text(text.replace("b_one_car,,,-0.4,,,,,,,", "b_one_car,,,1,1,1,1,1,1,2,"), encoding="utf-8")
    types_over(app, page, city, monkeypatch, "B one car, Bike", "2", "1")


@pytest.mark.parametrize("typed", [["7", "20"], ["7", "5"], ["7", "6", "7"]])
def test_a_setting_typed_while_the_one_before_is_saved_is_the_one_kept(app, page, city, written, typed):
    file = with_settings(city, "{rounds: 5}")
    go(page, app, "travel.accessibility")
    type_over(page, written, page.get_by_label("Rounds"), typed, "1 thing changed")
    assert f"with: {{rounds: {typed[-1]}}}" in file.read_text(encoding="utf-8")


def test_the_two_cells_of_a_setting_may_be_typed_one_after_the_other(app, page, city, written):
    """A name and what it is multiplied by are one value in the file."""
    file = with_settings(city, "{roads: {car: [DIST, 0.01], bus: [BUS_DIST, 1]}}")
    go(page, app, "travel.accessibility")
    page.get_by_label("car, Value").fill("SHORT_DIST")
    page.keyboard.press("Tab")
    page.keyboard.type("0.5")
    page.keyboard.press("Enter")
    written.go_on.set()
    settles(page, written, ["[SHORT_DIST, 0.01]", "[SHORT_DIST, 0.5]"])
    assert page.get_by_label("car, Value").input_value() == "SHORT_DIST"
    assert "car: [SHORT_DIST, 0.5]" in file.read_text(encoding="utf-8")


@pytest.fixture
def child(tmp_path):
    """A project of its own that extends the MTC starter."""
    (tmp_path / "project.yaml").write_text("name: kid\nextends: activitysim/mtc\n", encoding="utf-8")
    yield from served(tmp_path)


@pytest.mark.parametrize("width", [1280, 390])
def test_a_step_is_set_with_the_controls_of_its_settings(child, page, tmp_path, width):
    page.set_viewport_size({"width": width, "height": 900})
    go(page, child, "activitysim.workplace_location")
    page.locator(".tabbar").get_by_role("button", name="Settings").click()
    size = page.locator(".srow", has_text="Zones sampled for each person")
    size.get_by_role("textbox").fill("50")
    page.keyboard.press("Enter")
    size.get_by_text("was 30").wait_for()
    file = tmp_path / "packages/activitysim/models/workplace_location.yaml"
    assert "size: 50" in file.read_text(encoding="utf-8")
    size.get_by_role("button", name="Undo").click()
    size.get_by_text("activitysim/mtc").wait_for()
    assert not file.exists()
    page.get_by_role("switch", name="Shadow pricing").click()  # and the settings of how go with it
    page.get_by_text("Shadow pricing method").wait_for(state="detached")
    page.get_by_role("switch", name="Shadow pricing").click()
    page.get_by_role("group", name="Shadow pricing method").get_by_role("button", name="DaySim").click()
    page.locator(".srow", has_text="Shadow pricing method").get_by_text("was simulation").wait_for()
    page.get_by_role("group", name="Memory for one chunk").get_by_role("button", name="Its own").click()
    memory = page.get_by_role("textbox", name="Memory for one chunk")
    memory.fill("512")
    page.keyboard.press("Enter")
    page.locator(".srow", has_text="Memory for one chunk").get_by_text("was as the run").wait_for()
    sees(page, "2 things changed", ".savebar")
    page.locator(".savebar").get_by_text("saving").wait_for(state="detached")
    said = (tmp_path / "project.yaml").read_text(encoding="utf-8")
    assert "method: daysim" in said and "chunk_mb: 512" in said
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1280, 390])
def test_a_household_gets_a_number_for_a_group_that_had_none(child, page, tmp_path, width):
    page.set_viewport_size({"width": width, "height": 900})
    go(page, child, "activitysim.cdap")
    page.get_by_text(re.compile("^Interactions")).first.click()
    page.get_by_role("button", name="Add a coefficient").click()
    new = page.get_by_role("group", name="A new coefficient")
    new.get_by_label("All of them choose").select_option(label="Home")
    for n, who in enumerate(("Full-time worker", "School child", "Preschool child"), start=1):
        new.get_by_label(f"Person {n}").select_option(label=who)
    new.get_by_label("Adds to the utility").fill("0.6")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.keyboard.press("Enter")
    page.get_by_label(re.compile("^Full-time worker, school child, preschool child, Home")).wait_for()
    models = tmp_path / "packages/activitysim/models"
    assert "types: [1, 7, 8]" in (models / "cdap.yaml").read_text(encoding="utf-8")
    sees(page, "2 things changed", ".savebar")
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()
    assert not models.exists()


@pytest.mark.parametrize("width", [1280, 390])
def test_a_column_of_a_table_is_set_with_its_controls(child, page, tmp_path, width):
    page.set_viewport_size({"width": width, "height": 900})
    go(page, child, "project/tables/persons")
    page.get_by_role("button", name="age", exact=True).click()
    file = tmp_path / "packages/activitysim/entities.yaml"
    top = page.get_by_role("group", name="Settings of age").locator(".srow", has_text="At most")
    top.get_by_role("textbox").fill("110")
    page.keyboard.press("Enter")
    top.get_by_text("was 120").wait_for()
    assert "max: 110" in file.read_text(encoding="utf-8")
    top.get_by_role("button", name="No limit").click()
    top.get_by_role("textbox").wait_for(state="detached")
    page.locator(".savebar").get_by_text("saving").wait_for(state="detached")
    assert "max: null" in file.read_text(encoding="utf-8")
    top.get_by_role("button", name="Undo").click()
    top.get_by_text("activitysim/mtc").wait_for()
    assert not file.exists()
    page.get_by_role("button", name="sex", exact=True).click()
    codes = page.get_by_role("group", name="Settings of sex")
    codes.get_by_role("textbox", name="What it holds, a new code").fill("3")
    page.keyboard.press("Enter")
    codes.get_by_role("textbox", name="What 3 means").fill("other")
    page.keyboard.press("Enter")
    page.get_by_text("3 codes").first.wait_for()
    page.get_by_role("button", name="Add a formula").click()
    new = page.get_by_role("group", name="A new formula")
    new.get_by_label("Name").fill("age")
    new.get_by_text("age is there already.").wait_for()
    new.get_by_label("Name").fill("over_80")
    new.get_by_label("Formula").fill("age > 80")
    page.keyboard.press("Enter")
    page.get_by_role("textbox", name="over_80").wait_for()
    sees(page, "2 things changed", ".savebar")
    said = file.read_text(encoding="utf-8")
    assert "3: other" in said and "over_80: age > 80" in said
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_people_per_vehicle_are_of_the_modes_typed_just_before(child, page, monkeypatch):
    written = edits_of(child, monkeypatch)
    go(page, child, "activitysim.od_matrices.trip_matrices")
    page.get_by_label("BIKE, Trip modes").fill("BIKE, WALK")
    page.keyboard.press("Tab")
    page.keyboard.type("2.5")
    page.keyboard.press("Enter")
    written.go_on.set()
    settles(page, written, ["[BIKE, WALK]", "{BIKE: 2.5, WALK: 2.5}"])


def formula(page, app):
    """The box of the formula that a key of a table of shares is worked out with, tour.primary_purpose as it comes."""
    go(page, app, "activitysim.trip_purpose")
    page.get_by_role("button", name=re.compile("from tour.primary_purpose")).click()
    return page.get_by_label("Take the value from")


def test_a_formula_typed_while_the_one_before_is_saved_stays_in_its_box(child, page, monkeypatch):
    written = edits_of(child, monkeypatch)
    box = formula(page, child)
    box.fill("lower(tour.primary_purpose)")
    use = page.get_by_role("button", name="Use this")
    use.click()
    box.fill("upper(tour.primary_purpose)")
    written.go_on.set()
    sees(page, "1 thing changed", ".savebar")
    assert box.input_value() == "upper(tour.primary_purpose)" and use.is_enabled()
    page.get_by_role("button", name="Cancel").click()
    assert box.input_value() == "lower(tour.primary_purpose)"
    page.get_by_role("button", name="Undo this").click()
    sees(page, "Everything is back as it was", ".savebar")
    assert box.input_value() == "tour.primary_purpose"


def test_a_saved_formula_shows_as_the_file_has_it(child, page):
    """The file gets a formula of some lines on one. Then nothing is left to save, and the page can be left."""
    box, use = formula(page, child), page.get_by_role("button", name="Use this")
    box.fill("upper(\n  tour.primary_purpose\n)")
    use.click()
    page.get_by_role("button", name="Undo this").wait_for()
    assert box.input_value() == "upper( tour.primary_purpose )" and use.count() == 0
    box.fill("upper(tour.")  # not finished: one of the columns it may be is taken instead
    page.get_by_role("button", name="tour.tour_type", exact=True).click()
    page.get_by_text("+ primary_purpose: tour.tour_type").wait_for()
    assert box.input_value() == "tour.tour_type" and use.count() == 0
    page.get_by_role("button", name="Run", exact=True).click()
    page.wait_for_url(re.compile("#run"))


def test_a_column_taken_while_the_one_before_is_saved_is_the_one_kept(child, page, monkeypatch):
    written = edits_of(child, monkeypatch)
    box = formula(page, child)
    page.get_by_role("button", name="tour.tour_type", exact=True).click()
    page.get_by_role("button", name="tour.primary_purpose", exact=True).click()
    written.go_on.set()
    settles(page, written, ["tour.tour_type", ""])  # the second is the starter's own
    sees(page, "No changes", ".savebar")
    assert box.input_value() == "tour.primary_purpose"


def in_the_box(page) -> str:
    """The formula that is written now, as the file will have it."""
    return page.locator("#wtext").text_content()


def test_a_term_is_written_from_the_list_and_gets_a_number_of_its_own(app, page, city):
    spec, csv = (city / f"packages/travel/models/tour_mode.{ext}" for ext in ("yaml", "csv"))
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Add a term").click()
    page.keyboard.type("lic")
    page.get_by_role("option", name="licensed adult").first.wait_for()
    page.keyboard.press("Enter")  # takes the first of the list
    sees(page, "at 0 to start with", ".wfoot")
    sees(page, "Go on with", ".wlist")
    signs = page.locator(".wpart.few .wword")  # small buttons, each with room for all of its sign
    assert signs.all_inner_texts() == ["and", "or", "×"]
    cut = signs.evaluate_all("(all) => all.filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.innerText)")
    assert cut == []
    page.keyboard.press("Enter")  # and this one adds the term
    page.wait_for_function("document.activeElement.matches('input.num')")
    assert page.locator(".row.sel input.num").count() == 7  # a box for each option, though all are 0
    page.keyboard.type("0.25")
    page.keyboard.press("Enter")
    sees(page, "2 things changed", ".savebar")
    assert "  - p.licensed_adult[alt] * person.licensed_adult\n" in spec.read_text(encoding="utf-8")
    assert "licensed_adult," in csv.read_text(encoding="utf-8")


def test_a_new_number_has_the_name_that_was_typed_and_one_made_up_begins_with_no_other_meaning(child, page, tmp_path):
    """Half of the numbers of this model begin with dist_, and the terms written here read no distance."""
    models = tmp_path / "packages/activitysim/models"
    go(page, child, "activitysim.workplace_location")
    page.get_by_role("button", name="Add a term").click()
    page.keyboard.type("is_worker * p.mine")
    offered = page.get_by_role("group", name="A new coefficient").get_by_role("option")
    offered.first.wait_for()
    assert [text.split("\n")[-2:] for text in offered.all_inner_texts()] == [
        ["mine", "new, one coefficient"],
        ["mine", "one for each income segment"],
    ]
    sees(page, "One coefficient. It starts at 0", ".wabout")
    assert page.locator(".wabout .mono").inner_text() == "p.mine"
    sees(page, "mine is new, and starts at 0.", ".wsay")
    page.keyboard.press("Enter")
    page.wait_for_function("document.activeElement.matches('input.num')")
    page.get_by_role("button", name="Add a term").click()
    page.keyboard.type("is_worker ")
    sees(page, "Gets a new coefficient in front, is worker, at 0 to start with.", ".wsay")
    page.keyboard.press("Enter")
    sees(page, "4 things changed", ".savebar")
    spec, csv = ((models / f"workplace_location.{ext}").read_text(encoding="utf-8") for ext in ("yaml", "csv"))
    assert "  - chooser.is_worker * p.mine\n  - p.is_worker * chooser.is_worker\n" in spec
    assert csv.endswith("mine,,0\nis_worker,,0\n")


def test_what_is_typed_narrows_the_list_and_short_names_are_written_out(app, page, city):
    go(page, app, "travel.tour_mode")
    page.locator('.row[data-term="3"] .ft .pill', has_text="transit pass").click()  # what is typed takes its place
    page.keyboard.type("p.")
    options = page.get_by_role("option")
    options.first.wait_for()
    every = options.count()
    page.keyboard.type("wtp")
    assert 0 < options.count() < every
    assert all("wtp" in text for text in options.all_inner_texts())
    page.keyboard.type("_i")
    assert "wtp ivt" in options.first.inner_text() and "new" in options.nth(1).inner_text()  # or one that is made
    page.keyboard.press("Enter")
    assert in_the_box(page) == "p.b_pass * p.wtp_ivt[alt]"
    page.keyboard.type(" * hh.cars == 1")  # the comparison is of the cars alone
    assert in_the_box(page) == "p.b_pass * p.wtp_ivt[alt] * (hh.cars == 1)"
    page.keyboard.press("Escape")
    assert page.locator(".wr").count() == 0
    sees(page, "No changes", ".savebar")


def test_a_slip_in_a_name_is_told_and_mended_and_a_click_elsewhere_saves(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    go(page, app, "travel.tour_mode")
    cars = page.locator('.row[data-term="2"] .pill', has_text="cars")
    cars.click()
    marked = page.locator(".fline .bad")
    page.keyboard.type("hh.crsx")
    sees(page, "There is no hh.crsx.", ".wfoot")
    assert marked.count() == 1 and marked.locator("input").input_value() == "hh.crsx"  # and not the sign after it
    page.keyboard.press("Backspace")
    page.keyboard.type(" ")
    page.keyboard.press("Enter")
    sees(page, "There is no hh.crs.", ".wfoot")
    assert marked.all_inner_texts() == ["hh.crs"]
    page.get_by_role("button", name="Did you mean cars?").click()
    assert in_the_box(page) == "p.b_one_car[alt] * (hh.cars == 1)"
    page.keyboard.press("Escape")
    page.locator('.row[data-term="2"] .k-code').click()
    page.keyboard.type("2")
    page.get_by_label("Find").click()
    sees(page, "1 thing changed", ".savebar")
    assert "  - p.b_one_car[alt] * (hh.cars == 2)\n" in spec.read_text(encoding="utf-8")
    assert page.locator(".wr").count() == 0


def test_a_name_typed_before_the_list_of_names_is_there_waits_for_it(app, page, city):
    spec, asked = city / "packages/travel/models/tour_mode.yaml", []
    page.route("**/names?*", lambda route: asked.append(route))
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Add a term").click()
    page.keyboard.type("0.02 * age * (cars == 1)")
    page.keyboard.press("Enter")
    sees(page, "Saving", ".wfoot")
    assert "0.02" not in spec.read_text(encoding="utf-8")
    # A page that opens reads its step twice, and the names with it: what it asks for from here on goes through as well
    page.route("**/names?*", lambda route: route.continue_())
    for route in asked:
        route.continue_()
    sees(page, "1 thing changed", ".savebar")
    assert "  - 0.02 * person.age * (hh.cars == 1)\n" in spec.read_text(encoding="utf-8")


def test_the_names_of_a_formula_show_in_words_as_names_or_as_the_text_of_the_file(app, page):
    go(page, app, "travel.tour_mode")
    term = page.locator('.row[data-term="3"] .ft')
    how = page.get_by_role("group", name="How the names show")
    assert term.inner_text().split() == ["β", "b", "pass", "×", "transit", "pass"]
    term.locator(".pill").first.click()
    page.locator(".sheet").focus()  # where Safari on a Mac puts the keyboard when a button is clicked
    how.get_by_role("button", name="Names").click()  # while it is written: that goes on
    page.locator(".fline .pill.mono", has_text="transit_pass").wait_for()
    how.get_by_role("button", name="YAML").click()
    assert page.locator(".sheet textarea").input_value() == "p.b_pass * transit_pass"
    page.keyboard.press("Escape")
    assert term.inner_text() == "p.b_pass * transit_pass"


def test_a_name_that_the_model_works_out_shows_its_formula_when_it_is_pointed_at(app, page):
    go(page, app, "travel.tour_mode")
    how = page.get_by_role("group", name="How the names show")
    box, first = page.get_by_role("tooltip"), page.locator('.row[data-term="1"] .ft')
    how.get_by_role("button", name="Names").click()
    first.locator(".pill", has_text="income_scale").hover()
    page.evaluate("document.querySelector('.sheet').dispatchEvent(new Event('scroll'))")  # it opens all the same
    assert "".join(box.inner_text().split()) == "income_scaleclip(hh.income_k/100,0.3,3.0)"
    page.keyboard.press("Escape")
    box.wait_for(state="detached")
    first.locator(".pill.made", has_text="cost").hover()  # it differs by option, and says for which
    box.locator(".madeby").nth(1).wait_for()
    page.mouse.move(2, 2)
    box.wait_for(state="detached")
    assert not first.locator(".pill.made", has_text="ivt").count()  # od[alt].ivt says nothing more
    assert not page.locator('.row[data-term="2"] .made').count()  # hh.cars is a column, which no formula here makes
    how.get_by_role("button", name="YAML").click()
    first.locator(".made", has_text="income_scale").hover()
    sees(page, "clip(hh.income_k / 100, 0.3, 3.0)", ".madebox")
    first.locator(".made", has_text="income_scale").click()  # writes the formula, as any place in it does
    page.locator(".wr").wait_for()
    assert not box.count()
    page.keyboard.press("Escape")
    page.get_by_label("Find", exact=True).fill("0.3, 3.0")  # found by a formula that one of its names has
    page.locator('.row[data-term="3"]').wait_for(state="detached")
    assert page.locator('.row[data-term="1"]').count() == 1


def test_what_the_colours_mean_does_not_move_revert_all_when_it_comes(app, page):
    go(page, app, "travel.tour_mode")
    page.get_by_label(re.compile("^B pass")).first.click()
    page.keyboard.type("1.1")
    page.keyboard.press("Enter")
    sees(page, "1 number changed", ".savebar")
    page.locator(".savebar .legend").wait_for()
    with_it, without = page.evaluate("""() => {
        const bar = document.querySelector(".savebar"), left = () => bar.querySelector(".right").lastElementChild.getBoundingClientRect().left;
        bar.querySelector(".mut").textContent = "in 1 model, in scenario more_train and in calibration more_train";
        const there = left();
        bar.querySelector(".legend").remove();
        return [there, left()];
    }""")
    assert abs(with_it - without) < 1


def test_the_segments_have_their_name_and_the_names_of_formulas_their_switch_in_the_head_of_the_table(starter, page):
    go(page, starter, "activitysim.tour_mode_choice")
    how, purposes = page.get_by_role("group", name="How the names show"), page.get_by_role("group", name="Purpose")
    page.get_by_role("table", name="Term", exact=True).get_by_role("columnheader").filter(has=how).wait_for()
    assert purposes.locator("[aria-pressed=true]").inner_text() == "Work"
    purposes.get_by_role("button", name="At work").click()
    how.get_by_role("button", name="YAML").click()
    page.locator(".sheet code.raw").first.wait_for()
    assert page.locator(".savebar .legend").is_visible()
    page.locator(".sht", has_text="Availability").click()  # no table there: the switch is over the formulas
    page.get_by_text("Show formulas as").wait_for()
    assert how.locator("[aria-pressed=true]").inner_text() == "YAML"
    page.locator(".legend").wait_for(state="detached")
    page.locator(".sht", has_text="Utility").click()
    page.set_viewport_size({"width": 390, "height": 800})
    how = page.get_by_role("combobox", name="How the names show")
    assert how.input_value() == "text"
    how.select_option("words")
    page.locator(".sheet .pill").first.wait_for()
    page.evaluate("location.hash = 'activitysim.cdap'")
    page.get_by_role("group", name="Person type").get_by_role("button", name="Retired").click()
    page.get_by_role("table", name="Retired", exact=True).wait_for()
    page.evaluate("location.hash = 'activitysim.tour_mode_choice'")
    chosen = purposes.get_by_role("button", name="At work")  # the last of a row that is wider than the phone
    chosen.and_(page.locator("[aria-pressed=true]")).wait_for()
    box = chosen.bounding_box()
    assert box["x"] > 90 and box["x"] + box["width"] <= 390


def test_a_window_made_narrow_as_a_table_opens_has_the_select_of_a_phone(app, page):
    """A part of the page listens to the window a frame after it is drawn. Here that frame comes late, and the window is narrow by then."""
    go(page, app, "travel.tour_mode")
    page.locator(".sht", has_text="Availability").click()
    page.get_by_text("Show formulas as").wait_for()
    page.evaluate("""() => {
        const later = window.setTimeout;
        window.requestAnimationFrame = (f) => later(f, 1000);
        window.setTimeout = (f, ms, ...given) => later(f, ms + 1000, ...given);
        [...document.querySelectorAll(".sht")].find((e) => e.textContent.includes("Utility")).click();
    }""")
    page.set_viewport_size({"width": 390, "height": 800})
    page.get_by_role("combobox", name="How the names show").wait_for()


def test_a_skim_shows_two_pins_in_a_line_that_is_no_higher_for_them(app, page):
    go(page, app, "travel.tour_mode")
    page.locator(".row .pill.w-travel").first.wait_for()
    pills = page.evaluate("""() => [...document.querySelectorAll(".row .pill")].filter((e) => e.querySelector(".pic")).map((e) => {
        const [pill, drawn, words] = [e, e.querySelector("path"), e.lastElementChild].map((x) => x.getBoundingClientRect());
        return { skim: e.matches(".w-travel"), wide: drawn.width > 12, high: Math.round(pill.height),
          room: Math.min(drawn.left - pill.left, words.left - drawn.right, drawn.top - pill.top, pill.bottom - drawn.bottom) };
    })""")
    assert [x["wide"] for x in pills] == [x["skim"] for x in pills] and {x["skim"] for x in pills} == {True, False}
    assert len({x["high"] for x in pills}) == 1 and min(x["room"] for x in pills) > 1


def test_every_formula_of_a_starter_is_the_same_once_it_is_typed_letter_by_letter(starter, page):
    go(page, starter)
    page.get_by_role("navigation", name="Screens").wait_for()
    said = page.evaluate("""async () => {
        const { Names } = await import("./static/formula-names.js"), caret = await import("./static/caret.js"), { join, pieces } = await import("./static/syntax.js");
        const { api } = await import("./static/common.js"), wrong = [];
        let n = 0;
        for (const id of ["auto_ownership", "workplace_location", "cdap", "mandatory_tour_scheduling_work", "school_escorting_outbound", "tour_mode_choice", "trip_destination"].map((s) => `activitysim.${s}`)) {
            const [{ model }, got] = await Promise.all([api(`step?id=${id}`), api(`names?id=${id}`)]);
            const terms = new Names(model, got), prepare = new Names(model, got, "prepare"), beside = new Names(model, got, "attributes");
            const all = [...model.terms.map((t) => [terms, t.text]), ...model.parts.filter((p) => p.tokens.length && p.section !== "settings" && !p.name.endsWith(":")).map((p) => [p.section === "prepare" ? prepare : beside, p.text])];
            for (const [names, text] of all) {
                const want = join(pieces(text)), short = join(pieces(text).map((p, i, ps) => p.k === "name" && ps[i + 1]?.t !== "(" && !names.counted(ps, i) ? { ...p, t: names.short(p.t) } : p));
                let ed = caret.begin("");
                for (const c of short) ed = caret.type(names, ed, ed.draft + c);
                if (join(caret.finish(names, ed)) !== want) wrong.push(`${id}: ${text}`);
                n++;
            }
        }
        return [n, wrong];
    }""")
    assert said[0] > 500 and said[1] == []


def number(page, name: str):
    """A number of the table, by the name of its row and of its column."""
    return page.locator(f'.sheet .num[aria-label^="{name}"]')


def drag_to(page, start, end) -> None:
    (x, y), (u, v) = (
        (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2) for b in (start.bounding_box(), end.bounding_box())
    )
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(
        u, max(v, 1), steps=4
    )  # inside the window: a row above it is scrolled to, and Firefox hears of no mouse out there


def drag(page, start, end) -> None:
    drag_to(page, start, end)
    page.mouse.up()


def clipped(page, kind: str, text: str = "") -> str:
    """Copies, cuts or pastes where the keyboard is, with a clipboard of the test's own: a browser without a window may have none."""
    return page.evaluate(
        """([kind, text]) => {
        const held = { getData: () => text, setData: (_, all) => { text = all; } };
        const event = new Event(kind, { bubbles: true, cancelable: true });
        document.activeElement.dispatchEvent(Object.defineProperty(event, "clipboardData", { value: held }));
        return text;
    }""",
        [kind, text],
    )


def test_many_numbers_are_changed_at_once_and_taken_back_at_once(app, page, city):
    csv = city / CSV
    was = csv.read_bytes()
    go(page, app, "travel.tour_mode")
    drag(page, number(page, "Constant, Shared ride"), number(page, "Several parts, Wtp ivt, Bus"))
    # the numbers that stand for the whole of their row are not in it, as the first column is not
    assert words(page, ".rbar b") == "5 numbers and 1 blank"
    page.keyboard.type("x0.5")
    sees(page, "Enter changes all 5", ".rbar")
    page.keyboard.press("Enter")
    sees(page, "5 numbers changed", ".savebar")
    halved = csv.read_bytes()
    assert halved == was.replace(b"asc,low,,,-1.5,0.1,0.3,", b"asc,low,,,-0.75,0.05,0.15,").replace(
        b",0.20,0.16,", b",0.1,0.08,"
    )
    assert words(page, ".rbar b") == "5 numbers and 1 blank"  # the same ones: something else can be done with them
    page.keyboard.type("-9")
    page.keyboard.press("ControlOrMeta+Enter")
    sees(page, "6 numbers changed", ".savebar")
    assert b"asc,low,,,-9,-9,-9," in csv.read_bytes()
    page.keyboard.press("ControlOrMeta+Z")
    sees(page, "5 numbers changed", ".savebar")
    assert csv.read_bytes() == halved
    page.get_by_role("button", name="Undo", exact=True).click()
    sees(page, "No changes", ".savebar")
    assert csv.read_bytes() == was
    page.get_by_role("button", name="Redo", exact=True).click()
    sees(page, "5 numbers changed", ".savebar")
    assert csv.read_bytes() == halved
    thai = '{key: "ผ", code: "KeyZ", ctrlKey: true, bubbles: true}'  # Ctrl+Z while the keyboard writes Thai
    page.evaluate(f'document.activeElement.dispatchEvent(new KeyboardEvent("keydown", {thai}))')
    sees(page, "No changes", ".savebar")
    assert csv.read_bytes() == was


def test_the_bar_of_the_chosen_numbers_adds_to_them_and_says_first_what_they_become(app, page, city):
    go(page, app, "travel.tour_mode")
    page.locator('.row[data-term="0"] > .td').nth(2).click(position={"x": 3, "y": 3})  # beside the number of Train
    page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Shift+ArrowLeft")
    assert words(page, ".rbar b") == "2 numbers"
    page.get_by_label("What to do with them").select_option(label="Add")
    page.get_by_label("Add", exact=True).fill("0.25")
    sees(page, "gives 0.35 to 0.55", ".rbar")
    page.get_by_role("button", name="Change all 2").click()
    sees(page, "2 numbers changed", ".savebar")
    assert "asc,low,,,-1.5,0.35,0.55,,,," in (city / CSV).read_text(encoding="utf-8")
    assert page.evaluate("document.activeElement.value") == "0.35"  # the keyboard is back in the first of them
    page.keyboard.press("Escape")
    assert page.locator(".rbar").count() == 0 and page.evaluate("document.activeElement.value") == "0.35"


def test_a_row_is_chosen_by_its_number_and_a_column_by_its_head(app, page, city):
    go(page, app, "travel.tour_mode")
    page.locator(".th > .hc", has_text="Walk").click()
    count = page.locator(".rbar b")
    assert count.inner_text() == "2 numbers and 3 blanks"  # the constant and B walk dist
    row = page.locator('.row[data-term="2"] > .rn')
    row.click()
    assert count.inner_text() == "1 number and 6 blanks"
    page.keyboard.press("ControlOrMeta+R")
    sees(page, "6 numbers changed", ".savebar")
    assert "b_one_car,,,-0.4,-0.4,-0.4,-0.4,-0.4,-0.4,-0.4,\n" in (city / CSV).read_text(encoding="utf-8")
    page.keyboard.press("Delete")
    sees(page, "One is 0 and not blank: its row needs a number.", ".rbar")
    assert "b_one_car,,,0,,,,,,,\n" in (city / CSV).read_text(encoding="utf-8")


def test_numbers_go_to_a_spreadsheet_and_come_back_to_the_rows_of_their_names(app, page, city):
    csv = city / CSV
    was = csv.read_text(encoding="utf-8")
    go(page, app, "travel.tour_mode")
    page.locator('.row[data-term="2"] > .rn').click()
    page.locator('.row[data-term="4"] > .rn').click(modifiers=["Shift"])
    copied = clipped(page, "copy")
    heads, *rows = [line.split("\t") for line in copied.splitlines()]
    assert heads == ["", "Drive alone", "Shared ride", "Train", "Bus", "Ferry", "Walk", "Bike"]
    assert [r[0] for r in rows] == ["B one car", "B pass", "Several parts, B walk dist", "Several parts, Lambda walk"]
    assert rows[0][1:] == ["-0.4", "", "", "", "", "", ""] and rows[1][1] == "0.8"
    clipped(page, "paste", copied)
    sees(page, "The table has these numbers already.", ".rbar")
    page.keyboard.press("Escape")
    number(page, "Constant, Bus").click()  # wherever the keyboard is
    clipped(page, "paste", "\tWalk\tBus\nConstant\t0,5\t0,25\nB walk dist\t-2\t")
    sees(page, "The table has no row called “B walk dist”.", ".rbar")
    assert csv.read_text(encoding="utf-8") == was  # all of them or none
    with page.expect_response(re.compile(r"/api/step\?")):  # the page reads the model again soon after an edit
        clipped(page, "paste", "\tWalk\tBus\nb_walk_dist\t-2\t\nConstant\t0,5\t0,25\n")
    page.wait_for_timeout(100)
    sees(page, "3 numbers changed.", ".rbar")
    # the constant of walking is one number for every income
    assert csv.read_text(encoding="utf-8") == was.replace("0.3,,,,", "0.25,,,,").replace(
        "0.9,-2.5", "0.5,-2.5"
    ).replace("-1.6", "-2")


PASTED = {  # what is pasted from the number of `two` under 1 car on -> what each number becomes, or why none does
    "5\t6\r\n7\t8\r\n": {1: "5", 2: "6", 3: "7", 4: "8"},
    "\u22120.5\t(2)": {1: "-0.5", 2: "-2"},
    "0,5\t1,25": {1: "0.5", 2: "1.25"},
    "1,234.5\t2": {1: "1234.5"},  # the 2 is there already
    "1,234": "1,234 can be read in two ways. Copy the numbers without a comma.",
    "9\tx": "“x” is not a number (two, 2 cars).",
    "\t9\n\t": {1: "", 2: "9", 3: "", 4: ""},  # blanks are pasted too
    "5\n6\n7": {1: "5", 3: "6", 0: "7"},
    "5\t6\t7": "3 columns were copied, and the table has 2 from here on.",
    "5\n6\n7\n8": "4 rows were copied, and the table has 3 from here on.",
    "three\t8\t9\nTwo\t6\t7": {1: "6", 2: "7", 3: "8", 4: "9"},
    "\t2 cars\t1 car\ntwo\t8\t9": {1: "9", 2: "8"},
    "name\t1\t2\nb_two\t9\t8": {1: "9", 2: "8"},  # as the CSV has them
    "four\t8\t9": "The table has no row called “four”. Copy the numbers alone to paste them as they stand.",
    "\t3 cars\ntwo\t9": "The table has no column called “3 cars”. Copy the numbers alone to paste them as they stand.",
    "two\t9\t": {1: "9", 2: ""},
    "cost\t-0.2\t-0.3": "cost has one number for several columns, and gets both -0.2 and -0.3.",
}


def test_what_a_spreadsheet_copies_is_read_as_a_person_reads_it(app, page):
    go(page, app)
    page.get_by_role("navigation", name="Screens").wait_for()
    said = page.evaluate(
        """async (pasted) => {
        const { fit, rowsOf } = await import("./static/clipboard.js");
        const heads = ["No car", "1 car", "2 cars"], ids = ["0", "1", "2"];
        let n = 0;
        const place = (text, wide = false) => text === null ? null : { cells: [{ cell: n++, text, value: Number(text) }], wide };
        const cost = place("-0.1", true);  // one number for the whole row
        const rows = { two: [null, "1", "2"].map((t) => place(t)), three: [null, "3", "4"].map((t) => place(t)), cost: [cost, cost, cost] };
        const lines = Object.entries(rows).map(([name, places]) => ({ names: [name, `b_${name}`], heads, ids, places }));
        return pasted.map((text) => {
            const { to, no } = fit(rowsOf(text), lines, { l0: 0, l1: 0, h0: 1, h1: 1 });
            return no || [...to].map(([n, { value }]) => [n, value]);
        });
    }""",
        list(PASTED),
    )
    assert {text: got if isinstance(got, str) else dict(got) for text, got in zip(PASTED, said, strict=True)} == PASTED


@pytest.mark.parametrize(
    "place",
    ["auto_ownership", "mandatory_tour_scheduling_work", "cdap|cdap.yaml", "tour_mode_choice", "workplace_location"],
)
def test_every_kind_of_table_comes_back_from_a_spreadsheet_as_it_went(starter, page, place):
    go(page, starter, quote(f"activitysim.{place}"))
    page.locator(".sheet .num").first.click()
    page.keyboard.press("ControlOrMeta+A")
    count = page.locator(".rbar b")
    count.wait_for()
    copied = clipped(page, "copy")
    assert int(count.inner_text().split()[0]) > 20 and len(copied.splitlines()) > 7
    clipped(page, "paste", copied)
    sees(page, "The table has these numbers already.", ".rbar")


def test_a_phone_has_number_keys_with_a_minus_and_a_way_to_the_next_number(app, browser, city):
    window = browser.new_context(viewport={"width": 402, "height": 700}, has_touch=True)
    # Firefox and a computer's WebKit may not say of themselves that they are touched
    window.add_init_script(
        """{ const real = matchMedia.bind(window); window.matchMedia = (q) => real(q.replace("(pointer: coarse)", "all")); }"""
    )
    page = window.new_page()
    go(page, app, "travel.tour_mode")
    keys = page.get_by_role("group", name="Number keys")

    def tap(*names: str) -> None:
        for name in names:
            keys.get_by_role("button", name=name, exact=True).tap()

    train = number(page, "Constant, Train")
    train.tap()
    assert train.get_attribute("inputmode") == "none"  # the phone's own keys stay away
    # a finger that swipes the table after that scrolls it, and chooses no numbers
    for name, kind, held in (
        ("Constant, Train", "pointerdown", 1),
        ("B pass", "pointermove", 1),
        ("B pass", "pointercancel", 0),
    ):
        spot = number(page, name).bounding_box()
        number(page, name).dispatch_event(
            kind, {"pointerType": "touch", "buttons": held, "clientX": spot["x"] + 9, "clientY": spot["y"] + 9}
        )
    assert words(page, ".nname") == "Constant Train" and not page.locator("[data-in]").count()
    tap("1", "Point", "2", "Change the sign", "5", "Delete", "Next number")
    sees(page, "Undo", ".npad")
    assert words(page, ".nname") == "Constant Bus"
    assert "asc,low,,,-1.5,-1.2,0.3," in (city / CSV).read_text(encoding="utf-8")
    page.locator('.row[data-term="0"] > .rn').tap()
    assert words(page, ".nname") == "7 numbers -2.5 to 0.9"
    tap("Multiply by", "2", "All 6")
    page.wait_for_function("document.querySelector('.nname').innerText.includes('-5 to 1.8')")
    assert "asc,low,,,-3,-2.4,0.6," in (city / CSV).read_text(encoding="utf-8")
    tap("Undo")
    page.wait_for_function("document.querySelector('.nname').innerText.includes('-2.5 to 0.9')")
    assert page.evaluate("document.documentElement.scrollWidth") == 402
    tap("Done")
    keys.wait_for(state="hidden")
    sees(page, "1 number changed", ".savebar")
    window.close()


def lines_of(spec: Path) -> list[str]:
    """The terms of a spec as its file has them, each by the first word that it reads: "# b_pass" for one that is a comment."""
    text = spec.read_text(encoding="utf-8").partition("\nutilities:\n")[2].partition("\n\n")[0]
    return [f"{off}{name}" for off, name in re.findall(r"^  (# )?- (?:>-\n(?:  #)? +)?p\.(\w+)", text, re.M)]


def rows_of(page) -> list[str]:
    """The rows of the table by what they are called, those that are switched off with a # in front."""
    return page.locator(".sheet .row .tl").evaluate_all(
        "(all) => all.map((e) => `${e.closest('.offr') ? '# ' : ''}${e.firstChild.data}`)"
    )


def has_rows(page, *rows: str) -> None:
    assert once(page, lambda: rows_of(page), lambda got: got[: len(rows)] == [*rows])


def has_keyboard(page, what: str) -> None:
    """Wait until the keyboard is in this row, and in this of it: its name, a number or a button."""
    here = """() => { const at = document.activeElement, row = at.closest("[data-own], [data-off]");
        return row && `${row.querySelector(".tl").firstChild.data}: ${at.matches(".tb") ? "name" : at.getAttribute("aria-label") || at.innerText}`; }"""
    once(page, lambda: page.evaluate(here), lambda got: got and got.startswith(what))


def test_a_line_is_moved_with_keys_by_its_name_and_with_its_buttons(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    was = spec.read_bytes()
    order = lines_of(spec)
    assert order == ["asc", "b_cost", "b_one_car", "b_pass", "b_walk_dist", "b_bike_dist"]
    go(page, app, "travel.tour_mode")
    car = page.get_by_role("button", name="B one car")
    car.click()
    page.keyboard.press("Alt+ArrowUp")
    page.keyboard.press("Alt+ArrowUp")  # the second waits for the first
    has_rows(page, "B one car", "Constant", "Several parts", "B pass")
    once(page, lambda: lines_of(spec), lambda got: got == ["b_one_car", "asc", "b_cost", *order[3:]])
    has_keyboard(page, "B one car: name")
    assert car.get_attribute("aria-expanded") == "true"  # the open row is still open
    assert page.get_by_role("button", name="Move up").is_disabled()
    page.keyboard.press("Alt+ArrowUp")  # it is the first
    page.get_by_role("button", name="Move down").click()
    has_rows(page, "Constant", "B one car", "Several parts")
    has_keyboard(page, "B one car: Move down")  # so that it can be pressed again
    page.keyboard.press("Enter")
    has_rows(page, "Constant", "Several parts", "B one car", "B pass")
    once(page, spec.read_bytes, lambda got: got == was)
    # with the mouse, by its name: Escape lets it go where it was
    last = page.get_by_role("button", name="B pass")
    for key in "Escape", None:
        drag_to(page, last, page.get_by_role("button", name="Constant"))
        page.locator(".drop:not(.after)", has_text="Constant").wait_for()  # the table scrolls to it
        assert page.locator(".drop").count() == page.locator(".dragging").count() == 1
        if key:
            page.keyboard.press(key)
            last.hover()
        page.mouse.up()
        assert not page.locator(".drop, .dragging").count()
    has_rows(page, "B pass", "Constant", "Several parts", "B one car")
    assert lines_of(spec) == ["b_pass", *order[:3], *order[4:]]
    assert not page.get_by_role("button", name="Edit term 1", exact=True).count()  # letting it go is no click
    page.get_by_role("button", name="Undo", exact=True).click()
    has_rows(page, "Constant", "Several parts", "B one car")
    once(page, spec.read_bytes, lambda got: got == was)


def test_a_number_and_several_rows_go_along_when_their_lines_move(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    go(page, app, "travel.tour_mode")
    number(page, "Constant, Bus").click()
    page.keyboard.type("0.25")
    page.keyboard.press("Alt+ArrowDown")  # what is typed is saved, and stays under the keyboard
    has_rows(page, "Several parts", "Constant", "B one car")
    has_keyboard(page, "Constant: Constant, Bus, was 0.3")
    assert "asc,low,,,-1.5,0.1,0.25," in (city / CSV).read_text(encoding="utf-8")
    page.locator('.row[data-term="1"] > .rn').click()
    page.keyboard.press("Shift+ArrowDown")
    sees(page, "Switch off 2 terms", ".rbar")
    page.keyboard.press("Alt+ArrowDown")
    has_rows(page, "Several parts", "B pass", "Constant", "B one car")
    assert lines_of(spec) == ["b_cost", "b_pass", "asc", "b_one_car", "b_walk_dist", "b_bike_dist"]
    once(page, lambda: page.locator(".tr[data-in]").count(), lambda n: n == 2)  # they are still chosen
    page.get_by_role("button", name="Switch off 2 terms").click()
    has_rows(page, "Several parts", "B pass", "# Constant", "# B one car")
    assert lines_of(spec) == ["b_cost", "b_pass", "# asc", "# b_one_car", "b_walk_dist", "b_bike_dist"]
    sees(page, "3 things changed", ".savebar")
    page.keyboard.press("ControlOrMeta+Z")
    has_rows(page, "Several parts", "B pass", "Constant", "B one car")


def test_what_is_done_with_a_line_waits_for_the_one_before_and_is_about_the_same_term(app, page, city):
    """It may stand at another place by then."""
    spec = city / "packages/travel/models/tour_mode.yaml"
    page.set_viewport_size({"width": 1440, "height": 1300})  # so that the table does not scroll under the mouse
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Constant", exact=True).click()
    with held_back(page, "/api/edit"):
        page.get_by_role("button", name="Switch off term 1").click()
        page.get_by_role("button", name="B pass").click()
        page.get_by_role("button", name="Switch off term 4").dblclick()
    has_rows(page, "# Constant", "Several parts", "B one car", "# B pass", "Several parts", "B bike dist")
    with held_back(page, "/api/edit"):
        page.get_by_role("button", name="Switch on: Constant").click()
        page.get_by_role("button", name="Delete: B pass").click()
        page.get_by_role("button", name="B one car").click()
        page.get_by_role("button", name="Move down").dblclick()
    has_rows(page, "Constant", "Several parts", "Several parts", "B bike dist", "B one car")
    has_keyboard(page, "B one car: name")  # its button has nowhere to go any more
    # the row that the mouse has goes where it is let go, and the ones above it went up
    page.get_by_role("button", name="Constant", exact=True).click()
    with held_back(page, "/api/edit"):
        page.get_by_role("button", name="Delete term 1").click()
        drag_to(page, page.get_by_role("button", name="B one car"), page.get_by_role("button", name="B bike dist"))
        page.locator(".drop", has_text="B bike dist").wait_for()
    has_rows(page, "Several parts", "Several parts", "B bike dist", "B one car")
    bike = page.get_by_role("button", name="B bike dist").bounding_box()
    page.mouse.move(bike["x"] + 30, bike["y"] + 5)
    page.mouse.up()
    has_rows(page, "Several parts", "Several parts", "B one car", "B bike dist")
    assert lines_of(spec) == ["b_cost", "b_walk_dist", "b_one_car", "b_bike_dist"]


@pytest.mark.parametrize(
    ("row", "says", "file"),
    [
        ("Constant", "Constant, Bus", "asc,low,,,-1.5,0.1,12.75,"),
        ("B one car", "B one car, Drive alone", "b_one_car,,,12.75,"),
        ("Several parts", "Several parts, Wtp ivt, Bus", "wtp_ivt,,,,,0.20,12.75,0.12,"),
    ],
)
def test_a_number_is_typed_to_its_end_while_the_answer_to_a_move_comes(app, page, city, row, says, file):
    """In a row that stays where it is, in the one that moves up, and in the one that this moves down."""
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="B one car").click()
    with held_back(page, "/api/edit"):
        page.keyboard.press("Alt+ArrowUp")
        number(page, says).click()
        page.keyboard.type("1")
    has_rows(page, "Constant", "B one car", "Several parts")
    page.wait_for_timeout(100)  # a frame or two
    has_keyboard(page, f"{row}: {says}")
    page.keyboard.type("2.75")
    page.keyboard.press("Enter")
    settled(page)
    assert file in (city / CSV).read_text(encoding="utf-8")


def test_a_number_is_typed_to_its_end_while_a_term_above_it_goes(app, page, city):
    """Each row under it is drawn at another place then."""
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Constant", exact=True).click()
    with held_back(page, "/api/edit"):
        page.get_by_role("button", name="Delete term 1").click()
        number(page, "B pass").click()
        page.keyboard.type("125")
        page.keyboard.press("ArrowLeft")
    has_rows(page, "Several parts", "B one car", "B pass")
    page.wait_for_timeout(100)  # a frame or two
    page.keyboard.type(".")  # where the caret was
    page.keyboard.press("Enter")
    settled(page)
    assert "b_pass,,12.5" in (city / CSV).read_text(encoding="utf-8")


def test_a_term_is_written_to_its_end_while_a_term_above_it_goes(app, page, city):
    """What writes it is drawn at another place then, and the keyboard stays in the formula, or in the name."""
    spec = city / "packages/travel/models/tour_mode.yaml"
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Constant", exact=True).click()
    with held_back(page, "/api/edit"):
        page.get_by_role("button", name="Delete term 1").click()
        page.locator('.row[data-term="3"] .ft').click()
        page.locator(".fline input:focus").wait_for()
        page.keyboard.press("End")
        page.keyboard.type(" * 1")
    has_rows(page, "Several parts", "B one car")
    page.keyboard.type("0")
    page.keyboard.press("Enter")
    once(page, lambda: "  - p.b_pass * transit_pass * 10\n" in spec.read_text(encoding="utf-8"))
    page.locator(".sheet .row .tb").first.click()
    with held_back(page, "/api/edit"):
        page.get_by_role("button", name="Delete term 1").click()
        page.locator('.row[data-term="2"] .ft').click()
        page.get_by_label("Name of the term").fill("Has a ")
    has_rows(page, "B one car")
    page.keyboard.type("pass")
    page.keyboard.press("Enter")
    has_rows(page, "B one car", "Has a pass")
    assert "  - p.b_pass * transit_pass * 10  # Has a pass\n" in spec.read_text(encoding="utf-8")


def test_a_number_that_is_typed_is_saved_on_the_way_to_another_page(app, page, city):
    go(page, app, "travel.accessibility")
    sees(page, "accessibility", "h1")
    page.locator(".step", has_text="tour_mode").first.click()
    number(page, "B one car, Drive alone").click()
    page.keyboard.type("12.75")
    page.go_back()
    sees(page, "accessibility", "h1")
    settled(page)
    once(page, lambda: "b_one_car,,,12.75," in (city / CSV).read_text(encoding="utf-8"))


def test_a_term_that_is_switched_off_stays_in_the_file_as_a_comment(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    was = spec.read_text(encoding="utf-8")
    go(page, app, "travel.tour_mode")
    page.locator(".sheet .row .tb").nth(1).click()  # the term of several lines
    page.keyboard.press("ControlOrMeta+/")
    has_rows(page, "Constant", "# Several parts", "B one car")
    sees(page, "1 thing changed", ".savebar")
    text = spec.read_text(encoding="utf-8")
    assert "\n  # - >-\n  #   p.b_cost * (cost + p.wtp_auto_time * car_time" in text
    assert len(text.splitlines()) == len(was.splitlines())
    off = page.locator(".offr")
    assert words(page, ".offr .still") == "5 coefficients" and not off.locator("input").count()
    assert words(page, '.sht[aria-current="true"]') == "Utility 5"
    has_keyboard(page, "Several parts: Switch on: Several parts")
    page.keyboard.press("ControlOrMeta+/")
    has_rows(page, "Constant", "Several parts", "B one car")
    has_keyboard(page, "Several parts: name")
    once(page, lambda: spec.read_text(encoding="utf-8"), lambda got: got == was)
    page.locator(".sheet .row .tb").nth(3).click()
    page.get_by_role("button", name="Switch off term 4").click()
    has_rows(page, "Constant", "Several parts", "B one car", "# B pass")
    page.get_by_role("button", name="Show changes").click()
    sees(page, "switched off", ".chlist")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Delete: B pass").click()
    has_rows(page, "Constant", "Several parts", "B one car", "Several parts")
    assert "b_pass" not in "".join(lines_of(spec))


def test_a_copy_of_a_term_has_a_number_of_its_own(app, page, city):
    spec, csv = city / "packages/travel/models/tour_mode.yaml", city / CSV
    term = "  - p.b_one_car[alt] * (hh.cars == 1)"
    spec.write_text(spec.read_text("utf-8").replace(f"{term}\n", f"{term}  # Cars: 1\n"), "utf-8")
    was = spec.read_bytes(), csv.read_bytes()
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Cars: 1").click()
    page.keyboard.press("Alt+Shift+ArrowDown")
    sees(page, "Gets a coefficient of its own, cars one car, that starts as b one car is.", ".wsay")
    page.get_by_role("button", name="Constant").click()  # nobody touched it: it goes away by itself
    page.locator(".wr").wait_for(state="hidden")
    page.get_by_role("button", name="Cars: 1").click()
    page.get_by_role("button", name="Copy term 3").click()
    page.keyboard.type("2")  # over the 1 that the cars are compared with, and its name says so too
    page.keyboard.press("Enter")
    has_rows(page, "Constant", "Several parts", "Cars: 1", "Cars: 2", "B pass")
    has_keyboard(page, "Cars: 2: Cars: 2, Drive alone")
    copied = "  - p.cars_two_cars[alt] * (hh.cars == 2)  # Cars: 2"
    assert f"{term}  # Cars: 1\n{copied}\n" in spec.read_text("utf-8")
    assert csv.read_text(encoding="utf-8").endswith("cars_two_cars,,,-0.4,,,,,,,\n")
    # one with several numbers has a new name for each of them
    page.locator(".sheet .row .tb").nth(5).focus()
    page.keyboard.press("Alt+Shift+ArrowDown")
    sees(
        page,
        "b walk dist 2, lambda walk 2 are new, and their coefficients start as those of b walk dist, lambda walk.",
        ".wsay",
    )
    page.keyboard.press("Enter")
    page.locator(".wr").wait_for(state="hidden")
    assert "p.b_walk_dist_2[alt] * boxcox(od.dist, p.lambda_walk_2)" in spec.read_text(encoding="utf-8")
    assert csv.read_text(encoding="utf-8").endswith("b_walk_dist_2,,,,,,,,-1.6,,\nlambda_walk_2,,0.5,,,,,,,,\n")
    page.keyboard.press("ControlOrMeta+Z")
    page.keyboard.press("ControlOrMeta+Z")
    once(page, lambda: (spec.read_bytes(), csv.read_bytes()), lambda got: got == was)


def test_the_rows_of_a_schedule_stand_by_their_hour_and_go_to_its_end_when_they_are_switched_off(starter, page):
    go(page, starter, "activitysim.mandatory_tour_scheduling_work")
    name = page.locator(".sheet .row .tb").nth(1)
    title = name.locator(".tl").inner_text()
    name.click()
    assert not page.get_by_role("button", name="Move down").count()
    page.keyboard.press("ControlOrMeta+/")
    end = page.locator("section", has=page.locator(".bt", has_text="Switched off"))
    end.wait_for()
    assert end.locator(".tl").evaluate_all("(all) => all.map((e) => e.firstChild.data)") == [title]
    end.get_by_role("button", name="Switch on").click()
    end.wait_for(state="hidden")
    sees(page, "No changes", ".savebar")


@pytest.fixture
def half_hours(tmp_path):
    """A schedule that counts in half hours: 17 is half past eight, as a derived `clock` of the trips says."""
    package = tmp_path / "packages" / "p"
    (package / "models").mkdir(parents=True)
    for name, text in {
        "../../project.yaml": "name: small\nrun: [p]\n",
        "package.yaml": "package: p\nsteps:\n  - model: models/m.yaml\n",
        "entities.yaml": "entities:\n  zones: {key: zone_id}\n  tours: {key: tour_id}\n  trips:\n    key: trip_id\n"
        "    attrs: {depart: int}\n    derived: {clock: 'depart / 2'}\n    links: {origin: {to: zones}}\n",
        "models/m.yaml": "model: m\nunit: tours\nalternatives_from: tdd\nalternatives: [tdd]\nfiles: {tdd: tdd.csv}\n"
        "coefficients: m.csv\nutilities:\n  - p.late * (alt.start >= 17)\n",
        "models/m.csv": "name,index,value\nlate,,1\n",
        "models/tdd.csv": "start,end\n16,17\n16,18\n17,18\n18,19\n",
    }.items():
        (package / name).write_text(text, encoding="utf-8")
    yield from served(tmp_path)


def test_a_schedule_in_half_hours_has_the_clock_over_its_columns(half_hours, page):
    go(page, half_hours, "p.m")
    leaving = page.locator(".hc.mid")
    leaving.first.wait_for()
    assert leaving.all_inner_texts()[:3] == ["8", "8:30", "9"]


def test_a_comment_after_a_new_term_is_its_name(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Add a term").click()
    # pasted, or typed: neither a coefficient nor an open bracket is in the comment
    page.get_by_role("combobox", name="Formula").fill("p.b_pass * transit_pass * 2  # Has a pass (p.or two")
    assert page.get_by_role("textbox", name="Name of the term").input_value() == "Has a pass (p.or two"
    page.keyboard.press("Enter")
    sees(page, "Has a pass (p.or two", ".sheet .row.sel")
    assert "  - p.b_pass * transit_pass * 2  # Has a pass (p.or two\n" in spec.read_text(encoding="utf-8")


def test_a_term_gets_another_name_where_its_name_stands(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    was = spec.read_text(encoding="utf-8")
    go(page, app, "travel.tour_mode")
    page.locator('.row[data-term="3"] .ft').click()
    page.get_by_role("textbox", name="Name of the term").fill("Has a transit pass")
    page.keyboard.press("Enter")
    sees(page, "Has a transit pass", '.row[data-term="3"]')
    line = "  - p.b_pass * transit_pass"
    assert spec.read_text(encoding="utf-8") == was.replace(f"{line}\n", f"{line}  # Has a transit pass\n") != was


def test_a_term_that_is_saved_stays_open_with_two_spaces_in_a_text(app, page, city):
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="YAML", exact=True).click()
    page.get_by_role("button", name="Add a term").click()
    page.locator(".sheet textarea").fill("p.b_pass  * (chooser.band ==\n '20  to 30')  # Has a band")
    page.get_by_role("button", name="Add anyway").click()
    sees(page, "to 30", ".sheet .row.sel")
    page.get_by_role("button", name=re.compile("^Edit term ")).click()
    box = page.locator(".sheet textarea")
    assert box.input_value() == "p.b_pass * (chooser.band == '20  to 30')"
    box.fill("p.b_pass * (chooser.band == '20  to 35')")
    page.get_by_role("button", name="Save anyway").click()
    sees(page, "to 35", ".sheet .row.sel")
    text = (city / "packages/travel/models/tour_mode.yaml").read_text(encoding="utf-8")
    assert "  - p.b_pass * (chooser.band == '20  to 35')  # Has a band\n" in text


def test_a_run_is_started_followed_and_opened(app, page, city):
    go(page, app, "run")
    page.get_by_label("Save it as").fill("from_the_app")
    sees(page, "runs/from_the_app", ".r-saves")
    page.get_by_role("button", name="Start the run").click()
    page.get_by_role("heading", name="from_the_app finished").wait_for(timeout=90 * SECONDS)
    # each step has its time in the graph, and in the panel once it is picked
    row = page.get_by_role("button", name=re.compile("^tour mode,"))
    row.get_by_text(re.compile(r"^<?[\d.]+ s$")).wait_for()
    row.click()
    times = page.get_by_role("region", name="Its times")
    count = pl.read_csv(city / "runs/from_the_app/outputs/travel/summaries/tour_count.csv")["count"].item()
    assert "In from_the_app" in times.inner_text() and f"{count:,.0f}" in times.inner_text().split()
    page.get_by_role("button", name="Rows", exact=True).click()
    row.get_by_text(f"{count:,.0f}", exact=True).wait_for()
    page.get_by_role("button", name="See the results").click()
    page.get_by_role("heading", name="from_the_app").wait_for()
    page.get_by_text("The summary tables as they were written").click()
    table = page.locator("details.summary", has=page.get_by_text("tour_count", exact=True))
    table.locator("summary").click()
    assert table.locator("td").inner_text() == f"{count:,.0f}"
    page.get_by_role("button", name="Run details", exact=True).click()
    sees(page, "Nothing changed since")
    page.get_by_role("button", name="See the times on the graph").click()
    page.get_by_role("heading", name="from_the_app finished").wait_for()
    assert page.url.endswith("#run?of=from_the_app")
    assert json.loads((city / "runs/from_the_app/run.json").read_text(encoding="utf-8"))["status"] == "finished"


def test_a_policy_runs_with_the_year_that_it_starts_from_and_is_compared_with_it(app, page, city):
    dashboard_city.years(city, run=False)
    go(page, app, "run")
    page.get_by_label("2050_walks", exact=True).check()
    hint = page.get_by_text(
        "2050 has no run yet. Tick it too: it goes first, and Results says what 2050_walks changes there."
    )
    hint.wait_for()
    page.get_by_label("2050", exact=True).check()
    hint.wait_for(state="hidden")
    page.get_by_label("The project as it is").uncheck()  # it has a run
    page.get_by_role("button", name="Start 2 runs").click()
    page.get_by_role("button", name="Compare them").click(timeout=90 * SECONDS)
    page.get_by_role("heading", name=f"2050 and 2050_walks, {EACH_ITS_OWN}").wait_for()


def test_scenarios_told_to_start_from_a_run_are_compared_with_it(app, page, city):
    shutil.copytree(city / "runs" / "base", city / "runs" / "last_week")
    (city / "scenarios" / "shorter.yaml").write_text("extends: short_walks\nconstants: {walk_limit: 0.2}\n")
    go(page, app, "run")
    page.get_by_label("The project as it is").uncheck()
    for name in ("short_walks", "shorter"):
        page.get_by_label(name, exact=True).check()
    page.get_by_role("button", name="More settings").click()
    page.get_by_label("Scenarios start from").select_option("last_week")
    page.get_by_text("--base last_week").wait_for()
    page.get_by_role("button", name="Start 2 runs").click()
    page.get_by_role("button", name="Replace").click()
    page.get_by_role("button", name="Compare them").click(timeout=90 * SECONDS)
    page.locator(".clegend").first.wait_for()  # the numbers are there, and with them which run each stands beside
    page.get_by_role("heading", name="short_walks and shorter beside last_week", exact=True).wait_for()


def goes(folder: Path, lines: list[dict]) -> None:
    """Make a saved run one that this process is running, as far as `lines` of its progress."""
    now = datetime.now().isoformat()
    dashboard_city.edit_meta(folder, **process(), status="running", started=now, seconds=None)
    (folder / "steps.csv").unlink()
    (folder / "progress.jsonl").write_text(
        "\n".join(json.dumps({"at": now, **line}) for line in lines), encoding="utf-8"
    )


def test_runs_that_go_at_once_are_told_apart_and_say_their_blocks(app, page, city):
    def line(event: str, step: int, name: str, block: int | None = None, **more) -> dict:
        where = {"where": f"block {block}", "blocks": 2} if block else {"where": None}
        return {"event": event, "package": "travel", "step": step, "name": name, **where, **more}

    made = line("end", 1, "make_tours", seconds=2.5, rows=300)
    goes(shutil.copytree(city / "runs/base", city / "runs/one"), [made, line("start", 2, "tour_mode")])
    done = line("end", 2, "tour_mode", 1, seconds=1.0, rows=150)
    goes(shutil.copytree(city / "runs/base", city / "runs/two"), [made, done, line("start", 2, "tour_mode", 2)])
    row = page.get_by_role("button", name=re.compile("^tour mode,"))
    go(page, app, "run/travel.tour_mode?of=two")
    row.get_by_text("1/2", exact=True).wait_for()
    blocks = page.get_by_role("region", name="Its times").get_by_role("listitem")
    assert [" ".join(block.split()) for block in blocks.all_inner_texts()] == ["1 1.0 s", "2 running"]
    page.evaluate("""() => new MutationObserver((_, watch) => {  // the moment that the panel is of the other run, so is the graph
        if (!document.querySelector(".r-times")?.textContent.includes("In one")) return;
        watch.disconnect();
        window.along = [...document.querySelectorAll(".g-row[data-run=now]")].map((row) => row.textContent);
    }).observe(document.body, { childList: true, characterData: true, subtree: true })""")
    page.get_by_role("group", name="Whose times").get_by_role("button", name="one").click()
    page.get_by_role("region", name="Its times").get_by_text("In one").wait_for()
    along = page.evaluate("window.along")
    assert len(along) == 1 and along[0].startswith("tour mode")
    assert row.get_attribute("data-run") == "now" and not blocks.count()
    page.get_by_role("button", name="Stop one").wait_for()
    page.get_by_label("or of").select_option("base")  # one that ended, while the others go
    page.get_by_role("region", name="Its times").get_by_text("In base").wait_for()
    assert not page.get_by_role("button", name=re.compile("^Stop")).count()


def test_each_pass_of_a_loop_has_its_times(looped, page):
    project = folder_of(looped)
    assert main(["run", str(project), *dashboard_city.OPT]) == 0
    ended = pl.read_csv(project / "runs/base/steps.csv").filter(pl.col("name") == "tour_mode")
    go(page, looped, "run/travel.tour_mode?of=base")
    strip = page.get_by_role("group", name="Passes of the loop").get_by_role("button")
    strip.nth(1).wait_for()
    assert (
        strip.count() == 1 + len(ended) and "✓" in strip.last.inner_text()
    )  # all of them, and each; the last settled it
    times = page.get_by_role("region", name="Its times").get_by_role("row")
    assert times.count() == 1 + len(ended) + 1  # the heads, each pass, and the sum
    page.get_by_role("button", name="Close", exact=True).click()
    sees(page, f"The loop settled after {len(ended)} passes")
    strip.nth(2).click()
    assert strip.nth(2).get_attribute("aria-pressed") == "true"


def test_a_run_that_fails_says_where_and_why(app, page, city):
    steps = city / "packages/travel/steps.py"
    steps.write_text(steps.read_text(encoding="utf-8").replace("def make_tours(step):", "def make_tours(step):\n    raise ValueError('no roads')"), encoding="utf-8")  # fmt: skip
    go(page, app, "run")
    page.get_by_role("button", name="Start the run").click()
    page.get_by_role("heading", name="run-2 failed").wait_for(timeout=90 * SECONDS)
    assert "no roads" in words(page, "[role=alert]")
    row = page.get_by_role("button", name=re.compile("^make tours"))
    assert row.locator(".g-time").inner_text() == "failed"
    assert page.get_by_role("button", name=re.compile("^tour mode,")).get_attribute("data-run") == "never"
    page.get_by_role("button", name=re.compile("^What it prints")).click()
    page.locator(".console").get_by_text("no roads").first.wait_for()
    page.get_by_role("button", name="Open the step").click()
    assert words(page, "main h1") == "make_tours"


def ticks(page, *names: str) -> None:
    for name in names:
        page.get_by_role("checkbox", name=re.compile(f"^{name}")).check()


def test_what_is_ticked_goes_one_after_the_other_and_is_compared(app, page, city):
    go(page, app, "run")
    ticks(page, "short_walks")
    sees(page, "They go one after the other, while the app is open.")
    start, warning = page.get_by_role("button", name="Start 2 runs"), page.locator(".g-panel [role=alert]")
    start.click()  # both are saved already: it says what a second click deletes
    assert "saved in runs/base and runs/short_walks are deleted" in words(page, ".g-panel [role=alert]")
    page.get_by_role("button", name="Keep them all").click()
    warning.wait_for(state="detached")
    start.click()
    page.get_by_role("button", name="Replace these 2 runs").click()
    asked = page.get_by_role("region", name="The runs you asked for")
    asked.get_by_role("heading", name="0 of 2 done").wait_for()
    assert "waits" in asked.get_by_role("listitem").last.inner_text()
    asked.get_by_role("heading", name="All 2 finished").wait_for(timeout=90 * SECONDS)
    asked.get_by_role("button", name="base", exact=True).click()  # its times are on the graph
    page.get_by_role("heading", name="base finished").wait_for()
    assert page.url.endswith("#run?of=base")
    asked.get_by_role("button", name="Compare them").click()
    page.get_by_role("heading", name="short_walks beside base").wait_for()


@pytest.mark.parametrize("changes", ["the graph", "a constant"])
def test_the_form_of_a_run_stays_in_the_page_while_the_graph_is_read_again(app, page, city, changes):
    """The graph is asked for again after each edit. Were the form taken out and put back then, a click that the answer comes in
    the middle of would be lost, and so would the keyboard in a box."""
    go(page, app, "run")
    start, box = (
        page.get_by_role("button", name=re.compile("^Start the run")),
        page.get_by_role("textbox", name="Households"),
    )
    start.and_(page.locator(":enabled")).wait_for()
    file, was, now = {
        "the graph": ("packages/travel/package.yaml", "description: publishes", "description: tells"),
        "a constant": ("constants.yaml", "walk_limit: ", "walk_limit: 1"),
    }[changes]
    text = (city / file).read_text(encoding="utf-8")
    assert was in text
    box.press_sequentially("8")
    with page.expect_response(re.compile("/api/graph")), held_back(page, "/api/graph"):
        (city / file).write_text(text.replace(was, now), encoding="utf-8")
    page.wait_for_timeout(300)
    if changes == "the graph":
        page.get_by_role("button", name=re.compile("^accessibility, tells")).wait_for()
    page.keyboard.type("0")
    assert box.input_value() == "80"

    start.hover()
    with page.expect_response(re.compile("/api/graph")), held_back(page, "/api/graph"):
        (city / file).write_text(text, encoding="utf-8")
        page.mouse.down()
    page.wait_for_timeout(300)
    page.mouse.up()
    page.get_by_role("heading", name=re.compile("^run-2 ")).wait_for()


def test_a_constant_to_two_scenarios_run_with_three_seeds_with_no_file_opened(app, page, city):
    """An ordinary day in the app: change a constant and a coefficient, make two scenarios, run the project and both with
    three seeds, and see what each changes."""
    shutil.rmtree(city / "runs")
    shutil.rmtree(city / "scenarios")
    was = (city / CSV).read_bytes()
    screens = page.get_by_role("navigation", name="Screens")
    go(page, app, "project/constants")
    types(page, page.get_by_label("walk_limit", exact=True), "8")
    screens.get_by_role("button", name="Models").click()
    page.locator("aside").get_by_role("button", name="tour_mode").click()
    types(page, page.get_by_label(re.compile("^Constant, Shared ride")), "-1.25")

    screens.get_by_role("button", name="Scenarios").click()
    for name, limit in (("short_walks", "0.5"), ("long_walks", "20")):
        page.get_by_role("button", name="New scenario").click()
        page.get_by_label("Name of the scenario").fill(name)
        page.get_by_role("button", name="Make it").click()
        if name == "short_walks":  # the first change of all: which constant it is
            page.get_by_role("button", name="Change something", exact=True).click()
            page.get_by_role("button", name=re.compile("^walk_limit")).click()
        types(page, cell(page, "walk_limit", name), limit)

    screens.get_by_role("button", name="Run").click()
    ticks(page, "short_walks", "long_walks")
    page.get_by_role("textbox", name="Households").fill("80")
    page.get_by_role("textbox", name="Runs with other seeds").fill("3")
    page.get_by_role("button", name="Start 9 runs").click()
    asked = page.get_by_role("region", name="The runs you asked for")
    asked.get_by_role("heading", name="All 3 finished").wait_for(timeout=180 * SECONDS)
    asked.get_by_role("button", name="Compare them").click()
    page.get_by_role("heading", name="long_walks and short_walks beside base").wait_for()
    sees(page, "a clear change, with its range of chance")
    runs = page.get_by_role("region", name="Saved runs")
    assert runs.get_by_text("3 seeds").count() == 3

    read = lambda name: yaml.safe_load((city / name).read_text(encoding="utf-8"))
    assert read("constants.yaml") == {"walk_limit": 8}
    assert (city / CSV).read_bytes() == was.replace(b"asc,low,,,-1.5,", b"asc,low,,,-1.25,") != was
    assert read("scenarios/short_walks.yaml") == {"constants": {"walk_limit": 0.5}}
    assert read("scenarios/long_walks.yaml") == {"constants": {"walk_limit": 20}}


def test_stop_ends_what_goes_and_what_waits_for_it(app, page, city):
    steps = city / "packages/travel/steps.py"
    was = steps.read_text(encoding="utf-8")
    steps.write_text(was.replace("def make_tours(step):", "def make_tours(step):\n    import time\n    time.sleep(60)"), encoding="utf-8")  # fmt: skip
    shutil.rmtree(city / "runs")
    go(page, app, "run")
    ticks(page, "short_walks")
    page.get_by_role("button", name="Start 2 runs").click()
    row = page.get_by_role("button", name=re.compile("^make tours"))
    row.and_(page.locator("[data-run=now]")).wait_for(timeout=60 * SECONDS)
    page.get_by_role("button", name="Stop all 2").click()
    asked = page.get_by_role("region", name="The runs you asked for")
    asked.get_by_role("heading", name="1 stopped, 1 not started").wait_for(timeout=30 * SECONDS)
    page.get_by_role("button", name="Start a run").click()  # what was ticked is there still
    page.get_by_role("button", name="Start 2 runs").wait_for()


def test_the_form_of_a_run_says_what_it_would_do_before_it_does(app, page, city):
    (city / "scenarios" / "slip.yaml").write_text("descripton: a slip\n", encoding="utf-8")
    shutil.rmtree(city / "runs")
    go(page, app, "run")
    form, start = page.locator(".g-panel"), page.get_by_role("button", name=re.compile("^Start the run|^Tick what"))
    slip = page.get_by_role("checkbox", name=re.compile("^slip"))
    slip.wait_for()
    assert slip.is_disabled() and "did you mean 'description'" in form.inner_text()
    ticks(page, "short_walks")
    page.get_by_role("checkbox", name="The project as it is").uncheck()
    sees(page, "There is no run of the project as it is yet to compare with", ".g-panel")
    page.get_by_role("checkbox", name=re.compile("^short_walks")).uncheck()
    page.get_by_role("button", name="Tick what to run").wait_for()
    assert start.is_disabled()
    page.get_by_role("checkbox", name="The project as it is").check()
    page.get_by_role("textbox", name="Households").fill("many")
    sees(page, "Households: a number, a share such as 10%", ".g-panel [role=alert]")
    assert start.is_disabled()
    page.get_by_role("textbox", name="Households").fill("25%")
    page.get_by_role("textbox", name="Runs with other seeds").fill("3")
    page.get_by_role("button", name="Start 3 runs").wait_for()
    page.get_by_role("button", name="Memory, cores, checkpoints").click()
    page.get_by_role("textbox", name="Memory").fill("8")
    whole = lambda r: r.url.endswith("/api/run") and r.post_data_json.get("checkpoint") == "all"
    with page.expect_request(whole) as sent:
        page.get_by_label("Checkpoints").select_option("all")
    asked = sent.value.post_data_json
    assert (asked["sample"], asked["seeds"], asked["memory"]) == ("25%", "3", "8")


def test_a_click_on_start_waits_while_an_edit_is_looked_at(app, page, city):
    """After an edit the server is asked again what a run would do. That is held here, as long as a click takes."""
    go(page, app, "run")
    sees(page, "runs/run-2", ".r-saves")
    page.evaluate("""() => { const f = fetch; window.held = []; window.answers = 0; window.fetch = async (u, o) => {
        if (!(o && o.body && JSON.parse(o.body).dry)) return f(u, o);
        await new Promise((go) => held.push(go));
        const answer = await f(u, o); answers += 1; return answer; }; }""")
    edit = city / "packages/travel/models/tour_mode.csv"
    first, start = edit.read_text(encoding="utf-8"), page.get_by_role("button", name="Start the run")
    for cost in ("-0.8", "-0.9"):
        edit.write_text(first.replace("b_cost,,-0.35", f"b_cost,,{cost}"), encoding="utf-8")
        page.wait_for_function("held.length === 1")
        start.click(force=True)  # else Playwright itself would wait for the button
        if cost == "-0.8":  # the form is changed after the click: nothing starts by itself
            page.get_by_label("Households").fill("300")
            page.wait_for_function("held.length === 2")
        page.evaluate("held.splice(0).forEach((go) => go())")
        if cost == "-0.8":
            page.wait_for_function("answers === 2")
            assert not (city / "runs/run-2").exists()
    page.get_by_role("heading", name="run-2 finished").wait_for(timeout=90 * SECONDS)


def test_after_an_edit_only_what_changed_runs_again_and_stands_beside_the_run_it_came_from(app, page, city):
    from playwright.sync_api import expect

    go(page, app, "run")
    changed = page.get_by_role("radio", name=re.compile("^Only what changed"))
    changed.wait_for()
    assert changed.is_disabled()  # no saved run kept a place to carry on from
    page.get_by_role("button", name="Keep checkpoints in the next run").click()
    expect(page.get_by_label("Checkpoints")).to_have_value("all")
    sees(page, "runs/run-2", ".r-saves")
    page.get_by_role("button", name="Start the run").click()
    page.get_by_role("heading", name="run-2 finished").wait_for(timeout=90 * SECONDS)

    edit = city / "packages/travel/models/tour_mode.csv"
    edit.write_text(edit.read_text(encoding="utf-8").replace("b_cost,,-0.35", "b_cost,,-0.9"), encoding="utf-8")
    go(page, app, "results?base=run-2&show=how")
    page.get_by_role("button", name="Run only what changed").click()
    sees(page, "2 steps run again, from tour mode on", ".r-carry")
    assert "coefficients changed: tour_mode.csv" in words(page, ".g-panel")
    kept = page.get_by_role("button", name=re.compile("^make tours"))
    again = page.get_by_role("button", name=re.compile("^tour mode,"))
    assert (kept.get_attribute("data-run"), again.get_attribute("data-run")) == ("never", "again")
    sees(page, "runs/run-3", ".r-saves")
    page.set_viewport_size({"width": 390, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    page.set_viewport_size({"width": 1440, "height": 900})
    page.get_by_role("button", name="Run 2 steps again").click()
    page.get_by_role("heading", name="run-3 finished").wait_for(timeout=90 * SECONDS)
    sees(page, "1 step was taken from run-2. Its name is grey.", ".g-panel")
    assert kept.get_attribute("data-run") == "never" and again.get_attribute("data-run") == "done"
    page.get_by_role("button", name="Compare with run-2").click()
    page.get_by_role("heading", name="run-3 beside run-2").wait_for()


def test_a_run_that_stopped_is_carried_on_from_its_panel(app, page, city):
    steps = city / "packages/travel/steps.py"
    lacks = "def accessibility(step):\n    if (step.project.decl.root / 'no_roads').exists():\n        raise ValueError('no roads')"
    steps.write_text(steps.read_text(encoding="utf-8").replace("def accessibility(step):", lacks), encoding="utf-8")
    (city / "no_roads").touch()
    assert main(["run", str(city), "--name", "short", "--checkpoint", "all", *dashboard_city.OPT]) == 1
    go(page, app, "run?of=short")
    (city / "no_roads").unlink()
    page.get_by_role("button", name="Carry on from there").click()
    sees(page, "failed at accessibility. What it had done till then is not lost.", ".r-carry")
    page.get_by_role("button", name="Run 1 step again").click()
    page.get_by_role("heading", name="short-2 finished").wait_for(timeout=90 * SECONDS)
    sees(page, "2 steps were taken from short. Their names are grey.", ".g-panel")


def test_on_a_phone_the_first_run_can_be_started(app, page, city):
    shutil.rmtree(city / "runs")
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, app, "run")
    page.get_by_role("button", name="Start a run").click()
    page.get_by_role("button", name="Start the run").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth") == 390


def test_on_a_phone_the_form_of_a_run_opens_over_the_graph(app, page):
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, app, "run")
    row, start = (
        page.get_by_role("button", name=re.compile("^tour mode,")),
        page.get_by_role("button", name="Start the run"),
    )
    row.locator(".g-time").wait_for()
    assert not start.is_visible() and page.evaluate("document.documentElement.scrollWidth") == 390
    page.get_by_role("button", name="Start a run").click()
    start.wait_for()
    page.get_by_role("button", name="Close", exact=True).click()
    start.wait_for(state="hidden")
    row.click()
    page.get_by_role("region", name="Its times").wait_for()


def test_the_graph_draws_again_for_another_width_and_minds_no_height(app, page):
    """A height that changes again in the same frame is an error of the page, if something there watches it."""
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, app, "run")
    page.get_by_role("button", name=re.compile("^tour mode,")).locator(".g-time").wait_for()
    twice = """() => new Promise((done) => {
        const said = [], graph = document.querySelector(".g-draw"), under = document.createElement("div");
        const eye = new ResizeObserver(() => {
            if (!under.style.height) return;  // the first word, of the size as it is
            eye.disconnect();
            under.style.height = "80px";
            setTimeout(() => done(said), 100);
        });
        addEventListener("error", (e) => said.push(e.message));
        graph.parentElement.after(under);
        eye.observe(graph);
        setTimeout(() => { under.style.height = "40px"; }, 100);
    })"""
    assert page.evaluate(twice) == []
    page.evaluate("() => { document.querySelector('.g-cards').id = 'narrow'; }")
    page.set_viewport_size({"width": 1440, "height": 800})
    page.wait_for_function("() => document.querySelector('.g-cards:not(#narrow)')")


def test_on_a_phone_what_a_run_prints_takes_the_place_of_the_graph(app, page):
    page.set_viewport_size({"width": 402, "height": 620})  # an iPhone, less the bars of Safari
    go(page, app, "run/travel.tour_mode?of=base")
    step = page.get_by_role("region", name="What is picked")
    step.get_by_role("region", name="Its times").wait_for()
    graph, prints = page.locator(".g-draw"), page.get_by_role("button", name=re.compile("^What it prints"))
    page.get_by_role("button", name="Details").click()  # more than there is room for

    def box(of) -> tuple[float, float]:
        at = of.bounding_box()
        return at["y"], at["y"] + at["height"]

    assert box(graph)[1] - box(graph)[0] > 60  # some of its steps stay in sight
    assert box(graph)[1] <= box(step)[0] + 1 and box(step)[1] <= box(prints)[0] + 1
    graph.evaluate("e => { e.scrollTop = 40; }")
    before = graph.evaluate("e => e.scrollTop")
    prints.click()
    said = page.locator(".console")
    said.wait_for()
    assert not step.is_visible() and not graph.is_visible()
    assert box(said)[0] >= box(prints)[1] - 1 and box(said)[1] <= 621
    prints.click()  # nothing lies over it
    step.wait_for()
    assert graph.evaluate("e => e.scrollTop") == before


def test_on_a_phone_a_number_and_its_range_stay_inside_the_card(app, page):
    page.set_viewport_size({"width": 402, "height": 700})
    go(page, app, "results?base=base&runs=short_walks&show=chose&view=values")
    page.locator(".cbar .crange").first.wait_for()
    past = """() => [...document.querySelectorAll(".cbar .crange")].filter((e) =>
        e.getBoundingClientRect().right > e.closest(".cvalues").getBoundingClientRect().right + 1).map((e) => e.innerText)"""
    assert page.evaluate(past) == []


def test_on_a_phone_a_tap_on_a_name_shows_its_formula_and_a_second_writes_the_term(app, browser, city):
    window = browser.new_context(viewport={"width": 402, "height": 700}, has_touch=True)
    page = window.new_page()
    go(page, app, "travel.tour_mode")
    name, box = page.locator('.row[data-term="1"] .ft .pill', has_text="income scale"), page.get_by_role("tooltip")
    name.tap()
    box.wait_for()
    at = box.bounding_box()
    assert at["x"] >= 0 and at["x"] + at["width"] <= 402
    assert not page.get_by_role("dialog").count()
    name.tap()
    page.get_by_role("dialog", name="Term 2").wait_for()
    assert not box.count()
    window.close()


def test_the_formula_of_a_name_stays_when_the_step_is_read_again(app, browser, city):
    window = browser.new_context(viewport={"width": 402, "height": 700}, has_touch=True)
    page = window.new_page()
    go(page, app, "travel.tour_mode")
    name, box = page.locator('.row[data-term="1"] .ft .pill', has_text="income scale"), page.get_by_role("tooltip")
    name.tap()
    box.wait_for()
    page.evaluate("document.querySelector('.sheet').dispatchEvent(new Event('scroll'))")  # one that moved nothing
    with page.expect_response(lambda answer: "/api/step?" in answer.url):
        (city / CSV).write_text((city / CSV).read_text().replace("b_cost,,-0.35", "b_cost,,-0.15"))
    page.wait_for_function(
        "[...document.querySelectorAll('.sheet input')].some((one) => /^.0.15$/.test(one.value))"
    )  # as read
    assert box.count()
    name.tap()
    page.get_by_role("dialog", name="Term 2").wait_for()
    window.close()


def test_on_a_phone_a_term_is_written_on_a_page_of_its_own(app, browser, city):
    window = browser.new_context(viewport={"width": 402, "height": 700}, has_touch=True)
    page = window.new_page()
    go(page, app, "travel.tour_mode")
    page.locator('.row[data-term="3"] .ft .pill', has_text="transit pass").click()
    sheet = page.get_by_role("dialog", name="Term 4")
    sheet.wait_for()
    at = sheet.bounding_box()
    assert (at["x"], at["y"], at["width"], at["height"]) == (0, 0, 402, 700)
    page.keyboard.type("cars")
    sheet.get_by_role("option", name="cars").first.click()
    sheet.get_by_role("button", name="×", exact=True).click()  # a key of the page's own
    page.keyboard.type("hh.income_k")
    assert in_the_box(page) == "p.b_pass * hh.cars * hh.income_k"
    box = sheet.get_by_role("combobox", name="Formula")
    said = """e => [e.spellcheck, e.getAttribute("autocorrect"), e.getAttribute("autocapitalize")]"""
    assert box.evaluate(said) == [False, "off", "off"]
    touch = page.evaluate("matchMedia('(pointer: coarse)').matches")  # Firefox and a computer's WebKit may say no
    if touch:  # Safari zooms into less than 16
        assert box.evaluate("e => getComputedStyle(e).fontSize") == "16px"
    assert page.evaluate("document.documentElement.scrollWidth") == 402
    sheet.get_by_role("button", name="Save").click()
    sheet.wait_for(state="hidden")
    text = (city / "packages/travel/models/tour_mode.yaml").read_text(encoding="utf-8")
    assert "  - p.b_pass * hh.cars * hh.income_k\n" in text
    page.get_by_role("button", name="B bike dist").click()  # what can be done with it opens over the bar, not behind it
    page.wait_for_function("""() => {
        const [tools, bar] = [".det .tools", ".savebar"].map((css) => document.querySelector(css).getBoundingClientRect());
        return tools.bottom <= bar.top;
    }""")
    window.close()


def test_on_a_phone_the_top_of_results_uses_the_whole_width(app, page):
    page.set_viewport_size({"width": 402, "height": 700})
    go(page, app, "results?base=base&runs=short_walks&show=chose")
    save = page.get_by_role("button", name="Save these tables")
    save.wait_for()
    title, under = page.locator(".ctitle").bounding_box(), save.bounding_box()
    assert title["width"] == pytest.approx(page.locator(".ctell").bounding_box()["width"], abs=1)
    assert under["x"] == pytest.approx(title["x"], abs=1) and under["y"] >= title["y"] + title["height"]
    assert page.locator(".fold b").evaluate("e => e.getClientRects().length") == 1  # its name is on one line


@pytest.fixture
def lacking(tmp_path):
    """A project whose one input file is not there, with the command that brings it."""
    entities = "entities:\n  zones: {key: zone_id, attrs: [area]}\n"
    step = "  - {python: steps.nothing, reads: [zones.area], writes: [log]}\n"
    write_project(tmp_path, "", entities, step, code="def nothing(step):\n    pass\n")
    (tmp_path / "project.yaml").write_text(
        "run: [travel]\ninputs: {zones: {file: zones.csv}}\n"
        "fetch: {the zones: {files: [zones.csv], command: get-zones --all}}\n",
        encoding="utf-8",
    )
    yield from served(tmp_path)


def test_a_file_that_is_not_there_is_said_before_a_run_until_it_comes(lacking, page, tmp_path):
    go(page, lacking, "run")
    note = page.get_by_role("status").filter(has_text="Before a run")
    note.get_by_text("Missing: inputs/zones.csv.").wait_for()
    assert "get-zones" not in note.inner_text()
    note.get_by_role("button", name="Get it").click()
    note.get_by_text("get-zones --all", exact=True).wait_for()  # shown before it runs
    start = page.get_by_role("button", name="Start the run")
    assert start.is_disabled()
    (tmp_path / "inputs").mkdir()
    (tmp_path / "inputs" / "zones.csv").write_text("zone_id,area\n1,2.5\n", encoding="utf-8")
    note.wait_for(state="detached")  # with no reload
    start.click(trial=True)  # which waits until it can be pressed: what would run is asked again first


def test_get_it_runs_the_command_after_one_more_question(lacking, page, tmp_path):
    (tmp_path / "get.py").write_text(
        "import pathlib, sys\nto = pathlib.Path(sys.argv[1])\nto.mkdir(exist_ok=True)\n"
        "whole = pathlib.Path(__file__).with_name('ready').exists()\n"
        "(to / 'zones.csv').write_bytes(b'zone_id,area\\n1,2.5\\n' if whole else b'zone')\n"
        "sys.exit(None if whole else 'the site is down')\n",
        encoding="utf-8",
    )
    project = tmp_path / "project.yaml"
    said = project.read_text(encoding="utf-8")
    project.write_text(said.replace("get-zones --all", "'{python} {here}/get.py {inputs}'"), encoding="utf-8")
    go(page, lacking, "project/data")
    get = page.get_by_role("button", name="Get it")
    get.click()
    page.get_by_role("group", name="Run this command?").get_by_text("from project.yaml").wait_for()
    page.get_by_role("button", name="Cancel").click()
    get.click()
    page.get_by_role("button", name="Run it").click()
    wrong = page.get_by_role("alert").filter(has_text="The command could not get the zones.")
    wrong.get_by_text("the site is down").wait_for()
    wrong.get_by_text("It left inputs/zones.csv, which may not be whole.").wait_for()
    wrong.get_by_role("button", name="Remove it").click()
    (tmp_path / "ready").touch()
    go(page, lacking, "run")
    get.click()
    page.get_by_role("button", name="Run it").click()
    page.get_by_role("status").filter(has_text="Got the zones: 19 bytes in").wait_for()
    page.get_by_role("status").filter(has_text="Before a run").wait_for(state="detached")
    page.get_by_role("button", name="Start the run").click(trial=True)


def test_two_runs_are_compared_for_everyone_and_for_a_part(app, page, city):
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_role("heading", name="short_walks beside base").wait_for()
    sees(page, "Only tables of fewer than 500 rows changed")

    def walks(where: str) -> str:
        """Who walks in base, as the panel says it; counted here from the tables the run saved."""
        tours = dashboard_city.tours(city / "runs/base").filter(pl.sql_expr(where))
        return f"{100 * dashboard_city.shares(tours, 'mode')['walk']:.1f}%"

    panel = page.locator("section[aria-label='Choice models'] > *", has=page.get_by_role("heading", name="tour_mode"))
    walk = panel.get_by_role("row", name=re.compile("^Walk"))
    assert walks("true") in walk.inner_text()
    page.get_by_label("Saved segment").select_option("low_income")
    page.get_by_role("heading", name="short_walks beside base for low_income").wait_for()
    page.wait_for_function("!document.querySelector('.cresult.cdim')")
    assert walks("income < 60000") in walk.inner_text() and walks("true") != walks("income < 60000")
    assert "f.households=income" in page.url


def test_what_each_change_of_a_scenario_did(app, page, city):
    """Results, "Effect of each change": the runs that tell the changes apart are made on a click, and each change has its share."""
    file = city / "scenarios/pricing.yaml"
    file.write_text("constants: {walk_limit: 0.5}\ncoefficients:\n  tour_mode: {b_cost: -1}\n")
    assert main(["run", str(city), "--scenario", "pricing", *dashboard_city.OPT]) == 0
    go(page, app, "results?base=base&runs=short_walks")
    pick(page, "tour_mode", "Choice models")
    assert tabs(page) == ["Choices", "Alternatives", "Map"]  # it changes one thing
    go(page, app, "results?base=base&runs=pricing")
    pick(page, "tour_mode", "Choice models")
    page.get_by_role("button", name="Effect of each change").click()
    page.get_by_role("heading", name="What did each of the two changes do?").wait_for()
    sees(
        page, "That takes 4 runs. 3 of them are there, so one is still to be made"
    )  # short_walks is one of its changes alone
    page.get_by_role("button", name="Find out").click()
    page.get_by_role("heading", name="Making the runs that tell the two changes apart").wait_for()
    steps = page.locator(".wf li")
    steps.first.wait_for(timeout=60 * SECONDS)

    page.get_by_label("The result to show").select_option(label="Walk")
    page.locator(".cparts p", has_text="Walk: ").wait_for()
    assert "pricing" in shown_alone(page, page.locator(".cparts"))
    walk = [
        dashboard_city.tours(city / "runs" / name).filter(pl.col("mode") == "walk").height
        for name in ("base", "pricing")
    ]
    shown = [int(text.replace(",", "").replace("\u2212", "-")) for text in page.locator(".wf-says b").all_inner_texts()]
    assert [shown[0], shown[-1]] == walk and abs(sum(shown[:-1]) - walk[1]) <= 2  # each is rounded by itself

    page.get_by_text("Name the changes, or put some together").click()
    page.get_by_label("The name of b_cost: -1").fill("dearer trips")
    page.get_by_role("button", name="Save the names").click()
    page.locator(".wf-name", has_text="Dearer trips").wait_for()  # and no run is made again for it
    assert "dearer trips: coefficients.tour_mode.b_cost" in file.read_text()

    page.set_viewport_size({"width": 402, "height": 709})
    wide = "document.querySelector('.main').scrollWidth <= document.querySelector('.main').clientWidth"
    page.wait_for_function(wide)

    (city / "constants.yaml").write_text("walk_limit: 8\n")  # the base is of another project now
    page.reload()
    page.get_by_role("heading", name="Run the project again first").wait_for()


def test_a_run_is_ticked_alone_or_beside_others(app, page, city):
    """The project as it is becomes the base, whichever was ticked first; a run alone shows its values, not a change."""
    half = shutil.copytree(city / "runs/short_walks", city / "runs/half")
    dashboard_city.edit_meta(half, status="stopped")
    (half / "steps.csv").unlink()
    title, runs = page.locator(".ctitle h1"), page.get_by_role("region", name="Saved runs")

    def shows(name: str, ticked: list[str]) -> None:
        title.get_by_text(name, exact=True).wait_for()
        assert [box.get_attribute("value") for box in runs.get_by_role("checkbox", checked=True).all()] == ticked

    go(page, app, "results")
    page.wait_for_function("document.querySelector('.ctitle h1')?.innerText === 'short_walks beside base'")
    runs.get_by_label("Tick base").click()
    shows("short_walks", ["short_walks"])
    page.get_by_role("group", name="What the charts show").get_by_role("button", name="Values").wait_for()
    page.get_by_role("button", name="Change", exact=True).wait_for(state="hidden")  # once the numbers are of one run
    runs.get_by_label("Tick base").click()
    page.wait_for_function("document.querySelector('.ctitle h1')?.innerText === 'short_walks beside base'")
    page.get_by_role("button", name="Change", exact=True).wait_for()
    runs.get_by_role("button", name=re.compile("^base")).click()  # its name: that run only
    shows("base", ["base"])
    runs.get_by_label("Tick base").click()
    page.get_by_role("heading", name="No run is ticked").wait_for()
    page.go_back()
    shows("base", ["base"])
    # one that did not finish can't be ticked, and shows how far it got
    assert runs.get_by_label("Tick half").is_disabled()
    runs.get_by_role("button", name=re.compile("^half")).click()
    sees(page, "This run did not finish")
    page.get_by_role("cell", name="make_tours").wait_for()
    assert page.locator(".cdecisions button").all_inner_texts() == ["Run details"]


EACH_ITS_OWN = "each beside the one it starts from"
TOPS = (
    "(those) => [...document.querySelectorAll(those)].map((e) => e.getBoundingClientRect().top)"  # how far down each is
)


def test_each_run_stands_beside_the_one_that_its_scenario_starts_from(future, page):
    titled = lambda name: page.get_by_role("heading", name=name, exact=True).wait_for()
    go(page, future, "results?base=base&runs=2050,2050_walks,short_walks")
    titled(f"3 runs, {EACH_ITS_OWN}")
    sees(page, "2050 has other households than base, 120 instead of 80.")
    page.get_by_role("group", name="What the charts show").get_by_role("button", name="Table").click()
    table = page.locator(".cpanel", has=page.get_by_role("heading", name="tour_mode", exact=True)).locator("thead")
    heads = table.inner_text().replace("\u200b", "").split()  # a name may go on in the next line after its _
    assert heads == ["mode", "base", "2050", "short_walks", "2050", "2050_walks"]
    # one base for all of them, and back; the old numbers stay where they are until the new ones are there
    with held_back(page, r"/api/dashboard\?"):
        before = page.evaluate(TOPS, ".cwho .btn, .chomes, .cresult")
        page.get_by_label("Compared with").select_option("base")
        titled("3 runs beside base")
        sees(page, "Working out")
        assert page.evaluate(TOPS, ".cwho .btn, .chomes, .cresult") == before
    sees(page, "2050 and 2050_walks have other households than base, 120 instead of 80.")
    page.reload()
    titled("3 runs beside base")
    page.get_by_label("Compared with").select_option(label="the one each starts from")
    titled(f"3 runs, {EACH_ITS_OWN}")
    # a policy without the year that it starts from stands beside the base, and says what is missing
    # (a tick of the saved runs follows the address, which comes a moment after the click: `uncheck` looks too early)
    page.get_by_label("Tick 2050", exact=True).click()
    titled("2050_walks and short_walks beside base")
    page.locator(".rsince", has_text="2050_walks starts from 2050.").get_by_role("button", name="Tick it too").click()
    titled(f"3 runs, {EACH_ITS_OWN}")


def test_a_scenario_of_a_study_stands_beside_the_one_that_it_starts_from(future, page):
    go(page, future, "results?base=base&runs=limits")
    sees(page, "limits: 2050 has other households than limits, 120 instead of 80.")
    assert page.locator(".chomes .mono").all_inner_texts() == ["limits: 2050", "limits"]
    beside = [
        " ".join(line.replace("\u200b", "").split()) for line in page.locator(".clegend > span").all_inner_texts()
    ]
    assert "limits: 2050 beside base" in beside and "limits: 2050_walks beside limits: 2050" in beside


def test_a_map_and_the_roads_are_of_the_run_that_it_stands_beside(future, page):
    go(page, future, "results?base=base&runs=2050,2050_walks&show=map&of=2050_walks")
    page.get_by_role("article", name="Map").get_by_text("2050_walks beside 2050").wait_for()
    pick(page, "Roads")
    which, side = page.get_by_role("group", name="Which run"), page.locator(".cnet-side")
    which.get_by_role("button", name="2050_walks").click()
    page.get_by_role("button", name="Change from 2050").wait_for()
    side.get_by_text("\u221220% distance driven over the whole day").wait_for()
    assert not page.get_by_text("other households than").count()
    which.get_by_role("button", name="2050", exact=True).click()
    side.get_by_text("+100% distance driven over the whole day").wait_for()
    sees(page, "2050 has other households than base, 120 instead of 80.")


def test_the_seeds_of_a_run_are_listed_when_it_is_the_one_shown(app, page, city):
    dashboard_city.seeds_of(city, "often", {0: city / "runs/base", 1: city / "runs/short_walks"})
    runs = page.get_by_role("region", name="Saved runs")
    seed = runs.get_by_role("button", name=re.compile("^seed_1"))
    go(page, app, "results?base=often&runs=short_walks")
    runs.get_by_role("button", name=re.compile("^often.*2 seeds", re.DOTALL)).wait_for()
    assert not seed.count()
    runs.get_by_label("Tick short_walks").click()
    seed.click()  # that seed only, with its brothers still beside it
    page.locator(".ctitle h1").get_by_text("often/seed_1", exact=True).wait_for()
    assert seed.count() and not runs.get_by_role("checkbox", checked=True).count()


def test_how_two_runs_went_stands_side_by_side(app, page, city):
    steps = pl.read_csv(city / "runs/base/steps.csv")
    go(page, app, "results?base=base&runs=short_walks&show=how")
    each = page.locator("section", has=page.get_by_role("heading", name="Every step"))
    each.get_by_role("columnheader", name="short_walks").wait_for()
    each.get_by_role("button", name="Rows").click()
    rows = steps.filter(pl.col("name") == "tour_mode")["rows"].item()
    assert each.get_by_role("row", name=re.compile("^tour_mode")).inner_text().split()[1:3] == [f"{rows:,}"] * 2
    csv = city / CSV
    csv.write_bytes(csv.read_bytes().replace(b"asc,low,,,-1.5,", b"asc,low,,,-1.25,"))
    page.get_by_role("row", name=re.compile("^Out of date")).get_by_text("step").first.click()
    sees(page, "tour_mode coefficients changed")


def test_the_run_tab_shows_a_study_that_goes_as_one(app, page, city):
    folder = dashboard_city.drawn(city, draws=1, scenarios=[], moved=[])
    meta = json.loads((folder / "study.json").read_text(encoding="utf-8"))
    meta["runs"] = {
        "base_000": {"status": "finished", "seconds": 1.0, "peak_gb": 0.1},
        "base_001": {"status": "running"},
    }
    meta |= {
        "status": "running",
        "started": datetime.now().astimezone().isoformat(),
        **process(),
    }  # this process stands for the study's
    (folder / "study.json").write_text(json.dumps(meta), encoding="utf-8")
    go(page, app, "run?of=base")  # another run than the one that goes: a button says it runs, and goes there
    who = page.locator(".r-who select")
    back = page.get_by_role("button", name="limits is running: show it")
    back.click()
    sees(page, "1 of 2 runs", ".r-bar")
    sees(page, "running", ".r-bar")
    page.locator(".r-bar").get_by_role("button", name="Stop").wait_for()
    assert sorted(who.locator("option").all_inner_texts()) == ["base", "limits (study)", "short_walks"]  # no run of it
    who.select_option("base")
    back.wait_for()
    shutil.rmtree(city / "runs" / "short_walks")
    (folder / "study.json").write_text(json.dumps(meta | {"status": "finished", "pid": 0}), encoding="utf-8")
    go(
        page, app, "run?of=limits/base_001"
    )  # one run of it: the menu is still there to leave it, with base alone beside it
    page.locator(".r-who select").select_option("base")


def test_a_study_alone_stands_beside_its_own_run_of_the_project(app, page, city):
    dashboard_city.drawn(city, draws=2)
    go(page, app, "results?base=limits")
    page.wait_for_function("document.querySelector('.ctitle h1')?.innerText === 'limits'")
    page.get_by_role("heading", name="What is uncertain").wait_for()
    runs = page.get_by_role("region", name="Saved runs")
    runs.get_by_label("Tick base").click()
    page.wait_for_function("document.querySelector('.ctitle h1')?.innerText === 'limits beside base'")
    runs.get_by_label("Tick base").click()
    page.wait_for_function("document.querySelector('.ctitle h1')?.innerText === 'limits'")


@pytest.mark.parametrize(("look", "open_"), [("chose", ""), ("chose", "&open=tour_mode"), ("could", "")])
def test_the_results_keep_still_while_new_numbers_are_worked_out(app, page, look, open_):
    """Else the answer moves what is under the mouse, and a click that it comes in the middle of is lost."""
    with held_back(page, r"/api/dashboard\?"):
        go(page, app, f"results?base=base&runs=short_walks&show={look}{open_}")
        sees(page, "Working out")
        before = page.evaluate(TOPS, ".ctitle, .cwhole")
    page.locator(".cresult").wait_for()
    assert page.evaluate(TOPS, ".ctitle, .cwhole") == before
    clear = page.get_by_role("button", name="Clear filters")
    with held_back(page, r"/api/dashboard\?"):
        page.get_by_label("Saved segment").select_option("low_income")
        clear.hover()
        before = page.evaluate(TOPS, ".cwho, .rlooks, .ctell, .cask, .cresult")
        page.mouse.down()
        sees(page, "Working out")
        assert page.evaluate(TOPS, ".cwho, .rlooks, .ctell, .cask, .cresult") == before
    page.wait_for_function("!document.querySelector('.cresult.cdim')")
    assert page.evaluate(TOPS, ".cwho, .rlooks, .ctell, .cask, .cresult") == before
    page.mouse.up()
    clear.wait_for(state="detached")


def test_a_limit_added_to_a_filter_leaves_its_other_end_as_it_was(app, page):
    """The segment has income < 60000, which 60000 itself is not in."""
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_label("Saved segment").select_option("low_income")
    page.get_by_role("heading", name="short_walks beside base for low_income").wait_for()  # the page is drawn again
    page.get_by_role("button", name="Change the filter income < 60000").click()
    page.get_by_role("textbox", name="From").fill("20000")
    page.get_by_text("income >= 20000 and income < 60000").wait_for()
    page.get_by_role("textbox", name="to", exact=True).fill("50000")
    page.get_by_role("button", name="Apply filter").click()
    page.get_by_role("button", name="Change the filter income >= 20000 and income < 50000").wait_for()


def test_a_whole_model_says_who_chose_an_alternative_why_and_if_only_one_thing_changed(app, page, city):
    """The numbers are those of tests/test_ui_whole_model.py; here: that each control asks for the right ones, and that the address
    keeps them."""
    tours = dashboard_city.tours(city / "runs" / "base")
    go(page, app, "results?base=base&show=could&open=tour_mode&f.households=income%3E%3D60000")
    page.get_by_role("button", name="Show all").click()
    page.get_by_role("link", name="Walk", exact=True).click()  # from an option of Results, with its filters
    alternatives = page.get_by_role("group", name="Alternative")
    chosen = lambda: " ".join(alternatives.locator("[aria-pressed=true]").inner_text().split())
    page.get_by_role("heading", name="Who chose Walk").wait_for()
    sees(page, f"{tours.filter(pl.col('income') >= 60_000).height} tours kept", ".wm-of")
    page.get_by_role("button", name="Remove the filter income>=60000").click()
    page.wait_for_function("n => document.querySelector('.wm-of').innerText == `${n} tours`", arg=tours.height)
    walked = tours.filter(pl.col("mode") == "walk").height
    assert chosen() == f"Walk {100 * walked / tours.height:.0f}% {walked}"

    alternatives.get_by_role("button", name="Train").click()
    page.get_by_role("heading", name="Who chose Train").wait_for()
    page.locator(".wm-g", has_text="120,000 and over").click()
    rich = tours.filter(pl.col("income") >= 120_000)
    share, every = (f"{100 * (rows['mode'] == 'train').mean():.0f}%" for rows in (rich, tours))
    page.get_by_role("heading", name=f"Why {share}, not {every}").wait_for()
    page.locator(".wm-steps").wait_for()
    page.reload()  # the address has it all
    page.get_by_role("heading", name=f"Why {share}, not {every}").wait_for()
    steps = page.locator(".wm-step")
    assert steps.first.inner_text().split() == ["Everyone", every]
    assert " ".join(steps.last.inner_text().split()) == f"Income: 120,000 and over {share}"
    page.locator("button.wm-step", has_text="B cost").first.click()
    sees(page, "b_cost", ".wm-terms")

    page.get_by_role("button", name="Income", exact=True).click()
    page.get_by_role("heading", name="If only Income changed").wait_for()
    page.get_by_role("img", name="Train: ").wait_for()
    page.reload()
    page.get_by_role("img", name="Train: ").wait_for()
    page.locator(".wc-pick", has_text="Bike").click()
    page.get_by_role("img", name="Bike: ").wait_for()
    page.get_by_role("heading", name="Who chose Bike").wait_for()

    page.get_by_role("button", name="+ Filter").click()
    page.get_by_role("button", name="Tours", exact=True).wait_for()
    page.get_by_role("button", name="Households", exact=True).click()
    page.get_by_role("button", name="Write it yourself").click()
    page.get_by_role("textbox", name="Written like").fill("cars == 0")
    page.get_by_role("button", name="Apply filter").click()
    sees(page, f"{tours.filter(pl.col('cars') == 0).height} tours kept")


def test_on_a_phone_why_comes_into_view_when_a_group_is_picked(app, page):
    page.set_viewport_size({"width": 390, "height": 700})
    go(page, app, "explain/base/model/tour_mode")
    page.locator(".wm-steps").wait_for()
    held = []
    # a large run takes seconds: the place is shown before the answer
    page.route("**/model/why?*", lambda route: held.append(route))
    page.locator(".wm-g", has_text="Three cars").click()
    sees(page, "Working out")
    page.wait_for_function("() => document.querySelector('.wm-why').getBoundingClientRect().top < 100")
    held[0].continue_()
    page.locator(".wm-steps").wait_for()
    assert page.evaluate("document.querySelector('.wm-why').getBoundingClientRect().top") < 500
    assert page.evaluate("document.documentElement.scrollWidth") == 390


def test_a_choice_of_a_household_has_its_own_curve(app, page):
    go(page, app, "explain/base/1")
    page.locator(".hh-panel button", has_text="Tour mode").first.click()
    page.get_by_role("heading", name="If only ").wait_for()
    sees(page, "as it is, ")
    for heading in ("What was available", "Why this and not ", "If only "):
        section = page.locator(".hh-panel section", has=page.get_by_role("heading", name=heading))
        assert heading in shown_alone(page, section)
    page.get_by_role("link", name="Who else chose ").click()
    page.get_by_role("heading", name="Who chose ").wait_for()


@pytest.fixture
def first_page(tmp_path, monkeypatch):
    """The app in a folder that holds a project and ActivitySim's configs, and is no project itself."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    copy_city(tmp_path / "city")
    make_configs(tmp_path / "asim" / "configs")
    yield from served(tmp_path)


def test_the_first_page_imports_a_project_and_opens_another(tmp_path, first_page, page):
    page.goto(first_page.url)
    page.get_by_text("Projects that you open are listed here").wait_for()
    asim = page.get_by_role("form", name="From ActivitySim")
    asim.get_by_role("button", name="Browse: Configs folder").click()
    use = asim.get_by_role("button", name="Use this folder")
    asim.get_by_role("button", name="asim", exact=True).click()
    asim.get_by_text("This folder has no settings.yaml").wait_for()
    assert use.is_disabled()
    asim.get_by_role("button", name="configs ActivitySim configs").click()
    use.and_(page.locator(":enabled")).click()
    picked = asim.get_by_label("Configs folder", exact=True).input_value()
    assert Path(picked).expanduser() == tmp_path / "asim" / "configs"
    assert asim.get_by_role("alert").count() == 0  # a click on a folder sends nothing
    asim.get_by_label("Name").fill("ours")
    asim.get_by_role("button", name="Import it").click()
    made = page.get_by_role("region", name="ours is made")
    made.get_by_text("1 row left to write by hand").wait_for()
    made.get_by_text("@df.age.rank()").wait_for()
    made.get_by_role("link", name="Open the project").click()
    page.get_by_text("Before a run").wait_for()
    assert page.title() == "ours · choicegraph"

    page.get_by_role("link", name="Projects").click()
    page.get_by_role("button", name="ours today").wait_for()
    page.get_by_role("button", name="Another folder…").click()
    page.get_by_role("button", name="city project").click()
    page.get_by_role("button", name="Open this project").click()
    page.get_by_text("✓ No problems found").wait_for()
    page.go_back()
    page.get_by_role("button", name="Take ours off this list").click()
    page.get_by_role("button", name="ours today").wait_for(state="hidden")

    mine = page.get_by_role("form", name="From a starter")
    mine.get_by_role("radio", name="A project of mine").check()
    mine.get_by_label("Project", exact=True).fill("city")
    mine.get_by_label("Name").fill("city")
    mine.get_by_role("button", name="Make it").click()
    mine.get_by_role("alert").get_by_text("already exists").wait_for()
    mine.get_by_label("Name").fill("tram_city")
    mine.get_by_role("button", name="Make it").click()
    page.get_by_text("extends ../city").wait_for()
    assert "extends: ../city" in (tmp_path / "tram_city/project.yaml").read_text()


def test_what_people_could_choose_beside_what_they_chose(app, page, city):
    """The shares are those of the server, which tests/test_could_choose.py counts; here: that they are in the right cells."""
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_role("heading", name="short_walks beside base").wait_for()
    pick(page, "tour_mode", "Choice models")
    page.get_by_role("button", name="Alternatives", exact=True).click()
    card = page.get_by_role("article", name="tour_mode")
    row = lambda name: re.split(r"\s+", card.get_by_role("row", name=re.compile(f"^{name}")).inner_text())
    page.get_by_role("button", name="Save these tables").wait_for(state="hidden")
    card.get_by_role(
        "row", name=re.compile("^Auto")
    ).wait_for()  # a nest, with its options under it once they are asked for
    assert "show=could" in page.url
    card.get_by_role("button", name="Show all").click()

    def expected(run: str, where: str = "true") -> tuple[str, ...]:
        """Who could drive alone in a run and who did, counted from its tables by the rule of the spec."""
        tours = dashboard_city.tours(city / "runs" / run).filter(pl.sql_expr(where))
        could = tours.filter(pl.col("age") >= 17, pl.col("cars") > 0, pl.col("has_licence").cast(pl.Boolean))
        took = tours.filter(pl.col("mode") == "drive_alone")
        shares = [100 * part.height / tours.height for part in (could, took)]
        return tuple(f"{share:.{0 if share >= 10 else 1}f}%" for share in shares)

    def shows(run: str, where: str = "true") -> None:
        for text in expected(run, where):
            card.get_by_role("row", name=re.compile("^Drive alone")).get_by_text(text, exact=True).first.wait_for()

    shows("base")
    assert row("Drive alone")[2:4] == list(expected("base"))  # for everyone, the first group
    page.get_by_role("button", name="short_walks", exact=True).click()
    shows("short_walks")
    page.get_by_label("Saved segment").select_option("low_income")
    shows("short_walks", "income < 60000")
    page.get_by_label("Group by").select_option("households.cars")
    card.get_by_role("columnheader", name=re.compile("^One car")).wait_for()
    page.get_by_role("button", name="10%+", exact=True).click()
    card.get_by_role("columnheader", name="Chosen when 10% or more").wait_for()
    for part in ("of=short_walks", "by=households.cars", "likely=10", "f.households=income"):
        assert part in page.url
    page.reload()
    card.get_by_role("columnheader", name=re.compile("^One car")).wait_for()  # the address has it all
    page.get_by_role("button", name="Choices", exact=True).click()
    page.get_by_role("heading", name="short_walks beside base for low_income").wait_for()


def test_the_last_click_is_the_one_that_is_answered(app, page):
    """The answer of a click that was taken back comes after it, and is not shown."""
    # effects run long after the page is drawn, as on a slow machine: the answer comes in between
    page.add_init_script(
        "const ring = setTimeout; window.setTimeout = (fn, ms = 0, ...more) => ring(fn, ms + 150, ...more)"
    )
    late: list = []
    page.route(re.compile("dashboard/could.*likely=5"), lambda route: late.append(route))
    go(page, app, "results?base=base&show=could")
    card = page.get_by_role("article", name="tour_mode")
    card.get_by_role("columnheader", name="Chosen when available").wait_for()
    numbers = card.locator("tbody").inner_text()
    with page.expect_request(re.compile("dashboard/could.*likely=5")):  # it is dimmed before it has asked
        page.get_by_role("button", name="5%+", exact=True).click()
    page.wait_for_function("document.querySelector('.cresult.cdim')")
    page.get_by_role("button", name="any", exact=True).click()
    page.wait_for_function("!document.querySelector('.cresult.cdim')")
    with page.expect_response(re.compile("likely=5")):
        late[0].continue_()
    page.wait_for_timeout(500)  # it is drawn, if it is
    assert card.get_by_role("columnheader", name="Chosen when available").is_visible()
    assert card.locator("tbody").inner_text() == numbers
    assert not page.locator(".cresult.cdim").count()


def test_a_summary_that_is_open_makes_way_for_a_decision(app, page):
    go(page, app, "results?base=base&show=could&open=tour_periods")
    page.get_by_role("article", name="tour_mode").wait_for()


@pytest.fixture(scope="module")
def greys(tmp_path_factory):
    """A project with a decision that Alternatives cannot show, and a table that a map cannot."""
    models = dict(day_project.MODELS)
    models["workplace_location.yaml"] = models["workplace_location.yaml"].replace("od.MINUTES", "od.DIST")
    models["summaries.yaml"] = "summaries:\n  each_age: {python: steps.each_age, reads: [persons.age]}\n"
    code = 'def each_age(persons):\n    return persons.group_by("age").len().sort("age")\n'
    root = day_project.make(tmp_path_factory.mktemp("greys") / "project", models=models, code=code)
    day_project.skims(root, also="DIST")
    day_project.run(root)
    yield from served(root)


@pytest.mark.parametrize(
    ("look", "tab", "name", "why"),
    [
        ("could", "Alternatives", "workplace_location", "it chooses among the zones"),
        ("map", "Map", "each_age", "it is worked out by Python code"),
    ],
)
def test_a_choice_model_has_only_the_tabs_that_can_show_it(greys, page, look, tab, name, why):
    go(page, greys, f"results?base=base&show={look}")
    page.locator(".cdecisions .step[aria-current=true]").wait_for()  # the first that can be shown so
    assert tab in tabs(page)
    pick(page, name, "Choice models")
    page.wait_for_url(lambda url: f"open={name}" in url and "show=" not in url)  # what they chose instead
    page.get_by_role("article", name=name).wait_for()
    assert tab not in tabs(page) and tabs(page)[0] == "Choices"
    go(page, greys, f"results?base=base&show={look}&open={name}")  # an address says why not
    page.locator("section.cstate").filter(has_text=why).wait_for()
    page.get_by_role("button", name="Choices", exact=True).click()
    page.get_by_role("article", name=name).wait_for()


def test_the_distance_bands_of_a_zone_choice_are_picked_on_the_page(greys, page):
    """The shares are those of tests/test_distance_bands.py; here: that each box is sent, kept in the address and checked."""
    go(page, greys, "results?base=base&open=workplace_location")
    bands = page.get_by_role("group", name="Distance bands")
    bands.get_by_role("button", name="Even steps").click()
    card = page.get_by_role("article", name="workplace_location")
    card.get_by_text("45 to 50").wait_for()
    bands.get_by_label("Maximum").fill("4")
    bands.get_by_label("Maximum").press("Tab")
    step = bands.get_by_label("Step")
    step.fill("2")  # at once: the first change may still be on its way
    step.press("Enter")
    card.get_by_text("2 to 4").wait_for()
    card.get_by_text(">4", exact=True).wait_for()
    page.wait_for_url(lambda url: "d.workplace_location=0,4,2" in url)
    step.fill("0.01")
    page.get_by_role("alert").filter(has_text="more than 50 bands").wait_for()
    page.reload()
    page.get_by_role("article", name="workplace_location").get_by_text("2 to 4").wait_for()
    bands.get_by_role("button", name="Standard").click()
    bands.get_by_label("Step").wait_for(state="detached")
    page.wait_for_url(lambda url: "d.workplace_location" not in url)


def test_where_a_run_differs_from_its_base_on_a_map(app, page, city):
    """The numbers are those of the server, which tests/test_where_it_changed.py counts; here: that they are in the right places."""
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_role("heading", name="short_walks beside base").wait_for()
    pick(page, "tour_mode", "Choice models")
    page.get_by_role("button", name="Map", exact=True).click()
    card = page.get_by_role("article", name="Map")
    page.get_by_role("combobox", name=re.compile("^Count")).select_option('["walk"]')
    card.get_by_role("heading", name="Tours: Walk").wait_for()

    def lost(where: str = "true") -> list[tuple[int, int]]:
        """The homes' zones by how many fewer tours are on foot, counted from the tables that the runs saved."""
        each = []
        for run in ("base", "short_walks"):
            tours = dashboard_city.tours(city / "runs" / run).filter(pl.sql_expr(where), pl.col("mode") == "walk")
            each.append(dict(tours["home_zone"].value_counts().iter_rows()))
        was, now = each
        changes = {zone: now.get(zone, 0) - was.get(zone, 0) for zone in was | now}
        return [(zone, n) for zone, n in changes.items() if n]

    def shows(where: str = "true") -> None:
        total = sum(n for _, n in lost(where))
        card.locator(".cmap-total").get_by_text(f"\u2212{-total}", exact=True).wait_for()
        rows = card.get_by_role("listitem")
        for zone, n in lost(where):
            row = rows.filter(has=page.get_by_text(f"Zone {zone}", exact=True))
            assert f"{n:+d}".replace("-", "\u2212") in row.inner_text()

    if (more := card.get_by_role("button", name=re.compile("^Show all"))).count():
        more.click()
    shows()
    page.get_by_label("Saved segment").select_option("low_income")
    shows("income < 60000")
    zone = lost("income < 60000")[0][0]
    row = card.get_by_role("listitem").get_by_role("button", name=re.compile(rf"^Zone {zone}\b"))
    row.click()
    card.get_by_role("status").get_by_text(f"Zone {zone}").wait_for()  # what is there in both runs
    assert row.get_attribute("aria-pressed") == "true"
    page.get_by_role("button", name="Percent").click()
    page.wait_for_url(re.compile("unit=percent"))
    card.locator(".cmap-total").get_by_text("%").first.wait_for()
    page.get_by_label("By zone of").select_option("persons.work_zone")
    card.get_by_text("by zone of work zone").wait_for()
    page.reload()
    card.get_by_text("by zone of work zone").wait_for()  # the address has it all
    page.get_by_role("checkbox", name="short_walks").uncheck()
    page.get_by_role("heading", name="base for low_income", exact=True).wait_for()  # a run alone has its own numbers
    card.get_by_role("heading", name="The most").wait_for()


@pytest.mark.parametrize("width", [1280, 390])
def test_who_gains_is_told_by_group_and_by_where_they_live(tolled, page, width):
    """The numbers are those of tests/test_benefits.py; here: that the screen has them, in the right places."""
    said = Board(folder_of(tolled)).gains("base", ["toll"], run="toll", by=("households", "cars"))
    page.set_viewport_size({"width": width, "height": 900})
    go(page, tolled, "results?base=base&runs=toll")
    pick(page, "Who gains")
    card = page.get_by_role("article", name="Who gains")
    card.get_by_role(
        "heading", name=f"Households lose ${-said['total']['money']['value']:.2f} a day on average"
    ).wait_for()
    card.get_by_role("columnheader", name="Income", exact=True).wait_for()
    page.get_by_label("Group by").select_option("households.cars")
    card.get_by_role("columnheader", name="Cars").wait_for()
    rows = card.locator("tbody tr")
    for row, group in zip(rows.all(), said["groups"], strict=True):
        money, minutes = group["money"]["value"], group["minutes"]["value"]
        assert row.get_by_role("rowheader").inner_text().split() == [
            group["label"],
            f"{group['rows']:.0f}",
            "households",
        ]
        cells = [c.inner_text() for c in row.get_by_role("cell").all()]
        assert cells[-3:-1] == [amount(money, 2, "$"), amount(minutes, 0 if abs(minutes) >= 10 else 1)]
    assert page.evaluate("document.documentElement.scrollWidth") == width

    page.get_by_role("button", name="On a map", exact=True).last.click()
    card.get_by_role("listitem").filter(has_text="Zone").first.wait_for()
    page.get_by_label("Show").select_option("district")
    page.wait_for_url(re.compile("area=district"))
    page.reload()  # the address has it all
    card.get_by_role("listitem").filter(has_text="District").first.wait_for()
    assert page.evaluate("document.documentElement.scrollWidth") == width


def test_who_gains_names_what_its_amounts_do_not_count(tolled, page):
    go(page, tolled, "results?base=base&runs=retired&show=gains")
    page.get_by_role("heading", name="Who gains can't be told").wait_for()
    page.get_by_text("only other steps read retire_at").wait_for()
    assert page.get_by_text("neither gain nor lose").count() == 0
    go(page, tolled, "results?base=base&runs=both&show=gains")
    card = page.get_by_role("article", name="Who gains")
    card.get_by_role("heading", name=re.compile(r"^Households lose \$")).wait_for()
    card.get_by_text("retire_at is not in these numbers").wait_for()


def test_who_gains_says_so_where_money_and_minutes_go_different_ways(tolled, page):
    def turned(route):
        said = route.fetch().json()
        if "total" in said:
            said["total"]["minutes"]["value"] = 1.164
        route.fulfill(json=said)

    page.route(re.compile("/gains"), turned)
    go(page, tolled, "results?base=base&runs=toll&show=gains")
    card = page.get_by_role("article", name="Who gains")
    card.get_by_role("heading", name=re.compile(r"^Households lose \$")).wait_for()
    assert "+1.2" in card.inner_text().split()
    card.get_by_text("So all of them together lose money here, but gain time.").wait_for()


def test_who_gains_needs_a_scenario_beside_the_base(tolled, page):
    go(page, tolled, "results?base=base&show=gains")
    page.get_by_role("heading", name="Nothing to compare").wait_for()


def test_who_gains_is_not_listed_where_no_model_says_what_a_dollar_is(app, page):
    go(page, app, "results?base=base&runs=short_walks&show=gains")  # an address from elsewhere shows what they chose
    page.get_by_role("heading", name="short_walks beside base").wait_for()
    assert page.locator(".cwhole [aria-current=true]").inner_text() == "Overview"
    assert not page.get_by_role("button", name="Who gains").count()


def amount(x: float, digits: int, sign: str = "") -> str:
    said = f"{abs(x):.{digits}f}"
    return f"{'' if float(said) == 0 else chr(0x2212) if x < 0 else '+'}{sign}{said}"


def test_zones_put_together_have_one_outline_and_the_point_of_the_zone_in_their_middle(app, page):
    """Three squares in a row, of which the first two are one area; the third is in none."""
    go(page, app, "results")
    made = page.evaluate(
        """async () => {
          const { joined } = await import("/static/zone-areas.js"), square = (x) => [[x, 0, x + 10, 0, x + 10, 10, x, 10]];
          const zones = { points: { x: [5, 15, 25], y: [5, 6, 5] }, shapes: [square(0), square(10), square(20)], credit: "me" };
          return [joined(zones, [0, 0, -1], ["West"]), joined({ ...zones, shapes: null }, [0, 0, 0], ["All"])];
        }"""
    )
    both, dots = made
    assert both["names"] == ["West", ""] and both["points"] == {"x": [5, 25], "y": [5, 5]} and both["credit"] == "me"
    [outline] = both["shapes"][0]
    corners = {tuple(outline[i : i + 2]) for i in range(0, len(outline), 2)}
    assert corners == {(0, 0), (10, 0), (20, 0), (20, 10), (10, 10), (0, 10)} and len(outline) == 12
    assert dots["shapes"] is None and dots["points"] == {"x": [15], "y": [6]}


def test_zones_whose_shapes_are_of_larger_ones_are_drawn_as_those(app, page):
    go(page, app, "results")
    drawn, whole, cut = page.evaluate(
        """async () => {
          const { drawnOf, canJoin } = await import("/static/zone-areas.js"), ring = [[0, 0, 10, 0, 10, 10, 0, 10]];
          const places = { ids: [11, 12, 13], names: ["", "", ""], points: { x: [5, 5, 25], y: [5, 5, 5] }, shapes: [ring, null, ring],
            larger: { said: "TAZ", ids: [1, 2], of: [0, 0, 1] } };
          const { zones, at, of } = drawnOf(places);
          return [{ names: zones.names, x: zones.points.x, at: [...at], of }, canJoin(places, [4, 4, 5]), canJoin(places, [4, 5, 5])];
        }"""
    )
    assert drawn == {
        "names": ["TAZ 1", "TAZ 2"],
        "x": [5, 25],
        "at": [[11, 0], [12, 0], [13, 1]],
        "of": [[11, 12], [13]],
    }
    assert whole and not cut  # an area may not cut through a larger zone


def test_what_the_roads_and_the_lines_carry(app, page, city):
    """The numbers are those of network_runs.py; the second run has twice as many."""
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_role("heading", name="short_walks beside base").wait_for()
    whole = page.get_by_role("navigation", name="Whole run").get_by_role("button")
    assert whole.all_inner_texts() == ["Overview", "Run details"]  # no run put its trips on a network
    for run, scale in {"base": 1, "short_walks": 2}.items():
        network_runs.assigned(city / "runs" / run, scale)
    network_runs.places(city)
    page.reload()
    page.locator(".cwhole .cnum").first.wait_for()  # the change of the day's total, which the map opens on
    assert [" ".join(row.split()) for row in whole.all_inner_texts()] == [
        "Overview",
        "Roads +100%",
        "Transit +100%",
        "Run details",
    ]
    side, table = page.locator(".cnet-side"), page.locator(".cnet-table")
    pick(page, "Transit")
    side.get_by_text("+100% boardings over the whole day").wait_for()
    pick(page, "Roads")
    side.get_by_text("+100% distance driven over the whole day").wait_for()
    assert page.locator(".cdecisions:not(.cwhole) .step").count() == 4  # the choice models stay in the list
    go(page, app, "results?base=base&runs=short_walks&show=roads")
    side.get_by_text("1.1 km of road at least 90% full in AM").wait_for()  # link 1; PM has no more
    page.get_by_role("button", name="PM", exact=True).click()
    side.get_by_role("button", name="Road 2").click()  # 800 vehicles then
    rows = lambda: [" ".join(row.split()) for row in table.locator("tbody tr").all_inner_texts()]
    side.get_by_role("heading", name="Road 2").wait_for()
    assert rows() == [
        "AM 200 20% full 400 40% full +100%",
        "PM 800 110% full 1,600 220% full +100%",
        "Whole day 1,000 110% full 2,000 220% full +100%",
    ]
    page.reload()
    side.get_by_role("heading", name="Road 2").wait_for()  # the address has it all
    side.get_by_text("It takes 3.0 minutes in PM in both runs.").wait_for()
    page.get_by_role("button", name="Change from base").click()
    side.get_by_role("button", name="Close").click()
    side.get_by_text("+100% distance driven in PM").wait_for()
    page.get_by_role("button", name="Transit", exact=True).click()
    page.get_by_role("button", name="Whole day").click()
    side.get_by_text("+100% boardings over the whole day").wait_for()
    side.get_by_role("button", name="b1").click()
    side.get_by_role("heading", name="b1").wait_for()
    assert rows() == ["AM 40 80 +100%", "PM 20 40 +100%", "Whole day 60 120 +100%"]
    side.get_by_role("img", name="base: at most 45 riders; short_walks: at most 90 riders").wait_for()


def test_the_card_of_a_road_says_which_piece_of_its_row_it_is(app, page, city, monkeypatch):
    for run, scale in {"base": 1, "short_walks": 2}.items():
        network_runs.assigned(city / "runs" / run, scale)
    links = city / "runs" / "short_walks" / "outputs" / "roads" / "links.parquet"
    less = pl.when(pl.col("link_id") == 3).then(pl.col("volume") * 0.75).otherwise("volume")
    pl.read_parquet(links).with_columns(less).write_parquet(links)
    network_runs.places(city)
    names = pl.DataFrame({"link_id": list(network_runs.NAMES), "name": list(network_runs.NAMES.values())})
    monkeypatch.setattr(Roads, "_file", lambda self, table, key: names if table == "links" else None)
    go(page, app, "results?base=base&runs=short_walks&show=roads&see=change&time=AM")
    side, table = page.locator(".cnet-side"), page.locator(".cnet-table")
    row = side.get_by_role("button", name="Main Street east")
    assert " ".join(row.inner_text().split()) == "Main Street east +78% +519 vehicles on 2.7 km"
    row.click()
    within = side.locator(".cnet-within")
    within.wait_for()
    said = "This piece, 1.1 km +100% Whole road, 2.7 km +78%"
    assert " ".join(within.inner_text().split()) == said
    assert within.locator("path").first.get_attribute("d").count("M") == 2  # the shape of both links
    assert table.locator("tbody tr").first.inner_text().split()[-1] == "+100%"  # of link 1 alone
    go(page, app, "results?base=base&runs=short_walks&show=roads&see=change&time=AM&pick=link:2")
    side.get_by_role("heading", name="Main Street west").wait_for()
    assert not side.locator(".cnet-within").count()  # a link that is a row by itself


def test_a_row_of_a_validation_map_is_quiet_up_to_its_limit_and_strong_past_twice_it(app, page):
    page.goto(app.url)
    found = page.evaluate("""async () => {
        const { judged, strength } = await import("/static/validation-maps.js");
        const m = { kind: "shares", limits: { geh: null, tolerance: 0.02, rmse_limit: null } };
        const row = (gap) => ({ use: true, gap, tolerance: 0.02, inside: null });
        return judged(m, [0.02, -0.0201, 0.04, 0.041].map(row)).rows.map(strength);
    }""")
    assert found == [0, 1, 1, 2]


def test_who_uses_the_roads_and_the_lines(app, page, city):
    go(page, app, "results?base=base&runs=short_walks&show=roads")
    side = page.locator(".cnet-side")
    for run, scale in {"base": 1, "short_walks": 2}.items():
        network_runs.assigned(city / "runs" / run, scale)
        network_runs.used(city / "runs" / run, scale)
    network_runs.places(city)
    page.reload()
    page.get_by_role("button", name="Who uses it").click()
    side.get_by_text("37% of the distance that residents drive in AM").wait_for()
    rows = lambda: [" ".join(row.split()) for row in side.locator("ol li").all_inner_texts()]
    assert rows() == [
        "Road 1 50% up to 450 vehicles on 1.1 km"
    ]  # road 3 has their usual share, and of road 2 too few trips are sampled
    side.get_by_role("button", name="Road 1").click()
    who = side.locator(".cnet-who").first
    who.wait_for()
    shares = [" ".join(row.split()) for row in who.locator("tbody tr").all_inner_texts()]
    assert shares == [
        "1 all roads 37% 50% 38 to 62% 50% 38 to 62%",
        "2 all roads 63% 50% 38 to 62% 50% 38 to 62%",
    ]  # Wilson's range of 90 sampled trips / 1.5
    nobody = "import('./static/compare-roads.js').then(m => m.likely(0, 45).map(x => Math.round(1000 * x)))"
    assert page.evaluate(nobody) == [0, 114]  # none of 30 can still be 11%
    page.reload()
    who.wait_for()  # the address has it all
    page.get_by_label("Group").select_option("Shopping")
    side.get_by_role("button", name="Close").click()
    side.get_by_text("Shopping: 25% of the distance that residents drive in AM").wait_for()
    page.get_by_role("button", name="Transit", exact=True).click()
    side.get_by_text("Shopping: 25% of all boardings in AM").wait_for()
    side.get_by_role("button", name="b1").click()
    side.get_by_text("Who uses it in AM").wait_for()
    page.get_by_role("button", name="PM", exact=True).click()
    side.get_by_text("Only about 20 sampled trips use it, too few to say who they are.").wait_for()


def test_where_no_line_has_enough_sampled_trips_it_says_so_and_offers_the_whole_day(app, page, city):
    network_runs.assigned(city / "runs" / "base")
    network_runs.used(city / "runs" / "base")
    users = city / "runs" / "base" / "outputs" / "roads" / "transit_users.parquet"
    pl.read_parquet(users).with_columns(pl.col("sampled") / 2).write_parquet(users)  # at most 25 in PM
    network_runs.places(city)
    page.emulate_media(color_scheme="dark")
    go(page, app, "results?base=base&show=roads&what=transit&see=who&time=PM")
    side, key = page.locator(".cnet-side"), page.locator(".ckeys")
    side.get_by_text("no line has as many in PM").wait_for()
    key.get_by_text("Too few sampled trips to tell on any line").wait_for()
    assert not key.get_by_text("Their share").count()
    faint = key.locator(".cnet-kinds i").evaluate("i => getComputedStyle(i).backgroundColor")
    assert faint == "rgb(63, 66, 79)"  # as on the map: neither the white of the light look nor as dark as the ground
    side.get_by_role("button", name="Show the whole day").click()
    side.get_by_role("button", name="b1").wait_for()
    key.get_by_text("Their share").wait_for()


def test_where_those_live_who_use_a_road(app, page, city, monkeypatch):
    network_runs.assigned(city / "runs" / "base")
    network_runs.used(city / "runs" / "base")
    network_runs.places(city, ", zones: inputs/zones.geojson")
    shape(city, {401 + i: (i, -1, i + 1, 2) for i in range(3)})
    network_runs.followed(monkeypatch, (401, 402, 403))
    go(page, app, "results?base=base&show=roads&time=AM&pick=link:1")
    side = page.locator(".cnet-side")
    side.get_by_role("button", name="Show where they live").click()
    side.get_by_role("heading", name="Where those who drive on Road 1 live").wait_for()
    side.get_by_text("about 450 vehicles of residents, from 45 sampled trips").wait_for()
    rows = lambda: [" ".join(row.split()) for row in side.locator("ol li").all_inner_texts()]
    assert rows() == [
        "Zone 401 44% about 200, from 20 sampled trips",
        "Zone 403 33% about 150, from 15 sampled trips",
        "Zone 402 22% about 100, from 10 sampled trips",
    ]
    page.locator(".cask-one select").first.select_option("1")
    side.get_by_text("about 350 vehicles of residents, from 35 sampled trips").wait_for()
    page.reload()
    side.get_by_text("about 350 vehicles of residents, from 35 sampled trips").wait_for()  # the address has it all
    page.get_by_role("button", name="PM", exact=True).click()
    side.get_by_text("Only about 6 sampled trips of them use it in PM, too few to say where they live.").wait_for()
    side.get_by_role("button", name="Back to Road 1").click()
    side.get_by_role("heading", name="Road 1").wait_for()


def test_the_two_ways_of_a_street_lie_side_by_side_and_the_pointer_finds_each(app, page):
    """Two links between the points 0, 0 and 100, 0, in a window of 200 by 100 pixels around their middle."""
    go(page, app, "results")
    got = page.evaluate(
        """async () => {
          const { drawing, network } = await import("/static/network-map.js"), went = [];
          const its = network({ x: [0, 100, 50], y: [0, 0, 40] }, [0, 1, 0], [1, 0, 2]), v = { x: 50, y: 0, k: 1, w: 200, h: 100 };
          const look = (i) => i === 2 ? null : { size: 1, colour: "#000", over: 0 };
          const lines = drawing(its, { look, says: (i) => `link ${i}`, go: (i) => went.push(i) });
          const at = (x, y, slack = 0) => { const it = lines.at(v, x, y, slack); if (it) it.go(); return it && it.says; };
          return [its.box, [...its.long], at(100, 54), at(100, 46), at(100, 90), at(75, 25), at(100, 65, 8), went];
        }"""
    )
    box, long, right, left, far, hidden, finger, went = got
    assert box == [0, 0, 100, 40] and long[:2] == [100, 100]
    assert (right, left) == ("link 0", "link 1")  # to the east on the south side, and to the west on the north side
    assert far is None and hidden is None and finger == "link 0" and went == [0, 1, 0]


def test_a_run_made_again_under_its_name_is_compared_again(app, page, city):
    """What is shown of it stays while it is made, though it is no finished run then."""
    answers: list[str] = []
    page.on("response", lambda r: answers.append(r.url.partition("/api/")[2].partition("?")[0]))

    def answered(what: str) -> None:
        """Wait until this question has an answer, since they were last cleared."""
        for _ in range(PATIENCE // 100):
            if what in answers:
                break
            page.wait_for_timeout(100)
        assert what in answers
        page.wait_for_timeout(200)  # it is drawn

    def change() -> str:
        """By how much more of short_walks walk, counted here from the tables the runs saved."""
        a, b = (dashboard_city.shares(dashboard_city.tours(city / "runs" / r), "mode") for r in ("base", "short_walks"))
        return f"{100 * (b.get('walk', 0) - a['walk']):+.1f}".replace("-", "\u2212")

    go(page, app, "results?base=base&runs=short_walks")
    walk = page.locator("#panel-tour_mode").get_by_role("row", name=re.compile("^Walk"))
    was = change()
    walk.get_by_text(was).first.wait_for()
    page.get_by_text("The line of a run is chance alone").wait_for()
    go(page, app, "results?base=base")  # a run alone says what the ranges of its own numbers are
    page.get_by_text("The thin line at the end of a bar is chance alone").wait_for()
    go(page, app, "results?base=base&runs=short_walks")
    walk.get_by_text(was).first.wait_for()
    page.get_by_text("Roads, transit and the trips in the matrices").click()
    page.get_by_text("These runs have none of these.").wait_for()
    (city / "scenarios/short_walks.yaml").write_text("constants: {walk_limit: 4}\n")
    answers.clear()
    answered("dashboard")
    dashboard_city.edit_meta(city / "runs/short_walks", status="running")
    answers.clear()
    answered("dashboard/runs")
    assert "is gone" not in page.inner_text("body") and was in walk.inner_text()
    answers.clear()
    assert main(["run", str(city), "--scenario", "short_walks", *dashboard_city.OPT]) == 0
    assert change() != was
    walk.get_by_text(change()).first.wait_for()
    answered("dashboard/beside")  # and so are the tables below, which stay open
    page.get_by_text("These runs have none of these.").wait_for()


def test_an_edit_that_makes_a_run_stale_shows_on_the_open_results(app, page, city):
    go(page, app, "results?base=base&show=how")
    sees(page, "Nothing changed since")
    csv = city / CSV
    csv.write_bytes(csv.read_bytes().replace(b"asc,low,,,-1.5,", b"asc,low,,,-1.25,"))
    sees(page, "tour_mode coefficients changed")


def test_a_row_of_a_study_opens_on_every_run_behind_it(app, page, city):
    dashboard_city.drawn(city)
    go(page, app, "results?base=base&runs=limits")
    card = page.locator("details", has=page.get_by_role("heading", name="What is uncertain"))
    card.wait_for(timeout=60 * SECONDS)  # each of its 16 runs is compared first, over 10 s on a slow machine
    limit = card.get_by_role("row", name=re.compile("^walk_limit"))
    assert "9, from 4 to 12" in limit.inner_text()
    page.get_by_role("button", name="Open tour_mode").click()
    panel = page.locator("#panel-tour_mode")
    walk = panel.get_by_role("button", name="Walk").first
    walk.click()
    runs = page.get_by_role("region", name=re.compile("^Walk in every run"))
    runs.wait_for()
    assert runs.locator("s").count() == 16  # a dot for each draw of the project, and of the scenario
    own = runs.locator("li", has_text="walk_limit").first.inner_text()
    assert "8 draws" in runs.inner_text() and "+" in own and "row=" in page.url
    page.get_by_role("button", name="Values").click()  # the same row, by its values
    shares = [
        dashboard_city.shares(dashboard_city.tours(city / f"runs/limits/runs/base_{k:03d}"), "mode")["walk"]
        for k in range(1, 9)
    ]
    low, high = (f"{100 * x:.1f}" for x in (min(shares), max(shares)))
    sees(page, f"{low} to {high}%", "#panel-tour_mode")
    page.reload()  # the address keeps the row that is open
    runs.wait_for()
    walk.click()
    runs.wait_for(state="detached")
    assert "row=" not in page.url


def test_the_page_keeps_still_while_a_study_is_read(app, page, city):
    """It takes seconds, and a click on what is below it would miss, or tick another run."""
    dashboard_city.drawn(city, draws=2)
    go(page, app, "results?base=base")
    page.locator(".cresult").wait_for()
    tops = """() => ["[aria-label='Tick short_walks']", ".cwhole", ".cwho"]
        .map((what) => document.querySelector(what).getBoundingClientRect().top)"""
    with held_back(page, r"/api/dashboard\?"):
        page.get_by_label("Tick limits").click()
        sees(page, "Working out")
        before = page.evaluate(tops)
    sees(page, "What is uncertain")
    assert page.evaluate(tops) == before


def settled(page) -> None:
    """Wait until what was picked or typed is in the file."""
    page.wait_for_function("() => !/saving…/i.test(document.body.innerText)")


def test_a_constant_is_changed_added_and_taken_back_on_the_project_tab(app, page, city):
    file = city / "constants.yaml"
    text = "fuel: 18.29   # cents a kilometre\nwait: {1: 5.5, 2: 9.5}\n"
    file.write_text(text, encoding="utf-8")
    go(page, app)
    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Project").click()
    page.get_by_role("heading", name="Input tables", exact=True).wait_for()
    page.get_by_role("complementary").get_by_role("button", name="Constants and options").click()
    page.get_by_role("heading", name="Constants and options").wait_for()
    fuel = page.get_by_label("fuel", exact=True)
    fuel.fill("20")
    fuel.press("Enter")
    page.get_by_role("button", name="Undo fuel").wait_for()
    assert file.read_text(encoding="utf-8") == text.replace("18.29", "20")

    page.get_by_role("button", name="Add a constant").click()
    page.keyboard.type("wait")
    sees(page, "There is a constant wait already.")
    assert page.get_by_role("button", name="Add", exact=True).is_disabled()
    page.keyboard.type("_long")
    page.get_by_label("number or list", exact=True).fill("0.4")
    page.get_by_label("unit and meaning", exact=True).fill("hours")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Undo wait_long").wait_for()
    assert file.read_text(encoding="utf-8").endswith("wait_long: 0.4  # hours\n")
    page.reload()
    assert page.get_by_label("wait[2]", exact=True).input_value() == "9.5"
    page.get_by_role("button", name="Show changes").click()
    sees(page, "2 numbers changed", ".savebar")
    page.get_by_role("button", name="Revert this page", exact=True).click()
    sees(page, "Everything is back as it was", ".savebar")
    once(page, fuel.input_value, lambda v: v == "18.29")  # the page reads its settings again after the bar says so
    assert file.read_text(encoding="utf-8") == text


@pytest.fixture
def filed(tmp_path):
    """A project that reads its tables from files: it has a household file whose columns have other names."""
    yield from served(filecity.make(tmp_path))


def nothing_to_the_side(page) -> bool:
    return page.locator("html").evaluate("e => e.scrollWidth - e.clientWidth") <= 1


def test_a_household_file_with_other_column_names_is_matched_and_run_with_no_file_opened(filed, page):
    root = folder_of(filed)
    go(page, filed, "project/data")
    sees(page, "Missing: inputs/households.parquet or .csv")
    file = page.get_by_label("File of Households")
    file.fill("my_households.csv")
    file.press("Enter")
    sees(page, "0 of 4 columns matched")
    columns = page.get_by_role("table", name="Columns of Households")
    columns.get_by_role("button", name="Use the 4 that look right").click()
    sees(page, "All 4 columns matched", ".stable.open")
    assert page.get_by_label("Column for home_zone").input_value() == "home_taz"
    said = "households: {file: my_households.csv, rename: {hhno: hh_id, hh_income: income, autos: cars}"
    assert said in (root / "project.yaml").read_text(encoding="utf-8")
    page.wait_for_selector(".fits")  # check has looked: no problems found

    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Run").click()
    page.get_by_label("Save it as").fill("first")
    page.get_by_role("button", name="Start the run").click()
    page.get_by_role("heading", name="first finished").wait_for(timeout=90 * SECONDS)
    assert json.loads((root / "runs/first/run.json").read_text(encoding="utf-8"))["status"] == "finished"


def test_run_leads_to_the_data_check_which_says_what_it_found(app, page):
    from playwright.sync_api import expect

    go(page, app, "run")
    page.get_by_role("link", name="Check the input data first").click()
    card = page.get_by_role("region", name="Check the data")
    card.get_by_role("button", name="Check the data").click()
    expect(card.get_by_role("status")).to_contain_text("No problems in the data", timeout=90 * SECONDS)
    expect(card.get_by_role("button", name="Check again")).to_be_visible()


@pytest.mark.parametrize("width", [1280, 390])
def test_columns_are_matched_one_by_one_and_taken_back(filed, page, width):
    root = folder_of(filed)
    before = (root / "project.yaml").read_text(encoding="utf-8")
    page.set_viewport_size({"width": width, "height": 844})
    go(page, filed, "project/data")
    file = page.get_by_label("File of Households")
    file.fill("my_households.csv")
    file.press("Enter")
    page.get_by_role("button", name="Use autos for cars").click()
    sees(page, "1 of 4 columns matched")
    page.get_by_label("Column for income").select_option("autos")  # which leaves cars with none
    page.wait_for_function("() => document.querySelector('[aria-label=\"Column for cars\"]').value === ''")
    assert "rename: {autos: income}" in (root / "project.yaml").read_text(encoding="utf-8")
    assert nothing_to_the_side(page)
    page.get_by_role("button", name="More about this file").click()
    page.get_by_label("Comment lines start with").fill("#")
    page.get_by_label("Comment lines start with").press("Enter")
    page.get_by_role("button", name="Undo Comment lines start with").wait_for()
    assert "comment: '#'" in (root / "project.yaml").read_text(encoding="utf-8") and nothing_to_the_side(page)
    page.get_by_role("button", name="Undo Households").click()
    sees(page, "inputs/households.csv is not there yet.")
    assert (root / "project.yaml").read_text(encoding="utf-8") == before


def test_skims_are_read_times_a_number_and_a_command_is_added(filed, page):
    root = folder_of(filed)
    before = (root / "project.yaml").read_text(encoding="utf-8")
    go(page, filed, "project/skims")
    page.get_by_role("button", name="Scale some skims").click()
    page.locator("input:focus").wait_for()
    page.keyboard.type("*_fare")
    page.get_by_label("Number", exact=True).fill("1.2")
    page.keyboard.press("Enter")
    sees(page, "3 skims.")
    skims = "skims:\n  store: base\n  times:\n    '*_fare': 1.2\n"
    assert (root / "project.yaml").read_text(encoding="utf-8") == before + skims
    pattern = page.get_by_label("Which skims 1")
    pattern.fill("tram")
    pattern.press("Enter")
    sees(page, "No skim is named tram.")
    page.get_by_role("button", name="Delete tram").click()
    page.get_by_label("Which skims 1").wait_for(state="detached")
    assert (root / "project.yaml").read_text(encoding="utf-8") == before

    go(page, filed, "project/data")
    page.get_by_role("button", name="Add a command").click()
    for label, typed in (
        ("What it brings", "the survey"),
        ("Its files, with commas", "households"),
        ("The command", "get it"),
    ):
        page.get_by_label(label).fill(typed)
    page.keyboard.press("Enter")
    sees(page, "To bring the survey, run:")  # beside the file that is missing
    said = (root / "project.yaml").read_text(encoding="utf-8")
    assert said == before + "fetch:\n  the survey:\n    files: [households]\n    command: get it\n"


def cell(page, row: str, scenario: str):
    return page.get_by_label(f"{row} in {scenario}", exact=True)


def types(page, box, text: str) -> None:
    box.fill(text)
    box.press("Enter")
    settled(page)


def test_the_keyboard_stays_in_a_box_while_a_new_scenario_is_made(app, page, city):
    """Its name takes the keyboard once it is there, and that would lose the rest of what somebody types meanwhile."""
    go(page, app, "scenarios")
    page.get_by_role("button", name="New scenario").click()
    page.get_by_label("Name of the scenario").fill("later")
    with held_back(page, "/api/edit"):
        page.get_by_role("button", name="Make it").click()
        cell(page, "walk_limit", "short_walks").click()
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.type("1")
    cell(page, "walk_limit", "later").wait_for()
    page.wait_for_timeout(100)  # a frame or two
    page.keyboard.type("2.75")
    page.keyboard.press("Enter")
    settled(page)
    sees(page, "was 0.5")
    assert "walk_limit: 12.75" in (city / "scenarios/short_walks.yaml").read_text(encoding="utf-8")


def test_scenarios_are_changed_side_by_side_and_a_new_one_is_made_and_run(app, page, city):
    file, more = city / "scenarios/short_walks.yaml", city / "scenarios/long_walks.yaml"
    go(page, app)
    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Scenarios").click()
    types(page, cell(page, "walk_limit", "short_walks"), "0.4")
    sees(page, "was 0.5")
    assert file.read_text(encoding="utf-8") == "constants: {walk_limit: 0.4}\n"
    types(page, cell(page, "walk_limit", "short_walks"), "0.4 km")
    sees(page, "walk_limit is a number, not '0.4 km'", ".notice")  # refused, and nothing is written
    assert file.read_text(encoding="utf-8") == "constants: {walk_limit: 0.4}\n"

    page.get_by_role("button", name="New scenario").click()
    page.get_by_label("Name of the scenario").fill("long_walks")
    page.get_by_role("button", name="Make it").click()
    types(page, cell(page, "walk_limit", "long_walks"), "12")
    page.get_by_label("What long_walks is", exact=True).fill("people walk further")
    page.get_by_label("What long_walks is", exact=True).press("Enter")
    page.get_by_role("button", name="Change something else").click()
    page.get_by_role("button", name="A coefficient").click()
    page.get_by_label("Find", exact=True).fill("dist")
    page.get_by_role("button", name=re.compile("^b_walk_dist")).click()
    cell(page, "b_walk_dist", "long_walks").wait_for()
    here = "(at) => document.activeElement === document.querySelector(`[aria-label='${at}']`)"
    page.wait_for_function(here, arg="b_walk_dist in long_walks")  # of the scenario that was changed last
    types(page, cell(page, "b_walk_dist", "long_walks"), "-0.8")
    page.wait_for_function("() => document.querySelectorAll('.scn-cell.own').length === 3")
    assert yaml.safe_load(more.read_text(encoding="utf-8")) == {
        "description": "people walk further", "constants": {"walk_limit": 12}, "coefficients": {"tour_mode": {"b_walk_dist": -0.8}},
    }  # fmt: skip
    page.get_by_role("button", name="Undo walk_limit in short_walks").click()
    sees(page, "in scenario long_walks", ".savebar")
    assert file.read_text(encoding="utf-8") == "constants: {walk_limit: 0.5}\n"
    page.get_by_role("button", name="Run long_walks").click()
    page.get_by_role("button", name="Start the run").wait_for()
    assert page.locator(".r-ticks [type=checkbox]:checked").count() == 1
    assert page.get_by_label("long_walks").is_checked()


def test_a_scenario_is_copied_renamed_and_deleted_from_its_menu(app, page, city):
    folder = city / "scenarios"
    go(page, app, "scenarios")
    page.get_by_role("button", name="What to do with short_walks").click()
    page.get_by_role("menuitem", name="Copy it").click()
    page.get_by_role("button", name="Make it").click()
    page.get_by_role("button", name="What to do with short_walks_copy").click()
    page.get_by_role("menuitem", name="Rename it").click()
    page.get_by_label("Name of the scenario").fill("shorter")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="What to do with shorter").wait_for()
    assert sorted(p.name for p in folder.iterdir()) == ["short_walks.yaml", "shorter.yaml"]
    page.get_by_role("button", name="What to do with short_walks").click()
    page.get_by_role("menuitem", name="Delete it").click()
    sees(page, "Its saved run stays.")
    page.get_by_role("button", name="Delete it").click()
    page.get_by_role("button", name="What to do with short_walks").wait_for(state="detached")
    assert [p.name for p in folder.iterdir()] == ["shorter.yaml"] and (city / "runs/short_walks").is_dir()
    revert_all(page)
    page.get_by_role("button", name="What to do with short_walks").wait_for()
    assert [p.name for p in folder.iterdir()] == ["short_walks.yaml"]


def test_a_value_is_found_and_kept_as_a_scenario(app, page, city):
    """How far may people walk at most, so that 40% fewer do? The runs are the model's own."""
    go(page, app, "scenarios")
    page.get_by_role("button", name="Goal seek").click()
    page.get_by_label("Change", exact=True).fill("walk_limit")
    page.get_by_label("The lowest value").fill("1")
    page.get_by_label("The highest value").fill("9")
    page.get_by_label("Until", exact=True).select_option("tour_mode")
    page.locator(".fnd-chip", has_text=re.compile("^Walk$")).click()
    page.get_by_label("Is", exact=True).fill("less")
    sees(page, "less", ".fit.bad")
    assert page.get_by_role("button", name="Start the search").is_disabled()
    page.get_by_label("Is", exact=True).fill("-40%")
    page.get_by_role("button", name="How near, and how many runs").click()
    page.get_by_label("Near enough").fill("15%")
    sees(page, "3 runs at the same time, then one by one")
    page.get_by_role("button", name="Start the search").click()
    page.get_by_role("button", name="Keep it as a scenario").click(timeout=120_000)
    page.get_by_label("Name of the scenario").fill("fewer_walks")
    page.get_by_role("button", name="Keep it", exact=True).click()
    sees(page, "Kept as fewer_walks")
    found = float(page.locator(".fnd-answer strong").inner_text())
    assert yaml.safe_load((city / "scenarios/fewer_walks.yaml").read_text(encoding="utf-8"))["constants"] == {
        "walk_limit": found
    }
    assert "walk_limit" in shown_alone(page, page.locator(".fnd-right"))
    assert page.locator(".fnd-curve .pt").count() == page.locator(".fnd-runs tbody tr").count() >= 4
    page.get_by_role("button", name="See it in the sheet").click()
    sees(page, "From the search find-walk_limit")
    page.locator(".scn-from").get_by_role("button", name="See it").click()
    page.locator(".fnd-answer").wait_for()


def asks(page, scenario: str, item: str) -> None:
    page.get_by_role("button", name=f"What to do with {scenario}", exact=True).click()
    page.get_by_role("menuitem", name=item).click()


def test_a_scenario_follows_the_one_that_it_starts_from_until_it_has_its_own_value(app, page, city):
    file = city / "scenarios/shorter.yaml"
    go(page, app, "scenarios")
    asks(page, "short_walks", "New scenario from it")
    page.get_by_label("Name of the scenario").fill("shorter")
    page.get_by_role("button", name="Make it").click()
    page.locator(".scn-cell.theirs").wait_for()
    parent, box = cell(page, "walk_limit", "short_walks"), cell(page, "walk_limit", "shorter")
    assert file.read_text(encoding="utf-8") == "extends: short_walks\n"
    assert box.get_attribute("placeholder") == "0.5" and box.input_value() == ""
    types(page, parent, "0.4")
    sees(page, "short_walks was 0.5, and is 0.4. shorter follows. One saved run is out of date.", ".savebar")
    sees(page, "its run is out of date", ".scn-about")
    assert box.get_attribute("placeholder") == "0.4"

    types(page, box, "0.3")
    sees(page, "shorter has its own value now, 0.3. It was 0.4, as in short_walks.", ".savebar")
    assert yaml.safe_load(file.read_text(encoding="utf-8"))["constants"] == {"walk_limit": 0.3}
    box.focus()
    page.get_by_role("button", name="Take 0.4 from short_walks again").click()
    sees(page, "shorter is as in short_walks again: 0.4.", ".savebar")
    asks(page, "shorter", "Let it start from another")
    page.get_by_label("What shorter starts from").select_option("")
    page.get_by_role("button", name="Do it").click()
    page.locator(".scn-cell.theirs").wait_for(state="detached")
    sees(page, "shorter starts from the project now.", ".savebar")
    assert file.read_text(encoding="utf-8") == "constants: {}\n"


def test_a_change_is_for_one_group_of_people_and_results_show_them_first(app, page, city):
    file = city / "scenarios/short_walks.yaml"
    (city / "segments.yaml").write_text(
        "older: {description: people of 50 or more, persons: age >= 50}\ngrown_up: {persons: age >= 18}\n",
        encoding="utf-8",
    )
    go(page, app, "scenarios")
    page.get_by_label("Who walk_limit changes for").select_option("older")
    box = cell(page, "walk_limit for older", "short_walks")
    page.wait_for_function("() => document.activeElement.dataset.row === 'constants/walk_limit@older'")
    assert box.get_attribute("placeholder") == "0.5"  # as everybody in this scenario
    types(page, box, "0.1")
    sees(
        page, "walk_limit for older in short_walks has its own value now, 0.1. The others stay as they are.", ".savebar"
    )
    rows = page.locator(".scn-row.group")
    rows.get_by_label("Who walk_limit changes for").select_option("grown_up")
    types(page, cell(page, "walk_limit for grown_up", "short_walks"), "0.2")
    sees(page, "Who is also in older has the number of older.", ".scn-note")
    said = (
        {"walk_limit": 0.5},
        {"older": {"constants": {"walk_limit": 0.1}}, "grown_up": {"constants": {"walk_limit": 0.2}}},
    )
    assert yaml.safe_load(file.read_text(encoding="utf-8")) == {"constants": said[0], "groups": said[1]}
    with held_back(page, "/api/scenarios/notes"):
        page.get_by_role("button", name="Undo walk_limit for grown_up in short_walks").click()
        out = page.get_by_role("button", name="Take out the row")
        out.wait_for()
        assert (
            not rows.nth(1).locator(".scn-note").count()
        )  # a note that left later would move the button under a click
    out.click()
    rows.nth(1).wait_for(state="detached")
    assert "grown_up" not in file.read_text(encoding="utf-8")

    assert main(["run", str(city), "--scenario", "short_walks", "-q"]) in (0, None)
    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Results").click()
    sees(page, "short_walks changes something for older alone.", ".cwho-theirs")
    page.get_by_role("button", name="See these people").click()
    page.locator(".cwho-theirs").wait_for(state="detached")
    assert page.get_by_label("Saved segment").input_value() == "older"


def test_what_starts_from_a_deleted_scenario_keeps_its_numbers_or_goes_too(app, page, city):
    folder = city / "scenarios"
    (folder / "shorter.yaml").write_text("extends: short_walks\n", encoding="utf-8")
    go(page, app, "scenarios")
    asks(page, "short_walks", "Delete it")
    question = page.get_by_role("dialog", name="Delete short_walks")
    question.get_by_role("radio", name="Delete it too").check()
    question.get_by_role("button", name="Delete all of them").click()
    sees(page, "There is no scenario yet.")
    assert not folder.exists()
    revert_all(page)
    asks(page, "short_walks", "Delete it")
    question.get_by_role("button", name="Delete it").click()  # what is picked before one picks
    sees(page, "short_walks is deleted. shorter kept its numbers.", ".savebar")
    assert [p.name for p in folder.iterdir()] == ["shorter.yaml"]
    assert yaml.safe_load((folder / "shorter.yaml").read_text(encoding="utf-8")) == {"constants": {"walk_limit": 0.5}}


def test_a_scenario_becomes_the_project_and_one_undo_takes_it_back(app, page, city):
    (city / "scenarios/shorter.yaml").write_text(
        "extends: short_walks\nconstants: {walk_limit: 0.3}\n", encoding="utf-8"
    )
    (city / "scenarios/longer.yaml").write_text("constants: {walk_limit: 5}\n", encoding="utf-8")
    said = lambda name="project.yaml": (city / name).read_text(encoding="utf-8")
    was = said("constants.yaml")
    go(page, app, "scenarios")
    asks(page, "short_walks", "Make it the project…")
    question = page.get_by_role("dialog", name="Make short_walks the project")
    keep = question.get_by_label("What the project as it is now is called")
    assert keep.input_value() == "today"
    then = question.locator(".ask-tree").nth(1).get_by_role("listitem")
    assert [" ".join(x.split()) for x in then.all_inner_texts()] == [
        "Project short_walks", "shorter", "today the project until now", "longer",
    ]  # fmt: skip
    keep.fill("shorter")
    sees(page, "has a scenario shorter already", ".ask-wrong")
    question.get_by_role("button", name="Make it the project").click()  # which does nothing yet
    keep.fill("2024")
    question.locator(".ask-wrong").wait_for(state="detached")
    sees(page, "The 2 saved runs stay good, so nothing has to run again.", ".ask-promise")
    question.get_by_role("button", name="Make it the project").click()
    sees(page, "short_walks is the project now", ".savebar")
    cell(page, "walk_limit", "2024").wait_for()
    assert (cell(page, "walk_limit", "2024").input_value(), cell(page, "walk_limit", "shorter").input_value()) == (
        "9",
        "0.3",
    )
    assert sorted(p.name for p in (city / "runs").iterdir()) == ["2024", "base"]
    assert yaml.safe_load(said("scenarios/longer.yaml")) == {"extends": 2024, "constants": {"walk_limit": 5}}
    page.get_by_role("button", name="Undo").click()
    page.get_by_role("button", name="What to do with short_walks").wait_for()
    assert said("constants.yaml") == was and not (city / "scenarios/2024.yaml").exists()
    assert sorted(p.name for p in (city / "runs").iterdir()) == ["base", "short_walks"]


def test_a_scenario_is_saved_as_a_project_of_its_own_and_opened(app, page, city):
    (city / "scenarios/shorter.yaml").write_text(
        "extends: short_walks\nconstants: {walk_limit: 0.3}\n", encoding="utf-8"
    )
    go(page, app, "scenarios")
    asks(page, "short_walks", "Save as a project of its own…")
    question = page.get_by_role("dialog", name="Save short_walks as a project of its own")
    name = question.get_by_label("What the new project is called")
    assert name.input_value() == "city_short_walks" and question.get_by_label("Take along").is_checked()
    name.fill("city")
    question.get_by_role("button", name="Save it").click()
    question.locator(".ask-wrong").wait_for()
    name.fill("near_city")
    question.get_by_role("button", name="Save it").click()
    sees(page, "near_city is a project of its own now", ".savebar")
    assert (city / "scenarios/short_walks.yaml").is_file()
    page.locator(".savebar").get_by_role("link", name="Open it").click()
    page.wait_for_url("**near_city**")
    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Scenarios").click()
    page.get_by_role("button", name="What to do with shorter").wait_for()
    assert page.get_by_role("button", name=re.compile("^What to do with")).count() == 1
    assert yaml.safe_load((city.parent / "near_city/constants.yaml").read_text(encoding="utf-8"))["walk_limit"] == 0.5


def test_a_scenario_is_made_from_the_folder_of_a_year(app, page, city):
    project = city / "project.yaml"
    said = project.read_text(encoding="utf-8")
    project.write_text(said.replace("data: data.py:build", "inputs: {homes: homes.csv}"), encoding="utf-8")
    for name, rows in (("homes.csv", 4), ("2050/homes.csv", 6)):
        (city / "inputs" / name).parent.mkdir(parents=True, exist_ok=True)
        (city / "inputs" / name).write_text("zone\n" + "1\n" * rows, encoding="utf-8")
    go(page, app, "scenarios")
    page.get_by_role("button", name="New scenario").click()
    page.get_by_label("its data").select_option("2050")
    page.get_by_role("list", name="What inputs/2050 has").get_by_text("2050/homes.csv").wait_for()
    page.get_by_role("button", name="Make it").click()  # called as the folder is
    sees(page, "6 rows, 50% more", ".scn-cell.own")
    text = (city / "scenarios/2050.yaml").read_text(encoding="utf-8")
    assert yaml.safe_load(text) == {"inputs": {"homes": "2050/homes.csv"}}


def test_a_study_is_made_in_the_sheet_run_and_read_with_no_file_opened(app, page, city):
    file = city / "studies/walking.yaml"
    go(page, app, "scenarios")
    page.get_by_role("button", name="New uncertainty study").click()
    page.get_by_label("Name of the study").fill("walking")
    page.get_by_role("button", name="Make it").click()
    page.wait_for_function("() => document.activeElement.ariaLabel === 'walk_limit in walking'")
    assert not file.exists()  # a study without a range is no study
    types(page, cell(page, "walk_limit", "walking"), "20% to 50%")
    sees(page, "give its sign", ".notice")  # refused with the reason, and still no file
    assert not file.exists()
    types(page, cell(page, "walk_limit", "walking"), "-20% to +50% called walks")
    sees(page, "called walks")
    types(page, page.get_by_label("Runs of walking", exact=True), "2")
    page.get_by_role("button", name="What walking runs").click()
    page.get_by_label("Add to Scenarios", exact=True).select_option("short_walks")
    sees(page, "runs of the project, and of short_walks.")
    assert yaml.safe_load(file.read_text(encoding="utf-8")) == {
        "runs": 2, "vary": {"constants": {"walk_limit": {"from": "-20%", "to": "+50%", "name": "walks"}}}, "scenarios": ["short_walks"],
    }  # fmt: skip
    page.get_by_role("button", name="Run walking").click()
    sees(page, "from -20% to +50%", ".rs-varies")
    page.get_by_text(re.compile(r"^It takes \d+ draws or more to say which input moves a result most\.$")).wait_for()
    page.get_by_role("button", name=re.compile(r"^Start \d+ runs$")).click()
    page.get_by_role("heading", name="walking finished").wait_for(timeout=120_000)
    done = page.locator(".rs-count").inner_text()
    assert re.fullmatch(r"(\d) of \1 runs done", done)
    page.locator(".r-home").get_by_role("button", name="See the results").click()
    sees(page, "What is uncertain")
    page.get_by_role("button", name="Scenarios").click()
    page.get_by_role("button", name="See the results of walking").wait_for()


def test_a_study_is_changed_and_started_on_a_phone(app, page, city):
    file = city / "studies/fares.yaml"
    file.parent.mkdir(exist_ok=True)
    file.write_text("runs: 3\nvary: {constants: {walk_limit: {sd: 10%}}}\n", encoding="utf-8")
    page.set_viewport_size({"width": 390, "height": 844})
    go(page, app, "scenarios")
    types(page, cell(page, "walk_limit", "fares"), "2 to 6")
    page.get_by_role("button", name="Undo walk_limit in fares").click()
    page.wait_for_function("() => document.querySelector('[aria-label=\"walk_limit in fares\"]').value === 'sd 10%'")
    page.get_by_role("button", name="Run fares").click()
    assert (
        page.get_by_role("button", name=re.compile(r"^Start \d+ runs$")).bounding_box()["width"] <= 390
    )  # the form is there at once
    assert page.evaluate("() => document.documentElement.scrollWidth") == 390


def test_a_calibration_is_a_scenario_that_leads_to_its_report(calibrated, page):
    go(page, calibrated, "scenarios")
    sees(page, "From the calibration modes")
    page.get_by_role("button", name="See it, and accept").first.click()
    page.get_by_role("button", name="Accept these coefficients").wait_for()


def test_a_coefficient_has_one_value_for_all_its_numbers_or_each_its_own(app, page, city):
    """In a scenario: wtp_ivt has a number for each of three options."""
    file = city / "scenarios/short_walks.yaml"
    given = lambda: yaml.safe_load(file.read_text(encoding="utf-8")).get("coefficients")
    go(page, app, "scenarios")
    page.get_by_role("button", name="Change something else").click()
    page.get_by_role("button", name="A coefficient").click()
    page.get_by_label("Find", exact=True).fill("wtp_ivt")
    page.get_by_role("button", name=re.compile("^wtp_ivt")).click()
    every = cell(page, "All 3 numbers of wtp_ivt", "short_walks")
    every.wait_for()
    here = "(at) => document.activeElement && document.activeElement.getAttribute('aria-label') === at"
    page.wait_for_function(here, arg="All 3 numbers of wtp_ivt in short_walks")
    sees(page, "A value here is for all 3 numbers.", ".scn-tip")
    types(page, every, "0.1")
    sees(page, "all 3 numbers are 0.1 now.", ".savebar")
    once(page, given, lambda got: got == {"tour_mode": {"wtp_ivt[*]": 0.1}})

    every.click()
    page.get_by_role("button", name="Give each its own value").click()
    page.wait_for_function(here, arg="wtp_ivt for Train in short_walks")
    page.keyboard.type("0.3")
    page.keyboard.press("Enter")  # to the next one
    page.wait_for_function(here, arg="wtp_ivt for Bus in short_walks")
    sees(page, "wtp_ivt in short_walks, Train: 0.3 now. It was 0.1. The other numbers stay as they are.", ".savebar")
    once(page, given, lambda got: got == {"tour_mode": {"wtp_ivt[*]": 0.1, "wtp_ivt[train]": 0.3}})
    sees(page, "all 3 changed", ".num-mixed")
    page.keyboard.type("x0.5")
    page.keyboard.press("ArrowDown")
    sees(page, "Bus: 0.05 now.", ".savebar")
    cell(page, "wtp_ivt for Ferry", "short_walks").focus()
    clipped(page, "paste", "0.7\n0.8\n")
    sees(page, "there are not so many from here on. Nothing changed.", ".savebar")
    types(page, cell(page, "wtp_ivt for Ferry", "short_walks"), "")
    sees(page, "Ferry: as in the project again, 0.12.", ".savebar")
    once(page, given, lambda got: got == {"tour_mode": {"wtp_ivt[train]": 0.3, "wtp_ivt[bus]": 0.05}})

    page.get_by_role("button", name="Close the 3 numbers").click()
    sees(page, "Train: 0.3; Bus: 0.05", ".num-mixed")
    page.get_by_role("button", name=re.compile("^2 of 3 changed")).click()
    page.wait_for_function(here, arg="wtp_ivt for Train in short_walks")
    page.get_by_role("button", name="One value for all").click()
    page.wait_for_function(here, arg="All 3 numbers of wtp_ivt in short_walks")
    page.keyboard.type("0.2")
    page.keyboard.press("Enter")
    once(page, given, lambda got: got == {"tour_mode": {"wtp_ivt[*]": 0.2}})
    sees(page, "all 3 numbers are 0.2 now.", ".savebar")
    page.get_by_role("button", name="Undo All 3 numbers of wtp_ivt in short_walks").click()
    once(page, given, lambda got: got is None)


def test_what_was_read_before_an_edit_does_not_hide_the_edit(app, page, city):
    """The app reads the project a moment after an edit, and that answer comes here only once the next edit is made."""
    files = [city / f"scenarios/{name}.yaml" for name in ("short_walks", "shorter")]
    for file in files:
        file.write_text("constants: {walk_limit: 8}\n", encoding="utf-8")
    go(page, app, "scenarios")
    sees(page, "No problems found", ".top")
    late = first_late(page, "/api/changes")
    types(page, cell(page, "walk_limit", "short_walks"), "7")
    while not late:
        page.wait_for_timeout(50)
    types(page, cell(page, "walk_limit", "shorter"), "6")
    sees(page, "walk_limit in shorter was 8, and is 6.", ".savebar")
    route, answer = late[0]  # what is read later gets no answer, which would put it right
    with page.expect_response(re.compile("/api/changes")):
        route.fulfill(response=answer)
    page.wait_for_timeout(100)
    page.get_by_role("button", name="Undo walk_limit in shorter").click(timeout=5 * SECONDS)
    once(page, lambda: files[1].read_text(encoding="utf-8"), lambda text: "8" in text)
    assert "7" in files[0].read_text(encoding="utf-8")


def test_the_numbers_of_two_keys_are_a_table_of_one_scenario_at_a_time(app, page, city):
    file, rows = city / "scenarios/short_walks.yaml", city / "scenarios/short_walks_tour_mode.csv"
    file.write_text("coefficients: {tour_mode: {'asc[low/bus]': 3}}\n", encoding="utf-8")
    (city / "scenarios/shorter.yaml").write_text("extends: short_walks\n", encoding="utf-8")
    go(page, app, "scenarios")
    page.get_by_role("button", name="1 of 10 changed of asc in short_walks").click()
    table = page.get_by_role("region", name="The numbers of asc")
    bus = cell(table, "asc for Low, Bus", "short_walks")
    page.wait_for_function("() => document.activeElement.value === '3'")
    assert [h.strip() for h in table.locator("thead th").all_inner_texts()] == ["Low", "High", "Any other"]
    page.keyboard.press("Escape")
    bus.click()
    page.keyboard.type("4")  # over the 3, not after it
    page.keyboard.press("Enter")
    once(page, lambda: "asc[low/bus]: 4" in file.read_text(encoding="utf-8").replace("'", ""))

    table.get_by_role("button", name="Low", exact=True).click()  # the whole column
    sees(page, "3 numbers", ".num-bar")
    table.get_by_label("A value for all of them").fill("x2")
    table.get_by_role("button", name="Change all 3").click()
    sees(page, "3 numbers are changed.", ".savebar")
    for option, now in {"Shared ride": "-3", "Train": "0.2", "Bus": "8"}.items():
        assert cell(table, f"asc for Low, {option}", "short_walks").input_value() == now
    train, high = cell(table, "asc for any other, Train", "short_walks"), page.locator(".num-table td.none").first
    assert high.is_visible()  # there is no number for high incomes and trains
    walk = cell(table, "asc for any other, Walk", "short_walks")
    a, b = train.bounding_box(), walk.bounding_box()
    page.mouse.move(a["x"] + 9, a["y"] + 9)
    page.mouse.down()
    page.mouse.move(b["x"] + 9, b["y"] - 9)
    page.mouse.move(b["x"] + 9, b["y"] + 9)
    page.mouse.up()
    sees(page, "4 numbers", ".num-bar")
    table.get_by_label("A value for all of them").fill("0")
    page.keyboard.press("Enter")
    once(
        page, lambda: rows.exists() and "asc,*/train,0\n" in rows.read_text(encoding="utf-8")
    )  # its name is of several
    sees(page, "4 numbers are changed.", ".savebar")
    table.get_by_role("button", name="shorter").click()
    theirs = cell(table, "asc for Low, Bus", "shorter")
    assert (theirs.input_value(), theirs.get_attribute("title")) == ("", "8, from short_walks")
    table.get_by_role("button", name="short_walks").click()
    table.get_by_label("Only what is changed").check()
    assert table.locator("tbody tr").count() == 5 and table.locator("thead th").count() == 2
    table.get_by_role("button", name="Low", exact=True).click()
    table.get_by_role("button", name="As in the project again").click()
    sees(page, "3 numbers are as in the project again.", ".savebar")
    revert_all(page)


def test_the_numbers_of_a_coefficient_on_a_phone(app, page, city):
    (city / "scenarios/short_walks.yaml").write_text(
        "coefficients: {tour_mode: {'asc[low/bus]': 3, 'wtp_ivt[*]': 1}}\n", encoding="utf-8"
    )
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, app, "scenarios")
    page.get_by_role("button", name="1 of 10 changed of asc in short_walks").click()
    page.get_by_role("region", name="The numbers of asc").wait_for()
    page.get_by_role("button", name="Show the 3 numbers").click()
    types(page, cell(page, "wtp_ivt for Bus", "short_walks"), "0.5")
    once(page, lambda: "wtp_ivt[bus]" in (city / "scenarios/short_walks.yaml").read_text(encoding="utf-8"))
    assert page.evaluate("() => document.documentElement.scrollWidth") == 390


def test_many_scenarios_are_picked_in_a_list_that_folds(app, page, city):
    """One that is ticked has a column, and the rest stay in the tree beside the sheet, or over it on a phone."""
    folder = city / "scenarios"
    its = (
        {"far": "constants: {walk_limit: 12}\n"}
        | {f"far_{k}": "extends: far\n" for k in "ab"}
        | {"far_a_more": "extends: far_a\n"}
    )
    its |= {f"walk_{n}": f"constants: {{walk_limit: {n}}}\n" for n in range(1, 5)}
    its["steep"] = "coefficients: {tour_mode: {b_walk_dist: -0.9}}\n"
    for name, text in its.items():
        (folder / f"{name}.yaml").write_text(text, encoding="utf-8")
    go(page, app, "scenarios")
    beside, heads = (
        page.get_by_role("complementary", name="Choose scenarios"),
        page.locator(".scn-head [data-head^='scenario/']"),
    )
    sees(page, "6 of 10 shown", ".scn-list")  # those that start from the project
    assert [n.replace("\u200b", "") for n in heads.all_inner_texts()] == [
        "far",
        "short_walks",
        "steep",
        "walk_1",
        "walk_2",
        "walk_3",
    ]
    assert beside.get_by_label("Show far_a_more").count() == 0  # nothing of the branch has a column, so it is folded
    beside.get_by_role("button", name="What starts from far_a").click()
    beside.get_by_label("Show far_a_more").check()
    beside.get_by_role("button", name="What starts from far", exact=True).click()
    sees(page, "3 in it, 1 shown", ".scn-list")

    beside.get_by_role("button", name="Show none").click()
    sees(page, "No scenario is ticked", ".sheet")
    beside.get_by_label("Find a scenario").fill("far")
    beside.get_by_role("button", name="Add these 4").click()
    beside.get_by_label("Show far_a", exact=True).uncheck()
    beside.get_by_label("Show far_b").uncheck()
    sees(page, "2 of 10 shown", ".scn-list")
    sees(page, "starts from far_\u200ba", ".scn-abouts")  # no line can say it
    sees(page, "1 more row, which only scenarios with no column change.", ".scn-rest")
    assert cell(page, "b_walk_dist", "far").count() == 0
    types(page, cell(page, "walk_limit", "far"), "13")
    sees(page, "2 of them are not shown.", ".savebar")
    page.get_by_role("button", name="Show it", exact=True).click()
    cell(page, "b_walk_dist", "far").wait_for()

    page.get_by_role("button", name="New scenario", exact=True).click()
    page.get_by_label("Name of the scenario").fill("newest")
    page.get_by_role("button", name="Make it").click()
    cell(page, "walk_limit", "newest").wait_for()
    # its column may come before the answer, which ticks it and closes the form
    page.get_by_label("Name of the scenario").wait_for(state="detached")
    page.set_viewport_size({"width": 390, "height": 800})
    page.reload()  # what was ticked is kept
    page.get_by_role("button", name="3 of 11 shown").click()
    over = page.get_by_role("dialog", name="Choose scenarios")
    over.get_by_label("Show walk_4").check()
    assert over.get_by_label("Show walk_4").locator("xpath=..").bounding_box()["height"] >= 40
    over.get_by_role("button", name="Show 4 columns").click()
    cell(page, "walk_limit", "walk_4").wait_for()
    assert page.evaluate("() => document.documentElement.scrollWidth") == 390


def test_scenarios_on_a_phone_keep_the_names_in_sight(app, page, city):
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, app, "scenarios")
    box = cell(page, "walk_limit", "short_walks")
    types(page, box, "0.3")
    sees(page, "was 0.5")
    assert "0.3" in (city / "scenarios/short_walks.yaml").read_text(encoding="utf-8")
    page.locator(".scn").evaluate("e => { e.scrollLeft = 999; }")
    name = page.locator(".scn-row .scn-what", has_text="walk_limit").bounding_box()
    assert name["x"] == 0 and box.bounding_box()["x"] >= name["width"] - 1
    assert box.bounding_box()["height"] >= 40
    asks(page, "short_walks", "Delete it")
    question = page.get_by_role("dialog", name="Delete short_walks")
    question.wait_for()
    assert question.bounding_box()["x"] >= 0 and question.bounding_box()["width"] <= 390
    question.get_by_role("button", name="Keep it").click()
    assert page.evaluate("() => document.documentElement.scrollWidth") == 390


def test_a_setting_with_several_forms_is_written_as_the_one_that_is_picked(app, page, city):
    file = city / "project.yaml"
    before = file.read_text(encoding="utf-8")
    go(page, app, "project/size")
    households = page.get_by_role("group", name="Households")
    households.get_by_role("button", name="A number").click()
    assert households.get_by_role("button", name="A number").get_attribute("aria-pressed") == "true"  # at once
    page.get_by_role("button", name="Undo Households").wait_for()
    sees(page, "was All")  # in the words of its buttons
    assert file.read_text(encoding="utf-8") == before + "sample: 1000\n"

    households.get_by_role("button", name="These").click()  # which asks for them first
    page.keyboard.type("3 5, 8")
    assert "sample: 1000\n" in file.read_text(encoding="utf-8")
    page.evaluate("""() => { const box = document.activeElement; window.painted = new Set();
        const look = () => { painted.add(box.value); requestAnimationFrame(look); }; look(); }""")
    page.keyboard.press("Enter")
    page.wait_for_function("() => painted.has('3, 5, 8')")
    assert page.evaluate("() => [...painted]") == ["3 5, 8", "3, 5, 8"]  # never empty in between
    assert file.read_text(encoding="utf-8") == before + "sample: [3, 5, 8]\n"
    assert page.get_by_label("Households", exact=True).last.input_value() == "3, 5, 8"
    households.get_by_role("button", name="All").click()  # as it is without a word on it
    page.get_by_role("button", name="Undo Households").wait_for(state="detached")
    assert file.read_text(encoding="utf-8") == before

    page.get_by_role("complementary").get_by_role("button", name="Saved outputs").click()
    page.get_by_role("switch", name="Tables and choices").click()
    sees(page, "Only the results stay.")
    sees(page, "was Kept")
    page.get_by_label("Checkpoints").select_option("all")
    sees(page, "checkpoints need the tables and the choices")  # it is refused, and shows as it was
    assert page.get_by_label("Checkpoints").input_value() == "auto"
    page.get_by_role("complementary").get_by_role("button", name="Run size and speed").click()
    page.get_by_label("Households here").select_option("share")
    page.get_by_role("button", name="Undo Households here").wait_for()
    assert (city / "local.yaml").read_text(encoding="utf-8") == "sample: 10%\n"
    revert_all(page)
    sees(page, "Everything is back as it was", ".savebar")
    assert file.read_text(encoding="utf-8") == before and not (city / "local.yaml").exists()


def test_the_links_of_the_bar_keep_still_while_an_edit_is_saved(app, page):
    """Else a click on one is lost when the save ends in the middle of it."""
    go(page, app, "project/simulation")
    seed = page.get_by_role("textbox", name="Random seed")
    seed.fill("7")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Undo Random seed").wait_for()
    settled(page)
    with held_back(page, "/api/edit"):
        seed.fill("8")
        page.keyboard.press("Enter")
        sees(page, "saving…", ".savebar")
        page.get_by_role("button", name="Show changes").hover()
        page.mouse.down()
    settled(page)
    page.mouse.up()
    page.get_by_role("region", name="Changes").wait_for()


def test_a_file_shows_its_changed_lines_and_is_changed_as_text(app, page, city):
    file = city / "project.yaml"
    before = file.read_text(encoding="utf-8")
    go(page, app, "project/simulation")
    page.get_by_label("Random seed").fill("7")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Undo Random seed").wait_for()
    page.get_by_role("button", name="Show changes").click()
    page.get_by_role("link", name="project.yaml").first.click()
    view = page.get_by_role("region", name="project.yaml")
    sees(page, "1 line changed in the app", ".pbar")
    assert view.locator(".pnew").inner_text().split("\t")[-1].endswith("seed: 7")
    assert page.url.endswith("#project/files/project.yaml")
    page.locator(".chpanel").wait_for(state="detached")  # it lay over the lines

    view.get_by_role("button", name="Edit as text").click()
    box = page.get_by_label("The text of project.yaml")
    text = box.input_value()
    assert text == file.read_text(encoding="utf-8")
    line = len(text.splitlines()) + 1
    box.fill(text + "method: perhaps\n")
    view.get_by_role("button", name="Check and save").click()
    sees(page, f"line {line}: method: 'perhaps' is not one of", ".pbad")
    assert (
        box.evaluate("t => t.value.slice(t.selectionStart, t.selectionEnd)") == "method: perhaps"
    )  # the line is picked
    assert file.read_text(encoding="utf-8") == text
    page.once("dialog", lambda d: d.dismiss())  # what is written is not left without a question
    page.get_by_role("button", name="Choice simulation").click()
    assert box.is_visible()
    box.fill(text + "method: monte_carlo\n")
    view.get_by_role("button", name="Check and save").click()
    box.wait_for(state="detached")
    sees(page, "2 lines changed in the app", ".pbar")
    assert file.read_text(encoding="utf-8") == text + "method: monte_carlo\n"

    view.get_by_role("button", name="Edit as text").click()
    file.write_text(text, encoding="utf-8")  # someone else, meanwhile
    page.get_by_label("The text of project.yaml").fill("name: mine\n")
    view.get_by_role("button", name="Check and save").click()
    sees(page, "was changed while you wrote; nothing was written", ".pbad")
    view.get_by_role("button", name="Cancel").click()
    revert_all(page)
    sees(page, "Everything is back as it was", ".savebar")
    assert file.read_text(encoding="utf-8") == before


def test_a_project_that_does_not_load_is_mended_on_the_files_page(app, page, city):
    file = city / "project.yaml"
    before = file.read_text(encoding="utf-8")
    file.write_text(before + "save: {margin\n", encoding="utf-8")
    go(page, app, "project/files/project.yaml")
    sees(page, "A file does not read. project.yaml:")
    page.get_by_role("button", name="Edit as text").click()
    page.get_by_label("The text of project.yaml").fill(before)
    page.get_by_role("button", name="Check and save").click()
    page.get_by_text("No problems found").first.wait_for()
    assert file.read_text(encoding="utf-8") == before


def test_the_folder_of_the_project_is_opened_or_its_path_is_given(app, page, city, monkeypatch):
    opened = []
    monkeypatch.setattr(open_folder, "_why_not", lambda: "")
    monkeypatch.setattr(open_folder, "opened", lambda folder: opened.append(folder) or {})
    go(page, app, "run")
    page.get_by_role("banner").get_by_role("button", name="Open folder").click()
    once(page, lambda: opened == [city])
    go(page, app, "project/files")
    page.get_by_role("main").get_by_role("button", name="Open folder").click()
    once(page, lambda: opened == [city, city])
    page.get_by_role("main").get_by_role("button", name="Opened").wait_for()
    monkeypatch.setattr(open_folder, "_why_not", lambda: "The app runs on another computer.")
    page.reload()
    page.get_by_role("main").get_by_role("button", name="Copy path").wait_for()
    page.get_by_role("banner").get_by_role("button", name="Open folder").click()
    sees(page, "The app runs on another computer.", "header .pop")
    page.keyboard.press("Escape")
    page.locator("header .pop").wait_for(state="detached")
    assert len(opened) == 2


def test_every_step_and_tab_of_the_mtc_starter_opens(starter, page):
    go(page, starter)
    steps = page.locator("aside .list button.step")
    steps.first.wait_for()
    tabs, hours = set(), 0
    for i in range(steps.count()):
        steps.nth(i).click()
        name = steps.nth(i).locator(".sl").inner_text().replace("\u200b", "")  # where a long name may break
        page.get_by_role("heading", name=name, exact=True, level=1).wait_for()
        for k in range(page.locator(".tabbar .sht").count()):
            tab = page.locator(".tabbar .sht").nth(k)
            tab.click()
            page.locator(f".tabbar .sht:nth-of-type({k + 1})[aria-current=true]").wait_for()
            assert page.locator("main .error").count() == 0, name
            hours += page.get_by_text("Leaves at", exact=True).count()
            tabs.add(re.sub(r"[\d,\s]+$", "", tab.inner_text()))
    # every kind of page was among them: of utilities, of shares, of a household's day, and of a schedule's hours
    assert tabs >= {
        "Utility",
        "Shares",
        "Individual",
        "Interactions",
        "Nests",
        "Attributes",
        "Availability",
        "Settings",
    }
    assert hours


def test_a_calibration_is_read_from_the_answer_down_to_what_moved_a_row(calibrated, page):
    city, app = folder_of(calibrated), calibrated
    targets = pl.read_csv(city / "runs/tight/calibration/targets.csv").filter(pl.col("objective"))
    met = targets["inside"].sum()
    go(page, app, "results")
    page.get_by_role("complementary").get_by_role("button", name=re.compile("^tight")).click()
    page.get_by_role("heading", name="tight").wait_for()
    assert words(page, ".vbig").startswith(f"{met} of 7 target rows met")
    sees(page, "Still off")
    page.get_by_role("button", name="Accept these coefficients").wait_for()
    row = page.get_by_role("row", name=re.compile("^train", re.I)).first
    train = targets.filter(pl.col("row") == "train")
    assert f"{train['count'][0]:.0f}" in row.inner_text().split()  # the row's own observations, not all 300
    row.get_by_role("button").click()
    sees(page, "What moved it")
    sees(page, f"{train['count'][0]:.0f} of 300 observations")
    changed = page.get_by_role("region", name="What it changed")
    changed.get_by_role("button", name=re.compile("train", re.I)).click()
    changed.get_by_role("button", name="tour_mode").click()
    page.get_by_role("heading", name="tour_mode").wait_for()
    assert words(page, "main h1") == "tour_mode"
    go(page, app, "results?base=tight&show=how")
    sees(page, "Time per step")
    page.get_by_role("button", name="Calibration").click()
    sees(page, "Before and after")


def test_a_calibration_starts_from_the_app_carries_on_and_shows_each_pass(to_calibrate, page):
    go(page, to_calibrate, "run")
    page.get_by_role("button", name="Calibrate it").click()
    what = page.get_by_role("region", name="What it will do")
    what.wait_for()
    said = " ".join(what.inner_text().split())
    assert "7 target rows" in said and "in 3 groups" in said
    assert page.locator("[data-run=again]").count() == 1  # tour_mode, the last step and the one that reads the numbers
    sees(page, "It saves to")
    page.get_by_label("Passes, at most").fill("1")
    page.get_by_role("button", name="Start the calibration").click()
    page.get_by_role("button", name="Carry on from pass 1").click(timeout=60_000)  # it used up its pass
    page.get_by_text("calibrate modes --resume --passes 6").first.wait_for()
    page.get_by_role("button", name="See the report").wait_for(timeout=60_000)
    went = page.get_by_role("region", name="Passes").inner_text()
    assert "Pass 1" in went and "7 of 7 target rows met" in went
    page.get_by_role("button", name="See the report").click()
    page.get_by_role("button", name="Accept these coefficients").wait_for()
    page.get_by_role("button", name="Calibrate again").click()
    sees(page, "Last time: 7 of 7 target rows met")
    what.wait_for()  # the button has nothing to start before that
    # A click made while the server is asked what the form would do now waits for the answer
    with held_back(page, r"/api/run\b"):
        page.get_by_label("Households").fill("300")
        page.get_by_role("button", name="Start the calibration").click(force=True)
    page.get_by_role("button", name="Replace runs/modes").wait_for()  # it asks before it replaces the result
    assert page.url.endswith("#run/calibrate/modes")


def test_a_summary_is_made_changed_and_taken_away_with_no_file_opened(app, city, page):
    """And every run that is there shows it at once."""
    file = city / "packages" / "travel" / "models" / "summaries.yaml"
    was = file.read_text(encoding="utf-8")
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_role("button", name="+ New summary").click()
    page.get_by_label("The rows of").select_option("persons")
    page.get_by_role("button", name="Spread").click()
    save = page.get_by_role("button", name="Save the summary")
    page.get_by_label("The number").fill("age")
    page.get_by_label("The edges").fill("0, 40")
    page.get_by_role("cell", name="40 or more").wait_for()  # counted in the run while it is written
    page.get_by_label("Only where").fill("age >")
    page.locator(".fit.bad").wait_for()
    page.get_by_label("Only where").fill("")
    assert save.is_disabled()  # no name yet
    page.get_by_label("Name").fill("ages of all")
    save.click()
    page.locator("#panel-ages_of_all").wait_for()
    line = "  ages_of_all: {from: persons, value: age, bins: [0, 40, .inf]}\n"
    assert file.read_text(encoding="utf-8").replace(line, "") == was
    page.get_by_role("button", name="Change ages_of_all").click()
    page.get_by_role("button", name="One number").click()
    page.get_by_label("What", exact=True).select_option("mean")
    page.get_by_label("For each").select_option("worker")
    save.click()
    sees(page, "ages_of_all", ".cpanel")
    assert "stat: mean, by: [worker]" in file.read_text(encoding="utf-8")
    page.get_by_role("button", name="Change ages_of_all").click()
    page.get_by_role("button", name="Delete").click()
    page.get_by_role("button", name="Delete it").click()
    page.get_by_role("button", name="+ New summary").wait_for()
    assert file.read_text(encoding="utf-8") == was


def test_an_answer_that_comes_in_the_middle_of_a_click_waits_for_its_end(app, page):
    """It would move the button away, and the click would be none."""
    go(page, app, "summary/")
    page.get_by_label("The rows of").select_option("persons")
    page.get_by_role("button", name="Spread").click()
    page.get_by_label("The number").fill("age")
    page.get_by_label("The edges").fill("0, 40")
    page.get_by_label("Name").fill("everybody")
    page.get_by_label("Only where").fill("age >")
    page.locator(".fit.bad").wait_for()
    save = page.get_by_role("button", name="Save the summary")
    with held_back(page, r"/api/summary/shown"):
        page.get_by_label("Only where").fill("")
        page.wait_for_timeout(300)  # it is asked
        save.hover()
        page.mouse.down()
    page.wait_for_timeout(300)  # it is answered
    page.mouse.up()
    page.locator("#panel-everybody").wait_for()


def test_a_summary_is_made_on_a_phone(app, page):
    page.set_viewport_size({"width": 390, "height": 844})
    go(page, app, "summary/cars")
    page.get_by_role("cell", name="One car").wait_for()
    for kind in ("Spread", "One number", "Shares"):
        page.get_by_role("button", name=kind).click()
        assert page.evaluate("document.querySelector('.csetup').scrollWidth <= innerWidth")


def test_a_segment_is_changed_and_taken_out_with_no_file_opened(app, city, page):
    file = city / "segments.yaml"
    file.write_text("poor:\n  households: income < 60000\n", encoding="utf-8")
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_label("Saved segment").select_option("poor")
    page.locator(
        ".ctitle h1", has_text="for poor"
    ).wait_for()  # the title grows by a line, and what is under it moves down
    page.get_by_role("button", name="Change the segment poor").click()
    page.get_by_label("Segment name").fill("lower income")
    page.get_by_label("What it is").fill("under 60,000")
    page.get_by_role("button", name="Save the change").click()
    page.get_by_role("button", name="Change the segment lower_income").wait_for()
    assert file.read_text(encoding="utf-8").startswith("lower_income:\n")
    page.get_by_role("button", name="Remove the filter income < 60000").click()
    go(page, app, "results?base=base&runs=short_walks&f.households=income %3C 60000")
    page.locator(".ctitle h1", has_text="for lower_income").wait_for()
    page.get_by_role("button", name="Change the segment lower_income").click()
    page.get_by_role("button", name="Delete the segment").click()
    page.get_by_role("button", name="Save as segment").wait_for()  # the filters stay
    assert not file.exists()


def test_an_answer_from_before_a_revert_does_not_bring_the_changes_back(app, page):
    """The project is read again every time something changes, and an old answer may come after a new one."""
    go(page, app, "travel.tour_mode")
    page.get_by_label("Constant, Shared ride").first.fill("-1.25")
    page.keyboard.press("Enter")
    sees(page, "1 number changed", ".savebar")
    sees(page, "No problems found", ".top")
    late: list = []

    def first_waits(route):
        if late:
            route.continue_()
        else:
            late.append((route, route.fetch()))

    page.route(re.compile("/api/changes"), first_waits)
    page.get_by_label("Constant, Train").first.fill("-1.3")
    page.keyboard.press("Enter")
    while not late:
        page.wait_for_timeout(50)
    revert_all(page)
    sees(page, "Everything is back as it was", ".savebar")
    route, answer = late[0]
    with page.expect_response(re.compile("/api/changes")):
        route.fulfill(response=answer)
    page.wait_for_timeout(100)
    assert "Everything is back as it was" in words(page, ".savebar")


def test_a_step_that_was_read_before_an_edit_does_not_hide_the_edit(app, page):
    go(page, app, "travel.tour_mode")
    ride, train = page.get_by_label("Constant, Shared ride").first, page.get_by_label("Constant, Train").first
    ride.wait_for()
    sees(page, "No problems found", ".top")
    late = first_late(page, "/api/step[?]")
    ride.fill("-1.25")
    page.keyboard.press("Enter")
    while not late:
        page.wait_for_timeout(50)
    train.fill("-1.3")
    page.keyboard.press("Enter")
    sees(page, "2 numbers changed", ".savebar")
    route, answer = late[0]
    with page.expect_response(re.compile("/api/step[?]")):
        route.fulfill(response=answer)
    page.wait_for_timeout(100)
    assert [ride.input_value(), train.input_value()] == ["-1.25", "-1.3"]


def test_the_bar_of_changes_stays_in_its_place_while_a_step_is_read(app, page):
    with held_back(page, r"/api/step\?"):
        go(page, app, "travel.tour_mode")
        sees(page, "Reading the step")
        before = page.locator(".savebar").bounding_box()
    sees(page, "Constant", ".sheet")
    assert page.locator(".savebar").bounding_box() == before


def test_a_calibration_is_set_up_run_accepted_and_taken_back_with_no_file_opened(to_calibrate, page):
    city = folder_of(to_calibrate)
    assert main(["run", str(city), "--name", "base"]) == 0
    before = (city / CSV).read_text()
    go(page, to_calibrate, "run/calibrate")
    page.get_by_role("button", name="+ New calibration").click()
    page.get_by_role("button", name="Tour mode Tour mode").click()
    page.get_by_role("button", name="Use Tour mode").click()
    page.get_by_role(
        "button", name="10 coefficients in 6 groups"
    ).wait_for()  # the constants of the model that makes it
    make = page.get_by_role("button", name="Make the calibration")
    step = page.get_by_role("region", name="Next step")
    assert make.count() == 0 and "Next: type a target" in step.inner_text()
    step.get_by_role("button", name="Show me where").click()
    page.wait_for_function("() => (document.activeElement.ariaLabel || '').startsWith('Target of')")
    page.get_by_label("Target of Train").fill("45")
    page.get_by_label("Target of Bike").fill("60")
    page.get_by_label("Target of Bike").press("Enter")
    page.get_by_role("textbox", name="Name").fill("more_train")
    make.click()
    page.get_by_text("add up to at most 1").wait_for()  # the loader's own words, and nothing is written
    assert not (city / "calibrations" / "more_train").exists()
    page.get_by_label("Target of Bike").fill("10")
    page.get_by_label("Target of Bike").press("Enter")
    make.click()
    page.get_by_text("It moves 10 coefficients in 6 groups to meet 2 target rows").wait_for()
    assert page.url.endswith("#calibration/more_train")
    assert (city / "calibrations/more_train/tour_mode.csv").read_text() == "tour_mode,target\nbike,0.1\ntrain,0.45\n"

    page.get_by_role("button", name="Start it").click()
    page.get_by_role("button", name="Start the calibration").click()
    page.get_by_role("button", name="See the report").first.click(timeout=60 * SECONDS)
    page.get_by_text("2 of 2").first.wait_for()
    page.get_by_role("button", name="Accept these coefficients").click()
    page.get_by_text("The project now has these coefficients").wait_for()
    assert (city / CSV).read_text() != before and not (city / "scenarios" / "more_train.yaml").exists()
    page.get_by_role("button", name="Models").click()
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()
    assert (city / CSV).read_text() == before


def test_an_estimation_is_set_up_fitted_and_accepted_with_no_file_opened(surveyed, page):
    city = folder_of(surveyed)
    before = (city / CSV).read_text()
    go(page, surveyed, "run")
    page.get_by_role("button", name="Estimate it").click()
    step = page.get_by_role("region", name="Next step")
    step.get_by_text("Next: make your first one").wait_for()
    page.get_by_role("button", name="+ New estimation").click()
    step.get_by_text("Next: add a model to fit").wait_for()
    step.get_by_role("button", name="Show me where").click()
    page.wait_for_function("() => document.activeElement.ariaLabel === 'Add a model'")
    page.get_by_label("Add a model").select_option("tour_mode")
    page.get_by_text("The survey's tours have no column tour_mode").wait_for()
    page.get_by_label("What people chose").select_option("tours.said")
    page.get_by_role("textbox", name="Name").fill("modes")
    page.get_by_role("button", name="Make the estimation").click()
    page.get_by_text("Ready.").wait_for()
    assert page.url.endswith("#estimation/modes")
    numbers = page.get_by_role("group", name="Coefficients of Tour mode")
    numbers.get_by_text("24 of 24 coefficients fitted").wait_for()
    numbers.get_by_role("button", name=re.compile("Constant · Every other, Ferry")).click()
    page.get_by_text("It fits up to 23 coefficients").wait_for()
    assert "asc[*/ferry]" in (city / "estimations/modes/estimation.yaml").read_text()

    page.get_by_role("button", name="Start the fit").click()
    page.get_by_text("The model explains their choices better than before").wait_for(timeout=60 * SECONDS)
    page.get_by_role("row", name="B cost").wait_for()
    assert "B cost" in shown_alone(page, page.get_by_role("region", name="The coefficients"))
    assert "in the survey" in shown_alone(page, page.get_by_role("region", name=re.compile("^Shares of ")).first)
    step.get_by_text("Next: see what the new coefficients do").wait_for()
    step.get_by_role("button", name="Where do I accept?").click()
    page.wait_for_function("() => document.activeElement.textContent === 'Accept these coefficients'")
    page.get_by_role("button", name="Accept these coefficients").click()
    page.get_by_text("The project now has these coefficients").wait_for()
    step.get_by_text("Next: run your project with its new coefficients").wait_for()
    assert (city / CSV).read_text() != before and not (city / "scenarios/modes_estimated.yaml").exists()
    page.get_by_role("button", name="Models").click()
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()
    assert (city / CSV).read_text() == before


def test_the_next_step_of_an_estimation_follows_what_became_of_it(surveyed, page):
    home = folder_of(surveyed) / "estimations/modes"
    home.mkdir(parents=True)
    (home / "estimation.yaml").write_text(
        "survey: ../../../survey\nmodels:\n  tour_mode: {observed: tours.said}\n"
        "parameters:\n- {rows: {tour_mode: b_cost}}\n"
    )
    assert main(["estimate", "modes", str(folder_of(surveyed))]) == 0
    changed: dict[str, dict] = {}  # what the page is told in place of the answer, by question

    def answer(route) -> None:
        said = route.fetch().json()
        name = route.request.url.split("/api/estimation/")[1].split("?")[0]
        route.fulfill(json={**said, **changed.get(name, {})})

    page.route("**/api/estimation/*", answer)
    going = {"name": "modes", "specification": None, "status": "running", "seconds": 3, "lines": []}
    for told, says, button in (
        ({}, "see what the new coefficients do", "Run with them"),
        ({"report": {"changed": True}}, "fit it again", "Fit it again"),
        ({"report": {"standing": "dropped"}}, "fit it again", "Fit it again"),
        ({"report": {"standing": "nothing"}}, "change the set-up", "Go to Set-up"),
        ({"report": {"standing": "accepted"}}, "run your project with its new coefficients", "Go to Run"),
        ({"report": {"fit": None}}, "start the fit", "Start the fit"),
        (
            {"report": {"fit": None}, "plan": {"problems": ["No such column."]}},
            "fill in what is missing",
            "Show me where",
        ),
        ({"going": going}, "wait, it is fitting", "Stop"),
        ({"going": {**going, "name": "others"}}, "wait for the other fit", None),
        ({"going": {**going, "status": "failed"}}, "see why it did not finish", "Fit it again"),
    ):
        changed.clear()
        changed.update(told)
        page.goto("about:blank")
        go(page, surveyed, "estimation/modes")
        step = page.get_by_role("region", name="Next step")
        step.get_by_text(f"Next: {says}", exact=True).wait_for()
        buttons = step.get_by_role("button")
        assert (buttons.last.inner_text() if buttons.count() else None) == button, says
    page.goto("about:blank")  # a page asks how a fit goes until it is left, and what is under way then needs no answer
    page.unroute_all(behavior="ignoreErrors")


def test_the_numbers_that_an_import_holds_are_seen_and_fitted_after_all(surveyed, page):
    city = folder_of(surveyed)
    beside, mine = city / "packages/travel/models/tour_mode.parameters.yaml", city / "estimations/modes/estimation.yaml"
    text = (
        "parameters:\n- {rows: {tour_mode: wtp_wait}}\nfixed:\n  tour_mode: [b_cost, 'asc[*/ferry]']  # constrain T\n"
    )
    beside.write_text(text)
    mine.parent.mkdir(parents=True)
    mine.write_text("survey: ../../../survey\nmodels:\n  tour_mode: {observed: tours.said}\n")
    go(page, surveyed, "estimation/modes")
    page.get_by_text("It fits up to 1 coefficient").wait_for()
    numbers = page.get_by_role("group", name="Coefficients of Tour mode")
    numbers.get_by_text("1 of 24 coefficients fitted").wait_for()
    numbers.get_by_role("checkbox", name="Fit b_cost").click()
    page.get_by_text("It fits up to 2 coefficients").wait_for()
    assert "fixed:\n  tour_mode: ['asc[*/ferry]']" in beside.read_text() and "parameters" not in mine.read_text()
    page.get_by_role("button", name="Change it for this one").click()
    page.get_by_role("button", name="Change it for this one").wait_for(state="detached")
    assert yaml.safe_load(mine.read_text())["fixed"] == {"tour_mode": ["asc[*/ferry]"]}
    page.get_by_role("button", name="Models").click()
    revert_all(page)
    page.get_by_text("Everything is back as it was").wait_for()
    assert beside.read_text() == text


def test_a_specification_is_made_fitted_compared_and_written_with_no_file_opened(surveyed, page):
    city = folder_of(surveyed)
    home = city / "estimations/modes"
    home.mkdir(parents=True)
    (home / "estimation.yaml").write_text(
        "survey: ../../../survey\nmodels:\n  tour_mode: {observed: tours.said}\n"
        "parameters:\n- {rows: {tour_mode: [b_cost, mu]}, group: each}\n"
    )
    before = (city / CSV).read_text()
    go(page, surveyed, "estimation/modes")
    page.get_by_role("button", name="Specifications").click()
    page.get_by_role("button", name="+ Another specification").click()
    page.get_by_role("textbox", name="Name").fill("active_nest")
    page.get_by_role("button", name="Make it").click()
    page.get_by_role("button", name="Change its terms").click()
    page.get_by_role("navigation", name="Parts of the model").get_by_role("button", name="Nests").click()
    for name in ("Walk", "Bike"):
        page.locator(".lf", has_text=name).click()
    page.get_by_label("New nest").fill("active")
    page.get_by_role("button", name="Make a nest of them").click()
    page.get_by_label("active, nest scale").wait_for()
    page.get_by_role("button", name="Done").click()
    page.get_by_text("nests.active").wait_for()  # what differs
    assert (city / CSV).read_text() == before

    page.get_by_role("button", name="Fit it", exact=True).click()
    page.get_by_role("heading", name="The project's model beside active_nest").wait_for(timeout=60 * SECONDS)
    page.get_by_role("button", name="Fit it", exact=True).click()
    page.get_by_text("The two say the same of every choice").wait_for(timeout=60 * SECONDS)
    page.get_by_text("stays: too few choices tell").wait_for()  # the scale of the new nest
    page.set_viewport_size({"width": 1280, "height": 640})
    page.get_by_role("button", name="Write it to the project").click()
    page.get_by_role("region", name="Write it to the project").wait_for()
    page.get_by_role("heading", name="What is written").wait_for()
    page.wait_for_function(  # it scrolls there, and the strip is not over it
        """() => document.querySelector("[aria-label='Write it to the project']").getBoundingClientRect().top
            >= document.querySelector(".next").getBoundingClientRect().bottom""",
        timeout=2 * SECONDS,
    )
    page.get_by_role("radio", name="Keep it as a scenario").click()
    page.get_by_text("Compare a policy only with a run on the same model").wait_for()
    page.get_by_role("radio", name="Replace the project's model").click()
    ahead = first_late(page, "/api/estimation/ahead")
    # a file of the project changes, as when a fit ends, and the page asks again
    with (city / "project.yaml").open("a") as file:
        file.write("# a note\n")
    once(page, lambda: ahead)
    page.get_by_role("button", name="Replace the model").click()  # before the answer
    ahead[0][0].fulfill(response=ahead[0][1])
    page.unroute(re.compile("/api/estimation/ahead"))
    page.get_by_text("active_nest is the project's model now").wait_for()
    assert "mu,active," in (city / CSV).read_text()
    page.get_by_role("status", name="Written").get_by_role("button", name="Undo").click()
    page.get_by_role("status", name="Written").wait_for(state="detached")
    assert (city / CSV).read_text() == before


def painted(box, change):
    """Every value that a control showed from the change until half a second after it."""
    box.evaluate("""(el) => { const seen = window.seen = []; const look = () => {
        const v = el.type === "checkbox" ? el.checked : el.value;
        if (seen.at(-1) !== v) seen.push(v);
        if (window.seen === seen) requestAnimationFrame(look); }; look(); }""")
    change(box)
    box.page.wait_for_timeout(500)  # the page writes, waits 0.15 s and reads again
    return box.evaluate("() => { const seen = window.seen; window.seen = null; return seen; }")


def entered(text):
    return lambda box: (box.fill(text), box.press("Enter"))


def test_what_is_picked_or_typed_in_an_estimation_stays_in_sight_while_it_is_saved(surveyed, page):
    mine = folder_of(surveyed) / "estimations/modes/estimation.yaml"
    mine.parent.mkdir(parents=True)
    mine.write_text("survey: ../../../survey\nmodels:\n  tour_mode: {}\nparameters:\n- {rows: {tour_mode: '*'}}\n")
    go(page, surveyed, "estimation/modes")
    chose = page.get_by_label("What people chose")
    chose.locator("option[value='tours.said']").wait_for(state="attached")  # the survey is read
    assert painted(chose, lambda box: box.select_option("tours.said")) == ["", "tours.said"]
    page.get_by_role("button", name="Limits, and coefficients that are fitted as one").click()
    page.get_by_role("region", name="What is fitted").get_by_role("button", name="More settings").click()
    assert painted(page.get_by_label("Highest").first, entered("2")) == ["", "2"]
    raw = once(page, lambda: yaml.safe_load(mine.read_text()), lambda got: "move" in got["parameters"][0])
    assert raw["models"] == {"tour_mode": {"observed": "tours.said"}} and raw["parameters"][0]["move"][1] == 2


def test_what_is_taken_out_of_an_estimation_goes_at_once_and_comes_back_when_it_is_refused(surveyed, page):
    city = folder_of(surveyed)
    mine = city / "estimations/modes/estimation.yaml"
    mine.parent.mkdir(parents=True)
    each = "- {rows: {tour_mode: asc}, group: each}\n- {rows: {tour_mode: b_cost}}\n"
    mine.write_text(f"survey: ../../../survey\nmodels:\n  tour_mode: {{observed: tours.said}}\nparameters:\n{each}")
    go(page, surveyed, "estimation/modes")
    page.get_by_text("Ready.").wait_for()
    entries = page.locator(".en-rules > .cs-card")
    page.get_by_role("button", name="Limits, and coefficients that are fitted as one").click()
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "estimation/setup" in r.url else None)
    with held_back(page, "/api/estimation$"):
        entries.nth(1).get_by_role("button", name="Take out").click()
        entries.nth(1).wait_for(state="detached")  # with no answer yet
        assert "b_cost" in mine.read_text()
    once(page, mine.read_text, lambda text: "b_cost" not in text)
    page.wait_for_timeout(500)
    assert entries.count() == 1 and len(asked) == 1  # and what the edit wrote is read once

    page.get_by_role("button", name="+ Add a set").click()
    entries.nth(1).wait_for()
    page.route(
        re.compile("/api/estimation$"),
        lambda route: route.fulfill(status=409, json={"error": "the file is read only"}),
    )
    entries.nth(1).get_by_role("button", name="Take out").click()
    page.get_by_role("alert").get_by_text("the file is read only").wait_for()
    assert page.get_by_role("alert").bounding_box()["y"] < page.viewport_size["height"]
    entries.nth(1).wait_for()


def test_a_tick_in_the_table_of_numbers_shows_at_once_and_is_taken_back_when_it_is_refused(surveyed, page):
    mine = folder_of(surveyed) / "estimations/modes/estimation.yaml"
    mine.parent.mkdir(parents=True)
    every = "parameters:\n- {rows: {tour_mode: '*'}, group: each}\n"
    mine.write_text(f"survey: ../../../survey\nmodels:\n  tour_mode: {{observed: tours.said}}\n{every}")
    page.set_viewport_size({"width": 390, "height": 844})
    go(page, surveyed, "estimation/modes")
    numbers = page.get_by_role("group", name="Coefficients of Tour mode")
    low, train = numbers.get_by_role("checkbox", name=re.compile("Fit Constant · Low")), re.compile("· Low.*, Train:")
    with held_back(page, "/api/estimation$"):
        low.click()
        numbers.get_by_text("21 of 24 coefficients fitted").wait_for()  # with no answer yet
        assert not low.is_checked() and "fixed" not in mine.read_text()
    fixed = once(page, lambda: yaml.safe_load(mine.read_text()).get("fixed"), bool)
    assert fixed == {"tour_mode": "asc[low/*]"}
    numbers.get_by_role("button", name=train).click()  # one of the row
    numbers.get_by_text("22 of 24 coefficients fitted").wait_for()
    assert low.evaluate("box => box.indeterminate")
    late = first_late(page, "/api/estimation$")
    low.click()  # some of them: a click fits them all
    numbers.get_by_text("24 of 24 coefficients fitted").wait_for()
    once(page, mine.read_text, lambda text: "fixed" not in text)
    once(page, lambda: late)  # its answer is held back before the next route takes over
    page.route(
        re.compile("/api/estimation$"),
        lambda route: route.fulfill(status=409, json={"error": "the file is read only"}),
    )
    low.click()
    page.get_by_role("alert").get_by_text("the file is read only").wait_for()
    with page.expect_response(re.compile("/api/estimation$")):
        late[0][0].fulfill(response=late[0][1])  # the answer to the edit before comes only now
    page.wait_for_timeout(500)  # the page has read it
    assert page.get_by_role("alert").get_by_text("the file is read only").is_visible()
    numbers.get_by_text("24 of 24 coefficients fitted").wait_for()
    assert low.is_checked()
    assert page.evaluate("document.documentElement.scrollWidth") == 390  # the columns slide inside the table


def test_what_is_picked_or_typed_in_a_calibration_stays_in_sight_while_it_is_saved(calibrated, page):
    go(page, calibrated, "calibration/tight")
    highest = page.get_by_label("Highest").first
    assert painted(highest, entered("2"))[1:] == ["2"]
    page.get_by_role("region", name="Method").get_by_role("button", name="More settings").click()
    through = page.get_by_label("Stop each pass after")
    last = through.locator("option").last.get_attribute("value")
    assert painted(through, lambda box: box.select_option(last)) == ["", last]
    target = page.get_by_role("group", name="Target by_income")
    target.get_by_role("button", name="More settings").click()
    assert painted(target.get_by_label("Only report it"), lambda box: box.click()) == [True, False]
    gap = target.get_by_label("How a gap counts")
    assert painted(gap, lambda box: box.select_option("absolute")) == ["squared", "absolute"]


def test_why_an_edit_of_a_calibration_was_refused_stays_when_the_answer_before_comes_late(calibrated, page):
    go(page, calibrated, "calibration/tight")
    only = page.get_by_role("group", name="Target by_income")
    only.get_by_role("button", name="More settings").click()
    late = first_late(page, "/api/calibration$")
    page.get_by_label("Highest").first.fill("2")
    page.get_by_label("Highest").first.press("Enter")
    once(page, lambda: late)
    page.route(
        re.compile("/api/calibration$"),
        lambda route: route.fulfill(status=409, json={"error": "the file is read only"}),
    )
    only.get_by_label("How a gap counts").select_option("absolute")
    said = page.get_by_role("alert").get_by_text("the file is read only")
    said.wait_for()
    with page.expect_response(re.compile("/api/calibration$")):
        late[0][0].fulfill(response=late[0][1])
    page.wait_for_timeout(500)  # the page has read it
    assert said.is_visible()


def test_an_estimation_is_made_and_changed_on_a_phone(surveyed, page):
    page.set_viewport_size({"width": 390, "height": 844})
    city = folder_of(surveyed)
    go(page, surveyed, "estimation")
    page.get_by_label("Add a model").select_option("tour_mode")
    page.get_by_role("textbox", name="Name").fill("modes")
    page.get_by_role("button", name="Make the estimation").click()
    page.get_by_text("Not ready to start.").wait_for()  # the survey has no such column
    page.get_by_label("What people chose").select_option("tours.said")
    page.get_by_text("Ready.").wait_for()
    page.get_by_role("button", name="Limits, and coefficients that are fitted as one").click()
    page.get_by_role("region", name="What is fitted").get_by_role("button", name="More settings").click()
    page.get_by_label("Highest").first.fill("2")
    page.get_by_label("Highest").first.press("Enter")
    page.get_by_role("button", name="24 coefficients", exact=True).click()
    page.get_by_text("any to +2").first.wait_for()
    raw = yaml.safe_load((city / "estimations/modes/estimation.yaml").read_text())
    assert raw["parameters"][0]["move"] == [float("-inf"), 2]
    assert page.evaluate("document.documentElement.scrollWidth") == 390  # nothing is wider than the phone


def test_a_calibration_of_the_project_is_changed_on_a_phone(calibrated, page):
    page.set_viewport_size({"width": 390, "height": 844})
    folder = folder_of(calibrated) / "calibrations" / "tight"
    go(page, calibrated, "calibration/tight")
    page.get_by_label("Target of Mid, Bike").fill("20")
    page.get_by_label("Target of Mid, Bike").press("Enter")
    page.get_by_role("button", name="Save 1 row").click()
    page.get_by_role("button", name="Save 1 row").wait_for(state="detached")
    assert "mid,bike,0.2" in (folder / "by_income.csv").read_text()
    page.get_by_role("button", name="Which of them").click()
    page.get_by_role("button", name="Bus").click()
    page.get_by_text("4 groups to meet").wait_for()
    page.get_by_label("Highest").fill("2")
    page.get_by_label("Highest").press("Enter")
    page.get_by_role("button", name="By trial").click()
    page.get_by_role("button", name="By trial", pressed=True).wait_for()
    raw = yaml.safe_load((folder / "calibration.yaml").read_text())
    assert raw["parameters"][0]["rows"] == {"tour_mode": "asc[*/train|bike|walk|bus]"}
    assert (raw["parameters"][0]["move"], raw["method"]) == ([-0.1, 2], "spsa")
    assert page.evaluate("document.documentElement.scrollWidth") == 390  # nothing is wider than the phone


def test_a_calibration_stopped_past_the_passes_of_its_file_carries_on_with_more(to_calibrate, page, monkeypatch):
    city = folder_of(to_calibrate)
    summaries = city / "packages" / "travel" / "models" / "summaries.yaml"
    summaries.write_text(summaries.read_text().replace("tolerance: 0.005", "tolerance: 0.000001"))
    with (city / "calibrations" / "modes" / "calibration.yaml").open("a") as f:
        f.write("method: {use: newton, newton: {max_calls: 5}}\npasses: 1\n")
    made = calibrate.Pass.__init__

    def init(self, project, at, values, number=1):
        if number > 2:
            raise KeyboardInterrupt  # Ctrl-C as the third pass starts
        made(self, project, at, values, number)

    monkeypatch.setattr(calibrate.Pass, "__init__", init)
    assert main(["calibrate", "modes", str(city), "--passes", "9", "--name", "try_b"]) == 130
    go(page, to_calibrate, "run/calibrate/modes")
    page.get_by_role("region", name="Carry on").get_by_text("Saved as runs/try_b").wait_for()  # not its own name
    page.get_by_role("button", name="Carry on from pass 2").click()
    # without --passes no pass would follow
    page.get_by_text("calibrate modes --resume --name try_b --passes 4").first.wait_for()


def test_what_few_runs_need_is_under_a_fold_that_says_how_much_of_it_is_set(app, page):
    go(page, app, "run")
    page.get_by_role("button", name="More settings").click()
    page.get_by_text("needs simulated choices").wait_for()
    assert page.get_by_label("Scenarios start from").count() == 0  # none is ticked
    page.get_by_role("checkbox", name="The project as it is").uncheck()
    page.get_by_role("checkbox", name="short_walks").check()
    page.get_by_label("Scenarios start from").select_option("nothing: from the start")
    page.get_by_role("textbox", name="households", exact=True).fill("90")
    page.get_by_text("--cold --option households=90").wait_for()
    page.get_by_role("button", name="More settings (2 set)").click()
    page.get_by_text("--cold --option households=90").wait_for()  # folded away, it still counts


@pytest.fixture
def looped(tmp_path):
    """The test city with its travel steps in a demand and supply loop."""
    yield from served(copy_loop(tmp_path / "city"))


def test_the_limits_of_a_loop_are_typed_on_its_page(looped, page):
    project = folder_of(looped) / "project.yaml"
    before = project.read_bytes()
    go(page, looped)
    head = page.locator(".loop-head")
    head.click()
    page.get_by_role("heading", name="demand_supply", exact=True).wait_for()
    passes = page.get_by_label("Most passes of loop demand_supply")
    under = page.get_by_label("Stop loop demand_supply once demand moves under, in percent")
    passes.wait_for()
    assert (passes.input_value(), under.input_value()) == ("12", "5")

    passes.fill("7")
    passes.press("Enter")
    sees(page, "1 number changed", ".savebar")
    under.fill("")
    under.press("Enter")
    sees(page, "2 numbers changed", ".savebar")
    sees(page, "at most 7 passes", ".loop-head")
    text = project.read_text(encoding="utf-8")
    assert "max_iterations: 7" in text and "until: {}" in text

    page.reload()  # the address keeps the loop's page
    passes.wait_for()
    assert passes.input_value() == "7"
    page.get_by_role("button", name="Revert this loop").click()
    sees(page, "Everything is back as it was.", ".savebar")
    page.wait_for_function("() => document.querySelector('.looppage input').value === '12'")
    assert under.input_value() == "5" and project.read_bytes() == before


@pytest.mark.parametrize("typed", [["7", "20"], ["7", "6"], ["7", "12"], ["7", "8", "15"]])
def test_a_limit_of_a_loop_typed_while_the_one_before_is_saved_is_the_one_kept(looped, page, monkeypatch, typed):
    written = edits_of(looped, monkeypatch)
    go(page, looped, "loop:demand_supply")
    type_over(page, written, page.get_by_label("Most passes of loop demand_supply"), typed, "1 number changed")
    project = folder_of(looped) / "project.yaml"
    assert f"max_iterations: {typed[-1]}\n" in project.read_text(encoding="utf-8")


def test_a_limit_being_typed_stays_when_another_program_changes_it(looped, page, monkeypatch):
    """The page says what the number was when the typing began, by which the app refuses the edit (test_ui_loop_settings.py)."""
    ws, asked = looped.answers.workspace, []
    monkeypatch.setattr(ws, "edit", lambda step, file, op, args: asked.append(args) or {"changes": ws.changes()})
    go(page, looped, "loop:demand_supply")
    box = page.get_by_label("Most passes of loop demand_supply")
    box.click()
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.type("3")
    project = folder_of(looped) / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8").replace("max_iterations: 12", "max_iterations: 10"), "utf-8")
    sees(page, "at most 10 passes", ".loop-head")
    page.keyboard.type("0")
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('.looppage input').value === '10'")  # what the file still has
    assert [(a["value"], a["was"]) for a in asked] == [("30", "12")]


@pytest.fixture
def three(tmp_path):
    """The test city with its three packages, a stage each: travel, landuse, housing."""
    yield from served(copy_city(tmp_path / "city", "travel", "landuse", "housing"))


def order_of(page):
    return page.locator(".arrange [data-stage]").evaluate_all("(rows) => rows.map((r) => r.dataset.stage)")


def test_the_run_is_arranged_by_arrows_and_by_dragging_and_goes_back(three, page):
    project = folder_of(three) / "project.yaml"
    before = project.read_bytes()
    go(page, three)
    page.get_by_role("button", name="Arrange").click()
    page.get_by_role("heading", name="Arrange the run").wait_for()
    page.get_by_role("button", name="Move Housing up").click()
    page.get_by_role("button", name="Move Housing up").click()  # before the first is saved
    sees(page, "1 thing changed", ".savebar")
    page.wait_for_function("() => document.querySelector('.arrange .ano').textContent === '1 to 3'")
    assert order_of(page) == ["housing.housing", "travel.travel", "landuse.landuse"]
    assert "run: [housing, travel, landuse]" in project.read_text(encoding="utf-8")

    page.locator('[data-stage="housing.housing"]').drag_to(page.locator('[data-stage="landuse.landuse"]'))
    page.get_by_text("No changes. Move a stage").wait_for()
    assert order_of(page) == ["travel.travel", "landuse.landuse", "housing.housing"]
    assert project.read_bytes() == before


def test_stages_are_put_in_a_loop_and_over_its_edge_on_a_phone(three, page):
    project = folder_of(three) / "project.yaml"
    before = project.read_bytes()
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, three, "run:")
    page.get_by_role("button", name="Put stages in a loop").click()
    page.get_by_label("Its name").fill("prices")
    page.get_by_label("From").select_option("landuse.landuse")
    page.get_by_role("button", name="Put them in a loop").click()
    page.get_by_label("Most passes of loop prices").wait_for()
    with page.expect_response(lambda r: "edit" in r.url):
        page.get_by_role("button", name="Move Housing up").click()
    page.wait_for_function("() => document.querySelectorAll('.abox .ar').length === 2")
    sees(page, "1 thing changed", ".savebar")
    assert "steps: [landuse, housing]" in project.read_text(encoding="utf-8")
    assert page.evaluate("document.documentElement.scrollWidth") <= 390

    page.get_by_role("button", name="Take out loop prices").click()
    page.get_by_text("No changes. Move a stage").wait_for()
    assert project.read_bytes() == before


def test_a_new_step_gets_a_term_a_rule_and_a_place_in_the_loop_and_runs_with_no_file_opened(looped, page):
    project = folder_of(looped)
    go(page, looped)
    page.get_by_role("button", name="Add a step").click()
    page.get_by_role("button", name="Add: Yes or no").click()
    page.wait_for_function("document.activeElement.matches('.aform input')")
    page.keyboard.type("owns_ebike")
    page.get_by_label("What it decides").fill("Each person owns an e-bike, or not.")
    page.get_by_label("Who chooses").select_option("persons")
    page.get_by_label("Runs after").select_option("travel.tour_mode")  # which is in the loop
    page.get_by_role("button", name="Add it").click()
    page.get_by_role("heading", name="owns_ebike").wait_for()
    sees(page, "Each person owns an e-bike, or not.", "main")

    page.get_by_role("button", name="Add a term").click()
    page.keyboard.type("0.02 * age # Age")
    page.keyboard.press("Enter")
    sees(page, "2 things changed", ".savebar")
    page.get_by_role("navigation", name="Parts of the model").get_by_role("button", name="Availability").click()
    page.get_by_role("button", name="Add a rule").click()
    page.get_by_label("Alternative").select_option("yes")
    page.get_by_role("combobox", name="Formula").click()
    page.keyboard.type("person.age >= 18")
    page.keyboard.press("Enter")
    sees(page, "3 things changed", ".savebar")
    sees(page, "No problems found", "header")

    page.get_by_role("button", name="Run", exact=True).click()
    page.get_by_label("Save it as").fill("with_bikes")
    page.get_by_role("button", name="Start the run").click()
    page.get_by_role("heading", name="with_bikes finished").wait_for(timeout=90 * SECONDS)
    out = json.loads((project / "runs/with_bikes/run.json").read_text(encoding="utf-8"))
    assert out["status"] == "finished"


def test_a_step_that_was_taken_out_is_added_again_on_a_phone_and_undone(app, page, city):
    models, project = city / "packages/travel/models", city / "project.yaml"
    models.joinpath("shoes.yaml").write_text(
        "description: What each person walks in.\nas: shoes\nmodel: shoes\nunit: persons\nprobabilities:\n"
        "  table: shoes.csv\n  match: []\n",
        encoding="utf-8",
    )
    models.joinpath("shoes.csv").write_text("boots,trainers\n1,1\n", encoding="utf-8")
    before = project.read_bytes()
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, app, "add:")
    page.get_by_role("button", name="Add: shoes").click()
    sees(page, "It fits here.", ".aform")
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.get_by_role("button", name="Add it").click()
    page.get_by_role("heading", name="shoes").wait_for()
    page.get_by_role("button", name="Revert this model").click()
    page.get_by_role("heading", name="Add a step").wait_for()  # the step is out of the run again
    assert project.read_bytes() == before and models.joinpath("shoes.csv").exists()  # a file that was there stays


def test_a_flow_is_added_shown_and_taken_out(looped, page):
    project = folder_of(looped) / "project.yaml"
    before = project.read_bytes()
    go(page, looped, "run:")
    page.get_by_role("button", name="Add a flow").click()
    page.wait_for_function("() => document.activeElement.matches('.aform input')")  # ready to type in
    page.keyboard.type("once")
    page.keyboard.press("Enter")
    page.locator(".vtabs .sht[aria-current=true]", has_text="once").wait_for()
    page.get_by_role("button", name="Take out loop demand_supply").click()
    settled(page)
    text = project.read_text(encoding="utf-8")
    assert "  once:\n" in text and text.count("loop:") == 1
    held = []  # another flow is picked while an edit of this one is on its way
    page.route("**/edit*", lambda route: held.append(route))
    page.get_by_role("button", name=re.compile("^Move .* down$")).first.click()
    page.locator(".savebar").get_by_text("saving").wait_for()
    page.locator(".vtabs .sht", has_text="default").click()
    held[0].continue_()
    page.unroute("**/edit*")
    page.locator(".abox").wait_for()
    page.locator(".vtabs .sht[aria-current=true]", has_text="default").wait_for()
    page.locator(".vtabs .sht", has_text="once").click()
    page.get_by_role("button", name="Take out flow once").click()
    page.get_by_text("No changes. Move a stage").wait_for()
    page.locator(".vtabs").wait_for(state="detached")  # with the next reading of the run order
    assert project.read_bytes() == before


# ------------------------------------------------------------------ the Explain screen (tests/day_project.py)
WORKERS = day_project.MADE_UP + 4  # three adults who go to work, in both runs
CREDIT = "Zones: drawn for a test"
# the zones in kilometres: west, south, east, north. South, zone 13, is a long strip
AREAS = {
    11: (-1, 2, 1, 4),
    12: (1, -1, 3, 1),
    13: (-6, -5, 6, -3),
    14: (3, -1, 5, 2),
    15: (-4, -1, -2, 1),
    16: (8, 8, 10, 10),
}


@pytest.fixture(scope="module")
def lived(tmp_path_factory):
    """The folder of a project with two runs: base, the newest, and small, which has the first few of the same households. It is
    only for copies: an app writes in the folder that it serves, and no file that it is at can be copied."""
    root = day_project.make(tmp_path_factory.mktemp("days") / "project")
    day_project.run(root, "small", others=5)
    dashboard_city.edit_meta(day_project.run(root), ended="2999-01-01T00:00:00")
    return root


@pytest.fixture(scope="module")
def days(lived, tmp_path_factory):
    yield from served(shutil.copytree(lived, tmp_path_factory.mktemp("served") / "project"))


@pytest.fixture(scope="module")
def shaped(lived, tmp_path_factory):
    """The same project, which also has the shapes of its zones."""
    root = shutil.copytree(lived, tmp_path_factory.mktemp("shaped") / "project")
    shape(root, AREAS)
    with (root / "project.yaml").open("a", encoding="utf-8") as project:
        project.write(f"map: {{zones: inputs/zones.geojson, credit: '{CREDIT}'}}\n")
    yield from served(root)


def shape(root: Path, areas: dict[int, tuple[float, float, float, float]]) -> None:
    """Write inputs/zones.geojson, whose zones are these rectangles."""
    features = []
    for zone, (west, south, east, north) in areas.items():
        ring = [(west, south), (east, south), (east, north), (west, north), (west, south)]
        area = {"type": "Polygon", "coordinates": [[(x / 111, y / 111) for x, y in ring]]}  # in degrees
        features.append({"type": "Feature", "properties": {"zone_id": zone}, "geometry": area})
    zones = json.dumps({"type": "FeatureCollection", "features": features})
    (root / "inputs" / "zones.geojson").write_text(zones, encoding="utf-8")


@pytest.fixture
def unshaped(lived, tmp_path):
    """The same project, whose shapes are not there yet, with the command that brings them."""
    root = shutil.copytree(lived, tmp_path / "project")
    shape(root, AREAS)
    (root / "inputs" / "zones.geojson").rename(root / "kept.geojson")
    (root / "get.py").write_text("import shutil, sys\nshutil.copy(*sys.argv[1:])\n", encoding="utf-8")
    with (root / "project.yaml").open("a", encoding="utf-8") as project:
        project.write(
            "map: {zones: inputs/zones.geojson}\nfetch:\n  the shapes:\n    files: [zones.geojson]\n"
            "    command: '{python} {here}/get.py {here}/kept.geojson {inputs}/zones.geojson'\n"
        )
    yield from served(root)


def test_explain_brings_the_shapes_that_its_map_lacks(unshaped, page, tmp_path):
    def pointless(route):  # its zones have points, which a map draws without shapes: as if they had none
        answer = route.fetch()
        shaped = (tmp_path / "project/inputs/zones.geojson").exists()
        route.fulfill(response=answer, json=answer.json() if shaped else {**answer.json(), "points": None})

    page.route("**/api/map?*", pointless)
    go(page, unshaped, "explain/base")
    page.get_by_role("status").filter(has_text="There is no map yet").wait_for()
    page.get_by_role("button", name="Get it").click()
    page.get_by_role("button", name="Run it").click()
    page.locator(".hh-map").wait_for()  # with no reload


def test_a_chart_is_opened_large_and_saved_as_a_picture(shaped, page):
    """What was picked stays as it was, the keyboard goes round in it, and the picture says what it is of by itself."""
    go(page, shaped, "results?base=base&runs=small&open=tour_mode_choice&view=values")
    card = page.locator(".cpanel")
    says = shown_alone(page, card)
    assert "tour_mode_choice" in says and "small" in says  # the runs, which the page says above the chart
    card.get_by_role("button", name="Open large: tour_mode_choice").click()
    stops, on = (
        page.locator("[data-large] :is(a, button, select, input)").count(),
        "!!document.activeElement.closest('[data-large]')",
    )
    for key in ["Tab"] * (2 + stops) + ["Shift+Tab"] * 3:
        page.keyboard.press(key)
        assert page.evaluate(on)
    # a Tab that moves nothing by itself, as Safari's own may pass over buttons: the app takes each step
    step = """() => { const was = document.activeElement;
        was.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true }));
        return was !== document.activeElement; }"""
    for _ in range(stops):
        assert page.evaluate(step) and page.evaluate(on)
    page.mouse.click(2, 2)  # beside it
    page.locator("[data-large]").wait_for(state="detached")
    card.get_by_role("button", name="Open large: tour_mode_choice").click()
    page.go_back()  # closes it, and leaves the page where it is
    page.locator("[data-large]").wait_for(state="detached")
    assert page.url.endswith("view=values")

    page.get_by_role("button", name="Map", exact=True).click()
    says = shown_alone(page, page.locator(".cmap"))
    assert CREDIT in says and "Zoom" not in says and "Show all" not in says
    go(page, shaped, "explain")
    assert CREDIT in shown_alone(page, page.locator(".hh-left"))


def test_a_picture_is_refused_in_words_when_a_map_is_of_a_site_that_allows_none(shaped, page):
    go(page, shaped, "results?base=base&open=tour_mode_choice&show=map")
    page.locator(".cmap canvas").first.wait_for()
    page.evaluate(
        "() => { HTMLCanvasElement.prototype.toDataURL = () => { throw new DOMException('no', 'SecurityError'); }; }"
    )
    page.get_by_role("button", name="Save as a picture: map of tour_mode_choice").click()
    sees(page, "Pick another one under Base map")


def test_car_trips_go_along_the_roads_when_asked(lived, serve, page, tmp_path, monkeypatch):
    day_project.on_roads(monkeypatch)
    app = serve(day_project.with_nodes(shutil.copytree(lived, tmp_path / "project")))
    go(page, app, address("base", day_project.FAMILY))
    layers, map_ = page.get_by_role("button", name="Map layers"), page.locator(".zm-items")
    switch = page.get_by_role("checkbox", name="Car trips on roads")
    straight = "as straight lines between zones"
    layers.click()
    assert not switch.is_checked() and "roads" not in map_.get_attribute("aria-label")
    switch.click()
    sees(page, "They follow the roads most used between their zones", ".zm-layers")
    page.locator(".zm-items[aria-label*='car trips along the roads']").wait_for()
    assert f"car trips along the roads, the others {straight}" in map_.get_attribute("aria-label")
    go(page, app, address("base", day_project.FAMILY, 0, "trip_mode_choice:7101"))  # kept: the switch stays on
    sees(
        page,
        "70% of the drivers between the two zones took the way in colour, and others the grey ones",
        ".hh-panel",
    )
    sees(page, "1% took ways that are not drawn", ".hh-panel")
    go(page, app, address("base", day_project.FAMILY, 0, "trip_mode_choice:7103"))
    sees(page, "the roads that all drivers between the two zones took", ".hh-panel")
    # a household with no car trip: the switch says so, and keeps what was picked
    go(page, app, address("base", day_project.AT_HOME))
    if not switch.is_visible():
        layers.click()
    sees(page, "This household has no car trips", ".zm-layers")
    assert switch.is_disabled() and switch.is_checked()
    go(page, app, address("base", day_project.FAMILY, 0, "trip_mode_choice:7103"))
    sees(page, "the roads that all drivers between the two zones took", ".hh-panel")
    if not switch.is_visible():
        layers.click()
    switch.uncheck()
    page.locator(".zm-items:not([aria-label*='roads'])").wait_for()
    assert "all drivers" not in words(page, ".hh-panel")


def told(app, route: str, run: str = "base", **query: object) -> dict:
    """What the app answers when its page asks this of a run."""
    asked = urlencode({"run": run, **query})
    with urlopen(Request(f"http://127.0.0.1:{app.port}/api/{route}?{asked}", headers={"X-Token": app.token})) as answer:
        return json.load(answer)


def percent(chance: float) -> str:
    """A chance from 0.01% to 99%, as the page writes it."""
    return f"{100 * chance:.{0 if chance >= 0.1 else 1 if chance >= 0.01 else 2}f}%"


def workplace(app) -> dict:
    """A choice of where to work, made by one of WORKERS, with more than one zone to go to."""
    choices = told(app, "household", id=WORKERS)["choices"]
    return next(c for c in choices if c["kind"] == "where" and c["chance"] < 0.99)


def address(run: str, *place: object) -> str:
    """Of a household, one of its people (by number), or a choice."""
    return "/".join(["explain", run, *(quote(str(part), safe="") for part in place)])


def arrives(page, place: str) -> None:
    """Wait until the address says that one is there."""
    page.wait_for_function("place => location.hash === `#${place}`", arg=place)


def panel(page, name: str):
    """What stands beside the map: "The household", "The person" or "The choice"."""
    return page.get_by_role("complementary", name=name)


def spot(page, *says: str) -> dict:
    """Where the map says all of this at the pointer: the middle of it in the window, and about how wide and high it is. Waits
    until there is such a place."""
    return page.wait_for_function(
        """says => {
            const map = document.querySelector(".zm-items"), tip = document.querySelector(".zm-tip"), found = [], step = 20;
            if (!map) return null;
            const { left, top, right, bottom } = map.getBoundingClientRect();
            const point = (type, x, y) => map.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: y, pointerType: "mouse" }));
            for (let y = top + step / 2; y < bottom; y += step) {
                for (let x = left + step / 2; x < right; x += step) {
                    point("pointermove", x, y);
                    if (!tip.hidden && says.every((text) => tip.textContent.includes(text))) found.push([x, y]);
                }
            }
            point("pointerleave", 0, 0);
            const free = found.filter(([x, y]) => document.elementFromPoint(x, y) === map);  // no button lies over it
            if (!free.length) return null;
            const [[x0, x1], [y0, y1]] = [0, 1].map((i) => found.map((p) => p[i])).map((v) => [Math.min(...v), Math.max(...v)]);
            const far = ([x, y]) => Math.hypot(x - (x0 + x1) / 2, y - (y0 + y1) / 2);
            const [x, y] = free.reduce((a, b) => far(b) < far(a) ? b : a);
            return { x, y, wide: x1 - x0 + step, high: y1 - y0 + step };
        }""",
        arg=list(says),
        polling=100,  # the page has work to do in between
    ).json_value()


# how many pixels a metre is on the map, by its scale
SCALE = """() => {
    const scale = document.querySelector(".zm-scale"), [long, unit] = scale.textContent.split(" ");
    return parseFloat(scale.style.width) / (long * (unit === "km" ? 1000 : 1));
}"""
CLOCK = "Number(document.querySelector('[role=slider]').getAttribute('aria-valuenow'))"  # in minutes after midnight
# keeps in `places` where each label of the map has been written: its name -> ["x,y", ...]
WRITTEN = """
    const write = CanvasRenderingContext2D.prototype.fillText;
    window.places = {};
    CanvasRenderingContext2D.prototype.fillText = function (text, x, y) {
        if (this.canvas.matches(".zm-items") && this.textAlign === "left" && this.font.startsWith("600")) {
            const at = window.places[text] ||= [], now = [x, y].map(Math.round).join();
            if (!at.includes(now)) at.push(now);
        }
        return write.call(this, text, x, y);
    };
"""


def test_a_household_leads_to_a_person_and_a_choice_and_back(days, page):
    go(page, days)
    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Explain").click()
    first = told(days, "households", sort="rare")["rows"][0]  # of the newest run
    its = told(days, "household", id=first["id"])
    page.get_by_role("heading", name=its["title"], level=1).wait_for()
    person = its["people"][0]
    choice = next(c for c in its["choices"] if person["n"] in c["who"] and c["kind"] == "how")
    house, one, why = (panel(page, name) for name in ("The household", "The person", "The choice"))
    house.get_by_role("button", name=re.compile(f"^1 {person['name']}")).click()
    one.get_by_role("heading", name=person["name"]).wait_for()
    mine = [c for c in its["choices"] if person["n"] in c["who"]]
    rows = one.locator(".hh-ch")  # every choice where it was made, none of them folded away
    assert [label.split(":")[0] for label in rows.evaluate_all("all => all.map((e) => e.title)")] == [
        c["title"] for c in mine
    ]
    sure = [c["chance"] > 0.9995 for c in mine]  # no real alternative: grey, in its place
    assert rows.evaluate_all("all => all.map((e) => e.classList.contains('hh-sure') && e.checkVisibility())") == sure
    assert one.get_by_text("no real alternative").count() == any(sure)
    one.get_by_role("button", name=re.compile(f"^{choice['title']}: {choice['took']}")).first.click()

    def on_the_choice() -> None:
        arrives(page, address("base", its["id"], person["n"], choice["id"]))
        why.get_by_role("heading", name=choice["title"]).wait_for()
        sees(
            page, f"{percent(choice['chance'])} probability, ", ".hh-answer"
        )  # and its place, once the options are there
        assert why.get_by_role("option", name=re.compile(", the one chosen$")).get_by_text(choice["took"]).count() == 1

    on_the_choice()
    page.reload()
    on_the_choice()
    why.get_by_role("button", name=re.compile("^‹ The day of")).click()
    one.get_by_role("heading", name=person["name"]).wait_for()
    page.go_back()
    on_the_choice()
    page.go_back()
    one.get_by_role("heading", name=person["name"]).wait_for()
    page.go_back()
    house.get_by_role("heading", name="The least likely choices of the day").wait_for()
    trip = next(trip for trip in its["trips"] if trip["id"] == person["trips"][0])
    page.get_by_role("region", name="The day, hour by hour").locator(".hh-trip").first.click()  # there at once
    arrives(page, address("base", its["id"], person["n"], trip["why"]["how"]))
    why.wait_for()


def test_a_household_is_found_by_its_number_and_the_next_is_one_click_away(days, page):
    go(page, days, "explain")
    button = page.get_by_role("button", name="Find a household")
    button.click()
    box = page.get_by_role("dialog", name="Find a household")
    rows, field = box.locator(".hh-homes button"), box.get_by_role("searchbox")
    page.wait_for_function("document.activeElement.matches('.hh-pop input')")  # one can type at once
    box.get_by_role("button", name="Most trips").click()
    rows.first.get_by_text("11 trips").wait_for()
    assert "3 people in North" in rows.first.inner_text()
    box.get_by_role("button", name="Number", exact=True).click()
    rows.first.get_by_text(f"Number {day_project.ONE_HOUR}").wait_for()
    page.keyboard.press("Escape")
    box.wait_for(state="detached")
    button.click()
    field.fill("99999")
    sees(page, "No household has this number", ".hh-pop")
    assert rows.count() == 0
    field.fill(str(WORKERS))
    rows.first.get_by_text(f"Number {WORKERS}").wait_for()
    assert rows.count() == 1
    rows.first.click()
    box.wait_for(state="detached")
    arrives(page, address("base", WORKERS))
    sees(page, "3 adults in North", "main h1")  # in full for a screen reader, and short on the screen
    assert page.locator("main h1 .hh-some").all_inner_texts() == ["3"] and words(page, "main h1 .hh-town") == "North"

    # from the last one of a page of the list to the first of the page after it, and back
    button.click()
    field.fill("")
    sees(page, "1 to 20 of 46", ".hh-pages")
    rows.last.click()
    ids = [row["id"] for k in (0, 1) for row in told(days, "households", sort="id", page=k)["rows"]]
    arrives(page, address("base", ids[19]))
    for name, at in (("The next household", 20), ("The next household", 21), ("The household before", 20)):
        page.get_by_role("button", name=name).click()
        arrives(page, address("base", ids[at]))
        sees(page, f"household {ids[at]}", "aside")
    page.get_by_role("button", name="The household before").click()
    arrives(page, address("base", ids[19]))


def test_a_random_household_is_one_click_away(days, page):
    go(page, days, address("base", WORKERS, 1))
    page.get_by_role("complementary", name="The person").wait_for()
    button, asked = page.get_by_role("button", name="Random household"), []
    page.on("request", lambda request: asked.append(request.url) if "/api/random?" in request.url else None)
    with held_back(page, "/api/random"):
        button.click()
        button.click()  # the same click: one household, and one step back from it
    page.wait_for_function("was => !location.hash.includes(`/${was}`)", arg=WORKERS)
    assert len(asked) == 1 and f"but={WORKERS}" in asked[0]
    its = page.evaluate("location.hash").split("/")[2]
    sees(page, f"household {its}", "aside")  # everyone in it, not one person
    page.go_back()
    arrives(page, address("base", WORKERS, 1))
    page.go_forward()
    arrives(page, address("base", its))
    before = page.get_by_role("button", name="The household before")
    before.click()  # the way back, also when the household is in no page of the list
    arrives(page, address("base", WORKERS, 1))
    assert before.evaluate("e => e === document.activeElement") or page.evaluate("navigator.vendor").startswith("Apple")

    page.route("**/api/random?*", lambda route: route.fulfill(status=409, json={"error": "the run is gone"}))
    button.click()
    page.get_by_role("alert").get_by_text("the run is gone").wait_for()
    page.unroute("**/api/random?*")
    button.click()
    page.get_by_role("alert").wait_for(state="detached")


def test_the_box_that_finds_a_household_follows_the_keyboard(days, page):
    go(page, days, address("base", WORKERS))
    button = page.get_by_role("button", name="Find a household")
    box = page.get_by_role("dialog", name="Find a household")
    has_the_keyboard, typing = "e => e === document.activeElement", "document.activeElement.matches('.hh-pop input')"
    tab_to(page, button)
    page.keyboard.press("Enter")
    page.wait_for_function(typing)
    page.keyboard.type(str(day_project.FAMILY))
    page.keyboard.press("Enter")  # before the list of it is there
    arrives(page, address("base", day_project.FAMILY))
    box.wait_for(state="detached")
    assert button.evaluate(has_the_keyboard)

    page.keyboard.press("Enter")
    page.wait_for_function(typing)
    page.keyboard.press("Escape")
    box.wait_for(state="detached")
    assert button.evaluate(has_the_keyboard)

    page.keyboard.press("Enter")
    page.wait_for_function(typing)
    tab_to(page, page.get_by_role("application"))  # the map, past the last button of the box
    box.wait_for(state="detached")


def test_the_day_of_one_person_has_a_line_for_each_mode(days, page):
    its = told(days, "household", id=day_project.FAMILY)
    trips = {trip["id"]: trip for trip in its["trips"]}
    person = max(its["people"], key=lambda person: len(person["trips"]))
    its_trips = [trips[trip] for trip in person["trips"]]
    assert len(its_trips) > 3
    looks = ["taxi", "walk", "car", ""]
    names = {"taxi": "Taxi", "walk": "On foot", "car": "By car", "": "By ferry"}
    for i, trip in enumerate(its_trips):
        trip["mode"] = {"is": "X", "says": names[looks[i % 4]], "look": looks[i % 4]}
    early = next(trip for trip in its_trips if trip["mode"]["look"] == "walk")
    early["leave"], early["arrive"] = 4 * 60, 4 * 60 + 20  # so that its line has no room at the start for the name
    page.route("**/api/household?*", lambda route: route.fulfill(json=its))
    day = page.get_by_role("region", name="The day, hour by hour")
    lanes = day.locator(".hh-row:has(.hh-i)")

    def lines() -> list:
        """Of each line of How: what stands at the left, its icon, the name on it, its trips, and whether one of them touches the name."""
        return lanes.evaluate_all("""rows => rows.map((row) => {
            const box = (e) => e.getBoundingClientRect(), name = row.querySelector(".hh-mode"), trips = [...row.querySelectorAll(".hh-trip")];
            return [row.querySelector(".hh-lab").textContent, row.querySelector(".hh-i").className.split("hh-i-")[1], name && name.textContent, trips.length,
                !!name && trips.some((e) => box(e).left < box(name).right && box(name).left < box(e).right)];
        })""")

    def each(look: str) -> int:
        return sum(trip["mode"]["look"] == look for trip in its_trips)

    for width in (1200, 390):
        page.set_viewport_size({"width": width, "height": 800})
        go(page, days, address("base", its["id"], person["n"]))
        lanes.first.wait_for()
        assert lines() == [
            ["HowWalk", "walk", "Walk", each("walk"), False],
            ["Car", "car", "Car", each("car"), False],
            ["Taxi", "taxi", "Taxi", each("taxi"), False],
            ["By ferry", "dot", "By ferry", each(""), False],
        ]
        # each line is drawn as the map draws a trip by its mode: walk in dots, the others here solid, and none of them double
        drawn = lanes.evaluate_all(
            "rows => rows.map((row) => [...row.querySelectorAll('.hh-way line')].map((e) => e.hasAttribute('stroke-dasharray')))"
        )
        assert drawn == [[True], [False], [False], [False]]


def test_a_choice_that_was_changed_later_and_a_time_after_midnight_say_so(days, page):
    def later(asked) -> None:
        """The app's answer, with the first person's way home in the night, and by another mode than was chosen."""
        got = asked.fetch()
        its = got.json()
        person, choices = its["people"][0], {choice["id"]: choice for choice in its["choices"]}
        trip = next(trip for trip in its["trips"] if trip["id"] == person["trips"][-1])
        trip["leave"] = person["stays"][-2]["to"] = 24 * 60 + 36
        trip["arrive"] = person["stays"][-1]["from"] = person["stays"][-1]["to"] = 32 * 60 + 29
        why, first = "The last bus had gone.", "Before that, the model chose"
        choices[trip["why"]["how"]]["now"] = {"says": "By ferry", "zone": None, "why": why, "first": first}
        asked.fulfill(response=got, json=its)

    page.route("**/api/household?*", later)
    go(page, days, address("base", WORKERS, 1))
    day = page.get_by_role("region", name="The day, hour by hour")
    one, why = panel(page, "The person"), panel(page, "The choice")
    day.get_by_title(re.compile(r": work, .* to 0:36 the next day$")).wait_for()
    changed = re.compile(", which a later step changed to By ferry")  # the lists have it beside what was chosen
    one.get_by_role("button", name=changed).wait_for()
    day.get_by_role("button", name=re.compile(": home, 0:36 to 8:29 the next day, ")).click()
    box = why.locator(".hh-answer")
    box.get_by_text("The last bus had gone.").wait_for()
    says = box.inner_text()
    assert says.startswith("By ferry") and says.index("the model chose") < says.index("probability")
    why.get_by_text("The rest is about the first choice,").wait_for()
    assert "home at 0:36 the next day" in why.inner_text()


def test_zones_are_drawn_in_their_shapes_or_else_as_circles(days, shaped, page):
    page.emulate_media(reduced_motion="reduce")  # the map is at once where it is going
    place, south = address("base", WORKERS, 1, workplace(days)["id"]), ("South, zone 13", "Click to compare")
    go(page, days, place)
    circle = spot(page, *south)
    assert 0.5 < circle["wide"] / circle["high"] < 2
    assert page.locator(".zm-credit").count() == 0
    go(page, shaped, place)
    strip = spot(page, *south)
    assert strip["wide"] > 3 * strip["high"]
    sees(page, CREDIT, ".zm-credit")

    was, all_of_it = page.evaluate(SCALE), page.get_by_role("button", name="Show it all")
    assert all_of_it.count() == 0  # nothing has moved yet
    for name, times in (("Zoom in", 1.5), ("Zoom in", 2.25), ("Zoom out", 1.5), ("Show it all", 1)):
        page.get_by_role("button", name=name).click()
        page.wait_for_function(f"was => Math.abs(({SCALE})() / was - {times}) < 0.01", arg=was)
    assert all_of_it.count() == 0

    x, y = strip["x"], strip["y"]
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 100, y - 80, steps=4)
    page.mouse.up()  # the map came with the hand, which clicked nothing
    moved = spot(page, *south)
    assert abs(moved["x"] - x - 100) <= 40 and abs(moved["y"] - y + 80) <= 40
    assert page.get_by_role("heading", name="Why this and not South").count() == 0


def test_the_map_of_results_stays_where_it_was_moved_as_other_zones_are_counted(city, serve, page):
    page.emulate_media(reduced_motion="reduce")
    zones = dashboard_city.tours(city / "runs" / "base")["home_zone"].unique().sort()
    (city / "inputs").mkdir(exist_ok=True)
    shape(city, {zone: (i % 8, i // 8, i % 8 + 1, i // 8 + 1) for i, zone in enumerate(zones)})
    with (city / "project.yaml").open("a", encoding="utf-8") as project:
        project.write("map: {zones: inputs/zones.geojson}\n")
    go(page, serve(city), "results?base=base&show=map&area=zones")
    card = page.get_by_role("article", name="Map")
    card.locator(".cmap-list li").first.wait_for()
    drawn = lambda: page.locator(".zm-ground").evaluate("(c) => c.toDataURL()")
    whole = drawn()
    page.get_by_role("button", name="Zoom in").click()
    once(page, drawn, lambda now: now != whole)
    page.get_by_label("By zone of").select_option("persons.work_zone")
    card.get_by_text("by zone of work zone").wait_for()
    moved = drawn()
    page.get_by_role("button", name="Show it all").click()
    once(page, drawn, lambda now: now != moved)  # it was not showing all of it


def picture(colour: tuple[int, int, int], mark: tuple[int, int] | None = None) -> bytes:
    """A PNG of 256 by 256 pixels in one colour, with a red square of 40 pixels around the mark."""
    rows = np.full((256, 256, 3), colour, np.uint8)
    if mark is not None:
        x, y = mark
        rows[max(0, y - 20) : max(0, y + 20), max(0, x - 20) : max(0, x + 20)] = (255, 0, 0)
    chunk = lambda name, body: struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))
    lines = zlib.compress(b"".join(b"\0" + row.tobytes() for row in rows))
    head = struct.pack(">IIBBBBB", 256, 256, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", lines) + chunk(b"IEND", b"")


# the middle of what became red between two pictures of the page, or null
REDDER = """async (pngs) => {
    const [was, now] = await Promise.all(pngs.map(async (png) => {
        const image = new Image(), canvas = document.createElement("canvas"), c = canvas.getContext("2d");
        image.src = `data:image/png;base64,${png}`;
        await image.decode();
        [canvas.width, canvas.height] = [image.width, image.height];
        c.drawImage(image, 0, 0);
        return c.getImageData(0, 0, image.width, image.height);
    }));
    const xs = [], ys = [];
    for (let i = 0; i < now.data.length; i += 4) {
        const [red, green] = [0, 1].map((j) => was.data[i + j] - now.data[i + j]);
        if (green - red < 15) continue;
        xs.push(i / 4 % now.width);
        ys.push(Math.floor(i / 4 / now.width));
    }
    return xs.length ? [xs, ys].map((v) => v.sort((a, b) => a - b)[v.length >> 1]) : null;
}"""


def lies_under(page, name: str) -> None:
    """Pick the map that lies under the zones."""
    page.get_by_role("button", name="Map layers").click()
    page.get_by_role("radio", name=name, exact=True).check()
    page.keyboard.press("Escape")
    page.get_by_role("radio").first.wait_for(state="detached")
    page.locator("button:focus[aria-label='Map layers']").wait_for()  # the keyboard goes back to it


def test_the_streets_lie_where_the_zones_are_once_somebody_picks_them(shaped, browser):
    """With pictures of our own in place of OpenStreetMap's: white, with a red square where the middle of zone 13 is."""
    west, south, east, north = (side / 111 for side in AREAS[13])
    asked, lost, wrong = [], [], []

    def answer(route) -> None:
        z, x, y = map(int, re.findall(r"\d+", route.request.url.partition("org/")[2]))
        asked.append(route.request.headers.get("referer"))
        if lost:
            return route.abort()
        lon, lat = (west + east) / 2, math.radians((south + north) / 2)
        at = (lon + 180) / 360 * 2**z - x, (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * 2**z - y
        mark = tuple(round(256 * share) for share in at)
        return route.fulfill(body=picture((255, 255, 255), mark), content_type="image/png")

    window = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    window.add_init_script(NO_MAP)
    window.route("https://tile.openstreetmap.org/**", answer)
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    page.on("pageerror", lambda e: None if CUT_OFF.search(str(e)) else wrong.append(e))
    go(page, shaped, address("base", WORKERS, 1, workplace(shaped)["id"]))
    credit = page.get_by_role("link", name="OpenStreetMap contributors")
    zone, look = spot(page, "South, zone 13"), lambda: base64.b64encode(page.screenshot()).decode()
    before = look()
    assert not asked and credit.count() == 0  # nobody is asked for anything before that
    lies_under(page, "OpenStreetMap")
    credit.wait_for()
    page.evaluate(
        "document.activeElement.blur()"
    )  # the ring of the button that has the keyboard is redder than the page was, too
    there = pytest.approx([zone["x"], zone["y"]], abs=20)  # a step of spot
    once(
        page, lambda: page.evaluate(REDDER, [before, look()]), lambda red: red == there
    )  # the pictures come one by one
    assert set(asked) == {
        f"http://127.0.0.1:{shaped.port}/"
    }  # no more than that, as the rules of OpenStreetMap want it

    lost.append(True)
    page.reload()  # the browser remembers which map it is
    credit.wait_for()
    sees(page, "No map under the zones: OpenStreetMap does not answer", ".zm-credit")
    lies_under(page, "None")
    credit.wait_for(state="detached")
    window.close()
    assert not wrong


# how much lighter the pixels of a colour became between two pictures of the page, in the middle of them; null: it is not in the first
LIGHTER = """async ([pngs, colour]) => {
    const [was, now] = await Promise.all(pngs.map(async (png) => {
        const image = new Image(), canvas = document.createElement("canvas"), c = canvas.getContext("2d");
        image.src = `data:image/png;base64,${png}`;
        await image.decode();
        [canvas.width, canvas.height] = [image.width, image.height];
        c.drawImage(image, 0, 0);
        return c.getImageData(0, 0, image.width, image.height).data;
    }));
    const by = [];
    for (let i = 0; i < was.length; i += 4) if (colour.every((x, j) => Math.abs(was[i + j] - x) < 3)) by.push(now[i + 1] - was[i + 1]);
    return by.length ? by.sort((a, b) => a - b)[by.length >> 1] : null;
}"""


def test_streets_are_dark_on_a_light_zone_and_light_on_a_dark_one(shaped, browser):
    """Pictures all in the grey of a street, on the map of the Results tab."""
    window = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    window.add_init_script(NO_MAP)
    window.route(
        "https://tile.openstreetmap.org/**",
        lambda route: route.fulfill(body=picture((90, 90, 90)), content_type="image/png"),
    )
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    go(page, shaped, "results?base=base&show=map&area=zones")
    page.get_by_role("article", name="Map").wait_for()
    land = page.locator(".zm-items")
    look = lambda: base64.b64encode(land.screenshot()).decode()
    page.wait_for_timeout(300)
    before = look()
    lies_under(page, "OpenStreetMap")
    page.get_by_role("link", name="OpenStreetMap contributors").wait_for()

    def changed() -> list:
        after = look()
        return [page.evaluate(LIGHTER, [[before, after], rgb]) for rgb in ([91, 33, 201], [196, 174, 248])]

    once(page, changed, lambda dark_and_light: dark_and_light[0] > 40 and dark_and_light[1] < -40)
    window.close()


# how many pixels of a picture have about this colour
OF_COLOUR = """async ([png, colour]) => {
    const image = new Image(), canvas = document.createElement("canvas"), c = canvas.getContext("2d");
    image.src = `data:image/png;base64,${png}`;
    await image.decode();
    [canvas.width, canvas.height] = [image.width, image.height];
    c.drawImage(image, 0, 0);
    const all = c.getImageData(0, 0, image.width, image.height).data;
    let n = 0;
    for (let i = 0; i < all.length; i += 4) if (colour.every((x, j) => Math.abs(all[i + j] - x) < 4)) n++;
    return n;
}"""


def stretch(field: int, inside: bytes) -> bytes:
    """A part of a message of protocol buffers, of less than 128 bytes."""
    return bytes([field << 3 | 2, len(inside)]) + inside


def layer(name: str, kind: int, shape: list[int], says: dict[str, str]) -> bytes:
    """A layer of a vector tile of 64 by 64 with one thing: kind 1 is a point, 2 a line and 3 an area."""
    tags = bytes(n for i in range(len(says)) for n in (i, i))
    thing = stretch(2, tags) + bytes([3 << 3, kind]) + stretch(4, bytes(shape))
    words = b"".join(stretch(3, k.encode()) for k in says)
    words += b"".join(stretch(4, stretch(1, v.encode())) for v in says.values())
    return stretch(3, stretch(1, name.encode()) + stretch(2, thing) + words + bytes([5 << 3, 64]))


# a sea all over it, with a motorway from its west to its east, and one place in the middle. A step n is written 2n, and -n 2n - 1
SEA = layer("water", 3, [9, 0, 0, 26, 128, 1, 0, 0, 128, 1, 127, 0, 15], {"class": "ocean"})
MOTORWAY = layer("transportation", 2, [9, 0, 64, 10, 128, 1, 0], {"class": "motorway"})
HARBOUR = layer("place", 1, [9, 64, 64], {"class": "city", "name": "Harbour"})


def test_the_quiet_map_lies_under_the_zones_light_or_dark(shaped, browser):
    """A sea all over the world. It is there without a click, until somebody picks another or none."""
    asked, lost = [], [True]

    def answer(route) -> None:
        asked.append(route.request.url)
        if lost:
            return route.abort()
        return route.fulfill(body=SEA + MOTORWAY + HARBOUR, headers={"access-control-allow-origin": "*"})

    window = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    window.route(f"{TILES}**", answer)
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    go(page, shaped, "results?base=base&show=map&area=zones")
    page.get_by_role("article", name="Map").wait_for()
    land = page.locator(".zm-items")

    def seen(*colour: int) -> int:
        return page.evaluate(OF_COLOUR, [base64.b64encode(land.screenshot()).decode(), list(colour)])

    strongest = [91, 33, 201]
    # without the internet the zones are there all the same, and only the menu says why there is no map
    before = once(page, lambda: seen(*strongest))
    once(page, lambda: asked)
    silent = "No map under the zones: OpenFreeMap does not answer"
    page.get_by_role("button", name="Map layers").click()
    page.get_by_text(silent).wait_for()
    assert page.get_by_role("radio", name="Quiet", exact=True).is_checked()
    assert silent not in page.locator(".zm-credit").inner_text()

    lost.clear()
    asked.clear()
    page.reload()
    page.get_by_role("link", name="© OpenMapTiles").wait_for()  # they ask to be seen on the map, as OpenStreetMap does
    page.get_by_role("link", name="© OpenStreetMap").wait_for()
    assert page.get_by_role("link", name="OpenFreeMap").count() == 0
    page.get_by_role("button", name="All credits").click()
    page.get_by_role("link", name="OpenFreeMap").wait_for()
    page.get_by_role("button", name="All credits").click()
    once(page, lambda: seen(205, 215, 226), lambda n: n > 5000)  # the sea on the grey round the zones
    light = seen(*strongest)
    assert all(re.search(r"/planet/latest/\d+/\d+/\d+\.pbf$", url) for url in asked)
    assert len(asked) == len(set(asked))  # a tile is several squares, and is asked for once
    lies_under(page, "Quiet, dark")
    once(page, lambda: seen(17, 22, 31), lambda n: n > 5000)
    assert len(asked) == len(set(asked))  # the dark one is painted from the same
    assert before and light < before and seen(*strongest) < 50  # it shines now, as its key does
    key = page.locator(".ckeys i").first
    colour = "i => getComputedStyle(i).backgroundColor"
    assert key.evaluate(colour) != page.locator(".ckeys i").last.evaluate(colour)
    assert land.evaluate("l => getComputedStyle(l.parentElement).colorScheme") == "dark"  # in an app that is light
    page.reload()
    once(page, lambda: seen(17, 22, 31), lambda n: n > 5000)

    lost.append(True)
    page.reload()
    sees(page, silent, ".zm-credit")  # to somebody who picked it, the map says so itself

    lies_under(page, "None")
    asked.clear()
    page.reload()  # the browser remembers that too
    once(page, lambda: seen(*strongest), lambda n: n > light)
    assert not asked
    window.close()


def test_zones_that_are_nowhere_on_the_earth_have_no_map_under_them_until_somebody_asks_for_one(days, browser):
    window, asked = browser.new_context(viewport={"width": 1440, "height": 900}), []
    window.route(f"{TILES}**", lambda r: (asked.append(r.request.url), r.abort()))
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    go(page, days, address("base", WORKERS))
    page.get_by_role("button", name="Map layers").click()
    assert page.get_by_role("radio", name="None", exact=True).is_checked()
    why = page.get_by_text("No map under the zones: nothing says in which coordinates the zones are")
    assert why.count() == 0
    page.get_by_role("radio", name="Quiet", exact=True).check()
    why.wait_for()
    assert not asked
    window.close()


GROUND = "() => getComputedStyle(document.body).backgroundColor"
PAPER, NIGHT = "rgb(255, 255, 255)", "rgb(22, 22, 27)"


def test_the_app_is_as_dark_as_the_computer_until_somebody_picks_a_look(shaped, page):
    page.emulate_media(color_scheme="dark", reduced_motion="reduce")
    go(page, shaped, "results?base=base&show=map&area=zones")
    page.get_by_role("article", name="Map").wait_for()
    drawn = lambda: page.locator(".zm-ground").evaluate("(c) => c.toDataURL()")
    colour = lambda: page.locator(".cmap-list li i").first.evaluate("(i) => getComputedStyle(i).backgroundColor")
    assert page.evaluate(GROUND) == NIGHT
    page.locator(".cmap-list li").first.wait_for()
    dark, strongest = drawn(), colour()
    page.emulate_media(color_scheme="light")
    once(page, lambda: page.evaluate(GROUND), lambda now: now == PAPER)
    light = once(page, drawn, lambda now: now != dark)  # a canvas has to be drawn again
    assert colour() != strongest

    page.get_by_role("button", name="Light or dark").click()
    page.get_by_role("radio", name="Dark", exact=True).check()
    assert page.evaluate(GROUND) == NIGHT
    once(page, drawn, lambda now: now not in (light, ""))
    page.keyboard.press("Escape")
    assert page.get_by_role("radio", name="Dark", exact=True).count() == 0
    page.route(
        "**/static/app.js", lambda route: route.fulfill(body="", content_type="text/javascript")
    )  # as before any module has run
    page.reload()
    assert page.evaluate(GROUND) == NIGHT
    page.unroute("**/static/app.js")
    page.reload()
    page.get_by_role("button", name="Light or dark").click()
    page.get_by_role("radio", name="As this device").check()
    assert page.evaluate(GROUND) == PAPER
    page.reload()
    page.get_by_role("article", name="Map").wait_for()
    assert page.evaluate(GROUND) == PAPER


@pytest.mark.parametrize("width", [1210, 1110, 1010])
def test_the_header_has_room_for_all_its_buttons(shaped, page, width):
    page.set_viewport_size({"width": width, "height": 700})
    go(page, shaped, "results?base=base")
    box = page.get_by_role("button", name="Help").first.bounding_box()
    assert box["x"] + box["width"] <= width


def test_a_light_map_in_a_dark_app_keeps_the_light_colours_of_its_key_and_its_list(shaped, browser):
    window = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark", reduced_motion="reduce")
    white = picture((255, 255, 255))
    window.add_init_script(NO_MAP)
    window.route("https://tile.openstreetmap.org/**", lambda r: r.fulfill(body=white, content_type="image/png"))
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    go(page, shaped, "results?base=base&show=map&area=zones")
    row, key = page.locator(".cmap-list li i").first, page.locator(".ckeys i").last
    colours = lambda: [i.evaluate("(i) => getComputedStyle(i).backgroundColor") for i in (row, key)]
    row.wait_for()
    before = colours()
    lies_under(page, "OpenStreetMap")
    after = once(page, colours, lambda now: now[0] != before[0] and now[1] != before[1])
    assert "rgb(91, 33, 201)" in after  # the strongest of a light map
    assert page.evaluate(GROUND) == NIGHT
    window.close()


def test_a_map_that_the_browser_lost_is_drawn_again_when_somebody_comes_back_to_it(shaped, page):
    """Safari may empty every canvas while the page is out of sight."""
    page.emulate_media(reduced_motion="reduce")
    go(page, shaped, address("base", WORKERS, 1, workplace(shaped)["id"]))
    page.locator(".zm-mini").first.wait_for()
    page.wait_for_timeout(300)
    drawn = lambda: page.locator(".zm-ground, .zm-mini").evaluate_all("all => all.map((canvas) => canvas.toDataURL())")
    before = drawn()
    page.locator(".zm-ground, .zm-mini").evaluate_all(
        "all => all.forEach((k) => k.getContext('2d').clearRect(0, 0, k.width, k.height))"
    )
    assert len(before) > 1 and not set(before) & set(drawn())
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    once(page, drawn, lambda now: now == before)


def test_a_map_from_an_address_of_ones_own(shaped, browser):
    asked = []
    window = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    white = picture((255, 255, 255))
    window.add_init_script(NO_MAP)
    window.route(
        "https://maps.example/**",
        lambda r: (asked.append(r.request.url), r.fulfill(body=white, content_type="image/png")),
    )
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    go(page, shaped, "results?base=base&show=map&area=zones")
    page.get_by_role("button", name="Map layers").click()
    page.get_by_role("radio", name="Your own address").check()
    address, whose = page.get_by_label("Address", exact=True), page.get_by_label("Whose map it is")
    address.fill("https://maps.example/{z}/{y}.png")
    address.press("Enter")
    page.get_by_text("The address has no {x}: the zoom and the place of each square.").wait_for()
    whose.fill("© The Bureau of Maps")
    whose.press("Enter")
    assert not asked
    address.fill("https://maps.example/{z}/{y}/{x}.png?key=mine")
    address.press("Enter")
    sees(page, "© The Bureau of Maps", ".zm-credit")
    once(page, lambda: asked)
    assert all(re.fullmatch(r"https://maps\.example/\d+/\d+/\d+\.png\?key=mine", url) for url in asked)
    window.close()


def test_a_click_on_a_zone_compares_it_and_the_map_shows_a_choice_in_three_ways(shaped, page):
    page.emulate_media(reduced_motion="reduce")
    choice = workplace(shaped)
    its = told(shaped, "choice", id=WORKERS, choice=choice["id"])
    every, looked, near = its["every"], its["options"], its["neighbours"]
    zone = next(z for z in (15, 13, 16) if z not in looked["zone"])  # the run draws three
    at = every["zone"].index(zone)
    name = {15: "West, zone 15", 13: "South, zone 13", 16: "zone 16"}[zone]
    go(page, shaped, address("base", WORKERS, 1, choice["id"]))
    why, views = panel(page, "The choice"), page.get_by_role("group", name="What is shown of the zones")
    options, chance = why.get_by_role("listbox").get_by_role("option"), f"{percent(every['chance'][at])} probability"
    # it opens on the sampled zones, the highest total of utility and draw first: that is the one chosen
    totals = [u + e for u, e in zip(looked["utility"], looked["draw"], strict=True)]
    labels = lambda: options.evaluate_all("all => all.map((e) => e.getAttribute('aria-label'))")
    why.get_by_role("listbox").get_by_role("option").first.wait_for()
    assert "the highest total, the one chosen" in labels()[0] and len(labels()) == len(looked["zone"])
    assert why.get_by_role("button", name="vs chosen").get_attribute("aria-pressed") == "true"
    why.get_by_role("button", name="prob.").click()
    likeliest = max(range(len(totals)), key=lambda i: looked["chance"][i])
    assert f"{percent(looked['chance'][likeliest])} probability" in labels()[0]
    why.get_by_role("button", name="vs chosen").click()
    assert "the highest total" in labels()[0]
    views.get_by_role("button", name="Every zone").click()
    there = spot(page, name, chance, "of 6 zones", "Click to compare")
    page.mouse.click(there["x"], there["y"])
    why.get_by_role("heading", name=f"Why this and not {every['says'][at]}").wait_for()
    assert options.count() == 6
    assert (
        why.get_by_role("listbox").get_by_role("option", selected=True).get_attribute("aria-label")
        == f"{name}: {chance}"
    )

    sampled = views.get_by_role("button", name=f"The {len(looked['zone'])} sampled")
    told_of = views.get_by_role("tooltip", name=re.compile("drew for this choice"))
    assert not told_of.is_visible()
    sampled.hover()
    told_of.wait_for()  # what it shows, at the pointer
    page.mouse.move(0, 0)
    told_of.wait_for(state="hidden")
    tab_to(page, views.get_by_role("button", name="Every zone"))
    page.keyboard.press("Tab")
    if page.context.browser.browser_type.name != "webkit":
        told_of.wait_for()  # and at the keyboard
    sampled.click()
    spot(page, name, "Not sampled")
    assert options.count() == len(looked["zone"])
    others = {z: n - (z == choice["zone"]) for z, n in near["took"]}  # the server counts this choice too
    views.get_by_role("button", name=f"What {near['of'] - 1} neighbours chose").click()
    spot(page, name, f"{others.get(zone) or 'None'} of the {near['of'] - 1} others who live in the same zone")
    assert options.count() == sum(n > 0 for n in others.values())

    # one part of the utility, over the same zones
    why.get_by_role("button", name="The way there, on the large map").click()
    sees(page, "stronger favours the zone more", ".hh-legend")
    part = next(part for part in every["parts"] if part["says"] == "The way there")
    spot(page, name, f"The way there {part['adds'][at]:.2f}")
    page.get_by_role("button", name="Show the probability").click()
    spot(page, name, chance)


def tab_to(page, wanted, back: bool = False) -> None:
    """Go to something with the Tab key alone. Not in Safari, where it is a setting whether that key stops at buttons."""
    if page.context.browser.browser_type.name == "webkit":
        return wanted.focus()
    for _ in range(60):
        page.keyboard.press("Shift+Tab" if back else "Tab")
        if wanted.evaluate("e => e === document.activeElement"):
            return
    raise AssertionError(f"the Tab key does not get to {wanted}")


def test_a_time_set_as_a_panel_opens_is_the_time_that_the_panel_says(days, page):
    """What a panel says of the time of day follows the clock once the panel listens, a frame after it is drawn. A time
    set in between was not heard: the clock said 4:00, and the panel where the person is at 8:44."""
    person = told(days, "household", id=WORKERS)["people"][0]
    go(page, days, address("base", WORKERS))
    panel(page, "The household").wait_for()
    page.evaluate(
        """(name) => new Promise((done) => {
            new MutationObserver((_, watch) => {  // called as soon as the panel is drawn, before a frame goes by
                if (!document.querySelector(".hh-one")) return;
                watch.disconnect();
                const key = new KeyboardEvent("keydown", { key: "Home", bubbles: true, cancelable: true });
                done(document.querySelector("[role=slider]").dispatchEvent(key));
            }).observe(document.body, { childList: true, subtree: true });
            const people = document.querySelector('[aria-label="Whose day"]');
            [...people.querySelectorAll("button")].find((b) => b.textContent.includes(name)).click();
        })""",
        person["name"],
    )
    sees(page, "4:00 At home", ".hh-one")


def test_the_keyboard_alone_moves_the_clock_and_gets_to_a_choice(days, page):
    its, choice = told(days, "household", id=WORKERS), workplace(days)
    person = its["people"][choice["who"][0] - 1]
    go(page, days, address("base", WORKERS))
    one, why = panel(page, "The person"), panel(page, "The choice")
    panel(page, "The household").wait_for()
    tab_to(page, page.get_by_role("button", name="Skip to the page"))
    page.keyboard.press("Enter")
    page.wait_for_function("document.activeElement.matches('main')")
    tab_to(page, page.get_by_role("group", name="Whose day").get_by_role("button", name=person["name"]))
    page.keyboard.press("Enter")
    one.get_by_role("heading", name=person["name"]).wait_for()

    until = lambda minute: page.wait_for_function(f"minute => {CLOCK} === minute", arg=minute)
    tab_to(page, page.get_by_role("slider", name="Time of day"))
    page.keyboard.press("Home")
    until(4 * 60)
    sees(page, "4:00 At home", ".hh-one")
    for key in (*["PageUp"] * 8, "ArrowRight", "ArrowRight", "ArrowLeft"):  # hours, and five minutes
        page.keyboard.press(key)
    until(12 * 60 + 5)
    stay = next(stay for stay in person["stays"] if stay["from"] <= 12 * 60 + 5 < stay["to"])
    assert stay["says"] == "Work"
    sees(page, f"12:05 At work in {its['places'][str(stay['zone'])]}", ".hh-one")

    tab_to(page, page.get_by_role("button", name="Play the day"), back=True)
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Pause").wait_for()
    page.wait_for_function(f"{CLOCK} > 12 * 60 + 10")  # it goes on from where it was
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Play the day").wait_for()
    stopped = page.evaluate(CLOCK)
    tab_to(page, one.get_by_role("button", name=re.compile(f"^{choice['title']}: {choice['took']}")))
    assert page.evaluate(CLOCK) == stopped
    page.keyboard.press("Enter")
    why.get_by_role("heading", name="What was available").wait_for()
    page.wait_for_function("document.activeElement.matches('.hh-panel')")  # what was pressed is not there any more
    tab_to(page, why.get_by_role("listbox").get_by_role("option", selected=True))
    page.keyboard.press("End")  # of the options, to compare the least likely one
    page.keyboard.press("Enter")
    page.wait_for_function("document.activeElement.getAttribute('aria-selected') === 'true'")
    assert (
        why.get_by_role("listbox").get_by_role("option", selected=True).inner_text()
        == why.get_by_role("listbox").get_by_role("option").last.inner_text()
    )


def test_a_finger_that_taps_the_map_twice_brings_it_nearer(shaped, browser):
    window = browser.new_context(viewport={"width": 402, "height": 700}, has_touch=True, reduced_motion="reduce")
    window.add_init_script(NO_MAP)
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    go(page, shaped, address("base", WORKERS))
    sees(page, CREDIT, ".zm-credit")
    was, box = page.evaluate(SCALE), page.locator(".zm-items").bounding_box()
    for _ in range(2):
        page.touchscreen.tap(box["x"] + 12, box["y"] + box["height"] / 2)
    page.wait_for_function(f"was => Math.abs(({SCALE})() / was - 2) < 0.01", arg=was)
    page.get_by_role("button", name="Show it all").click()
    page.wait_for_function(f"was => Math.abs(({SCALE})() / was - 1) < 0.01", arg=was)
    window.close()


def test_the_labels_of_the_map_stay_where_they_are_while_the_day_plays(days, page):
    page.set_viewport_size({"width": 1200, "height": 900})
    page.emulate_media(reduced_motion="reduce")  # the clock hops from trip to trip, and the map does not glide
    page.add_init_script(WRITTEN)
    go(page, days, address("base", day_project.FAMILY))
    whole, clock = page.get_by_role("button", name="Whole day"), page.get_by_role("slider", name="Time of day")
    page.wait_for_function("Object.keys(places).length > 3")
    # the labels are placed anew once the font has come, with their widths in it
    page.evaluate(
        "document.fonts.ready.then(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))))"
    )
    page.evaluate("places = {}")
    clock.focus()
    page.keyboard.press("Home")
    for key in (*["PageUp"] * 5, *["ArrowRight"] * 11):
        page.keyboard.press(key)
    whole.wait_for()
    page.keyboard.press("ArrowRight")
    page.wait_for_function(f"{CLOCK} === 10 * 60")
    page.get_by_role("button", name="Play the day").click()
    page.wait_for_function(f"{CLOCK} > 11 * 60")
    page.get_by_role("button", name="Pause").click()
    places = page.evaluate("places")
    assert len(places) > 3 and all(len(at) == 1 for at in places.values()), places

    # something larger over the map moves only what it covers
    whole.evaluate("e => Object.assign(e.style, { width: '420px', height: '210px' })")
    page.wait_for_timeout(200)
    assert len(page.evaluate("places")["Work"]) == 1


def test_on_a_phone_the_steps_fold_away_until_they_are_asked_for(app, page):
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, app)
    fold, steps = page.locator(".fold"), page.locator(".rail .step")
    page.wait_for_selector(".head h1")
    assert not steps.first.is_visible() and page.locator(".page").bounding_box()["width"] == 390
    number = page.locator(".sheet .num").first.bounding_box()
    assert number["x"] + number["width"] <= 390  # beside its name, with nothing scrolled

    fold.click()
    assert fold.get_attribute("aria-expanded") == "true" and not page.is_visible(".head h1")
    name = steps.nth(1).locator(".sl").inner_text().replace("\u200b", "")  # where a long name may break
    steps.nth(1).click()
    page.wait_for_function("(name) => document.querySelector('.head h1')?.innerText === name", arg=name)
    assert page.is_visible(".head h1") and not steps.first.is_visible()
    sees(page, f"2 of {steps.count()}", ".fold")

    for place in ("data", "skims", "maps", "constants", "simulation", "size", "keep"):
        go(page, app, f"project/{place}")
        page.wait_for_selector(".settings .srow, .sadd")
        assert page.locator("html").evaluate("e => e.scrollWidth - e.clientWidth") <= 1  # nothing to the side
    go(page, app, "project/disk")
    page.get_by_role("button", name="Free space").wait_for()
    assert page.locator("html").evaluate("e => e.scrollWidth - e.clientWidth") <= 1
    fold.click()
    page.get_by_role("button", name="Constants and options").click()
    page.get_by_role("heading", name="Constants and options").wait_for()

    go(page, app, "project/files")
    page.get_by_role("navigation", name="Files of the project").get_by_role("button", name="project.yaml").click()
    page.get_by_role("button", name="Edit as text").click()  # the file stands in the place of the list
    assert not page.get_by_role("navigation", name="Files of the project").is_visible()
    assert page.locator("html").evaluate("e => e.scrollWidth - e.clientWidth") <= 1
    page.get_by_role("button", name="Cancel").click()
    page.get_by_role("button", name="All files").click()
    page.get_by_role("navigation", name="Files of the project").wait_for()

    go(page, app, "results")
    page.wait_for_selector(".fold")
    page.wait_for_selector(".cdecisions .step", state="attached")
    assert not page.is_visible(".cdecisions")
    fold.click()
    page.click(".cdecisions .step >> nth=0")
    page.wait_for_selector(".cdecisions", state="hidden")
    page.set_viewport_size({"width": 1200, "height": 800})
    fold.wait_for(state="hidden")
    page.get_by_role("navigation", name="Choice models").wait_for()  # the second of two lists, a moment after Whole run


def test_a_phone_shows_all_of_it_one_thing_under_the_other(shaped, page):
    page.set_viewport_size({"width": 390, "height": 800})
    its = told(shaped, "household", id=WORKERS)
    when = next(c for c in its["choices"] if c["kind"] == "when")
    screen, beside, name = page.locator("main.hh"), page.get_by_role("complementary"), its["people"][0]["name"]

    def fits() -> None:
        """Nothing is wider than the window, which cuts off no button."""
        for box in (page.locator("html"), screen):
            assert box.evaluate("e => e.scrollWidth - e.clientWidth") <= 1
        assert [] == page.evaluate("""() => [...document.querySelectorAll("header button, .hh button, .hh select")].filter((e) => {
            const { left, right, width } = e.getBoundingClientRect();
            return width && !e.closest(".hh-chips") && (left < -1 || right > innerWidth + 1);  // the people's row goes on to the side
        }).map((e) => e.outerHTML)""")

    def in_sight(what) -> None:
        """Wait until all of it is in the window: the page may still be on its way there."""
        within = "e => { const b = e.getBoundingClientRect(); return e.isConnected && b.top >= 0 && b.bottom <= innerHeight + 1; }"
        page.wait_for_function(within, arg=what.element_handle())

    go(page, shaped, address("base", WORKERS))
    sees(page, CREDIT, ".zm-credit")
    assert page.locator("header").bounding_box()["height"] < 80  # the name of the project, and the tabs under it
    in_sight(page.get_by_role("button", name="Zoom in"))
    in_sight(page.get_by_role("slider", name="Time of day"))
    fits()
    find = page.get_by_role("button", name="Find a household")
    find.click()
    page.locator(".hh-homes button").first.wait_for()
    in_sight(page.locator(".hh-pages"))
    fits()
    find.click()

    foot = beside.locator(".hh-foot")
    page.mouse.move(200, 700)  # over the panel, which one scrolls to its end
    page.mouse.wheel(0, 5000)
    in_sight(foot)
    assert screen.evaluate("e => e.scrollTop") > 0
    beside.get_by_role("button", name=re.compile(f"^1 {name}")).click()
    in_sight(beside.get_by_role("heading", name=name))
    fits()
    for choice in (workplace(shaped), when):
        beside.get_by_role("button", name=re.compile(f"^{choice['title']}: {choice['took']}")).first.click()
        in_sight(beside.get_by_role("heading", name=choice["title"]))  # the page goes to what was picked
        beside.get_by_role("heading", name="What was available").wait_for()
        # the curve is there: it is over the foot
        page.wait_for_function("() => !document.querySelector('.hh-panel [aria-busy=true]')")
        fits()
        foot.scroll_into_view_if_needed()
        in_sight(foot)
        beside.get_by_role("button", name=re.compile("^‹ The day of")).click()
        in_sight(beside.get_by_role("heading", name=name))


def test_on_a_phone_the_words_of_a_tour_end_before_the_tour_made_from_it(days, page):
    page.set_viewport_size({"width": 402, "height": 700})
    go(page, days, address("base", 7, 1))  # goes out to eat from work
    inner = page.locator(".hh-inner")
    inner.wait_for()
    work = page.locator(".hh-tour:not(.hh-inner)").filter(has_text="Work")
    end = """e => { const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect().right; }"""
    assert work.evaluate(end) <= inner.bounding_box()["x"]


def test_another_run_shows_the_same_household_or_says_that_it_does_not_have_it(days, page):
    its = told(days, "household", id=WORKERS)
    person, run, one = its["people"][1], page.get_by_label("The run"), panel(page, "The person")
    go(page, days, address("base", WORKERS, person["n"]))
    one.get_by_role("heading", name=person["name"]).wait_for()
    assert run.input_value() == "base"
    run.select_option("small")
    arrives(page, address("small", WORKERS, person["n"]))
    one.get_by_role("heading", name=person["name"]).wait_for()
    sees(page, its["title"], "main h1")
    page.get_by_role("button", name="Find a household").click()
    of = told(days, "households", "small", sort="rare")["of"]
    assert of < told(days, "households", sort="rare")["of"]
    sees(page, f"1 to {of} of {of}", ".hh-pages")
    page.keyboard.press("Escape")

    gone = day_project.MADE_UP + 30  # small does not have so many
    go(page, days, address("base", gone))
    sees(page, f"household {gone}", "aside")
    run.select_option("small")
    sees(page, f"small has no household {gone}. This is the first of its list.", ".hh-note")
    first = told(days, "households", "small", sort="rare")["rows"][0]["id"]
    arrives(page, address("small", first))
    page.go_back()
    arrives(page, address("base", gone))
    sees(page, f"household {gone}", "aside")


@pytest.fixture
def nobody(tmp_path):
    """A project whose table of households is empty, before its first run."""
    data = """import polars as pl


def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1]}))
    world.add("households", pl.DataFrame(schema={"household_id": pl.Int64}))
"""
    entities = "{zones: {key: zone_id}, households: {key: household_id, links: {home_zone: {to: zones}}}}"
    yield from served(write_project(tmp_path / "city", data, f"entities: {entities}\n", project="seed: 1\n"))


def test_without_a_run_or_with_nobody_in_it_the_way_on_is_the_run_screen(nobody, page):
    go(page, nobody, "results")
    page.get_by_role("button", name="Go to Run").click()
    page.get_by_role("button", name="Start the run").wait_for()
    go(page, nobody, "explain")
    page.get_by_role("heading", name="No finished runs yet").wait_for()
    page.get_by_role("button", name="Make the first run on the Run screen").click()
    page.get_by_role("button", name="Start the run").wait_for()
    day_project.run(folder_of(nobody))
    page.get_by_role("navigation", name="Screens").get_by_role("button", name="Explain").click()
    page.get_by_role("heading", name="No households").wait_for()
    sees(page, "The run base has no households to look at.")
    page.get_by_role("button", name="Make another on the Run screen").click()
    page.get_by_role("button", name="Start the run").wait_for()


def test_results_of_one_run_lead_to_a_scenario_that_could_stand_beside_it(app, page, city):
    shutil.rmtree(city / "runs/short_walks")
    other, mine = city / "scenarios/long_walks.yaml", city / "scenarios/short_walks.yaml"
    other.write_text("constants: {walk_limit: 12}\n", encoding="utf-8")
    for gone, name in ((None, "Choose a scenario to run"), (other, "Run short_walks"), (mine, "Add a scenario")):
        if gone:
            gone.unlink()
        go(page, app, "results")
        page.reload()
        page.get_by_role("heading", name="Only base is here").wait_for()
        assert "choicegraph" not in words(page, ".cstate")
        page.get_by_role("button", name=name).click()
        if gone is None:
            page.get_by_role("button", name="Tick what to run").wait_for()
        elif gone is other:
            page.get_by_role("button", name="Start the run").wait_for()
            assert page.get_by_role("checkbox", name=re.compile("^short_walks")).is_checked()
            assert not page.get_by_role("checkbox", name="The project as it is").is_checked()
    page.wait_for_url("**#scenarios")


@pytest.fixture
def aged(lived, tmp_path):
    """The project with an older run beside base: its settings have a key that choicegraph does not know any more."""
    root = shutil.copytree(lived, tmp_path / "project")
    shutil.rmtree(root / "runs" / "small")
    older = day_project.another(root / "runs" / "base", "older", entities=("attrs: {income:", "columns: {income:"))
    dashboard_city.edit_meta(older, ended="2020-01-01T00:00:00")
    yield from served(root)


def test_a_run_that_can_not_be_read_any_more_says_what_to_do(aged, page):
    title, first = told(aged, "household", id=WORKERS)["title"], told(aged, "households", sort="rare")["rows"][0]["id"]
    go(page, aged, address("base", WORKERS))
    sees(page, title, "main h1")
    page.get_by_label("The run").select_option("older")
    sees(page, re.compile("run it again", re.I), "main")
    assert title not in page.locator("main").inner_text()  # a household of the other run
    page.get_by_role("button", name="Open the newest run").click()
    arrives(page, address("base", first))
    sees(page, f"household {first}", "aside")
    assert page.get_by_role("alert").count() == 0


def test_the_filter_editor_counts_in_the_run_that_is_compared_with(app, page, city):
    """Another base while a filter is written has other rows, and so other numbers beside the values."""
    modes = {run: dashboard_city.tours(city / "runs" / run)["mode"].to_list() for run in ("base", "short_walks")}
    walks = {run: all.count("walk") for run, all in modes.items()}
    assert walks["base"] != walks["short_walks"]
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_role("button", name="Add a filter on tours").click()
    editor = page.get_by_role("group", name="Filter tours")
    editor.get_by_role("button", name="mode", exact=True).click()
    walk = editor.locator(".cvals-list label", has_text="walk")
    walk.click()
    editor.get_by_text(f"Keeps {walks['base']} tours").wait_for()
    page.get_by_label("Compared with").select_option("short_walks")
    page.get_by_role("heading", name="base beside short_walks").wait_for()
    editor.get_by_text(f"Keeps {walks['short_walks']} tours").wait_for()
    assert walk.locator("input").is_checked()  # what was picked stays
    assert walk.locator(".cnum").inner_text() == str(walks["short_walks"])


def test_going_back_closes_the_filter_editor(app, page):
    """It was written beside the filters that the address no longer has."""
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_label("Saved segment").select_option("low_income")
    page.get_by_role("heading", name="short_walks beside base for low_income").wait_for()
    page.get_by_role("button", name="Change the filter income < 60000").click()
    editor = page.locator(".ceditor")
    editor.wait_for()
    page.go_back()
    page.get_by_role("button", name="Change the filter income < 60000").wait_for(state="detached")
    editor.wait_for(state="detached")


def test_every_run_of_a_row_waits_for_a_run_made_again(app, page, city):
    """The dots of the run as it was are not shown under the numbers of the run as it is."""
    dashboard_city.drawn(city, draws=2)
    asked: list = []
    go(page, app, "results?base=base&runs=limits")
    page.get_by_role("button", name="Open tour_mode").click()
    page.locator("#panel-tour_mode").get_by_role("button", name="Walk").first.click()
    runs = page.get_by_role("region", name=re.compile("^Walk in every run"))
    runs.wait_for()
    page.route(re.compile("dashboard/spread"), lambda route: asked.append(route))
    dashboard_city.edit_meta(city / "runs/base", ended="2030-01-01T00:00:00")
    for _ in range(PATIENCE // 100):
        if asked:
            break
        page.wait_for_timeout(100)
    assert asked
    page.wait_for_timeout(300)  # it is drawn
    assert not runs.count() and page.get_by_text("Reading every run").count()
    asked[0].continue_()
    runs.wait_for()


def test_where_tables_were_saved_is_not_said_of_other_tables(app, page):
    """The answer comes after another segment was picked."""
    late: list = []
    page.route(re.compile("dashboard/save"), lambda route: late.append(route))
    go(page, app, "results?base=base&runs=short_walks")
    page.get_by_role("heading", name="short_walks beside base").wait_for()
    page.get_by_role("button", name="Save these tables").click()
    page.get_by_text("Saving…").wait_for()
    page.get_by_label("Saved segment").select_option("low_income")
    page.get_by_role("heading", name="short_walks beside base for low_income").wait_for()
    with page.expect_response(re.compile("dashboard/save")):
        late[0].continue_()
    page.wait_for_timeout(500)  # it is drawn, if it is
    assert not page.get_by_text("Saved to").count()


def test_a_household_of_a_run_made_again_is_shown_as_it_is_now(app, page, city):
    """The page stays in sight while the run is made again, as in a terminal beside it, so nobody comes back to it."""

    def choices(run: str) -> dict[tuple, dict]:
        """What each person of the first households chose alone, by household and choice."""
        homes = [row["id"] for row in told(app, "households", run, sort="id")["rows"]]
        each = [(id, c) for id in homes for c in told(app, "household", run, id=id)["choices"] if len(c["who"]) == 1]
        return {(id, c["id"]): c for id, c in each}

    before, after = choices("base"), choices("short_walks")
    home, its = next(k for k, c in before.items() if k in after and after[k]["took"] != c["took"])
    was, now = before[home, its], after[home, its]
    go(page, app, address("base", home, was["who"][0]))
    says = lambda c: panel(page, "The person").get_by_role("button", name=re.compile(f"^{c['title']}: {c['took']}"))
    says(was).first.wait_for()
    n = says(now).count()
    assert main(["run", str(city), "--scenario", "short_walks", "--name", "base", *dashboard_city.OPT]) == 0
    says(now).nth(n).wait_for()


def test_a_change_that_is_too_small_to_name_is_not_said_to_be_none(app, page):
    """One of tens of thousands of tours goes by another mode: the change of the share is 0.0 points on the page."""

    def tiny(asked) -> None:
        """The app's answer, as if each table had many rows and hardly any of them had changed."""
        got = asked.fetch()
        its = got.json()
        for panel in its["panels"]:
            panel["few"] = False
            for row in [*panel["alternatives"], *panel["groups"], *panel["biggest"].values()]:
                for change in row["changes"].values() if "changes" in row else [row]:
                    change["change"] = size * (change["change"] or 0)
                    change["clear"] = change["change"] != 0  # as it is of so many rows
        asked.fulfill(response=got, json=its)

    page.route(re.compile(r"/api/dashboard\?"), tiny)
    said = page.get_by_role("navigation", name="Choice models").locator("p").first
    for size, says in ((1e-5, "No change is large enough to name."), (0, "None of these changed.")):
        go(page, app, "results?base=base&runs=short_walks")
        page.reload()
        said.get_by_text(says).wait_for()


@pytest.fixture
def imported(tmp_path):
    """A project with one coefficient that ActivitySim did not have, beside the output of ActivitySim's run."""
    compared_project.write_run(tmp_path / "asim")
    yield from served(
        compared_project.make(tmp_path / "p", compared_project.COEFFICIENTS.replace("0.3,0.5", "0.3,0.7"))
    )


def test_the_project_against_an_activitysim_run_names_the_model_and_the_term(imported, page):
    go(page, imported, "against")
    page.get_by_role("button", name="Browse: Output folder").click()
    page.get_by_role("button", name="asim ActivitySim run").click()
    page.get_by_role("button", name="Use this folder").and_(page.locator(":enabled")).click()
    page.get_by_role("button", name="Check", exact=True).click()
    page.get_by_role("heading", name="1 of 2 models choose what ActivitySim chose").wait_for()
    page.get_by_role("row", name="free_parking").get_by_text("The same").wait_for()
    page.get_by_role("row", name="auto_ownership_simulate").get_by_role("button").click()
    page.get_by_role("heading", name="The first 10 that differ").wait_for()
    page.get_by_role("button", name="See why the first ones differ").click()
    page.get_by_role("row", name="b_size[alt] * chooser.size").first.get_by_text("0.7 × ").wait_for()
    page.get_by_role("button", name="Open the model").click()
    page.get_by_text("Click any coefficient").wait_for()


# ---------------------------------------------------------------------- the chart that `choicegraph mcp` sends to a chat app
def test_the_chart_in_a_chat_is_drawn_from_what_the_app_hands_it(page):
    """As the MCP Apps extension has it: the chart greets the app that holds it, gets the answer of the tool, and says how high it is."""
    html = (files("choicegraph.chat") / "chart.html").read_text(encoding="utf-8")
    change = {
        "was": "4.0%",
        "now": "11.6%",
        "by": "+7.6",
        "x": 7.6,
        "low": 6.9,
        "high": 8.3,
        "range": "+6.9 to +8.3 points",
    }
    rows = [
        {"label": "Bike", **change, "clear": True},
        {"label": "<b>Bus</b>", **change, "x": -0.1, "low": -1, "clear": False},
    ]
    part = {"title": "Tours by mode", "kind": "changes", "unit": "points", "rows": rows}
    chart = {"title": "dearer beside base", "about": "300 households", "run": "dearer", "base": "base", "parts": [part]}
    page.set_content("<iframe style='width: 100%'></iframe>")
    page.evaluate(
        """([html, chart]) => {
          const frame = document.querySelector("iframe"), tell = (m) => frame.contentWindow.postMessage({ jsonrpc: "2.0", ...m }, "*");
          addEventListener("message", ({ data }) => {
            if (data.method === "ui/initialize") tell({ id: data.id, result: { hostContext: { theme: "dark" } } });
            if (data.method === "ui/notifications/initialized") tell({ method: "ui/notifications/tool-result", params: { structuredContent: chart } });
            if (data.method === "ui/notifications/size-changed") frame.height = data.params.height;
          });
          frame.srcdoc = html;
        }""",
        [html, chart],
    )
    inside = page.frame_locator("iframe")
    inside.locator("html[data-theme=dark] h1:text-is('dearer beside base')").wait_for()
    assert inside.locator("body").evaluate("(e) => getComputedStyle(e).backgroundColor") == "rgb(31, 32, 38)"
    assert inside.locator("tbody tr:not(.axis) td:first-child").all_inner_texts() == ["Bike", "<b>Bus</b>"]
    assert inside.locator("td.track circle").count() == 2
    page.wait_for_function("document.querySelector('iframe').height > 150")


def test_the_map_in_a_chat_is_the_one_of_the_app(page, city, tmp_path):
    """The page has nothing but what the chat app hands it, and asks it for another time of day, for the lines at a place and for the app."""
    network_runs.assigned(city / "runs" / "base")
    network_runs.assigned(city / "runs" / "short_walks", 2)
    network_runs.places(city)
    chat, asked = Chat(city), []

    def told(show="roads", named="", time="AM", change=False, **_):
        return chat.network("short_walks", "base", maps.Asked(show, named, time, change)).map

    def tool(call):
        asked.append((call["name"], given := call["arguments"]))
        if call["name"] == "network_map":
            return told(**given)
        return chat.lines_here(**given) if call["name"] == "lines_here" else {}

    page.expose_function("tool", tool)
    (tmp_path / "app.html").write_text("<iframe style='width: 700px; height: 600px' sandbox='allow-scripts'></iframe>")
    page.goto((tmp_path / "app.html").as_uri())
    page.evaluate(
        """([html, first]) => {
          const frame = document.querySelector("iframe"), tell = (m) => frame.contentWindow.postMessage({ jsonrpc: "2.0", ...m }, "*");
          addEventListener("message", async ({ data: { id, method, params } }) => {
            if (method === "ui/initialize") tell({ id, result: { hostCapabilities: { serverTools: {} }, hostContext: { theme: "light", availableDisplayModes: ["inline", "fullscreen"] } } });
            if (method === "ui/notifications/initialized") tell({ method: "ui/notifications/tool-result", params: { structuredContent: first } });
            if (method === "ui/request-display-mode") tell({ id, result: { mode: params.mode } });
            if (method === "tools/call") tell({ id, result: { structuredContent: await tool(params) } });
          });
          frame.srcdoc = html;
        }""",
        [bundled("map.html", ("zone-map.css",)), told(named="2")],
    )
    inside = page.frame_locator("iframe")
    foot, button = inside.locator(".foot"), lambda name: inside.get_by_role("button", name=name, exact=True)
    foot.get_by_text("400 vehicles, 40% full").wait_for()
    button("PM").click()
    foot.get_by_text("1,600 vehicles, 220% full").wait_for()  # the same road
    button("Change").click()
    foot.get_by_text("+800 vehicles (+100%), base: 800, short_walks: 1,600").wait_for()
    button("Open in the app").click()
    button("Opened in your browser").wait_for()
    assert asked[-1] == (
        "open_app",
        {"run": "short_walks", "show": "roads", "time": "PM", "change": True, "named": "2"},
    )
    button("Transit").click()
    inside.get_by_role("heading", name="How the ridership changes, PM").wait_for()
    inside.get_by_role("note").get_by_text("fewer than 20 vehicles or riders").wait_for()  # the buses
    ground = inside.locator(".zm-items").bounding_box()
    assert ground is not None
    # only the rail piece from 12 to 13 is left, so the map has it in its middle
    page.mouse.click(ground["x"] + ground["width"] / 2, ground["y"] + ground["height"] / 2)
    foot.locator(".here button").first.click()
    foot.get_by_text("(+100%) boardings").wait_for()
    button("Map layers").click()
    inside.get_by_role("radio").first.wait_for()
    assert inside.locator(".zm-grounds label").all_inner_texts() == ["None", "Quiet", "OpenStreetMap"]
    button("Map layers").click()
    button("Larger").click()
    button("Back to the chat").wait_for()
    # its letters stand on a ground of its own, whatever the app has behind the page
    look = """(root) => [root, root.querySelector("h1")].map((e, i) => getComputedStyle(e)[i ? "color" : "backgroundColor"])"""
    dressed = """(context) => document.querySelector("iframe").contentWindow.postMessage({ jsonrpc: "2.0", method: "ui/notifications/host-context-changed", params: context }, "*")"""
    assert inside.locator("html").evaluate(look) == ["rgb(255, 255, 255)", "rgb(23, 23, 28)"]
    page.evaluate(dressed, {"theme": "dark"})
    inside.locator("html[data-theme=dark]").wait_for()
    assert inside.locator("html").evaluate(look) == ["rgb(31, 32, 38)", "rgb(236, 236, 241)"]
    both = {
        "--color-background-primary": "light-dark(rgb(250, 249, 245), rgb(38, 38, 36))"
    }  # as an app may say its own
    page.evaluate(dressed, {"styles": {"variables": both}})
    once(page, lambda: inside.locator("html").evaluate(look), lambda now: now[0] == "rgb(38, 38, 36)")


def test_an_assistant_is_connected_step_by_step(city, serve, page, tmp_path, monkeypatch):
    """The page Connect to AI: the steps are ticked as the assistant comes, and the other way in has an address."""
    pytest.importorskip("mcp")
    from playwright.sync_api import expect

    from choicegraph.chat import claude_desktop, who_asked

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.setattr(claude_desktop, "folder", lambda: tmp_path)
    its = serve(city)
    page.goto(f"{its.url}#project/ai")
    ticked = page.locator(".ai-do > li.done")
    page.get_by_role("button", name="Connect", exact=True).click()
    expect(ticked).to_have_count(1)
    page.get_by_role("button", name="Claude’s settings file").click()
    expect(page.locator(".ai-peek")).to_contain_text('"choicegraph"')
    who_asked.Notes(who_asked.COMMAND).heard("claude-ai", "results")
    expect(ticked).to_have_count(3)
    expect(page.locator(".ai")).to_contain_text("Connected. Last question just now")
    page.get_by_role("button", name="Another assistant").click()
    page.get_by_role("switch", name="Let assistants on this computer").click()
    expect(page.get_by_label("the address", exact=True)).to_contain_text("http://127.0.0.1:")
    page.get_by_role("switch", name="Let assistants on this computer").click()
    expect(ticked).to_have_count(0)
    page.get_by_role("button", name="Claude desktop app").click()
    page.get_by_role("button", name="Disconnect").click()
    expect(page.locator(".ai")).to_contain_text("Quit Claude and open it again: until then")
    share = page.get_by_role("switch", name="Share simulated households")
    share.click()
    expect(page.get_by_text("on the Project tab")).to_be_visible()
    share.click()
    expect(page.get_by_text("No changes.")).to_be_visible()


CHAT_OPENS = {  # a page that a chat can open -> what is picked on it, and a text that the app then shows in such a place
    "model": ({"named": "tour mode", "part": "nests"}, "nav [aria-current=true]", "Nests"),
    "input_tables": ({}, "h1", "Input tables"),
    "skims": ({}, "h1", "Skims"),
    "map_layers": ({}, "h1", "Map layers"),
    "constants": ({}, "h1", "Constants and options"),
    "columns": ({"named": "persons"}, "h1", "persons"),
    "choice_simulation": ({}, "h1", "Choice simulation"),
    "run_size": ({}, "h1", "Run size and speed"),
    "saved_outputs": ({}, "h1", "Saved outputs"),
    "disk_space": ({}, "h1", "Disk space"),
    "change_log": ({"named": "the cost"}, "h1", "Change log"),
    "connect_to_ai": ({}, "h1", "Connect to AI"),
    "settings_files": ({}, "h1", "Settings files"),
    "run_order": ({}, "h1", "Arrange the run"),
    "add_step": ({}, "h1", "Add a step"),
    "scenarios": ({}, "h1", "Scenarios"),
    "goal_seek": ({}, "h1", "Goal seek"),
    "run": ({}, "[aria-current=true]", "Run the model"),
    "calibrate": ({}, "[aria-current=true]", "Calibrate it"),
    "estimate": ({}, "[aria-current=true]", "Estimate it"),
    "validate": ({}, "[aria-current=true]", "Validate it"),
    "set_up_calibration": ({}, "h1", "New calibration"),
    "set_up_estimation": ({}, "h1", "New estimation"),
    "set_up_validation": ({}, "h1", "Validation"),
    "new_summary": ({}, "h1", "New summary"),
    "results": ({"run": "both"}, "[aria-current=true]", "Overview"),
    "alternatives": ({"run": "short_walks", "named": "tour_mode"}, "[aria-current=true]", "Alternatives"),
    "shadow_pricing": ({"run": "both"}, "[aria-current=true]", "Shadow pricing"),
    "who_gains": ({"run": "both"}, "[aria-current=true]", "Who gains"),
    "effect_of_each_change": ({"run": "both"}, "[aria-current=true]", "Effect of each change"),
    "run_details": ({"run": "both"}, "[aria-current=true]", "Run details"),
    "explain_household": ({"run": "both"}, "[aria-pressed=true]", "One household"),
    "explain_model": ({"run": "both", "named": "tour_mode"}, "[aria-pressed=true]", "A whole model"),
}


def test_each_page_that_a_chat_opens_is_there(tolled, app, page):
    """The chat can't see what it opened, so each address is tried here, one after another in one tab."""
    from playwright.sync_api import expect

    from choicegraph.chat import app_pages
    from choicegraph.ui.compare_results import Dashboard

    assert {*CHAT_OPENS, "validation", "calibration_report"} == set(app_pages.NAMES)  # those two: the next test
    boards = {its.url: Dashboard(Workspace(folder_of(its))) for its in (tolled, app)}
    for name, (picks, where, text) in CHAT_OPENS.items():
        url = app.url if picks.get("run") == "short_walks" else tolled.url  # whose tables are of models
        address, _ = app_pages.find(boards[url], name, **picks)
        if not page.url.startswith(url):
            page.goto(url)
        page.evaluate("place => { location.hash = place; }", address)
        expect(page.locator(where).filter(has_text=text).first, name).to_be_visible()
        expect(page.locator(".error"), name).to_have_count(0)


def while_it_goes_on(page, tool, /, *given, **named) -> str:
    """The answer of a tool of the chat, while the page goes on."""
    from choicegraph.errors import ChoicegraphError

    said: list[str] = []

    def ask() -> None:
        try:
            said.append(tool(*given, **named))
        except ChoicegraphError as exc:
            said.append(str(exc))

    asks = threading.Thread(target=ask)
    asks.start()
    while asks.is_alive():
        page.wait_for_timeout(20)
    return said[0]


def test_an_edit_that_a_chat_proposes_waits_on_the_page_until_the_person_saves_it(app, page, tmp_path, monkeypatch):
    from playwright.sync_api import expect

    from choicegraph.chat.answers import Chat
    from choicegraph.ui import open_apps

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    root = folder_of(app)
    chat, spec = Chat(root), root / "packages/travel/models/tour_mode.yaml"
    was, propose = spec.read_text(encoding="utf-8"), partial(while_it_goes_on, page, chat.propose_edit, "tour_mode")
    older = {"do": "add", "formula": "p.b_from_65[alt] * (person.age >= 65)", "start": "walk=-0.5"}
    with open_apps.noted(app):
        go(page, app, "scenarios")
        sees(page, "Scenarios", "h1")
        assert "NOTHING IS SAVED" in propose(**older, label="<b>Older</b>", why="Walking is harder from 65")
        card = page.locator(".pe-card")
        expect(card).to_contain_text("Your AI assistant proposes 1 change")
        expect(card).to_contain_text("“Walking is harder from 65”")
        expect(card).to_contain_text("<b>Older</b>")  # as text, never as HTML
        assert "did you mean 'cars'" in propose(do="change", term=3, formula="p.b_one_car[alt] * (hh.carz == 1)")
        propose(do="change", term=3, formula="p.b_one_car[alt] * (hh.cars <= 1)")
        expect(card).to_contain_text("proposes 2 changes")
        expect(card.locator(".pe-gone")).to_have_text("=")
        expect(card.locator(".pe-new")).to_have_text("≤")
        assert spec.read_text(encoding="utf-8") == was

        for button in ("Save to the project", "Try in a new scenario", "Discard"):  # the AI can't press them
            assert "the person presses it" in while_it_goes_on(page, chat.switch_view, button)
        expect(card).to_contain_text("proposes 2 changes")

        card.get_by_label("value of the new coefficient").fill("low")
        card.get_by_role("button", name="Save to the project").click()
        expect(card.get_by_role("alert")).to_contain_text("'low' is not a number")
        card.get_by_label("value of the new coefficient").fill("-0.7")
        card.get_by_role("button", name="Save to the project").click()
        sees(page, "Undo all of it", ".pe-done")
        expect(card).to_have_count(0)
        page.locator(".sheet .row", has_text="<b>Older</b>").wait_for()
        assert "hh.cars <= 1" in spec.read_text(encoding="utf-8")
        assert ",-0.7," in spec.with_suffix(".csv").read_text(encoding="utf-8")
        assert "The person saved 2 changes" in while_it_goes_on(page, chat.current_page)
        page.get_by_role("button", name="Undo all of it").click()
        page.locator(".sheet .row", has_text="<b>Older</b>").wait_for(state="detached")
        expect(page.locator(".pe-done")).to_have_count(0)
        assert spec.read_text(encoding="utf-8") == was

        propose(**older)
        card.get_by_role("button", name="Try in a new scenario").click()
        card.get_by_label("Name of the scenario").fill("older_walk")
        card.get_by_role("button", name="Make the scenario").click()
        sees(page, "Kept in the scenario older_walk", ".pe-done")
        assert (root / "scenarios/older_walk/travel/models/tour_mode.yaml").exists()
        assert spec.read_text(encoding="utf-8") == was
        propose(**older)
        card.get_by_role("button", name="Discard").click()
        expect(card).to_have_count(0)
        assert "The person discarded 1 change" in while_it_goes_on(page, chat.current_page)


def test_a_chat_opens_what_a_calibration_and_a_validation_found(calibrated, page):
    from choicegraph.chat import app_pages
    from choicegraph.ui.compare_results import Dashboard

    city = folder_of(calibrated)
    (city / "validation").mkdir()
    (city / "validation" / "periods.csv").write_text("period,target\nAM,0.5\nIP,0.5\n")
    (city / "validation" / "validation.yaml").write_text(
        "measures: {periods: {summary: {from: tours, share_of: period}, file: periods.csv, tolerance: 0.5, source: invented}}\n"
    )
    assert main(["run", str(city), "--sample", "300"]) == 0
    assert main(["validate", str(city)]) == 0
    page.goto(calibrated.url)
    board = Dashboard(Workspace(city))
    for name, run, text in (("validation", "base", "invented"), ("calibration_report", "modes", "What it changed")):
        page.evaluate("place => { location.hash = place; }", app_pages.find(board, name, run=run)[0])
        page.get_by_text(text).first.wait_for()


def test_a_chat_opens_a_measure_and_a_tab_which_stay_as_they_are_when_asked_for_again(surveyed, page):
    """The address has both, so that the chat knows what is open; and a row that is open already is not closed by asking for it."""
    from playwright.sync_api import expect

    from choicegraph.chat import app_pages
    from choicegraph.ui.compare_results import Dashboard

    city = folder_of(surveyed)
    (city / "validation").mkdir()
    (city / "validation" / "periods.csv").write_text("period,target\nAM,0.5\nIP,0.5\n")
    (city / "validation" / "validation.yaml").write_text(
        "measures:\n"
        "  periods: {summary: {from: tours, share_of: period}, file: periods.csv, tolerance: 0.5, source: one}\n"
        "  times: {summary: {from: tours, share_of: period}, file: periods.csv, tolerance: 0.4, source: two}\n"
    )
    home = city / "estimations/modes"
    home.mkdir(parents=True)
    (home / "estimation.yaml").write_text("survey: ../../../survey\nmodels:\n  tour_mode: {observed: tours.said}\n")
    assert main(["run", str(city)]) == 0 and main(["validate", str(city)]) == 0
    page.goto(surveyed.url)
    board = Dashboard(Workspace(city))
    to = lambda *at, **more: page.evaluate("place => { location.hash = place; }", app_pages.find(board, *at, **more)[0])
    press = lambda what: page.evaluate(
        "async what => (await (await import('/static/chat-view.js')).press(what)).why", what
    )
    times = page.get_by_role("button", name=re.compile("^Times"))
    to("validation", named="times", run="base")
    expect(times).to_have_attribute("aria-expanded", "true")
    assert press("times") == "already"
    expect(times).to_have_attribute("aria-expanded", "true")
    assert press("close times") == ""
    expect(times).to_have_attribute("aria-expanded", "false")
    page.get_by_role("button", name=re.compile("^Periods")).click()
    expect(page).to_have_url(re.compile("measure=periods"))
    to("set_up_estimation", named="modes", part="specifications")
    expect(page.get_by_role("button", name="+ Another specification")).to_be_visible()
    page.get_by_role("button", name="Result", exact=True).click()
    expect(page).to_have_url(re.compile("modes\\?tab=result"))
    page.set_viewport_size({"width": 390, "height": 400})  # so low that a note is over whatever is pointed at
    says = page.locator(".cn-says")
    page.evaluate("async () => (await import('/static/chat-note.js')).showNote('', 'One line.\\n'.repeat(12))")
    expect(says).to_be_visible()
    page.evaluate("async () => (await import('/static/chat-pointer.js')).pointAt('Specifications', 'Here')")
    expect(page.locator(".chat-points")).to_be_visible()
    expect(says).to_have_count(0)


def test_a_chat_follows_the_open_page_takes_it_elsewhere_and_points_at_things(app, page, city, tmp_path, monkeypatch):
    """The whole way: the tool of the chat, the server of the app, and the tab in a browser."""
    from playwright.sync_api import expect

    from choicegraph.chat.answers import Chat
    from choicegraph.ui import open_apps

    asked = partial(while_it_goes_on, page)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    chat = Chat(folder_of(app))
    network_runs.assigned(city / "runs" / "base")
    network_runs.places(city)
    names = pl.DataFrame({"link_id": list(network_runs.NAMES), "name": list(network_runs.NAMES.values())})
    monkeypatch.setattr(Roads, "_file", lambda self, table, key: names if table == "links" else None)
    with open_apps.noted(app):
        assert "no page" in chat.current_page()
        go(page, app, "project/constants")
        sees(page, "Constants and options")
        assert "(constants)" in asked(chat.current_page)
        assert "Took the app's open tab" in asked(chat.open_app, page="scenarios")
        expect(page.locator("h1")).to_have_text("Scenarios")
        moved = page.get_by_role("region", name="What your AI assistant moved")
        expect(moved).to_contain_text("opened this page")
        moved.get_by_role("button", name="Back").click()
        expect(page.locator("h1")).to_have_text("Constants and options")
        expect(moved).to_have_count(0)
        asked(chat.open_app, page="scenarios")
        page.locator("h1").click()  # from here on it is where they are
        expect(moved).to_have_count(0)
        assert "point_at it" in asked(chat.switch_view, "New scenario")  # it writes a file
        number = cell(page, "walk_limit", "short_walks")
        was = number.input_value()
        number.click()
        page.keyboard.type("7")  # it would be saved as the page is left
        assert "not saved" in asked(chat.open_app, page="constants") and "scenarios" in page.url
        number.fill(was)
        assert "a ring around 'New scenario'" in asked(chat.point_at, "new scenario", "Press this")
        ring, button = page.locator(".chat-points:visible"), page.get_by_role("button", name="New scenario")
        note = page.locator(".chat-points-says")
        expect(note).to_contain_text("Press this")
        around, inside = ring.bounding_box(), button.bounding_box()
        assert around["x"] < inside["x"] and around["y"] < inside["y"]
        button.click()  # the ring takes no click
        expect(ring).to_have_count(0)
        page.wait_for_timeout(50)
        assert "nothing called 'zebra'" in asked(chat.point_at, "zebra")
        assert "names like it there: walk_limit" in asked(chat.point_at, "walk_limt")
        assert "shows the note" in asked(chat.note_in_app, "Two <b>runs</b>.\nNo change.", "What is here?")
        says, face = page.locator(".cn-says"), page.locator(".cn-face")
        expect(says).to_contain_text(
            "You asked: What is here?Two <b>runs</b>.No change.The AI wrote this."
        )  # as text, never as HTML
        page.get_by_role("button", name="Close the note").click()
        expect(says).to_have_count(0)
        face.click()
        expect(says).to_be_visible()
        page.mouse.move(400, 300)
        page.mouse.wheel(0, 100)  # the page moves, so the note makes room
        expect(says).to_have_count(0)
        face.click()
        expect(says).to_be_visible()
        lines = "Mode | Share | Trips\nBus | 12% | 120\nTrain | <i>9%</i> | 90\nZone | Utility\nAlbion | 9.85"  # as an AI writes a table without its dashes
        assert "shows the note" in asked(chat.note_in_app, lines, "", {"Cost": -0.5, "Pass": 1})
        expect(says.locator("table")).to_have_count(2)
        expect(says.locator("tbody tr").nth(1)).to_have_text("Train<i>9%</i>90")
        expect(says.locator(".cf-rows li")).to_have_text(["Cost\u22120.5", "Pass1"])
        says.get_by_role("button", name="The note before").click()
        expect(says).to_contain_text("You asked: What is here?")
        expect(says.locator(".cn-turn")).to_contain_text("1 of 2")
        says.get_by_role("button", name="The next note").click()
        says.get_by_role("button", name="Open large").click()
        expect(page.locator(".cn-says[data-large]")).to_contain_text(
            "The AI wrote this, and gave the numbers of the chart."
        )
        page.keyboard.press("Escape")
        expect(page.locator(".cn-says[data-large]")).to_have_count(0)
        expect(says).to_be_visible()
        assert "pressed 'Close the note'" in asked(chat.switch_view, "close the note")
        expect(says).to_have_count(0)
        face.click()
        expect(says).to_be_visible()
        page.get_by_role("button", name="Results", exact=True).first.click()  # the note was of the page before
        expect(says).to_have_count(0)
        assert "still loading" not in asked(chat.open_app, page="results", run="base", named="tour_mode", part="table")
        rows = page.locator("main tbody tr")
        expect(rows.nth(1)).to_be_visible()  # as open_app says, it is drawn
        both = [rows.nth(n).locator("th").inner_text() for n in (0, 1)]
        told = asked(chat.point_at, f"{both[0]}; {both[1]}; zebra", "These two")
        assert "nothing called 'zebra'" in told and all(name.split()[0] in told for name in both)
        expect(note).to_contain_text("These two")
        expect(ring).to_have_count(1)
        row, around = rows.nth(0).bounding_box(), ring.first.bounding_box()
        assert around["width"] >= row["width"] - 1 and around["height"] > 1.8 * row["height"], (
            "one ring for two rows that touch"
        )
        page.keyboard.press("Escape")
        expect(ring).to_have_count(0)
        rows.nth(1).locator("td").first.click()  # "why this one?"
        this = f"They clicked: {both[1]}, column base, in tour_mode"
        assert asked(chat.current_page).startswith(this)
        meant = page.locator("[data-meant]")
        expect(meant).to_have_count(1)
        rows.nth(1).locator("td").first.click()
        expect(meant).to_have_count(0)
        page.wait_for_timeout(1000)  # it has to rest
        assert asked(chat.current_page).startswith("Their pointer rests on: " + this.partition(": ")[2])
        asked(chat.open_app, page="run")
        page.get_by_label("Save it as").fill("only-mine")
        page.get_by_label("Save it as").click()
        page.wait_for_timeout(1000)
        told = asked(chat.current_page)
        assert "Save it as" in told and "only-mine" not in told, "the name of the box, never what is typed in it"
        page.get_by_label("Save it as").fill("")
        asked(chat.open_app, page="results", run="base", named="tour_mode", part="table")
        asked(chat.open_app, run="base", show="roads")
        whole_map = page.get_by_role("button", name="Show it all")
        expect(page.locator(".zm-items")).to_be_visible()
        expect(whole_map).to_be_hidden()
        assert "shows Main Street east" in asked(chat.zoom_map, "main street east")
        expect(whole_map).to_be_visible()
        assert "could be" in asked(chat.zoom_map, "main")
        assert "no place called 'zebra'" in asked(chat.zoom_map, "zebra")
        assert "all of it" in asked(chat.zoom_map)
        expect(whole_map).to_be_hidden()
        page.locator("h1").click()
        asked(chat.zoom_map, "main street east")
        expect(moved).to_contain_text("moved the map")
        assert "went back to what was there before" in asked(chat.switch_view, "go back")
        expect(whole_map).to_be_hidden()
        assert "pressed 'Transit'" in asked(chat.switch_view, "transit")
        sees(page, "Lines")
        asked(chat.switch_view, "make the map large")
        expect(page.locator("[data-large]")).to_be_visible()
        asked(chat.switch_view, "close the map")
        expect(page.locator("[data-large]")).to_have_count(0)
        page.locator("h1").click()
        asked(chat.switch_view, "make the map large")
        asked(chat.switch_view, "back")
        expect(page.locator("[data-large]")).to_have_count(0)
        page.locator("h1").click()
        at = page.url
        asked(chat.open_app, page="scenarios")  # two moves of one answer are one step
        asked(chat.open_app, page="constants")
        moved.get_by_role("button", name="Back").click()
        expect(page).to_have_url(at)
        asked(chat.open_app, page="results", run="base", named="tour_mode", part="table")
        page.locator("h1").first.click()
        at = page.url
        page.set_viewport_size({"width": 1440, "height": 300})  # so low that the table scrolls
        expect(page.locator("main tbody tr").nth(1)).to_be_attached()
        scrolled = "() => document.querySelector('main').scrollTop"
        page.evaluate("() => { document.querySelector('main').scrollTop = 120; }")
        assert page.evaluate(scrolled) == 120
        asked(chat.open_app, page="scenarios")
        page.keyboard.press("Escape")  # which closes things, and changes nothing of theirs
        moved.get_by_role("button", name="Back").click()
        page.wait_for_function(f"() => ({scrolled})() === 120")
        page.set_viewport_size({"width": 1440, "height": 900})
        at = page.url
        asked(chat.open_app, page="scenarios")
        page.locator("h1").click()
        assert "the page before" in asked(chat.switch_view, "back")  # nothing of the AI's is left to undo
        expect(page).to_have_url(at)
        asked(chat.open_app, page="results", part="table", named="tour mode")
        expect(page.get_by_role("button", name="Table", exact=True)).to_have_attribute("aria-pressed", "true")
        asked(chat.household_in_app, random=True)
        expect(page.locator(".hh-chips button").first).to_be_visible()
        busy = chat.households.list_of("base", "", 0, "")["rows"][0]["id"]  # one of many tours
        go(page, app, f"explain/base/{busy}")
        expect(page.locator(".hh-chips button").first).to_be_visible()
        at = page.url
        while chat.app.front()["place"] != f"explain/base/{busy}":  # it says each second where it is
            page.wait_for_timeout(50)
        assert "has it open" in asked(chat.household_in_app, choice="tour mode")
        page.wait_for_function("at => location.href.startsWith(at + '/')", arg=at)
        go(page, app, "travel.tour_mode")
        page.locator(".tabs, nav").get_by_role("button", name="Alternatives").first.click()
        page.get_by_role("button", name="Add an alternative").click()
        page.locator("input:focus").wait_for()
        page.keyboard.type("bus")
        assert "not saved" in asked(chat.open_app, page="scenarios")
        assert page.url.endswith("travel.tour_mode")
        expect(face).to_have_attribute("title", "Gumbel waits for your Save")
        page.keyboard.press("Escape")
        expect(face).to_have_attribute("title", "Gumbel rests")
        pupil = face.locator(".gu-pupil").first
        chat.app.at_work("thinks")
        expect(face).to_have_attribute("title", "Gumbel thinks")
        before = pupil.get_attribute("cx")
        expect(pupil).not_to_have_attribute("cx", before)
        # a line says which run goes, and stops it; the Run page shows that itself
        goes = city / "runs" / "half_fares" / "run.json"
        goes.parent.mkdir()
        began = {
            "name": "half_fares",
            "status": "running",
            "flow": "default",
            "started": process()["written"],
            **process(),
        }
        goes.write_text(json.dumps(began))
        stops = []
        page.route("**/api/stop", lambda r: (stops.append(r.request.post_data_json), r.fulfill(json={})))
        chat.app.at_work("runs", runs=["half_fares"])
        line = page.locator(".cn-doing")
        expect(line).to_contain_text("Running half_fares")
        line.get_by_role("button", name="Stop half_fares").click()
        expect(line.get_by_role("button")).to_have_text("Stopping…")
        assert stops == [{"name": "half_fares"}]
        go(page, app, "run")
        expect(page.get_by_text("Your AI assistant started this run.")).to_be_visible()
        expect(line).to_have_count(0)
        go(page, app, "results")
        goes.write_text(json.dumps({**began, "status": "finished", "seconds": 42.0}))
        expect(line).to_contain_text("half_fares finished")
        expect(line.get_by_role("link")).to_have_attribute("href", "#results?base=half_fares")
        shutil.rmtree(goes.parent)
        # it steps aside from what can be pressed, and can be sent away until the next note
        page.set_viewport_size({"width": 1280, "height": 800})
        go(page, app, "run")
        face.click(trial=True)
        page.wait_for_function(
            """() => { const a = document.querySelector(".cn-face").getBoundingClientRect();
            return [...document.querySelectorAll("input, main button")].every((e) => { const b = e.getBoundingClientRect();
              return !b.width || b.right < a.left || b.left > a.right || b.bottom < a.top || b.top > a.bottom; }); }"""
        )
        face.click()
        page.get_by_role("button", name="Hide Gumbel").click()
        expect(face).to_have_count(0)
        assert "shows the note" in asked(chat.note_in_app, "It is back.")
        expect(says).to_contain_text("It is back.")


HELPED = {  # places of the app (their hash), and the topic that Help opens there
    "travel.tour_mode": "Read the table",
    "project/data": "Use your own data",
    "project/tables": "Describe a column",
    "project/constants": "Change a constant",
    "project/skims": "Read your own skims",
    "project/maps": "Draw your zones on the maps",
    "project/simulation": "Choose how a choice is drawn",
    "project/size": "Try fewer households",
    "project/keep": "Choose what a run keeps",
    "project/disk": "Free disk space",
    "project/files": "See what you changed in the files",
    "project/log": "See who changed what",
    "scenarios": "Read the scenarios side by side",
    "scenarios/find": "Find the value that meets a goal",
    "run": "Start a run",
    "run/calibrate": "Start a calibration",
    "run/estimate": "Fit a model to a survey",
    "run/validate": "Validate the base model",
    "validation": "Validate the base model",
    "results": "Compare runs",
    "summary": "Add a table of your own",
    "against": "Compare with ActivitySim",
    "explain": "Follow a household through its day",
}


@pytest.fixture
def helped(page, monkeypatch):
    """A page that may ask for the pictures and videos of the docs, and gets a small picture. A video never comes. With a route
    set, WebKit also tells of the pieces that a map makes of its own (blob:)."""
    monkeypatch.setattr(
        sys.modules[__name__],
        "OURS",
        (*OURS, "blob:http://127.0.0.1:", "https://cg.amarin.dev/", "https://raw.githubusercontent.com/"),
    )
    dot = "<svg xmlns='http://www.w3.org/2000/svg' width='16' height='9'/>"
    page.route("https://cg.amarin.dev/**", lambda r: r.fulfill(body=dot, content_type="image/svg+xml"))
    page.route("https://raw.githubusercontent.com/**", lambda r: None)
    return page


def test_help_says_what_can_be_done_on_the_screen_that_is_open(app, helped):
    from playwright.sync_api import expect

    page = helped
    page.goto(f"{app.url}#travel.tour_mode")
    page.locator(".sheet").first.wait_for()
    page.keyboard.press("?")
    opened = page.locator(".help-list section.on b")
    for place, topic in HELPED.items():
        page.evaluate("place => { location.hash = place; }", place)
        expect(opened).to_have_text(topic)
    page.keyboard.press("Escape")
    expect(page.locator(".help")).to_have_count(0)


def test_a_screen_that_was_just_left_does_not_bring_its_address_back(app, page):
    """The browser tells of a new address a little later; an answer for Results that comes in between must not put its own there."""
    page.add_init_script("""addEventListener("hashchange", (e) => {
        if (!window.slow || e.again) return;
        e.stopImmediatePropagation();
        setTimeout(() => { const later = new Event("hashchange"); later.again = true; dispatchEvent(later); }, 1000);
    });""")
    held = []
    page.route("**/api/dashboard/runs", lambda route: held.append(route))
    with page.expect_request("**/api/dashboard/runs"):
        page.goto(f"{app.url}#results")
    page.evaluate("window.slow = true; location.hash = 'summary'")
    with page.expect_response("**/api/dashboard/runs"):
        held[0].continue_()
    page.wait_for_timeout(1200)
    assert page.url.endswith("#summary")


def test_help_finds_a_topic_and_plays_its_video_and_gives_the_keyboard_back(app, helped):
    from playwright.sync_api import expect

    page = helped
    page.goto(f"{app.url}#run")
    button = page.get_by_role("button", name="Help", exact=True)
    button.click()
    panel = page.get_by_role("complementary", name="Help")
    panel.get_by_label("Find in help").fill("zebra")
    expect(panel.get_by_role("status")).to_have_text("Nothing found. Try another word, or look in the docs.")
    panel.get_by_label("Find in help").fill("order run")
    expect(panel.locator("section.on b")).to_have_text("Change the order of the run")
    docs = panel.get_by_role("link", name="Read more in the docs").get_attribute("href")
    assert re.fullmatch(r"https://cg\.amarin\.dev/(dev|\d+\.\d+\.\d+\S*)/ui-model\.html#the-order-of-the-run", docs)
    panel.get_by_role("button", name="Watch").click()
    film = page.get_by_role("dialog")
    film.locator("video").dispatch_event("error")  # as when it can't be fetched; browsers differ in when they say so
    expect(film.get_by_role("alert")).to_contain_text("The video can't be played")
    page.keyboard.press("Escape")
    expect(film).to_have_count(0)
    expect(panel).to_be_visible()
    panel.get_by_role("button", name="Close").click()
    expect(panel).to_have_count(0)
    expect(button).to_be_focused()


def test_help_leaves_the_keyboard_in_its_box_that_is_used_as_it_opens(app, helped):
    page = helped
    page.goto(f"{app.url}#run")
    page.get_by_role("button", name="Help", exact=True).wait_for()
    # in one go, so that the box is taken the moment that it is there, before anything that the panel puts off
    stays = page.evaluate("""async () => {
        document.querySelector(".help-open").click();
        for (let i = 0; i < 100 && !document.querySelector(".help input"); i++) await null;
        const box = document.querySelector(".help input");
        box.focus();
        await new Promise((done) => setTimeout(done, 300));
        return document.activeElement === box;
    }""")
    assert stays


@pytest.mark.parametrize("width", [402, 360])
def test_the_header_has_two_rows_on_a_phone_with_a_long_name_and_with_problems(ran, tmp_path, serve, page, width):
    root = shutil.copytree(ran, tmp_path / "brisbane-with-every-zone")
    spec = root / "packages/travel/models/tour_mode.yaml"
    was = spec.read_text(encoding="utf-8")
    page.set_viewport_size({"width": width, "height": 700})
    app = serve(root)
    for wrong in (False, True):
        if wrong:
            spec.write_text(was.replace("p.b_pass * transit_pass", "p.b_pass * transit_past"), encoding="utf-8")
            page.goto("about:blank")
        go(page, app, "project")
        helps = page.locator(".top .help-open")
        helps.wait_for()
        count = page.locator(".top .nofit")
        if wrong:
            count.wait_for()
        assert count.count() == wrong and not page.locator(".top .fits").is_visible()
        at, name, top = (one.bounding_box() for one in (helps, page.locator(".proj"), page.locator(".top")))
        assert at["y"] < name["y"] + name["height"] / 2 < at["y"] + at["height"]  # side by side
        assert name["width"] > 40 and top["height"] < 90 and at["x"] + at["width"] <= width
        near = "([x, y]) => document.elementFromPoint(x, y).className"
        assert page.evaluate(near, [at["x"] + 10, at["y"] - 5]) == "help-open"  # for a finger that is a little off
    count.click()
    listed = page.get_by_role("region", name="Problems")
    assert "transit_past" in listed.inner_text()
    at = listed.bounding_box()
    assert at["x"] >= 0 and at["x"] + at["width"] <= width


def test_help_leaves_the_header_in_two_rows_on_a_phone_and_a_question_mark_in_a_box(app, helped):
    from playwright.sync_api import expect

    page = helped
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(f"{app.url}#travel.tour_mode")
    page.locator(".sheet").first.wait_for()
    assert page.locator(".top").bounding_box()["height"] < 90
    page.get_by_role("button", name="Help", exact=True).click()
    box = page.locator(".help").bounding_box()
    assert box["y"] > 250 and box["y"] + box["height"] == 800, "the work stays in sight above it"
    page.get_by_label("Find in help").press("?")
    expect(page.get_by_label("Find in help")).to_have_value("?")


def test_a_scenarios_shadow_pricing_method_is_picked_on_a_phone_too(serve, page, tmp_path):
    from playwright.sync_api import expect

    root = shadow_project.make(tmp_path / "p", "method: simulation, max_iterations: 4")
    (root / "scenarios").mkdir()
    scenario = root / "scenarios" / "other.yaml"
    scenario.write_text("description: another method\n", encoding="utf-8")
    app = serve(root)
    go(page, app, "scenarios")
    page.get_by_role("button", name="Change something", exact=True).click()
    page.get_by_role("button", name="Shadow pricing", exact=True).click()
    page.get_by_role("button", name=re.compile("^workplace_location")).click()
    box = page.get_by_label("workplace_location in other", exact=True)
    for width in (1440, 402):
        page.set_viewport_size({"width": width, "height": 800})
        box.select_option(label="Expected demand")
        expect(page.locator(".scn-pick > span").first).to_have_text("Expected demand ▾")
        assert "method: expected" in scenario.read_text(encoding="utf-8")
        box.select_option(value="")
        expect(page.locator(".scn-pick > span").first).to_have_text("As the project ▾")
        assert "shadow_pricing" not in scenario.read_text(encoding="utf-8")
    box.select_option(label="Expected demand")
    page.get_by_role("button", name="Show changes").click()  # a long name takes a line, and crushes nothing
    assert page.locator(".chl > .new").first.bounding_box()["width"] > 40


def test_some_changes_become_the_new_defaults_and_the_list_starts_again_from_them(app, page, city):
    go(page, app, "project/simulation")
    page.get_by_role("textbox", name="Random seed").fill("7")
    page.keyboard.press("Enter")
    sees(page, "1 number changed")
    page.get_by_role("button", name="Monte Carlo draws").click()
    sees(page, "2 things changed")
    before = (city / "project.yaml").read_bytes()
    page.get_by_role("button", name="Show changes").click()
    panel = page.get_by_role("region", name="Changes")
    panel.get_by_role("button", name="This page 2").click()
    panel.get_by_role("checkbox", name="Random seed").check()
    panel.get_by_role("searchbox", name="Find a change").fill("How a choice")  # a tick that is hidden does not count
    panel.get_by_role("button", name="Make this one the new default…").click()
    page.get_by_role("alertdialog", name="New defaults").get_by_role("button", name="Cancel").click()
    panel.get_by_role("searchbox", name="Find a change").fill("")
    panel.get_by_role("button", name="Make this one the new default…").click()
    question = page.get_by_role("alertdialog", name="New defaults")
    sees(page, "The other one stays in the list.")
    question.get_by_role("textbox", name="A name for them").fill("the seed of 2026")
    question.get_by_role("button", name="Make default").click()
    sees(page, "1 value is a default of this project now.")
    sees(page, "1 thing changed", ".savebar")
    assert (city / "project.yaml").read_bytes() == before

    page.get_by_role("button", name="Show changes").click()
    assert "the seed of 2026" in page.locator(".since option").first.inner_text()
    panel.get_by_role("combobox").select_option("start")
    sees(page, "Random seed", ".chl")
    panel.get_by_role("button", name="History").click()
    sees(page, "New defaults", ".lr.point")
    page.keyboard.press("Escape")
    panel.wait_for(state="detached")
    page.get_by_role("button", name="Revert all…").click()
    sees(page, "It goes back to your defaults.")
    page.get_by_role("button", name="Keep it").click()
    sees(page, "1 thing changed", ".savebar")
    revert_all(page)
    sees(page, "Everything is back as it was", ".savebar")
    assert "seed: 7" in (city / "project.yaml").read_text(encoding="utf-8")
    page.get_by_role("button", name="Show history").click()
    panel.get_by_role("button", name="Undo the new defaults").click()
    sees(page, "They are changes again, and in the list.")
    sees(page, "taken back since", ".lr.point")
    page.keyboard.press("Escape")
    sees(page, "1 number changed", ".savebar")


def test_the_change_log_shows_who_changed_what_and_goes_back(app, page, city):
    go(page, app, "project/simulation")
    page.get_by_role("textbox", name="Random seed").fill("7")
    page.keyboard.press("Enter")
    sees(page, "1 number changed")
    page.get_by_role("button", name="Change log").click()
    row = page.locator(".lentry", has_text="Random seed")
    assert [row.locator(".old").inner_text(), row.locator(".new").inner_text()] == ["42", "7"]
    sees(page, "The log begins")
    page.get_by_role("searchbox", name="Find a setting").fill("fuel")
    sees(page, "No change fits that.")
    page.get_by_role("searchbox", name="Find a setting").fill("seed")
    row.get_by_text("Go back…").click()
    question = page.get_by_role("alertdialog", name="Go back")
    question.get_by_role("button", name="Cancel").click()
    page.wait_for_function("document.activeElement.textContent === 'Go back…'")  # the keyboard is where it was
    page.get_by_text("Go back…").first.click()
    question.get_by_role("button", name="Go back").click()
    sees(page, "1 change went back.")
    assert "seed: 42" in (city / "project.yaml").read_text(encoding="utf-8")
    sees(page, "went back to before")
    page.get_by_role("status").get_by_role("button", name="Undo").click()
    sees(page, "You are back where you were.")
    assert "seed: 7" in (city / "project.yaml").read_text(encoding="utf-8")


def test_the_shadow_pricing_of_each_run_stands_side_by_side(app, page, city):
    """Any number of runs: a card for each, one chart of their rounds, and a table with a column for each (made up here, as no model of the
    city has shadow prices; tests/test_shadow_side_by_side.py has the numbers of real ones)."""
    told = {
        "base": ("simulation", [30.0, 2.0], [0.0, -999.0], [2, 1]),
        "short_walks": ("expected", [16.0, 16.0], [0.4, -0.2], [2, 2, 0]),
    }
    for run, (method, chose, price, off) in told.items():
        state, n = city / "runs" / run / "state", len(off)
        both = {"method": method, "balance": "match", "iterations": n, "converged": off[-1] == 0}
        prices = pl.DataFrame(
            {"segment": "*", "zone": [1, 2], "target": [16.0, 16.0], "modelled": chose, "value": price}
        )
        (state / "shadow_prices").mkdir(exist_ok=True)
        prices.with_columns(**{k: pl.lit(x) for k, x in both.items()}).write_parquet(
            state / "shadow_prices" / "tour_mode.parquet"
        )
        rounds = {
            "run": run,
            "model": "tour_mode",
            "method": method,
            "iteration": 0,
            "round": range(1, n + 1),
            "zones_off": off,
        }
        pl.DataFrame({**rounds, "worst_gap": 0.1, "converged": [False] * (n - 1) + [off[-1] == 0]}).write_parquet(
            state / "log" / "shadow_rounds.parquet"
        )
    go(page, app, "results?base=base&runs=short_walks&open=tour_mode&f.households=cars>0")
    page.get_by_role("button", name="Shadow pricing", exact=True).click()
    page.get_by_role("heading", name="Did not settle in 2 rounds").wait_for()
    page.get_by_role("heading", name="Settled after 3 rounds").wait_for()
    assert "1 of 2 zones off" in page.get_by_role("article", name="Shadow pricing of base").inner_text()
    page.get_by_text("no filter reaches the shadow prices").wait_for()
    page.get_by_role("img", name="base: 50% after 2 rounds, short_walks: 0% after 3 rounds").wait_for()
    row = page.get_by_role("article", name="Zones furthest from their target").get_by_role("row").nth(1)
    assert re.split(r"\s+", row.inner_text().strip()) == ["1", "16", "30", "open", "16", "+0.40"]
    row.hover()  # the zone is shown in the chart of every run
    page.get_by_text("Zone 1: 30 chose it, target 16, open").wait_for()
    page.get_by_text("Zone 1: 16 chose it, target 16, price +0.40").wait_for()
    assert page.locator(".cshadow .ring").count() == 2
    assert "Settled after 3 rounds" in shown_alone(
        page, page.get_by_role("article", name="Shadow pricing of short_walks")
    )

    pick(page, "tour_periods", "Summaries")  # nothing has shadow prices of it
    page.get_by_role("button", name="Shadow pricing", exact=True).wait_for(state="detached")
