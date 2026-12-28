"""Capture what docs/find-a-value.md shows: one search on the command line, and its pages in the browser app.

    uv run --group browser python docs/capture_find.py DATA OUT_DIR [CHROMIUM]

DATA holds `region-50k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them, and CHROMIUM is a browser to use instead of
Playwright's own. The project is the MTC starter on 50,000 households of the whole region, without shadow prices. The docs build has
no such data, so what was printed is kept in docs/find_output/ with its colours. It takes about 5 minutes on 4 cores.
"""

import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

PROJECT = """\
extends: activitysim/mtc
method: eet
steps:
  activitysim.school_location: {shadow_pricing: null}
  activitysim.workplace_location: {shadow_pricing: null}
"""
FIND = "find costPerMile --between 18.29 73.16 --until trip_mode_choice[AUTO] --is -5% --keep fewer_car_trips"


def command(root: Path, *args: str) -> str:
    """What the command printed in its colours."""
    env = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"}
    real = [sys.executable, "-m", "choicegraph", *args]
    done = subprocess.run(real, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    if done.returncode:
        raise RuntimeError(f"{' '.join(args)} failed:\n{done.stdout}")
    print(f"choicegraph {' '.join(args)}: done", flush=True)
    return done.stdout.rstrip().replace(f"{root}/", "").replace(f" {root}", "")


def pictures(root: Path, out: Path, chromium: str | None) -> None:
    app = App(Workspace(root), 0, token="t0ken")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{app.port}/?token={app.token}#scenarios/find"
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1360, "height": 700}, device_scale_factor=2)
        page.goto(f"{address}/find-costPerMile")
        page.get_by_role("button", name="Keep it as a scenario").wait_for()
        page.wait_for_timeout(700)  # colours and boxes fade in
        page.screenshot(path=out / "ui-find.png")
        page.get_by_role("button", name="Ask for something else").click()
        page.get_by_role("button", name="Start the search").wait_for()
        page.wait_for_function(
            "() => [...document.querySelectorAll('button')].some(b => b.textContent === 'Start the search' && !b.disabled)"
        )
        page.set_viewport_size({"width": 1360, "height": 860})
        page.wait_for_timeout(700)
        page.screenshot(path=out / "ui-find-ask.png")
        browser.close()


def main(data: Path, docs: Path, chromium: str | None = None) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "bay_area"
        root.mkdir()
        (root / "project.yaml").write_text(PROJECT, encoding="utf-8")
        local = f"inputs_dir: {data / 'region-50k'}\nskims_dir: {data}\n"
        (root / "local.yaml").write_text(local, encoding="utf-8")
        command(root, "run")
        printed = command(root, *FIND.split())
        typed = FIND.replace("trip_mode_choice[AUTO]", "'trip_mode_choice[AUTO]'")
        (docs / "find_output").mkdir(exist_ok=True)
        (docs / "find_output" / "car_trips.txt").write_text(f"$ choicegraph {typed}\n{printed}\n", encoding="utf-8")
        (root / "scenarios" / "fewer_car_trips.yaml").unlink()  # the page then offers to keep it
        pictures(root, docs, chromium)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), *sys.argv[3:4])
