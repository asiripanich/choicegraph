"""Take the picture of docs/ui-location.md that shows shadow pricing by two methods: docs/ui-shadow.png.

    uv run --group browser python docs/capture_shadow.py DATA OUT_DIR PROJECT [CHROMIUM]

DATA holds `region-50k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them, and CHROMIUM is a browser to use instead of
Playwright's own. The project is the MTC starter on 50,000 households of the whole region, as it is and with the expected method. Both runs are made
in PROJECT, a new folder that ends in the name that the app shows, in about 3 minutes on 4 cores. A PROJECT that is there already is only
photographed.
"""

import sys
import threading
from pathlib import Path

from capture_find import command  # beside this file
from playwright.sync_api import sync_playwright

from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

FILES = {
    "project.yaml": "extends: activitysim/mtc\n",
    "scenarios/expected_demand.yaml": """\
description: shadow prices from probabilities
steps:
  activitysim.school_location: {shadow_pricing: {method: expected}}
  activitysim.workplace_location: {shadow_pricing: {method: expected}}
""",
}


def main(data: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    if not project.exists():
        local = f"inputs_dir: {data / 'region-50k'}\nskims_dir: {data}\n"
        for name, text in {**FILES, "local.yaml": local}.items():
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            (project / name).write_text(text, encoding="utf-8")
        command(project, "run")
        command(project, "run", "--scenario", "expected_demand")
    app = App(Workspace(project), 0, token="t0ken")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        page = p.chromium.launch(executable_path=chromium).new_page(
            viewport={"width": 1360, "height": 1000}, device_scale_factor=2
        )
        page.goto(
            f"http://127.0.0.1:{app.port}/?token={app.token}#results?base=base&runs=expected_demand&open=workplace_location&show=shadow"
        )
        page.locator(".cshadow .dots").first.wait_for(state="attached", timeout=60_000)
        page.wait_for_timeout(1500)  # what looks wrong in a run comes a moment later
        page.locator(".rlooks").evaluate("(e) => e.scrollIntoView({block: 'start'})")
        page.locator(".cshadow tbody tr").first.hover()  # its zone has a ring in both charts
        page.wait_for_timeout(500)
        page.screenshot(path=out / "ui-shadow.png")


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:4]), *sys.argv[4:5])
