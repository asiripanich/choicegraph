"""Take the pictures of docs/ui-whole-model.md: who has no car and why, and the same if only incomes changed, for everybody and for one
household.

    uv run --group browser python docs/capture_whole_model.py DATA OUT_DIR [CHROMIUM]

DATA holds `region-50k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them, and CHROMIUM is a browser to use instead of
Playwright's own. The project is the MTC starter on 50,000 households of the whole region, without shadow prices. It takes about
3 minutes on 4 cores.
"""

import sys
import tempfile
import threading
from pathlib import Path

from capture_find import PROJECT, command  # beside this file
from playwright.sync_api import sync_playwright

from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

HOUSEHOLD = 1207390  # four adults and two children
SHOTS = {  # the picture: where it is taken, how high the window is, and the part of the page that it shows
    "ui-whole-model": ("model/auto_ownership/0?by=households.income&group=0", 800, None),
    "ui-whole-model-curve": ("model/auto_ownership/0?curve=households.income", 800, None),
    "ui-household-curve": (f"{HOUSEHOLD}/0/auto_ownership:{HOUSEHOLD}", 2000, "section:has(> .wc)"),
}


def pictures(root: Path, out: Path, chromium: str | None) -> None:
    app = App(Workspace(root), 0, token="t0ken")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        page = p.chromium.launch(executable_path=chromium).new_page(device_scale_factor=2)
        for name, (place, height, part) in SHOTS.items():
            page.set_viewport_size({"width": 1360, "height": height})
            page.goto("about:blank")  # a change of the hash alone keeps what the last picture opened
            page.goto(f"http://127.0.0.1:{app.port}/?token={app.token}#explain/base/{place}")
            page.locator(".wm-last, .wc svg").first.wait_for(timeout=60_000)
            if part:
                page.get_by_label("What changes").select_option("households.income")
                page.locator("[aria-label*='at $']").wait_for()
            page.wait_for_timeout(700)
            box = page.locator(part).bounding_box() if part else None
            clip = box and {k: box[k] + by for k, by in {"x": -16, "y": -12, "width": 32, "height": 24}.items()}
            page.screenshot(path=out / f"{name}.png", clip=clip)


def main(data: Path, out: Path, chromium: str | None = None) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "bay_area"
        root.mkdir()
        (root / "project.yaml").write_text(PROJECT, encoding="utf-8")
        local = f"inputs_dir: {data / 'region-50k'}\nskims_dir: {data}\n"
        (root / "local.yaml").write_text(local, encoding="utf-8")
        command(root, "run")
        pictures(root, out, chromium)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), *sys.argv[3:4])
