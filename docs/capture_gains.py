"""Take the pictures of who gains from a scenario that docs/who-gains.md shows (docs/ui-gains.png and docs/ui-gains-map.png), and what the
command prints of it (docs/compare_output/benefits.txt).

    uv run --group browser --with pillow python docs/capture_gains.py DATA OUT_DIR PROJECT [CHROMIUM]

DATA holds `region-50k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them, and CHROMIUM is a browser to use instead of
Playwright's own. The runs are made in PROJECT, a new folder that ends in the name that the app shows, in about 3 minutes on 4 cores. A
PROJECT that is there already is only photographed. The shapes of the zones are those of examples/mtc/loop (its README fetches them).
"""

import os
import subprocess
import sys
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

SHAPES = Path(__file__).resolve().parents[1] / "examples/mtc/loop/inputs/bayarea_rtaz1454_rev1_WGS84.shp"
RUN = "dearer_driving"
PROJECT = f"""\
name: bay_area
extends: activitysim/mtc
method: eet
map: {{zones: {SHAPES}, id: TAZ1454}}
steps:
  activitysim.school_location: {{shadow_pricing: null}}
  activitysim.workplace_location: {{shadow_pricing: null}}
"""
PICTURES = {
    "ui-gains": (840, ""),
    "ui-gains-map": (1130, "&on=map&area=DISTRICT"),
}  # the height of the page, and what it is asked for


def make(project: Path, data: Path) -> None:
    for name, text in {
        "project.yaml": PROJECT,
        "local.yaml": f"inputs_dir: {data / 'region-50k'}\nskims_dir: {data}\n",
        f"scenarios/{RUN}.yaml": "constants: {costPerMile: 27.435}\n",
    }.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    for words in ([], ["--scenario", RUN]):
        subprocess.run([sys.executable, "-m", "choicegraph", "run", *words], cwd=project, check=True)


def main(data: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    if not project.exists():
        make(project, data)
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
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
