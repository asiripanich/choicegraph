"""Take the pictures of docs/in-your-browser.md: the app inside a browser tab, on a computer and on a phone (docs/_static/in-your-browser*.png).

    uv run --group browser python docs/capture_tab.py DATA OUT_DIR [CHROMIUM]

DATA is the folder with the inputs of examples/mtc_small (its README fetches them), and CHROMIUM a browser to use instead of Playwright's own. The page
is made as the docs make it (scripts/ui_tab/build.py), and Python comes from its address on the web, about 40 MB. Two runs are made in the tab, in
about 3 minutes.
"""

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


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def opened(page: Page, address: str) -> None:
    page.goto(address)
    page.locator(".in-tab", has_text="Everything runs in this tab").wait_for(timeout=180_000)
    page.get_by_text("✓ Every step fits").first.wait_for(timeout=180_000)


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


def main(data: Path, out: Path, chromium: str | None = None) -> None:
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        site = Path(tmp)
        subprocess.run(
            [sys.executable, str(BUILD), str(site), "--inputs", str(data)], check=True, stdout=subprocess.DEVNULL
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}/index.html"
        browser = p.chromium.launch(executable_path=chromium)
        more_bikes(browser, address, out)
        on_a_phone(browser, address, out)
        browser.close()
        server.shutdown()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), *sys.argv[3:4])
