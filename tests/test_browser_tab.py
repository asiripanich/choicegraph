"""The app inside a tab, with no server (scripts/ui_tab), in a real browser: Python starts there, a run is started, watched and
stopped, and its choices are those of a run outside. Python comes from Pyodide's address on the web, or from the folder that the
variable PYODIDE names. What needs no browser is in tests/test_ui_tab.py."""

import json
import os
import shutil
import sys
import tarfile
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import crashed_page
import day_project
import roads_city
import toll_city
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ui_tab"))
import build  # these three are found on the path set above
import packed_skims
import roads

pytestmark = pytest.mark.browser

SECONDS = 1000  # Playwright counts in milliseconds
SAME = """async (run) => {
  const said = await (await fetch(`/api/dashboard?base=base&runs=${run}&filters=${encodeURIComponent("{}")}`)).json();
  if (!said.panels) return [0, said];
  const rows = said.panels.flatMap((p) => p.alternatives.map((a) => [p.name, a.label, a.values[""] ?? 0, a.values[run] ?? 0]));
  return [rows.length, rows.filter(([, , was, now]) => Math.abs(was - now) > 1e-9)];
}"""

SHARES = """async (run) => {
  const said = await (await fetch(`/api/dashboard?base=${run}&runs=&filters=${encodeURIComponent("{}")}`)).json();
  return said.panels.flatMap((p) => p.alternatives.map((a) => [p.name, a.label, a.values[""] ?? 0]));
}"""

WARNED = """async (run) => (await (await fetch(`/api/dashboard?base=base&runs=${run}&filters=${encodeURIComponent("{}")}`)).json()).warned"""

DRIVEN = """async (run) => {  // the distance driven in each period, by run
  const said = await (await fetch(`/api/network?base=base&run=${run}`)).json();
  return Object.fromEntries(Object.entries(said.totals).map(([name, all]) => [name, all.vehicle_distance]));
}"""

WHY = """async () => {
  const get = async (route) => (await fetch(`/api/${route}`)).json();
  const home = (await get("households?run=base&page=0")).rows[0].id;
  const ids = new Set(JSON.stringify(await get(`household?run=base&id=${home}`)).match(/[a-z_]+:\\d+(?=")/g));
  const said = [];
  for (const id of ids) said.push(await get(`choice?run=base&id=${home}&choice=${encodeURIComponent(id)}`));
  return said.map(({ id, error, why, options }) => [id, error || why || (options ? "" : "no options")]);
}"""
FAILED = """() => {  // the answers that say the app itself went wrong, as one that asks for what no tab has
  const real = window.fetch;
  window.failed = [];
  window.fetch = async (...asked) => {
    const said = await real(...asked);
    if (said.status >= 500) window.failed.push(await said.clone().text());
    return said;
  };
}"""
GREETED = """window.greeted = false;  // whether Gumbel was there while Python was fetched
new MutationObserver(() => { window.greeted ||= !!document.querySelector(".tg-greets"); }).observe(document, { subtree: true, childList: true });"""
PHONE = """const real = window.matchMedia.bind(window);
window.matchMedia = (what) => (what === "(pointer: coarse)" ? { matches: true, addEventListener() {} } : real(what));
window.waited = [];  // the bar while the page waited, and whether it was in sight: a small run is over before a test could look
new MutationObserver(() => {
  const bar = document.querySelector(".in-tab");
  if (!bar?.textContent.includes("On a phone the app waits")) return;
  window.waited.push(!bar.hidden);
  const button = (says) => [...document.querySelectorAll("button")].find((b) => b.innerText === says);
  if (window.pressed) return;
  if (button("Start the run")) { window.pressed = true; button("Start the run").click(); } else button("Start a run")?.click();
}).observe(document, { subtree: true, childList: true });"""


class Quiet(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript"}

    def log_message(self, format, *args) -> None:
        pass


@pytest.fixture
def site(tmp_path):
    """A folder, and the address at which a server shows it."""
    folder = tmp_path / "site"
    folder.mkdir()
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield folder, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def opened(browser, site, request):
    """Gives a function that opens a project's page and waits for Python. The test fails if the page had an error."""
    folder, address = site
    pyodide = build.PYODIDE
    if own := os.environ.get("PYODIDE"):
        (folder / "pyodide").symlink_to(Path(own).resolve())
        pyodide = "../../pyodide/"
    versions = [{"name": name, "label": name, "app": name != "0.3.1"} for name in ("dev", "0.4.0", "0.3.1")]
    (folder / "versions.json").write_text(json.dumps(versions))  # as publish_docs.py writes it, beside their folders
    window = browser.new_context(viewport={"width": 1440, "height": 900})
    page = window.new_page()
    page.set_default_timeout(20 * SECONDS)
    wrong: list[str] = []
    crashed: list[bool] = []

    def crash(_) -> None:
        crashed.append(True)
        if sys.platform == "darwin" and browser.browser_type.name == "webkit":
            request.node.stash[crashed_page.CRASHED] = True  # a fault of that engine: tried once more

    page.on("crash", crash)
    page.on("pageerror", lambda e: wrong.append(f"error: {e}"))
    page.on("console", lambda m: wrong.append(f"console: {m.text}") if m.type == "error" else None)

    def go(*projects: Path, ready: str = "Everything runs in this tab", example: str = "", **more):
        build.build(folder / "dev" / "in-your-browser", *projects, pyodide=pyodide, **more)
        page.goto(f"{address}/dev/in-your-browser/index.html{example and '?example='}{example}")
        page.wait_for_selector(f".in-tab:has-text({ready!r}), .in-tab.wrong", timeout=120 * SECONDS)
        assert ready in page.inner_text(".in-tab")
        page.wait_for_selector(".app")
        page.evaluate(FAILED)
        return page

    go.page = page
    yield go
    if crashed:  # nothing can be asked of it any more
        window.close()
        pytest.fail("the page crashed")
    print(page.url, page.inner_text("body"), sep="\n")  # pytest shows it when the test failed
    failed = page.evaluate("window.failed ?? []")
    window.close()
    assert (wrong, failed) == ([], [])


def start(page, form: bool = False) -> None:
    """Start a run. `form`: its form opens on a click, as it does on a phone and beside a run that was stopped."""
    page.evaluate("location.hash = 'run'")
    if form:
        page.get_by_role("button", name="Start a run").click()
    page.get_by_role("button", name="Start the run").click()


def ends(page, run: str, how: str = "finished", seconds: int = 90) -> None:
    """Wait for the bar of the Run tab to show how this run ended."""
    page.wait_for_function(
        """([run, how]) => {
          const bar = document.querySelector(".r-bar");
          return bar?.querySelector("select")?.selectedOptions[0].text === run && new RegExp(how).test(bar.innerText);
        }""",
        arg=[run, how],
        timeout=seconds * SECONDS,
    )


def test_a_model_is_run_changed_and_stopped_inside_the_tab(opened, tmp_path):
    project = day_project.make(tmp_path / "myregion")
    day_project.run(project)
    page = opened(project)
    page.locator(".ver button").click()  # which version this is, and the others that have the page
    others = page.get_by_role("region", name="Versions")
    assert others.locator("a[href*='in-your-browser']").all_inner_texts() == ["0.4.0 ↗"]
    assert others.locator("b").inner_text() == "✓ dev"
    page.keyboard.press("Escape")
    page.get_by_label("Close this bar").click()
    assert not page.is_visible(".in-tab")
    page.evaluate("location.hash = 'run'")
    page.wait_for_selector("text=Start the run")
    assert len(page.workers) == 1  # a Python that waited for a run would take memory
    start(page)
    page.get_by_role("button", name="Stop", exact=True).wait_for()
    assert len(page.workers) == 2
    ends(page, "run-2")
    rows, other = page.evaluate(SAME, "run-2")
    assert (rows > 10, other) == (True, [])
    assert page.evaluate(WARNED, "run-2") == {}  # not that another choicegraph made it
    assert not page.is_visible(".in-tab")  # it was closed

    page.evaluate("location.hash = 'explain'")  # a map, a day and the choices behind it, worked out from the saved run
    page.wait_for_selector("text=Play the day")
    said = page.evaluate(WHY)  # each choice of a household is worked out again there
    assert len(said) > 3 and {why for _, why in said} == {""}

    page.evaluate("location.hash = 'travel.trip_mode_choice'")
    page.wait_for_selector("main h1:text-is('trip_mode_choice')")  # until it is read, the step before is still there
    cell = page.locator(".sheet input.num").first
    cell.fill("-3")
    cell.press("Enter")
    page.wait_for_selector("text=/1 change/")
    start(page)
    page.get_by_role("button", name="Stop", exact=True).click()  # while its Python begins
    ends(page, "run-3", "stopped")
    start(page, form=True)
    ends(page, "run-3")
    assert page.evaluate(SAME, "run-3")[1]  # it chose otherwise

    with page.expect_download() as got:  # the bar is closed: the Files page has the button too
        page.evaluate("location.hash = 'project/files'")
        page.get_by_role("button", name="Download this project").click()
    assert got.value.suggested_filename == "myregion.zip"
    with zipfile.ZipFile(got.value.path()) as whole:
        whole.extractall(tmp_path / "home")
    mine = tmp_path / "home" / "myregion"
    assert not (mine / "runs").exists()
    day_project.run(mine, "run-3")  # on this computer, with the change: every share is that of the tab
    status, text = Answers(Workspace(mine)).to_question("dashboard", {"base": "run-3", "runs": "", "filters": "{}"})
    here = {(p["name"], a["label"]): a["values"][""] for p in json.loads(text)["panels"] for a in p["alternatives"]}
    there = {(name, label): value for name, label, value in page.evaluate(SHARES, "run-3")}
    assert status == 200 and len(here) > 10 and there == pytest.approx(here, abs=1e-9)

    page.evaluate("location.hash = 'results?base=base&runs=run-3&show=map&open=trip_mode_choice'")
    card = page.get_by_role("article", name="Map")
    card.get_by_role("listitem").first.wait_for()  # where it did, counted zone by zone
    assert card.locator("canvas").count()


def test_every_view_of_a_scenarios_results_is_worked_out_in_the_tab(opened, tmp_path):
    city = toll_city.make(tmp_path / "city")
    for name in ("base", "toll"):
        toll_city.run(city, name, "" if name == "base" else name)
    asked = {"base": "base", "runs": "toll", "run": "toll", "filters": "{}", "page": "test", "asked": "1"}
    copy = shutil.copytree(
        city, tmp_path / "copy"
    )  # what it works out is kept in the run, and the tab has to do it itself
    status, text = Answers(Workspace(copy)).to_question("dashboard/gains", asked)
    here = json.loads(text)
    assert status == 200 and here["groups"]

    page = opened(city)
    page.evaluate("location.hash = 'results?base=base&runs=toll'")
    rows = page.locator(".cdecisions .step")
    rows.first.wait_for()
    page.locator(".cdecisions:not(.cwhole) .step").first.wait_for()
    names = rows.all_inner_texts()
    assert "Who gains" in names
    settled = "() => !document.querySelector('main [aria-busy=true], main .loading, .cresult.cdim')"
    for at in range(len(names)):
        rows.nth(at).click()
        page.wait_for_function(settled)
        for tab in page.locator(".rlooks button").all():
            tab.click()
            page.wait_for_function(settled)
    rows.filter(has_text="Who gains").click()
    page.get_by_role("heading", name="Households lose").wait_for()
    there = page.evaluate("async (q) => (await fetch(`/api/dashboard/gains?${new URLSearchParams(q)}`)).json()", asked)
    amounts = lambda said: [g[a]["value"] for g in said["groups"] for a in ("money", "minutes", "as_before", "as_now")]
    assert amounts(there) == pytest.approx(amounts(here), abs=1e-6)


def test_another_example_is_a_page_of_its_own_with_its_own_data(opened, tmp_path):
    asked = []
    opened.page.on("request", lambda r: asked.append(r.url.rpartition("/")[2]))
    page = opened(*(day_project.make(tmp_path / name) for name in ("myregion", "brisbane", "arc")))
    bar, chosen = page.locator(".in-tab"), page.get_by_label("Example")
    assert chosen.locator("option").all_inner_texts() == ["San Francisco Bay Area", "Brisbane", "Atlanta"]
    assert chosen.locator('optgroup[label="ActivitySim\'s examples"] option').all_inner_texts() == ["Atlanta"]
    assert "small Brisbane" not in bar.inner_text() and "brisbane.tar.gz" not in asked

    page.evaluate("location.hash = 'travel.trip_mode_choice'")
    cell = page.locator(".sheet input.num").first
    cell.fill("-3")
    cell.press("Enter")
    page.wait_for_selector("text=/1 change/")
    page.once("dialog", lambda d: d.dismiss())  # it asks before the change is forgotten
    chosen.select_option("Brisbane")
    assert chosen.input_value() == "myregion" and "?example" not in page.url

    page.once("dialog", lambda d: d.accept())
    chosen.select_option("Brisbane")
    page.wait_for_url("**?example=brisbane")
    page.wait_for_selector(".in-tab:has-text('small Brisbane')", timeout=120 * SECONDS)
    assert chosen.input_value() == "brisbane" and "brisbane.tar.gz" in asked
    page.wait_for_selector(".proj:text-is('brisbane')")


def test_gumbel_greets_shows_its_demo_and_stays_away_when_it_is_told_to(opened, tmp_path):
    opened.page.add_init_script(GREETED)
    page = opened(day_project.make(tmp_path / "myregion"))
    note = page.locator(".tg-says")
    note.wait_for()
    assert page.evaluate("window.greeted")
    page.wait_for_timeout(1500)  # it glides to where it covers nothing that can be pressed
    under, over = page.get_by_role("button", name="Start the run").bounding_box(), note.bounding_box()
    assert over["x"] + over["width"] <= under["x"] or over["y"] >= under["y"] + under["height"]

    note.get_by_role("button", name="See a recorded demo").click()
    demo = page.get_by_role("dialog", name="Recorded demo")
    assert "Recorded demo" in demo.inner_text()
    for no in range(1, 6):
        demo.get_by_role("img", name=f"{no} of 5").wait_for()
        page.wait_for_function("document.querySelector('.tg-picture img')?.naturalWidth > 2000")
        demo.locator(".tg-answer").wait_for()
        demo.get_by_role("button", name="Next" if no < 5 else "Get it on your computer").click()
    steps = page.get_by_role("dialog", name="Work with Gumbel on your computer")
    assert "choicegraph ui myregion --mcp" in steps.inner_text()
    steps.get_by_text("not out yet").wait_for()  # as versions.json has no such release
    page.keyboard.press("Escape")
    assert not steps.count() and not note.count()

    face = page.get_by_role("button", name="Gumbel, the mascot")
    face.click()
    note.get_by_role("button", name="Hide Gumbel").click()
    assert not face.count()
    again = page.context.new_page()  # left while it still fetches, which WebKit calls errors of the page
    for more, comes in (("", False), ("?gumbel", True)):
        again.goto(page.url.partition("#")[0] + more)
        again.wait_for_selector(".in-tab button.get")
        assert bool(again.locator(".tg-greets").count()) == comes


def test_data_with_an_address_of_their_own_are_fetched_once_and_not_on_a_phone(opened, tmp_path):
    small, whole = (day_project.make(tmp_path / name) for name in ("brisbane", build.WHOLE))
    day_project.run(whole)
    store = whole / "inputs" / "skims"
    packed_skims.pack(store, packed_skims.beside(store))
    with tarfile.open(web := tmp_path / "web.tar.gz", "w:gz") as tar:
        tar.add(packed_skims.beside(store), "inputs/skims.packed")
    asked = []
    opened.page.on("request", lambda r: asked.append(r.url.rpartition("/")[2]))
    page = opened(small, whole, example=build.WHOLE, web=web)
    assert page.get_by_label("Example").locator("option").all_inner_texts() == [
        "Brisbane",
        "Brisbane, all zones (0 MB)",
    ]
    assert "brisbane-web.tar.gz" in asked
    asked.clear()
    start(page)  # the Python of a run has them from what the browser kept
    ends(page, "run-2")
    assert page.evaluate(SAME, "run-2")[1] == []
    assert "brisbane-web.tar.gz" not in asked

    opened.page.add_init_script(PHONE)
    page.reload()
    page.wait_for_selector(".in-tab:has-text('Brisbane, all zones needs a computer')", timeout=120 * SECONDS)
    assert page.get_by_label("Example").locator("option").all_inner_texts() == ["Brisbane"]
    page.wait_for_selector(".proj:text-is('brisbane')")


def test_a_page_that_gets_no_python_says_what_went_wrong_first(browser, site, tmp_path):
    folder, address = site
    build.build(folder / "app", day_project.make(tmp_path / "myregion"), pyodide="../nowhere/")
    page = browser.new_page()
    page.goto(f"{address}/app/index.html")
    page.wait_for_selector("text=Could not read the project")
    page.wait_for_timeout(500)  # the questions that were asked before fail one after the other
    said, greets = page.inner_text(".in-tab"), page.locator(".tab-gumbel").count()
    page.close()
    assert not greets  # Gumbel's greeting would hide what went wrong
    assert "choicegraph stopped in this browser: " in said and "undefined" not in said


def test_on_a_phone_the_one_python_does_the_run_too(opened, tmp_path):
    project = day_project.make(tmp_path / "myregion")
    day_project.run(project)
    opened.page.add_init_script(PHONE)
    page = opened(project)
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_label("Close this bar").click()
    start(page, form=True)
    ends(page, "run-2")
    assert len(page.workers) == 1 and not page.is_visible(".in-tab")
    waited = page.evaluate("waited")  # a second press of Start was refused then
    assert waited and not any(waited)  # a bar that was closed stays closed
    page.wait_for_selector("text=Try again then")
    with page.expect_download() as got:
        page.evaluate("location.hash = 'project/files'")
        page.get_by_role("button", name="Download this project").click()
    assert got.value.suggested_filename == "myregion.zip"
    assert page.locator("text=/run-3\\s*(running|finished)/").count() == 0
    rows, other = page.evaluate(SAME, "run-2")
    assert (rows > 10, other) == (True, [])
    assert page.evaluate("document.documentElement.scrollWidth") == 390  # nothing is wider than the phone


def with_roads(folder: Path) -> Path:
    """The city with a ring of roads as the example that has AequilibraE, and its saved run."""
    project = roads_city.project(folder, capacity=30.0).rename(folder / roads.NAME)
    data, here = project / "data.py", f"Path({str(project)!r})"  # it names the folder that it was made in
    there = f"Path({build.said_as(project)!r})"
    text = data.read_text().replace(f"Path({str(folder / 'proj')!r})", f"({there} if {there}.is_dir() else {here})")
    data.write_text(text)
    build.run(project)
    return project


@roads_city.needs_aequilibrae
def test_cars_are_put_on_the_roads_in_the_tab(opened, tmp_path, request):
    if request.config.getoption("--browser") not in ("chrome", "chromium") or sys.platform != "linux":
        pytest.skip("one browser is enough for a compiled AequilibraE, and Linux compiles it")
    cache = Path(os.environ.get("CHOICEGRAPH_TAB_CACHE") or tmp_path / "cache").expanduser()
    page = opened(with_roads(tmp_path), aequilibrae=build.wasm.compiled(cache))
    start(page)
    ends(page, "run-2", "finished|failed")
    rows, other = page.evaluate(SAME, "run-2")
    assert (rows > 5, other) == (True, [])
    driven = page.evaluate(DRIVEN, "run-2")
    assert driven["base"]["AM"] > 0 and driven["run-2"] == pytest.approx(driven["base"], rel=1e-9)


@roads_city.needs_aequilibrae
def test_on_a_phone_the_example_with_roads_is_to_look_at(opened, tmp_path):
    opened.page.add_init_script(PHONE)
    never = tmp_path / "never.zip"
    never.write_bytes(b"a phone does not fetch it")
    page = opened(with_roads(tmp_path), ready="To run it, open this page on a computer", aequilibrae=never)
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("location.hash = 'run'")
    page.get_by_role("button", name="Start a run").click()
    page.wait_for_selector("text=This example is too large to run on a phone")
    assert not page.get_by_role("button", name="Start the run").is_enabled()
    assert page.evaluate(DRIVEN, "")["base"]["AM"] > 0  # its saved run is there to look at


def test_the_page_of_the_docs_runs_the_whole_starter(opened, tmp_path, request):
    if request.config.getoption("--browser") not in ("chrome", "chromium"):
        pytest.skip("one browser is enough for the 45 steps of the starter")
    project = tmp_path / "myregion"
    build.make_project(project, Path(own) if (own := os.environ.get("MTC_INPUTS")) else None)
    build.run(project)
    page = opened(project)
    start(page)
    ends(page, "run-2", "finished|failed", 180)
    rows, other = page.evaluate(SAME, "run-2")
    assert (rows > 100, other) == (True, [])
