"""`choicegraph ui` in a real browser: the page is opened, clicked and typed in as a person does, and the files, the runs
and the numbers on the screen are checked. The routes behind it have tests of their own (test_ui*.py). These run in
the browser of `--browser NAME` only (tests/conftest.py)."""

import json
import re
import shutil
import sys
import threading
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

import calibration_city
import dashboard_city
from choicegraph.cli import main
from choicegraph.core.lint.graph import describe
from choicegraph.core.lint.render import to_html
from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace
from citydata import copy_loop
from projects import write_project

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ui_demo"))
import record  # the demo of the docs site; found on the path set above

pytestmark = pytest.mark.browser

OURS = ("http://127.0.0.1:", "file:")  # what a page may ask for
SECONDS = 1000  # Playwright counts in milliseconds
CSV = "packages/travel/models/tour_mode.csv"


@pytest.fixture(scope="module")
def browser(request):
    """The browser that --browser names, opened once."""
    from playwright.sync_api import sync_playwright

    name = request.config.getoption("--browser")
    with sync_playwright() as p:
        if name in ("firefox", "webkit"):
            opened = getattr(p, name).launch()
        else:
            opened = p.chromium.launch(channel=name)  # chrome and msedge as this machine has them, or Playwright's own
        yield opened
        opened.close()


@pytest.fixture
def page(browser):
    """A new window. The test fails if the page had an error, or asked anything of another machine. Name it after the app,
    so that it closes first: an open page keeps asking a server that has gone."""
    window = browser.new_context(viewport={"width": 1440, "height": 900})
    page = window.new_page()
    page.set_default_timeout(10 * SECONDS)
    wrong: list[str] = []
    # what WebKit says of a question to our own server that a reload cuts off; one to another machine is seen below
    cut_off = re.compile(r"/127\.0\.0\.1:\d+/api/\S+ due to access control checks\.$")
    page.on("pageerror", lambda e: None if cut_off.search(str(e)) else wrong.append(f"error: {e}"))
    page.on("console", lambda m: wrong.append(f"console: {m.text} {m.location}") if m.type == "error" else None)
    page.on("request", lambda r: wrong.append(f"asked {r.url}") if not r.url.startswith(OURS) else None)
    yield page
    print(page.url, page.inner_text("body"), sep="\n")  # pytest shows it when the test failed
    window.close()
    assert wrong == []


def served(project: Path):
    """The app of a project while a fixture is in use, as `choicegraph ui` serves it."""
    server = App(Workspace(project), 0, token="t0ken")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    return dashboard_city.make(tmp_path_factory.mktemp("browser") / "city")


@pytest.fixture
def city(ran, tmp_path):
    """The test city with two runs: base, and short_walks, where walking is rare. Each test has its own copy."""
    return shutil.copytree(ran, tmp_path / "city")


@pytest.fixture
def app(city):
    yield from served(city)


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


@pytest.fixture(scope="module")
def starter(tmp_path_factory):
    """A project that extends the MTC starter, as `choicegraph new --extends` makes: every kind of model page is in it."""
    folder = tmp_path_factory.mktemp("starter")
    (folder / "project.yaml").write_text("name: kid\nextends: activitysim/mtc\n", encoding="utf-8")
    yield from served(folder)


def go(page, app, place: str = "") -> None:
    page.goto(f"http://127.0.0.1:{app.port}/?token={app.token}#{place}")


def words(page, selector: str) -> str:
    return " ".join(page.locator(selector).first.inner_text().split())


def sees(page, text: str, within: str = "body") -> None:
    """Wait until the text is on the screen."""
    page.locator(within).get_by_text(text).first.wait_for()


def test_every_screen_opens_and_the_address_keeps_the_place(app, page):
    go(page, app)
    sees(page, "Every step fits", "header")
    assert words(page, "main h1") == "tour_mode"  # the first model, when the address names no step
    screens = page.get_by_role("navigation", name="Screens")
    for name, shows in (("Run", "Run order"), ("Results", "Time per step"), ("Compare", "Who and what to count")):
        screens.get_by_role("button", name=name).click()
        page.get_by_role("heading", name=shows).wait_for()
    page.reload()
    page.get_by_role("heading", name="Who and what to count").wait_for()
    page.go_back()
    page.get_by_role("heading", name="Time per step").wait_for()


def test_the_graph_shows_what_a_step_feeds_and_opens_it(app, page, city):
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="More about this step").click()
    page.get_by_role("button", name="Show in the graph").click()
    panel = page.get_by_role("region", name="What is picked")
    panel.get_by_role("heading", name="tour_mode", exact=True).wait_for()
    assert "accessibility" in panel.inner_text().split("It feeds")[1]
    panel.get_by_role("button", name="make tours").click()  # from one step to the next
    panel.get_by_role("heading", name="make_tours", exact=True).wait_for()
    page.go_back()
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
    # a file changes: the drawing follows, and says which step does not fit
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


def test_the_graph_of_a_starter_lights_what_is_linked(starter, page):
    go(page, starter, "graph")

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


def test_a_term_that_does_not_fit_is_a_problem_until_it_is_undone(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    was = spec.read_bytes()
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="p.b_pass * transit_pass").click()
    page.get_by_role("button", name="Edit term 4").click()
    box = page.locator(".sheet textarea")
    box.fill("p.b_pass * transit_past")
    page.get_by_role("button", name="Save", exact=True).click()
    page.get_by_role("button", name="1 problem found").click()
    sees(page, "transit_past", ".pop")
    assert spec.read_bytes() == was.replace(b"p.b_pass * transit_pass", b"p.b_pass * transit_past") != was
    page.get_by_role("button", name="Revert all").click()
    sees(page, "Every step fits", "header")
    assert spec.read_bytes() == was


def with_settings(city: Path, settings: str) -> Path:
    """Give the step travel.accessibility settings. Returns the file they are in."""
    package = city / "packages/travel/package.yaml"
    step, was = "  - python: steps.accessibility\n", package.read_text(encoding="utf-8")
    assert step in was
    package.write_text(was.replace(step, f"{step}    with: {settings}\n"), encoding="utf-8")
    return package


def edits_of(app, monkeypatch) -> SimpleNamespace:
    """The values that the page has had written, in order. They wait for `go_on`, as they do for a busy machine."""
    out, edit = SimpleNamespace(go_on=threading.Event(), values=[]), app.workspace.edit

    def late(step, file, op, args):
        assert out.go_on.wait(10)
        answer = edit(step, file, op, args)
        out.values.append(args["value"])
        return answer

    monkeypatch.setattr(app.workspace, "edit", late)
    return out


@pytest.fixture
def written(app, monkeypatch):
    return edits_of(app, monkeypatch)


def settles(page, written, values: list[str]) -> None:
    """Wait until these are written, and no more."""
    for _ in range(100):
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


@pytest.mark.parametrize("typed", [["7", "20"], ["7", "5"], ["7", "6", "7"]])
def test_a_setting_typed_while_the_one_before_is_saved_is_the_one_kept(app, page, city, written, typed):
    file = with_settings(city, "{rounds: 5}")
    go(page, app, "travel.accessibility")
    type_over(page, written, page.get_by_label("rounds, Value"), typed, "1 thing changed")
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
    page.get_by_role("button", name="Graph", exact=True).click()
    page.wait_for_url(re.compile("#graph"))


def test_a_column_taken_while_the_one_before_is_saved_is_the_one_kept(child, page, monkeypatch):
    written = edits_of(child, monkeypatch)
    box = formula(page, child)
    page.get_by_role("button", name="tour.tour_type", exact=True).click()
    page.get_by_role("button", name="tour.primary_purpose", exact=True).click()
    written.go_on.set()
    settles(page, written, ["tour.tour_type", ""])  # the second is the starter's own
    sees(page, "No changes", ".savebar")
    assert box.input_value() == "tour.primary_purpose"


def test_a_comment_after_a_new_term_is_its_name(app, page, city):
    spec = city / "packages/travel/models/tour_mode.yaml"
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Add a term").click()
    page.locator(".sheet textarea").fill(
        "p.b_pass * transit_pass * 2  # Has a pass (p.or two"
    )  # no coefficient, no open bracket
    save = page.get_by_role("button", name="Save", exact=True)
    assert save.is_enabled() and page.locator(".editor .warn").count() == 0
    save.click()
    sees(page, "Has a pass (p.or two", ".sheet .row.sel")
    assert "  - p.b_pass * transit_pass * 2  # Has a pass (p.or two\n" in spec.read_text(encoding="utf-8")


def test_a_term_that_is_saved_stays_open_with_two_spaces_in_a_text(app, page, city):
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="Add a term").click()
    page.locator(".sheet textarea").fill("p.b_pass  * (chooser.band ==\n '20  to 30')  # Has a band")
    page.get_by_role("button", name="Save", exact=True).click()
    sees(page, "to 30", ".sheet .row.sel")
    page.get_by_role("button", name=re.compile("^Edit term ")).click()
    box = page.locator(".sheet textarea")
    assert box.input_value() == "p.b_pass * (chooser.band == '20  to 30')"
    box.fill("p.b_pass * (chooser.band == '20  to 35')")
    page.get_by_role("button", name="Save", exact=True).click()
    sees(page, "to 35", ".sheet .row.sel")
    text = (city / "packages/travel/models/tour_mode.yaml").read_text(encoding="utf-8")
    assert "  - p.b_pass * (chooser.band == '20  to 35')  # Has a band\n" in text


def test_what_is_typed_as_the_box_of_a_term_opens_takes_the_place_of_what_was_selected(app, page):
    go(page, app, "travel.tour_mode")
    page.get_by_role("button", name="p.b_pass * transit_pass").click()
    page.evaluate("""() => new MutationObserver((_, watch) => {  // the moment that the box is there
        const box = document.querySelector(".sheet textarea");
        if (box) { watch.disconnect(); box.focus(); box.select(); }
    }).observe(document.body, { childList: true, subtree: true })""")
    page.get_by_role("button", name="Edit term 4").click()
    box = page.locator(".sheet textarea")
    box.wait_for()
    page.wait_for_timeout(200)  # what the page does after it has drawn the box is done
    page.keyboard.type("p.b_pass")
    assert box.input_value() == "p.b_pass"


def test_a_run_is_started_followed_and_opened(app, page, city):
    go(page, app, "run")
    page.get_by_label("Name").fill("from_the_app")
    sees(page, "choicegraph run . --name from_the_app")
    page.get_by_role("button", name="Start the run").click()
    page.get_by_role("button", name="See the results").click(timeout=90 * SECONDS)
    page.get_by_role("heading", name="runs/from_the_app").wait_for()
    sees(page, "Nothing changed since")
    count = pl.read_csv(city / "runs/from_the_app/outputs/travel/summaries/tour_count.csv")["count"].item()
    table = page.locator("details", has=page.get_by_text("tour_count", exact=True))
    if not table.evaluate("e => e.open"):
        table.locator("summary").click()
    assert table.locator("td").inner_text() == f"{count:,.0f}"
    assert json.loads((city / "runs/from_the_app/run.json").read_text(encoding="utf-8"))["status"] == "finished"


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
    note.get_by_text("Missing: inputs/zones.csv. To bring the zones, run:").wait_for()
    note.get_by_text("get-zones --all", exact=True).wait_for()
    start = page.get_by_role("button", name="Start the run")
    assert start.is_disabled()
    (tmp_path / "inputs").mkdir()
    (tmp_path / "inputs" / "zones.csv").write_text("zone_id,area\n1,2.5\n", encoding="utf-8")
    note.wait_for(state="detached")  # with no reload
    assert start.is_enabled()


def test_two_runs_are_compared_for_everyone_and_for_a_part(app, page, city):
    go(page, app, "compare?base=base&runs=short_walks")
    page.get_by_role("heading", name="short_walks beside base").wait_for()
    sees(page, "Only tables of fewer than 500 rows changed")

    def walks(where: str) -> str:
        """Who walks in base, as the panel says it; counted here from the tables the run saved."""
        tours = dashboard_city.tours(city / "runs/base").filter(pl.sql_expr(where))
        return f"{100 * dashboard_city.shares(tours, 'mode')['walk']:.1f}%"

    panel = page.locator("section[aria-label=Decisions] > *", has=page.get_by_role("heading", name="tour_mode"))
    walk = panel.get_by_role("row", name=re.compile("^Walk"))
    assert walks("true") in walk.inner_text()
    page.get_by_label("Saved segment").select_option("low_income")
    page.get_by_role("heading", name="short_walks beside base for low_income").wait_for()
    assert walks("income < 60000") in walk.inner_text() and walks("true") != walks("income < 60000")
    assert "f.households=income" in page.url


def test_a_limit_added_to_a_filter_leaves_its_other_end_as_it_was(app, page):
    """The segment has income < 60000, which 60000 itself is not in."""
    go(page, app, "compare?base=base&runs=short_walks")
    page.get_by_label("Saved segment").select_option("low_income")
    page.get_by_role("heading", name="short_walks beside base for low_income").wait_for()  # the page is drawn again
    page.get_by_role("button", name="Change the filter income < 60000").click()
    page.get_by_role("textbox", name="From").fill("20000")
    page.get_by_text("income >= 20000 and income < 60000").wait_for()
    page.get_by_role("textbox", name="to", exact=True).fill("50000")
    page.get_by_role("button", name="Apply filter").click()
    page.get_by_role("button", name="Change the filter income >= 20000 and income < 50000").wait_for()


def test_a_run_made_again_under_its_name_is_compared_again(app, page, city):
    """What is shown of it stays while it is made, though it is no finished run then."""
    answers: list[str] = []
    page.on("response", lambda r: answers.append(r.url.partition("/api/")[2].partition("?")[0]))

    def answered(what: str) -> None:
        """Wait until this question has an answer, since they were last cleared."""
        for _ in range(100):
            if what in answers:
                break
            page.wait_for_timeout(100)
        assert what in answers
        page.wait_for_timeout(200)  # it is drawn

    def change() -> str:
        """By how much more of short_walks walk, counted here from the tables the runs saved."""
        a, b = (dashboard_city.shares(dashboard_city.tours(city / "runs" / r), "mode") for r in ("base", "short_walks"))
        return f"{100 * (b.get('walk', 0) - a['walk']):+.1f}".replace("-", "\u2212")

    go(page, app, "compare?base=base&runs=short_walks")
    walk = page.locator("#panel-tour_mode").get_by_role("row", name=re.compile("^Walk"))
    was = change()
    walk.get_by_text(was).first.wait_for()
    page.get_by_text("Roads, transit, time and memory").click()
    page.get_by_text("peak memory (GB)").wait_for()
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
    page.get_by_text("peak memory (GB)").wait_for()


def test_an_edit_that_makes_a_run_stale_shows_on_the_open_results(app, page, city):
    go(page, app, "results/base")
    sees(page, "Nothing changed since")
    csv = city / CSV
    csv.write_bytes(csv.read_bytes().replace(b"asc,low,,,-1.5,", b"asc,low,,,-1.25,"))
    sees(page, "tour_mode coefficients changed")


def test_a_row_of_a_study_opens_on_every_run_behind_it(app, page, city):
    dashboard_city.drawn(city)
    go(page, app, "compare?base=base&runs=limits")
    card = page.locator("details", has=page.get_by_role("heading", name="What is uncertain"))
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
    assert tabs >= {"Utility", "Shares", "Each person", "Together", "Nests", "Attributes", "Availability", "Settings"}
    assert hours


def test_a_calibration_is_read_from_the_answer_down_to_what_moved_a_row(calibrated, page):
    city, app = calibrated.workspace.root, calibrated
    targets = pl.read_csv(city / "runs/tight/calibration/targets.csv").filter(pl.col("objective"))
    met = targets["inside"].sum()
    go(page, app, "results")
    page.get_by_role("button", name=re.compile("^tight")).click()
    page.get_by_role("heading", name="runs/tight").wait_for()
    assert words(page, ".vbig").startswith(f"{met} of 7 target rows met")
    sees(page, "Still off")
    sees(page, "choicegraph calibrate tight --accept")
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
    go(page, app, "results/tight/steps")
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
    assert page.locator(".step.again").count() == 1  # tour_mode, the last step and the one that reads the numbers
    page.get_by_text("choicegraph calibrate modes,").wait_for()
    page.get_by_label("Passes, at most").fill("1")
    page.get_by_role("button", name="Start the calibration").click()
    page.get_by_role("button", name="Carry on from pass 1").click(timeout=60_000)  # it used up its pass
    page.get_by_text("calibrate modes --resume --passes 6").first.wait_for()
    page.get_by_role("button", name="See the report").wait_for(timeout=60_000)
    went = page.get_by_role("region", name="Passes").inner_text()
    assert "Pass 1" in went and "7 of 7 target rows met" in went
    page.get_by_role("button", name="See the report").click()
    sees(page, "choicegraph calibrate modes --accept")
    page.get_by_role("button", name="Calibrate again").click()
    sees(page, "Last time: 7 of 7 target rows met")
    page.get_by_role("button", name="Start the calibration").click()  # it asks before it replaces the result
    page.get_by_role("button", name="Replace runs/modes").wait_for()
    assert page.url.endswith("#run/calibrate/modes")


# ------------------------------------------------------------------ the demo of the docs site (scripts/ui_demo)
TRY = {
    "step": "travel.tour_mode",
    "row": "Constant",
    "option": "Shared ride",
    "name": "asc",
    "index": "low",
    "column": "shared_ride",
    "value": "2.5",
}


class Quiet(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # as the app's server: a page keeps its connections

    def log_message(self, format, *args):
        pass


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """The test city with the runs of a demo, and the address that serves the demo that was recorded of it."""
    folder = tmp_path_factory.mktemp("demo")
    city = dashboard_city.make(folder / "city")
    shutil.rmtree(city / "runs")
    runs = [
        record.Run("base", saved=True),
        record.Run("short_walks", "short_walks", saved=True),
        record.Run("demo-again"),
        record.Run("demo-changed", changed=True),
    ]
    record.record(folder / "site" / "demo", city, runs, TRY)
    site = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(folder / "site")))
    threading.Thread(target=site.serve_forever, daemon=True).start()
    yield city, f"http://127.0.0.1:{site.server_address[1]}/demo/"
    site.shutdown()
    site.server_close()


def asks(page):
    """Ask the demo as its page does: (question, body) -> the answer."""

    def ask(question: str, body: dict | None = None) -> dict:
        return page.evaluate(
            """async ([question, body]) => {
                const init = body ? { method: "POST", body: JSON.stringify(body) } : {};
                return (await fetch(`/api/${question}`, init)).json();
            }""",
            [question, body],
        )

    return ask


def test_the_demo_answers_as_the_app_does(recorded, page, tmp_path):
    """The demo has no server: demo.js says what the app says, of numbers that are changed and put back, of the steps that
    are then out of date, and of some of the runs beside each other."""
    city, address = recorded
    copy = shutil.copytree(city, tmp_path / "city")
    page.goto(address)
    page.locator("main h1").wait_for()

    def same(question: str, body: dict | None = None, but: tuple[str, ...] = ()) -> dict:
        said = demo(question, body)
        now = real.get(question) if body is None else real.post(question, body)
        text = record.without_folders(json.dumps(now, ensure_ascii=False), copy)
        assert record.differences(plain(json.loads(text), but), plain(said, but)) == [], question
        return said

    with contextmanager(served)(copy) as app:
        demo, real = asks(page), record.Client(app.port, app.token)
        step = "step?id=travel.tour_mode"
        rows = {row["key"]: row for row in same(step)["model"]["rows"]}

        def number(key: str, column: str, value: str) -> dict:
            cell = {"line": rows[key]["line"], "expect": key, "column": column, "value": value}
            return {"step": "travel.tour_mode", "file": None, "op": "set_cells", "cells": [cell]}

        same("edit", number("asc/low", "shared_ride", "-1.25"))
        same("edit", number("b_pass", "value", ".9"))
        same("edit", number("asc/low", "shared_ride", "-1.0"))
        assert same("changes")["changes"]["total"] == 2
        assert same("run?name=base", but=("meta",))["stale"]
        same(step)
        opened = {"open": {"step": "travel.tour_mode", "file": None}}
        backs = [asked("changes")["changes"]["groups"][0]["items"][0]["id"] for asked in (demo, real.get)]
        said, now = demo("undo", {"items": backs[:1], **opened}), real.post("undo", {"items": backs[1:], **opened})
        assert said["changes"]["total"] == now["changes"]["total"] == 1
        same(step)
        for back in ({"bring_back": True}, {"step": "travel.tour_mode"}, {"bring_back": True}, {"all": True}):
            same("undo", {**back, **opened})
        assert same("run?name=base", but=("meta",))["stale"] == []
        same("graph")
        same("edit", number("b_pass", "value", "1e-1"))
        same("edit", number("b_pass", "value", "0.8"))
        for filters in ({}, {"households": "income < 60000"}):
            question = record.ask("dashboard", base="base", runs="short_walks", filters=json.dumps(filters))
            same(question)
        # nothing that it has no answer for is answered as if it had
        for question, body in (
            ("edit", {**number("b_pass", "value", "1"), "op": "delete_term"}),
            ("edit", number("b_pass", "value", "much")),
            ("dashboard?base=base&runs=short_walks&filters=" + '{"persons":"age > 50"}', None),
            ("dashboard/save", {"base": "base", "runs": ["short_walks"]}),
            ("run", {"name": "mine", "scenario": "short_walks"}),
        ):
            assert demo(question, body)["error"], question


def plain(answer: object, but: tuple[str, ...] = ()) -> object:
    """An answer without what differs from one start of the app to the next."""
    if isinstance(answer, dict):
        skip = ("signature", "since", "id", "checked", *but)
        return {k: plain(v, but) for k, v in answer.items() if k not in skip}
    return [plain(v, but) for v in answer] if isinstance(answer, list) else answer


def test_the_demo_has_no_calibration_and_says_what_one_is(recorded, page):
    _, address = recorded
    page.goto(f"{address}#run/calibrate")
    sees(page, "This project has no calibration yet")


def test_the_demo_leads_from_a_number_to_a_run_to_what_it_did(recorded, page):
    _, address = recorded
    page.goto(address)
    page.get_by_role("button", name="Show me the number").click()
    page.wait_for_function("document.activeElement.matches('.sheet input.num')")
    page.keyboard.type(TRY["value"])
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Go to Run").click()
    page.get_by_label("Name").fill("mine")
    page.get_by_role("button", name="Start the run").click()
    page.get_by_role("button", name="See the results").click(timeout=60 * SECONDS)
    page.get_by_role("heading", name="runs/mine").wait_for()
    page.get_by_role("button", name="Compare the two").click()
    page.get_by_role("heading", name="mine beside base").wait_for()
    sees(page, "That was a model changed, run and compared")
    assert page.locator(".demo-go").count() == 1 and not page.locator(".demo-go").is_visible()
    page.get_by_role("button", name="Graph", exact=True).click()
    page.get_by_role("button", name=re.compile("^tour mode,")).click()
    page.get_by_role("button", name="Open the step").click()
    page.get_by_role("heading", name="tour_mode", exact=True).wait_for()


@pytest.fixture
def looped(tmp_path):
    """The test city with its travel steps in a demand and supply loop."""
    yield from served(copy_loop(tmp_path / "city"))


def test_the_limits_of_a_loop_are_typed_on_its_page(looped, page):
    project = looped.workspace.root / "project.yaml"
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
    project = looped.workspace.root / "project.yaml"
    assert f"max_iterations: {typed[-1]}\n" in project.read_text(encoding="utf-8")


def test_a_limit_being_typed_stays_when_another_program_changes_it(looped, page, monkeypatch):
    """The page says what the number was when the typing began, by which the app refuses the edit (test_ui_loops.py)."""
    ws, asked = looped.workspace, []
    monkeypatch.setattr(ws, "edit", lambda step, file, op, args: asked.append(args) or {"changes": ws.changes()})
    go(page, looped, "loop:demand_supply")
    box = page.get_by_label("Most passes of loop demand_supply")
    box.click()
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.type("3")
    project = ws.root / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8").replace("max_iterations: 12", "max_iterations: 10"), "utf-8")
    sees(page, "at most 10 passes", ".loop-head")
    page.keyboard.type("0")
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('.looppage input').value === '10'")  # what the file still has
    assert [(a["value"], a["was"]) for a in asked] == [("30", "12")]
