"""Pictures of each place of the app that named a command: the same script before and after. shots.py DATA WORK OUT"""

import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/ui_tab"))
import build
from playwright.sync_api import sync_playwright

from choicegraph import running_version
from choicegraph.chat import claude_desktop
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

running_version.said = lambda: {"version": "", "commit": None}
data, work, out = (Path(a).resolve() for a in sys.argv[1:4])
out.mkdir(parents=True, exist_ok=True)


def choicegraph(folder: Path, *words: str) -> None:
    subprocess.run([sys.executable, "-m", "choicegraph", *words], cwd=folder, check=True)


one, lacks = work / "one/myregion", work / "new/myregion"
if not one.exists():
    one.parent.mkdir(parents=True)
    build.make_project(one, data)
    choicegraph(one, "run")
    lacks.parent.mkdir(parents=True)
    choicegraph(lacks.parent, "new", "myregion", "--extends", "mtc")
    shutil.copytree(one, work / "two/myregion")
    choicegraph(work / "two/myregion", "run", "--scenario", "dearer_driving")
two = work / "two/myregion"
claude = Path(tempfile.mkdtemp())
claude_desktop.folder = lambda: claude


def serve(project: Path) -> str:
    app = App(Workspace(project), 0, token="t0ken")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{app.port}/?token=t0ken#"


def no_runs(page):
    page.get_by_role("heading", name="No finished runs yet").wait_for()


def one_run(page):
    page.get_by_role("heading", name="Only base is here").wait_for()
    page.wait_for_timeout(1500)


def beside(page):
    page.get_by_role("button", name="Save these tables").wait_for()
    page.wait_for_timeout(3000)


def form(page):
    page.get_by_label("dearer_driving").check()
    page.get_by_role("button", name="Start 2 runs").wait_for()
    page.wait_for_timeout(800)
    page.get_by_role("button", name="Start 2 runs").scroll_into_view_if_needed()
    page.evaluate("document.querySelector('.g-panel').scrollTop = 1e6")


def get_it(page):
    page.get_by_role("button", name="Get it").first.wait_for()


def get_it_asks(page):
    get_it(page)
    page.get_by_role("button", name="Get it").first.click()


def own(page):
    page.get_by_role("button", name="What to do with dearer_driving").click()
    page.get_by_role("menuitem", name="Save as a project of its own…").click()
    page.get_by_role("button", name="Save it").wait_for()


def promote(page):
    page.get_by_role("button", name="What to do with dearer_driving").click()
    page.get_by_role("menuitem", name="Make it the project…").click()
    page.get_by_role("button", name="Make it the project", exact=True).wait_for()


def find(page):
    page.get_by_label("Change", exact=True).fill("costPerMile")
    page.get_by_label("The lowest value").fill("18")
    page.get_by_label("The highest value").fill("80")
    page.get_by_label("Until", exact=True).select_option("trip_mode_choice")
    page.locator(".fnd-chip", has_text="Transit").first.click()
    page.get_by_label("Is", exact=True).fill("+5%")
    page.wait_for_timeout(3000)
    page.get_by_role("button", name="Start the search").scroll_into_view_if_needed()
    page.evaluate("window.scrollTo(0, 1e6)")


def check(page):
    card = page.get_by_role("region", name="Check the data")
    card.get_by_role("button", name="Check the data").click()
    card.get_by_role("button", name="Check again").wait_for(timeout=120_000)


def assistant(page):
    page.get_by_role("button", name="Another assistant").click()


def validate(page):
    page.wait_for_timeout(1500)


def gains(page):
    page.get_by_role("button", name="Who gains").first.click()
    page.wait_for_timeout(5000)


SHOTS = (
    ("no-runs", lacks, "results", 560, no_runs),
    ("one-run", one, "results", 860, one_run),
    ("two-runs", two, "results?base=base&runs=dearer_driving", 860, beside),
    ("who-gains", two, "results?base=base&runs=dearer_driving", 860, gains),
    ("run", two, "run", 860, form),
    ("get-it", lacks, "run", 700, get_it),
    ("get-it-asks", lacks, "run", 700, get_it_asks),
    ("own-project", two, "scenarios", 760, own),
    ("make-it-the-project", two, "scenarios", 820, promote),
    ("goal-seek", two, "scenarios/find", 900, find),
    ("check-the-data", two, "project/data", 760, check),
    ("connect-to-ai", two, "project/ai", 760, assistant),
    ("validate", two, "run/validate", 700, validate),
)
with sync_playwright() as p:
    browser = p.chromium.launch()
    served: dict[Path, str] = {}
    for width, suffix in ((1280, ""), (390, "-phone")):
        for name, project, place, height, do in SHOTS:
            if suffix and name not in ("one-run", "two-runs", "run", "get-it", "own-project"):
                continue
            page = browser.new_context(device_scale_factor=2, viewport={"width": width, "height": height}).new_page()
            page.set_default_timeout(25_000)
            try:
                served.setdefault(project, serve(project))
                page.goto(served[project] + place)
                do(page)
                page.wait_for_timeout(900)
                print("took", name + suffix, flush=True)
            except Exception:
                traceback.print_exc()
                print("FAILED", name + suffix, flush=True)
            page.screenshot(path=out / f"{name}{suffix}.png")
            page.context.close()
    browser.close()
