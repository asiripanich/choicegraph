"""Take the pictures of who gains from a scenario that docs/who-gains.md shows (docs/ui-gains.png and docs/ui-gains-map.png), and what the
command prints of it (docs/compare_output/benefits.txt).

    uv run --group browser --with pillow python docs/capture_gains.py PROJECT OUT_DIR [CHROMIUM]

CHROMIUM is a browser to use instead of Playwright's own. PROJECT extends activitysim/mtc with `method: eet` and shapes for its zones, on 50,000
households of the Bay Area, and has the finished runs `base` and `dearer_driving`, of this file as scenarios/dearer_driving.yaml:

    constants: {costPerMile: 27.435}

Nothing in the project changes, but for the answers that its runs keep.
"""

import os
import subprocess
import sys
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

RUN = "dearer_driving"
PICTURES = {
    "ui-gains": (840, ""),
    "ui-gains-map": (1090, "&on=map&area=DISTRICT"),
}  # the height of the page, and what it is asked for


def main(project: Path, out: Path, chromium: str | None = None) -> None:
    said = subprocess.run(
        [sys.executable, "-m", "choicegraph", "compare", RUN, "--benefits"],
        cwd=project,
        env={**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"},
        stdout=subprocess.PIPE,
        encoding="utf-8",
        check=True,
    )
    text = f"$ choicegraph compare {RUN} --benefits\n{said.stdout.rstrip()}\n"
    (out / "compare_output" / "benefits.txt").write_text(text, encoding="utf-8")

    server = App(Workspace(project), token="pictures")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        for name, (height, asks) in PICTURES.items():
            page = browser.new_page(viewport={"width": 1360, "height": height}, device_scale_factor=1.5)
            page.goto(f"http://127.0.0.1:{server.port}/?token=pictures#results?base=base&runs={RUN}&show=gains{asks}")
            page.get_by_role("heading", name="a day on average").wait_for(timeout=120_000)
            page.wait_for_timeout(1000)
            path = out / f"{name}.png"
            page.locator("main").screenshot(path=path)
            Image.open(path).convert("RGB").quantize(128, dither=Image.Dither.NONE).save(path, optimize=True)
            print(f"{path.name}: {path.stat().st_size / 1000:.0f} kB")
        browser.close()
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:4])
