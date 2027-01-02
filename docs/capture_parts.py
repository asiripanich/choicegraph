"""Take the pictures of docs/what-did-what.md, docs/ui-parts.png and docs/ui-parts-names.png, and capture what the command prints, in
docs/compare_output/parts.txt.

    uv run --group browser python docs/capture_parts.py DATA OUT_DIR PROJECT [CHROMIUM]

DATA holds `region-50k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them, and CHROMIUM is a browser to use instead of
Playwright's own. The runs are made in PROJECT, a new folder that ends in the name that the app shows, in about 5 minutes on 4 cores. A
PROJECT that is there already is only photographed.
"""

import os
import subprocess
import sys
import threading
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

SCENARIO = "free_and_fast"
FILES = {
    "project.yaml": """\
extends: activitysim/mtc
method: eet
steps:
  activitysim.school_location: {shadow_pricing: null}
  activitysim.workplace_location: {shadow_pricing: null}
""",
    f"scenarios/{SCENARIO}.yaml": """\
description: Driving costs half as much again, transit is free and a fifth faster
constants:
  costPerMile: 27.435
skims:
  times: {"*_FAR": 0, "*_TOTIVT|*_KEYIVT": 0.8}
parts:
  dearer driving: costPerMile
  free transit: "*_FAR"
  faster transit: "*_TOTIVT|*_KEYIVT"
""",
}


def command(project: Path, *args: str) -> str:
    """What the command printed in its colours, under the line that was typed."""
    env = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"}
    real = [sys.executable, "-m", "choicegraph", *args]
    done = subprocess.run(real, cwd=project, env=env, stdout=subprocess.PIPE, encoding="utf-8", check=True)
    return f"$ choicegraph {' '.join(args)}\n{done.stdout.rstrip()}\n".replace(f"{project}/", "")


def pictures(page: Page, address: str, out: Path) -> None:
    page.goto(f"{address}results?base=base&runs={SCENARIO}&show=parts&open=trip_mode_choice")
    page.locator(".wf li").first.wait_for()
    for name, where in (("ui-parts", ".cparts"), ("ui-parts-names", ".cnames")):
        if name == "ui-parts-names":
            page.locator(".cnames summary").click()
        page.mouse.move(2, 815)
        page.wait_for_timeout(500)
        page.locator(where).screenshot(path=out / f"{name}.png")
        print(name)


def main(data: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    if not project.exists():
        for name, text in {**FILES, "local.yaml": f"inputs_dir: {data / 'region-50k'}\nskims_dir: {data}\n"}.items():
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            (project / name).write_text(text, encoding="utf-8")
        command(project, "run")
        command(project, "run", "--scenario", SCENARIO)
        command(project, "compare", SCENARIO, "--parts")
    text = command(project, "compare", SCENARIO, "--parts")
    (out / "compare_output" / "parts.txt").write_text(text, encoding="utf-8")
    app = App(Workspace(project), 0, token="pictures")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1360, "height": 900}, device_scale_factor=2)
        page.set_default_timeout(60_000)
        pictures(page, f"http://127.0.0.1:{app.port}/?token={app.token}#", out)
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
