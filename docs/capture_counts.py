"""Take the picture of docs/calibration-counts.md: the lines that cars were counted across, beside a run (docs/ui-calibrate-counts.png).

    uv run --group browser --extra aequilibrae python docs/capture_counts.py EXAMPLE OUT_DIR PROJECT [CHROMIUM]

EXAMPLE is examples/mtc_small with its data (see its README), and PROJECT where a copy of it is made ready by capture_calibration_counts.py, whose counts
are made up from a run. That is made once, with the run `base` beside it, in about five minutes. CHROMIUM is a browser to use instead of Playwright's own.
"""

import shutil
import sys
from pathlib import Path

from capture_calibration_counts import choicegraph, ready
from capture_ui import Camera
from playwright.sync_api import sync_playwright


def main(example: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    if not (project / "runs/base/run.json").exists():
        shutil.copytree(example, project, ignore=shutil.ignore_patterns("runs"), dirs_exist_ok=True)
        ready(project)
        choicegraph("run", str(project), "--name", "base")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_context(device_scale_factor=2).new_page()
        page.set_default_timeout(20_000)
        camera = Camera(page, out)
        camera.serve(project)
        camera.go("run/calibrate", height=1200)
        page.get_by_role("button", name="Change roads").click()
        lines = page.get_by_role("group", name="Target lines")
        lines.locator(".cs-table").wait_for()
        camera.screen()
        lines.screenshot(path=out / "ui-calibrate-counts.png")
        print("ui-calibrate-counts")
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
