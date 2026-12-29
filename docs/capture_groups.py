"""Take the pictures of a change for one group of people that docs/one-group.md, docs/ui-scenarios.md and docs/ui-results.md show:
docs/ui-scenarios-group.png and docs/ui-results-group.png.

    uv run --group browser python docs/capture_groups.py DATA OUT_DIR PROJECT [CHROMIUM]

DATA holds `region-50k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them, and CHROMIUM is a browser to use instead of
Playwright's own. The runs are made in PROJECT, a new folder that ends in the name that the app shows, in about 2 minutes on 4 cores. A
PROJECT that is there already is only photographed.
"""

import subprocess
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

RUN = "free_over_65"
FILES = {
    "project.yaml": """\
name: bay_area
extends: activitysim/mtc
method: eet
steps:
  activitysim.school_location: {shadow_pricing: null}
  activitysim.workplace_location: {shadow_pricing: null}
""",
    "segments.yaml": """\
over_65:
  persons: age >= 65
low_income:
  households: income < 30000
""",
    f"scenarios/{RUN}.yaml": """\
description: transit is free for people aged 65 or over
groups:
  over_65:
    skims: {times: {"*_FAR": 0}}
""",
    "scenarios/fair_fares.yaml": """\
description: dearer transit, half price for low incomes, free from age 65
skims: {times: {"*_FAR": 1.2}}
groups:
  over_65:
    skims: {times: {"*_FAR": 0}}
  low_income:
    skims: {times: {"*_FAR": 0.5}}
    constants: {costPerMile: 9}
""",
}


def make(project: Path, data: Path) -> None:
    for name, text in {**FILES, "local.yaml": f"inputs_dir: {data / 'region-50k'}\nskims_dir: {data}\n"}.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    for words in ([], ["--scenario", RUN]):
        subprocess.run([sys.executable, "-m", "choicegraph", "run", *words], cwd=project, check=True)


def main(data: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    if not project.exists():
        make(project, data)
    app = App(Workspace(project), 0, token="pictures")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{app.port}/?token={app.token}#"
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1180, "height": 700}, device_scale_factor=2)
        page.set_default_timeout(60_000)
        page.goto(f"{address}scenarios")
        page.get_by_text("Who is also in over_65").first.wait_for()  # lint has read the scenarios
        page.get_by_text("1 saved run").wait_for()
        page.get_by_text("✓ Every step fits").wait_for()
        page.wait_for_timeout(700)  # colours and boxes fade in
        page.screenshot(path=out / "ui-scenarios-group.png", clip={"x": 0, "y": 0, "width": 1180, "height": 592})
        page.set_viewport_size({"width": 1180, "height": 500})
        page.goto("about:blank")
        page.goto(f"{address}results?base=base&runs={RUN}")
        page.get_by_text("See these people").wait_for()
        page.locator(".cresult:not(.cdim)").first.wait_for()
        page.wait_for_timeout(1500)  # numbers and boxes fade in
        page.screenshot(path=out / "ui-results-group.png")
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
