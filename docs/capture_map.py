"""Take the pictures of where a scenario changes something, and of the map under it, that docs/ui-map.md and docs/ui-base-map.md show
(docs/ui-map.png, docs/ui-base-map*.png).

    uv run --group browser --with pillow python docs/capture_map.py PROJECT RUN OUT_DIR [CHROMIUM]

RUN is a finished run of a scenario of PROJECT, beside its run `base`, and CHROMIUM a browser to use instead of Playwright's own. The page
shows the tours by bike over the quiet map, in examples/brisbane/calibrated, run with `--flow models --option sample=100000`,
and with this file as scenarios/electric_bikes.yaml:

    constants: {bike_kmh: 25}

Nothing in the project changes, but that it gets the quiet map (.choicegraph/) where it has none.
"""

import re
import sys
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

ASKS = 'show=map&open=tour_mode_choice&pick=["BIKE"]&area=suburb'
CITY = (0.51, 0.57)  # where the city is on the map of the whole region, as shares of its width and height


def lay_under(page: Page, ground: str) -> None:
    """Pick the map under the zones, and fetch it where the project has none yet."""
    page.get_by_role("button", name="Base map").click()
    page.get_by_role("radio", name=ground, exact=True).check()
    if ground == "None":
        return page.keyboard.press("Escape")
    fetch, here = page.get_by_role("button", name="Get the map"), page.get_by_text(re.compile("^Kept with the project"))
    fetch.or_(here).wait_for()
    if fetch.is_visible():
        fetch.click()
    here.wait_for(timeout=600_000)
    page.keyboard.press("Escape")


def main(project: Path, run: str, out: Path, chromium: str | None = None) -> None:
    if not (project / "runs" / run).is_dir():  # the page would show the base alone
        raise SystemExit(f"{project} has no run {run}")
    server = App(Workspace(project), token="pictures")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1360, "height": 960}, device_scale_factor=1.5)
        page.goto(f"http://127.0.0.1:{server.port}/?token=pictures#results?base=base&runs={run}&{ASKS}")
        page.get_by_role("article", name="Map").wait_for(timeout=120_000)
        lay_under(page, "Quiet")
        ground = page.locator(".zm-items").bounding_box()
        assert ground is not None
        page.mouse.move(ground["x"] + CITY[0] * ground["width"], ground["y"] + CITY[1] * ground["height"])
        for _ in range(2):
            page.mouse.wheel(0, -400)
        page.mouse.move(0, 0)
        page.evaluate("document.activeElement.blur()")  # no ring around the button that was pressed last
        page.wait_for_timeout(2000)  # the map is painted
        path = out / "ui-map.png"
        page.locator("main").screenshot(path=path)
        smaller(path)
        card = page.locator(".cmap-both")
        page.get_by_role("button", name="Base map").click()
        card.screenshot(path=out / "ui-base-map.png")
        smaller(out / "ui-base-map.png")
        page.get_by_role("radio", name="Quiet, dark").check()
        page.keyboard.press("Escape")
        page.evaluate("document.activeElement.blur()")
        page.wait_for_timeout(2000)
        card.screenshot(path=out / "ui-base-map-dark.png")
        smaller(out / "ui-base-map-dark.png")
        browser.close()
    server.shutdown()
    server.server_close()


def smaller(path: Path) -> None:
    """The same picture in 128 colours."""
    Image.open(path).convert("RGB").quantize(128, dither=Image.Dither.NONE).save(path, optimize=True)
    print(f"{path.name}: {path.stat().st_size / 1000:.0f} kB")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), *sys.argv[4:5])
