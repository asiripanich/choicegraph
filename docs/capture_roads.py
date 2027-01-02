"""Take the pictures of the roads and the transit lines that docs/ui-roads.md shows (docs/ui-roads*.png, ui-household-roads.png, ui-household-ways.png).

    uv run --group browser --with pillow python docs/capture_roads.py PROJECT OUT_DIR [CHROMIUM]

PROJECT is the whole Bay Area as examples/mtc/loop-region/build.py makes it, with 50,000 households and other traffic, and with its runs `base` and
`dearer_driving` (--scenario dearer_driving), and CHROMIUM a browser to use instead of Playwright's own. Nothing in the project changes.
"""

import sys
import threading
from pathlib import Path

from capture_map import lay_under
from PIL import Image
from playwright.sync_api import Page, sync_playwright

from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

ASKS = "results?base=base&runs=dearer_driving&show=roads"
BAY = (0.52, 0.6)  # where the bay is on the map of the whole region, as shares of its width and height
BRIDGE = "I-80 east, San Francisco"
OVER = "20019"  # its link
RETIRED = "678644"  # two women in the west of San Francisco
SCHOOL = "2384394/0/trip_mode_choice:5815613050050"  # the way home of a girl, which the drivers took in two ways
STREET = "6640"  # a link of a main road in Oakland


def picture(page: Page, path: Path, most: float = 2000) -> None:
    """The part of the page from what the map says down, no taller than `most`."""
    page.mouse.move(0, 0)
    page.evaluate("document.activeElement.blur()")  # no ring around the button that was pressed last
    page.wait_for_timeout(2000)  # the map is painted
    top, card = page.locator(".cask").first.bounding_box(), page.locator(".cmap").bounding_box()
    assert top is not None and card is not None
    clip = {
        "x": card["x"] - 14,
        "y": top["y"] - 14,
        "width": card["width"] + 28,
        "height": min(card["y"] + card["height"] - top["y"] + 28, most),
    }
    page.screenshot(path=path, clip=clip)
    smaller(path)


def smaller(path: Path) -> None:
    """The same picture in 128 colours."""
    Image.open(path).convert("RGB").quantize(128, dither=Image.Dither.NONE).save(path, optimize=True)
    print(f"{path.name}: {path.stat().st_size / 1000:.0f} kB")


def main(project: Path, out: Path, chromium: str | None = None) -> None:
    server = App(Workspace(project), token="pictures")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1400, "height": 1060}, device_scale_factor=1.5)
        page.goto(f"http://127.0.0.1:{server.port}/?token=pictures#{ASKS}")
        side = page.locator(".cnet-side")
        side.get_by_role("listitem").first.wait_for(timeout=120_000)
        lay_under(page, "Quiet")
        ground = page.locator(".zm-items").bounding_box()
        assert ground is not None
        page.mouse.move(ground["x"] + BAY[0] * ground["width"], ground["y"] + BAY[1] * ground["height"])
        for _ in range(2):
            page.mouse.wheel(0, -300)
        picture(page, out / "ui-roads.png")
        lay_under(page, "None")
        side.get_by_role("button", name=BRIDGE).click()
        page.locator(".cnet-table").wait_for()
        picture(page, out / "ui-roads-link.png", most=920)  # the card goes on: cut between two rows
        # a page of its own, as one that is open keeps its map where it is
        page = browser.new_page(viewport={"width": 1400, "height": 1060}, device_scale_factor=1.5)
        who = f"http://127.0.0.1:{server.port}/?token=pictures#{ASKS}&see=who&who=income:1&time=AM"
        page.goto(who)
        side = page.locator(".cnet-side")
        side.get_by_role("listitem").first.wait_for(timeout=120_000)
        page.mouse.move(ground["x"] + BAY[0] * ground["width"], ground["y"] + BAY[1] * ground["height"])
        for _ in range(2):
            page.mouse.wheel(0, -300)
        picture(page, out / "ui-roads-who.png")
        page = browser.new_page(viewport={"width": 1400, "height": 1500}, device_scale_factor=1.5)
        page.goto(f"{who.replace('&runs=dearer_driving', '')}&pick=link:{STREET}")
        page.locator(".cnet-who").first.wait_for(timeout=120_000)
        page.locator(".cnet-card").screenshot(path=out / "ui-roads-who-link.png")
        smaller(out / "ui-roads-who-link.png")
        page = browser.new_page(viewport={"width": 1400, "height": 1060}, device_scale_factor=1.5)
        page.goto(
            f"http://127.0.0.1:{server.port}/?token=pictures#results?base=base&show=roads&time=AM&live=1&pick=link:{OVER}"
        )
        page.locator(".cnet-side ol li").first.wait_for(timeout=120_000)
        picture(page, out / "ui-roads-homes.png")
        for place, name in ((RETIRED, "ui-household-roads.png"), (SCHOOL, "ui-household-ways.png")):
            page = browser.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=1.5)
            page.goto(f"http://127.0.0.1:{server.port}/?token=pictures#explain/base/{place}")
            page.get_by_role("button", name="Map layers").click(timeout=120_000)
            page.get_by_role("checkbox", name="Car trips on roads").check(timeout=120_000)
            page.keyboard.press("Escape")
            page.evaluate("document.activeElement.blur()")
            page.wait_for_load_state("networkidle")
            page.mouse.move(0, 0)
            page.wait_for_timeout(8000)  # the map is painted, and the curves of a choice are there
            bar = page.locator("header").first.bounding_box()
            assert bar is not None  # of the app, with the name of the folder: left out
            page.screenshot(
                path=out / name, clip={"x": 0, "y": bar["height"], "width": 1280, "height": 800 - bar["height"]}
            )
        browser.close()
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:4])
