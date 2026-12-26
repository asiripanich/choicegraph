"""Take the pictures of the browser app that docs/ui.md shows (docs/ui*.png but those of the Compare tab and of Results).

    uv run --group browser python docs/capture_ui.py DATA OUT_DIR [CHROMIUM]

DATA is the folder of ActivitySim's prototype_mtc data (land_use.csv, households.csv, persons.csv, skims.omx), and CHROMIUM a
browser to use instead of Playwright's own. It makes a project `my_region` as `choicegraph new` does, opens it in the app and
clicks to each screen, so the pictures can be made again when the app changes. The runs take 200 households.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

CALIBRATION = """\
targets:
  work_tour_modes:
    summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
    file: work_tour_modes.csv
    tolerance: 0.01
parameters:
  - rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}
    name: shared ride
  - rows: {tour_mode_choice: "ASC_*[work/WALK|BIKE]"}
    group: alt
    name: active
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    name: walk to transit
"""
TO_THE_TOP = "e => { e.style.scrollMarginTop = '52px'; e.scrollIntoView({block: 'start'}); }"  # under the table's head
TARGETS = (
    "tour_mode,target\nDRIVEALONEFREE,0.38\nSHARED2FREE,0.21\nSHARED3FREE,0.14\nWALK,0.04\nBIKE,0.02\nWALK_LOC,0.07\n"
)


def command(project: Path, *words: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "choicegraph", *words], cwd=project, stdout=subprocess.DEVNULL)


def new(folder: Path, name: str, data: Path) -> Path:
    command(folder, "new", name, "--from", "mtc").wait()
    for file in ("land_use.csv", "households.csv", "persons.csv", "skims.omx"):
        shutil.copy(data / file, folder / name / "inputs" / file)
    with (folder / name / "project.yaml").open("a", encoding="utf-8") as f:
        f.write(f"name: {name}\nsample: 200\n")
    return folder / name


class Camera:
    def __init__(self, page: Page, out: Path):
        self.page, self.out, self.address = page, out, ""

    def serve(self, project: Path) -> None:
        app = App(Workspace(project), 0, token="t0ken")
        threading.Thread(target=app.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{app.port}/?token={app.token}#"

    def go(self, place: str, height: int = 820) -> None:
        self.page.set_viewport_size({"width": 1360, "height": height})
        self.page.goto("about:blank")
        self.page.goto(self.address + place)
        self.page.get_by_text(re.compile("Every step fits|problems? found")).first.wait_for()

    def shoot(self, name: str) -> None:
        self.page.get_by_text(re.compile("^Checking")).first.wait_for(state="hidden")
        self.page.wait_for_timeout(700)  # colours and boxes fade in
        self.page.screenshot(path=self.out / f"{name}.png")
        print(name)


def type_number(page: Page, label: str, number: str) -> None:
    page.wait_for_timeout(500)  # the page may still be reading the files again after the last edit
    page.get_by_label(label).first.fill(number)
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)


def models(camera: Camera) -> None:
    """The screens that only read."""
    page = camera.page
    camera.go("activitysim.tour_mode_choice")
    page.get_by_role("button", name=re.compile("^A car for every worker")).click()
    camera.shoot("ui")
    camera.go("activitysim.tour_mode_choice")
    page.get_by_role("button", name=re.compile("^Travel time and cost")).click()
    page.get_by_role("button", name="ivt: show what it is", exact=True).click()
    page.get_by_role("button", name=re.compile("^Travel time and cost")).evaluate(TO_THE_TOP)
    camera.shoot("ui-names")
    camera.go("activitysim.tour_mode_choice", height=850)
    page.get_by_role("button", name=re.compile(r"^Nests")).click()
    camera.shoot("ui-nests")
    camera.go("activitysim.mandatory_tour_scheduling_work")
    camera.shoot("ui-hours")
    camera.go("activitysim.trip_purpose")
    page.locator("button.mk", has_text="tour.start").first.click()
    camera.shoot("ui-match")


def edits(camera: Camera) -> None:
    """The screens with changes."""
    page = camera.page
    camera.go("activitysim.workplace_location")
    type_number(page, "Distance, first mile", "-0.9")
    camera.go("activitysim.auto_ownership")
    for label, number in (("2 drivers, 1 car", "5.2"), ("2 drivers, 2 cars", "5.6"), ("3 drivers, 2 cars", "4.4")):
        type_number(page, label, number)
    page.get_by_role("button", name="Show changes").click()
    camera.shoot("ui-edit")
    page.get_by_role("button", name="Revert all").click()
    page.get_by_text("Everything is back as it was").wait_for()
    camera.go("activitysim.free_parking")
    page.get_by_role("button", name="More about this step").click()
    page.get_by_role("button", name="Move up").click()
    page.get_by_role("button", name="1 problem found").wait_for()
    camera.go("activitysim.school_location")
    page.get_by_role("button", name=re.compile("^Settings")).click()
    type_number(page, "max_iterations", "20")
    page.get_by_text("2 things changed").wait_for(timeout=5000)
    page.get_by_role("button", name="More about this step").click()
    camera.shoot("ui-steps")


def started(project: Path, run: str, step: str, times: int) -> int:
    """The process of a run, once it has started a step this many times."""
    progress = project / "runs" / run / "progress.jsonl"
    until = time.monotonic() + 120
    while time.monotonic() < until:
        lines = progress.read_text(encoding="utf-8").splitlines() if progress.exists() else []
        events = [json.loads(line) for line in lines[: None if lines and lines[-1].endswith("}") else -1]]
        here = [e for e in events if e["event"] == "start" and e["name"] == step]
        if len(here) >= times:
            return here[-1]["pid"]
        time.sleep(0.005)
    raise SystemExit(f"runs/{run} did not start {step} {times} times in 2 minutes")


def held(camera: Camera, pid: int, name: str, scroll: bool = False) -> None:
    """The Run screen while a run is at a step: the run stands still while the picture is taken."""
    os.kill(pid, signal.SIGSTOP)
    camera.go("run", height=850)
    row = camera.page.locator("tr.run-running")
    row.wait_for()
    if scroll:
        row.evaluate("row => row.scrollIntoView({block: 'center'})")
    camera.shoot(name)
    os.kill(pid, signal.SIGCONT)
    camera.page.get_by_role("button", name="Start the run").wait_for(timeout=120_000)


def main(data: Path, out: Path, chromium: str | None = None) -> None:
    folder = Path(tempfile.mkdtemp())
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_context(device_scale_factor=2).new_page()
        page.set_default_timeout(20_000)
        camera = Camera(page, out)

        project = new(folder, "my_region", data)
        camera.serve(project)
        models(camera)
        for name in ("base", "dearer"):
            command(project, "run", ".", "--name", name).wait()
        camera.go("run")
        page.get_by_role("button", name="Start the run").click()
        held(camera, started(project, "run-2", "non_mandatory_tour_frequency", 1), "ui-run")
        edits(camera)

        project = new(folder, "cal", data)
        calibration = project / "calibrations" / "work_modes"
        calibration.mkdir(parents=True)
        (calibration / "calibration.yaml").write_text(CALIBRATION, encoding="utf-8")
        (calibration / "work_tour_modes.csv").write_text(TARGETS, encoding="utf-8")
        camera.serve(project)
        command(project, "run", ".").wait()
        calibrates = command(project, "calibrate", "work_modes")
        held(camera, started(project, "work_modes", "mandatory_tour_scheduling_work", 2), "ui-calibrate", scroll=True)
        calibrates.wait()
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:4])
