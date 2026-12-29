"""Take the picture of where a scenario changes something that docs/ui-map.md shows (docs/ui-map.png).

    uv run --group browser --with pillow python docs/capture_map.py PROJECT RUN OUT_DIR [CHROMIUM]

RUN is a finished run of a scenario of PROJECT, beside its run `base`, and CHROMIUM a browser to use instead of Playwright's own. The page
shows the tours by bike over the streets of OpenStreetMap, in examples/brisbane/calibrated, run with `--flow models --option sample=100000`,
and with this file as scenarios/electric_bikes.yaml:

    constants: {bike_kmh: 25}

Nothing in the project changes.
"""

import sys
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

ASKS = 'show=map&open=tour_mode_choice&pick=["BIKE"]&area=suburb'
CITY = (0.51, 0.57)  # where the city is on the map of the whole region, as shares of its width and height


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
        page.get_by_role("button", name="Streets").click()
        ground = page.locator(".zm-items").bounding_box()
        assert ground is not None
        page.mouse.move(ground["x"] + CITY[0] * ground["width"], ground["y"] + CITY[1] * ground["height"])
        for _ in range(2):
            page.mouse.wheel(0, -400)
        page.mouse.move(0, 0)
        page.wait_for_timeout(5000)  # the pictures of the streets
        path = out / "ui-map.png"
        page.locator("main").screenshot(path=path)
        Image.open(path).convert("RGB").quantize(128, dither=Image.Dither.NONE).save(path, optimize=True)
        print(f"{path.stat().st_size / 1000:.0f} kB")
        browser.close()
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), *sys.argv[4:5])
