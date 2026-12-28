"""Take the pictures of the Households tab that docs/ui-results.md shows (docs/ui-household*.png).

    uv run --group browser --with pillow python docs/capture_households.py PROJECT RUN HOUSEHOLD OUT_DIR [CHROMIUM]

RUN is a finished run of PROJECT, HOUSEHOLD the number of one of its households, and CHROMIUM a browser to use instead of
Playwright's own. The page tells the story of a woman in San Francisco: household 1747146 in a run of a project called myregion,
the MTC starter (extends: activitysim/mtc) with method: eet, which keeps the random draws, and the shapes of the zones. Another
household needs other words in docs/ui-results.md. The pictures follow the least likely choice of the household, which has to be
of a place. Nothing in the project changes.
"""

import re
import sys
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import Locator, Page, sync_playwright

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

WIDE = 1100  # narrower than the app's other pictures, which are 1360: a map and a panel have many small words


class Camera:
    def __init__(self, page: Page, out: Path):
        self.page, self.out = page, out

    def size(self, width: int, height: int) -> None:
        self.page.set_viewport_size({"width": width, "height": height})

    def settled(self) -> None:
        self.page.locator(".hh-panel").wait_for()
        # the list of the households comes last, and with it the button that goes to the next one
        self.page.get_by_role("button", name="The next household", disabled=False).wait_for()
        self.page.get_by_text("Working out what else was available").wait_for(state="hidden")
        self.page.mouse.move(400, 1)  # away from the rows and the map, which say what is under it
        self.page.wait_for_timeout(1200)  # the map comes to rest

    def shoot(self, name: str) -> None:
        self.settled()
        path = self.out / f"{name}.png"
        self.page.screenshot(path=path)
        # 256 colours make a map with all its borders four times smaller; this way of picking them keeps the rare ones, such as
        # those of the people
        few = (
            Image.open(path)
            .convert("RGB")
            .quantize(256, Image.Quantize.MAXCOVERAGE, kmeans=2, dither=Image.Dither.NONE)
        )
        few.save(path, optimize=True)
        print(name, f"{path.stat().st_size / 1000:.0f} kB")


def to_the_top(part: Locator) -> None:
    """Scroll the panel until this part begins at its top."""
    part.evaluate("e => { e.style.scrollMarginTop = '14px'; e.scrollIntoView({block: 'start'}); }")


def household(camera: Camera) -> None:
    page = camera.page
    camera.size(WIDE, 780)
    camera.shoot("ui-household")
    page.get_by_role("heading", name="The least likely choices of the day").locator("xpath=..").get_by_role(
        "button"
    ).first.click()
    camera.shoot("ui-household-choice")
    camera.size(WIDE, 900)
    camera.settled()
    page.locator(".hh-mini").first.click()  # what the first part of the utility adds, on the large map
    to_the_top(page.get_by_role("heading", name=re.compile("^Why this and not")))
    camera.shoot("ui-household-why")
    camera.size(WIDE, 780)
    page.get_by_role("button", name=re.compile("^‹ The day of")).click()
    camera.shoot("ui-household-person")


def finder(camera: Camera) -> None:
    """The list of households."""
    page = camera.page
    camera.size(1201, 680)  # from this width on the button has its words
    page.get_by_role("button", name="Everyone").click()
    page.get_by_role("slider", name="Time of day").press(
        "Home"
    )  # everybody is at home, and the lines are pale beside the list
    page.get_by_role("button", name="Find a household").click()
    page.locator(".hh-homes button").first.wait_for()
    camera.shoot("ui-household-find")


def main(project: Path, run: str, key: str, out: Path, chromium: str | None = None) -> None:
    app = App(Workspace(project), 0, token="t0ken")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_context(device_scale_factor=2, reduced_motion="reduce", color_scheme="light").new_page()
        page.set_default_timeout(60_000)
        page.goto(f"http://127.0.0.1:{app.port}/?token={app.token}#households/{run}/{key}")
        camera = Camera(page, out)
        household(camera)
        finder(camera)
        browser.close()
    app.shutdown()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3], Path(sys.argv[4]), *sys.argv[5:6])
