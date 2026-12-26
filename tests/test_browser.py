"""`choicegraph ui` in a real browser: the page is opened, clicked and typed in as a person does, and the files, the runs
and the numbers on the screen are checked. The routes behind it have tests of their own (test_ui*.py). These run in
the browser of `--browser NAME` only (tests/conftest.py)."""

import json
import re
import shutil
import threading
from pathlib import Path
from urllib.parse import urlsplit

import polars as pl
import pytest

import calibration_city
import dashboard_city
from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

pytestmark = pytest.mark.browser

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
    page.on("request", lambda r: wrong.append(f"asked {r.url}") if urlsplit(r.url).hostname != "127.0.0.1" else None)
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


@pytest.fixture(scope="module")
def starter(tmp_path_factory):
    """A project that extends the MTC starter, as `choicegraph new` makes: every kind of model page is in it."""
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
    for name, shows in (("Run", "Start a run"), ("Results", "Time per step"), ("Compare", "Who and what to count")):
        screens.get_by_role("button", name=name).click()
        page.get_by_role("heading", name=shows).wait_for()
    page.reload()
    page.get_by_role("heading", name="Who and what to count").wait_for()
    page.go_back()
    page.get_by_role("heading", name="Time per step").wait_for()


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
    assert "300" in row.inner_text()  # the target's sample
    row.get_by_role("button").click()
    sees(page, "What moved it")
    changed = page.get_by_role("region", name="What it changed")
    changed.get_by_role("button", name=re.compile("train", re.I)).click()
    changed.get_by_role("button", name="tour_mode").click()
    page.get_by_role("heading", name="tour_mode").wait_for()
    assert words(page, "main h1") == "tour_mode"
    go(page, app, "results/tight/steps")
    sees(page, "Time per step")
    page.get_by_role("button", name="Calibration").click()
    sees(page, "Before and after")
