"""Take the pictures of docs/reactions.md, docs/ui-react.png and docs/ui-react-test.png, and capture what the command prints, in
docs/react_output/results.txt.

    uv run --group browser python docs/capture_react.py DATA OUT_DIR PROJECT [CHROMIUM]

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

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

PROJECT = """\
extends: activitysim/mtc
method: eet
steps:
  activitysim.school_location: {shadow_pricing: null}
  activitysim.workplace_location: {shadow_pricing: null}
"""


def command(project: Path, *args: str) -> str:
    """What the command printed in its colours, under the line that was typed."""
    env = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"}
    real = [sys.executable, "-m", "choicegraph", *args]
    done = subprocess.run(real, cwd=project, env=env, stdout=subprocess.PIPE, encoding="utf-8", check=True)
    return f"$ choicegraph {' '.join(args)}\n{done.stdout.rstrip()}\n".replace(f"{project}/", "")


def pictures(page: Page, address: str, out: Path) -> None:
    def shoot(name: str, first: str, last: str) -> None:
        """What is between the top of one part and the foot of another, with some room around it."""
        page.mouse.move(2, 815)
        page.wait_for_timeout(500)
        top, foot = (page.locator(at).last.bounding_box() for at in (first, last))
        room = {"x": top["x"] - 16, "y": top["y"] - 14, "width": top["width"] + 32}
        page.screenshot(path=out / f"{name}.png", clip={**room, "height": foot["y"] + foot["height"] - top["y"] + 28})
        print(name)

    page.goto(f"{address}results?base=base&show=react")
    page.locator(".rx-dot").first.wait_for()
    shoot("ui-react", ".react", ".react")
    page.get_by_role("button", name="Change the tests").click()
    page.locator(".rx-test").nth(1).click()
    shoot("ui-react-test", ".rx-tests", ".rx-tests .srow:has([aria-label^='Range from real life'])")


def main(data: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    if not project.exists():
        project.mkdir(parents=True)
        (project / "project.yaml").write_text(PROJECT, encoding="utf-8")
        (project / "local.yaml").write_text(f"inputs_dir: {data / 'region-50k'}\nskims_dir: {data}\n", encoding="utf-8")
        command(project, "run")
        command(project, "react")
    (out / "react_output" / "results.txt").write_text(command(project, "react"), encoding="utf-8")
    app = App(Workspace(project), 0, token="pictures")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1360, "height": 2000}, device_scale_factor=2)
        page.set_default_timeout(60_000)
        pictures(page, f"http://127.0.0.1:{app.port}/?token={app.token}#", out)
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
