"""Take the pictures of docs/in-your-browser.md: the app inside a browser tab, on a computer and on a phone (docs/_static/in-your-browser*.png).

    uv run --group browser python docs/capture_tab.py DATA OUT_DIR [CHROMIUM]

DATA is the folder with the inputs of examples/mtc/loop (its README fetches them), and CHROMIUM a browser to use instead of Playwright's own. The page
is made as the docs make it (scripts/ui_tab/build.py), and Python comes from its address on the web, about 40 MB. Two runs are made in the tab, in
about 5 minutes, one of them with the roads.
"""

import json
import re
import subprocess
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from capture_ui import Camera, type_number
from playwright.sync_api import Browser, Page, sync_playwright

BUILD = Path(__file__).parents[1] / "scripts/ui_tab/build.py"
COUPLE = 223096  # a household of Brisbane, where both work in the city
RELEASES = ("0.6.0", "0.5.0")  # that have the page, the newest first


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def opened(page: Page, address: str) -> None:
    page.add_init_script("localStorage.setItem('choicegraph.gumbel', 'away')")  # Gumbel has a picture of its own
    page.goto(address)
    page.locator(".in-tab", has_text="Everything runs in this tab").wait_for(timeout=180_000)
    page.get_by_text("✓ No problems found").first.wait_for(
        state="attached", timeout=180_000
    )  # a phone has it out of sight


def started(page: Page, name: str) -> None:
    """Start a run under this name from the form of the Run tab."""
    page.evaluate("location.hash = 'run'")
    ready, form = page.get_by_role("button", name="Start the run"), page.get_by_role("button", name="Start a run")
    ready.or_(form).first.wait_for()
    if not ready.is_visible():
        form.click()
    page.get_by_label("Save it as").fill(name)
    ready.click()


def ended(page: Page, name: str) -> None:
    """Wait until the bar of the Run tab says that this run is finished."""
    page.locator(".r-bar", has_text="finished").filter(has=page.locator("option:checked", has_text=name)).wait_for(
        timeout=300_000
    )


def more_bikes(browser: Browser, address: str, out: Path) -> None:
    """A run in the tab in which people like to go to work by bike more, beside the one that the page came with."""
    page = browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=2)
    page.set_default_timeout(60_000)
    opened(page, address)
    page.evaluate("location.hash = 'activitysim.tour_mode_choice'")
    bikes = page.get_by_role("textbox", name="Constant, Bike")
    type_number(page, "Constant, Bike", f"{float(bikes.input_value()) + 1:g}")
    page.get_by_text("1 number changed").wait_for()
    started(page, "more-bikes")
    ended(page, "more-bikes")
    page.evaluate("location.hash = 'results?base=base&runs=more-bikes&open=tour_mode_choice'")
    page.locator(".cresult:not(.cdim)").first.wait_for()
    page.mouse.move(2, 855)
    page.wait_for_timeout(2000)
    page.screenshot(path=out / "_static/in-your-browser.png")
    print("in-your-browser")
    page.close()


def on_a_phone(browser: Browser, address: str, out: Path) -> None:
    """A run on a phone while it goes, when the app waits for it, and after it."""
    phone = browser.new_context(
        device_scale_factor=1.5, has_touch=True, is_mobile=True, viewport={"width": 390, "height": 660}
    )
    page = phone.new_page()
    page.set_default_timeout(60_000)
    opened(page, address)
    started(page, "run-2")
    page.locator(".in-tab", has_text=re.compile(r"Running .+\. On a phone")).wait_for(timeout=180_000)
    page.wait_for_function("() => /tour/.test(document.querySelector('.in-tab').innerText)", timeout=180_000)
    screens = [page.screenshot()]
    ended(page, "run-2")
    page.wait_for_timeout(1000)
    screens.append(page.screenshot())
    Camera(page, out, width=390).side_by_side("_static/in-your-browser-phone", screens)
    phone.close()


def brisbane(browser: Browser, address: str, out: Path) -> None:
    """The other example: on the way home from work, two adults of an inner suburb, on the map."""
    page = browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=2)
    page.set_default_timeout(60_000)
    opened(page, f"{address}?example=brisbane")
    page.evaluate(f"location.hash = 'explain/base/{COUPLE}'")
    clock = page.get_by_role("slider", name="Time of day")
    clock.wait_for()
    first, last = (int(clock.get_attribute(f"aria-value{end}") or 0) for end in ("min", "max"))
    clock.click(position={"x": (clock.bounding_box() or {})["width"] * (17 * 60 + 22 - first) / (last - first), "y": 8})
    page.mouse.move(2, 855)
    page.wait_for_timeout(1500)
    page.screenshot(path=out / "_static/in-your-browser-brisbane.png")
    print("in-your-browser-brisbane")
    page.close()


def washington(browser: Browser, address: str, out: Path) -> None:
    """One of ActivitySim's examples: where more people work at home, in a run of the scenario that it comes with."""
    page = browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=2)
    page.set_default_timeout(60_000)
    opened(page, f"{address}?example=mwcog")
    page.evaluate("location.hash = 'run'")
    page.get_by_label("more_home_working").check()
    page.get_by_label("The project as it is").uncheck()
    page.get_by_role("button", name="Start the run").click()
    ended(page, "more_home_working")
    page.evaluate("location.hash = 'results?base=base&runs=more_home_working&show=map&open=work_from_home'")
    page.locator("label:has(> span:text-is('Count')) select").select_option(label="Yes")
    page.get_by_role("application", name="Map of People: Yes").wait_for()
    page.get_by_text("OpenStreetMap").first.scroll_into_view_if_needed()  # the whole map, down to whose it is
    page.mouse.move(2, 855)
    page.wait_for_timeout(2500)
    page.screenshot(path=out / "_static/in-your-browser-washington.png")
    print("in-your-browser-washington")
    page.close()


def every_zone(browser: Browser, address: str, out: Path) -> None:
    """Brisbane with all its zones: who gains from quicker buses and trains."""
    page = browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=2)
    page.set_default_timeout(60_000)
    opened(page, f"{address}?example=brisbane-all-zones")
    page.evaluate("location.hash = 'run'")
    page.get_by_label("faster_transit").check()
    page.get_by_label("The project as it is").uncheck()
    page.get_by_role("button", name="Start the run").click()
    ended(page, "faster_transit")
    page.evaluate("location.hash = 'results?base=base&runs=faster_transit&show=gains'")
    page.get_by_role("heading", name="Households gain").wait_for(timeout=180_000)
    page.mouse.move(2, 855)
    page.wait_for_timeout(1000)
    page.screenshot(path=out / "_static/in-your-browser-gains.png")
    print("in-your-browser-gains")
    page.close()


def michigan(browser: Browser, address: str, out: Path) -> None:
    """Another of them, whose map is of larger zones than the model's: where people work."""
    page = browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=2)
    page.set_default_timeout(60_000)
    opened(page, f"{address}?example=semcog")
    page.evaluate("location.hash = 'results?base=base&show=map&open=workplace_location'")
    page.get_by_role("article", name="Map").wait_for()
    page.get_by_text("Shapes and colours are of a whole TAZ").scroll_into_view_if_needed()
    page.mouse.move(2, 855)
    page.wait_for_timeout(2500)
    page.screenshot(path=out / "_static/in-your-browser-michigan.png")
    print("in-your-browser-michigan")
    page.close()


def with_roads(browser: Browser, address: str, out: Path) -> None:
    """The example with road traffic: what dearer driving takes off the roads in the morning."""
    page = browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=2)
    page.set_default_timeout(60_000)
    opened(page, f"{address}?example=bay-area-roads")
    page.evaluate("location.hash = 'run'")
    page.get_by_label("dearer_driving").check()
    page.get_by_label("The project as it is").uncheck()
    page.get_by_role("button", name="Start the run").click()
    ended(page, "dearer_driving")
    page.evaluate("location.hash = 'results?base=base&runs=dearer_driving&show=roads&see=change&time=AM'")
    page.get_by_role("button", name="Change from base").wait_for()
    page.mouse.move(2, 855)
    page.wait_for_timeout(2500)
    page.screenshot(path=out / "_static/in-your-browser-roads.png")
    print("in-your-browser-roads")
    page.close()


def gumbel(browser: Browser, address: str, out: Path) -> None:
    """The recorded demo that Gumbel shows, at its second question."""
    page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    page.goto(address)
    page.get_by_role("button", name="See a recorded demo").click(timeout=180_000)
    page.get_by_role("button", name="Next").click()
    page.locator(".tg-ring").wait_for()
    page.wait_for_timeout(1500)  # the ring and the words fade in
    page.screenshot(path=out / "_static/in-your-browser-gumbel.png")
    page.close()


def versions(browser: Browser, address: str, out: Path) -> None:
    """The menu of the versions beside the name of the app, at the top left."""
    page = browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=2)
    page.set_default_timeout(60_000)
    opened(page, address)
    page.get_by_label("Close this bar").click()
    page.locator(".ver button").click()
    page.get_by_role("region", name="Versions").get_by_text("latest release").wait_for()
    page.wait_for_timeout(500)
    page.screenshot(
        path=out / "_static/in-your-browser-versions.png", clip={"x": 0, "y": 0, "width": 420, "height": 255}
    )
    print("in-your-browser-versions")
    page.close()


def main(data: Path, out: Path, chromium: str | None = None) -> None:
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        docs = Path(tmp)
        site = docs / "dev/in-your-browser"  # as it stands on the docs site, beside the same page of the releases
        listed = [{"name": name, "label": name, "app": True} for name in ("dev", *RELEASES)]
        (docs / "versions.json").write_text(json.dumps(listed), encoding="utf-8")
        subprocess.run(
            [sys.executable, str(BUILD), str(site), "--inputs", str(data)], check=True, stdout=subprocess.DEVNULL
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(docs)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}/dev/in-your-browser/index.html"
        browser = p.chromium.launch(executable_path=chromium)
        gumbel(browser, address, out)
        versions(browser, address, out)
        brisbane(browser, address, out)
        washington(browser, address, out)
        every_zone(browser, address, out)
        michigan(browser, address, out)
        with_roads(browser, address, out)
        more_bikes(browser, address, out)
        on_a_phone(browser, address, out)
        browser.close()
        server.shutdown()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), *sys.argv[3:4])
