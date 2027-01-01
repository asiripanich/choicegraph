"""Take the pictures of a validation in the app that docs/validation.md shows (docs/ui-validate*.png).

    uv run --extra aequilibrae --group browser python docs/capture_validate_app.py OUT_DIR [CHROMIUM]

CHROMIUM is a browser to use instead of Playwright's own. The project is the one of capture_validation.py: the test city with roads,
held against numbers that are made up from its own run, so nothing is downloaded. About a minute.
"""

import re
import sys
import tempfile
from pathlib import Path

from capture_ui import Camera
from capture_validation import command, invented, project
from playwright.sync_api import sync_playwright


def main() -> None:
    out, chromium = Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else None
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        made = project(Path(tmp), capacity=100.0)
        city = made.rename(made.with_name("test_city"))  # the name that the app shows
        for file in city.rglob("*.*"):  # the step that reads the roads has the folder's path in it
            if file.suffix in (".py", ".yaml"):
                file.write_text(file.read_text(encoding="utf-8").replace(str(made), str(city)), encoding="utf-8")
        travel = city / "packages/travel/package.yaml"  # the mode chosen as a column of the tours
        step = "model: models/tour_mode.yaml\n"
        travel.write_text(travel.read_text(encoding="utf-8").replace(step, f"{step}    as: tour_mode\n"), "utf-8")
        command("run", str(city))
        invented(city)
        command("validate", str(city))
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1200, "height": 820})
        camera = Camera(page, out, width=1200)
        camera.serve(city)
        camera.go("validation", height=760)
        page.get_by_role("button", name="Change").first.click()
        page.get_by_role("button", name="Take out").wait_for()
        camera.shoot("ui-validate-setup")
        camera.go("results?base=base&show=validation", height=900)
        page.get_by_text(re.compile("^Each measure")).first.wait_for()
        camera.shoot("ui-validate")
        browser.close()


if __name__ == "__main__":
    main()
