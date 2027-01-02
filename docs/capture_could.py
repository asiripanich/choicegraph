"""Take the pictures of what people could choose that docs/ui.md shows (docs/ui-could*.png).

    uv run --group browser --with pillow python docs/capture_could.py PROJECT RUN OUT_DIR [CHROMIUM]

RUN is a finished run of PROJECT, and CHROMIUM a browser to use instead of Playwright's own. The page shows the decision tour_mode_choice
of examples/brisbane/calibrated, run with `--flow models --option sample=100000`. Nothing in the project changes.
"""

import sys
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

SHOTS = {"ui-could": "", "ui-could-likely": "&likely=5"}  # a picture: what its address has beside the decision


def main(project: Path, run: str, out: Path, chromium: str | None = None) -> None:
    server = App(Workspace(project), token="pictures")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1360, "height": 1100}, device_scale_factor=1.5)
        for name, more in SHOTS.items():
            page.goto(f"http://127.0.0.1:{server.port}/?token=pictures#results?base={run}&show=could{more}")
            table = page.get_by_role("article", name="tour_mode_choice")
            table.wait_for(timeout=120_000)
            page.wait_for_timeout(500)  # the shares have grown to their size
            path = out / f"{name}.png"
            table.screenshot(path=path)
            Image.open(path).convert("RGB").quantize(128, dither=Image.Dither.NONE).save(path, optimize=True)
            print(name, f"{path.stat().st_size / 1000:.0f} kB")
        browser.close()
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), *sys.argv[4:5])
